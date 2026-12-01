from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QPushButton, QToolButton, QTreeWidget

from agent_panel.store import Store
from agent_panel.ui.sidebar import Sidebar
from agent_panel.ui.theme import load_theme


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "p.db")
    game = s.add_project("ue-game", Path("E:/Game"))
    design, phase = s.add_chat(game.id, "Design doc"), s.add_chat(game.id, "Phase 1")
    s.add_thread(design.id, "t1", "claude")
    s.add_thread(phase.id, "t2", "agy")
    s.add_thread(phase.id, "t3", "claude")
    dcc = s.add_project("dcc-mcp", Path("E:/dcc"))
    s.add_chat(dcc.id, "General")
    return s


def make(qtbot, store):
    w = Sidebar(load_theme("default"))
    qtbot.addWidget(w)
    w.reload(store)
    return w


@pytest.fixture
def bar(qtbot, store):
    return make(qtbot, store)


def actions(menu):
    return {a.text(): a for a in menu.actions() if a.text()}


def test_tree_projects_and_chats(bar, store):
    game, dcc = store.projects()
    design, phase = store.chats(game.id)
    assert bar.findChild(QLabel, "ProjectsHeader").text() == "PROJECTS"
    tree = bar.findChild(QTreeWidget, "ProjectTree")
    assert tree.topLevelItemCount() == 2 and tree.topLevelItem(0).childCount() == 2
    assert bar.project_ids() == [game.id, dcc.id]
    assert bar.chat_ids(game.id) == [design.id, phase.id]
    row = bar.project_row(game.id)
    assert row.objectName() == "ProjectItem" and row.toolTip() == str(game.path)
    assert row.findChild(QLabel, "ProjectName").text() == "ue-game"
    chat_row = bar.chat_row(phase.id)
    assert chat_row.objectName() == "ChatItem" and chat_row.findChild(QLabel, "ChatName").text() == "# Phase 1"


def test_badges_roll_up_thread_to_chat_to_project(bar, store):
    game, dcc = store.projects()
    design, phase = store.chats(game.id)
    [t1], (t2, t3) = store.threads(design.id), store.threads(phase.id)
    bar.set_thread_status(t2.id, phase.id, "working")
    bar.set_thread_status(t3.id, phase.id, "needs_permission")
    bar.set_thread_status(t1.id, design.id, "new")
    status = lambda badge: badge.property("status")  # noqa: E731
    assert status(bar.chat_badge(phase.id)) == "needs_permission"
    assert status(bar.chat_badge(design.id)) == "new"
    assert status(bar.project_badge(game.id)) == "needs_permission"
    assert status(bar.project_badge(dcc.id)) == "idle"
    bar.forget_thread(t3.id)
    assert status(bar.chat_badge(phase.id)) == "working" and status(bar.project_badge(game.id)) == "working"
    bar.reload(store)  # statuses survive a reload
    assert status(bar.project_badge(game.id)) == "working" and status(bar.chat_badge(phase.id)) == "working"


def test_add_button_opens_new_project(qtbot, bar):
    button = bar.findChild(QPushButton, "AddProjectButton")
    assert button.text() == "Add"
    with qtbot.waitSignal(bar.add_project_requested, timeout=1000):
        button.click()


def test_plus_requests_new_chat(qtbot, bar, store):
    game = store.projects()[0]
    plus = bar.project_row(game.id).findChild(QToolButton, "AddChatButton")
    assert plus.toolTip() == "New chat" and plus.isHidden()  # shown while the mouse is over the row
    with qtbot.waitSignal(bar.add_chat_requested, timeout=1000) as sig:
        plus.click()
    assert sig.args == [game.id]


def test_menus_emit_actions(qtbot, bar, store):
    game = store.projects()[0]
    design, phase = store.chats(game.id)
    menu = actions(bar.project_menu(game.id))
    assert list(menu) == ["New chat", "Import sessions…", "Project brief…", "Rename…", "Archive", "Delete…"]
    with qtbot.waitSignal(bar.add_chat_requested, timeout=1000) as sig:
        menu["New chat"].trigger()
    assert sig.args == [game.id]
    for text, action in (("Import sessions…", "import"), ("Project brief…", "brief"), ("Rename…", "rename"),
                         ("Archive", "archive"),
                         ("Delete…", "delete")):
        with qtbot.waitSignal(bar.project_action, timeout=1000) as sig:
            menu[text].trigger()
        assert sig.args == [game.id, action]
    menu = actions(bar.chat_menu(phase.id))
    assert list(menu) == ["Chat brief…", "Rename…", "Archive", "Delete…"]
    for text, action in (("Chat brief…", "brief"), ("Rename…", "rename"), ("Archive", "archive"),
                         ("Delete…", "delete")):
        with qtbot.waitSignal(bar.chat_action, timeout=1000) as sig:
            menu[text].trigger()
        assert sig.args == [phase.id, action]
    store.set_chat_archived(phase.id, True)
    store.set_project_archived(game.id, True)
    bar.show_archived_toggle.setChecked(True)
    assert "Unarchive" in actions(bar.chat_menu(phase.id)) and "Unarchive" in actions(bar.project_menu(game.id))


def test_archived_hidden_until_toggle(bar, store):
    game, dcc = store.projects()
    design, phase = store.chats(game.id)
    store.set_chat_archived(design.id, True)
    store.set_project_archived(dcc.id, True)
    bar.reload(store)
    assert bar.project_ids() == [game.id] and bar.chat_ids(game.id) == [phase.id]
    bar.show_archived_toggle.setChecked(True)
    assert bar.project_ids() == [game.id, dcc.id] and bar.chat_ids(game.id) == [design.id, phase.id]
    assert bar.chat_row(design.id).property("archived") is True
    assert bar.project_row(dcc.id).property("archived") is True
    assert bar.chat_row(phase.id).property("archived") is False
    bar.show_archived_toggle.setChecked(False)
    assert bar.project_ids() == [game.id]


def test_select_chat_emits_and_project_opens_first_chat(qtbot, bar, store):
    game, dcc = store.projects()
    design, phase = store.chats(game.id)
    with qtbot.waitSignal(bar.chat_selected, timeout=1000) as sig:
        bar.select_chat(phase.id)
    assert sig.args == [phase.id] and bar.current_chat() == phase.id and bar.current_project() == game.id
    [general] = store.chats(dcc.id)
    with qtbot.waitSignal(bar.chat_selected, timeout=1000) as sig:
        bar.select_project(dcc.id)
    assert sig.args == [general.id]


def test_restores_expanded_and_last_chat(qtbot, store):
    game, dcc = store.projects()
    phase = store.chats(game.id)[1]
    a = make(qtbot, store)
    assert a.is_expanded(game.id) and a.is_expanded(dcc.id)  # nothing saved yet: all open
    a.set_expanded(dcc.id, False)
    a.select_chat(phase.id)
    b = make(qtbot, store)
    assert b.current_chat() == phase.id
    assert b.is_expanded(game.id) and not b.is_expanded(dcc.id)
    b.set_expanded(game.id, False)
    b.set_expanded(dcc.id, True)
    c = make(qtbot, store)
    assert not c.is_expanded(game.id) and c.is_expanded(dcc.id)
    store.delete_chat(phase.id)
    assert make(qtbot, store).current_chat() is None  # a deleted last chat is simply not selected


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
    bar.add_project_button.setFocus()
    bar.search_shortcut.activated.emit()
    assert bar.focusWidget() is bar.search_box


def test_badge_leaves_old_chat_when_thread_moves(bar, store):
    game, _dcc = store.projects()
    design, phase = store.chats(game.id)
    [t1] = store.threads(design.id)
    bar.set_thread_status(t1.id, design.id, "working")
    bar.set_thread_status(t1.id, phase.id, "working")  # Move to chat…
    assert bar.chat_badge(design.id).property("status") == "idle"
    assert bar.chat_badge(phase.id).property("status") == "working"
