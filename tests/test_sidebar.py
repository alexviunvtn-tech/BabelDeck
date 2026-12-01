from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel

from agent_panel.store import Store
from agent_panel.ui.sidebar import Sidebar
from agent_panel.ui.theme import load_theme


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "p.db")
    game = s.add_project("ue-game", Path("E:/Game"))
    s.add_thread(s.add_chat(game.id, "General").id, "t1", "claude")
    s.add_thread(s.add_chat(game.id, "General").id, "t2", "agy")
    dcc = s.add_project("dcc-mcp", Path("E:/dcc"))
    s.add_thread(s.add_chat(dcc.id, "General").id, "t1", "agy")
    return s


@pytest.fixture
def bar(qtbot, store):
    w = Sidebar(load_theme("default"))
    qtbot.addWidget(w)
    w.reload(store)
    return w


def names(bar):
    return [bar.row(cid).findChild(QLabel, "ChannelName").text() for cid in bar.project_ids()]


def test_channels_render_without_agent(bar, store):
    assert names(bar) == ["# ue-game", "# dcc-mcp"]
    game = store.projects()[0]
    row = bar.row(game.id)
    assert row.objectName() == "ChannelItem" and row.toolTip() == str(game.path)
    assert bar.findChild(QLabel, "ChannelListTitle").text() == "CHANNELS"


def test_channel_badge_worst_status(bar, store):
    game = store.projects()[0]
    t1, t2 = [t for c in store.chats(game.id) for t in store.threads(c.id)]
    bar.set_thread_status(t1.id, game.id, "working")
    assert bar.badge(game.id).property("status") == "working"
    bar.set_thread_status(t2.id, game.id, "needs_permission")
    assert bar.badge(game.id).property("status") == "needs_permission"
    bar.set_thread_status(t2.id, game.id, "idle")
    assert bar.badge(game.id).property("status") == "working"
    bar.set_thread_status(t1.id, game.id, "new")
    assert bar.badge(game.id).property("status") == "new"
    bar.reload(store)  # statuses survive a reload
    assert bar.badge(game.id).property("status") == "new"
    assert bar.badge(store.projects()[1].id).property("status") == "idle"


def test_archived_hidden_until_toggle(bar, store):
    dcc = store.projects()[1]
    store.set_project_archived(dcc.id, True)
    bar.reload(store)
    assert names(bar) == ["# ue-game"]
    bar.show_archived_toggle.setChecked(True)  # reloads from the last store
    assert names(bar) == ["# ue-game", "# dcc-mcp"]
    assert bar.row(dcc.id).property("archived") is True


def test_select_channel_emits(qtbot, bar, store):
    dcc = store.projects()[1]
    with qtbot.waitSignal(bar.project_selected, timeout=1000) as sig:
        bar.select_project(dcc.id)
    assert sig.args == [dcc.id]


def test_context_menu_emits_action(qtbot, bar, store):
    game = store.projects()[0]
    menu = bar.menu_for(game.id)
    assert [a.text() for a in menu.actions() if a.text()] == ["Rename…", "Archive", "Delete…"]
    with qtbot.waitSignal(bar.project_action, timeout=1000) as sig:
        next(a for a in menu.actions() if a.text() == "Archive").trigger()
    assert sig.args == [game.id, "archive"]
    store.set_project_archived(game.id, True)
    bar.show_archived_toggle.setChecked(True)
    assert "Unarchive" in [a.text() for a in bar.menu_for(game.id).actions()]


def test_activity_count_shown(qtbot, bar):
    count = bar.findChild(QLabel, "ActivityCount")
    bar.set_activity_count(0)
    assert count.isHidden()
    bar.set_activity_count(3)
    assert not count.isHidden() and count.text() == "3"
    with qtbot.waitSignal(bar.activity_selected, timeout=1000):
        bar.activity_button.click()


def test_search_submitted_on_enter(qtbot, bar):
    bar.search_box.setText("  колесо ")
    with qtbot.waitSignal(bar.search_submitted, timeout=1000) as sig:
        bar.search_box.returnPressed.emit()
    assert sig.args == ["колесо"]


def test_ctrl_k_focuses_search(qtbot, bar):
    bar.show()
    bar.activateWindow()
    qtbot.waitExposed(bar)
    bar.new_project_button.setFocus()
    bar.search_shortcut.activated.emit()
    assert bar.focusWidget() is bar.search_box


def test_new_project_button(qtbot, bar):
    with qtbot.waitSignal(bar.new_project_requested, timeout=1000):
        bar.new_project_button.click()
