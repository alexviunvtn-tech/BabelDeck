from pathlib import Path

import pytest
from PySide6.QtWidgets import QComboBox, QMessageBox, QPushButton

from agent_panel.agents.models import AgyModel, Choice
from agent_panel.store import Store
from agent_panel.ui import dialogs
from agent_panel.ui.dialogs import NewChatDialog, NewProjectDialog, NewThreadDialog, SettingsDialog, confirm_delete
from agent_panel.ui.theme import load_theme


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "p.db")


def test_new_project_dialog_default_first_chat(qtbot, tmp_path):
    d = NewProjectDialog(load_theme("default"))
    qtbot.addWidget(d)
    assert (d.objectName(), d.windowTitle()) == ("NewProjectDialog", "New project")
    assert not hasattr(d, "agent_combo") and d.first_chat_edit.text() == "General"
    assert not d.ok_button.isEnabled()
    d.name_edit.setText("my game")
    d.path_edit.setText(str(tmp_path))
    assert d.ok_button.isEnabled()
    assert d.values() == ("my game", tmp_path, "General")
    d.first_chat_edit.setText("  ")
    assert not d.ok_button.isEnabled()
    d.first_chat_edit.setText(" Design doc ")
    assert d.values() == ("my game", tmp_path, "Design doc")


def test_new_chat_dialog(qtbot):
    d = NewChatDialog(load_theme("default"))
    qtbot.addWidget(d)
    assert (d.objectName(), d.windowTitle()) == ("NewChatDialog", "New chat")
    assert not d.ok_button.isEnabled()
    d.title_edit.setText(" Phase 1 ")
    assert d.ok_button.isEnabled() and d.value() == "Phase 1"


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
    assert confirm_delete(None, "chat # Phase 1") is True
    assert asked == ["Delete chat # Phase 1? Messages and tasks in BabelDeck are removed. "
                     "Project files and agent sessions on disk are not touched. "
                     "Files in .babeldeck\\attachments are kept."]
    monkeypatch.setattr(dialogs.QMessageBox, "question", lambda *a: QMessageBox.No)
    assert confirm_delete(None, "x") is False


def test_settings_dialog_saves(qtbot, store):
    d = SettingsDialog(store, installed=["opus"])
    qtbot.addWidget(d)
    assert d.theme_combo.findText("default") >= 0
    d.preview_check.setChecked(False)
    d.splash_check.setChecked(False)
    d.accept()
    assert (store.get_setting("preview", "1"), store.get_setting("splash", "1")) == ("0", "0")


def test_settings_dialog_claude_user_settings(qtbot, store):
    d = SettingsDialog(store, installed=["opus"])
    qtbot.addWidget(d)
    assert d.claude_settings_check.isChecked()  # on by default: behaves like Claude Code in a terminal
    d.claude_settings_check.setChecked(False)
    d.accept()
    assert store.get_setting("claude_user_settings", "1") == "0"


def test_settings_dialog_notifications(qtbot, store):
    d = SettingsDialog(store, installed=["opus"])
    qtbot.addWidget(d)
    assert d.notifications_check.isChecked()
    d.notifications_check.setChecked(False)
    d.accept()
    assert store.get_setting("notifications", "1") == "0"


def test_settings_lists_only_installed_engines(qtbot, store):
    store.set_setting("engine_en_ru", "opus")
    d = SettingsDialog(store, installed=["opus", "tgemma4b"])
    qtbot.addWidget(d)
    for combo in (d.engine_ru_en, d.engine_en_ru):
        assert [combo.itemData(i) for i in range(combo.count())] == ["opus", "tgemma4b"]
        assert combo.itemText(1) == "TranslateGemma 4B"
    assert d.engine_ru_en.objectName() == "EngineRuEn" and d.engine_en_ru.objectName() == "EngineEnRu"
    assert d.engine_ru_en.currentData() == "tgemma4b"  # Master's default
    assert d.engine_en_ru.currentData() == "opus"      # saved setting


def test_settings_save_emits_change(qtbot, store):
    d = SettingsDialog(store, installed=["opus", "tgemma4b"])
    qtbot.addWidget(d)
    d.engine_en_ru.setCurrentIndex(0)
    with qtbot.waitSignal(d.translation_engines_changed, timeout=1000):
        d.accept()
    assert store.get_setting("engine_en_ru", "") == "opus"
    assert store.get_setting("engine_ru_en", "") == "tgemma4b"


def test_settings_unchanged_engines_emit_nothing(qtbot, store):
    d = SettingsDialog(store, installed=["opus", "tgemma4b"])
    qtbot.addWidget(d)
    with qtbot.assertNotEmitted(d.translation_engines_changed):
        d.accept()


# ---------------------------------------------------------------- model and effort

class FakeCatalog:
    def __init__(self, models):
        self.list, self.refreshed = models, 0

    def models(self, refresh=False):
        self.refreshed += refresh
        return self.list


NEON = AgyModel("gemini-4-neon", "Gemini 4 Neon", ("low", "high"))


def texts(c):
    return [c.itemText(i) for i in range(c.count())]


def test_new_thread_dialog_rebuilds_on_agent_change(qtbot):
    d = NewThreadDialog(load_theme("default"),
                        defaults=lambda a: Choice("sonnet", "low") if a == "claude" else Choice("gemini-4-neon"),
                        agy_models=lambda: [NEON])
    qtbot.addWidget(d)
    model, effort = d.findChild(QComboBox, "ModelCombo"), d.findChild(QComboBox, "EffortCombo")
    assert (model.currentText(), effort.currentText()) == ("sonnet", "low")
    assert d.choice() == Choice("sonnet", "low")
    d.agent_combo.setCurrentIndex(1)
    assert texts(model) == ["Default", "Gemini 4 Neon"]
    assert d.choice() == Choice("gemini-4-neon", None)
    effort.setCurrentText("high")
    assert d.choice() == Choice("gemini-4-neon", "high")


def test_settings_saves_agent_defaults(qtbot, store):
    catalog = FakeCatalog([NEON])
    d = SettingsDialog(store, installed=["opus"], agy_catalog=catalog)
    qtbot.addWidget(d)
    d.findChild(QComboBox, "DefaultClaudeModel").setCurrentText("opus")
    d.findChild(QComboBox, "DefaultClaudeEffort").setCurrentText("xhigh")
    d.findChild(QComboBox, "DefaultAgyModel").setCurrentText("Gemini 4 Neon")
    d.findChild(QComboBox, "DefaultAgyEffort").setCurrentText("low")
    d.accept()
    assert [store.get_setting(k, "?") for k in ("claude_model", "claude_effort", "agy_model", "agy_effort")] == \
        ["opus", "xhigh", "gemini-4-neon", "low"]
    catalog.list = [NEON, AgyModel("gemini-4-carbon", "Gemini 4 Carbon", ("low",))]
    d.findChild(QPushButton, "RefreshAgyModels").click()
    assert catalog.refreshed == 1
    assert texts(d.findChild(QComboBox, "DefaultAgyModel")) == ["Default", "Gemini 4 Neon", "Gemini 4 Carbon"]
    assert d.findChild(QComboBox, "DefaultAgyModel").currentText() == "Gemini 4 Neon"  # the pick survives


def test_settings_default_saves_empty(qtbot, store):
    store.set_setting("claude_model", "opus")
    d = SettingsDialog(store, installed=["opus"], agy_catalog=FakeCatalog([]))
    qtbot.addWidget(d)
    assert d.findChild(QComboBox, "DefaultClaudeModel").currentText() == "opus"
    d.findChild(QComboBox, "DefaultClaudeModel").setCurrentText("Default")
    d.accept()
    assert store.get_setting("claude_model", "?") == ""


def test_settings_handoff_threshold(qtbot, store):
    d = SettingsDialog(store, installed=[])
    qtbot.addWidget(d)
    assert d.handoff_spin.objectName() == "HandoffAfter" and d.handoff_spin.value() == 40
    d.handoff_spin.setValue(0)
    d.accept()
    assert store.get_setting("handoff_after", "40") == "0"
