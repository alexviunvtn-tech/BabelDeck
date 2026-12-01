from pathlib import Path

import pytest

from agent_panel.store import Store
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.chat_feed_view import ChatFeedView
from agent_panel.ui.main_window import MainWindow
from agent_panel.ui.theme import load_theme
from agent_panel.workspace import Workspace
from conftest import FakeTranslator
from fakes import FakeSession


@pytest.fixture
def env(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    worker = TranslationWorker(FakeTranslator())
    worker.start()
    theme = load_theme("default")
    ws = Workspace(store, worker, theme,
                   session_factory=lambda chat, _s: lambda cid, cwd, sid: FakeSession(cid, cwd, sid, ["WAIT"]))
    ch = store.add_chat(store.add_project("game", Path(".")).id, "General")
    chats = [store.add_thread(ch.id, f"t{i}", "claude") for i in range(3)]
    w = MainWindow(store, theme, ws)
    qtbot.addWidget(w)
    yield w, store, ws, ch, chats
    ws.shutdown()
    worker.shutdown()


def test_window_title_from_theme(qtbot, tmp_path, env):
    w, store, ws, *_ = env
    assert w.windowTitle() == "BabelDeck"
    theme = load_theme("default")
    theme._data["brand"]["title"] = "My Deck"
    other = MainWindow(store, theme, ws)
    qtbot.addWidget(other)
    assert other.windowTitle() == "My Deck"


def test_open_thread_replaces_pane(env):
    w, store, ws, ch, (a, b, c) = env
    w.open_thread(a.id)
    w.open_thread(b.id)
    assert w.pane_ids() == [b.id]
    assert not w.thread_area.isHidden()


def test_split_shows_two_panes(env):
    w, store, ws, ch, (a, b, c) = env
    w.open_thread(a.id)
    w.open_thread(b.id, split=True)
    assert w.pane_ids() == [a.id, b.id]
    w.open_thread(a.id)  # already open: nothing moves
    assert w.pane_ids() == [a.id, b.id]


def test_third_split_replaces_oldest(env):
    w, store, ws, ch, (a, b, c) = env
    w.open_thread(a.id)
    w.open_thread(b.id, split=True)
    w.open_thread(c.id, split=True)
    assert w.pane_ids() == [b.id, c.id]


def test_split_button_opens_next_beside(env):
    w, store, ws, ch, (a, b, c) = env
    w.open_thread(a.id)
    w.pane(a.id).split_requested.emit(a.id)
    w.open_thread(b.id)
    assert w.pane_ids() == [a.id, b.id]
    w.open_thread(c.id)  # one split only: the next plain open replaces again
    assert w.pane_ids() == [a.id, c.id]


def test_close_pane(env):
    w, store, ws, ch, (a, b, c) = env
    w.open_thread(a.id)
    w.open_thread(b.id, split=True)
    w.pane(a.id).close_requested.emit(a.id)
    assert w.pane_ids() == [b.id]
    w.close_pane(b.id)
    assert w.pane_ids() == [] and w.thread_area.isHidden()
    w.open_thread(a.id)  # the thread's widget survived its pane
    assert w.pane_ids() == [a.id]


def test_project_selected_shows_chat_feed(env, qtbot):
    w, store, ws, ch, (a, b, c) = env
    w.sidebar.select_project(ch.project_id)
    view = w.center.currentWidget()
    assert isinstance(view, ChatFeedView) and view.chat_id == ch.id
    view.thread_requested.emit(b.id)
    assert w.pane_ids() == [b.id]


def test_posting_opens_the_new_thread(env):
    w, store, ws, ch, _ = env
    ws.post(ch.id, "@agy go", "@agy иди")
    new = store.threads(ch.id)[-1]
    assert w.pane_ids() == [new.id]


def test_thread_status_reaches_sidebar(env, qtbot):
    w, store, ws, ch, _ = env
    ws.post(ch.id, "@agy go", "@agy иди")
    qtbot.waitUntil(lambda: w.sidebar.chat_badge(ch.id).property("status") == "working", timeout=3000)


def test_brief_button_opens_editor(env):
    from agent_panel.ui.brief_editor import BriefEditor
    w, store, ws, ch, _ = env
    w.show_chat(ch.id)
    w.feed_view(ch.id).header.project_brief_button.click()
    [ed] = [d for d in w.findChildren(BriefEditor) if d.isVisible()]
    assert (ed.owner, ed.owner_id) == ("project", ch.project_id)
    w.feed_view(ch.id).header.project_brief_button.click()  # a second click raises the same editor
    assert len([d for d in w.findChildren(BriefEditor) if d.isVisible()]) == 1


def test_brief_editor_reopens_after_close(env, qtbot):
    from agent_panel.ui.brief_editor import BriefEditor
    w, store, ws, ch, _ = env
    w.open_brief("project", ch.project_id)
    [ed] = [d for d in w.findChildren(BriefEditor) if d.isVisible()]
    ed.reject()  # Close: deleted later
    qtbot.wait(50)
    w.open_brief("project", ch.project_id)
    assert len([d for d in w.findChildren(BriefEditor) if d.isVisible()]) == 1


def test_tasks_button_opens_panel_and_threads(env, qtbot):
    from agent_panel.ui.tasks_panel import TasksPanel
    w, store, ws, ch, (a, b, c) = env
    store.add_task(ch.id, "x", "claude", b.id, "working")
    w.show_chat(ch.id)
    view = w.feed_view(ch.id)
    view.header.tasks_button.click()
    [panel] = [d for d in w.findChildren(TasksPanel) if d.isVisible()]
    panel.thread_requested.emit(b.id)
    assert w.pane_ids() == [b.id]
    panel.ask_title = lambda: "новая"
    panel.add_button.click()
    assert view.header.tasks_button.text() == "Tasks (2)"  # the channel header follows the panel


def test_activity_in_center_and_counter(env, qtbot):
    from agent_panel.ui.activity_view import ActivityView
    w, store, ws, ch, (a, b, c) = env
    store.add_task(ch.id, "x", "claude", b.id, "needs_review")
    ws.activity_changed.emit()
    assert w.sidebar.activity_count.text() == "1"
    w.sidebar.activity_button.click()
    assert isinstance(w.center.currentWidget(), ActivityView)
    w.center.currentWidget().thread_requested.emit(b.id)
    assert w.pane_ids() == [b.id]


def test_search_from_sidebar(env, qtbot):
    from agent_panel.ui.search_view import SearchView
    w, store, ws, ch, (a, b, c) = env
    store.add_message(b.id, "user", text_ru="почини колесо")
    store.set_project_brief(ch.project_id, "про колесо")
    w.sidebar.search_submitted.emit("колесо")
    view = w.center.currentWidget()
    assert isinstance(view, SearchView)
    view.thread_requested.emit(b.id)
    assert w.pane_ids() == [b.id]
    view.project_requested.emit(ch.project_id)
    assert isinstance(w.center.currentWidget(), ChatFeedView)
    assert w.sidebar.current_project() == ch.project_id
    phase = ws.add_chat(ch.project_id, "Phase 1")
    w.sidebar.reload(store)
    view.chat_requested.emit(phase.id)
    assert w.sidebar.current_chat() == phase.id and w.center.currentWidget() is w.feed_view(phase.id)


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


def test_add_project_and_chat_from_sidebar(env, monkeypatch, tmp_path):
    from agent_panel.ui import main_window as mw
    w, store, ws, ch, _ = env
    monkeypatch.setattr(mw, "NewProjectDialog", type("P", (_Accept,), {"answer": ("DieselDrive", tmp_path, "Design doc")}))
    monkeypatch.setattr(mw, "NewChatDialog", type("C", (_Accept,), {"answer": "Phase 1"}))
    w.sidebar.add_project_requested.emit()
    p = store.projects()[-1]
    [design] = store.chats(p.id)
    assert (p.name, p.path, design.title) == ("DieselDrive", tmp_path, "Design doc")
    assert w.sidebar.current_chat() == design.id and w.center.currentWidget() is w.feed_view(design.id)
    w.sidebar.add_chat_requested.emit(p.id)
    phase = store.chats(p.id)[-1]
    assert phase.title == "Phase 1" and w.sidebar.current_chat() == phase.id
    assert w.sidebar.chat_ids(p.id) == [design.id, phase.id]


def test_chat_actions_from_sidebar(env, monkeypatch):
    from agent_panel.ui import dialogs
    from agent_panel.ui.brief_editor import BriefEditor
    w, store, ws, ch, (a, b, c) = env
    phase = ws.add_chat(ch.project_id, "Phase 1")
    w.sidebar.reload(store)
    monkeypatch.setattr(w, "ask_text", lambda *args: "Phase 2")
    w.sidebar.chat_action.emit(phase.id, "rename")
    assert store.chat(phase.id).title == "Phase 2"
    w.sidebar.chat_action.emit(phase.id, "brief")
    [ed] = [d for d in w.findChildren(BriefEditor) if d.isVisible()]
    assert (ed.owner, ed.owner_id) == ("chat", phase.id)
    w.sidebar.project_action.emit(ch.project_id, "brief")
    assert sorted((d.owner, d.owner_id) for d in w.findChildren(BriefEditor) if d.isVisible()) == [
        ("chat", phase.id), ("project", ch.project_id)]
    w.open_thread(a.id)
    w.show_chat(ch.id)
    w.sidebar.chat_action.emit(ch.id, "archive")
    assert store.chat(ch.id).archived and w.pane_ids() == [] and w.feed_view(ch.id) is None
    assert w.sidebar.chat_ids(ch.project_id) == [phase.id]
    w.sidebar.chat_action.emit(ch.id, "unarchive")
    assert not store.chat(ch.id).archived
    asked = []
    monkeypatch.setattr(dialogs.QMessageBox, "question",
                        lambda parent, title, text, *rest: asked.append(text) or dialogs.QMessageBox.Yes)
    w.sidebar.chat_action.emit(phase.id, "delete")
    assert not store.chat_exists(phase.id) and asked[0].startswith("Delete chat # Phase 2?")
    assert asked[0].endswith("Files in .babeldeck\\attachments are kept.")


def test_import_menu_and_finish_opens_first_thread(env, qtbot, monkeypatch):
    w, store, ws, ch, chats = env
    from agent_panel.ui import import_dialog
    opened = []
    monkeypatch.setattr(import_dialog, "find_sessions", lambda now: [])
    file_menu = w.menuBar().actions()[0].menu()
    action = next(a for a in file_menu.actions() if a.text() == "Import sessions…")
    action.trigger()
    assert any(isinstance(d, import_dialog.ImportDialog) for d in w._dialogs.values())
    w.project_action(ch.project_id, "import")
    assert ("import", ch.project_id) in w._dialogs
    t = store.add_imported_thread(store.add_chat(ch.project_id, "Imported").id, "old", "claude", "s1", [], None)
    reloads = []
    monkeypatch.setattr(w.sidebar, "reload", lambda s: reloads.append(s))
    ws.last_imported = [t.id]
    ws.import_finished.emit(1, [])
    assert reloads and w.pane(t.id) is not None


def test_move_to_new_chat_shows_it_in_sidebar(env, monkeypatch):
    w, store, ws, ch, chats = env
    w.open_thread(chats[0].id)
    pane = w.pane(chats[0].id)
    monkeypatch.setattr(pane, "ask_move", lambda: "Phase 9")
    pane._move()
    phase = next(c for c in store.chats(ch.project_id) if c.title == "Phase 9")
    assert store.thread(chats[0].id).chat_id == phase.id
    assert phase.id in w.sidebar.chat_ids(ch.project_id)
