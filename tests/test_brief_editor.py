from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPlainTextEdit

from agent_panel.store import Store
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.brief_editor import BriefEditor
from agent_panel.ui.theme import load_theme
from agent_panel.workspace import Workspace
from conftest import FakeTranslator


@pytest.fixture
def env(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    worker = TranslationWorker(FakeTranslator())
    worker.start()
    ws = Workspace(store, worker, load_theme("default"))
    ch = store.add_project("game", Path("."))
    store.set_project_brief(ch.id, "Цели")
    ed = BriefEditor("project", ch.id, store, ws, load_theme("default"))
    qtbot.addWidget(ed)
    yield ed, store, ws, ch
    ws.shutdown()
    worker.shutdown()


def test_loads_brief_with_placeholder(env):
    ed, store, ws, ch = env
    text = ed.findChild(QPlainTextEdit, "BriefText")
    assert ed.objectName() == "BriefEditor" and ed.windowTitle() == "Project brief — game"
    assert text.toPlainText() == "Цели"
    assert text.placeholderText() == "Goals, rules, key paths… Every new thread starts with this brief."


def test_save_calls_workspace(env, qtbot):
    ed, store, ws, ch = env
    ed.findChild(QPlainTextEdit, "BriefText").setPlainText("Новые цели")
    ed.save_button.click()
    assert store.project(ch.id).brief_ru == "Новые цели"
    qtbot.waitUntil(lambda: ed.findChild(QLabel, "BriefStatus").text() == "Translated", timeout=3000)
    assert store.project(ch.id).brief_en == "[en]Новые цели"
    assert ed.result() == 0  # Save does not close the editor: it shows the translation state


def test_preview_follows_text(env):
    ed, *_ = env
    preview = ed.findChild(QLabel, "BriefPreview")
    assert preview.textFormat() == Qt.MarkdownText
    ed.findChild(QPlainTextEdit, "BriefText").setPlainText("**Цель:** колесо")
    assert preview.text() == "**Цель:** колесо"


def test_status_reflects_translation_state(env, monkeypatch):
    ed, store, ws, ch = env
    status = ed.findChild(QLabel, "BriefStatus")
    for state, text in (("empty", "No brief yet"), ("translating", "Translating…"), ("translated", "Translated"),
                        ("failed", "Not translated: sent in Russian")):
        monkeypatch.setattr(ws, "brief_state", lambda _owner, _id, s=state: s)
        ws.brief_changed.emit("project", ch.id)
        assert status.text() == text and status.property("state") == state


def test_chat_brief_owner(env, qtbot):
    ed, store, ws, ch = env
    chat = store.add_chat(ch.id, "Phase 1")
    store.set_chat_brief(chat.id, "фаза")
    c = BriefEditor("chat", chat.id, store, ws, load_theme("default"))
    qtbot.addWidget(c)
    assert c.windowTitle() == "Chat brief — game / Phase 1"
    text = c.findChild(QPlainTextEdit, "BriefText")
    assert text.toPlainText() == "фаза"
    assert text.placeholderText() == ("What this chat is about: goals, scope, done criteria… "
                                      "Every new thread in this chat starts with it, after the project brief.")
    text.setPlainText("фаза 2")
    c.save_button.click()
    assert store.chat(chat.id).brief_ru == "фаза 2" and store.project(ch.id).brief_ru == "Цели"
    qtbot.waitUntil(lambda: c.findChild(QLabel, "BriefStatus").text() == "Translated", timeout=3000)
