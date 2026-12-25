"""OpenAuteur MCP server (Prompt A11): drive OpenAuteur from LM Studio, Claude Desktop or any MCP client.

Run by the MCP client with an argument list (no shell)::

    <backend python> <path>/backend/mcp_server.py --api http://127.0.0.1:8000

It speaks MCP over stdio (newline-delimited JSON-RPC 2.0) and does everything by calling the
running OpenAuteur backend's HTTP API, so the editor and the chat see the same projects and jobs.
It has no dependencies beyond ``httpx`` (already a backend requirement) and the backend's own models.

The human-in-the-loop gate stays (CLAUDE.md rule 2): ``draft_plan`` and ``edit_draft`` never render.
Only ``approve_plan`` starts rendering, it is a separate tool the user must ask for, and it needs the
draft version the user saw, so an approval can't silently cover later edits.

stdout carries protocol messages only; logs go to stderr.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, TextIO

import httpx

BACKEND_ROOT = Path(__file__).resolve().parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from models.plan import ProductionPlan  # noqa: E402

log = logging.getLogger("openauteur.mcp")

SERVER_NAME = "openauteur"
SERVER_VERSION = "0.1.0"
# Newest first; we answer with the client's version when we know it
PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
DEFAULT_API = "http://127.0.0.1:8000"
PRESETS = ["youtube", "youtube_shorts", "tiktok", "instagram_reels", "custom"]
from models.timeline import TRACK_NAMES as TRACKS  # noqa: E402

INSTRUCTIONS = (
    "OpenAuteur is a local AI video editor. Typical flow: list_projects or create_project, then "
    "draft_plan from the user's idea, show the draft to the user and edit_draft as they ask. Rendering "
    "starts ONLY when the user explicitly tells you to approve: then call approve_plan with the draft "
    "version they saw. Never approve on your own. Follow progress with render_status, fix shots with "
    "regenerate_clip, and export_video when the user is happy."
)


class ToolError(Exception):
    """A problem the model should read and explain to the user (returned as isError, not a crash)."""


# --------------------------------------------------------------------------- backend client
class Backend:
    def __init__(self, base_url: str, client: Optional[httpx.Client] = None, timeout: float = 300.0) -> None:
        self.base_url = base_url.rstrip("/")
        # Tests pass FastAPI's TestClient (an httpx.Client) to call the app in-process
        self.client = client or httpx.Client(base_url=self.base_url, timeout=timeout)

    def call(self, method: str, path: str, body: Any = None) -> Any:
        try:
            response = self.client.request(method, path, json=body)
        except httpx.ConnectError as exc:
            raise ToolError(
                f"OpenAuteur isn't running at {self.base_url}. Start it (OpenAuteur.bat or `python launch.py`) and try again."
            ) from exc
        except httpx.HTTPError as exc:
            raise ToolError(f"Couldn't reach OpenAuteur: {type(exc).__name__}: {exc}") from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise ToolError(f"OpenAuteur said ({response.status_code}): {str(detail)[:500]}")
        return response.json()


# --------------------------------------------------------------------------- session state
@dataclass
class Draft:
    plan: dict[str, Any]
    version: int = 1
    warning: Optional[str] = None


@dataclass
class Session:
    drafts: dict[str, Draft] = field(default_factory=dict)
    last_plan_id: Optional[str] = None
    # project_id -> last job id started from this chat
    jobs: dict[str, str] = field(default_factory=dict)
    last_job_id: Optional[str] = None


# --------------------------------------------------------------------------- formatting helpers
def _clip_line(track: str, clip: dict[str, Any]) -> str:
    prompt = (clip.get("prompt") or clip.get("text") or "").strip().replace("\n", " ")
    if len(prompt) > 80:
        prompt = prompt[:77] + "..."
    return (
        f"- {clip.get('id')} [{track}/{clip.get('status', '?')}] {clip.get('start_sec', 0):.1f}s "
        f"+{clip.get('duration_sec', 0):.1f}s {prompt}"
    )


def _plan_text(draft: Draft) -> str:
    plan = draft.plan
    total = sum(float(s.get("duration_sec", 0)) for s in plan.get("scenes", []))
    lines = [
        f"Draft {plan['plan_id']} (version {draft.version}) for project {plan.get('project_id')}: \"{plan.get('title')}\"",
        f"Platform: {plan.get('platform_preset')}, {plan.get('aspect_ratio')}, {len(plan.get('scenes', []))} scenes, {total:.0f} s. Drafted by: {plan.get('source')}.",
    ]
    for scene in plan.get("scenes", []):
        lines.append(f"Scene {scene.get('order')} ({float(scene.get('duration_sec', 0)):.1f} s, camera: {scene.get('camera') or '-'})")
        lines.append(f"  Visual: {scene.get('visual_prompt', '')}")
        if scene.get("narration"):
            lines.append(f"  Narration: {scene['narration']}")
        if scene.get("on_screen_text"):
            lines.append(f"  On screen: {scene['on_screen_text']}")
    audio = plan.get("audio") or {}
    lines.append(f"Music: {audio.get('music_prompt') or '-'}; voice: {audio.get('voice')}; captions: {audio.get('generate_captions')}")
    lines.append(f"Thumbnail: {(plan.get('thumbnail') or {}).get('prompt') or '-'}")
    if plan.get("source") == "mock":
        lines.append("Note: this is a template plan (mock mode or no AI provider answered).")
    if draft.warning:
        lines.append(f"Warning: {draft.warning}")
    lines.append(
        f"Nothing has rendered. Show this to the user; when they explicitly ask to approve, call approve_plan "
        f"with plan_id={plan['plan_id']} and draft_version={draft.version}."
    )
    return "\n".join(lines)


def _job_text(job: dict[str, Any]) -> str:
    pct = round(100 * float(job.get("progress") or 0))
    text = f"Job {job.get('job_id')} ({job.get('kind')}): {job.get('status')}, {pct}%"
    if job.get("error"):
        text += f". Error: {job['error']}"
    result = job.get("result") or {}
    if result.get("output_path"):
        text += f". Exported to {result['output_path']}"
    return text


# --------------------------------------------------------------------------- tools
@dataclass
class Tool:
    name: str
    description: str
    schema: dict[str, Any]
    handler: Callable[["Server", dict[str, Any]], str]
    read_only: bool = False
    title: str = ""

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title or self.name.replace("_", " ").capitalize(),
            "description": self.description,
            "inputSchema": self.schema,
            "annotations": {"readOnlyHint": self.read_only, "destructiveHint": False, "openWorldHint": False},
        }


def _obj(props: dict[str, Any], required: Optional[list[str]] = None) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}


_STR = {"type": "string"}


class Server:
    def __init__(self, backend: Backend) -> None:
        self.backend = backend
        self.session = Session()
        self.tools: dict[str, Tool] = {t.name: t for t in TOOLS}

    # ---- helpers
    def _draft(self, plan_id: Optional[str]) -> Draft:
        plan_id = plan_id or self.session.last_plan_id
        if not plan_id:
            raise ToolError("There's no draft yet. Call draft_plan first.")
        draft = self.session.drafts.get(plan_id)
        if draft is None:
            raise ToolError(f"Unknown draft {plan_id!r}. Drafts made in this chat: {', '.join(self.session.drafts) or 'none'}.")
        return draft

    def _project(self, project_id: str) -> dict[str, Any]:
        return self.backend.call("GET", f"/api/projects/{project_id}")

    def _remember_job(self, project_id: str, job_id: str) -> None:
        self.session.jobs[project_id] = job_id
        self.session.last_job_id = job_id

    # ---- tool bodies
    def list_projects(self, args: dict[str, Any]) -> str:
        projects = self.backend.call("GET", "/api/projects")
        if not projects:
            return "No projects yet. Use create_project to start one."
        return "\n".join(f"- {p['project_id']}: \"{p['title']}\" (updated {p['updated_at'][:16].replace('T', ' ')})" for p in projects)

    def open_project(self, args: dict[str, Any]) -> str:
        t = self._project(args["project_id"])
        clips = [(name, c) for name in TRACKS for c in (t.get("tracks") or {}).get(name, [])]
        ends = [float(c.get("start_sec", 0)) + float(c.get("duration_sec", 0)) for _, c in clips]
        lines = [
            f"Project {t['project_id']}: \"{t.get('title')}\"",
            f"Platform: {t.get('platform_preset')}, {t.get('aspect_ratio')}, target {t.get('target_duration_sec') or '-'} s, "
            f"length {max(ends, default=0):.1f} s, {len(clips)} clips.",
        ]
        statuses: dict[str, int] = {}
        for _, c in clips:
            statuses[c.get("status", "?")] = statuses.get(c.get("status", "?"), 0) + 1
        if statuses:
            lines.append("Clip status: " + ", ".join(f"{k} {v}" for k, v in sorted(statuses.items())))
        lines += [_clip_line(name, c) for name, c in clips if c.get("type") != "caption"][:60]
        if job := self.session.jobs.get(t["project_id"]):
            lines.append(f"Last job from this chat: {job} (see render_status).")
        return "\n".join(lines)

    def create_project(self, args: dict[str, Any]) -> str:
        body = {"title": args["title"], "platform_preset": args.get("platform_preset") or "youtube"}
        out = self.backend.call("POST", "/api/projects", body)
        t = out["timeline"]
        return (
            f"Created project {out['project_id']} (\"{t['title']}\", {t['platform_preset']}, {t['aspect_ratio']}, "
            f"target {t.get('target_duration_sec') or '-'} s). Next: draft_plan with this project_id."
        )

    def draft_plan(self, args: dict[str, Any]) -> str:
        body: dict[str, Any] = {"concept": args["concept"], "allow_mock": True}
        if project_id := args.get("project_id"):
            t = self._project(project_id)
            body.update(
                project_id=project_id,
                platform_preset=t.get("platform_preset") or "custom",
                aspect_ratio=t.get("aspect_ratio") or "16:9",
            )
            if t.get("target_duration_sec"):
                body["target_duration_sec"] = t["target_duration_sec"]
        if args.get("platform_preset"):
            body["platform_preset"] = args["platform_preset"]
        if args.get("target_duration_sec"):
            body["target_duration_sec"] = args["target_duration_sec"]
        if args.get("scene_count"):
            body["scene_count"] = args["scene_count"]
        out = self.backend.call("POST", "/api/plan/generate", body)
        plan = out["plan"]
        draft = Draft(plan=plan, warning=out.get("warning"))
        self.session.drafts[plan["plan_id"]] = draft
        self.session.last_plan_id = plan["plan_id"]
        return _plan_text(draft)

    def show_draft(self, args: dict[str, Any]) -> str:
        return _plan_text(self._draft(args.get("plan_id")))

    def edit_draft(self, args: dict[str, Any]) -> str:
        draft = self._draft(args.get("plan_id"))
        plan = json.loads(json.dumps(draft.plan))
        if plan.get("status") != "draft":
            raise ToolError("That plan is already approved. Draft a new one to change it.")
        for key in ("title",):
            if args.get(key):
                plan[key] = args[key]
        audio = plan.setdefault("audio", {})
        if args.get("music_prompt") is not None:
            audio["music_prompt"] = args["music_prompt"]
        if args.get("voice"):
            audio["voice"] = args["voice"]
        if args.get("captions") is not None:
            audio["generate_captions"] = bool(args["captions"])
        if args.get("thumbnail_prompt") is not None:
            plan.setdefault("thumbnail", {})["prompt"] = args["thumbnail_prompt"]
        scenes: list[dict[str, Any]] = plan["scenes"]
        removed: set[int] = set()
        for edit in args.get("scene_edits") or []:
            n = int(edit.get("scene", 0))
            if not 1 <= n <= len(scenes):
                raise ToolError(f"Scene {n} doesn't exist (the draft has {len(scenes)}).")
            if edit.get("remove"):
                removed.add(n)
                continue
            scene = scenes[n - 1]
            for key in ("visual_prompt", "narration", "camera", "on_screen_text", "duration_sec"):
                if edit.get(key) is not None:
                    scene[key] = edit[key]
        scenes = [s for i, s in enumerate(scenes, start=1) if i not in removed]
        for add in args.get("add_scenes") or []:
            new = {
                "id": f"scene_{uuid.uuid4().hex[:8]}",
                "visual_prompt": add["visual_prompt"],
                "narration": add.get("narration", ""),
                "camera": add.get("camera", ""),
                "duration_sec": add.get("duration_sec", 4.0),
            }
            after = add.get("after_scene")
            pos = len(scenes) if after is None else max(0, min(int(after), len(scenes)))
            scenes.insert(pos, new)
        if not scenes:
            raise ToolError("A plan needs at least one scene.")
        for i, scene in enumerate(scenes, start=1):
            scene["order"] = i
        plan["scenes"] = scenes
        try:
            plan = ProductionPlan.model_validate(plan).model_dump(mode="json")
        except ValueError as exc:
            raise ToolError(f"That edit makes an invalid plan: {exc}") from exc
        draft.plan, draft.version = plan, draft.version + 1
        self.session.last_plan_id = plan["plan_id"]
        return _plan_text(draft)

    def approve_plan(self, args: dict[str, Any]) -> str:
        draft = self._draft(args.get("plan_id"))
        if draft.plan.get("status") != "draft":
            raise ToolError("That plan was already approved. Use render_status to follow it.")
        if int(args.get("draft_version", -1)) != draft.version:
            raise ToolError(
                f"The draft is at version {draft.version}, not {args.get('draft_version')}. Show the current draft "
                "to the user (show_draft) and approve only if they confirm that version."
            )
        body: dict[str, Any] = {"plan": draft.plan, "save_project": True}
        project_id = draft.plan.get("project_id")
        try:
            t = self._project(project_id) if project_id else None
        except ToolError:
            t = None  # project not saved yet: the plan's platform preset decides
        if t:
            body["export_settings"] = t.get("export_settings")
            body["caption_style"] = t.get("caption_style")
        out = self.backend.call("POST", "/api/plan/approve", body)
        draft.plan["status"] = "approved"
        self._remember_job(project_id or "", out["job_id"])
        return (
            f"Approved draft {draft.plan['plan_id']} version {draft.version}. Rendering started as job {out['job_id']} "
            f"for project {project_id}. Check it with render_status. The user can also open the project in the OpenAuteur editor (Open → project) to watch."
        )

    def render_status(self, args: dict[str, Any]) -> str:
        job_id = args.get("job_id")
        project_id = args.get("project_id")
        if not job_id and project_id:
            job_id = self.session.jobs.get(project_id)
        job_id = job_id or self.session.last_job_id
        lines = []
        if job_id:
            lines.append(_job_text(self.backend.call("GET", f"/api/jobs/{job_id}")))
        if project_id:
            t = self._project(project_id)
            counts: dict[str, int] = {}
            for name in TRACKS:
                for clip in (t.get("tracks") or {}).get(name, []):
                    counts[clip.get("status", "?")] = counts.get(clip.get("status", "?"), 0) + 1
            lines.append(f"Project {project_id} clips: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none"))
        if not lines:
            return "No job started from this chat yet. Pass a job_id or project_id."
        return "\n".join(lines)

    def regenerate_clip(self, args: dict[str, Any]) -> str:
        project_id, clip_id = args["project_id"], args["clip_id"]
        t = self._project(project_id)
        body: dict[str, Any] = {"timeline": t}
        if args.get("prompt"):
            body["prompt"] = args["prompt"]
        out = self.backend.call("POST", f"/api/clips/{clip_id}/regenerate", body)
        self._remember_job(project_id, out["job_id"])
        return f"Regenerating {clip_id} as job {out['job_id']}. Check it with render_status."

    def export_video(self, args: dict[str, Any]) -> str:
        project_id = args["project_id"]
        t = self._project(project_id)
        body: dict[str, Any] = {"timeline": t}
        if args.get("filename"):
            body["filename"] = args["filename"]
        out = self.backend.call("POST", "/api/export", body)
        self._remember_job(project_id, out["job_id"])
        note = "" if out.get("compiler_available", True) else " (FFmpeg compiler not available: the export may fail)"
        return f"Export started as job {out['job_id']}{note}. render_status shows the file path when it's done."

    # ---- JSON-RPC
    def handle(self, message: dict[str, Any]) -> Optional[dict[str, Any]]:
        method = message.get("method")
        msg_id = message.get("id")
        if msg_id is None:  # notification (initialized, cancelled, ...): no reply
            return None
        try:
            result = self._dispatch(method, message.get("params") or {})
        except _RpcError as exc:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": exc.code, "message": exc.message}}
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _dispatch(self, method: Any, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            asked = params.get("protocolVersion")
            return {
                "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "title": "OpenAuteur", "version": SERVER_VERSION},
                "instructions": INSTRUCTIONS,
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [t.describe() for t in self.tools.values()]}
        if method == "tools/call":
            return self.call_tool(str(params.get("name")), params.get("arguments") or {})
        raise _RpcError(-32601, f"Method not found: {method}")

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        tool = self.tools.get(name)
        if tool is None:
            raise _RpcError(-32602, f"Unknown tool: {name}")
        missing = [k for k in tool.schema.get("required", []) if arguments.get(k) in (None, "")]
        try:
            if missing:
                raise ToolError(f"Missing argument(s): {', '.join(missing)}")
            text = tool.handler(self, arguments)
            is_error = False
        except ToolError as exc:
            text, is_error = str(exc), True
        except Exception as exc:  # noqa: BLE001 - a tool bug must not kill the chat
            log.exception("Tool %s failed", name)
            text, is_error = f"{name} failed: {type(exc).__name__}: {exc}", True
        return {"content": [{"type": "text", "text": text}], "isError": is_error}


class _RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


_SCENE_EDIT = _obj(
    {
        "scene": {"type": "integer", "minimum": 1, "description": "Scene number (1 = first)"},
        "visual_prompt": _STR,
        "narration": _STR,
        "camera": _STR,
        "on_screen_text": _STR,
        "duration_sec": {"type": "number", "exclusiveMinimum": 0, "maximum": 60},
        "remove": {"type": "boolean", "description": "Delete this scene"},
    },
    ["scene"],
)
_NEW_SCENE = _obj(
    {
        "visual_prompt": _STR,
        "narration": _STR,
        "camera": _STR,
        "duration_sec": {"type": "number", "exclusiveMinimum": 0, "maximum": 60},
        "after_scene": {"type": "integer", "minimum": 0, "description": "Insert after this scene number (0 = at the start; default at the end)"},
    },
    ["visual_prompt"],
)
_PRESET = {"type": "string", "enum": PRESETS, "description": "youtube (16:9), youtube_shorts / tiktok / instagram_reels (9:16), custom"}

TOOLS: list[Tool] = [
    Tool("list_projects", "List OpenAuteur projects, newest first.", _obj({}), Server.list_projects, read_only=True),
    Tool(
        "open_project",
        "Show a project's platform, length and clips (ids, status, prompts). Use the clip ids with regenerate_clip.",
        _obj({"project_id": _STR}, ["project_id"]),
        Server.open_project,
        read_only=True,
    ),
    Tool(
        "create_project",
        "Create an empty project for a platform. The preset sets aspect ratio, target length, caption style and export settings.",
        _obj({"title": _STR, "platform_preset": _PRESET}, ["title"]),
        Server.create_project,
    ),
    Tool(
        "draft_plan",
        "Draft a production plan (scenes, narration, music, thumbnail) from the user's idea. Renders nothing. "
        "Show the result to the user and let them change it before anything is approved.",
        _obj(
            {
                "concept": {"type": "string", "description": "The user's idea, in their words"},
                "project_id": {"type": "string", "description": "Project to draft for (uses its platform and length)"},
                "platform_preset": _PRESET,
                "target_duration_sec": {"type": "number", "exclusiveMinimum": 0, "maximum": 36000},
                "scene_count": {"type": "integer", "minimum": 1, "maximum": 40},
            },
            ["concept"],
        ),
        Server.draft_plan,
    ),
    Tool(
        "show_draft",
        "Show the current draft plan (or the one with plan_id) and its version number.",
        _obj({"plan_id": _STR}),
        Server.show_draft,
        read_only=True,
    ),
    Tool(
        "edit_draft",
        "Change the draft plan as the user asks: title, music, voice, captions, thumbnail, and per-scene edits "
        "(scene numbers start at 1), removing or adding scenes. Renders nothing; the version number goes up.",
        _obj(
            {
                "plan_id": _STR,
                "title": _STR,
                "music_prompt": _STR,
                "voice": _STR,
                "captions": {"type": "boolean"},
                "thumbnail_prompt": _STR,
                "scene_edits": {"type": "array", "items": _SCENE_EDIT},
                "add_scenes": {"type": "array", "items": _NEW_SCENE},
            }
        ),
        Server.edit_draft,
    ),
    Tool(
        "approve_plan",
        "START RENDERING an approved plan (uses the GPU for minutes to hours). Call this ONLY when the user's latest "
        "message explicitly asks you to approve or render the draft they have seen. Never call it on your own, and never "
        "right after draft_plan or edit_draft in the same reply. draft_version must be the version the user saw.",
        _obj({"plan_id": _STR, "draft_version": {"type": "integer", "minimum": 1}}, ["plan_id", "draft_version"]),
        Server.approve_plan,
        title="Approve plan and start rendering",
    ),
    Tool(
        "render_status",
        "Progress of a render, regenerate or export job (defaults to the last one from this chat), plus a project's clip status.",
        _obj({"job_id": _STR, "project_id": _STR}),
        Server.render_status,
        read_only=True,
    ),
    Tool(
        "regenerate_clip",
        "Re-render one clip of a project, optionally with a new prompt. Get clip ids from open_project. Only when the user asks.",
        _obj({"project_id": _STR, "clip_id": _STR, "prompt": _STR}, ["project_id", "clip_id"]),
        Server.regenerate_clip,
    ),
    Tool(
        "export_video",
        "Export a project to an MP4 with its platform's export settings. Only when the user asks.",
        _obj({"project_id": _STR, "filename": _STR}, ["project_id"]),
        Server.export_video,
    ),
]


# --------------------------------------------------------------------------- stdio loop
def serve(server: Server, stdin: TextIO, stdout: TextIO) -> None:
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            reply: Optional[dict[str, Any]] = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            if isinstance(message, list):  # JSON-RPC batch (older protocol versions)
                replies = [r for m in message if isinstance(m, dict) and (r := server.handle(m)) is not None]
                reply = replies or None  # type: ignore[assignment]
            elif isinstance(message, dict):
                reply = server.handle(message)
            else:
                reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
        if reply is not None:
            stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            stdout.flush()


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="OpenAuteur MCP server (stdio)")
    parser.add_argument("--api", default=os.environ.get("OPENAUTEUR_API_URL", DEFAULT_API), help="Running OpenAuteur backend URL")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="openauteur-mcp %(levelname)s %(message)s")
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    log.info("Serving MCP on stdio for %s", args.api)
    serve(Server(Backend(args.api)), sys.stdin, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
