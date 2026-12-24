"""Prompt B13 (starter pack + in-app package install). Everything is mocked: no download, no real pip."""

import asyncio
import hashlib
import io
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

from api import models_api, packages_install, setup_check, starter_pack
from core import model_catalog
from models.settings import AppSettings

CATALOG = model_catalog.load_catalog()
TIERS = {t["id"]: t for t in CATALOG["tiers"]}


def gpu(vram, vendor="nvidia"):
    return {"backend": "cuda", "devices": [{"id": "cuda:0", "name": "GPU", "memory_gb": vram, "vendor": vendor, "runtime": "cuda"}]}


def ollama_client(names):
    def handler(request):
        return httpx.Response(200, json={"models": [{"name": n} for n in names]})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# --------------------------------------------------------------------------- starter pack plan
@pytest.mark.parametrize("vram,tier,chat", [(6.0, "6gb", "qwen2.5:7b"), (12.0, "12gb", "qwen2.5:7b"),
                                              (24.0, "24gb", "qwen2.5:14b"), (48.0, "48gb", "qwen2.5:14b")])
def test_starter_chat_model_is_commercially_licensed_and_small(vram, tier, chat):
    picked = starter_pack.starter_chat_model(TIERS[tier], vram, CATALOG)
    assert picked["license"]["commercial"] == "yes" and picked["size_gb"] <= starter_pack.MAX_CHAT_GB
    assert picked["id"] == chat or picked["id"].startswith("qwen2.5")


def test_plan_lists_sizes_and_licences_and_keeps_causvid_optional(tmp_path, monkeypatch):
    (tmp_path / "models" / "vae").mkdir(parents=True)
    (tmp_path / "models" / "vae" / "wan_2.1_vae.safetensors").write_bytes(b"x")
    monkeypatch.setenv("OPENAUTEUR_COMFYUI_DIR", str(tmp_path))
    settings = AppSettings()
    plan = asyncio.run(starter_pack.build_plan(settings, gpu(16.0), ollama_client(["qwen2.5:7b"])))
    assert plan["tier"]["id"] == "16gb" and plan["comfyui_models_dir"].endswith("/models")
    kinds = {i["id"]: i for i in plan["items"]}
    assert set(kinds) == {"qwen2.5:7b", "wan21_1_3b", "kokoro", "whisper_small"}
    assert kinds["qwen2.5:7b"]["installed"] is True and kinds["qwen2.5:7b"]["missing_gb"] == 0
    video = kinds["wan21_1_3b"]
    assert [f["file"] for f in video["files"]] == ["wan2.1_t2v_1.3B_fp16.safetensors", "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "wan_2.1_vae.safetensors"]
    assert [f["present"] for f in video["files"]] == [False, False, True]
    assert video["missing_gb"] == pytest.approx(2.84 + 6.74) and video["license"]["commercial"] == "yes"
    assert all(i["license"]["commercial"] == "yes" for i in plan["items"])
    assert plan["optional"][0]["license"]["name"].startswith("CC BY-NC-SA") and plan["optional"][0]["license"]["commercial"] == "no"
    assert plan["quality_preset_needed"] is True
    assert plan["total_missing_gb"] == pytest.approx(video["missing_gb"])


def test_plan_without_comfyui_folder_or_ollama_says_what_is_missing(monkeypatch):
    monkeypatch.delenv("OPENAUTEUR_COMFYUI_DIR", raising=False)

    def down(request):
        raise httpx.ConnectError("no ollama")

    plan = asyncio.run(starter_pack.build_plan(AppSettings(), gpu(8.0), httpx.AsyncClient(transport=httpx.MockTransport(down))))
    video = next(i for i in plan["items"] if i["kind"] == "comfyui")
    assert plan["comfyui_models_dir"] is None and video["installed"] is None and "ComfyUI folder" in video["note"]
    assert next(i for i in plan["items"] if i["kind"] == "ollama")["installed"] is None


def test_download_endpoint_needs_confirm_and_skips_causvid_unless_opted_in(monkeypatch, tmp_path):
    from main import app

    seen = []

    def handler(request):
        seen.append(request.url.path.split("/")[-1])
        return httpx.Response(200, content=b"data", headers={"content-length": "4"})

    monkeypatch.setattr(models_api, "client_factory", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(models_api, "downloads", models_api.DownloadManager())
    monkeypatch.setattr(starter_pack.models_api, "downloads", models_api.downloads)
    (tmp_path / "models").mkdir()
    monkeypatch.setenv("OPENAUTEUR_COMFYUI_DIR", str(tmp_path))
    with TestClient(app) as c:
        original = c.get("/api/settings").json()
        c.put("/api/settings", json={**original, "comfyui_dir": None, "video_preset": "fast"})
        assert c.get("/api/setup/starter-pack").status_code == 200
        assert c.post("/api/setup/starter-pack/download", json={}).status_code == 400
        assert seen == []  # nothing downloads without a confirmed click
        res = c.post("/api/setup/starter-pack/download", json={"confirm": True, "set_quality_preset": True})
        assert res.status_code == 200 and res.json()["preset_changed"] is True
        for _ in range(100):
            if c.get("/api/models/downloads").json()[0]["status"] != "running" and not models_api.downloads.active_for("wan21_1_3b"):
                break
            import time; time.sleep(0.02)
        assert sorted(seen) == ["umt5_xxl_fp8_e4m3fn_scaled.safetensors", "wan2.1_t2v_1.3B_fp16.safetensors", "wan_2.1_vae.safetensors"]
        assert c.get("/api/settings").json()["video_preset"] == "quality"
        c.put("/api/settings", json=original)


# --------------------------------------------------------------------------- resumable downloads + sha256
def range_client(body, log):
    def handler(request):
        rng = request.headers.get("range")
        log.append(rng)
        if rng:
            start = int(rng.split("=")[1].rstrip("-"))
            if start >= len(body):
                return httpx.Response(416, headers={"content-range": f"bytes */{len(body)}"})
            part = body[start:]
            return httpx.Response(206, content=part, headers={"content-length": str(len(part)), "content-range": f"bytes {start}-{len(body) - 1}/{len(body)}"})
        return httpx.Response(200, content=body, headers={"content-length": str(len(body))})
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


def model_with(sha=None, size=1e-5):
    return {"id": "m", "name": "M", "files": [{"folder": "vae", "file": "a.safetensors", "url": "https://example.test/a", "size_gb": size, **({"sha256": sha} if sha else {})}]}


def run_download(model, tmp_path, factory):
    manager = models_api.DownloadManager()

    async def go():
        item = manager.start(model, tmp_path, factory)
        await manager.tasks[item["id"]]
        return item

    return asyncio.run(go())


def test_partial_download_resumes_with_a_range_request_and_verifies_sha256(tmp_path):
    body = bytes(range(256)) * 8
    (tmp_path / "vae").mkdir()
    (tmp_path / "vae" / "a.safetensors.part").write_bytes(body[:700])
    log = []
    item = run_download(model_with(hashlib.sha256(body).hexdigest()), tmp_path, range_client(body, log))
    assert log == ["bytes=700-"]
    assert item["status"] == "done" and item["bytes_done"] == item["bytes_total"] == len(body)
    assert item["files"][0]["resumed_from"] == 700
    assert (tmp_path / "vae" / "a.safetensors").read_bytes() == body
    assert not list(tmp_path.rglob("*.part"))


def test_server_that_ignores_range_restarts_the_file(tmp_path):
    body = b"0123456789" * 50
    (tmp_path / "vae").mkdir()
    (tmp_path / "vae" / "a.safetensors.part").write_bytes(b"junk")

    def handler(request):
        return httpx.Response(200, content=body, headers={"content-length": str(len(body))})

    item = run_download(model_with(), tmp_path, lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert item["status"] == "done" and (tmp_path / "vae" / "a.safetensors").read_bytes() == body


def test_complete_part_file_is_accepted_on_416(tmp_path):
    body = b"abcdef" * 20
    (tmp_path / "vae").mkdir()
    (tmp_path / "vae" / "a.safetensors.part").write_bytes(body)
    item = run_download(model_with(hashlib.sha256(body).hexdigest()), tmp_path, range_client(body, []))
    assert item["status"] == "done" and (tmp_path / "vae" / "a.safetensors").read_bytes() == body


def test_checksum_mismatch_discards_the_file(tmp_path):
    body = b"payload" * 30
    item = run_download(model_with("0" * 64), tmp_path, range_client(body, []))
    assert item["status"] == "failed" and "checksum" in item["error"]
    assert not list(tmp_path.rglob("a.safetensors*"))


# --------------------------------------------------------------------------- package install
def test_torch_index_matches_the_gpu_without_torch():
    assert setup_check.torch_index_for(gpu(16.0), "Windows") == "cu128"
    assert setup_check.torch_index_for(gpu(8.0), "Linux") == "cu128"
    assert setup_check.torch_index_for({"devices": [{"id": "cpu", "vendor": "cpu"}]}, "Linux") == "cpu"
    assert setup_check.torch_index_for({"devices": [{"id": "dml:0", "vendor": "amd"}]}, "Windows") == "cpu"
    assert setup_check.torch_index_for(gpu(16.0), "Darwin") == "default"
    assert setup_check.torch_install_args("cu130") == ["torch<2.16", "torchaudio<2.16", "--index-url", "https://download.pytorch.org/whl/cu130"]
    assert setup_check.torch_install_args("default") == ["torch<2.16", "torchaudio<2.16"]
    with pytest.raises(ValueError):
        setup_check.torch_install_args("https://evil.example/simple")
    assert "whl/cpu" in setup_check.packages_install_command("cpu") and sys.executable in setup_check.packages_install_command("cpu")


def test_steps_skip_torch_when_it_is_already_installed(tmp_path):
    req = tmp_path / "requirements-ai.txt"
    fresh = packages_install.build_steps("cu128", None, req)
    assert fresh[0]["argv"][:4] == [sys.executable, "-m", "pip", "install"] and "--index-url" in fresh[0]["argv"]
    assert fresh[1]["argv"][-2:] == ["-r", str(req)]
    kept = packages_install.build_steps("cu128", "2.7.0+cu128", req)
    assert kept[0]["argv"] is None and "already installed" in kept[0]["note"] and kept[1]["argv"]


class FakeProc:
    def __init__(self, lines, code):
        self.stdout = io.StringIO("".join(lines))
        self.code = code

    def wait(self):
        return self.code

    def terminate(self):
        pass


def test_install_endpoint_needs_confirm_streams_lines_and_rejects_a_second_run(monkeypatch):
    from main import app

    calls = []

    def fake_popen(argv, **kwargs):
        calls.append(argv)
        assert kwargs.get("shell") in (None, False) and isinstance(argv, list)
        return FakeProc([f"Collecting {argv[4] if len(argv) > 4 else ''}\n", "Successfully installed things\n"], 0)

    monkeypatch.setattr(packages_install, "_popen", fake_popen)
    monkeypatch.setattr(packages_install, "installed_torch_version", lambda: None)
    monkeypatch.setattr(packages_install, "job", packages_install.InstallJob())
    with TestClient(app) as c:
        assert c.post("/api/setup/packages/install", json={}).status_code == 400
        assert calls == []
        assert c.post("/api/setup/packages/install", json={"confirm": True, "torch_index": "bogus"}).status_code == 400
        res = c.post("/api/setup/packages/install", json={"confirm": True, "torch_index": "cpu"})
        assert res.status_code == 200 and res.json()["torch_index"] == "cpu"
        packages_install.job.thread.join(5)
        done = c.get("/api/setup/packages/install").json()
        assert done["status"] == "done" and done["step"] == done["steps_total"] == 2
        texts = [line["text"] for line in done["lines"]]
        assert any("Successfully installed" in t for t in texts) and any("whl/cpu" in t for t in texts)
        assert c.get(f"/api/setup/packages/install?after={done['last_seq']}").json()["lines"] == []
        assert len(calls) == 2 and "whl/cpu" in " ".join(calls[0]) and calls[1][-2] == "-r"


def test_failed_pip_reports_the_step_and_a_running_install_blocks_another(monkeypatch):
    from main import app

    release = __import__("threading").Event()

    class Slow(FakeProc):
        def wait(self):
            release.wait(5)
            return 1

    monkeypatch.setattr(packages_install, "_popen", lambda argv, **kw: Slow(["ERROR: no matching distribution\n"], 1))
    monkeypatch.setattr(packages_install, "installed_torch_version", lambda: "2.7.0+cu128")
    monkeypatch.setattr(packages_install, "job", packages_install.InstallJob())
    with TestClient(app) as c:
        assert c.post("/api/setup/packages/install", json={"confirm": True}).status_code == 200
        assert c.post("/api/setup/packages/install", json={"confirm": True}).status_code == 409
        release.set()
        packages_install.job.thread.join(5)
        out = c.get("/api/setup/packages/install").json()
        assert out["status"] == "failed" and "pip exited with code 1" in out["error"]
        assert any("no matching distribution" in line["text"] for line in out["lines"])
        status = c.get("/api/setup/packages").json()
        assert status["torch_version"] == "2.7.0+cu128" and status["torch_index"] in setup_check.TORCH_INDEXES


def test_amd_edition_uses_directml_on_windows(monkeypatch):
    amd = {"devices": [{"id": "dml:0", "vendor": "amd"}]}
    assert setup_check.torch_index_for(amd, "Windows") == "cpu"  # main build: unchanged
    monkeypatch.setenv("OPENAUTEUR_EDITION", "amd")
    assert setup_check.torch_index_for(amd, "Windows") == "directml"
    assert setup_check.torch_index_for(amd, "Linux") == "cpu"
    assert setup_check.torch_index_for(gpu(8.0), "Windows") == "cu128"  # NVIDIA still wins
    assert setup_check.torch_install_args("directml")[0] == "torch-directml"
    assert "directml" in setup_check.TORCH_INDEXES


def test_amd_edition_starter_pack_is_image_only(monkeypatch):
    from api import starter_pack

    assert starter_pack.pack_model() == "wan21_1_3b"
    monkeypatch.setenv("OPENAUTEUR_EDITION", "amd")
    assert starter_pack.pack_model() == "sdxl_lightning_4step"
