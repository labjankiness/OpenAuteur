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
