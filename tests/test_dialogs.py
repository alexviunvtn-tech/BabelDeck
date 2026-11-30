from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from agent_panel.store import Store
from agent_panel.ui import dialogs
from agent_panel.ui.dialogs import NewChannelDialog, NewThreadDialog, SettingsDialog, confirm_delete
from agent_panel.ui.theme import load_theme


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "p.db")


def test_new_channel_dialog_has_no_agent(qtbot, tmp_path):
    d = NewChannelDialog(load_theme("default"))
    qtbot.addWidget(d)
    assert not hasattr(d, "agent_combo")
    assert not d.ok_button.isEnabled()
    d.name_edit.setText("my game")
    d.path_edit.setText(str(tmp_path))
    assert d.ok_button.isEnabled()
    assert d.values() == ("my game", tmp_path)


def test_new_thread_dialog(qtbot):
    d = NewThreadDialog(load_theme("default"))
    qtbot.addWidget(d)
    assert not d.ok_button.isEnabled()
    d.agent_combo.setCurrentIndex(1)
    d.text_edit.setPlainText("почини колесо")
    assert d.ok_button.isEnabled()
    assert d.values() == ("agy", "почини колесо")


def test_confirm_delete_text(monkeypatch):
    asked = []

    def fake_question(parent, title, text, *args):
        asked.append(text)
        return QMessageBox.Yes

    monkeypatch.setattr(dialogs.QMessageBox, "question", fake_question)
    assert confirm_delete(None, "channel # game") is True
    assert asked == ["Delete channel # game? Messages and tasks in BabelDeck are removed. "
                     "Project files and agent sessions on disk are not touched."]
    monkeypatch.setattr(dialogs.QMessageBox, "question", lambda *a: QMessageBox.No)
    assert confirm_delete(None, "x") is False


def test_settings_dialog_saves(qtbot, store):
    d = SettingsDialog(store)
    qtbot.addWidget(d)
    assert d.theme_combo.findText("default") >= 0
    d.preview_check.setChecked(False)
    d.splash_check.setChecked(False)
    d.accept()
    assert (store.get_setting("preview", "1"), store.get_setting("splash", "1")) == ("0", "0")


def test_settings_dialog_claude_user_settings(qtbot, store):
    d = SettingsDialog(store)
    qtbot.addWidget(d)
    assert d.claude_settings_check.isChecked()  # on by default: behaves like Claude Code in a terminal
    d.claude_settings_check.setChecked(False)
    d.accept()
    assert store.get_setting("claude_user_settings", "1") == "0"


def test_settings_dialog_notifications(qtbot, store):
    d = SettingsDialog(store)
    qtbot.addWidget(d)
    assert d.notifications_check.isChecked()
    d.notifications_check.setChecked(False)
    d.accept()
    assert store.get_setting("notifications", "1") == "0"
