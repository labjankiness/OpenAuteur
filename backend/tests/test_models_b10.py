"""Prompt B10: model catalog, hardware tiers, per-task model choice, model downloads. Everything is mocked."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from api import models_api, setup_check
from core import gpu_scheduler, model_catalog
from models.settings import AppSettings
from workers import visual_worker

REPO = Path(__file__).resolve().parents[2]
CATALOG = model_catalog.load_catalog()
MODELS = model_catalog.models_by_id()


def gpu(vram):
    return {"backend": "cuda", "devices": [{"id": "cuda:0", "name": "GPU", "memory_gb": vram, "runtime": "cuda"}]}


def profile(settings=None, vram=16.0):
    return model_catalog.build_profile(settings or AppSettings(), gpu(vram))


# --------------------------------------------------------------------------- catalog integrity
def test_catalog_tiers_cover_every_vram_size_and_defaults_are_valid():
    tiers = CATALOG["tiers"]
    assert [t["id"] for t in tiers] == ["6gb", "12gb", "16gb", "24gb", "48gb"]
    for low, high in zip(tiers, tiers[1:]):
        assert low["max_vram_gb"] == high["min_vram_gb"]  # no gaps, no overlaps
    assert tiers[0]["min_vram_gb"] == 0 and tiers[-1]["max_vram_gb"] is None
    for tier in tiers:
        assert set(tier["defaults"]) == set(model_catalog.TASKS)
        for task, model_id in tier["defaults"].items():
            model = MODELS[model_id]
            assert model["task"] == task and model.get("supported", True), (tier["id"], task)
    six = model_catalog.get_tier("6gb")
    assert "--lowvram" in six["comfyui_flags"] and six["video_resolution"] in {"360p", "480p"}
    assert six["unload_between_stages"] and six["audio_order"] == "after_visual"
    assert MODELS[six["defaults"]["captions"]]["engine_model"] in {"tiny", "base"}


def test_catalog_lists_the_models_the_prompt_asks_for_with_licences_and_sizes():
    for required in ("wan21_1_3b", "ltxv_2b_distilled", "wan22_5b", "wan21_14b_fp8", "wan21_14b_gguf", "wan22_14b_fp8",
                     "wan22_14b_gguf", "sdxl_turbo", "sdxl_lightning_4step", "flux_schnell_fp8", "flux_dev_fp8", "kokoro",
                     "f5_tts", "whisper_tiny", "whisper_small", "whisper_large_v3_turbo"):
        assert required in MODELS, required
    assert set(CATALOG["tasks"]) == set(model_catalog.TASKS)
    for model in MODELS.values():
        assert model["task"] in CATALOG["tasks"]
        assert model["license"]["commercial"] in {"yes", "limited", "no"} and model["license"]["name"]
        assert model["source"].startswith("https://")
        if model.get("files"):
            assert abs(sum(f["size_gb"] for f in model["files"]) - model["size_gb"]) < 0.06, model["id"]
            assert all(f["url"].startswith("https://huggingface.co/") for f in model["files"])
    # Non-commercial weights are flagged so the UI can warn before a monetised upload.
    assert {m for m, v in MODELS.items() if v["license"]["commercial"] == "no"} >= {
        "flux_dev_fp8", "f5_tts", "musicgen_small", "audiogen_medium"}


def test_every_comfyui_model_has_bundled_workflows_that_load_exactly_its_files():
    for model in MODELS.values():
        if model["engine"] != "comfyui" or not model.get("supported", True):
            continue
        listed = {(f.get("check_folder") or setup_check._alias(f["folder"]), f["file"]) for f in model["files"]}
        used = set()
        for name in model["workflows"].values():
            workflow = visual_worker.load_workflow(None, visual_worker.WORKFLOW_DIR / name)
            needed = set(setup_check.required_models(workflow))
            assert needed <= listed, (model["id"], name, needed - listed)
            used |= needed
        templated = {("loras", visual_worker.FAST_VIDEO_LORA)} if model["id"] == "wan21_1_3b" else set()
        assert listed - templated <= used, (model["id"], listed - used)


# --------------------------------------------------------------------------- tiers & profile
@pytest.mark.parametrize("vram,tier", [(None, "6gb"), (4.0, "6gb"), (6.0, "6gb"), (8.0, "12gb"), (12.0, "12gb"),
                                       (15.9, "16gb"), (20.0, "16gb"), (24.0, "24gb"), (32.0, "24gb"), (48.0, "48gb"), (96.0, "48gb")])
def test_tier_for_vram(vram, tier):
    assert model_catalog.tier_for_vram(vram)["id"] == tier


def test_profile_uses_tier_defaults_user_choices_and_forced_tier():
    p = profile(vram=6.0)
    assert p["tier"] == p["detected_tier"] == "6gb" and not p["tier_forced"]
    assert p["models"]["video"] == {"id": "wan21_1_3b", "source": "tier"}
    assert p["comfyui_flags"][0] == "--lowvram" and p["unload_llm_before_render"]

    chosen = profile(AppSettings(model_choices={"video": "ltxv_2b_distilled", "tts": "f5_tts", "image": "kokoro"}), 6.0)
    assert chosen["models"]["video"] == {"id": "ltxv_2b_distilled", "source": "choice"}
    assert chosen["models"]["tts"]["id"] == "kokoro"  # F5-TTS isn't wired yet: tier default
    assert chosen["models"]["image"]["id"] == "sdxl_lightning_4step"  # wrong task: tier default

    forced = profile(AppSettings(hardware_tier="24gb"), 16.0)
    assert forced["tier"] == "24gb" and forced["detected_tier"] == "16gb" and forced["tier_forced"]
    assert forced["models"]["video"]["id"] == "wan21_14b_fp8"

    warned = profile(AppSettings(model_choices={"video": "wan22_14b_fp8", "image": "flux_dev_fp8"}), 6.0)
    assert any("needs about 24 GB" in w for w in warned["warnings"])
    assert any("non-commercial" in w and "Flux.1 Dev" in w for w in warned["warnings"])


# --------------------------------------------------------------------------- visual worker picks the template per model
def _comfy(seen, loras=()):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(200, json={})
        if path == "/models/loras":
            return httpx.Response(200, json=list(loras))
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


def _video(tmp_path, seen, settings, vram=16.0, loras=(), duration=4.0, aspect="16:9"):
    opts = visual_worker.video_options_from_settings(settings, profile(settings, vram))
    return asyncio.run(visual_worker.generate_video("a fox", duration, aspect, tmp_path / "v", "http://comfy",
                                                    client=_comfy(seen, loras), seed=7, options=opts))


def test_ltx_video_uses_its_graph_fps_frame_rule_and_size_multiple(tmp_path):
    seen = {}
    media = _video(tmp_path, seen, AppSettings(model_choices={"video": "ltxv_2b_distilled"}), 6.0, aspect="1:1")
    wf = seen["workflow"]
    assert media.variant == "ltxv_2b_distilled:fast"
    assert wf["1"]["inputs"]["ckpt_name"] == "ltxv-2b-0.9.8-distilled-fp8.safetensors"
    latent = wf["40"]["inputs"]
    assert latent["width"] % 32 == 0 and latent["height"] % 32 == 0 and latent["width"] == 480  # 6 GB tier: 360p
    assert latent["length"] == 97 and (latent["length"] - 1) % 8 == 0  # 4 s at 24 fps, 8k+1
    assert wf["50"]["inputs"]["fps"] == 24 and wf["69"]["inputs"]["frame_rate"] == 24
    assert (wf["71"]["inputs"]["steps"], wf["3"]["inputs"]["cfg"]) == (8, 1.0)


def test_wan22_14b_splits_steps_between_experts_and_wan22_5b_uses_720p(tmp_path):
    seen = {}
    _video(tmp_path, seen, AppSettings(model_choices={"video": "wan22_14b_fp8"}), 48.0)
    wf = seen["workflow"]
    assert wf["57"]["inputs"]["end_at_step"] == 2 and wf["3"]["inputs"]["start_at_step"] == 2
    assert wf["57"]["inputs"]["steps"] == 4 and wf["57"]["inputs"]["noise_seed"] == 7
    assert (wf["40"]["inputs"]["width"], wf["40"]["inputs"]["height"]) == (1280, 720)  # 48 GB tier: 720p

    _video(tmp_path, seen, AppSettings(model_choices={"video": "wan22_5b"}, video_resolution="720p"), 16.0)
    wf = seen["workflow"]
    assert wf["37"]["inputs"]["unet_name"] == "wan2.2_ti2v_5B_fp16.safetensors"
    assert (wf["40"]["inputs"]["width"], wf["40"]["inputs"]["height"]) == (1280, 704)  # multiple of 32
    assert (wf["3"]["inputs"]["steps"], wf["3"]["inputs"]["cfg"]) == (20, 5.0) and wf["50"]["inputs"]["fps"] == 24


def test_14b_fast_falls_back_to_quality_without_its_lora(tmp_path):
    seen = {}
    media = _video(tmp_path, seen, AppSettings(model_choices={"video": "wan21_14b_fp8"}), 24.0)
    assert media.variant == "wan21_14b_fp8:quality" and "60" not in seen["workflow"]
    assert seen["workflow"]["3"]["inputs"]["steps"] == 30
    lora = "Wan21_T2V_14B_lightx2v_cfg_step_distill_lora_rank32.safetensors"
    media = _video(tmp_path, seen, AppSettings(model_choices={"video": "wan21_14b_fp8"}, video_steps=6), 24.0, loras=[lora])
    assert media.variant == "wan21_14b_fp8:fast" and seen["workflow"]["60"]["inputs"]["lora_name"] == lora
    assert (seen["workflow"]["3"]["inputs"]["steps"], seen["workflow"]["3"]["inputs"]["cfg"]) == (6, 1.0)


def test_default_model_keeps_b7_behaviour_and_6gb_tier_renders_360p(tmp_path):
    seen = {}
    media = _video(tmp_path, seen, AppSettings(), 6.0, loras=[visual_worker.FAST_VIDEO_LORA], aspect="9:16")
    assert media.variant == "fast" and seen["workflow"]["60"]["inputs"]["lora_name"] == visual_worker.FAST_VIDEO_LORA
    assert (seen["workflow"]["40"]["inputs"]["width"], seen["workflow"]["40"]["inputs"]["height"]) == (352, 640)
    _video(tmp_path, seen, AppSettings(video_resolution="480p"), 6.0, loras=[visual_worker.FAST_VIDEO_LORA], aspect="9:16")
    assert (seen["workflow"]["40"]["inputs"]["width"], seen["workflow"]["40"]["inputs"]["height"]) == (480, 832)


def test_image_model_choice_picks_its_graph_and_native_size(tmp_path):
    seen = {}
    asyncio.run(visual_worker.generate_image("a fox", "9:16", tmp_path / "i", "http://comfy", client=_comfy(seen),
                                             model=MODELS["sdxl_lightning_4step"], seed=3))
    wf = seen["workflow"]
    assert wf["30"]["inputs"]["ckpt_name"] == "sdxl_lightning_4step.safetensors"
    assert (wf["27"]["inputs"]["width"], wf["27"]["inputs"]["height"]) == (768, 1344)
    asyncio.run(visual_worker.generate_image("a fox", "16:9", tmp_path / "i", "http://comfy", client=_comfy(seen)))
    assert seen["workflow"]["30"]["inputs"]["ckpt_name"] == "flux1-schnell-fp8.safetensors"  # no model: as before


# --------------------------------------------------------------------------- audio models & LLM unload
def test_whisper_and_music_models_follow_the_choice(monkeypatch, tmp_path):
    from models.timeline import Clip
    from workers import audio_client

    calls = []

    async def fake_transcribe(path, device, model=None):
        calls.append(model)
        return []

    monkeypatch.setattr(audio_client, "transcribe_words", fake_transcribe)
    settings = AppSettings(model_choices={"captions": "whisper_large_v3_turbo"})
    workers = gpu_scheduler.LocalWorkers(settings, profile(settings, 6.0))
    audio = tmp_path / "vo.wav"
    audio.write_bytes(b"RIFF")
    vo = Clip(id="vo", type="tts", start_sec=0, duration_sec=1, text="hi")
    ctx = gpu_scheduler.TaskContext(None, "cpu", tmp_path, {})  # type: ignore[arg-type]
    asyncio.run(workers.transcribe(vo, audio, ctx))
    assert calls == ["large-v3-turbo"]
    assert gpu_scheduler.engine_model("music", AppSettings(), lambda: profile()) == "facebook/musicgen-small"
    assert gpu_scheduler.engine_model("music", AppSettings(musicgen_model="x/y"), lambda: 1 / 0) == "x/y"


def test_unload_ollama_model_asks_for_keep_alive_zero(monkeypatch):
    sent = {}

    def handler(request):
        sent.update(path=request.url.path, body=json.loads(request.content))
        return httpx.Response(200, json={})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    assert asyncio.run(gpu_scheduler.unload_ollama_model(AppSettings(ollama_model="llama3.2:3b")))
    assert sent == {"path": "/api/generate", "body": {"model": "llama3.2:3b", "keep_alive": 0}}
    assert not asyncio.run(gpu_scheduler.unload_ollama_model(AppSettings(llm_provider="anthropic")))


# --------------------------------------------------------------------------- setup check knows the chosen models
def test_setup_check_lists_the_chosen_models_files_with_download_info():
    def handler(request):
        if request.url.path.startswith("/models/"):
            return httpx.Response(200, json=["umt5_xxl_fp8_e4m3fn_scaled.safetensors"])
        return httpx.Response(404)

    settings = AppSettings(model_choices={"video": "ltxv_2b_distilled", "image": "sdxl_turbo"})
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = asyncio.run(setup_check.comfyui_missing_models(settings, client, profile(settings, 6.0)))
    missing = {(m["workflow"], m["file"]): m for m in result["missing"]}
    assert set(missing) == {("video", "ltxv-2b-0.9.8-distilled-fp8.safetensors"), ("video", "t5xxl_fp8_e4m3fn_scaled.safetensors"),
                            ("image", "sd_xl_turbo_1.0_fp16.safetensors")}
    ltx = missing[("video", "ltxv-2b-0.9.8-distilled-fp8.safetensors")]
    assert ltx["model_id"] == "ltxv_2b_distilled" and ltx["url"].endswith(".safetensors") and ltx["size_gb"] == 4.46
    gguf = visual_worker.load_workflow(None, visual_worker.WORKFLOW_DIR / "wan21_14b_t2v_gguf_fast_api.json")
    assert ("unet_gguf", "wan2.1-t2v-14b-Q4_K_M.gguf") in setup_check.required_models(gguf)


# --------------------------------------------------------------------------- /api/models status & downloads
def _status_client(listing, argv, nodes=()):
    def handler(request):
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(200, json={"system": {"argv": argv}})
        if path.startswith("/models/"):
            folder = path.split("/")[-1]
            return httpx.Response(200, json=listing.get(folder, [])) if folder != "unet_gguf" or "UnetLoaderGGUF" in nodes else httpx.Response(404)
        if path.startswith("/object_info/"):
            return httpx.Response(200, json={path.split("/")[-1]: {}} if path.split("/")[-1] in nodes else {})
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:7b"}]})
        return httpx.Response(404)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_models_overview_reports_installed_missing_and_comfy_flags():
    listing = {"diffusion_models": ["wan2.1_t2v_1.3B_fp16.safetensors"], "text_encoders": ["umt5_xxl_fp8_e4m3fn_scaled.safetensors"],
               "vae": ["wan_2.1_vae.safetensors"], "loras": []}
    out = asyncio.run(models_api.models_overview(AppSettings(), gpu(6.0), _status_client(listing, ["main.py", "--lowvram"])))
    by_id = {m["id"]: m for m in out["models"]}
    assert by_id["wan21_1_3b"]["installed"] is True  # the fast LoRA is optional
    assert [f["file"] for f in by_id["wan21_1_3b"]["missing_files"]] == [visual_worker.FAST_VIDEO_LORA]
    assert by_id["wan22_5b"]["installed"] is False
    assert by_id["wan21_14b_gguf"]["missing_nodes"][0]["package"] == "ComfyUI-GGUF"
    assert by_id["qwen2.5:7b"]["installed"] is True and by_id["llama3.2:3b"]["installed"] is False
    assert by_id["kokoro"]["installed"] is None  # downloads itself on first use
    assert out["profile"]["tier"] == "6gb"
    assert out["comfyui"]["missing_flags"] == ["--reserve-vram"]


def _download_client(payloads, fail_short=False):
    def handler(request):
        name = request.url.path.split("/")[-1]
        body = payloads[name]
        headers = {"content-length": str(len(body) + (5 if fail_short else 0))}
        return httpx.Response(200, content=body, headers=headers)
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_download_writes_every_missing_file_and_reports_progress(tmp_path):
    model = MODELS["ltxv_2b_distilled"]
    (tmp_path / "text_encoders").mkdir()
    (tmp_path / "text_encoders" / "t5xxl_fp8_e4m3fn_scaled.safetensors").write_bytes(b"have")
    payloads = {"ltxv-2b-0.9.8-distilled-fp8.safetensors": b"A" * 3000}
    manager = models_api.DownloadManager()

    async def run():
        item = manager.start(model, tmp_path, _download_client(payloads))
        with pytest.raises(ValueError, match="already downloading"):
            manager.start(model, tmp_path, _download_client(payloads))
        await manager.tasks[item["id"]]
        return item

    item = asyncio.run(run())
    assert item["status"] == "done" and item["bytes_done"] == item["bytes_total"] == 3000
    assert [f["status"] for f in item["files"]] == ["done", "present"]
    assert (tmp_path / "checkpoints" / "ltxv-2b-0.9.8-distilled-fp8.safetensors").read_bytes() == b"A" * 3000
    assert not list(tmp_path.rglob("*.part"))


def test_truncated_download_fails_and_leaves_no_partial_file(tmp_path):
    manager = models_api.DownloadManager()
    model = MODELS["realesrgan_x4plus"]

    async def run():
        item = manager.start(model, tmp_path, _download_client({"RealESRGAN_x4plus.safetensors": b"xx"}, fail_short=True))
        await manager.tasks[item["id"]]
        return item

    item = asyncio.run(run())
    assert item["status"] == "failed" and item["error"]
    assert not list(tmp_path.rglob("*.safetensors*"))


def test_download_endpoint_needs_a_click_a_comfy_model_and_the_comfyui_folder(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from main import app

    monkeypatch.delenv("OPENAUTEUR_COMFYUI_DIR", raising=False)
    with TestClient(app) as c:
        settings = c.get("/api/settings").json()
        assert c.put("/api/settings", json={**settings, "comfyui_dir": None}).status_code == 200
        assert c.post("/api/models/download", json={"model_id": "nope"}).status_code == 404
        res = c.post("/api/models/download", json={"model_id": "qwen2.5:7b"})
        assert res.status_code == 400 and "ollama pull" in res.json()["detail"]
        res = c.post("/api/models/download", json={"model_id": "ltxv_2b_distilled"})
        assert res.status_code == 400 and "ComfyUI folder" in res.json()["detail"]

        (tmp_path / "models").mkdir()
        assert c.put("/api/settings", json={**settings, "comfyui_dir": str(tmp_path)}).status_code == 200
        monkeypatch.setattr(models_api, "client_factory", _download_client({"RealESRGAN_x4plus.safetensors": b"esr"}))
        res = c.post("/api/models/download", json={"model_id": "realesrgan_x4plus"})
        assert res.status_code == 200 and res.json()["model_id"] == "realesrgan_x4plus"
        for _ in range(50):
            items = c.get("/api/models/downloads").json()
            if items[0]["status"] == "done":
                break
        assert items[0]["status"] == "done"
        assert (tmp_path / "models" / "upscale_models" / "RealESRGAN_x4plus.safetensors").read_bytes() == b"esr"
        c.put("/api/settings", json=settings)


# --------------------------------------------------------------------------- launcher flags
def test_launcher_starts_comfyui_with_the_tier_flags(monkeypatch, tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("launch_b10", REPO / "launch.py")
    launch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launch)
    monkeypatch.delenv("OPENAUTEUR_COMFYUI_FLAGS", raising=False)
    root = tmp_path / "repo"
    (root / "shared").mkdir(parents=True)
    (root / "backend").mkdir()
    (root / "shared" / "model_catalog.json").write_text((REPO / "shared" / "model_catalog.json").read_text(encoding="utf-8"), encoding="utf-8")
    assert launch.comfyui_tier_flags(root, 6.0)[:1] == ["--lowvram"]
    assert launch.comfyui_tier_flags(root, 16.0) == []
    (root / "backend" / "settings.json").write_text(json.dumps({"hardware_tier": "6gb"}), encoding="utf-8")
    assert launch.comfyui_tier_flags(root, 16.0) == ["--lowvram", "--reserve-vram", "0.5"]  # forced tier wins
    monkeypatch.setenv("OPENAUTEUR_COMFYUI_FLAGS", "--reserve-vram 10")
    assert launch.comfyui_tier_flags(root, 16.0) == ["--reserve-vram", "10"]
