"""Defence-in-depth checks added after the CodeQL scan (path containment, regex input cap)."""

import time

import pytest

from api import paths, showrunner
from providers import gguf


def test_inside_refuses_escapes(tmp_path):
    root = tmp_path / "media"
    root.mkdir()
    assert paths.inside(root, root / "a" / "b") == (root / "a" / "b").resolve()
    with pytest.raises(ValueError):
        paths.inside(root, root / ".." / "outside")


def test_gguf_names_cannot_escape_the_models_folder(tmp_path):
    class S:
        gguf_dir = str(tmp_path)
    for repo, file in (("../x/y", "a.gguf"), ("o/r", "../a.gguf"), ("o/r", "/etc/a.gguf")):
        with pytest.raises(gguf.GgufError):
            gguf.local_path(S(), repo, file)


def test_text_cleanup_stays_fast_on_huge_prompts():
    start = time.monotonic()
    cleaned, _ = showrunner.strip_drawn_text("text overlay " + "a" * 200_000)
    assert time.monotonic() - start < 2 and len(cleaned) <= showrunner.MAX_VISUAL_PROMPT_CHARS + 200


def test_torch_216_is_replaced_and_jit_script_restored(monkeypatch, tmp_path):
    import sys
    import types

    from api import packages_install
    from workers import audio_worker
    assert packages_install.torch_too_new("2.16.0") and packages_install.torch_too_new("3.0.1+cpu")
    assert not packages_install.torch_too_new("2.15.0+cu128")
    steps = packages_install.build_steps("default", "2.16.0", tmp_path / "r.txt")
    assert steps[0]["argv"] and "torch<2.16" in steps[0]["argv"]
    assert packages_install.build_steps("default", "2.15.0", tmp_path / "r.txt")[0]["argv"] is None

    fake_script = object()
    jit, inner = types.ModuleType("torch.jit"), types.ModuleType("torch.jit._script")
    inner.script = fake_script
    torch = types.ModuleType("torch")
    torch.jit = jit
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "torch.jit", jit)
    monkeypatch.setitem(sys.modules, "torch.jit._script", inner)
    audio_worker.torch_compat()
    assert jit.script is fake_script


def test_mac_memory_is_measured_and_picks_the_mac_tier(monkeypatch):
    from core import gpu_detect, gpu_scheduler, model_catalog

    info = gpu_detect.apple_silicon_info(lambda k: {"hw.memsize": str(32 * 1024**3), "machdep.cpu.brand_string": "Apple M1 Max"}[k])
    assert info == {"chip": "Apple M1 Max", "ram_gb": 32.0, "gpu_budget_gb": 21.4}
    assert gpu_detect.apple_gpu_budget_gb(64) == 48.0
    assert gpu_detect.apple_silicon_info(lambda k: "")["gpu_budget_gb"] is None

    monkeypatch.setattr(gpu_scheduler.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(gpu_scheduler.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(gpu_scheduler.gpu_detect, "nvidia_smi_devices", lambda: [])
    monkeypatch.setattr(gpu_scheduler.gpu_detect, "apple_silicon_info", lambda: info)
    monkeypatch.setattr(gpu_scheduler.importlib.util, "find_spec", lambda n: object())
    monkeypatch.delitem(gpu_scheduler.sys.modules, "torch", raising=False)
    compute = gpu_scheduler.detect_compute_backend()
    assert compute["backend"] == "mps" and compute["devices"][0]["memory_gb"] == 21.4
    assert "M1 Max" in compute["devices"][0]["name"]

    class S:
        model_choices: dict = {}
        primary_visual_device = None
    profile = model_catalog.build_profile(S(), compute)
    assert profile["tier"] == "16gb" and profile["platform"] == "mac"
    assert profile["models"]["image"]["id"] == "sdxl_lightning_4step"  # no fp8 Flux on MPS
    assert profile["comfyui_flags"] == []

    big = {"backend": "mps", "devices": [{"id": "mps", "memory_gb": 36.0}]}
    p48 = model_catalog.build_profile(S(), big)
    assert p48["tier"] == "24gb" and p48["models"]["video"]["id"] == "wan21_1_3b"  # not the 14B fp8 on a Mac


def test_comfyui_steps_move_the_bar_and_the_eta(monkeypatch):
    from core import gpu_scheduler

    clock = [100.0]
    monkeypatch.setattr(gpu_scheduler, "_now", lambda: clock[0])
    state = gpu_scheduler._RunState(timeline=None, emit=None, total=4, out_dir=None)  # type: ignore[arg-type]
    state.planned["v1"] = ("visual:fast", 4.0, "visual", "visual")
    state.started["v1"] = 0.0
    state.set_partial("v1", 0.1)            # first step after a long model load
    clock[0] = 200.0
    state.set_partial("v1", 0.3)            # 20 % of the steps in 100 s
    assert abs(state.progress() - 0.3 / 4) < 1e-9
    state.set_partial("v1", 0.2)            # a second sampler restarting never moves the bar back
    assert state.partial["v1"] == 0.3

    class H:
        def estimate(self, key, stage, clip):
            return 30.0, False
    state.history = H()  # type: ignore[assignment]
    assert abs(state.eta() - 100 * 0.7 / 0.2 * 1.05) < 0.2  # ~367 s from the measured pace, not the 30 s guess


def test_comfyui_progress_websocket_is_forwarded(monkeypatch):
    import asyncio
    import json
    import sys
    import types

    from workers import visual_worker

    messages = [json.dumps({"type": "status"}), b"\x00preview", json.dumps({"type": "progress", "data": {"value": 3, "max": 30}})]

    class FakeWs:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def __aiter__(self):
            async def gen():
                for m in messages:
                    yield m
            return gen()

    seen = {}
    fake = types.ModuleType("websockets")
    fake.connect = lambda url, **kw: (seen.update(url=url, kw=kw), FakeWs())[1]
    monkeypatch.setitem(sys.modules, "websockets", fake)
    got = []

    async def cb(v, m):
        got.append((v, m))

    async def run():
        async with visual_worker.ComfyUIClient("http://127.0.0.1:8188") as c:
            await c.watch_progress(cb)
            return c.client_id
    cid = asyncio.run(run())
    assert got == [(3, 30)] and seen["url"] == f"ws://127.0.0.1:8188/ws?clientId={cid}" and seen["kw"]["proxy"] is None


def test_mac_prefers_ffmpeg_full_and_explains_missing_drawtext(monkeypatch, tmp_path):
    from core import binaries
    from renderer import ffmpeg_compiler

    full = tmp_path / "ffmpeg-full" / "bin"
    full.mkdir(parents=True)
    (full / "ffmpeg").write_text("")
    monkeypatch.setattr(binaries.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(binaries, "MAC_FFMPEG_FULL_DIRS", (full,))
    assert binaries.resolve_ffmpeg().path == (full / "ffmpeg").as_posix()

    monkeypatch.setattr(ffmpeg_compiler.sys, "platform", "darwin")
    hint = ffmpeg_compiler.missing_filter_hint("[AVFilterGraph @ 0x1] No such filter: 'drawtext'")
    assert "brew install ffmpeg-full" in hint
    assert ffmpeg_compiler.missing_filter_hint("other error") == ""


def test_mac_always_unloads_the_chat_model_before_rendering():
    from core import model_catalog

    class S:
        model_choices: dict = {}
        primary_visual_device = None
    for gb in (21.4, 36.0, 96.0):
        p = model_catalog.build_profile(S(), {"backend": "mps", "devices": [{"id": "mps", "memory_gb": gb}]})
        assert p["unload_llm_before_render"] is True and p["unload_between_stages"] is True


def test_comfyui_error_shows_the_exception_not_the_start_events():
    from workers.visual_worker import comfy_error_text

    msgs = [["execution_start", {"prompt_id": "x", "timestamp": 1}], ["execution_cached", {"nodes": ["1", "2"] * 50}],
            ["execution_error", {"node_id": "3", "node_type": "KSampler", "exception_type": "RuntimeError",
                                 "exception_message": "MPS backend out of memory (MPS allocated: 18 GB)"}]]
    assert comfy_error_text(msgs) == "[KSampler] RuntimeError: MPS backend out of memory (MPS allocated: 18 GB)"
    assert comfy_error_text([]) == "[]"


def test_lengths_up_to_ten_hours_and_scene_counts():
    from api.showrunner import GeneratePlanRequest, scene_count_for

    assert GeneratePlanRequest(concept="x", target_duration_sec=36_000).target_duration_sec == 36_000
    import pytest
    with pytest.raises(Exception):
        GeneratePlanRequest(concept="x", target_duration_sec=36_001)
    assert scene_count_for(5) == 1 and scene_count_for(16) == 4 and scene_count_for(60) == 8
    assert scene_count_for(600) == 10 and scene_count_for(36_000) == 40
