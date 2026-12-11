"""The app version: single source of truth for the API, the update check and the installer build.

``installer/build.py`` defaults ``--version`` to this value and ``desktop/package.json`` is kept equal
(``backend/tests/test_updates.py`` checks it). Bump it for every release you tag on GitHub.
"""

APP_VERSION = "0.3.0"

COMFYUI_PINNED_VERSION = "v0.47.5"
"""The ComfyUI release the bundled workflows were verified against (``docs/PROGRESS.md``: ComfyUI 0.47). The app installs
and updates its managed ComfyUI to exactly this tag. ``OPENAUTEUR_COMFYUI_VERSION`` overrides it (``latest`` = newest
release). Bump it only after re-checking the workflows in ``shared/workflows/`` against the new ComfyUI."""
