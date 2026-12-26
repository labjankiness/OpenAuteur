"""Lane B tests: scheduler DAG/lanes, workers (no models needed), FFmpeg graph builder."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from core import binaries, gpu_scheduler
from core.gpu_scheduler import GPUScheduler, TaskContext, build_dag, resolve_lanes, retime_captions
from core.paths import MEDIA_ROOT
from models.timeline import Clip, Keyframe, Timeline
from renderer import ffmpeg_compiler
from workers import audio_worker, blender_3d_worker, visual_worker

SHARED = Path(__file__).resolve().parents[2] / "shared"


def make_timeline(**overrides) -> Timeline:
    tl = Timeline(project_id="lane_b_test")
    tl.tracks.video_main = [
        Clip(id="v1", type="ai_video", start_sec=0, duration_sec=4, prompt="city. Camera: slow dolly in"),
        Clip(id="v2", type="ai_video", start_sec=4, duration_sec=4, prompt="rocks fall", requires_sim=True,
             transition_in="crossfade"),
    ]
    tl.tracks.voiceover = [Clip(id="vo1", type="tts", start_sec=0, duration_sec=4, text="Hello there, city of lights.")]
    tl.tracks.overlay_text = [Clip(id="cap_a", type="caption", start_sec=0, duration_sec=4, text="Hello there")]
    tl.tracks.music = [Clip(id="m1", type="music", start_sec=0, duration_sec=8, prompt="ambient", volume_db=-18)]
    tl.thumbnail.prompt = "poster"
    for k, v in overrides.items():
        setattr(tl, k, v)
    return tl


class Recorder:
    def __init__(self):
        self.events = []

    async def __call__(self, event):
        self.events.append(event)


# --------------------------------------------------------------------------- detection & lanes
def test_detect_compute_backend_shape():
    info = gpu_scheduler.detect_compute_backend()
    assert info["backend"] in {"cuda", "mps", "cpu"}
    assert info["devices"] and "id" in info["devices"][0]


def test_resolve_lanes():
    two = {"backend": "cuda", "devices": [{"id": "cuda:0"}, {"id": "cuda:1"}]}
    one = {"backend": "cuda", "devices": [{"id": "cuda:0"}]}
    mps = {"backend": "mps", "devices": [{"id": "mps"}]}
    assert resolve_lanes({"mode": "auto"}, two) == ("multi", "cuda:0", "cuda:1")
    assert resolve_lanes({"mode": "single"}, two) == ("single", "cuda:0", "cuda:0")
    assert resolve_lanes({"mode": "multi"}, one) == ("single", "cuda:0", "cuda:0")
    assert resolve_lanes({"mode": "multi", "primary_visual_device": "cuda:1", "secondary_audio_llm_device": "cuda:1"}, two) == (
        "multi", "cuda:1", "cuda:0")
    assert resolve_lanes({"mode": "auto"}, mps) == ("single", "mps", "mps")


# --------------------------------------------------------------------------- DAG
def test_build_dag_order_and_deps():
    tasks = build_dag(make_timeline())
    ids = [t.id for t in tasks]
    assert ids.index("audio_vo1") < ids.index("captions_vo1") < ids.index("sim_v2") < ids.index("visual_v1") < ids.index("thumbnail")
    caps = next(t for t in tasks if t.id == "captions_vo1")
    assert caps.deps == {"audio_vo1"} and caps.covers == ["cap_a"]
    assert next(t for t in tasks if t.id == "visual_v2").deps == {"sim_v2"}


def test_build_dag_regenerate_single_clip():
    tl = make_timeline()
    for _, clips in tl.tracks.by_name():
        for c in clips:
            c.status = "ready"
    tl.thumbnail.status = "ready"
    assert build_dag(tl) == []
    assert [t.id for t in build_dag(tl, ["v1"])] == ["visual_v1"]
    assert [t.id for t in build_dag(tl, ["vo1"])] == ["audio_vo1", "captions_vo1"]


# --------------------------------------------------------------------------- scheduler execution
class FakeWorkers:
    def __init__(self, fail=(), delay=0.0):
        self.fail = set(fail)
        self.delay = delay
        self.calls = []
        self.releases = []

    async def _do(self, name, clip_id, ctx, suffix):
        self.calls.append((name, clip_id, ctx.device))
        await asyncio.sleep(self.delay)
        if clip_id in self.fail:
            raise RuntimeError(f"boom {clip_id}")
        path = ctx.out_dir / f"{clip_id}{suffix}"
        path.write_bytes(b"x")
        return path

    async def audio(self, clip, ctx):
        return await self._do("audio", clip.id, ctx, ".wav"), 2.5

    async def transcribe(self, vo, audio_path, ctx):
        self.calls.append(("transcribe", vo.id, ctx.device))
        return [{"word": "Hello", "start": 0.0, "end": 0.4}, {"word": "there,", "start": 0.4, "end": 0.8},
                {"word": "city", "start": 1.0, "end": 1.4}]

    async def passes(self, clip, kind, ctx):
        p = await self._do(kind, clip.id, ctx, "")
        return p

    async def visual(self, clip, ctx, condition_dir):
        assert clip.id != "v2" or condition_dir is not None
        return await self._do("visual", clip.id, ctx, ".mp4")

    async def thumbnail(self, ctx):
        return await self._do("thumbnail", "thumb", ctx, ".png")

    async def release(self, lane, device):
        self.releases.append((lane, device))


CPU = {"backend": "cpu", "devices": [{"id": "cpu"}]}
TWO_GPUS = {"backend": "cuda", "devices": [{"id": "cuda:0"}, {"id": "cuda:1"}]}


def test_single_mode_runs_sequentially_with_cleanup():
    workers = FakeWorkers()
    sched = GPUScheduler(mock_mode=False, workers=workers, compute=CPU)
    rec = Recorder()
    out = asyncio.run(sched.run_timeline(make_timeline().model_dump(mode="json"), rec))
    tl = Timeline.model_validate(out)
    assert all(c.status == "ready" for _, clips in tl.tracks.by_name() for c in clips)
    vo = tl.tracks.voiceover[0]
    assert vo.source_path == "lane_b_test/generated/vo1.wav" and vo.duration_sec == 2.5
    assert tl.tracks.video_main[0].source_path == "lane_b_test/generated/v1.mp4"
    assert tl.thumbnail.status == "ready" and tl.thumbnail.source_path.endswith("thumb.png")
    # Captions were retimed from word timings: "Hello there," | "city"
    assert [c.text for c in tl.tracks.overlay_text] == ["Hello there,", "city"]
    # cleanup between every stage change on the single lane
    assert len(workers.releases) >= 4 and all(dev == "cpu" for _, dev in workers.releases)
    assert {c[2] for c in workers.calls} == {"cpu"}
    assert rec.events[-1]["progress"] == 1.0


def test_multi_mode_runs_lanes_concurrently_on_separate_devices():
    workers = FakeWorkers(delay=0.05)
    sched = GPUScheduler(mock_mode=False, workers=workers, compute=TWO_GPUS, gpu_config={"mode": "auto"})
    asyncio.run(sched.run_timeline(make_timeline().model_dump(mode="json"), Recorder()))
    devices = {name: dev for name, _, dev in workers.calls}
    assert devices["audio"] == "cuda:1" and devices["visual"] == "cuda:0"
    order = [name for name, _, _ in workers.calls]
    # visual lane starts before the audio lane finishes -> concurrent
    assert order.index("sim") < order.index("transcribe")


def test_failure_skips_dependents_but_not_siblings():
    workers = FakeWorkers(fail={"v2"})  # sim pass for v2 fails
    sched = GPUScheduler(mock_mode=False, workers=workers, compute=CPU)
    rec = Recorder()
    tl = Timeline.model_validate(asyncio.run(sched.run_timeline(make_timeline().model_dump(mode="json"), rec)))
    assert tl.find_clip("v2")[1].status == "failed"
    assert tl.find_clip("v1")[1].status == "ready"
    assert any(e.get("task_id") == "visual_v2" and "Skipped" in e["message"] for e in rec.events)


def test_mock_mode_without_ffmpeg_marks_ready(monkeypatch):
    sched = GPUScheduler(mock_mode=True, compute=CPU)
    sched.workers = gpu_scheduler.MockWorkers(None, 0.0)
    tl = Timeline.model_validate(asyncio.run(sched.run_timeline(make_timeline().model_dump(mode="json"), Recorder())))
    assert all(c.status == "ready" for _, clips in tl.tracks.by_name() for c in clips)


def test_retime_captions_keeps_window():
    tl = make_timeline()
    vo = tl.tracks.voiceover[0]
    vo.start_sec, vo.source_in_sec, vo.duration_sec = 10, 1.0, 2.0
    words = [{"word": "skip", "start": 0.2, "end": 0.5}, {"word": "keep.", "start": 1.2, "end": 1.6},
             {"word": "late", "start": 3.5, "end": 3.9}]
    new = retime_captions(tl, vo, words, ["cap_a"])
    caps = [c for c in tl.tracks.overlay_text if c.id in new]
    assert [c.text for c in caps] == ["keep."] and caps[0].start_sec == pytest.approx(10.2)


# --------------------------------------------------------------------------- workers
def test_chunk_words_breaks_on_punctuation_and_length():
    words = audio_worker.even_word_timings("one two three. four five six seven eight nine", 9)
    lines = [text for text, _, _ in audio_worker.chunk_words(words, max_words=4, max_seconds=10)]
    assert lines == ["one two three.", "four five six seven", "eight nine"]


def test_missing_tts_package_reports_install_hint():
    from workers.base import WorkerUnavailable

    import importlib.util

    if importlib.util.find_spec("kokoro") is not None:  # find_spec: importing kokoro loads torch (~30 s)
        pytest.skip("kokoro installed")
    with pytest.raises(WorkerUnavailable, match="pip install kokoro"):
        audio_worker.synthesize_speech("hi", "af_heart", MEDIA_ROOT / "x", "cpu")


def test_blender_command_is_argument_list():
    cmd = blender_3d_worker.build_command("blender", Path("out dir"), "sim", 2.0, "9:16", "rocks. Camera: orbit left", "v2")
    assert cmd[:5] == ["blender", "-b", "--factory-startup", "-P", str(blender_3d_worker.SCRIPT_PATH)]
    assert cmd[cmd.index("--kind") + 1] == "sim"
    assert cmd[cmd.index("--frames") + 1] == "32"
    assert cmd[cmd.index("--camera") + 1] == "orbit left"
    w, h = int(cmd[cmd.index("--width") + 1]), int(cmd[cmd.index("--height") + 1])
    assert h > w and w % 2 == 0
    assert blender_3d_worker.SCRIPT_PATH.is_file()


def test_bundled_workflows_are_api_format_with_placeholders():
    for path in (visual_worker.DEFAULT_VIDEO_WORKFLOW, visual_worker.DEFAULT_IMAGE_WORKFLOW):
        wf = visual_worker.load_workflow(None, path)
        text = json.dumps(wf)
        assert "{{PROMPT}}" in text and "{{SEED}}" in text and "{{FILENAME_PREFIX}}" in text
    filled = visual_worker.fill_workflow({"a": {"inputs": {"w": "{{WIDTH}}", "t": "x {{PROMPT}} y"}}}, {"WIDTH": 832, "PROMPT": "cat"})
    assert filled == {"a": {"inputs": {"w": 832, "t": "x cat y"}}}
    assert visual_worker.wan_length(4.0) == 65


def test_comfyui_round_trip_with_mock_transport(tmp_path):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/system_stats":
            return httpx.Response(200, json={})
        if request.url.path == "/prompt":
            seen["workflow"] = json.loads(request.content)["prompt"]
            return httpx.Response(200, json={"prompt_id": "p1"})
        if request.url.path == "/history/p1":
            return httpx.Response(200, json={"p1": {"status": {"completed": True, "status_str": "success"},
                                                    "outputs": {"51": {"images": [{"filename": "clip_00001.mp4", "subfolder": "openauteur", "type": "output"}]}}}})
        if request.url.path == "/view":
            assert request.url.params["filename"] == "clip_00001.mp4"
            return httpx.Response(200, content=b"MP4DATA")
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    media = asyncio.run(visual_worker.generate_video("a cat", 2.0, "16:9", tmp_path / "v1", "http://comfy", client=client, seed=7))
    assert media.path == tmp_path / "v1.mp4" and media.path.read_bytes() == b"MP4DATA"
    assert seen["workflow"]["3"]["inputs"]["seed"] == 7
    assert seen["workflow"]["40"]["inputs"]["width"] == 832
    assert seen["workflow"]["6"]["inputs"]["text"] == "a cat"


def test_comfyui_unreachable_without_provider_is_worker_unavailable(tmp_path):
    from workers.base import WorkerUnavailable

    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(WorkerUnavailable, match="ComfyUI"):
        asyncio.run(visual_worker.generate_image("x", "1:1", tmp_path / "t", "http://comfy", client=client))


# --------------------------------------------------------------------------- encoders & compiler
def test_encoder_preference_per_platform():
    assert binaries.preferred_encoder(["libx264", "h264_videotoolbox"], "mps", "Darwin") == "h264_videotoolbox"
    assert binaries.preferred_encoder(["libx264", "h264_nvenc", "h264_amf"], "cuda", "Windows") == "h264_nvenc"
    assert binaries.preferred_encoder(["libx264", "h264_amf"], "cpu", "Windows") == "h264_amf"
    assert binaries.preferred_encoder(["libx264", "h264_vaapi"], "cpu", "Linux") == "h264_vaapi"
    assert binaries.preferred_encoder([], "cpu", "Linux") == "libx264"


def _media_timeline(tmp_path: Path) -> Timeline:
    tl = make_timeline()
    for clip_id, name in (("v1", "v1.mp4"), ("v2", "v2.png"), ("vo1", "vo.wav"), ("m1", "music.wav")):
        (tmp_path / name).write_bytes(b"x")
        tl.find_clip(clip_id)[1].source_path = name
    v1 = tl.find_clip("v1")[1]
    v1.keyframes = [Keyframe(time_sec=0, x=0, y=0), Keyframe(time_sec=4, x=100, y=-50, rotation=10, easing="ease_in_out")]
    v1.source_in_sec = 1.5
    return tl


def test_build_ffmpeg_command_graph(tmp_path):
    tl = _media_timeline(tmp_path)
    plan = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "out.mp4", "ffmpeg", "libx264", tmp_path, tmp_path,
                                                Path("C:/Windows/Fonts/arial.ttf"), None)
    g = plan.filter_script
    assert plan.duration_sec == 8
    assert "-ss" in plan.args and plan.args[plan.args.index("-ss") + 1] == "1.5"  # trim in
    assert "-/filter_complex" in plan.args and "-c:v" in plan.args and "libx264" in plan.args
    assert "fade=t=in:st=0:d=0.5:alpha=1" in g  # crossfade on v2
    assert "tpad=stop_mode=clone:stop_duration=4.5" in g  # v1 held for the crossfade
    assert "rotate=" in g and "eval=frame" in g
    assert "sidechaincompress" in g  # music ducked under voiceover
    assert "volume=-18dB" in g and "adelay=0:all=1" in g
    assert "-stream_loop" in plan.args  # music bed loops
    assert "fontfile='C\\:/Windows/Fonts/arial.ttf'" in g
    assert list(plan.text_files.values()) == ["Hello there"]
    assert g.rstrip().endswith("[aout]") and "[vout]" in g


def test_build_ffmpeg_command_respects_mute_solo_and_missing(tmp_path):
    tl = _media_timeline(tmp_path)
    tl.track_state["music"].muted = True
    plan = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "h264_nvenc", tmp_path, tmp_path)
    assert "sidechaincompress" not in plan.filter_script and "-stream_loop" not in plan.args
    assert "-cq" in plan.args
    tl.track_state["music"].muted = False
    tl.track_state["voiceover"].solo = True
    assert ffmpeg_compiler.active_tracks(tl) == {"voiceover"}
    tl.find_clip("vo1")[1].source_path = "missing.wav"
    plan = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path)
    assert plan.missing_media == ["vo1"]


def test_keyframe_expr():
    kfs = [Keyframe(time_sec=0, x=0), Keyframe(time_sec=2, x=10)]
    expr = ffmpeg_compiler.keyframe_expr(kfs, "x", 0, "T")
    # evaluate with python to sanity-check the piecewise expression
    py = expr.replace("if(", "_if(").replace("lt(", "_lt(")
    env = {"_if": lambda c, a, b: a if c else b, "_lt": lambda a, b: a < b}
    assert eval(py, env, {"T": 1.0}) == pytest.approx(5.0)
    assert eval(py, env, {"T": 5.0}) == pytest.approx(10.0)
    assert ffmpeg_compiler.keyframe_expr([], "x", 3, "T") == "3"


def test_compile_without_ffmpeg_raises_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(ffmpeg_compiler, "resolve_ffmpeg", lambda configured=None: binaries.ResolvedBinary())
    with pytest.raises(RuntimeError, match="FFmpeg not found"):
        asyncio.run(ffmpeg_compiler.compile_timeline(make_timeline().model_dump(mode="json"), tmp_path / "o.mp4", Recorder()))


def test_no_font_on_windows_skips_text_instead_of_crashing(tmp_path, monkeypatch):
    monkeypatch.setattr(ffmpeg_compiler.platform, "system", lambda: "Windows")
    tl = _media_timeline(tmp_path)
    plan = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path, None)
    assert "drawtext" not in plan.filter_script and plan.warnings


def test_drawtext_disables_expansion(tmp_path):
    tl = _media_timeline(tmp_path)
    plan = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path, Path("f.ttf"))
    assert "expansion=none" in plan.filter_script


def test_title_transition_is_alpha_fade(tmp_path):
    tl = _media_timeline(tmp_path)
    plain = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path, Path("f.ttf"))
    assert "alpha='min(" not in plain.filter_script
    title = tl.tracks.overlay_text[0]
    title.transition_in = "dip_white"
    plan = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path, Path("f.ttf"))
    start = ffmpeg_compiler._num(title.start_sec)
    assert f"alpha='min(1,max(0,(t-{start})/0.5))'" in plan.filter_script


# --------------------------------------------------------------------------- mixed-vendor dual GPU
MIXED = {"backend": "cuda", "torch_available": False, "devices": [
    {"id": "cuda:0", "name": "RTX", "vendor": "nvidia", "runtime": "cuda"},
    {"id": "dml:1", "name": "RX 580", "vendor": "amd", "runtime": "none"},
]}


def test_mixed_vendor_rig_runs_multi_with_amd_audio_lane():
    assert resolve_lanes({"mode": "auto"}, MIXED) == ("multi", "cuda:0", "dml:1")
    assert resolve_lanes({"mode": "single"}, MIXED) == ("single", "cuda:0", "cuda:0")
    # stale default "cuda:1" from settings falls back to the AMD card
    assert resolve_lanes({"mode": "multi", "secondary_audio_llm_device": "cuda:1"}, MIXED)[2] == "dml:1"
    assert gpu_scheduler.torch_device("dml:1") in ("cpu",) or "privateuseone" in str(gpu_scheduler.torch_device("dml:1"))
    assert "CPU" in gpu_scheduler.device_label("dml:1", MIXED)


def test_mixed_vendor_scheduler_uses_both_lanes_when_multi_is_forced():
    workers = FakeWorkers(delay=0.02)
    sched = GPUScheduler(mock_mode=False, workers=workers, compute=MIXED, gpu_config={"mode": "multi"})
    asyncio.run(sched.run_timeline(make_timeline().model_dump(mode="json"), Recorder()))
    devices = {name: dev for name, _, dev in workers.calls}
    assert devices["audio"] == "dml:1" and devices["visual"] == "cuda:0"


def test_auto_mode_runs_audio_on_cuda_after_video_without_usable_second_gpu():
    from models.settings import AppSettings

    assert gpu_scheduler.resolve_render_lanes({"mode": "auto"}, MIXED) == ("single", "cuda:0", "cuda:0")
    dml = {**MIXED, "devices": [MIXED["devices"][0], {**MIXED["devices"][1], "runtime": "directml"}]}
    assert gpu_scheduler.resolve_render_lanes({"mode": "auto"}, dml) == ("multi", "cuda:0", "dml:1")
    workers = FakeWorkers()
    sched = GPUScheduler(mock_mode=False, workers=workers, compute=MIXED, gpu_config={"mode": "auto"},
                         settings=AppSettings())
    asyncio.run(sched.run_timeline(make_timeline().model_dump(mode="json"), Recorder()))
    order = [name for name, _, _ in workers.calls]
    assert {dev for _, _, dev in workers.calls} == {"cuda:0"}
    assert order.index("thumbnail") < order.index("audio") < order.index("transcribe")
    before = GPUScheduler(mock_mode=False, workers=FakeWorkers(), compute=MIXED, gpu_config={"mode": "auto"},
                          settings=AppSettings(single_lane_audio="before_visual"))
    asyncio.run(before.run_timeline(make_timeline().model_dump(mode="json"), Recorder()))
    names = [name for name, _, _ in before.workers.calls]
    assert names.index("transcribe") < names.index("sim")


def test_export_encodes_on_secondary_amd_gpu(monkeypatch):
    from core import binaries as b
    from models.settings import AppSettings

    monkeypatch.setattr(b, "encoder_works", lambda ffmpeg, enc: enc in {"h264_amf", "h264_nvenc"})
    monkeypatch.setattr(ffmpeg_compiler, "select_working_encoder", lambda ffmpeg, backend: "h264_nvenc")
    assert ffmpeg_compiler.choose_encoder("ffmpeg", MIXED, AppSettings(gpu_mode="multi")) == "h264_amf"
    assert ffmpeg_compiler.choose_encoder("ffmpeg", MIXED, AppSettings(gpu_mode="single")) == "h264_nvenc"
    # auto: a working NVENC wins over the iGPU / second card (owner: RTX 4070 + UHD 770 exported on QSV)
    assert ffmpeg_compiler.choose_encoder("ffmpeg", MIXED, AppSettings(gpu_mode="auto")) == "h264_nvenc"


def test_hardware_api_reports_mixed_rig(monkeypatch):
    from fastapi.testclient import TestClient

    from api import hardware
    from main import app

    client = TestClient(app)
    settings = client.get("/api/settings").json()
    settings["gpu_mode"] = "auto"
    client.put("/api/settings", json=settings)
    monkeypatch.setattr(hardware, "detect_compute", lambda: hardware._from_scheduler(MIXED))
    body = client.get("/api/hardware").json()
    eff = body["effective_gpu_config"]
    # auto: the RX 580 can't run models without torch-directml, so audio shares cuda:0 (single lane)
    assert (eff["mode"], eff["primary_visual_device"], eff["secondary_audio_llm_device"]) == ("single", "cuda:0", "cuda:0")
    assert any("torch-directml" in w and "after the video" in w for w in eff["warnings"])
    assert body["compute"]["devices"][1]["vendor"] == "amd"


def test_ai_clips_fill_frame_media_clips_fit(tmp_path):
    tl = _media_timeline(tmp_path)
    tl.find_clip("v1")[1].keyframes = []
    tl.find_clip("v1")[1].type = "media_video"
    g = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path).filter_script
    assert "force_original_aspect_ratio=decrease" in g  # v1 imported media fits
    assert "force_original_aspect_ratio=increase:flags=lanczos,crop=1920:1080" in g  # v2 AI clip fills


# --------------------------------------------------------------------------- B2: animated scale, wipe, cancellation
def test_animated_scale_scales_per_frame_into_fixed_pad(tmp_path):
    tl = _media_timeline(tmp_path)
    v1 = tl.find_clip("v1")[1]
    v1.keyframes = [Keyframe(time_sec=0, scale=0.5), Keyframe(time_sec=4, scale=1.5)]
    g = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path).filter_script
    v1_chain = next(line for line in g.splitlines() if line.startswith("[0:v]"))
    assert "scale=w='max(2,trunc(iw*(" in v1_chain and ":eval=frame" in v1_chain
    assert "pad=w=2880:h=1620" in v1_chain  # 1920x1080 fit box * max scale 1.5


def test_static_scale_has_no_per_frame_scaling(tmp_path):
    tl = _media_timeline(tmp_path)
    tl.find_clip("v1")[1].keyframes = []
    tl.find_clip("v1")[1].transform.scale = 0.5
    g = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path).filter_script
    v1_chain = next(line for line in g.splitlines() if line.startswith("[0:v]"))
    assert "scale=w=960:h=540" in v1_chain and ",pad=" not in v1_chain and "eval=frame" not in v1_chain


def test_wipe_left_is_a_mask_not_a_slide(tmp_path):
    tl = _media_timeline(tmp_path)
    tl.find_clip("v2")[1].transition_in = "wipe_left"
    g = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path).filter_script
    assert "a='if(gte(X,W*(1-T/0.5)),alpha(X,Y),0)':enable='lt(t,0.5)'" in g
    assert "+W*max(0," not in g  # the old slide-in offset is gone


def test_run_process_kills_on_cancel_and_timeout():
    import subprocess
    import sys
    import threading
    import time

    from core.proc import ProcessCancelled, run_process

    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    started = time.monotonic()
    with pytest.raises(ProcessCancelled):
        run_process(sleeper, cancel=cancel)
    with pytest.raises(subprocess.TimeoutExpired):
        run_process(sleeper, timeout=0.3)
    assert time.monotonic() - started < 10
    done = run_process([sys.executable, "-c", "print('hi')"])
    assert done.returncode == 0 and done.stdout.strip() == "hi"


def test_to_thread_cancellable_sets_the_event():
    import threading

    from core.proc import to_thread_cancellable

    seen: dict[str, threading.Event] = {}

    def blocking(*, cancel: threading.Event) -> str:
        seen["event"] = cancel
        cancel.wait(10)
        return "stopped"

    async def main() -> None:
        task = asyncio.create_task(to_thread_cancellable(blocking))
        await asyncio.sleep(0.2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert seen["event"].is_set()


def test_cancelled_export_kills_ffmpeg(monkeypatch):
    import subprocess
    import sys

    procs: list[subprocess.Popen] = []
    real_popen = subprocess.Popen

    def capture(*args, **kwargs):
        proc = real_popen(*args, **kwargs)
        procs.append(proc)
        return proc

    monkeypatch.setattr(ffmpeg_compiler.subprocess, "Popen", capture)

    async def emit(_event):
        return None

    async def main() -> None:
        task = asyncio.create_task(
            ffmpeg_compiler._run_ffmpeg([sys.executable, "-c", "import time; time.sleep(30)"], 10.0, emit)
        )
        await asyncio.sleep(0.5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert procs and procs[0].poll() is not None  # child is dead, not left running


def test_cancelled_comfyui_job_is_dequeued_and_interrupted(tmp_path):
    calls: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/system_stats":
            return httpx.Response(200, json={})
        if path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "p1"})
        if path.startswith("/history/"):
            return httpx.Response(200, json={})  # still running
        if path in ("/queue", "/interrupt"):
            calls.append((path, json.loads(request.content)))
            return httpx.Response(200, json={})
        return httpx.Response(404)

    async def main() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        task = asyncio.create_task(
            visual_worker.generate_video("a cat", 2.0, "16:9", tmp_path / "v", "http://comfy", client=client, seed=1)
        )
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert ("/queue", {"delete": ["p1"]}) in calls
    assert ("/interrupt", {"prompt_id": "p1"}) in calls


# --------------------------------------------------------------------------- B4: audio worker process
def _pid_alive(pid: int) -> bool:
    """Whether a process is still running (Windows: exit code still STILL_ACTIVE)."""
    import os
    import sys

    if sys.platform == "win32":
        import ctypes

        k = ctypes.windll.kernel32
        handle = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(handle, ctypes.byref(code))
        k.CloseHandle(handle)
        return code.value == 259
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


@pytest.fixture
def audio_proc():
    from workers.audio_client import AudioProcess
    import sys

    proc = AudioProcess(sys.executable, "test")
    yield proc
    proc.stop()


def test_audio_worker_round_trip_and_errors(audio_proc):
    from workers.audio_client import AudioProcess  # noqa: F401

    info = audio_proc.request("ping", {})
    # On Windows a venv python.exe is a launcher, so the interpreter pid can differ from Popen's pid.
    assert info["pid"] != __import__("os").getpid() and _pid_alive(info["pid"])
    # Same process is reused (warm) for the next request.
    assert audio_proc.request("ping", {})["pid"] == info["pid"]
    with pytest.raises(ValueError, match="empty"):
        audio_proc.request("speech", {"text": "  ", "voice": "af_heart", "out": "x", "device": "cpu"})
    with pytest.raises(ValueError, match="KeyError"):
        audio_proc.request("no_such_op", {})
    assert audio_proc.request("ping", {})["pid"] == info["pid"]  # errors don't kill it


def test_cancelling_a_request_kills_the_audio_worker(audio_proc):
    import time

    real_pid = audio_proc.request("ping", {})["pid"]

    async def main() -> float:
        task = asyncio.create_task(audio_proc.call("sleep", seconds=30))
        await asyncio.sleep(1.5)  # let it start and pick up the request
        assert audio_proc.running
        t0 = time.monotonic()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return time.monotonic() - t0

    elapsed = asyncio.run(main())
    assert elapsed < 5 and not audio_proc.running
    for _ in range(30):  # the interpreter doing the work is gone too, not just the launcher
        if not _pid_alive(real_pid):
            break
        time.sleep(0.1)
    assert not _pid_alive(real_pid)
    assert audio_proc.request("ping", {})["pid"]  # a fresh process starts on the next call


def test_idle_audio_worker_shuts_down(audio_proc, monkeypatch):
    import time

    from workers import audio_client

    monkeypatch.setattr(audio_client, "IDLE_SHUTDOWN_SEC", 0.5)
    audio_proc.request("ping", {})
    assert audio_proc.running
    for _ in range(40):
        if not audio_proc.running:
            break
        time.sleep(0.1)
    assert not audio_proc.running


def test_missing_audiocraft_python_is_worker_unavailable():
    from workers import audio_client
    from workers.base import WorkerUnavailable

    with pytest.raises(WorkerUnavailable, match="audiocraft_python"):
        audio_client.get_process("Z:/nope/python.exe")


def test_compute_detection_does_not_import_torch():
    import subprocess
    import sys

    code = "import sys; from core.gpu_scheduler import detect_compute_backend as d; d(); print('torch' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(Path(__file__).resolve().parent.parent))
    assert out.returncode == 0, out.stderr[-500:]
    assert out.stdout.strip() == "False"


def test_blender_script_compiles_and_requires_3_2():
    import py_compile

    # Blender exits 0 even when the script has a syntax error, so catch that here.
    py_compile.compile(str(blender_3d_worker.SCRIPT_PATH), doraise=True)
    assert "MIN_BLENDER = (3, 2, 0)" in blender_3d_worker.SCRIPT_PATH.read_text(encoding="utf-8")


def test_audio_release_stops_worker_only_in_single_lane_mode(monkeypatch):
    from models.settings import AppSettings
    from workers import audio_client

    stops: list[bool] = []
    monkeypatch.setattr(audio_client, "shutdown_all", lambda: stops.append(True))
    monkeypatch.setattr(gpu_scheduler, "free_device_memory", lambda device: None)
    workers = gpu_scheduler.LocalWorkers(AppSettings())
    asyncio.run(workers.release("audio", "cuda:0"))
    assert stops == [True]  # single lane: the visual stage gets all memory back
    workers.keep_audio_warm = True
    asyncio.run(workers.release("audio", "dml:1"))
    assert stops == [True]  # multi lane: models stay loaded for the next job

    multi = GPUScheduler(mock_mode=False, gpu_config={"mode": "multi"}, compute=MIXED, settings=AppSettings())
    single = GPUScheduler(mock_mode=False, gpu_config={"mode": "single"}, compute=MIXED, settings=AppSettings())
    assert multi.workers.keep_audio_warm is True and single.workers.keep_audio_warm is False


def test_transition_length_is_per_clip_and_capped(tmp_path):
    tl = _media_timeline(tmp_path)
    v2 = tl.find_clip("v2")[1]
    v2.transition_duration_sec = 1.5  # v2 crossfades in from v1
    g = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path).filter_script
    assert "fade=t=in:st=0:d=1.5:alpha=1" in g
    assert "tpad=stop_mode=clone:stop_duration=5.5" in g  # v1 (4 s) held for 1.5 s
    v2.transition_in = "wipe_left"
    v2.transition_duration_sec = 3.0
    v2.duration_sec = 2.0  # capped at the clip length
    g = ffmpeg_compiler.build_ffmpeg_command(tl, tmp_path / "o.mp4", "ffmpeg", "libx264", tmp_path, tmp_path).filter_script
    assert "a='if(gte(X,W*(1-T/2)),alpha(X,Y),0)':enable='lt(t,2)'" in g


# --------------------------------------------------------------------------- B5: pre-warm, SFX model, worker health
def test_audio_worker_preload_status_and_snapshot(audio_proc):
    import threading
    import time

    # Unknown kinds and missing packages are reported per model, and the worker keeps running.
    result = audio_proc.request("preload", {"device": "cpu", "items": [{"kind": "bogus"}]})
    assert result == {"loaded": [], "errors": {"bogus": result["errors"]["bogus"]}}
    assert "Unknown preload kind" in result["errors"]["bogus"]
    status = audio_proc.request("status", {})
    assert status["loaded"] == [] and status["pid"] == audio_proc.worker_pid

    snap = audio_proc.snapshot()
    assert snap["running"] and snap["busy"] is None and snap["loaded_models"] == []
    assert snap["idle_shutdown_in_sec"] is not None and snap["idle_shutdown_in_sec"] > 0

    # While a request runs, the snapshot answers immediately and names the op.
    t = threading.Thread(target=audio_proc.request, args=("sleep", {"seconds": 1.5}))
    t.start()
    time.sleep(0.5)
    t0 = time.monotonic()
    busy = audio_proc.snapshot()
    assert time.monotonic() - t0 < 0.1 and busy["busy"] == "sleep" and busy["idle_shutdown_in_sec"] is None
    t.join()
    assert audio_proc.snapshot()["busy"] is None
    audio_proc.stop()
    assert audio_proc.snapshot() | {"last_used_at": None} == {
        "label": "test", "python": audio_proc.python, "running": False, "pid": None, "worker_pid": None, "busy": None,
        "loaded_models": [], "started_at": None, "last_used_at": None, "idle_shutdown_in_sec": None,
    }


def test_preload_uses_the_generate_cache_keys(monkeypatch):
    loads = []
    monkeypatch.setattr(audio_worker, "_audiocraft_model", lambda kind, name, device: loads.append((kind, name, device)))
    assert audio_worker.preload("sfx", "cuda:0") == f"{audio_worker.AUDIOGEN_MODEL}@cuda:0"
    assert audio_worker.preload("music", "cpu", model="my/musicgen") == "my/musicgen@cpu"
    assert loads == [("sfx", audio_worker.AUDIOGEN_MODEL, "cuda:0"), ("music", "my/musicgen", "cpu")]
    with pytest.raises(ValueError, match="Unknown preload kind"):
        audio_worker.preload("video", "cpu")


def test_sfx_model_setting_reaches_the_worker(tmp_path, monkeypatch):
    from models.settings import AppSettings
    from workers import audio_client
    from workers.base import GeneratedMedia

    calls = []

    async def fake_sfx(prompt, duration, out, device, python=None, model=None):
        calls.append((prompt, device, python, model))
        return GeneratedMedia(out.with_suffix(".wav"), duration)

    monkeypatch.setattr(audio_client, "generate_sfx", fake_sfx)
    monkeypatch.setattr(gpu_scheduler, "resolve_ffprobe", lambda *_: binaries.ResolvedBinary())
    settings = AppSettings(audiocraft_python="X:/ac/python.exe", audiogen_model="my/audiogen")
    workers = gpu_scheduler.LocalWorkers(settings)
    clip = Clip(id="s1", type="sfx", start_sec=0, duration_sec=2, prompt="door slam")
    ctx = TaskContext(make_timeline(), "cuda:0", tmp_path, {})
    asyncio.run(workers.audio(clip, ctx))
    assert calls == [("door slam", "cuda:0", "X:/ac/python.exe", "my/audiogen")]


def test_audio_prewarm_groups_follow_the_timeline():
    from models.settings import AppSettings

    tl = make_timeline()
    tl.tracks.voiceover.append(Clip(id="vo2", type="tts", start_sec=4, duration_sec=4, text="Again.", prompt="bf_emma"))
    tl.tracks.sfx = [Clip(id="s1", type="sfx", start_sec=0, duration_sec=2, prompt="boom"),
                     Clip(id="s2", type="sfx", start_sec=2, duration_sec=2, prompt="crash")]
    settings = AppSettings(audiocraft_python="X:/ac/python.exe", audiogen_model="my/audiogen")
    from core import model_catalog

    profile = model_catalog.build_profile(settings, {"devices": [{"id": "cuda:0", "memory_gb": 6.0}]})
    groups = gpu_scheduler.audio_prewarm_groups(tl, settings, profile)
    # B10: Whisper size and the music model come from the hardware tier (6 GB: base, MusicGen small);
    # an explicit audiogen_model setting still wins.
    assert groups == {
        None: [{"kind": "speech", "voice": "af_heart"}, {"kind": "speech", "voice": "bf_emma"},
               {"kind": "transcribe", "model": "base"}],
        "X:/ac/python.exe": [{"kind": "music", "model": "facebook/musicgen-small"}, {"kind": "sfx", "model": "my/audiogen"}],
    }
    # Ready clips need nothing; without audiocraft_python music/SFX load in the backend's own worker.
    for _, clips in tl.tracks.by_name():
        for c in clips:
            if c.type in {"tts", "sfx"}:
                c.status = "ready"
    assert gpu_scheduler.audio_prewarm_groups(tl, AppSettings(), profile) == {
        None: [{"kind": "music", "model": "facebook/musicgen-small"}]}


def test_prewarm_runs_groups_concurrently_and_records_errors(monkeypatch):
    from workers import audio_client
    from workers.base import WorkerUnavailable

    seen = []

    async def fake_preload(items, device, python=None):
        seen.append((python, device))
        if python:
            raise WorkerUnavailable("Audio worker Python not found")
        await asyncio.sleep(0.05)
        return {"loaded": [f"kokoro:{items[0]['voice']}@{device}"], "errors": {}}

    monkeypatch.setattr(audio_client, "preload", fake_preload)

    async def main():
        task = audio_client.start_prewarm({None: [{"kind": "speech", "voice": "af_heart"}],
                                           "X:/ac/python.exe": [{"kind": "sfx"}]}, "cuda:0")
        assert task is not None
        assert audio_client.start_prewarm({None: [{"kind": "transcribe"}]}, "cuda:0") is None  # one at a time
        assert audio_client.status()["prewarm"]["state"] == "running"
        return await task

    result = asyncio.run(main())
    assert sorted(seen, key=str) == sorted([(None, "cuda:0"), ("X:/ac/python.exe", "cuda:0")], key=str)
    assert result["state"] == "done" and result["loaded"] == ["kokoro:af_heart@cuda:0"]
    assert "not found" in result["errors"]["sfx"] and result["requested"] == ["speech", "sfx"]
    assert audio_client.start_prewarm({None: []}, "cpu") is None  # nothing to load


def _plan_with_audio():
    from models.plan import ProductionPlan

    return ProductionPlan.model_validate({
        "plan_id": "plan_t", "project_id": "proj_prewarm", "title": "t", "concept": "c",
        "scenes": [{"id": "scene_01", "order": 1, "duration_sec": 4, "visual_prompt": "city", "camera": "static",
                    "narration": "Hello city.", "sfx": ["car horn"]}],
        "audio": {"voice": "af_heart", "music_prompt": "ambient", "generate_captions": True},
        "thumbnail": {"prompt": "poster"},
    })


def test_prewarm_audio_is_skipped_in_mock_mode_and_never_starts_a_job(monkeypatch):
    from api import scheduler_bridge
    from api.jobs import jobs
    from models.settings import AppSettings
    from workers import audio_client

    started = []
    monkeypatch.setattr(audio_client, "start_prewarm", lambda groups, device: started.append((groups, device)) or object())
    from api.hardware import ComputeInfo

    rig = ComputeInfo(backend="cuda", torch_available=True, source="gpu_scheduler", devices=[
        {"id": "cuda:0", "name": "RTX", "memory_gb": 16, "vendor": "nvidia", "runtime": "cuda"},
        {"id": "dml:1", "name": "RX 580", "memory_gb": 8, "vendor": "amd", "runtime": "none"}])
    monkeypatch.setattr(scheduler_bridge, "detect_compute", lambda: rig)
    plan = _plan_with_audio()
    assert scheduler_bridge.prewarm_audio(plan, AppSettings(mock_mode=True)) == {"started": False, "reason": "mock_mode"}
    assert started == []

    before = len(jobs.jobs)
    info = scheduler_bridge.prewarm_audio(plan, AppSettings(mock_mode=False, gpu_mode="multi",
                                                            secondary_audio_llm_device="dml:1"))
    assert info == {"started": True, "device": "dml:1", "models": ["speech", "transcribe", "music", "sfx"]}
    assert started[0][1] == "dml:1" and len(jobs.jobs) == before  # models only: no render job


def test_generate_plan_triggers_prewarm(monkeypatch):
    from fastapi.testclient import TestClient

    from api import showrunner
    from main import app

    calls = []
    monkeypatch.setattr(showrunner.scheduler_bridge, "prewarm_audio", lambda plan, settings: calls.append(plan.plan_id))
    with TestClient(app) as c:
        settings = c.get("/api/settings").json()
        settings["ollama_url"] = "http://127.0.0.1:9"
        c.put("/api/settings", json=settings)
        res = c.post("/api/plan/generate", json={"concept": "a rainy city"})
    assert res.status_code == 200 and calls == [res.json()["plan"]["plan_id"]]


def test_status_reports_workers_comfyui_and_audiocraft_warning(monkeypatch):
    from fastapi.testclient import TestClient

    from api import scheduler_bridge
    from main import app

    monkeypatch.setattr(scheduler_bridge.importlib.util, "find_spec", lambda name: None)
    with TestClient(app) as c:
        settings = c.get("/api/settings").json()
        settings.update({"comfyui_url": "http://127.0.0.1:9", "audiocraft_python": None})
        c.put("/api/settings", json=settings)
        tl = make_timeline(project_id="proj_status")
        assert c.put("/api/projects/proj_status", json=tl.model_dump(mode="json")).status_code == 200

        status = c.get("/api/status", params={"project_id": "proj_status"}).json()
        assert status["scheduler_available"] and status["comfyui"] == {
            "url": "http://127.0.0.1:9", "reachable": False, "error": status["comfyui"]["error"]}
        assert status["audio"]["idle_timeout_sec"] > 0 and isinstance(status["audio"]["workers"], list)
        assert "prewarm" in status["audio"]
        assert len(status["warnings"]) == 1 and "music clips" in status["warnings"][0]

        assert c.get("/api/status").json()["warnings"] == []  # no project: nothing to check
        settings["audiocraft_python"] = "Z:/nope/python.exe"
        c.put("/api/settings", json=settings)
        warnings = c.get("/api/status", params={"project_id": "proj_status"}).json()["warnings"]
        assert len(warnings) == 1 and "missing file" in warnings[0]


def test_llm_written_voice_falls_back_to_a_kokoro_voice():
    # Ollama plans have used free text ("calm narrator") as the voice; Kokoro read "c" as a language code.
    assert audio_worker.kokoro_voice("calm narrator") == "af_heart"
    assert audio_worker.kokoro_voice(None) == "af_heart"
    assert audio_worker.kokoro_voice(" BM_George ") == "bm_george"
    assert audio_worker.kokoro_voice("zf_xiaobei") == "zf_xiaobei"


def test_llm_plans_keep_at_most_two_sfx_per_scene():
    from api.showrunner import GeneratePlanRequest, normalize_plan

    raw = {"title": "t", "audio": {"music_prompt": "m"}, "thumbnail": {"prompt": "p"},
           "scenes": [{"duration_sec": 4, "visual_prompt": "v", "camera": "static", "narration": "",
                       "requires_3d": False, "requires_sim": False, "sfx": [f"fx{i}" for i in range(8)]}]}
    assert normalize_plan(raw, GeneratePlanRequest(concept="c"), "ollama").scenes[0].sfx == ["fx0", "fx1"]


def test_completed_clip_events_carry_their_media():
    rec = Recorder()
    sched = GPUScheduler(mock_mode=False, workers=FakeWorkers(), compute=CPU)
    asyncio.run(sched.run_timeline(make_timeline().model_dump(mode="json"), rec))
    done = {e["clip_id"]: e["result"] for e in rec.events if e.get("status") == "completed" and e.get("clip_id")}
    assert done["v1"] == {"clip": {"id": "v1", "source_path": "lane_b_test/generated/v1.mp4",
                                   "source_in_sec": 0.0, "duration_sec": 4.0, "source_original_path": None}}
    assert done["vo1"]["clip"]["duration_sec"] == 2.5  # narration length travels with it
    assert all(e.get("result") is None for e in rec.events if e.get("stage") == "captions")


# --------------------------------------------------------------------------- B7: fast render pipeline
def _comfy_handler(seen, loras):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/system_stats":
            return httpx.Response(200, json={})
        if request.url.path == "/models/loras":
            return httpx.Response(200, json=loras) if loras is not None else httpx.Response(404)
        if request.url.path == "/prompt":
            seen["workflow"] = json.loads(request.content)["prompt"]
            return httpx.Response(200, json={"prompt_id": "p1"})
        if request.url.path == "/history/p1":
            return httpx.Response(200, json={"p1": {"status": {"completed": True}, "outputs": {
                "51": {"images": [{"filename": "c.mp4", "subfolder": "", "type": "output"}]}}}})
        if request.url.path == "/view":
            return httpx.Response(200, content=b"MP4")
        return httpx.Response(404)
    return handler


def test_fast_preset_uses_distill_lora_few_steps_cfg_1(tmp_path):
    seen = {}
    client = httpx.AsyncClient(transport=httpx.MockTransport(_comfy_handler(seen, [visual_worker.FAST_VIDEO_LORA])))
    media = asyncio.run(visual_worker.generate_video("a cat", 4.0, "9:16", tmp_path / "v", "http://comfy", client=client, seed=1))
    assert media.variant == "fast"
    wf = seen["workflow"]
    assert wf["60"]["class_type"] == "LoraLoaderModelOnly" and wf["60"]["inputs"]["lora_name"] == visual_worker.FAST_VIDEO_LORA
    assert wf["48"]["inputs"]["model"] == ["60", 0]
    assert (wf["3"]["inputs"]["steps"], wf["3"]["inputs"]["cfg"]) == (8, 1.0)
    assert (wf["40"]["inputs"]["width"], wf["40"]["inputs"]["height"]) == (480, 832)


def test_fast_preset_falls_back_to_quality_without_lora_and_pro_overrides(tmp_path):
    seen = {}
    client = httpx.AsyncClient(transport=httpx.MockTransport(_comfy_handler(seen, ["other.safetensors"])))
    asyncio.run(visual_worker.generate_video("a cat", 2.0, "16:9", tmp_path / "v", "http://comfy", client=client))
    assert "60" not in seen["workflow"] and seen["workflow"]["3"]["inputs"]["steps"] == 30
    media = asyncio.run(visual_worker.generate_video("a cat", 2.0, "16:9", tmp_path / "v", "http://comfy",
                                                     client=httpx.AsyncClient(transport=httpx.MockTransport(_comfy_handler(seen, [])))))
    assert media.variant == "quality"
    assert seen["workflow"]["3"]["inputs"]["cfg"] == 6.0

    from models.settings import AppSettings

    opts = visual_worker.video_options_from_settings(
        AppSettings(video_preset="quality", video_steps=12, video_cfg=4.5, video_resolution="360p"))
    client = httpx.AsyncClient(transport=httpx.MockTransport(_comfy_handler(seen, None)))
    asyncio.run(visual_worker.generate_video("a cat", 2.0, "16:9", tmp_path / "v", "http://comfy", client=client,
                                             options=opts))
    wf = seen["workflow"]
    assert (wf["3"]["inputs"]["steps"], wf["3"]["inputs"]["cfg"]) == (12, 4.5)
    assert (wf["40"]["inputs"]["width"], wf["40"]["inputs"]["height"]) == (640, 352)
    for table in visual_worker.VIDEO_RESOLUTIONS.values():
        assert all(w % 16 == 0 and h % 16 == 0 for w, h in table.values())


def test_thumbnail_frame_command_and_source_choice(tmp_path, monkeypatch):
    cmd = visual_worker.thumbnail_frame_command("ffmpeg", tmp_path / "v.mp4", tmp_path / "t.png", 1280, 720)
    assert cmd[0] == "ffmpeg" and "-frames:v" in cmd and str(tmp_path / "t.png") == cmd[-1]
    vf = cmd[cmd.index("-vf") + 1]
    assert vf.startswith("thumbnail=") and "crop=1280:720" in vf

    monkeypatch.setattr(gpu_scheduler.paths, "MEDIA_ROOT", tmp_path)
    tl = make_timeline()
    assert gpu_scheduler.thumbnail_source_media(tl) is None  # nothing rendered yet
    (tmp_path / "v2.mp4").write_bytes(b"x")
    (tmp_path / "v1.mp4").write_bytes(b"x")
    tl.find_clip("v2")[1].source_path = "v2.mp4"
    assert gpu_scheduler.thumbnail_source_media(tl) == tmp_path / "v2.mp4"
    tl.find_clip("v1")[1].source_path = "v1.mp4"
    assert gpu_scheduler.thumbnail_source_media(tl) == tmp_path / "v1.mp4"  # opening shot wins


def test_frame_thumbnail_with_real_ffmpeg(tmp_path):
    ffmpeg = binaries.resolve_ffmpeg(None).path
    if not ffmpeg:
        pytest.skip("ffmpeg not installed")
    import subprocess

    video = tmp_path / "clip.mp4"
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=s=832x480:r=16:d=2", "-pix_fmt", "yuv420p", str(video)], check=True)
    # The way the scheduler calls it (to_thread_cancellable passes cancel=): this broke every real thumbnail.
    import asyncio

    from core.proc import to_thread_cancellable

    media = asyncio.run(to_thread_cancellable(visual_worker.extract_thumbnail_frame, ffmpeg, video, "16:9", tmp_path / "thumb"))
    assert media.path == tmp_path / "thumb.png" and media.path.stat().st_size > 1000
    probe = binaries.resolve_ffprobe(ffmpeg).path
    if probe:
        out = subprocess.run([probe, "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                              str(media.path)], capture_output=True, text=True).stdout.strip()
        assert out == "1280,720"


def test_events_carry_elapsed_eta_and_stage_timings(tmp_path):
    from core import timings

    workers = FakeWorkers(delay=0.01)
    sched = GPUScheduler(mock_mode=False, workers=workers, compute=CPU)
    sched.history = timings.TimingHistory(path=tmp_path / "t.json")
    rec = Recorder()
    asyncio.run(sched.run_timeline(make_timeline().model_dump(mode="json"), rec))
    assert rec.events[0]["eta_sec"] > 0  # defaults before any history
    done = [e for e in rec.events if e["status"] == "completed"]
    assert all(e["elapsed_sec"] is not None and e["elapsed_sec"] >= 0 for e in done)
    assert done[-1]["eta_sec"] == 0.0
    assert set(sched.last_timings) >= {"audio", "visual", "thumbnail", "captions", "sim"}
    saved = json.loads((tmp_path / "t.json").read_text(encoding="utf-8"))
    assert "visual:quality" in saved and "thumbnail:frame" in saved
    # Second run: ETA comes from this machine's history.
    rec2 = Recorder()
    sched2 = GPUScheduler(mock_mode=False, workers=FakeWorkers(delay=0.01), compute=CPU)
    sched2.history = timings.TimingHistory(path=tmp_path / "t.json")
    asyncio.run(sched2.run_timeline(make_timeline().model_dump(mode="json"), rec2))
    first_done = next(e for e in rec2.events if e["status"] == "completed")
    assert first_done["eta_source"] == "history" and first_done["eta_sec"] < 5


def test_timing_history_scales_with_clip_length(tmp_path):
    from core.timings import TimingHistory

    h = TimingHistory(path=tmp_path / "t.json")
    h.record("visual:fast", "visual", 40.0, clip_sec=4.0)
    assert h.estimate("visual:fast", "visual", 8.0) == (80.0, True)
    h.record("visual:fast", "visual", 20.0, clip_sec=4.0)  # EMA moves toward 5 s/clip-second
    assert 5.0 < h.estimate("visual:fast", "visual", 1.0)[0] < 10.0
    assert h.estimate("thumbnail:frame", "thumbnail") == (2.0, False)
    assert TimingHistory(path=tmp_path / "t.json", mock=True).estimate("visual:fast", "visual", 4)[1] is False


def test_torch_device_falls_back_to_cpu_without_cuda(monkeypatch):
    """A worker venv with a CPU-only torch (the AudioCraft one) must not be handed cuda:0."""
    import sys
    import types

    from core.devices import torch_device

    fake = types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda: False),
                                 backends=types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: False)))
    monkeypatch.setitem(sys.modules, "torch", fake)
    assert torch_device("cuda:0") == "cpu"
    assert torch_device("mps") == "cpu"
    fake.cuda.is_available = lambda: True
    assert torch_device("cuda:0") == "cuda:0"


def test_failures_never_move_the_bar_and_the_same_video_error_twice_stops_the_rest():
    from models.timeline import Clip

    class SameError(FakeWorkers):
        async def visual(self, clip, ctx, condition_dir):
            self.calls.append(("visual", clip.id, ctx.device))
            raise RuntimeError("ComfyUI execution failed: [KSampler] OSError: [Errno 32] Broken pipe")

    tl = make_timeline()
    tl.tracks.video_main = [Clip(id=f"v{i}", type="ai_video", start_sec=4 * (i - 1), duration_sec=4, prompt=f"shot {i}") for i in range(1, 5)]
    workers = SameError()
    sched = GPUScheduler(mock_mode=False, workers=workers, compute=CPU)
    rec = Recorder()
    out = Timeline.model_validate(asyncio.run(sched.run_timeline(tl.model_dump(mode="json"), rec)))
    assert len([c for c in workers.calls if c[0] == "visual"]) == 2  # then the other two are not started
    assert all(out.find_clip(f"v{i}")[1].status == "failed" for i in range(1, 5))
    stops = [e for e in rec.events if e.get("stopped")]
    assert len(stops) == 1 and "Broken pipe" in stops[0]["message"]
    assert sum(1 for e in rec.events if str(e.get("task_id", "")).startswith("visual_") and "render stopped" in e.get("message", "")) == 2
    # The bar only counts clips that worked: after all those failures it is still where the successes left it.
    failed_progress = [e["progress"] for e in rec.events if e.get("status") == "failed" and "progress" in e]
    ok = [e["progress"] for e in rec.events if e.get("status") == "completed" and "progress" in e]
    assert max(failed_progress) <= max(ok + [0.0]) + 1e-9


def test_sound_clips_without_a_sound_model_are_skipped_not_failed(monkeypatch, tmp_path):
    from workers import audio_client

    monkeypatch.setattr(audio_client, "sound_model_available", lambda settings: False)
    sched = GPUScheduler(mock_mode=False, compute=CPU)
    sched.workers = gpu_scheduler.LocalWorkers(gpu_scheduler.AppSettings())

    async def fake_execute(task, ctx, state):
        clip = ctx.timeline.find_clip(task.clip_id)[1] if task.clip_id else None
        if clip is not None and clip.type in ("music", "sfx"):
            await sched.workers.audio(clip, ctx)

    monkeypatch.setattr(sched, "_execute", fake_execute)
    rec = Recorder()
    out = Timeline.model_validate(asyncio.run(sched.run_timeline(make_timeline().model_dump(mode="json"), rec)))
    assert out.find_clip("m1")[1].status == "planned"
    music = [e for e in rec.events if e.get("clip_id") == "m1" and e.get("status") in ("completed", "failed")]
    assert music and all(e["status"] == "completed" and e.get("skipped") for e in music)
    assert not any(e.get("status") == "failed" for e in rec.events)


def test_hardware_explains_an_nvenc_driver_too_old(monkeypatch):
    from api import hardware
    from core import binaries

    err = ("[h264_nvenc @ 0x1] Driver does not support the required nvenc API version. Required: 13.1 Found: 12.2\n"
           "[h264_nvenc @ 0x1] The minimum required Nvidia driver for nvenc is 610.00 or newer")
    monkeypatch.setattr(binaries, "encoder_test_error", lambda f, e: err)
    note = hardware.encoder_note("ffmpeg", ("h264_nvenc", "h264_qsv"), "h264_qsv")
    assert "610.00 or newer" in note and "h264_qsv" in note
    assert hardware.encoder_note("ffmpeg", ("h264_nvenc",), "h264_nvenc") is None
    assert hardware.encoder_note("ffmpeg", ("h264_qsv",), "h264_qsv") is None


def test_video_settings_are_stripped_from_sound_prompts():
    from api.showrunner import clean_sound_prompt

    assert clean_sound_prompt("Uplifting and motivational music, 1920x1080, 9:16 aspect ratio") == "Uplifting and motivational music"
    assert clean_sound_prompt("gentle rain, 4K, 30 fps") == "gentle rain"
    assert clean_sound_prompt("clock ticking") == "clock ticking"


def test_plans_leave_out_sound_when_no_sound_model(monkeypatch):
    from api import showrunner
    from workers import audio_client

    req = showrunner.GeneratePlanRequest(concept="a cat on a windowsill", target_duration_sec=8)
    plan = showrunner.mock_plan(req)
    plan = plan.model_copy(update={"scenes": [s.model_copy(update={"sfx": ["purring"]}) for s in plan.scenes]})
    resp = showrunner.GeneratePlanResponse(plan=plan, source="mock")
    assert showrunner.without_sound(resp).sound_note is None  # conftest: a sound model is installed
    monkeypatch.setattr(audio_client, "sound_model_available", lambda settings: False)
    out = showrunner.without_sound(resp)
    assert out.sound_note and not out.plan.audio.music_prompt and all(not s.sfx for s in out.plan.scenes)
    assert out.plan.scenes[0].narration == plan.scenes[0].narration


def test_fast_preset_without_causvid_tells_the_user():
    class NoLoras:
        async def list_models(self, folder):
            return []

    heard = []

    async def notice(text):
        heard.append(text)

    async def run():
        token = visual_worker.notice_callback.set(notice)
        try:
            return await visual_worker._pick_video_workflow(NoLoras(), None, {}, visual_worker.VideoOptions(preset="fast"))
        finally:
            visual_worker.notice_callback.reset(token)

    _wf, values, variant = asyncio.run(run())
    assert variant == "quality" and values["STEPS"] == 30
    assert heard and "CausVid" in heard[0] and "Quality" in heard[0]
