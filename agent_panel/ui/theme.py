"""Themes: everything visual lives in themes/<name>/. Anything a theme lacks comes from themes/default."""
import json
import re
from pathlib import Path
from typing import Any

from PySide6.QtCore import qInstallMessageHandler
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon
from PySide6.QtWidgets import QApplication, QWidget

from agent_panel.paths import THEMES_DIR

DEFAULT = "default"
_PLACEHOLDER = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
_FILE = re.compile(r"\{\{\s*file:([^}\s]+)\s*\}\}")  # {{file:icons/x.svg}}: a theme file, for url(...)


class Theme:
    def __init__(self, name: str, data: dict, dirs: list[Path], warnings: list[str]):
        self.name = name
        self._data = data
        self._dirs = dirs  # own folder first, then default
        self.warnings = warnings

    def value(self, dotted_key: str) -> Any:
        node: Any = self._data
        for part in dotted_key.split("."):
            node = node[part]
        return node

    def color(self, key: str) -> QColor:
        return QColor(self.value(f"colors.{key}"))

    def path(self, rel: str) -> Path | None:
        for d in self._dirs:
            try:
                base = d.resolve()
                candidate = (base / rel).resolve()
                if candidate.is_relative_to(base) and candidate.is_file():
                    return d / rel
            except OSError:
                continue
        return None

    def icon(self, name: str) -> QIcon:
        p = self.path(f"icons/{name}.svg")
        return QIcon(str(p)) if p else QIcon()


def _same_kind(default: Any, own: Any) -> bool:
    if isinstance(default, bool):
        return isinstance(own, bool)
    if isinstance(default, (int, float)):
        return isinstance(own, (int, float)) and not isinstance(own, bool)
    return type(default) is type(own)


def _merge(default: dict, own: dict, prefix: str, warnings: list[str]) -> dict:
    out = {}
    for key, dval in default.items():
        full = f"{prefix}{key}"
        if key not in own:
            warnings.append(f"missing key {full}, taken from default")
            out[key] = dval
        elif not _same_kind(dval, own[key]):
            warnings.append(f"key {full} has a wrong type, taken from default")
            out[key] = dval
        elif isinstance(dval, dict):
            out[key] = _merge(dval, own[key], f"{full}.", warnings)
        else:
            out[key] = own[key]
    out.update({k: v for k, v in own.items() if k not in default})
    return out


def load_theme(name: str, themes_dir: Path = THEMES_DIR) -> Theme:
    default_dir = themes_dir / DEFAULT
    default_data = json.loads((default_dir / "theme.json").read_text(encoding="utf-8"))
    if name == DEFAULT:
        return Theme(DEFAULT, default_data, [default_dir], [])
    own_dir = themes_dir / name
    try:
        if not own_dir.resolve().is_relative_to(themes_dir.resolve()):
            raise ValueError("theme path escapes themes folder")
        own = json.loads((own_dir / "theme.json").read_text(encoding="utf-8"))
        if not isinstance(own, dict):
            raise ValueError("top level must be an object")
    except (OSError, ValueError) as e:
        return Theme(DEFAULT, default_data, [default_dir], [f"theme '{name}' is broken ({e}); using default"])
    warnings: list[str] = []
    data = _merge(default_data, own, "", warnings)
    for icon in sorted(p.name for p in (default_dir / "icons").glob("*.svg")):
        if not (own_dir / "icons" / icon).is_file():
            warnings.append(f"missing icon {icon}, taken from default")
    return Theme(name, data, [own_dir, default_dir], warnings)


def render_qss(theme: Theme) -> str:
    qss_path = theme.path("style.qss")
    text = qss_path.read_text(encoding="utf-8") if qss_path else ""

    def repl(m: re.Match) -> str:
        try:
            return str(theme.value(m.group(1)))
        except (KeyError, TypeError):
            theme.warnings.append(f"style.qss uses unknown key {m.group(1)}")
            return ""

    def file_repl(m: re.Match) -> str:
        p = theme.path(m.group(1))
        if p is None:
            theme.warnings.append(f"style.qss uses missing file {m.group(1)}")
            return ""
        return p.resolve().as_posix().replace('"', "")

    return _PLACEHOLDER.sub(repl, _FILE.sub(file_repl, text))


def _qss_parses(app: QApplication, qss: str) -> bool:
    """Qt reports a bad stylesheet only as a log message while polishing a widget."""
    errors: list[str] = []
    old = qInstallMessageHandler(lambda _t, _c, msg: errors.append(msg) if "stylesheet" in msg else None)
    try:
        app.setStyleSheet(qss)
        probe = QWidget()
        probe.ensurePolished()
        probe.deleteLater()
    finally:
        qInstallMessageHandler(old)
    return not errors


def apply_theme(app: QApplication, theme: Theme) -> None:
    for d in reversed(theme._dirs):  # default fonts first, own fonts last
        for f in sorted((d / "fonts").glob("*")) if (d / "fonts").is_dir() else []:
            if f.suffix.lower() in (".ttf", ".otf") and QFontDatabase.addApplicationFont(str(f)) < 0:
                theme.warnings.append(f"font {f.name} could not be loaded")
    app.setFont(QFont(theme.value("fonts.ui"), int(theme.value("fonts.size"))))
    if not _qss_parses(app, render_qss(theme)):
        theme.warnings.append(f"style.qss of theme '{theme.name}' has errors; using default style")
        app.setStyleSheet(render_qss(load_theme(DEFAULT, theme._dirs[-1].parent)))
