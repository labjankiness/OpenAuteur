"""Prompt A8: platform presets + export settings (contract v1.4.0), first-run setup checks."""

import sys
import json
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from api import scheduler_bridge, setup_check
from api.paths import MEDIA_ROOT
from api.plan_builder import plan_to_timeline
from api.showrunner import GeneratePlanRequest, _user_prompt
from main import app
from models import ProductionPlan, Timeline
from models.presets import PRESETS, apply_preset
from models.settings import AppSettings
from models.timeline import SCHEMA_VERSION, ExportSettings
from renderer import ffmpeg_compiler

SHARED = Path(__file__).resolve().parents[2] / "shared"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(scheduler_bridge, "MOCK_TASK_DELAY_SEC", 0.0)
    with TestClient(app) as c:
        settings = c.get("/api/settings").json()
        settings["ollama_url"] = "http://127.0.0.1:9"
        settings["comfyui_url"] = "http://127.0.0.1:9"
        assert c.put("/api/settings", json=settings).status_code == 200
        yield c


def _example() -> dict:
    return json.loads((SHARED / "timeline_schema.json").read_text(encoding="utf-8"))


def _timeline_with_caption(text: str, **fields) -> Timeline:
    tl = Timeline.model_validate(_example())
    tl.tracks.overlay_text = [
        tl.tracks.video_main[0].model_copy(update={"id": "cap", "type": "caption", "text": text, "source_path": None})
    ]
    for key, value in fields.items():
        setattr(tl, key, value)
    return tl


def _build(tl: Timeline, tmp_path: Path, encoder: str = "libx264") -> ffmpeg_compiler.CompilePlan:
    return ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", encoder, tmp_path, tmp_path,
                                                Path("font.ttf"))


# --------------------------------------------------------------------------- contract
def test_preset_table_matches_shared_file():
    shared = json.loads((SHARED / "platform_presets.json").read_text(encoding="utf-8"))
    assert shared["schema_version"] == SCHEMA_VERSION == "1.4.0"
    assert shared["presets"] == PRESETS
    for preset in PRESETS:
        ExportSettings.model_validate(preset["export_settings"])


def test_v1_3_project_loads_with_preset_defaults(client):
    from api.projects import TIMELINE_FILE

    tl = _example()
    tl.update(project_id="v13_project", schema_version="1.3.0")
    for key in ("platform_preset", "target_duration_sec", "caption_style", "export_settings"):
        tl.pop(key)
    tl["tracks"]["video_main"][0].pop("gen_overrides")
    folder = MEDIA_ROOT / "v13_project"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / TIMELINE_FILE).write_text(json.dumps(tl), encoding="utf-8")
    loaded = client.get("/api/projects/v13_project").json()
    assert loaded["schema_version"] == SCHEMA_VERSION
    assert loaded["platform_preset"] == "custom" and loaded["caption_style"] == "standard"
    assert loaded["target_duration_sec"] is None
    assert loaded["export_settings"] == ExportSettings().model_dump(mode="json")
    assert loaded["tracks"]["video_main"][0]["gen_overrides"] is None


def test_gen_overrides_round_trip_and_validate():
    tl = _example()
    tl["tracks"]["video_main"][0]["gen_overrides"] = {"model": "wan.safetensors", "seed": 7, "steps": 20, "cfg": 5.5}
    clip = Timeline.model_validate(tl).tracks.video_main[0]
    assert clip.gen_overrides is not None and clip.gen_overrides.seed == 7
    tl["tracks"]["video_main"][0]["gen_overrides"]["steps"] = 0
    with pytest.raises(ValueError):
        Timeline.model_validate(tl)


def test_apply_preset_sets_frame_length_captions_and_export():
    tl = Timeline()
    apply_preset(tl, "tiktok")
    assert (tl.aspect_ratio, tl.caption_style, tl.target_duration_sec) == ("9:16", "bold_centered", 30.0)
    assert tl.export_settings.max_duration_sec == 180
    assert (tl.export_settings.thumbnail_width, tl.export_settings.thumbnail_height) == (1080, 1920)
    apply_preset(tl, "youtube")
    assert (tl.aspect_ratio, tl.caption_style, tl.export_settings.max_duration_sec) == ("16:9", "standard", None)
    assert (tl.export_settings.thumbnail_width, tl.export_settings.thumbnail_height) == (1280, 720)
    tl.export_settings.resolution = "2160p"
    apply_preset(tl, "custom")  # hand-picked settings are kept
    assert tl.platform_preset == "custom" and tl.export_settings.resolution == "2160p"


# --------------------------------------------------------------------------- showrunner + approval
def test_platform_hint_in_showrunner_prompt():
    short = _user_prompt(GeneratePlanRequest(concept="cats", aspect_ratio="9:16", platform_preset="youtube_shorts"))
    assert "YouTube Shorts" in short and "first 2 seconds" in short
    assert "YouTube video" in _user_prompt(GeneratePlanRequest(concept="cats", platform_preset="youtube"))
    assert "This is" not in _user_prompt(GeneratePlanRequest(concept="cats"))


def test_generate_carries_platform_preset(client):
    res = client.post("/api/plan/generate", json={"concept": "a cat", "aspect_ratio": "9:16", "platform_preset": "tiktok"})
    assert res.status_code == 200
    assert res.json()["plan"]["platform_preset"] == "tiktok"


def test_plan_preset_sets_timeline_export_settings():
    plan = ProductionPlan.model_validate({
        "plan_id": "p", "project_id": "proj_preset", "aspect_ratio": "9:16", "platform_preset": "instagram_reels",
        "scenes": [{"id": "s1", "order": 1, "duration_sec": 5, "visual_prompt": "v"}],
    })
    tl = plan_to_timeline(plan)
    assert tl.platform_preset == "instagram_reels" and tl.caption_style == "bold_centered"
    assert tl.export_settings.max_duration_sec == 180 and tl.target_duration_sec == 5
    custom = ExportSettings(resolution="720p", loudness_lufs=None)
    tl = plan_to_timeline(plan, export_settings=custom, caption_style="standard")
    assert tl.export_settings == custom and tl.caption_style == "standard"


def test_approve_uses_the_editors_export_settings(client):
    plan = client.post("/api/plan/generate", json={"concept": "x", "platform_preset": "youtube"}).json()["plan"]
    es = ExportSettings(resolution="2160p").model_dump(mode="json")
    started = client.post("/api/plan/approve", json={"plan": plan, "export_settings": es, "caption_style": "bold_centered"}).json()
    assert started["timeline"]["export_settings"]["resolution"] == "2160p"
    assert started["timeline"]["caption_style"] == "bold_centered"
    assert started["timeline"]["platform_preset"] == "youtube"


# --------------------------------------------------------------------------- renderer
def test_default_export_is_high_profile_aac_48k_and_loudness_normalised(tmp_path):
    plan = _build(Timeline.model_validate(_example()), tmp_path)
    args = plan.args
    assert args[args.index("-profile:v") + 1] == "high"
    assert args[args.index("-b:a") + 1] == "192k" and args[args.index("-ar") + 1] == "48000"
    assert "loudnorm=I=-14:TP=-1:LRA=11,aresample=48000[aout]" in plan.filter_script
    assert "color=c=black:s=1920x1080" in plan.filter_script


def test_export_settings_are_honoured(tmp_path):
    tl = Timeline.model_validate(_example())
    tl.export_settings = ExportSettings(resolution="2160p", h264_profile="main", video_bitrate_kbps=40000,
                                        audio_bitrate_kbps=320, audio_sample_rate=44100, loudness_lufs=None)
    tl.tracks.video_main[0].transform.x = 100
    tl.tracks.video_main[0].source_path = "clip.png"
    (tmp_path / "clip.png").write_bytes(b"png")
    plan = _build(tl, tmp_path, "h264_nvenc")
    args = plan.args
    assert "color=c=black:s=3840x2160" in plan.filter_script
    assert args[args.index("-profile:v") + 1] == "main"
    assert args[args.index("-b:v") + 1] == "40000k" and args[args.index("-maxrate") + 1] == "60000k"
    assert "-cq" not in args  # target bitrate replaces constant quality
    assert args[args.index("-b:a") + 1] == "320k" and args[args.index("-ar") + 1] == "44100"
    assert "loudnorm" not in plan.filter_script and "aresample=44100[aout]" in plan.filter_script
    assert "(100)*2" in plan.filter_script  # 1080p transform units scaled to 4K


def test_vertical_output_size():
    assert ffmpeg_compiler.output_size("9:16", "1080p") == (1080, 1920)
    assert ffmpeg_compiler.output_size("16:9", "720p") == (1280, 720)
    assert ffmpeg_compiler.output_size("1:1", "1440p") == (1440, 1440)


def test_bold_centered_captions_wrap_inside_the_safe_zone(tmp_path):
    text = "this caption is far too long to fit on a single line of a phone screen"
    plan = _build(_timeline_with_caption(text, aspect_ratio="9:16", caption_style="bold_centered"), tmp_path)
    lines = list(plan.text_files.values())
    assert len(lines) > 1 and " ".join(lines) == text
    assert all(len(line) <= 18 for line in lines)
    assert "borderw=" in plan.filter_script and "boxcolor" not in plan.filter_script
    assert "x='w*0.45-text_w/2" in plan.filter_script and "y='h*0.7-" in plan.filter_script

    standard = _build(_timeline_with_caption(text, aspect_ratio="9:16"), tmp_path)
    assert list(standard.text_files.values()) == [text] and "boxcolor=black@0.55" in standard.filter_script


def test_too_long_for_the_platform_warns(tmp_path):
    tl = Timeline.model_validate(_example())
    apply_preset(tl, "youtube_shorts")
    tl.tracks.video_main[0].duration_sec = 200
    warnings = _build(tl, tmp_path).warnings
    assert any("at most 180 s" in w for w in warnings)
    tl.tracks.video_main[0].duration_sec = 60
    assert not _build(tl, tmp_path).warnings


def test_thumbnail_args_scale_crop():
    args = ffmpeg_compiler.thumbnail_args("ffmpeg", Path("a.png"), Path("b.png"), 1280, 720)
    assert "scale=w=1280:h=720:force_original_aspect_ratio=increase,crop=1280:720" in args
    assert args[-1] == "b.png" and "-frames:v" in args


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg not installed")
def test_fit_thumbnail_with_real_ffmpeg(tmp_path):
    src = tmp_path / "thumb.png"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=1024x1024",
                    "-frames:v", "1", str(src)], check=True)
    out = ffmpeg_compiler.fit_thumbnail(src, 1280, 720, shutil.which("ffmpeg"))
    assert out is not None and out.name == "thumb_1280x720.png"
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(out)], capture_output=True, text=True)
    assert "1280x720" in probe.stderr


# --------------------------------------------------------------------------- first-run checks
def test_required_models_from_bundled_workflows():
    from workers.visual_worker import DEFAULT_IMAGE_WORKFLOW, DEFAULT_VIDEO_WORKFLOW

    video = setup_check.required_models(json.loads(DEFAULT_VIDEO_WORKFLOW.read_text(encoding="utf-8")))
    assert ("diffusion_models", "wan2.1_t2v_1.3B_fp16.safetensors") in video
    assert ("text_encoders", "umt5_xxl_fp8_e4m3fn_scaled.safetensors") in video
    assert ("vae", "wan_2.1_vae.safetensors") in video
    image = setup_check.required_models(json.loads(DEFAULT_IMAGE_WORKFLOW.read_text(encoding="utf-8")))
    assert image == [("checkpoints", "flux1-schnell-fp8.safetensors")]
    assert setup_check.required_models({"1": {"inputs": {"ckpt_name": "{{MODEL}}"}}}) == []


def test_ollama_model_name_matching():
    assert setup_check.model_installed("qwen2.5:7b", ["qwen2.5:7b", "llama3:latest"])
    assert setup_check.model_installed("llama3", ["llama3:latest"])
    assert not setup_check.model_installed("qwen2.5:14b", ["qwen2.5:7b"])


def test_setup_check_reports_whats_missing():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3:latest"}]})
        if request.url.path == "/models/diffusion_models":
            return httpx.Response(200, json=["wan\\wan2.1_t2v_1.3B_fp16.safetensors"])  # sub-folder, Windows slash
        if request.url.path.startswith("/models/"):
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    import asyncio

    async def run() -> dict:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await setup_check.setup_check(
                # Pin the image model: the default depends on the detected GPU (a box without one picks SDXL-Lightning).
                AppSettings(ollama_model="qwen2.5:7b", model_choices={"image": "flux_schnell_fp8"}), True, client)

    result = asyncio.run(run())
    assert result["ollama"]["reachable"] and not result["ollama"]["model_installed"]
    assert result["ollama"]["models"] == ["llama3:latest"]
    missing = {(m["folder"], m["file"]) for m in result["comfyui_models"]["missing"]}
    assert result["comfyui_models"]["checked"]
    assert ("diffusion_models", "wan2.1_t2v_1.3B_fp16.safetensors") not in missing
    assert ("vae", "wan_2.1_vae.safetensors") in missing
    assert ("checkpoints", "flux1-schnell-fp8.safetensors") in missing
    assert set(result["packages"]) == set(setup_check.AUDIO_PACKAGES)
    # The install hint names this backend's own Python (the desktop app has its own environment).
    assert sys.executable in result["packages_install"]
    assert "requirements-ai.txt" in result["packages_install"]


def test_status_setup_section(client):
    body = client.get("/api/status?setup=true").json()
    assert body["setup"]["ollama"]["reachable"] is False
    assert body["setup"]["comfyui_models"]["checked"] is False
    assert "found" in body["setup"]["ffmpeg"]
    assert "setup" not in client.get("/api/status").json()
