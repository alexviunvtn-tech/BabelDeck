"""Create a desktop shortcut "Agent Panel" that starts the panel without a console window.

Usage:  .venv\\Scripts\\python tools\\make_shortcut.py
The icon is rendered from the default theme's splash logo into %APPDATA%\\AgentPanel\\agent_panel.ico.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

from agent_panel.paths import DATA_DIR, ensure_dirs  # noqa: E402

PS = r"""
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:AP_LINK)
$s.TargetPath = $env:AP_TARGET
$s.Arguments = '-m agent_panel'
$s.WorkingDirectory = $env:AP_ROOT
$s.IconLocation = $env:AP_ICON
$s.Description = 'Agent Panel'
$s.Save()
"""


def make_icon(path: Path) -> None:
    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 — Qt needs it to render
    img = QImage(256, 256, QImage.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    QSvgRenderer(str(ROOT / "themes" / "default" / "splash" / "logo.svg")).render(painter)
    painter.end()
    if not img.save(str(path), "ICO"):
        raise SystemExit(f"could not write {path}")


def main() -> int:
    pythonw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.is_file():
        print(f"not found: {pythonw}. Create the venv first (README, Установка).")
        return 1
    ensure_dirs()
    icon = DATA_DIR / "agent_panel.ico"
    make_icon(icon)
    desktop = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                             capture_output=True, text=True, check=True).stdout.strip()
    link = Path(desktop) / "Agent Panel.lnk"
    env = dict(os.environ, AP_LINK=str(link), AP_TARGET=str(pythonw), AP_ROOT=str(ROOT), AP_ICON=str(icon))
    subprocess.run(["powershell", "-NoProfile", "-Command", PS], env=env, check=True)  # paths via env: no quoting
    print(f"created {link}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
