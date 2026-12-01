from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from agent_panel.agents.models import Choice
from agent_panel.store import Store
from agent_panel.ui import chat_feed_view
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.chat_feed_view import ChatFeedView
from agent_panel.ui.theme import load_theme
from agent_panel.workspace import Workspace
from conftest import FakeTranslator
from fakes import REPLY, FakeSession


@pytest.fixture
def env(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    store.set_setting("preview", "0")
    worker = TranslationWorker(FakeTranslator())
    worker.start()
    sessions = []

    def session_factory(thread, _store):
        def make(thread_id, cwd, sid):
            s = FakeSession(thread_id, cwd, sid, REPLY)
            sessions.append(s)
            return s
        return make

    ws = Workspace(store, worker, load_theme("default"), session_factory=session_factory)
    ch = store.add_chat(store.add_project("game", Path("E:/Game")).id, "General")

    def view():
        v = ChatFeedView(ch.id, store, ws, load_theme("default"))
        qtbot.addWidget(v)
        return v

    yield store, ws, ch, view, sessions
    ws.shutdown()
    worker.shutdown()


def items(view, name):
    return [w for w in view.feed_widget.findChildren(QWidget, name)]


def test_header_shows_project_and_chat(env):
    store, ws, ch, view, _ = env
    store.rename_chat(ch.id, "Phase 1")
    v = view()
    assert v.objectName() == "ChatFeedView"
    header = v.findChild(QWidget, "ChatHeader")
    assert header.findChild(QLabel, "ChatTitle").text() == "game / # Phase 1"
    assert header.findChild(QLabel, "ChatPath").text() == str(Path("E:/Game"))
    for name, text in (("ChatBriefButton", "Chat brief"), ("ProjectBriefButton", "Project brief"),
                       ("TasksButton", "Tasks (0)"), ("NewThreadButton", "New thread")):
        assert header.findChild(QPushButton, name).text() == text
    assert v.header.bookmarks_slot is not None


def test_two_brief_buttons_open_right_owner(env, qtbot):
    store, ws, ch, view, _ = env
    store.add_project("first", Path("."))  # keeps chat and project ids apart
    v = view()
    with qtbot.waitSignal(v.brief_requested, timeout=1000) as sig:
        v.header.chat_brief_button.click()
    assert sig.args == ["chat", ch.id]
    with qtbot.waitSignal(v.brief_requested, timeout=1000) as sig:
        v.header.project_brief_button.click()
    assert sig.args == ["project", ch.project_id]


def test_completer_threads_whole_project_current_chat_first(env):
    store, ws, ch, view, _ = env
    store.rename_chat(ch.id, "Phase 1")
    design = store.add_chat(ch.project_id, "Design doc")
    doc = store.add_thread(design.id, "дизайн", "claude")
    impl = store.add_thread(ch.id, "реализация", "agy")
    store.add_thread(store.add_chat(store.add_project("x", Path(".")).id, "General").id, "чужой", "claude")
    v = view()
    assert v.composer.completion_items() == ["@claude", "@agy", f"#{impl.id} Phase 1 · реализация",
                                             f"#{doc.id} Design doc · дизайн"]


def test_order_may_ref_thread_of_other_chat(env, qtbot):
    store, ws, ch, view, sessions = env
    design = store.add_chat(ch.project_id, "Design doc")
    doc = store.add_thread(design.id, "doc", "claude")
    store.add_message(doc.id, "agent", text_en="Spec is in Docs/")
    v = view()
    v.composer.send_requested.emit("audit, see", f"@agy проверь #{doc.id}", [])
    qtbot.waitUntil(lambda: bool(sessions) and bool(sessions[0].sent), timeout=3000)
    assert f"Context from thread #{doc.id} (Claude Code):\nSpec is in Docs/" in sessions[0].sent[0]


def test_feed_renders_kinds(env):
    store, ws, ch, view, _ = env
    chat = store.add_thread(ch.id, "t", "claude")
    store.add_feed(ch.id, "note", text_ru="заметка")
    store.add_feed(ch.id, "order", chat.id, text_ru="@claude почини")
    store.add_feed(ch.id, "summary", chat.id, text_ru="готово", text_en="done")
    store.add_feed(ch.id, "status", chat.id, text_ru="✓ Done: почини")
    store.add_feed(ch.id, "summary", chat.id, text_en="only english")
    v = view()
    assert [w.objectName() for w in v.feed_items()] == ["FeedNote", "FeedOrder", "FeedSummary", "FeedStatus",
                                                       "FeedSummary"]
    texts = [w.findChild(QLabel, "FeedText").text() for w in v.feed_items()]
    assert texts == ["заметка", "@claude почини", "готово", "✓ Done: почини", "only english"]


def test_thread_preview_shows_status_and_replies(env):
    store, ws, ch, view, _ = env
    chat = store.add_thread(ch.id, "t", "agy")
    store.add_task(ch.id, "почини", "agy", chat.id, "needs_review")
    store.add_feed(ch.id, "order", chat.id, text_ru="@agy почини")
    for _ in range(2):
        store.add_message(chat.id, "agent", text_en="x")
    v = view()
    preview = v.findChild(QPushButton, "ThreadPreview")
    assert preview.property("status") == "needs_review"
    assert f"#{chat.id}" in preview.text() and "needs review" in preview.text() and "2 replies" in preview.text()


def test_click_preview_requests_thread(env, qtbot):
    store, ws, ch, view, _ = env
    chat = store.add_thread(ch.id, "t", "agy")
    store.add_feed(ch.id, "order", chat.id, text_ru="@agy почини")
    store.add_feed(ch.id, "summary", chat.id, text_ru="готово")
    v = view()
    with qtbot.waitSignal(v.thread_requested, timeout=1000) as sig:
        v.findChild(QPushButton, "ThreadPreview").click()
    assert sig.args == [chat.id]
    with qtbot.waitSignal(v.thread_requested, timeout=1000) as sig:
        v.findChild(QWidget, "FeedSummary").findChild(QPushButton, "OpenThreadButton").click()
    assert sig.args == [chat.id]


def test_unknown_agent_blocked_with_hint(env):
    store, ws, ch, view, sessions = env
    v = view()
    v.composer.edit.setPlainText("@codex сделай")
    v.composer.send_button.click()
    assert v.composer.hint_label.text() == "Unknown agent @codex. Use @claude or @agy."
    assert not v.composer.hint_label.isHidden()
    assert store.feed(ch.id) == [] and sessions == []
    v.composer.edit.setPlainText("письмо a@claude.ai")  # not first word: a note
    v.composer.send_button.click()
    assert v.composer.hint_label.isHidden()


def test_missing_ref_blocked_with_hint(env):
    store, ws, ch, view, sessions = env
    v = view()
    v.composer.edit.setPlainText("@claude смотри #999")
    v.composer.send_button.click()
    assert v.composer.hint_label.text() == "Thread #999 not found"
    assert store.threads(ch.id) == []


def test_post_parses_russian_original(env, qtbot):
    store, ws, ch, view, sessions = env
    old = store.add_thread(ch.id, "old", "agy")
    store.add_message(old.id, "agent", text_en="Wheel is in Car.cpp")
    v = view()
    v.composer.send_requested.emit("claude fix the wheel, see №12", f"@claude почини колесо, см. #{old.id}", [])
    [chat] = [c for c in store.threads(ch.id) if c.id != old.id]
    assert chat.agent == "claude"
    qtbot.waitUntil(lambda: bool(sessions) and bool(sessions[0].sent), timeout=3000)
    prompt = sessions[0].sent[0]
    assert f"Context from thread #{old.id} (Antigravity)" in prompt
    assert prompt.endswith("Task:\nfix the wheel, see №12")
    assert [w.objectName() for w in v.feed_items()] == ["FeedOrder"]  # the view refreshed after posting


def test_note_posted_without_agent(env):
    store, ws, ch, view, sessions = env
    v = view()
    v.composer.send_requested.emit("just a note", "просто заметка", [])
    assert [w.objectName() for w in v.feed_items()] == ["FeedNote"] and sessions == []


def test_completer_offers_agents_and_threads(env):
    store, ws, ch, view, _ = env
    chat = store.add_thread(ch.id, "Fix wheel", "claude")
    v = view()
    assert v.composer.completion_items() == ["@claude", "@agy", f"#{chat.id} General · Fix wheel"]
    v.composer.edit.setPlainText("смотри #")
    cursor = v.composer.edit.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    v.composer.edit.setTextCursor(cursor)
    v.composer.insert_completion(f"#{chat.id} General · Fix wheel")
    assert v.composer.edit.toPlainText() == f"смотри #{chat.id} "
    v.composer.edit.setPlainText("@cl")
    v.composer.edit.setTextCursor(v.composer.edit.textCursor())
    cursor = v.composer.edit.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    v.composer.edit.setTextCursor(cursor)
    assert v.composer.completion_prefix() == "@cl"
    v.composer.insert_completion("@claude")
    assert v.composer.edit.toPlainText() == "@claude "


def test_tasks_button_counts_open_tasks(env):
    store, ws, ch, view, _ = env
    store.add_task(ch.id, "a")
    store.add_task(ch.id, "b", status="needs_review")
    store.add_task(ch.id, "c", status="done")
    v = view()
    assert v.findChild(QPushButton, "TasksButton").text() == "Tasks (2)"
    store.add_task(ch.id, "d", status="working")
    v.refresh()
    assert v.findChild(QPushButton, "TasksButton").text() == "Tasks (3)"


def test_refresh_on_workspace_activity(env, qtbot):
    store, ws, ch, view, _ = env
    v = view()
    ws.post(ch.id, "@claude go", "@claude иди")
    qtbot.waitUntil(lambda: "FeedSummary" in [w.objectName() for w in v.feed_items()], timeout=3000)


def test_bookmarks_bar_in_header(env, qtbot):
    from agent_panel.ui.bookmarks import BookmarksBar
    store, ws, ch, view, _ = env
    store.add_bookmark(ch.id, "evil", "cmd:calc")
    v = view()
    bar = v.header.findChild(BookmarksBar, "BookmarksBar")
    assert bar is not None and bar.project_id == ch.project_id
    with qtbot.waitSignal(v.hint, timeout=1000) as sig:
        bar.findChild(QPushButton, "BookmarkButton").click()
    assert sig.args == ["Only web links and files can be bookmarked."]


def test_new_thread_pick_only_for_its_agent(env, monkeypatch):
    store, ws, ch, view, _ = env
    v = view()

    class Dialog:  # Master picks Claude / opus in New thread
        def __init__(self, *a, **kw):
            pass

        def exec(self):
            return True

        def values(self):
            return "claude", "сделай"

        def choice(self):
            return Choice("opus", "high")

    monkeypatch.setattr(chat_feed_view, "NewThreadDialog", Dialog)
    monkeypatch.setattr(v.composer, "send", lambda: None)  # Master cancels the preview
    v._new_thread()
    v._post("@agy go", "@agy иди")  # then types an order to another agent by hand
    v._new_thread()
    v._post("@claude do", "@claude сделай")
    agy, claude = store.threads(ch.id)
    assert (agy.model, agy.effort) == (None, None)
    assert (claude.model, claude.effort) == ("opus", "high")


# ---------------------------------------------------------------- attachments in the chat feed

from PySide6.QtCore import QMimeData, QUrl


def _drop(v, *paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    v.composer.edit.insertFromMimeData(mime)


@pytest.fixture
def fenv(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    store.set_setting("preview", "0")
    worker = TranslationWorker(FakeTranslator())
    worker.start()
    sessions = []

    def session_factory(thread, _store):
        def make(thread_id, cwd, sid):
            s = FakeSession(thread_id, cwd, sid, REPLY)
            sessions.append(s)
            return s
        return make

    ws = Workspace(store, worker, load_theme("default"), session_factory=session_factory)
    root, outside = tmp_path / "game", tmp_path / "Downloads"
    root.mkdir()
    outside.mkdir()
    (outside / "wheel.png").write_bytes(b"png")
    _, ch = ws.add_project("game", root)
    v = ChatFeedView(ch.id, store, ws, load_theme("default"))
    qtbot.addWidget(v)
    yield store, ws, ch, v, sessions, root, outside
    ws.shutdown()
    worker.shutdown()


def test_order_with_files_in_chat_feed_goes_to_new_thread(fenv, qtbot):
    store, ws, ch, v, sessions, root, outside = fenv
    _drop(v, outside / "wheel.png")
    [(rel, _, _)] = v.composer.files()
    v.composer.edit.setPlainText("@claude look")
    v.composer.send_button.click()
    [t] = store.threads(ch.id)
    [m] = [m for m in store.messages(t.id) if m.role == "user"]
    assert [a.path_rel for a in store.attachments_for_message(m.id)] == [rel]
    assert sessions[0].sent[0].endswith(f"Attached files:\n- `{rel}`")
    assert (root / rel).read_bytes() == b"png"


def test_note_with_files_stays_in_feed(fenv):
    store, ws, ch, v, sessions, root, outside = fenv
    _drop(v, outside / "wheel.png")
    v.composer.edit.setPlainText("скрин колеса")
    v.composer.send_as_is_button.click()
    note = next(f for f in store.feed(ch.id) if f.kind == "note")
    assert [a.name for a in store.attachments_for_feed(note.id)] == ["wheel.png"]
    assert store.threads(ch.id) == [] and sessions == []
    notices = [f.text_en for f in store.feed(ch.id) if f.kind == "status"]
    assert notices == ["Attachments are copied to .babeldeck\\attachments in the project folder."]


def test_chips_rendered_in_thread_and_feed(fenv, qtbot):
    store, ws, ch, v, sessions, root, outside = fenv
    _drop(v, outside / "wheel.png")
    v.composer.edit.setPlainText("@claude look")
    v.composer.send_button.click()
    order = next(w for w in v.feed_items() if w.objectName() == "FeedOrder")
    assert [c.property("kind") for c in order.findChildren(QWidget, "AttachmentChip")] == ["image"]
    [t] = store.threads(ch.id)
    view = ws.controller(t.id).view
    [m] = [m for m in store.messages(t.id) if m.role == "user"]
    assert len(view.bubble(m.id).findChildren(QWidget, "AttachmentChip")) == 1


def test_completer_after_mention_in_feed(env):
    store, ws, ch, view, _ = env
    store.set_commands(ch.project_id, [("review", "Review a PR")])
    v = view()
    for text, prefix in (("@claude /re", "/re"), ("@agy /re", ""), ("/re", "")):
        v.composer.edit.setPlainText(text)
        cursor = v.composer.edit.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        v.composer.edit.setTextCursor(cursor)
        assert v.composer.completion_prefix() == prefix, text
    v.composer.edit.setPlainText("@claude /re")
    cursor = v.composer.edit.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    v.composer.edit.setTextCursor(cursor)
    assert v.composer.completion_items() == ["/review — Review a PR"]
