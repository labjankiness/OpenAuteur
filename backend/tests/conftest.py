import os
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent

_tmp = Path(tempfile.mkdtemp(prefix="openauteur_test_"))
os.environ["OPENAUTEUR_MEDIA_ROOT"] = str(_tmp / "projects")
os.environ["OPENAUTEUR_SETTINGS"] = str(_tmp / "settings.json")
os.environ["OPENAUTEUR_MOCK"] = "1"  # mock mode only exists for tests and developer demos
os.environ["OPENAUTEUR_MOCK_DELAY"] = "0"
os.environ.setdefault("OPENAUTEUR_NO_COMFYUI_AUTOSTART", "1")  # tests never start a real ComfyUI
# Starlette's TestClient sends "Host: testserver"; the app otherwise answers on loopback hosts only.
os.environ.setdefault("OPENAUTEUR_ALLOWED_HOSTS", "testserver")

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
