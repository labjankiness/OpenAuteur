"""Prompt B9: upscale AI clips to the export resolution (ComfyUI upscale model or the GPU-free exporter fallback)."""

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from api import setup_check
from core import gpu_scheduler, model_catalog, paths
from models.settings import AppSettings
from models.timeline import Clip, Timeline
from renderer import ffmpeg_compiler
from workers import visual_worker
from workers.base import GeneratedMedia, probe_video_size

ESRGAN = "RealESRGAN_x4plus.safetensors"
MODEL = model_catalog.models_by_id()["realesrgan_x4plus"]


def comfy(seen, installed=(ESRGAN,), alive=True):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(200 if alive else 503, json={})
        if path == "/models/upscale_models":
            return httpx.Response(200, json=list(installed))
        if path == "/upload/image":
            seen["uploaded"] = True
            return httpx.Response(200, json={"name": "in_clip.mp4", "subfolder": "", "type": "input"})
        if path == "/prompt":
            seen["workflow"] = json.loads(request.content)["prompt"]
            return httpx.Response(200, json={"prompt_id": "p1"})
        if path == "/history/p1":
            return httpx.Response(200, json={"p1": {"status": {"completed": True}, "outputs": {
                "7": {"images": [{"filename": "up.mp4", "subfolder": "", "type": "output"}]}}}})
        if path == "/view":
            return httpx.Response(200, content=b"UP")
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# --------------------------------------------------------------------------- sizes
def test_upscale_target_covers_the_export_frame_and_skips_big_clips():
    # Wan 832x480 -> 1080p: scale by 1080/480 = 2.25 -> 1872x1080 (covers 1920 wide? no: factor is max of both)
    assert visual_worker.upscale_target((832, 480), (1920, 1080)) == (1920, 1108)
    assert visual_worker.upscale_target((480, 832), (1080, 1920)) == (1108, 1920)
    assert visual_worker.upscale_target((1920, 1080), (1920, 1080)) is None  # already there
    assert visual_worker.upscale_target((2560, 1440), (1920, 1080)) is None  # larger: skipped
    assert visual_worker.upscale_target((1920, 800), (1920, 1080)) == (2592, 1080)  # short side short -> grows
    assert visual_worker.upscale_target(None, (1920, 1080)) is None


def test_upscale_target_results_are_even_and_cover():
    for size in [(832, 480), (624, 624), (352, 640), (641, 361)]:
        for target in [(1920, 1080), (1080, 1920), (1080, 1080), (3840, 2160)]:
            out = visual_worker.upscale_target(size, target)
            if out:
                assert out[0] % 2 == 0 and out[1] % 2 == 0 and out[0] >= target[0] and out[1] >= target[1]


# --------------------------------------------------------------------------- ComfyUI workflow
def test_bundled_upscale_graphs_load_exactly_the_catalog_file():
    for name in MODEL["workflows"].values():
        wf = visual_worker.load_workflow(None, visual_worker.WORKFLOW_DIR / name)
        assert ("upscale_models", ESRGAN) in setup_check.required_models(wf)
        classes = {n["class_type"] for n in wf.values()}
        assert {"UpscaleModelLoader", "ImageUpscaleWithModel", "ImageScale"} <= classes


def test_video_upscale_runs_the_graph_and_downloads_the_result(tmp_path):
    seen = {}
    src = tmp_path / "gen.mp4"
    src.write_bytes(b"V")
    out = asyncio.run(visual_worker.upscale_media(src, tmp_path / "gen_up", "http://comfy", MODEL, (1920, 1108), True,
                                                  client=comfy(seen)))
    assert out == tmp_path / "gen_up.mp4" and out.read_bytes() == b"UP"
    wf = seen["workflow"]
    assert seen["uploaded"] and wf["1"]["class_type"] == "LoadVideo" and wf["1"]["inputs"]["file"] == "in_clip.mp4"
    assert wf["3"]["inputs"]["model_name"] == ESRGAN
    assert (wf["5"]["inputs"]["width"], wf["5"]["inputs"]["height"]) == (1920, 1108)
    assert wf["7"]["inputs"]["filename_prefix"] == "openauteur/gen_up"


def test_image_upscale_uses_the_image_graph(tmp_path):
    seen = {}
    src = tmp_path / "gen.png"
    src.write_bytes(b"I")
    out = asyncio.run(visual_worker.upscale_media(src, tmp_path / "gen_up", "http://comfy", MODEL, (1920, 1080), False,
                                                  client=comfy(seen)))
    assert out is not None and seen["workflow"]["1"]["class_type"] == "LoadImage"


def test_missing_upscale_model_returns_none_without_queueing(tmp_path):
    seen = {}
    src = tmp_path / "gen.mp4"
    src.write_bytes(b"V")
    assert asyncio.run(visual_worker.upscale_media(src, tmp_path / "u", "http://comfy", MODEL, (1920, 1080), True,
                                                   client=comfy(seen, installed=["other.pth"]))) is None
    assert "workflow" not in seen
    # The built-in FFmpeg scaler has no ComfyUI model at all.
    ffmpeg_model = model_catalog.models_by_id()["ffmpeg_lanczos"]
    assert visual_worker.upscale_model_file(ffmpeg_model) is None
    assert asyncio.run(visual_worker.upscale_media(src, tmp_path / "u", "http://comfy", ffmpeg_model, (1920, 1080), True,
                                                   client=comfy(seen))) is None


# --------------------------------------------------------------------------- scheduler wiring
def make_workers(monkeypatch, choice, size):
    monkeypatch.setattr(gpu_scheduler, "resolve_ffprobe", lambda *_: type("R", (), {"path": "ffprobe"})())
    import workers.base as base

    monkeypatch.setattr(base, "probe_video_size", lambda path, ffprobe: size)
    settings = AppSettings(model_choices={"upscale": choice} if choice else {})
    profile = model_catalog.build_profile(settings, {"backend": "cuda", "devices": [
        {"id": "cuda:0", "name": "GPU", "memory_gb": 16.0, "runtime": "cuda"}]})
    return gpu_scheduler.LocalWorkers(settings, profile)


def test_default_choice_keeps_the_generated_file(monkeypatch, tmp_path):
    workers = make_workers(monkeypatch, None, (832, 480))
    ctx = gpu_scheduler.TaskContext(Timeline(project_id="t"), "cuda:0", tmp_path, {})
    clip = Clip(id="c", type="ai_video", start_sec=0, duration_sec=2, prompt="p")
    src = tmp_path / "g.mp4"
    assert asyncio.run(workers._upscale(clip, ctx, src)) == src and ctx.original_path is None


def test_chosen_upscale_model_replaces_the_source_and_keeps_the_original(monkeypatch, tmp_path):
    calls = {}

    async def fake_upscale(src, out_stem, url, model, target, is_video, client=None):
        calls.update(target=target, is_video=is_video, model=model["id"])
        return out_stem.with_suffix(".mp4")

    monkeypatch.setattr(visual_worker, "upscale_media", fake_upscale)
    workers = make_workers(monkeypatch, "realesrgan_x4plus", (832, 480))
    tl = Timeline(project_id="t")
    ctx = gpu_scheduler.TaskContext(tl, "cuda:0", tmp_path, {})
    clip = Clip(id="c", type="ai_video", start_sec=0, duration_sec=2, prompt="p")
    src = tmp_path / "g.mp4"
    out = asyncio.run(workers._upscale(clip, ctx, src))
    assert out == tmp_path / "g_up.mp4" and ctx.original_path == src
    assert calls == {"target": (1920, 1108), "is_video": True, "model": "realesrgan_x4plus"}
    # 9:16 export at 2160p
    tl.aspect_ratio = "9:16"
    tl.export_settings.resolution = "2160p"
    workers = make_workers(monkeypatch, "realesrgan_x4plus", (480, 832))
    asyncio.run(workers._upscale(clip, ctx, src))
    assert calls["target"] == (2216, 3840)


def test_clip_already_at_export_size_and_failures_are_not_upscaled(monkeypatch, tmp_path):
    async def boom(*a, **k):
        raise RuntimeError("ComfyUI exploded")

    monkeypatch.setattr(visual_worker, "upscale_media", boom)
    clip = Clip(id="c", type="ai_video", start_sec=0, duration_sec=2, prompt="p")
    src = tmp_path / "g.mp4"
    ctx = gpu_scheduler.TaskContext(Timeline(project_id="t"), "cuda:0", tmp_path, {})
    assert asyncio.run(make_workers(monkeypatch, "realesrgan_x4plus", (1920, 1080))._upscale(clip, ctx, src)) == src
    assert asyncio.run(make_workers(monkeypatch, "realesrgan_x4plus", (832, 480))._upscale(clip, ctx, src)) == src  # failure
    assert ctx.original_path is None


def test_scheduler_records_the_original_on_the_clip(monkeypatch, tmp_path):
    class Fake:
        async def visual(self, clip, ctx, condition_dir):
            ctx.original_path = tmp_path / "gen.mp4"
            return tmp_path / "gen_up.mp4"

    sched = gpu_scheduler.GPUScheduler.__new__(gpu_scheduler.GPUScheduler)
    sched.workers = Fake()
    monkeypatch.setattr(paths, "relative_media_path", lambda p: p.name)
    tl = Timeline(project_id="t")
    tl.tracks.video_main = [Clip(id="c", type="ai_video", start_sec=0, duration_sec=2, prompt="p")]
    ctx = gpu_scheduler.TaskContext(tl, "cuda:0", tmp_path, {})
    task = gpu_scheduler.Task(id="visual:c", stage="visual", clip_id="c")
    asyncio.run(sched._execute(task, ctx, type("S", (), {"pass_dirs": {}})()))
    clip = tl.tracks.video_main[0]
    assert (clip.source_path, clip.source_original_path) == ("gen_up.mp4", "gen.mp4")
    # a later regenerate without upscaling clears the stale original
    ctx.original_path = None
    Fake.visual = lambda self, clip, ctx, cd: _async(tmp_path / "new.mp4")
    asyncio.run(sched._execute(task, ctx, type("S", (), {"pass_dirs": {}})()))
    assert (clip.source_path, clip.source_original_path) == ("new.mp4", None)


async def _async(value):
    return value


# --------------------------------------------------------------------------- first-run check
def test_setup_check_needs_the_upscale_model_only_when_chosen():
    def handler(request):
        if request.url.path.startswith("/models/"):
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    def missing(settings):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        result = asyncio.run(setup_check.comfyui_missing_models(settings, client))
        return {(m["workflow"], m["file"]) for m in result["missing"]}

    assert not any(wf == "upscale" for wf, _ in missing(AppSettings()))
    chosen = missing(AppSettings(model_choices={"upscale": "realesrgan_x4plus"}))
    assert ("upscale", ESRGAN) in chosen


# --------------------------------------------------------------------------- exporter fallback (GPU-free)
def _timeline_with_clip(tmp_path, name="clip.mp4", clip_type="ai_video"):
    if not (tmp_path / name).exists():
        (tmp_path / name).write_bytes(b"x")
    tl = Timeline(project_id="t")
    tl.tracks.video_main = [Clip(id="c", type=clip_type, start_sec=0, duration_sec=2, source_path=name, status="ready")]
    return tl


def test_small_ai_clips_get_lanczos_and_a_mild_sharpen_big_ones_do_not(tmp_path, monkeypatch):
    tl = _timeline_with_clip(tmp_path)

    def graph():
        plan = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path, None, "ffprobe")
        return next(line for line in plan.filter_script.splitlines() if line.startswith("[0:v]"))

    monkeypatch.setattr(ffmpeg_compiler, "probe_video_size", lambda *_: (832, 480))
    small = graph()
    assert "force_original_aspect_ratio=increase:flags=lanczos" in small and ffmpeg_compiler.UPSCALE_SHARPEN in small
    assert small.index("crop=1920:1080") < small.index("unsharp")
    monkeypatch.setattr(ffmpeg_compiler, "probe_video_size", lambda *_: (1920, 1108))  # already upscaled
    assert "unsharp" not in graph() and "flags=lanczos" in graph()
    monkeypatch.setattr(ffmpeg_compiler, "probe_video_size", lambda *_: None)  # no ffprobe: scale, never guess a sharpen
    assert "unsharp" not in graph()
    tl.tracks.video_main[0].type = "media_video"  # imported media keeps its picture untouched
    monkeypatch.setattr(ffmpeg_compiler, "probe_video_size", lambda *_: (320, 180))
    assert "unsharp" not in graph() and "lanczos" not in graph()


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg + ffprobe")
def test_fallback_filter_chain_runs_in_real_ffmpeg(tmp_path):
    src = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=208x120:r=8:d=1",
                    "-f", "lavfi", "-i", "sine=d=1", "-shortest", "-pix_fmt", "yuv420p",
                    str(src)], check=True)
    assert probe_video_size(src, shutil.which("ffprobe")) == (208, 120)
    assert probe_video_size(tmp_path / "missing.mp4", shutil.which("ffprobe")) is None
    assert probe_video_size(src, None) is None
    tl = _timeline_with_clip(tmp_path)
    tl.export_settings.resolution = "720p"
    events = []

    async def emit(event):
        events.append(event)

    out = asyncio.run(ffmpeg_compiler.compile_timeline(
        tl.model_dump(), tmp_path / "o.mp4", emit, shutil.which("ffmpeg"), "libx264", tmp_path, AppSettings()))
    assert probe_video_size(out, shutil.which("ffprobe")) == (1280, 720)


# --------------------------------------------------------------------------- the new clip fields survive merges
def test_merge_generated_keeps_original_path_and_the_seed_of_pro_clips():
    from api.projects import merge_generated
    from models.timeline import GenOverrides

    def tl(source, original, overrides):
        t = Timeline(project_id="t")
        t.tracks.video_main = [Clip(id="c", type="ai_video", start_sec=0, duration_sec=2, source_path=source,
                                    source_original_path=original, gen_overrides=overrides)]
        return t

    local = tl(None, None, GenOverrides(steps=12))
    server = tl("up.mp4", "gen.mp4", GenOverrides(steps=8, seed=99))
    clip = merge_generated(local, server).tracks.video_main[0]
    assert (clip.source_path, clip.source_original_path) == ("up.mp4", "gen.mp4")
    assert clip.gen_overrides.seed == 99 and clip.gen_overrides.steps == 12  # local edits stay
    plain = merge_generated(tl(None, None, None), server).tracks.video_main[0]
    assert plain.gen_overrides is None  # clips without overrides stay random
