"""Lane A contract + API tests. Run: ``cd backend && python -m pytest tests``."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import scheduler_bridge
from api.jobs import jobs
from api.paths import MEDIA_ROOT, to_media_url, to_relative_media_path
from api.plan_builder import plan_to_timeline
from main import app
from models import ProductionPlan, Timeline
from models.timeline import SCHEMA_VERSION

SHARED = Path(__file__).resolve().parents[2] / "shared"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(scheduler_bridge, "MOCK_TASK_DELAY_SEC", 0.0)
    with TestClient(app) as c:
        # Point Ollama at a closed port so generation falls back to the mock plan quickly.
        settings = c.get("/api/settings").json()
        settings["ollama_url"] = "http://127.0.0.1:9"
        assert c.put("/api/settings", json=settings).status_code == 200
        yield c


def test_shared_examples_validate():
    timeline = Timeline.model_validate(json.loads((SHARED / "timeline_schema.json").read_text(encoding="utf-8")))
    assert timeline.tracks.video_main[0].id == "clip_01"
    assert set(timeline.track_state) == {"overlay_text", "b_roll", "video_main", "voiceover", "sfx", "music"}
    plan = ProductionPlan.model_validate(json.loads((SHARED / "production_plan_schema.json").read_text(encoding="utf-8")))
    assert plan.scenes[0].requires_sim is False


def test_timeline_roundtrip_matches_shared_keys():
    raw = json.loads((SHARED / "timeline_schema.json").read_text(encoding="utf-8"))
    dumped = Timeline.model_validate(raw).model_dump(mode="json")
    assert set(dumped) == set(raw)
    assert set(dumped["tracks"]["video_main"][0]) == set(raw["tracks"]["video_main"][0])


def test_hardware(client):
    body = client.get("/api/hardware").json()
    assert body["compute"]["backend"] in {"cuda", "mps", "cpu"}
    assert body["effective_gpu_config"]["mode"] in {"single", "multi"}
    assert set(body["binaries"]) == {"ffmpeg", "blender"}
    assert body["encoders"]["preferred"]


def test_settings_multi_mode_downgrades_without_two_gpus(client):
    settings = client.get("/api/settings").json()
    settings["gpu_mode"] = "multi"
    client.put("/api/settings", json=settings)
    hw = client.get("/api/hardware").json()
    gpus = [d for d in hw["compute"]["devices"] if d["id"].startswith(("cuda", "dml"))]
    if hw["compute"]["backend"] != "cuda" or len(gpus) < 2:
        assert hw["effective_gpu_config"]["mode"] == "single"
        assert hw["effective_gpu_config"]["warnings"]


def test_generate_is_draft_only(client):
    before = len(jobs.jobs)
    res = client.post("/api/plan/generate", json={"concept": "A robot learns to paint", "scene_count": 3})
    assert res.status_code == 200
    body = res.json()
    assert body["source"] == "mock" and body["warning"]
    assert body["plan"]["status"] == "draft"
    assert [s["id"] for s in body["plan"]["scenes"]] == ["scene_01", "scene_02", "scene_03"]
    assert len(jobs.jobs) == before, "plan generation must not start a render job (HITL gate)"


def test_generate_without_mock_fails(client):
    res = client.post("/api/plan/generate", json={"concept": "x", "allow_mock": False})
    assert res.status_code == 502


def test_plan_to_timeline_mapping():
    plan = ProductionPlan.model_validate(json.loads((SHARED / "production_plan_schema.json").read_text(encoding="utf-8")))
    plan.scenes.append(plan.scenes[0].model_copy(update={"id": "scene_02", "order": 2, "narration": ""}))
    tl = plan_to_timeline(plan)
    assert [c.start_sec for c in tl.tracks.video_main] == [0.0, 4.0]
    assert tl.tracks.video_main[1].transition_in == "crossfade"
    assert [c.id for c in tl.tracks.voiceover] == ["vo_scene_01"]
    assert tl.tracks.overlay_text and all(c.type == "caption" for c in tl.tracks.overlay_text)
    assert len(tl.tracks.sfx) == 4
    assert tl.tracks.music[0].duration_sec == 8.0


def _drain(ws):
    events = []
    while True:
        event = ws.receive_json()
        events.append(event)
        if event["stage"] == "done":
            return events


def test_approve_streams_progress_and_completes(client):
    settings = client.get("/api/settings").json()
    settings["gpu_mode"] = "single"  # sequential stage order is what this test checks
    client.put("/api/settings", json=settings)
    plan = client.post("/api/plan/generate", json={"concept": "Ocean at night", "scene_count": 2}).json()["plan"]
    plan["scenes"][0]["narration"] = "The tide returns."
    plan["scenes"][1]["requires_sim"] = True
    res = client.post("/api/plan/approve", json={"plan": plan})
    assert res.status_code == 200
    started = res.json()
    assert started["plan"]["status"] == "approved"
    with client.websocket_connect(started["ws_url"]) as ws:
        events = _drain(ws)
    final = events[-1]
    assert final["status"] == "completed", final
    stages = [e["stage"] for e in events if e["status"] == "completed" and e["stage"] != "done"]
    # Single lane, single_lane_audio="after_visual" (default since B7): 3D/Sim -> Visual -> Audio/Captions
    assert stages.index("sim") < stages.index("visual") < stages.index("audio")
    timeline = final["result"]["timeline"]
    assert all(c["status"] == "ready" for clips in timeline["tracks"].values() for c in clips)


def test_regenerate_and_404(client):
    tl = json.loads((SHARED / "timeline_schema.json").read_text(encoding="utf-8"))
    assert client.post("/api/clips/nope/regenerate", json={"timeline": tl}).status_code == 404
    started = client.post("/api/clips/clip_01/regenerate", json={"timeline": tl, "prompt": "new"}).json()
    with client.websocket_connect(started["ws_url"]) as ws:
        final = _drain(ws)[-1]
    clip = final["result"]["timeline"]["tracks"]["video_main"][0]
    assert clip["status"] == "ready" and clip["prompt"] == "new"


def test_export_job_reports_failure_cleanly(client, monkeypatch):
    """No ffmpeg in CI: the export job must fail with an actionable message, not crash."""
    from core import binaries
    from renderer import ffmpeg_compiler

    monkeypatch.setattr(ffmpeg_compiler, "resolve_ffmpeg", lambda configured=None: binaries.ResolvedBinary())
    monkeypatch.setattr("api.hardware.binaries.resolve_ffmpeg", lambda configured=None: binaries.ResolvedBinary())
    assert scheduler_bridge.compiler_available() and scheduler_bridge.scheduler_available()
    tl = json.loads((SHARED / "timeline_schema.json").read_text(encoding="utf-8"))
    started = client.post("/api/export", json={"timeline": tl}).json()
    with client.websocket_connect(started["ws_url"]) as ws:
        final = _drain(ws)[-1]
    assert final["status"] == "failed" and "FFmpeg not found" in final["message"]


def test_media_upload_and_list(client):
    res = client.post("/api/media/upload", files={"file": ("../../evil clip.mp4", b"\x00" * 16, "video/mp4")})
    assert res.status_code == 200
    item = res.json()
    assert item["source_path"] == "proj_001/uploads/evil clip.mp4"
    assert item["url"] == "/media/proj_001/uploads/evil clip.mp4"
    assert any(m["name"] == "evil clip.mp4" for m in client.get("/api/media").json())
    assert client.get(item["url"]).status_code == 200
    bad = client.post("/api/media/upload", files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert bad.status_code == 415


def test_path_normalization():
    abs_path = MEDIA_ROOT / "proj_001" / "gen" / "a.mp4"
    assert to_relative_media_path(abs_path) == "proj_001/gen/a.mp4"
    assert to_relative_media_path("proj_001\\gen\\a.mp4") in {"proj_001/gen/a.mp4", "proj_001\\gen\\a.mp4"}
    assert to_relative_media_path("/media/proj_001/a.png") == "proj_001/a.png"
    assert to_media_url(abs_path) == "/media/proj_001/gen/a.mp4"
    assert to_relative_media_path(None) is None


def test_project_save_load_list(client):
    tl = json.loads((SHARED / "timeline_schema.json").read_text(encoding="utf-8"))
    tl["project_id"] = "demo_project"
    tl["title"] = "Demo"
    tl["tracks"]["video_main"][0]["source_path"] = str(MEDIA_ROOT / "demo_project" / "gen" / "a.mp4")
    assert client.put("/api/projects/demo_project", json=tl).json()["saved"] is True
    loaded = client.get("/api/projects/demo_project").json()
    assert loaded["title"] == "Demo"
    assert loaded["tracks"]["video_main"][0]["source_path"] == "demo_project/gen/a.mp4"
    assert any(p["project_id"] == "demo_project" for p in client.get("/api/projects").json())
    assert client.get("/api/projects/missing").status_code == 404
    assert client.get("/api/projects/bad.id").status_code == 400
    assert client.put("/api/projects/other", json=tl).status_code == 400


def test_v1_1_project_loads_as_v1_2_with_default_transition_length(client):
    from api.projects import TIMELINE_FILE

    tl = json.loads((SHARED / "timeline_schema.json").read_text(encoding="utf-8"))
    tl["project_id"] = "old_project"
    tl["schema_version"] = "1.1.0"
    tl.pop("markers")
    for clip in tl["tracks"]["video_main"]:
        clip.pop("transition_duration_sec")
    folder = MEDIA_ROOT / "old_project"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / TIMELINE_FILE).write_text(json.dumps(tl), encoding="utf-8")
    loaded = client.get("/api/projects/old_project").json()
    assert loaded["schema_version"] == SCHEMA_VERSION
    assert loaded["tracks"]["video_main"][0]["transition_duration_sec"] == 0.5
    assert loaded["markers"] == []


def test_v1_2_project_loads_as_v1_3_with_no_markers(client):
    from api.projects import TIMELINE_FILE

    tl = json.loads((SHARED / "timeline_schema.json").read_text(encoding="utf-8"))
    tl["project_id"] = "v12_project"
    tl["schema_version"] = "1.2.0"
    tl.pop("markers")
    folder = MEDIA_ROOT / "v12_project"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / TIMELINE_FILE).write_text(json.dumps(tl), encoding="utf-8")
    loaded = client.get("/api/projects/v12_project").json()
    assert loaded["schema_version"] == SCHEMA_VERSION
    assert loaded["markers"] == []


def test_markers_round_trip_and_are_ignored_by_export(client, tmp_path):
    from renderer import ffmpeg_compiler

    tl = json.loads((SHARED / "timeline_schema.json").read_text(encoding="utf-8"))
    tl["project_id"] = "marker_project"
    tl["markers"] = [{"id": "m1", "time_sec": 1.5, "label": "Intro", "color": "#22c55e"}]
    assert client.put("/api/projects/marker_project", json=tl).status_code == 200
    loaded = client.get("/api/projects/marker_project").json()
    assert loaded["markers"] == tl["markers"]

    with_markers = Timeline.model_validate(loaded)
    without = with_markers.model_copy(update={"markers": []})
    a = ffmpeg_compiler.build_ffmpeg_command(with_markers, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path)
    b = ffmpeg_compiler.build_ffmpeg_command(without, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path)
    assert a.filter_script == b.filter_script and a.args == b.args and a.duration_sec == b.duration_sec


def test_scene_sfx_are_laid_out_one_after_another():
    plan = ProductionPlan.model_validate({
        "plan_id": "p", "project_id": "proj_sfx", "title": "t", "concept": "c",
        "scenes": [{"id": "scene_01", "order": 1, "duration_sec": 4, "visual_prompt": "v", "camera": "static",
                    "narration": "", "sfx": ["wind", "thud"]}],
        "audio": {"music_prompt": ""}, "thumbnail": {"prompt": "p"},
    })
    sfx = plan_to_timeline(plan).tracks.sfx
    assert [(c.start_sec, c.duration_sec) for c in sfx] == [(0.0, 2.0), (2.0, 2.0)]


def test_camera_is_appended_without_a_double_full_stop():
    plan = ProductionPlan.model_validate({
        "plan_id": "p", "project_id": "proj_cam", "title": "t", "concept": "c",
        "scenes": [{"id": "scene_01", "order": 1, "duration_sec": 4, "visual_prompt": "A calm forest. ",
                    "camera": "slow dolly in", "narration": ""}],
        "audio": {"music_prompt": ""}, "thumbnail": {"prompt": "p"},
    })
    assert plan_to_timeline(plan).tracks.video_main[0].prompt == "A calm forest. Camera: slow dolly in"


def test_plan_lengths_are_scaled_to_the_requested_length():
    from api.showrunner import GeneratePlanRequest, normalize_plan

    raw = {"title": "t", "scenes": [{"duration_sec": 2, "visual_prompt": "v", "camera": "static", "narration": "Hello there.",
                                     "requires_3d": False, "requires_sim": False}],
           "audio": {"music_prompt": ""}, "thumbnail": {"prompt": "p"}}
    plan = normalize_plan(raw, GeneratePlanRequest(concept="c", target_duration_sec=4), "ollama")
    assert plan.scenes[0].duration_sec == 4.0
    close = normalize_plan({**raw, "scenes": [{**raw["scenes"][0], "duration_sec": 3.8}]},
                           GeneratePlanRequest(concept="c", target_duration_sec=4), "ollama")
    assert close.scenes[0].duration_sec == 3.8
    two = normalize_plan({**raw, "scenes": [raw["scenes"][0], raw["scenes"][0]]},
                         GeneratePlanRequest(concept="c", target_duration_sec=4, scene_count=1), "ollama")
    assert [s.duration_sec for s in two.scenes] == [4.0]


def test_llm_schema_requires_narration_text():
    from api.showrunner import LLM_PLAN_SCHEMA

    scene = LLM_PLAN_SCHEMA["properties"]["scenes"]["items"]
    assert "narration" in scene["required"]
    assert scene["properties"]["narration"]["minLength"] > 0


def test_llm_schema_constrains_voice_to_kokoro_ids():
    from api.showrunner import LLM_PLAN_SCHEMA, GeneratePlanRequest, normalize_plan
    from providers.llm import strict_schema
    from workers.audio_worker import DEFAULT_VOICE, KOKORO_VOICES

    voice = LLM_PLAN_SCHEMA["properties"]["audio"]["properties"]["voice"]
    assert voice["enum"] == list(KOKORO_VOICES) and DEFAULT_VOICE in KOKORO_VOICES
    assert len(set(KOKORO_VOICES)) == len(KOKORO_VOICES)
    assert None in strict_schema(LLM_PLAN_SCHEMA)["properties"]["audio"]["properties"]["voice"]["enum"]
    assert None not in voice["enum"]  # the original schema is not mutated

    scene = {"duration_sec": 4, "visual_prompt": "a fox", "camera": "static", "narration": "A fox walks by.",
             "requires_3d": False, "requires_sim": False}
    req = GeneratePlanRequest(concept="c", target_duration_sec=4)

    def voice_for(raw_voice):
        raw = {"title": "t", "scenes": [scene], "thumbnail": {"prompt": "p"},
               "audio": {"voice": raw_voice, "music_prompt": "m"}}
        return normalize_plan(raw, req, "ollama").audio.voice

    assert voice_for("bm_george") == "bm_george"
    assert voice_for("calm male narrator") == DEFAULT_VOICE  # free text falls back
    assert voice_for(None) == DEFAULT_VOICE
    assert voice_for("ff_siwis") == "ff_siwis"  # well-formed ids for other languages still pass


def test_finished_render_is_saved_to_the_project(client, monkeypatch):
    monkeypatch.setenv("OPENAUTEUR_MOCK_DELAY", "0.3")  # keep the job running while the user's edit is saved (a fast machine finished first)
    plan = client.post("/api/plan/generate", json={"concept": "Saved render", "scene_count": 1,
                                                   "project_id": "proj_saved"}).json()["plan"]
    started = client.post("/api/plan/approve", json={"plan": plan}).json()
    # Meanwhile the user saves an edit (renames the project) without the job's results.
    edited = dict(started["timeline"], title="My edit")
    assert client.put("/api/projects/proj_saved", json=edited).status_code == 200
    with client.websocket_connect(started["ws_url"]) as ws:
        assert _drain(ws)[-1]["status"] == "completed"
    saved = client.get("/api/projects/proj_saved").json()
    assert saved["title"] == "My edit"  # the user's edit survives
    assert all(c["status"] == "ready" for c in saved["tracks"]["video_main"])  # and so do the results


def test_merge_generated_keeps_edits_and_takes_media():
    from api.projects import merge_generated
    from models.timeline import Clip

    local = Timeline(project_id="p")
    local.tracks.video_main = [Clip(id="v", type="ai_video", start_sec=2, duration_sec=4, prompt="x")]
    local.tracks.overlay_text = [Clip(id="old_cap", type="caption", start_sec=0, duration_sec=1, text="a")]
    server = Timeline(project_id="p")
    server.tracks.video_main = [Clip(id="v", type="ai_video", start_sec=0, duration_sec=4, prompt="x",
                                     status="ready", source_path="p/generated/v.mp4")]
    merged = merge_generated(local, server)
    v = merged.tracks.video_main[0]
    assert (v.start_sec, v.status, v.source_path) == (2, "ready", "p/generated/v.mp4")
    assert merged.tracks.overlay_text == []  # captions follow the job
