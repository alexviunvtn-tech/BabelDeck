import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = APP_ROOT / "models"
THEMES_DIR = APP_ROOT / "themes"


def _data_dir() -> Path:
    """%APPDATA%\\BabelDeck. A folder from the Agent Panel days (%APPDATA%\\AgentPanel) is renamed once;
    if it can't be (locked by a running panel), it stays in use. BABELDECK_DATA or AGENT_PANEL_DATA override."""
    env = os.environ.get("BABELDECK_DATA") or os.environ.get("AGENT_PANEL_DATA")
    if env:
        return Path(env)
    base = Path(os.environ.get("APPDATA", Path.home()))
    new, legacy = base / "BabelDeck", base / "AgentPanel"
    if not new.exists() and legacy.is_dir():
        try:
            legacy.rename(new)
        except OSError:
            return legacy
    return new


DATA_DIR = _data_dir()


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
