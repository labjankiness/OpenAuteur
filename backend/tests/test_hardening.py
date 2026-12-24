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
