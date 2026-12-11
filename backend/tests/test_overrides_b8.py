"""Prompt B8: per-clip ``gen_overrides`` (model / seed / steps / cfg) reach the ComfyUI workflow. ComfyUI is mocked."""

import asyncio
import json

import httpx
import pytest

from core import gpu_scheduler, paths
from models.settings import AppSettings
from models.timeline import Clip, GenOverrides, Timeline
from workers import visual_worker
from workers.base import GeneratedMedia, WorkerUnavailable


def comfy(seen, models=None, loras=(visual_worker.FAST_VIDEO_LORA,)):
    models = models or {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(200, json={})
        if path == "/models/loras":
            return httpx.Response(200, json=list(loras))
        if path.startswith("/models/"):
            folder = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json=models[folder]) if folder in models else httpx.Response(404)
        if path == "/prompt":
            seen["workflow"] = json.loads(request.content)["prompt"]
            return httpx.Response(200, json={"prompt_id": "p1"})
        if path == "/history/p1":
            return httpx.Response(200, json={"p1": {"status": {"completed": True}, "outputs": {
                "9": {"images": [{"filename": "o.mp4", "subfolder": "", "type": "output"}]}}}})
        if path == "/view":
            return httpx.Response(200, content=b"x")
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def video(tmp_path, seen, overrides, options=None, **kw):
    return asyncio.run(visual_worker.generate_video(
        "a fox", 2.0, "16:9", tmp_path / "v", "http://comfy", client=comfy(seen, **kw), overrides=overrides,
        options=options))


def test_seed_steps_cfg_reach_the_fast_wan_graph(tmp_path):
    seen = {}
    media = video(tmp_path, seen, GenOverrides(seed=1234, steps=6, cfg=2.5))
    wf = seen["workflow"]
    assert wf["3"]["inputs"]["seed"] == 1234 and wf["3"]["inputs"]["steps"] == 6 and wf["3"]["inputs"]["cfg"] == 2.5
    assert media.seed == 1234


def test_null_overrides_keep_the_workflow_values_and_report_the_random_seed(tmp_path):
    seen = {}
    media = video(tmp_path, seen, GenOverrides())
    wf = seen["workflow"]
    assert (wf["3"]["inputs"]["steps"], wf["3"]["inputs"]["cfg"]) == (8, 1.0)  # fast preset defaults
    assert isinstance(media.seed, int) and wf["3"]["inputs"]["seed"] == media.seed
    media2 = video(tmp_path, seen, None)
    assert isinstance(media2.seed, int)


def test_same_seed_gives_the_same_workflow(tmp_path):
    a, b = {}, {}
    video(tmp_path, a, GenOverrides(seed=5))
    video(tmp_path, b, GenOverrides(seed=5))
    assert a["workflow"] == b["workflow"]


def test_quality_wan_template_takes_steps_and_cfg(tmp_path):
    seen = {}
    video(tmp_path, seen, GenOverrides(steps=12, cfg=4.0), loras=())  # no LoRA -> quality graph
    wf = seen["workflow"]
    assert (wf["3"]["inputs"]["steps"], wf["3"]["inputs"]["cfg"]) == (12, 4.0)


def test_ltx_and_wan22_advanced_samplers_follow_steps_and_split(tmp_path):
    from core import model_catalog

    settings = AppSettings(model_choices={"video": "ltxv_2b_distilled"})
    gpu = {"backend": "cuda", "devices": [{"id": "cuda:0", "name": "GPU", "memory_gb": 16.0, "runtime": "cuda"}]}
    opts = visual_worker.video_options_from_settings(settings, model_catalog.build_profile(settings, gpu))
    seen = {}
    video(tmp_path, seen, GenOverrides(steps=5, cfg=1.5, seed=9), options=opts)
    wf = seen["workflow"]
    assert wf["71"]["inputs"]["steps"] == 5 and wf["3"]["inputs"]["cfg"] == 1.5 and wf["3"]["inputs"]["noise_seed"] == 9

    graph = visual_worker.load_workflow(None, visual_worker.WORKFLOW_DIR / "wan22_t2v_14b_fast_api.json")
    patched = visual_worker.apply_sampler_overrides(graph, {"steps": 6, "cfg": 2.0})
    samplers = [n for n in patched.values() if n["class_type"] == "KSamplerAdvanced"]
    assert len(samplers) == 2 and all(n["inputs"]["steps"] == 6 and n["inputs"]["cfg"] == 2.0 for n in samplers)
    opts = visual_worker.video_options_with_overrides(visual_worker.VideoOptions(), GenOverrides(steps=6))
    assert visual_worker.sampler_values(opts, "fast")["SPLIT_STEP"] == 3
    assert graph["57"]["inputs"]["end_at_step"] == "{{SPLIT_STEP}}"  # the original template is untouched


def test_flux_image_template_takes_every_override(tmp_path):
    seen = {}
    models = {"checkpoints": ["flux1-dev-fp8.safetensors", "flux1-schnell-fp8.safetensors"]}
    media = asyncio.run(visual_worker.generate_image(
        "a fox", "16:9", tmp_path / "i", "http://comfy", client=comfy(seen, models),
        overrides=GenOverrides(model="flux1-dev-fp8.safetensors", seed=42, steps=20, cfg=1.0)))
    wf = seen["workflow"]
    assert wf["30"]["inputs"]["ckpt_name"] == "flux1-dev-fp8.safetensors"
    assert (wf["31"]["inputs"]["seed"], wf["31"]["inputs"]["steps"]) == (42, 20)
    assert media.seed == 42


def test_model_not_listed_fails_the_clip(tmp_path):
    seen = {}
    with pytest.raises(visual_worker.ModelNotInstalled, match="model not installed: nope.safetensors"):
        asyncio.run(visual_worker.generate_image(
            "a fox", "16:9", tmp_path / "i", "http://comfy",
            client=comfy(seen, {"checkpoints": ["flux1-schnell-fp8.safetensors"]}),
            overrides=GenOverrides(model="nope.safetensors")))
    assert "workflow" not in seen  # never queued
    with pytest.raises(WorkerUnavailable, match="not installed"):  # folder listing unavailable -> not installed
        asyncio.run(visual_worker.generate_image("a fox", "16:9", tmp_path / "i", "http://comfy",
                                                 client=comfy(seen), overrides=GenOverrides(model="x.safetensors")))


def test_wan_video_model_override_uses_the_unet_folder_and_gguf_switches_the_loader(tmp_path):
    seen = {}
    video(tmp_path, seen, GenOverrides(model="wan2.1_t2v_1.3B_bf16.safetensors"),
          models={"diffusion_models": ["wan2.1_t2v_1.3B_bf16.safetensors"]})
    assert seen["workflow"]["37"]["inputs"]["unet_name"] == "wan2.1_t2v_1.3B_bf16.safetensors"
    video(tmp_path, seen, GenOverrides(model="wan-q4.gguf"), models={"unet_gguf": ["wan-q4.gguf"]})
    node = seen["workflow"]["37"]
    assert node["class_type"] == "UnetLoaderGGUF" and node["inputs"]["unet_name"] == "wan-q4.gguf"
    assert "weight_dtype" not in node["inputs"]
    with pytest.raises(visual_worker.ModelNotInstalled):
        video(tmp_path, seen, GenOverrides(model="missing.safetensors"), models={"diffusion_models": []})
    with pytest.raises(visual_worker.ModelNotInstalled, match="ComfyUI-GGUF"):  # no unet_gguf listing at all
        video(tmp_path, seen, GenOverrides(model="wan-q4.gguf"), models={"unet": ["wan-q4.gguf"]})


def test_two_loader_workflows_refuse_a_single_model(tmp_path):
    graph = visual_worker.load_workflow(None, visual_worker.WORKFLOW_DIR / "wan22_t2v_14b_fast_api.json")
    with pytest.raises(WorkerUnavailable, match="loads 2 models"):
        asyncio.run(visual_worker.apply_model_override(visual_worker.ComfyUIClient("http://c", comfy({})), graph, "x.safetensors"))


# --------------------------------------------------------------------------- scheduler wiring
def test_local_workers_pass_the_clips_overrides_and_scheduler_records_the_seed(monkeypatch, tmp_path):
    captured = {}

    async def fake_video(prompt, duration, aspect, stem, url, *args, **kw):
        captured["overrides"] = kw.get("overrides")
        return GeneratedMedia(tmp_path / "x.mp4", None, "fast", 777)

    monkeypatch.setattr(visual_worker, "generate_video", fake_video)
    monkeypatch.setattr(gpu_scheduler, "resolve_ffprobe", lambda *_: type("R", (), {"path": None})())
    workers = gpu_scheduler.LocalWorkers(AppSettings(), {"models": {"video": {"id": "wan21_1_3b"}, "upscale": {"id": "ffmpeg_lanczos"}}, "video_resolution": "480p"})
    clip = Clip(id="c1", type="ai_video", start_sec=0, duration_sec=2, prompt="p", gen_overrides=GenOverrides(steps=9))
    ctx = gpu_scheduler.TaskContext(Timeline(project_id="t"), "cuda:0", tmp_path, {})
    asyncio.run(workers.visual(clip, ctx, None))
    assert captured["overrides"].steps == 9 and ctx.used_seed == 777


def test_pro_clip_gets_its_used_seed_back_but_plain_clips_stay_random(tmp_path, monkeypatch):
    from test_lane_b import make_timeline

    class Fake:
        async def visual(self, clip, ctx, condition_dir):
            ctx.used_seed = 321
            return tmp_path / "out.mp4"

    tl = make_timeline()
    pro = next(c for _n, clips in tl.tracks.by_name() for c in clips if c.type == "ai_video")
    pro.gen_overrides = GenOverrides(steps=10)
    sched = gpu_scheduler.GPUScheduler.__new__(gpu_scheduler.GPUScheduler)
    sched.workers = Fake()
    monkeypatch.setattr(paths, "relative_media_path", lambda p: str(p))
    ctx = gpu_scheduler.TaskContext(tl, "cuda:0", tmp_path, {})
    state = type("S", (), {"pass_dirs": {}})()
    task = gpu_scheduler.Task(id=f"visual:{pro.id}", stage="visual", clip_id=pro.id)
    asyncio.run(sched._execute(task, ctx, state))
    assert pro.gen_overrides.seed == 321 and pro.gen_overrides.steps == 10
    pro.gen_overrides = None
    asyncio.run(sched._execute(task, ctx, state))
    assert pro.gen_overrides is None
