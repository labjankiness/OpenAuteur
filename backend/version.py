"""The app version: single source of truth for the API, the update check and the installer build.

``installer/build.py`` defaults ``--version`` to this value and ``desktop/package.json`` is kept equal
(``backend/tests/test_updates.py`` checks it). Bump it for every release you tag on GitHub.
"""

APP_VERSION = "0.2.0"
