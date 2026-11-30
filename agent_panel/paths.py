import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("AGENT_PANEL_DATA") or Path(os.environ.get("APPDATA", Path.home())) / "AgentPanel")
MODELS_DIR = APP_ROOT / "models"
THEMES_DIR = APP_ROOT / "themes"


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
