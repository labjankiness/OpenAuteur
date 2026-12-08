"""Audio model worker process: Kokoro TTS, faster-whisper, MusicGen/AudioGen behind a JSON-lines pipe.

Started by :mod:`workers.audio_client` as ``<python> -m workers.audio_server`` with ``backend/`` as the
working directory (argument list, no shell). Running the models out of process means a cancelled job
can kill them mid-inference and the OS gets all their memory back, and it lets AudioCraft live in its
own venv (it pins an old torch). Needs only the standard library plus the model packages themselves.

Protocol, one JSON object per line:

* request  ``{"id": 1, "op": "speech", "args": {...}}``
* response ``{"id": 1, "ok": true, "result": ..., "loaded": [...]}`` or
  ``{"id": 1, "ok": false, "kind": "unavailable" | "value" | "error", "error": "message", "loaded": [...]}``

``loaded`` lists the cached models after the request, so the parent can report them without a round
trip while the worker is busy.

Ops: ``ping``, ``status``, ``sleep`` (diagnostic), ``preload``, ``speech``, ``music``, ``sfx``,
``transcribe``, ``unload``. ``music``/``sfx`` take an optional ``model`` (default from
:mod:`workers.audio_worker`). ``preload`` takes ``{"device", "items": [{"kind": "speech"|"transcribe"|
"music"|"sfx", "voice"?, "model"?}]}`` and loads each model, returning ``{"loaded": [...], "errors":
{kind: message}}`` (one failing model doesn't stop the others). The process exits when stdin
closes. Anything the libraries print goes to stderr so it can't corrupt the protocol on stdout.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Callable, TextIO


def _protocol_stream() -> TextIO:
    """Keep the real stdout for replies and point fd 1 / sys.stdout at stderr for everything else."""
    proto = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return proto


def _ops() -> dict[str, Callable[[dict[str, Any]], Any]]:
    from workers import audio_worker as aw

    def media(m: Any) -> dict[str, Any]:
        return {"path": str(m.path), "duration_sec": m.duration_sec}

    def unload(_: dict[str, Any]) -> None:
        aw.unload()
        torch = sys.modules.get("torch")
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()

    def ping(_: dict[str, Any]) -> dict[str, Any]:
        return {"pid": os.getpid(), "python": sys.version.split()[0], "executable": sys.executable}

    def status(_: dict[str, Any]) -> dict[str, Any]:
        return {**ping(_), "loaded": aw.loaded_models()}

    def preload(a: dict[str, Any]) -> dict[str, Any]:
        from workers.base import WorkerUnavailable

        loaded: list[str] = []
        errors: dict[str, str] = {}
        for item in a.get("items") or []:
            kind = str(item.get("kind", ""))
            try:
                loaded.append(aw.preload(kind, a["device"], voice=item.get("voice") or "af_heart", model=item.get("model")))
            except (WorkerUnavailable, ValueError) as exc:
                errors[kind] = str(exc)
            except Exception as exc:  # noqa: BLE001 - report it, keep loading the rest
                traceback.print_exc(file=sys.stderr)
                errors[kind] = f"{type(exc).__name__}: {exc}"
        return {"loaded": loaded, "errors": errors}

    def sleep(a: dict[str, Any]) -> float:
        """Diagnostic: hold the worker busy (used to test cancellation without loading a model)."""
        seconds = min(float(a.get("seconds", 1.0)), 60.0)
        time.sleep(seconds)
        return seconds

    return {
        "ping": ping,
        "status": status,
        "sleep": sleep,
        "preload": preload,
        "speech": lambda a: media(aw.synthesize_speech(a["text"], a["voice"], Path(a["out"]), a["device"])),
        "music": lambda a: media(aw.generate_music(a["prompt"], float(a["duration"]), Path(a["out"]), a["device"], a.get("model"))),
        "sfx": lambda a: media(aw.generate_sfx(a["prompt"], float(a["duration"]), Path(a["out"]), a["device"], a.get("model"))),
        "transcribe": lambda a: aw.transcribe_words(Path(a["path"]), a["device"], a.get("model")),
        "unload": unload,
    }


def serve(stdin: TextIO, proto: TextIO) -> None:
    from workers.audio_worker import loaded_models
    from workers.base import WorkerUnavailable

    ops = _ops()
    for line in stdin:
        if not line.strip():
            continue
        req: dict[str, Any] = {}
        try:
            req = json.loads(line)
            fn = ops[req["op"]]
            reply: dict[str, Any] = {"id": req.get("id"), "ok": True, "result": fn(req.get("args") or {})}
        except WorkerUnavailable as exc:
            reply = {"id": req.get("id"), "ok": False, "kind": "unavailable", "error": str(exc)}
        except (ValueError, KeyError) as exc:
            reply = {"id": req.get("id"), "ok": False, "kind": "value", "error": f"{type(exc).__name__}: {exc}"}
        except Exception as exc:  # noqa: BLE001 - every failure goes back to the caller
            traceback.print_exc(file=sys.stderr)
            reply = {"id": req.get("id"), "ok": False, "kind": "error", "error": f"{type(exc).__name__}: {exc}"}
        reply["loaded"] = loaded_models()
        reply["pid"] = os.getpid()
        proto.write(json.dumps(reply) + "\n")
        proto.flush()


def main() -> None:
    proto = _protocol_stream()
    # Run as `-m workers.audio_server` from backend/; also works as a plain script path.
    backend = Path(__file__).resolve().parent.parent
    if str(backend) not in sys.path:
        sys.path.insert(0, str(backend))
    serve(sys.stdin, proto)


if __name__ == "__main__":
    main()
