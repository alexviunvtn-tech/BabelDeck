import json
import shutil
from pathlib import Path

import pytest

from agent_panel.paths import THEMES_DIR
from agent_panel.ui.theme import apply_theme, load_theme, render_qss


@pytest.fixture
def themes(tmp_path):
    """A themes folder with the real default and an empty 'custom' to fill per test."""
    shutil.copytree(THEMES_DIR / "default", tmp_path / "default")
    (tmp_path / "custom").mkdir()
    return tmp_path


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def default_json(themes) -> dict:
    return json.loads((themes / "default" / "theme.json").read_text(encoding="utf-8"))


def test_default_theme_is_complete(qapp):
    t = load_theme("default")
    assert t.warnings == []
    for key in ("bg", "panel", "panel_alt", "text", "text_dim", "accent", "accent2", "ok", "warn", "error",
                "border", "user_bubble", "agent_bubble"):
        assert t.color(key).isValid(), key
    for icon in ("send", "stop", "preview", "claude", "agy", "channel", "chat", "add", "settings", "allow", "deny",
                 "original", "warning"):
        assert not t.icon(icon).isNull(), icon
    assert t.path("splash/logo.svg") is not None
    assert t.value("splash.duration_ms") > 0


def test_custom_value_overrides_default(themes):
    data = default_json(themes)
    data["colors"]["accent"] = "#123456"
    write_json(themes / "custom" / "theme.json", data)
    t = load_theme("custom", themes)
    assert t.value("colors.accent") == "#123456"
    assert not any("colors" in w for w in t.warnings)


def test_missing_key_falls_back(themes):
    data = default_json(themes)
    del data["colors"]["accent"]
    write_json(themes / "custom" / "theme.json", data)
    t = load_theme("custom", themes)
    assert t.value("colors.accent") == default_json(themes)["colors"]["accent"]
    assert any("colors.accent" in w for w in t.warnings)


def test_missing_icon_falls_back(qapp, themes):
    write_json(themes / "custom" / "theme.json", {})
    t = load_theme("custom", themes)
    assert not t.icon("send").isNull()
    assert t.path("icons/send.svg") == themes / "default" / "icons" / "send.svg"
    assert any("send.svg" in w for w in t.warnings)


def test_own_icon_used(qapp, themes):
    (themes / "custom" / "icons").mkdir()
    shutil.copy(themes / "default" / "icons" / "stop.svg", themes / "custom" / "icons" / "send.svg")
    write_json(themes / "custom" / "theme.json", {})
    assert load_theme("custom", themes).path("icons/send.svg") == themes / "custom" / "icons" / "send.svg"


def test_broken_json_falls_back_to_default(themes):
    (themes / "custom" / "theme.json").write_text("{ not json", encoding="utf-8")
    t = load_theme("custom", themes)
    assert t.name == "default" and t.value("colors.accent") == default_json(themes)["colors"]["accent"]
    assert any("custom" in w for w in t.warnings)


def test_missing_theme_folder_falls_back(themes):
    t = load_theme("nope", themes)
    assert t.name == "default" and t.warnings


def test_qss_placeholders_resolved():
    qss = render_qss(load_theme("default"))
    assert "{{" not in qss and "}}" not in qss
    assert load_theme("default").value("colors.accent") in qss


def test_unknown_qss_key_warns(themes):
    write_json(themes / "custom" / "theme.json", {})
    (themes / "custom" / "style.qss").write_text("QWidget { color: {{colors.nope}}; }", encoding="utf-8")
    t = load_theme("custom", themes)
    assert "{{" not in render_qss(t) and any("colors.nope" in w for w in t.warnings)


def test_broken_qss_falls_back_to_default(qapp, themes):
    write_json(themes / "custom" / "theme.json", {})
    (themes / "custom" / "style.qss").write_text("QWidget { color: red; ;;; {{{ ", encoding="utf-8")
    t = load_theme("custom", themes)
    apply_theme(qapp, t)
    assert any("style.qss" in w for w in t.warnings)
    assert qapp.styleSheet() == render_qss(load_theme("default", themes))


@pytest.mark.parametrize("own, key", [({"fonts": {"size": "13px"}}, "fonts.size"),
                                      ({"splash": True}, "splash"),
                                      ({"splash": {"duration_ms": "fast"}}, "splash.duration_ms"),
                                      ({"colors": {"accent": 5}}, "colors.accent")])
def test_wrong_type_falls_back(qapp, themes, own, key):
    write_json(themes / "custom" / "theme.json", own)
    t = load_theme("custom", themes)
    assert t.value(key) == load_theme("default", themes).value(key)
    assert any(key in w for w in t.warnings)
    apply_theme(qapp, t)  # must not raise


def test_qss_file_placeholder_resolves():
    t = load_theme("default")
    qss = render_qss(t)
    assert "{{" not in qss and "branch_closed.svg" in qss and "branch_open.svg" in qss
    assert not [w for w in t.warnings if "missing file" in w]
    closed = qss.split("branch_closed.svg")[0].rsplit('url("', 1)[1] + "branch_closed.svg"
    assert Path(closed).is_file()


def test_missing_qss_file_warns(themes):
    write_json(themes / "custom" / "theme.json", {})
    (themes / "custom" / "style.qss").write_text('QWidget { image: url("{{file:icons/nope.svg}}"); }', encoding="utf-8")
    t = load_theme("custom", themes)
    assert "{{" not in render_qss(t) and any("icons/nope.svg" in w for w in t.warnings)
