import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QPushButton

from agent_panel.checks import CheckResult
from agent_panel.ui.splash import BootSplash
from agent_panel.ui.theme import load_theme


def theme(**splash):
    t = load_theme("default")
    t._data["splash"].update({"duration_ms": 50, **splash})
    return t


def checks(*oks, delay=0.0):
    for i, ok in enumerate(oks):
        time.sleep(delay)
        yield CheckResult(f"CHECK {i}", ok, "detail")


def make(qtbot, t=None):
    s = BootSplash(t or theme())
    qtbot.addWidget(s)
    s.show()
    return s


def test_ok_checks_finish_and_close(qtbot):
    s = make(qtbot)
    with qtbot.waitSignal(s.finished, timeout=8000) as sig:
        s.start(checks(True, True, True))
    assert sig.args == [True]
    assert not s.isVisible()
    assert "[ OK ]" in s.log_text()


def test_fail_keeps_splash_with_continue(qtbot):
    s = make(qtbot)
    got = []
    s.finished.connect(got.append)
    s.start(checks(True, False))
    button = s.findChild(QPushButton, "SplashContinueButton")
    qtbot.waitUntil(lambda: button.isVisible(), timeout=8000)
    qtbot.wait(200)
    assert got == [] and s.isVisible() and "[FAIL]" in s.log_text()
    button.click()
    assert got == [False] and not s.isVisible()


def test_escape_skips(qtbot):
    s = make(qtbot)
    with qtbot.waitSignal(s.finished, timeout=1000):
        s.start(checks(True, True, True, delay=0.5))
        qtbot.keyClick(s, Qt.Key_Escape)
    assert not s.isVisible()


def test_click_skips(qtbot):
    s = make(qtbot)
    with qtbot.waitSignal(s.finished, timeout=1000):
        s.start(checks(True, True, delay=0.5))
        qtbot.mouseClick(s, Qt.LeftButton)


def test_finished_only_once(qtbot):
    s = make(qtbot)
    got = []
    s.finished.connect(got.append)
    s.start(checks(True))
    qtbot.keyClick(s, Qt.Key_Escape)
    qtbot.wait(800)  # checks end and the auto-close timer would fire here
    assert len(got) == 1


def test_uses_theme_colors(qtbot):
    glow = "#ff00ff"
    s = make(qtbot, theme(glow_color=glow))
    s.advance(0.7)  # some animation time
    img = QImage(s.size(), QImage.Format_ARGB32)
    s.render(img)
    target = QColor(glow).rgb()
    assert any(img.pixel(x, y) == target for x in range(0, img.width(), 2) for y in range(0, img.height(), 2))


def test_splash_uses_brand_text(qtbot, monkeypatch):
    from agent_panel.ui import splash as splash_mod

    drawn = []

    class Recording(splash_mod.QPainter):
        def drawText(self, *args):
            drawn.append(args[-1])
            return super().drawText(*args)

    monkeypatch.setattr(splash_mod, "QPainter", Recording)
    t = theme()
    t._data["brand"]["splash_text"] = "MY DECK"
    s = make(qtbot, t)
    s.advance(0.7)
    s.render(QImage(s.size(), QImage.Format_ARGB32))
    assert "MY DECK" in drawn and "AGENT PANEL" not in drawn


def test_theme_brand_fallback(tmp_path):
    import shutil
    from pathlib import Path

    themes = tmp_path / "themes"
    shutil.copytree(Path(__file__).parent.parent / "themes" / "default", themes / "default")
    (themes / "mine").mkdir()
    (themes / "mine" / "theme.json").write_text('{"colors": {"accent": "#ff0000"}}', encoding="utf-8")
    t = load_theme("mine", themes)
    assert (t.value("brand.title"), t.value("brand.splash_text")) == ("BabelDeck", "BABELDECK")
    assert t.value("colors.accent") == "#ff0000"
