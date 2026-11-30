from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from agent_panel.store import Store
from agent_panel.ui.channel_list import ChannelList
from agent_panel.ui.dialogs import NewChannelDialog, SettingsDialog
from agent_panel.ui.main_window import MainWindow
from agent_panel.ui.theme import load_theme


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "p.db")
    game = s.add_channel("ue-game", Path("E:/Game"))
    s.add_chat(game.id, "chat 1", "claude")
    s.add_chat(game.id, "chat 2", "claude")
    dcc = s.add_channel("dcc-mcp", Path("E:/dcc"))
    s.add_chat(dcc.id, "chat 1", "agy")
    return s


@pytest.fixture
def clist(qtbot, store):
    w = ChannelList(load_theme("default"))
    qtbot.addWidget(w)
    w.reload(store)
    return w


def kinds(w, parent):
    return [parent.child(i).data(0, Qt.UserRole) for i in range(parent.childCount())]


def test_channels_render_from_store(clist, store):
    tree = clist.tree
    assert tree.topLevelItemCount() == 2
    game = tree.topLevelItem(0)
    assert clist.tree.itemWidget(game, 0).objectName() == "ChannelItem"
    assert "ue-game" in clist.tree.itemWidget(game, 0).findChild(QLabel, "ChannelName").text()
    chats = store.chats(store.channels()[0].id)
    assert kinds(clist, game) == [("chat", chats[0].id), ("chat", chats[1].id), ("new_chat", store.channels()[0].id)]
    assert clist.tree.itemWidget(game.child(0), 0).objectName() == "ChatItem"


def test_channel_badge_priority(clist, store):
    [c1, c2] = store.chats(store.channels()[0].id)
    ch = store.channels()[0].id
    clist.set_status(c1.id, "working")
    assert clist.badge("channel", ch).property("status") == "working"
    clist.set_status(c2.id, "needs_permission")
    assert clist.badge("channel", ch).property("status") == "needs_permission"
    assert clist.badge("chat", c1.id).property("status") == "working"
    clist.set_status(c2.id, "idle")
    assert clist.badge("channel", ch).property("status") == "working"
    clist.set_status(c1.id, "new")
    assert clist.badge("channel", ch).property("status") == "new"
    assert clist.badge("chat", c2.id).objectName() == "StatusBadge"


def test_status_survives_reload(clist, store):
    c1 = store.chats(store.channels()[0].id)[0]
    clist.set_status(c1.id, "working")
    clist.reload(store)
    assert clist.badge("chat", c1.id).property("status") == "working"


def test_selecting_chat_emits_signal(qtbot, clist, store):
    chat = store.chats(store.channels()[1].id)[0]
    item = clist.tree.topLevelItem(1).child(0)
    with qtbot.waitSignal(clist.chat_selected, timeout=1000) as sig:
        clist.tree.setCurrentItem(item)
    assert sig.args == [chat.id]


def test_new_chat_row_emits_request(qtbot, clist, store):
    item = clist.tree.topLevelItem(0).child(2)
    with qtbot.waitSignal(clist.new_chat_requested, timeout=1000) as sig:
        clist.tree.itemClicked.emit(item, 0)
    assert sig.args == [store.channels()[0].id]


def test_new_channel_button(qtbot, clist):
    with qtbot.waitSignal(clist.new_channel_requested, timeout=1000):
        clist.new_channel_button.click()


def test_new_channel_dialog_returns_values(qtbot, tmp_path):
    d = NewChannelDialog(load_theme("default"))
    qtbot.addWidget(d)
    assert not d.ok_button.isEnabled()
    d.name_edit.setText("my game")
    d.path_edit.setText(str(tmp_path))
    d.agent_combo.setCurrentIndex(1)
    assert d.ok_button.isEnabled()
    assert d.values() == ("my game", tmp_path, "agy")


def test_settings_dialog_saves(qtbot, store):
    d = SettingsDialog(store)
    qtbot.addWidget(d)
    assert d.theme_combo.findText("default") >= 0
    d.preview_check.setChecked(False)
    d.splash_check.setChecked(False)
    d.accept()
    assert (store.get_setting("preview", "1"), store.get_setting("splash", "1")) == ("0", "0")


def test_main_window_new_chat(qtbot, store):
    w = MainWindow(store, load_theme("default"))
    qtbot.addWidget(w)
    ch = store.channels()[1]
    w.channel_list.new_chat_requested.emit(ch.id)
    assert [c.title for c in store.chats(ch.id)] == ["chat 1", "chat 2"]
    assert w.channel_list.tree.topLevelItem(1).childCount() == 3


def test_settings_dialog_claude_user_settings(qtbot, store):
    d = SettingsDialog(store)
    qtbot.addWidget(d)
    assert d.claude_settings_check.isChecked()  # on by default: behaves like Claude Code in a terminal
    d.claude_settings_check.setChecked(False)
    d.accept()
    assert store.get_setting("claude_user_settings", "1") == "0"
