import os
import sys
import tempfile
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent

_tmp = Path(tempfile.mkdtemp(prefix="openauteur_test_"))
os.environ["OPENAUTEUR_MEDIA_ROOT"] = str(_tmp / "projects")
os.environ["OPENAUTEUR_SETTINGS"] = str(_tmp / "settings.json")

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
