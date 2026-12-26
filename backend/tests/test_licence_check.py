"""Prompt B11 part 3: POST /api/plan/licence-check warns about non-commercial models on monetised platforms."""

import pytest
from fastapi.testclient import TestClient

from api import licence_check, scheduler_bridge
from core import model_catalog
from main import app
from models import ProductionPlan
from functools import partial

from models.settings import AppSettings as _AppSettings

# These tests cover the fast (CausVid) preset; the app default is quality since 0.3.5.
AppSettings = partial(_AppSettings, video_preset="fast")


def gpu(vram):
    return {"backend": "cuda", "devices": [{"id": "cuda:0", "name": "GPU", "memory_gb": vram, "runtime": "cuda"}]}


def make_plan(preset="youtube", music="", narration="Hello", sfx=None):
    return ProductionPlan.model_validate({
        "plan_id": "p1", "platform_preset": preset,
        "audio": {"voice": "af_heart", "music_prompt": music, "generate_captions": True},
        "scenes": [{"id": "s1", "order": 1, "duration_sec": 4, "visual_prompt": "a fox", "narration": narration, "sfx": sfx or []}],
    })


def check(plan, settings=None, vram=16.0):
    settings = settings or AppSettings()
    return licence_check.check_plan(plan, settings, model_catalog.build_profile(settings, gpu(vram)))


def test_default_fast_preset_is_flagged_for_monetised_platforms():
    for preset in ("youtube", "youtube_shorts", "tiktok", "instagram_reels"):
        report = check(make_plan(preset))
        assert report["warn"] and report["monetisable"] and report["video_preset"] == "fast"
        offence = report["offending"][0]
        assert (offence["task"], offence["model_id"], offence["part"], offence["via_preset"]) == ("video", "wan21_1_3b", "CausVid LoRA", "fast")
        assert "CC BY-NC-SA" in offence["licence"]


def test_not_monetised_platform_is_not_warned_and_offers_nothing():
    report = check(make_plan("custom"))
    assert report["offending"] and not report["warn"] and not report["monetisable"] and report["actions"] == []


def test_quality_preset_is_commercial_for_the_wan_weights():
    report = check(make_plan(), AppSettings(video_preset="quality"))
    assert not report["warn"] and report["offending"] == []


def test_a_user_supplied_fast_lora_is_not_judged_as_causvid():
    assert not check(make_plan(), AppSettings(video_fast_lora="my_own_lora.safetensors"))["warn"]
    assert check(make_plan(), AppSettings(video_fast_lora="Wan21_CausVid_custom.safetensors"))["warn"]


def test_suggests_quality_preset_then_ltx_and_wan22_as_commercial_alternatives():
    report = check(make_plan())
    kinds = [(a["kind"], a["value"]) for a in report["actions"]]
    assert kinds[0] == ("video_preset", "quality")
    assert ("model_choice", "ltxv_2b_distilled") in kinds  # fast, free below US$10M revenue
    alts = report["offending"][0]["alternatives"]
    ids = [a["model_id"] for a in alts]
    assert ids[0] == "ltxv_2b_distilled" and "wan22_5b" in ids and "wan21_1_3b" not in ids
    by_id = {a["model_id"]: a for a in alts}
    assert by_id["ltxv_2b_distilled"]["commercial"] == "limited" and by_id["wan22_5b"]["commercial"] == "yes"
    assert all(a["commercial"] in {"yes", "limited"} for a in alts)


def test_alternatives_respect_the_gpu_and_the_catalog_licences():
    ids = [a["model_id"] for a in check(make_plan(), vram=6.0)["offending"][0]["alternatives"]]
    assert "wan22_14b_fp8" not in ids and "wan21_14b_fp8" not in ids  # would not fit a 6 GB card
    licences = {m["id"]: m["license"]["commercial"] for m in model_catalog.load_catalog()["models"]}
    assert ids and all(licences[i] in {"yes", "limited"} for i in ids)


def test_non_video_models_count_only_when_the_plan_uses_them():
    quality = AppSettings(video_preset="quality")
    assert check(make_plan(music=""), quality)["offending"] == []
    report = check(make_plan(music="calm piano", sfx=["door"]), quality)
    assert {o["model_id"] for o in report["offending"]} == {"musicgen_small", "audiogen_medium"}
    music = next(o for o in report["offending"] if o["task"] == "music")
    assert music["alternatives"] == []  # no commercial music model in the catalog
    assert ("clear_music", "") in [(a["kind"], a["value"]) for a in report["actions"]]
    # SFX has a commercially usable (limited) alternative in the catalog, but it is not wired yet
    sfx = next(o for o in report["offending"] if o["task"] == "sfx")
    assert all(a["model_id"] != "audiogen_medium" for a in sfx["alternatives"])


def test_user_model_choices_are_respected():
    settings = AppSettings(video_preset="quality", model_choices={"image": "flux_dev_fp8", "video": "ltxv_2b_distilled"}, thumbnail_source="flux")
    report = check(make_plan(), settings)
    assert [(o["task"], o["model_id"], o["via_preset"]) for o in report["offending"]] == [("image", "flux_dev_fp8", None)]
    # ... and a commercial choice for the music/video removes the warning
    assert not check(make_plan(), AppSettings(model_choices={"video": "wan22_5b"}))["warn"]


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(scheduler_bridge, "MOCK_TASK_DELAY_SEC", 0.0)
    with TestClient(app) as c:
        yield c


def test_licence_check_endpoint_is_read_only(client):
    # Pin the video model and preset: the default depends on the detected GPU.
    settings = client.get("/api/settings").json()
    settings.update(video_preset="fast", model_choices={"video": "wan21_1_3b"}, video_fast_lora=None)
    assert client.put("/api/settings", json=settings).status_code == 200
    before = client.get("/api/settings").json()
    res = client.post("/api/plan/licence-check", json={"plan": make_plan("youtube").model_dump(mode="json")})
    assert res.status_code == 200
    body = res.json()
    assert body["platform_preset"] == "youtube" and body["monetisable"] is True
    assert body["warn"] is True and body["offending"][0]["model_id"] == "wan21_1_3b"
    assert client.get("/api/settings").json() == before
