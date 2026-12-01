from pathlib import Path

import pytest
from PySide6.QtWidgets import QComboBox, QTableWidget

from agent_panel.store import Store
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.tasks_panel import TasksPanel
from agent_panel.ui.theme import load_theme
from agent_panel.workspace import Workspace
from conftest import FakeTranslator
from fakes import FakeSession


@pytest.fixture
def env(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    worker = TranslationWorker(FakeTranslator())
    worker.start()
    sessions = []

    def factory(chat, _s):
        def make(cid, cwd, sid):
            s = FakeSession(cid, cwd, sid, ["WAIT"])
            sessions.append(s)
            return s
        return make

    ws = Workspace(store, worker, load_theme("default"), session_factory=factory)
    ch = store.add_chat(store.add_project("game", Path(".")).id, 'General')
    other = store.add_chat(store.add_project("other", Path(".")).id, 'General')
    store.add_task(other.id, "чужая")

    def panel():
        p = TasksPanel(ch.id, store, ws, load_theme("default"))
        qtbot.addWidget(p)
        return p

    yield store, ws, ch, panel, sessions
    ws.shutdown()
    worker.shutdown()


def table(p) -> QTableWidget:
    return p.findChild(QTableWidget, "TasksTable")


def column(p, col):
    t = table(p)
    return [t.item(r, col).text() for r in range(t.rowCount())]


def test_lists_channel_tasks_with_status(env):
    store, ws, ch, panel, _ = env
    store.add_task(ch.id, "почини колесо")
    chat = store.add_thread(ch.id, "t", "agy")
    store.add_task(ch.id, "покрась", "agy", chat.id, "needs_review")
    p = panel()
    assert p.objectName() == "TasksPanel" and not p.isModal()
    assert column(p, 1) == ["почини колесо", "покрась"]
    assert column(p, 0) == ["to do", "needs review"]
    assert column(p, 2) == ["", "Antigravity"]
    assert all(column(p, 3))


def test_add_task_creates_todo(env):
    store, ws, ch, panel, _ = env
    p = panel()
    p.ask_title = lambda: None
    p.add_button.click()
    assert store.tasks(ch.id) == []
    p.ask_title = lambda: "новая задача"
    p.add_button.click()
    [t] = store.tasks(ch.id)
    assert (t.title, t.status, t.agent, t.thread_id) == ("новая задача", "todo", None, None)
    assert column(p, 1) == ["новая задача"]


def test_assign_opens_thread(env, qtbot):
    store, ws, ch, panel, sessions = env
    t = store.add_task(ch.id, "почини")
    p = panel()
    table(p).selectRow(0)
    p.ask_agent = lambda: "agy"
    with qtbot.waitSignal(p.thread_requested, timeout=1000) as sig:
        p.assign_button.click()
    got = store.task(t.id)
    assert (got.status, got.agent, got.thread_id) == ("working", "agy", sig.args[0])
    assert column(p, 0) == ["working"]


def test_buttons_follow_status(env):
    store, ws, ch, panel, _ = env
    chat = store.add_thread(ch.id, "t", "claude")
    store.add_task(ch.id, "todo")
    store.add_task(ch.id, "review", "claude", chat.id, "needs_review")
    store.add_task(ch.id, "done", "claude", chat.id, "done")
    p = panel()
    state = lambda: tuple(b.isEnabled() for b in (p.assign_button, p.open_button, p.done_button, p.return_button,
                                                    p.delete_button))
    assert state() == (False, False, False, False, False)  # nothing selected
    table(p).selectRow(0)
    assert state() == (True, False, False, False, True)
    table(p).selectRow(1)
    assert state() == (False, True, True, True, True)
    table(p).selectRow(2)
    assert state() == (False, True, False, False, True)
    assert p.add_button.isEnabled()


def test_done_return_delete_and_open(env, qtbot):
    store, ws, ch, panel, sessions = env
    ws.post(ch.id, "@claude go", "@claude иди")
    [chat] = store.threads(ch.id)
    task = store.task_for_thread(chat.id)
    store.update_task(task.id, status="needs_review")
    p = panel()
    p.refresh()
    table(p).selectRow(0)
    with qtbot.waitSignal(p.thread_requested, timeout=1000) as sig:
        p.open_button.click()
    assert sig.args == [chat.id]
    p.ask_comment = lambda: "ещё раз"
    p.return_button.click()
    qtbot.waitUntil(lambda: sessions[0].sent[-1] == "[en]ещё раз", timeout=3000)
    assert store.task(task.id).status == "working"
    store.update_task(task.id, status="needs_review")
    p.refresh()
    table(p).selectRow(0)
    p.done_button.click()
    assert store.task(task.id).status == "done"
    table(p).selectRow(0)
    p.delete_button.click()
    assert store.tasks(ch.id) == [] and store.thread_exists(chat.id)  # the thread stays


def test_double_click_requests_thread(env, qtbot):
    store, ws, ch, panel, _ = env
    chat = store.add_thread(ch.id, "t", "claude")
    store.add_task(ch.id, "x", "claude", chat.id, "working")
    p = panel()
    with qtbot.waitSignal(p.thread_requested, timeout=1000) as sig:
        table(p).cellDoubleClicked.emit(0, 1)
    assert sig.args == [chat.id]


def test_filter_by_status(env):
    store, ws, ch, panel, _ = env
    store.add_task(ch.id, "a")
    store.add_task(ch.id, "b", status="done")
    p = panel()
    f = p.findChild(QComboBox, "TaskFilter")
    f.setCurrentIndex(f.findData("done"))
    assert column(p, 1) == ["b"]
    f.setCurrentIndex(f.findData(None))
    assert column(p, 1) == ["a", "b"]


# ---------------------------------------------------------------- chat and project scope


def test_scope_this_chat(env):
    store, ws, ch, panel, _ = env
    phase = store.add_chat(ch.project_id, "Phase 1")
    store.add_task(ch.id, "моя")
    store.add_task(phase.id, "соседняя")
    p = panel()
    assert p.windowTitle() == "Tasks — game / # General"
    scope = p.findChild(QComboBox, "TaskScope")
    assert [scope.itemText(i) for i in range(scope.count())] == ["This chat", "Whole project"]
    assert scope.currentText() == "This chat"
    assert column(p, 1) == ["моя"] and table(p).columnCount() == 4


def test_scope_whole_project_has_chat_column(env):
    store, ws, ch, panel, _ = env
    phase = store.add_chat(ch.project_id, "Phase 1")
    store.add_task(ch.id, "моя")
    store.add_task(phase.id, "соседняя", status="done")
    p = panel()
    p.findChild(QComboBox, "TaskScope").setCurrentIndex(1)
    assert column(p, 1) == ["моя", "соседняя"]  # the other project's task stays out
    assert table(p).columnCount() == 5 and table(p).horizontalHeaderItem(2).text() == "Chat"
    assert column(p, 2) == ["General", "Phase 1"]
    p.filter.setCurrentIndex(p.filter.findData("done"))
    assert column(p, 1) == ["соседняя"]
    p.findChild(QComboBox, "TaskScope").setCurrentIndex(0)
    assert column(p, 1) == [] and table(p).columnCount() == 4


def test_add_goes_to_current_chat(env):
    store, ws, ch, panel, _ = env
    phase = store.add_chat(ch.project_id, "Phase 1")
    store.add_task(phase.id, "соседняя")
    p = panel()
    p.findChild(QComboBox, "TaskScope").setCurrentIndex(1)
    p.ask_title = lambda: "новая"
    p.add_button.click()
    assert [t.title for t in store.tasks(chat_id=ch.id)] == ["новая"]
    assert [t.title for t in store.tasks(chat_id=phase.id)] == ["соседняя"]
    assert column(p, 1) == ["соседняя", "новая"]
