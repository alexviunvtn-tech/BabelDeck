"""The whole panel wired as main() does it, with fake agents."""
from pathlib import Path

import pytest
from PySide6.QtWidgets import QPushButton

from agent_panel.agents.events import AgentText, TurnDone
from agent_panel.store import Store
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui import dialogs, notifier as notifier_mod
from agent_panel.ui.main_window import MainWindow
from agent_panel.ui.notifier import Notifier
from agent_panel.ui.theme import load_theme
from agent_panel.workspace import Workspace
from conftest import FakeTranslator
from fakes import REPLY, FakeSession


@pytest.fixture
def app(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(notifier_mod.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    store = Store(tmp_path / "p.db")
    store.set_setting("preview", "0")
    worker = TranslationWorker(FakeTranslator())
    worker.start()
    theme = load_theme("default")
    sessions = []
    script = {"value": REPLY}

    def factory(chat, _s):
        def make(cid, cwd, sid):
            s = FakeSession(cid, cwd, sid, script["value"])
            sessions.append(s)
            return s
        return make

    ws = Workspace(store, worker, theme, session_factory=factory)
    window = MainWindow(store, theme, ws)
    qtbot.addWidget(window)
    notifier = Notifier(theme, store, window.is_thread_visible)
    shown = []
    notifier.tray.showMessage = lambda title, body, *rest: shown.append(title)
    window.attach_notifier(notifier)
    ch = store.add_chat(store.add_project("game", Path(".")).id, "General")
    window.sidebar.reload(store)
    yield window, store, ws, ch, sessions, script, notifier, shown
    ws.shutdown()
    worker.shutdown()


def send(window, chat_id, text):
    view = window.feed_view(chat_id)
    view.composer.edit.setPlainText(text)
    view.composer.send_button.click()


def test_full_flow_mention_to_done(app, qtbot):
    window, store, ws, ch, sessions, *_ = app
    window.sidebar.select_project(ch.project_id)
    send(window, ch.id, "@claude почини колесо")
    qtbot.waitUntil(lambda: len(window.pane_ids()) == 1, timeout=3000)
    [chat] = store.threads(ch.id)
    assert window.pane_ids() == [chat.id]
    qtbot.waitUntil(lambda: store.task_for_thread(chat.id).status == "needs_review", timeout=3000)
    assert window.sidebar.activity_count.text() == "1"
    window.pane(chat.id).findChild(QPushButton, "DoneButton").click()
    assert store.task_for_thread(chat.id).status == "done"
    assert window.sidebar.activity_count.isHidden()
    kinds = [f.kind for f in store.feed(ch.id)]
    assert kinds == ["order", "summary", "status"]
    assert [w.objectName() for w in window.feed_view(ch.id).feed_items()] == ["FeedOrder", "FeedSummary",
                                                                                 "FeedStatus"]


def test_delete_thread_while_working(app, qtbot, monkeypatch):
    window, store, ws, ch, sessions, script, *_ = app
    script["value"] = ["WAIT"]
    monkeypatch.setattr(dialogs.QMessageBox, "question", lambda *a: dialogs.QMessageBox.Yes)
    window.show_chat(ch.id)
    ws.post(ch.id, "@claude go", "@claude иди")
    [chat] = store.threads(ch.id)
    session = sessions[0]
    assert window.pane_ids() == [chat.id]
    window.pane(chat.id).menu().actions()[-1].trigger()  # Delete…
    assert session.closed
    assert window.pane_ids() == [] and not store.thread_exists(chat.id)
    session.event.emit(AgentText(chat.id, "late reply"))  # a late event of a deleted thread
    session.event.emit(TurnDone(chat.id, 1, 1, None))
    qtbot.wait(100)
    assert store.messages(chat.id) == [] and store.tasks() == []
    assert window.feed_view(ch.id).feed_items() == []


def test_thread_menu_rename_and_archive(app, monkeypatch):
    window, store, ws, ch, sessions, script, *_ = app
    script["value"] = ["WAIT"]
    window.show_chat(ch.id)
    ws.post(ch.id, "@agy go", "@agy иди")
    [chat] = store.threads(ch.id)
    window.ask_text = lambda title, label, value: "новое имя"
    actions = {a.text(): a for a in window.pane(chat.id).menu().actions()}
    actions["Rename…"].trigger()
    assert store.thread(chat.id).title == "новое имя"
    assert window.pane(chat.id).title.text() == f"#{chat.id} новое имя"
    actions["Archive"].trigger()
    assert store.thread(chat.id).archived and window.pane_ids() == [] and sessions[0].closed


def test_delete_channel_closes_all_its_sessions(app, qtbot, monkeypatch):
    window, store, ws, ch, sessions, script, *_ = app
    script["value"] = ["WAIT"]
    other = store.add_chat(store.add_project("other", Path(".")).id, "General")
    window.sidebar.reload(store)
    window.show_chat(ch.id)
    ws.post(ch.id, "@claude a", "@claude а")
    ws.post(ch.id, "@agy b", "@agy б")
    ws.post(other.id, "@agy c", "@agy в")
    monkeypatch.setattr(dialogs.QMessageBox, "question", lambda *a: dialogs.QMessageBox.Yes)
    window.sidebar.project_action.emit(ch.project_id, "delete")
    assert [s.closed for s in sessions] == [True, True, False]
    assert not store.project_exists(ch.project_id) and window.feed_view(ch.id) is None
    assert window.sidebar.project_ids() == [other.project_id]
    assert window.pane_ids() == [c.id for c in store.threads(other.id)]  # the other channel's thread stays open


def test_channel_rename_archive_unarchive(app):
    window, store, ws, ch, *_ = app
    window.ask_text = lambda title, label, value: "renamed"
    window.sidebar.project_action.emit(ch.project_id, "rename")
    assert store.project(ch.project_id).name == "renamed" and window.sidebar.project_ids() == [ch.project_id]
    window.sidebar.project_action.emit(ch.project_id, "archive")
    assert store.project(ch.project_id).archived and window.sidebar.project_ids() == []
    window.sidebar.project_action.emit(ch.project_id, "unarchive")
    assert not store.project(ch.project_id).archived and window.sidebar.project_ids() == [ch.project_id]


def test_delete_channel_cancelled_keeps_it(app, monkeypatch):
    window, store, ws, ch, *_ = app
    monkeypatch.setattr(dialogs.QMessageBox, "question", lambda *a: dialogs.QMessageBox.No)
    window.sidebar.project_action.emit(ch.project_id, "delete")
    assert store.project_exists(ch.project_id)


def test_notification_click_opens_thread(app, qtbot):
    window, store, ws, ch, sessions, script, notifier, shown = app
    ws.post(ch.id, "@claude go", "@claude иди")
    [chat] = store.threads(ch.id)
    window.close_pane(chat.id)
    qtbot.waitUntil(lambda: any(t.startswith("Ready for review") for t in shown), timeout=3000)
    notifier.tray.messageClicked.emit()
    assert window.pane_ids() == [chat.id]


def test_visible_thread_is_not_notified(app, qtbot, monkeypatch):
    window, store, ws, ch, *_ , shown = app
    monkeypatch.setattr(window, "isActiveWindow", lambda: True)
    ws.post(ch.id, "@claude go", "@claude иди")
    [chat] = store.threads(ch.id)
    qtbot.waitUntil(lambda: store.task_for_thread(chat.id).status == "needs_review", timeout=3000)
    qtbot.wait(50)
    assert shown == []


def test_settings_engine_change_swaps_translator(app, qtbot, monkeypatch, tmp_path):
    from agent_panel.app import connect_engine_switch
    window, store, *_ = app

    def fake_exec(dialog):
        dialog.translation_engines_changed.emit()
        return 1

    monkeypatch.setattr(dialogs.SettingsDialog, "exec", fake_exec)
    monkeypatch.setattr(dialogs, "installed_engines", lambda models_dir: ["opus"])

    class Worker:
        got = None

        def set_translator(self, tr):
            Worker.got = tr

    seen = []

    def make(s, m, built):
        seen.append(built)
        return "NEW", ["Engine X is not installed"]

    built = {"tgemma4b": "loaded"}
    connect_engine_switch(window, Worker(), store, tmp_path, make=make, built=built)
    window.open_settings()
    window.open_settings()
    assert Worker.got == "NEW"
    assert seen == [built, built] and seen[0] is built  # loaded engines are reused across switches


class _Accept:
    """Stands in for a dialog that Master fills and accepts."""
    answer = None

    def __init__(self, *a, **kw):
        pass

    def exec(self):
        return True

    def values(self):
        return self.answer

    def value(self):
        return self.answer


def test_full_flow_project_chat_threads(app, qtbot, monkeypatch, tmp_path):
    from PySide6.QtCore import QMimeData, QUrl

    from agent_panel.ui import main_window as mw
    from agent_panel.ui.activity_view import ActivityView
    window, store, ws, _ch, sessions, *_ = app
    root = tmp_path / "DieselDrive"
    root.mkdir()
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"png")
    monkeypatch.setattr(mw, "NewProjectDialog", type("P", (_Accept,), {"answer": ("DieselDrive", root, "Design doc")}))
    monkeypatch.setattr(mw, "NewChatDialog", type("C", (_Accept,), {"answer": "Phase 1"}))
    # 1. Add the project with its first chat, then + a chat
    window.sidebar.add_project_requested.emit()
    project = store.projects()[-1]
    [design] = store.chats(project.id)
    window.sidebar.add_chat_requested.emit(project.id)
    phase = store.chats(project.id)[-1]
    assert (design.title, phase.title) == ("Design doc", "Phase 1")
    assert window.sidebar.chat_ids(project.id) == [design.id, phase.id] and window.sidebar.current_chat() == phase.id
    doc = store.add_thread(design.id, "дизайн", "claude")
    store.add_message(doc.id, "agent", text_en="Gearbox spec is in Docs/gear.md")
    # 2. Both briefs
    ws.save_brief("project", project.id, "цели проекта")
    ws.save_brief("chat", phase.id, "фаза 1: коробка")
    qtbot.waitUntil(lambda: (ws.brief_state("project", project.id), ws.brief_state("chat", phase.id)) == (
        "translated", "translated"), timeout=3000)
    # 3. @claude in Phase 1 with a picture
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(shot))])
    window.feed_view(phase.id).composer.edit.insertFromMimeData(mime)
    [(rel, _name, _kind)] = window.feed_view(phase.id).composer.files()
    send(window, phase.id, "@claude собери коробку")
    qtbot.waitUntil(lambda: len(sessions) == 1 and bool(sessions[0].sent), timeout=3000)
    first = sessions[0].sent[0]
    assert first.startswith("Project brief:\n[en]цели проекта\n\nChat brief (Phase 1):\n[en]фаза 1: коробка\n\nTask:\n")
    assert first.endswith(f"\n\nAttached files:\n- `{rel}`") and (root / rel).read_bytes() == b"png"
    # 4. @agy with a ref to the Design doc thread
    send(window, phase.id, f"@agy проверь #{doc.id}")
    qtbot.waitUntil(lambda: len(sessions) == 2 and bool(sessions[1].sent), timeout=3000)
    assert f"Context from thread #{doc.id} (Claude Code):\nGearbox spec is in Docs/gear.md" in sessions[1].sent[0]
    claude_t, agy_t = store.threads(phase.id)
    qtbot.waitUntil(lambda: all(store.task_for_thread(t.id).status == "needs_review" for t in (claude_t, agy_t)),
                    timeout=3000)
    # 6. Activity shows the project and the chat
    window.sidebar.activity_button.click()
    activity = window.center.currentWidget()
    assert isinstance(activity, ActivityView)
    texts = [r.text() for r in activity.findChildren(QPushButton, "ActivityRow")]
    assert len(texts) == 2 and all(t.startswith("DieselDrive / Phase 1  ·  #") for t in texts)
    # 5. Both threads Done
    for t in (claude_t, agy_t):
        window.open_thread(t.id)
        window.pane(t.id).findChild(QPushButton, "DoneButton").click()
    assert [store.task_for_thread(t.id).status for t in (claude_t, agy_t)] == ["done", "done"]
    assert window.sidebar.activity_count.isHidden()
