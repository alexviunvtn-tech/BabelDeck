import pytest

from agent_panel.store import Store
from agent_panel.ui import notifier as notifier_mod
from agent_panel.ui.notifier import Notifier
from agent_panel.ui.theme import load_theme


@pytest.fixture
def make(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(notifier_mod.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    store = Store(tmp_path / "p.db")
    visible = set()

    def make():
        n = Notifier(load_theme("default"), store, lambda thread_id: thread_id in visible)
        shown = []
        n.tray.showMessage = lambda title, body, *rest: shown.append((title, body))
        return n, shown

    return make, store, visible


def test_shown_when_master_is_elsewhere(make):
    make, store, visible = make
    n, shown = make()
    assert not n.tray.icon().isNull()  # the BabelDeck logo
    n.show("Ready for review — #3 почини", "# game", 3)
    assert shown == [("Ready for review — #3 почини", "# game")]


def test_suppressed_when_thread_visible(make):
    make, store, visible = make
    n, shown = make()
    visible.add(3)
    n.show("Ready for review — #3 x", "# game", 3)
    assert shown == []


def test_suppressed_when_setting_off(make):
    make, store, visible = make
    n, shown = make()
    store.set_setting("notifications", "0")
    n.show("Permission needed — #3 x", "# game", 3)
    assert shown == []


def test_suppressed_without_tray(make, monkeypatch):
    make, store, visible = make
    n, shown = make()
    monkeypatch.setattr(notifier_mod.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
    n.show("x", "y", 3)
    assert shown == []


def test_click_emits_open_for_last(make, qtbot):
    make, store, visible = make
    n, shown = make()
    n.show("a", "b", 3)
    n.show("c", "d", 7)
    with qtbot.waitSignal(n.open_requested, timeout=1000) as sig:
        n.tray.messageClicked.emit()
    assert sig.args == [7]
