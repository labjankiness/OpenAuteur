"""Which build of OpenAuteur this is. The default (main) build targets NVIDIA GPUs. The "amd" edition (a separate beta
installer) is for AMD / old GPUs on Windows: PyTorch runs through DirectML and the starter pack is image-only.
The installer writes ``edition.txt``; the desktop app passes it on as ``OPENAUTEUR_EDITION``."""

from __future__ import annotations

import os

AMD = "amd"


def edition() -> str:
    return os.environ.get("OPENAUTEUR_EDITION", "").strip().lower()


def is_amd() -> bool:
    return edition() == AMD
