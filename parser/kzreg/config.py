"""Configuration and .env loading."""
import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DEFAULT_OUT_DIR = ROOT / "out"
FIELD_MAP_PATH = DATA_DIR / "field_map.json"
AFSA_CACHE_PATH = DATA_DIR / "afsa_emails.json"

API_BASE = "https://data.egov.kz/api/v4"
DATASET = "gbd_ul"
DATASET_VERSION = "v1"


def load_dotenv():
    """Read KEY=VALUE lines from .env into os.environ (existing vars win)."""
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def api_key():
    load_dotenv()
    key = os.environ.get("DATA_EGOV_API_KEY", "").strip()
    if not key:
        raise SystemExit(
            "DATA_EGOV_API_KEY is not set.\n"
            "  1. Register at https://data.egov.kz/\n"
            "  2. Create a key at https://data.egov.kz/profile/apikeylist\n"
            "  3. Put it in .env as DATA_EGOV_API_KEY=..."
        )
    return key


def out_dir():
    """Where the .xlsx files go.

    Overridable via KZREG_OUT_DIR in .env so the folder can point straight at a
    OneDrive/SharePoint synced library - then the sync client does the upload
    and no credentials are needed anywhere in this project.
    """
    load_dotenv()
    custom = os.environ.get("KZREG_OUT_DIR", "").strip().strip('"').strip("'")
    if custom:
        return Path(os.path.expandvars(custom)).expanduser()
    return DEFAULT_OUT_DIR


def ensure_dirs():
    for d in (DATA_DIR, RAW_DIR, out_dir()):
        d.mkdir(parents=True, exist_ok=True)
