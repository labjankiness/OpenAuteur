"""Cancellable subprocess and worker-thread helpers.

Cancelling an ``asyncio`` task does not stop work that ``asyncio.to_thread`` handed to a thread, and it
never kills child processes. These helpers make job cancellation reach Blender / FFmpeg processes:

* :func:`run_process` - blocking, argument-list ``subprocess`` run (no shell, CLAUDE.md rule 6) that kills
  the child when a ``threading.Event`` is set or the timeout passes.
* :func:`to_thread_cancellable` - ``asyncio.to_thread`` for functions that accept ``cancel=Event``; if the
  awaiting task is cancelled, the event is set so the thread (and its child process) stops promptly.
"""

from __future__ import annotations

import asyncio
import subprocess
import threading
import time
from typing import Any, Callable, Optional, TypeVar

T = TypeVar("T")

POLL_SEC = 0.25


class ProcessCancelled(RuntimeError):
    """The child process was killed because its job was cancelled."""


def kill_process(proc: subprocess.Popen[Any], grace_sec: float = 3.0) -> None:
    """Terminate, then kill if it ignores the request. Safe to call on an exited process."""
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=grace_sec)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def run_process(
    cmd: list[str],
    *,
    timeout: Optional[float] = None,
    cancel: Optional[threading.Event] = None,
) -> subprocess.CompletedProcess[str]:
    """Run ``cmd`` capturing text output, like ``subprocess.run(..., capture_output=True, text=True)``.

    Raises :class:`subprocess.TimeoutExpired` after ``timeout`` seconds and :class:`ProcessCancelled` when
    ``cancel`` is set; in both cases the child is killed first.
    """
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace"
    )
    deadline = None if timeout is None else time.monotonic() + timeout
    out_parts: list[str] = []
    err_parts: list[str] = []
    while True:
        try:
            # communicate() may be retried after TimeoutExpired without losing output.
            out, err = proc.communicate(timeout=POLL_SEC)
            out_parts.append(out or "")
            err_parts.append(err or "")
            break
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                kill_process(proc)
                proc.communicate()
                raise ProcessCancelled(f"{cmd[0]} cancelled") from None
            if deadline is not None and time.monotonic() > deadline:
                kill_process(proc)
                out, err = proc.communicate()
                raise subprocess.TimeoutExpired(cmd, timeout or 0, output=out, stderr=err) from None
    return subprocess.CompletedProcess(cmd, proc.returncode, "".join(out_parts), "".join(err_parts))


async def to_thread_cancellable(fn: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
    """``await asyncio.to_thread(fn, *args, cancel=event, **kwargs)``, setting ``event`` on cancellation."""
    cancel = threading.Event()
    try:
        return await asyncio.to_thread(fn, *args, cancel=cancel, **kwargs)
    except asyncio.CancelledError:
        cancel.set()
        raise
