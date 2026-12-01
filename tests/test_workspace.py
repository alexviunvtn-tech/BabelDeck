from pathlib import Path

import pytest

from agent_panel.agents.events import AgentFailed, PermissionAsked, TurnDone
from agent_panel.agents.models import AgyModel, Choice
from agent_panel.store import Store
from agent_panel.translate.worker import TranslationWorker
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
    sessions: list[FakeSession] = []
    scripts = {"claude": REPLY, "agy": REPLY}
    delay = {"value": 0.0}

    def session_factory(thread, _store):
        def make(thread_id, cwd, sid):
            s = FakeSession(thread_id, cwd, sid, scripts[thread.agent], delay["value"])
            sessions.append(s)
            return s
        return make

    ws = Workspace(store, worker, load_theme("default"), session_factory=session_factory)
    notes = []
    ws.notify.connect(lambda title, body, thread_id: notes.append((title, thread_id)))
    yield ws, store, sessions, scripts, notes, delay
    ws.shutdown()
    worker.shutdown()


def new_chat(store, name="game"):
    """A new project with its first chat; returns the chat."""
    return store.add_chat(store.add_project(name, Path(".")).id, "General")


def task_status(store, thread_id):
    return store.task_for_thread(thread_id).status


def test_post_without_mention_is_note(env):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    ws.post(ch.id, "just a note", "просто заметка")
    assert [(f.kind, f.text_ru) for f in store.feed(ch.id)] == [("note", "просто заметка")]
    assert store.threads(ch.id) == [] and store.tasks() == [] and sessions == []


def test_post_with_mention_creates_thread_task_feed(env, qtbot):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    opened = []
    ws.thread_opened.connect(opened.append)
    ws.post(ch.id, "@agy fix the wheel", "@agy почини колесо")
    [chat] = store.threads(ch.id)
    assert (chat.agent, chat.title) == ("agy", "почини колесо")
    [task] = store.tasks()
    assert (task.status, task.agent, task.thread_id, task.title) == ("working", "agy", chat.id, "почини колесо")
    [order] = store.feed(ch.id)
    assert (order.kind, order.thread_id) == ("order", chat.id)
    assert sessions[0].sent == ["fix the wheel"]
    assert opened == [chat.id]


def test_post_strips_mention_from_english(env):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    ws.post(ch.id, "Claude, fix #wheel", "@claude почини")
    ws.post(ch.id, "Fix it", "@claude почини")  # translator dropped the name: nothing to strip
    assert [s.sent[0] for s in sessions] == ["fix #wheel", "Fix it"]


def test_first_prompt_has_brief_and_refs(env, qtbot):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    store.set_project_brief(ch.project_id, "Цели: машина")
    old = store.add_thread(ch.id, "old", "agy")
    store.add_message(old.id, "agent", text_en="Wheel is in Car.cpp")
    ws.post(ch.id, f"@claude fix, see #{old.id}", f"@claude почини, см. #{old.id}")
    [chat] = [c for c in store.threads(ch.id) if c.id != old.id]
    qtbot.waitUntil(lambda: bool(sessions) and bool(sessions[0].sent), timeout=3000)  # after the brief's translation
    first = sessions[0].sent[0]
    assert first.startswith("Project brief:\n[en]Цели: машина\n\n") and f"Context from thread #{old.id} (Antigravity):\nWheel is in Car.cpp" in first
    assert first.endswith(f"Task:\nfix, see #{old.id}")
    [user] = [m for m in store.messages(chat.id) if m.role == "user"]
    assert (user.text_ru, user.text_en) == (f"почини, см. #{old.id}", first)  # Show original: what the agent got
    qtbot.waitUntil(lambda: task_status(store, chat.id) == "needs_review", timeout=3000)
    ws.controller(chat.id).send_order("more", "ещё", ())
    assert sessions[0].sent[1] == "more"


def test_turn_done_moves_task_to_review_and_posts_summary(env, qtbot):
    ws, store, sessions, scripts, notes, _ = env
    ch = new_chat(store)
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.threads(ch.id)
    qtbot.waitUntil(lambda: task_status(store, chat.id) == "needs_review", timeout=3000)
    summary = [f for f in store.feed(ch.id) if f.kind == "summary"]
    assert [(f.thread_id, f.text_en) for f in summary] == [(chat.id, "done: fix")]
    qtbot.waitUntil(lambda: [f.text_ru for f in store.feed(ch.id) if f.kind == "summary"] == ["[ru]done: fix"],
                    timeout=3000)
    assert (f"Ready for review — #{chat.id} почини", chat.id) in notes


def test_summary_is_cut_to_300_chars(env, qtbot):
    ws, store, sessions, scripts, *_ = env
    from agent_panel.agents.events import AgentText
    scripts["claude"] = [lambda c, t: AgentText(c, "x" * 1000), lambda c, t: TurnDone(c, None, None, None)]
    ch = new_chat(store)
    ws.post(ch.id, "@claude go", "@claude иди")
    qtbot.waitUntil(lambda: any(f.kind == "summary" for f in store.feed(ch.id)), timeout=3000)
    [s] = [f for f in store.feed(ch.id) if f.kind == "summary"]
    assert s.text_en == "x" * 300
    qtbot.waitUntil(lambda: [f.text_ru for f in store.feed(ch.id) if f.kind == "summary"] == ["[ru]" + "x" * 296],
                    timeout=3000)


def test_failure_moves_task_to_review_with_note(env, qtbot):
    ws, store, sessions, scripts, notes, _ = env
    scripts["claude"] = [lambda c, t: AgentFailed(c, "claude not found")]
    ch = new_chat(store)
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.threads(ch.id)
    qtbot.waitUntil(lambda: task_status(store, chat.id) == "needs_review", timeout=3000)
    assert store.task_for_thread(chat.id).note == "claude not found"
    assert (f"Agent failed — #{chat.id} почини", chat.id) in notes


def test_only_master_marks_done(env, qtbot):
    ws, store, sessions, scripts, notes, delay = env
    ch = new_chat(store)
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.threads(ch.id)
    qtbot.waitUntil(lambda: task_status(store, chat.id) == "needs_review", timeout=3000)
    task = store.task_for_thread(chat.id)
    ws.mark_done(task.id)
    assert store.task(task.id).status == "done"
    assert store.feed(ch.id)[-1].kind == "status" and store.feed(ch.id)[-1].text_ru == "✓ Done: почини"
    # Done while the agent still works: the end of its turn does not take Done away
    delay["value"] = 0.2
    ws.post(ch.id, "@claude more", "@claude ещё")
    other = store.threads(ch.id)[-1]
    ws.mark_done(store.task_for_thread(other.id).id)
    qtbot.waitUntil(lambda: any(f.kind == "summary" and f.thread_id == other.id for f in store.feed(ch.id)),
                    timeout=3000)
    assert task_status(store, other.id) == "done"


def test_return_sends_comment_and_sets_working(env, qtbot):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.threads(ch.id)
    qtbot.waitUntil(lambda: task_status(store, chat.id) == "needs_review", timeout=3000)
    task = store.task_for_thread(chat.id)
    store.update_task(task.id, note="old note")
    ws.return_task(task.id, "redo the axle", "переделай ось")
    got = store.task(task.id)
    assert (got.status, got.note) == ("working", None)
    assert sessions[0].sent[-1] == "redo the axle"
    assert any(m.role == "user" and m.text_ru == "переделай ось" for m in store.messages(chat.id))
    assert any(f.kind == "status" and f.text_ru == "↩ Returned: почини" for f in store.feed(ch.id))
    qtbot.waitUntil(lambda: task_status(store, chat.id) == "needs_review", timeout=3000)


def test_assign_todo_opens_thread(env, qtbot):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    task = store.add_task(ch.id, "почини колесо")
    thread_id = ws.assign(task.id, "agy")
    chat = store.thread(thread_id)
    assert (chat.agent, chat.chat_id) == ("agy", ch.id)
    got = store.task(task.id)
    assert (got.status, got.agent, got.thread_id) == ("working", "agy", thread_id)
    assert any(f.kind == "order" and f.thread_id == thread_id for f in store.feed(ch.id))
    qtbot.waitUntil(lambda: bool(sessions) and sessions[0].sent == ["[en]почини колесо"], timeout=3000)


def test_activity_lists_permission_and_review(env, qtbot):
    ws, store, sessions, scripts, notes, _ = env
    scripts["agy"] = [lambda c, t: PermissionAsked(c, "r1", "Bash", "rm x"), "WAIT",
                      lambda c, t: TurnDone(c, None, None, None)]
    a, b = new_chat(store, "a"), new_chat(store, "b")
    changes = []
    ws.activity_changed.connect(lambda: changes.append(1))
    ws.post(a.id, "@agy go", "@agy иди")
    ws.post(b.id, "@claude go", "@claude иди")
    [wait_chat], [review_chat] = store.threads(a.id), store.threads(b.id)
    qtbot.waitUntil(lambda: len(ws.activity()) == 2, timeout=3000)
    got = sorted((i.kind, i.project_id, i.thread_id, i.title) for i in ws.activity())
    assert got == [("permission", a.project_id, wait_chat.id, "иди"), ("review", b.project_id, review_chat.id, "иди")]
    assert all(i.since for i in ws.activity())
    assert changes
    assert (f"Permission needed — #{wait_chat.id} иди", wait_chat.id) in notes


def test_other_agent_mention_inside_thread_blocked(env, qtbot):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.threads(ch.id)
    qtbot.waitUntil(lambda: task_status(store, chat.id) == "needs_review", timeout=3000)
    ctrl = ws.controller(chat.id)
    ctrl.composer.edit.setPlainText("@agy сделай")
    ctrl.composer.send_button.click()
    assert not ctrl.composer.hint_label.isHidden()
    assert ctrl.composer.hint_label.text() == ("This thread belongs to Claude Code. "
                                               "Mention @agy in the chat to start a new thread.")
    assert ctrl.composer.edit.toPlainText() == "@agy сделай"
    assert sessions[0].sent == ["fix"]
    ctrl.composer.edit.setPlainText("#999 глянь")
    ctrl.composer.send_button.click()
    assert ctrl.composer.hint_label.text() == "Thread #999 not found"
    ctrl.composer.edit.setPlainText("@claude ещё")  # its own agent is fine, the mention is dropped
    ctrl.composer.send_button.click()
    qtbot.waitUntil(lambda: len(sessions[0].sent) == 2, timeout=3000)
    assert ctrl.composer.hint_label.isHidden()


def test_assign_then_delete_before_translation_is_quiet(env, qtbot):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    task = store.add_task(ch.id, "почини")
    thread_id = ws.assign(task.id, "claude")
    ws.delete_thread(thread_id)
    qtbot.wait(200)  # the translation comes back for a thread that is gone
    assert sessions == [] and store.threads(ch.id, include_archived=True) == []


# ------------------------------------------------------------ B3: brief translation cache

import threading
import time

from agent_panel.app import ThreadController


class SwitchTranslator(FakeTranslator):
    """Records calls; fails on texts with a word from `fail`, waits on texts with a word from `slow`."""

    def __init__(self):
        self.calls, self.fail, self.slow = [], set(), set()
        self.lock = threading.Lock()

    def translate(self, text, src, dst):
        with self.lock:
            self.calls.append(text)
        if any(w in text for w in self.slow):
            time.sleep(0.5)
        if any(w in text for w in self.fail):
            raise RuntimeError("models are not available")
        return super().translate(text, src, dst)


@pytest.fixture
def benv(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    tr = SwitchTranslator()
    worker = TranslationWorker(tr)
    worker.start()
    sessions = []

    def session_factory(thread, _store):
        def make(thread_id, cwd, sid):
            s = FakeSession(thread_id, cwd, sid, REPLY)
            sessions.append(s)
            return s
        return make

    ws = Workspace(store, worker, load_theme("default"), session_factory=session_factory)
    yield ws, store, tr, sessions
    ws.shutdown()
    worker.shutdown()


def test_brief_translated_once(benv, qtbot):
    ws, store, tr, sessions = benv
    ch = new_chat(store)
    ws.save_brief("project", ch.project_id, "цели проекта")
    ws.post(ch.id, "@claude a", "@claude а")  # sent while the translation is still on its way
    qtbot.waitUntil(lambda: store.project(ch.project_id).brief_en == "[en]цели проекта", timeout=3000)
    ws.post(ch.id, "@agy b", "@agy б")
    qtbot.waitUntil(lambda: len(sessions) == 2 and all(s.sent for s in sessions), timeout=3000)
    assert tr.calls.count("цели проекта") == 1
    assert all(s.sent[0].startswith("Project brief:\n[en]цели проекта\n\n") for s in sessions)
    assert ws.brief_for_prompt("project", ch.project_id) == ("[en]цели проекта", True)


def test_brief_edit_retranslates(benv, qtbot):
    ws, store, tr, _ = benv
    ch = new_chat(store)
    ws.save_brief("project", ch.project_id, "старый")
    qtbot.waitUntil(lambda: store.project(ch.project_id).brief_en == "[en]старый", timeout=3000)
    ws.save_brief("project", ch.project_id, "новый")
    assert ws.brief_for_prompt("project", ch.project_id) == (None, False)  # translation on its way
    qtbot.waitUntil(lambda: store.project(ch.project_id).brief_en == "[en]новый", timeout=3000)
    assert tr.calls == ["старый", "новый"]
    ws.save_brief("project", ch.project_id, "")
    assert ws.brief_for_prompt("project", ch.project_id) == (None, True)


def test_order_waits_for_fresh_brief(benv, qtbot):
    ws, store, tr, sessions = benv
    ch = new_chat(store)
    ws.save_brief("project", ch.project_id, "старый")
    qtbot.waitUntil(lambda: store.project(ch.project_id).brief_en == "[en]старый", timeout=3000)
    tr.slow.add("новый")
    ws.save_brief("project", ch.project_id, "новый")
    ws.post(ch.id, "@claude go", "@claude иди")
    [chat] = store.threads(ch.id)
    assert sessions == [] or sessions[0].sent == []  # nothing left with the old brief
    assert any(m.role == "notice" and m.text_en == "Waiting for brief translation…" for m in store.messages(chat.id))
    qtbot.waitUntil(lambda: bool(sessions) and bool(sessions[0].sent), timeout=3000)
    assert sessions[0].sent[0] == "Project brief:\n[en]новый\n\nTask:\ngo"


def test_brief_falls_back_to_russian_with_notice(benv, qtbot):
    ws, store, tr, sessions = benv
    tr.fail.add("цели")
    ch = new_chat(store)
    threads = []
    ws.brief_changed.connect(lambda _owner, _id: threads.append(threading.current_thread()))
    ws.save_brief("project", ch.project_id, "цели")
    ws.post(ch.id, "@claude go", "@claude иди")
    qtbot.waitUntil(lambda: bool(sessions) and bool(sessions[0].sent), timeout=3000)
    assert set(threads) == {threading.main_thread()}  # a failed translation is handled in the GUI thread
    assert sessions[0].sent[0] == "Project brief:\nцели\n\nTask:\ngo"
    [chat] = store.threads(ch.id)
    notices = [m.text_en for m in store.messages(chat.id) if m.role == "notice"]
    assert notices.count("Brief sent in Russian: translation unavailable.") == 1
    assert ws.brief_for_prompt("project", ch.project_id) == ("цели", True)


def test_brief_wait_gives_up_after_timeout(benv, qtbot, monkeypatch):
    ws, store, tr, sessions = benv
    monkeypatch.setattr(ThreadController, "brief_wait_ms", 100)
    tr.slow.add("цели")
    ch = new_chat(store)
    ws.save_brief("project", ch.project_id, "цели")
    ws.post(ch.id, "@claude go", "@claude иди")
    qtbot.waitUntil(lambda: bool(sessions) and bool(sessions[0].sent), timeout=400)
    assert sessions[0].sent[0] == "Project brief:\nцели\n\nTask:\ngo"
    [chat] = store.threads(ch.id)
    assert any(m.text_en == "Brief sent in Russian: translation unavailable." for m in store.messages(chat.id))
    qtbot.wait(600)  # the late translation does not send the order a second time
    assert len(sessions[0].sent) == 1


# ------------------------------------------------------------ final review fixes


def test_queued_turn_does_not_reach_review_early(env, qtbot):
    ws, store, sessions, scripts, notes, delay = env
    delay["value"] = 0.1
    ch = new_chat(store)
    at_notify = []
    ws.notify.connect(lambda title, body, cid: at_notify.append(
        (title, sum(f.kind == "summary" for f in store.feed(ch.id)), store.task_for_thread(cid).status)))
    ws.post(ch.id, "@claude one", "@claude раз")
    [chat] = store.threads(ch.id)
    ws.controller(chat.id).send_order("two", "два", ())  # queued while the first turn runs
    qtbot.waitUntil(lambda: sum(f.kind == "summary" for f in store.feed(ch.id)) == 2, timeout=3000)
    qtbot.waitUntil(lambda: task_status(store, chat.id) == "needs_review", timeout=3000)
    assert [(n, s) for t, n, s in at_notify if t.startswith("Ready")] == [(2, "needs_review")]


def test_return_with_refs_and_missing_ref(env, qtbot):
    from agent_panel.orders import OrderError
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    old = store.add_thread(ch.id, "old", "agy")
    store.add_message(old.id, "agent", text_en="Axle is in Car.cpp")
    ws.post(ch.id, "@claude fix", "@claude почини")
    chat = store.threads(ch.id)[-1]
    qtbot.waitUntil(lambda: task_status(store, chat.id) == "needs_review", timeout=3000)
    task = store.task_for_thread(chat.id)
    with pytest.raises(OrderError, match="Thread #999 not found"):
        ws.return_with_comment(task.id, "сделай как в #999")
    assert task_status(store, chat.id) == "needs_review" and len(sessions[0].sent) == 1
    ws.return_with_comment(task.id, f"сделай как в #{old.id}")
    qtbot.waitUntil(lambda: len(sessions[0].sent) == 2, timeout=3000)
    assert f"Context from thread #{old.id} (Antigravity):\nAxle is in Car.cpp" in sessions[0].sent[1]


def test_archiving_a_working_thread_does_not_leave_task_working(env, qtbot):
    ws, store, sessions, scripts, *_ = env
    scripts["claude"] = ["WAIT"]
    ch = new_chat(store)
    ws.post(ch.id, "@claude go", "@claude иди")
    [chat] = store.threads(ch.id)
    ws.close_thread(chat.id)  # archive and app shutdown both close the thread mid-turn
    t = store.task_for_thread(chat.id)
    assert (t.status, t.note) == ("needs_review", "Stopped before the agent finished.")


# ---------------------------------------------------------------- model and effort

def test_new_thread_copies_defaults(env):
    ws, store, *_ = env
    ch = new_chat(store)
    store.set_setting("claude_model", "sonnet")
    store.set_setting("claude_effort", "low")
    store.set_setting("agy_model", "gemini-4-neon")
    ws.post(ch.id, "@claude do it", "@claude сделай")
    ws.post(ch.id, "@agy do it", "@agy сделай")
    ws.post(ch.id, "@claude go", "@claude иди", choice=Choice("opus", None))  # New thread dialog's own pick
    claude, agy, picked = store.threads(ch.id)
    assert (claude.model, claude.effort) == ("sonnet", "low")
    assert (agy.model, agy.effort) == ("gemini-4-neon", None)
    assert (picked.model, picked.effort) == ("opus", None)
    task = store.add_task(ch.id, "todo")
    assigned = store.thread(ws.assign(task.id, "claude"))
    assert (assigned.model, assigned.effort) == ("sonnet", "low")


def test_changing_defaults_keeps_old_threads(env):
    ws, store, *_ = env
    ch = new_chat(store)
    store.set_setting("claude_model", "sonnet")
    ws.post(ch.id, "@claude do it", "@claude сделай")
    store.set_setting("claude_model", "")
    ws.post(ch.id, "@claude more", "@claude ещё")
    old, new = store.threads(ch.id)
    assert old.model == "sonnet" and new.model is None


def test_stale_agy_model_fixed_on_open(env):
    ws, store, *_ = env
    ws.agy_models = lambda: [AgyModel("gemini-4-neon", "Gemini 4 Neon", ("low",))]
    ch = new_chat(store)
    chat = store.add_thread(ch.id, "t", "agy", model="gemini-3-old", effort="high")
    ws.controller(chat.id)
    assert (store.thread(chat.id).model, store.thread(chat.id).effort) == (None, None)
    assert store.messages(chat.id)[-1].text_en == "Model gemini-3-old is no longer available: using Default."


# ---------------------------------------------------------------- v3: chats with their own brief


def test_add_project_creates_first_chat(env):
    ws, store, *_ = env
    project, chat = ws.add_project("DieselDrive", Path("."))
    assert (chat.project_id, chat.title, store.project(project.id).name) == (project.id, "General", "DieselDrive")
    _, named = ws.add_project("Other", Path("."), first_chat="Design doc")
    assert named.title == "Design doc"
    phase = ws.add_chat(project.id, "Phase 1")
    assert [c.title for c in store.chats(project.id)] == ["General", "Phase 1"] and phase.project_id == project.id


def test_post_creates_thread_in_chat(env):
    ws, store, sessions, *_ = env
    project, design = ws.add_project("p", Path("."))
    phase = ws.add_chat(project.id, "Phase 1")
    ws.post(phase.id, "@claude build", "@claude собери")
    [t] = store.threads(phase.id)
    assert store.threads(design.id) == [] and store.feed(design.id) == []
    [task] = store.tasks(chat_id=phase.id)
    assert task.thread_id == t.id
    assert [(f.kind, f.thread_id) for f in store.feed(phase.id)] == [("order", t.id)]


def test_first_prompt_has_both_briefs(benv, qtbot):
    ws, store, tr, sessions = benv
    project, chat = ws.add_project("p", Path("."), first_chat="Phase 1")
    ws.save_brief("project", project.id, "цели")
    ws.save_brief("chat", chat.id, "коробка")
    qtbot.waitUntil(lambda: ws.brief_state("chat", chat.id) == "translated", timeout=3000)
    ws.post(chat.id, "@claude go", "@claude иди")
    assert sessions[0].sent == ["Project brief:\n[en]цели\n\nChat brief (Phase 1):\n[en]коробка\n\nTask:\ngo"]
    [t] = store.threads(chat.id)
    ws.controller(t.id).send_order("more", "ещё", ())
    assert sessions[0].sent[1] == "more"  # briefs go only into the first message
    first, second = [m for m in store.messages(t.id) if m.role == "user"]
    assert (first.text_en, second.text_en) == (sessions[0].sent[0], "more")  # Show original shows both briefs


def test_waits_for_both_briefs(benv, qtbot):
    ws, store, tr, sessions = benv
    project, chat = ws.add_project("p", Path("."), first_chat="Phase 1")
    tr.slow.add("коробка")
    ws.save_brief("project", project.id, "цели")
    ws.save_brief("chat", chat.id, "коробка")
    qtbot.waitUntil(lambda: ws.brief_state("project", project.id) == "translated", timeout=3000)
    ws.post(chat.id, "@claude go", "@claude иди")
    assert sessions == [] or sessions[0].sent == []  # the project brief is ready, the chat brief is not
    [t] = store.threads(chat.id)
    assert any(m.text_en == "Waiting for brief translation…" for m in store.messages(t.id))
    qtbot.waitUntil(lambda: bool(sessions) and bool(sessions[0].sent), timeout=3000)
    assert sessions[0].sent[0] == "Project brief:\n[en]цели\n\nChat brief (Phase 1):\n[en]коробка\n\nTask:\ngo"
    qtbot.waitUntil(lambda: [m.text_en for m in store.messages(t.id) if m.role == "user"] == [sessions[0].sent[0]],
                    timeout=1000)  # the message shows the prompt once the waiting is over


def test_both_briefs_go_in_russian_after_timeout(benv, qtbot, monkeypatch):
    ws, store, tr, sessions = benv
    monkeypatch.setattr(ThreadController, "brief_wait_ms", 100)
    tr.slow.update({"цели", "коробка"})
    project, chat = ws.add_project("p", Path("."), first_chat="Phase 1")
    ws.save_brief("project", project.id, "цели")
    ws.save_brief("chat", chat.id, "коробка")
    ws.post(chat.id, "@claude go", "@claude иди")
    qtbot.waitUntil(lambda: bool(sessions) and bool(sessions[0].sent), timeout=600)
    assert sessions[0].sent[0] == "Project brief:\nцели\n\nChat brief (Phase 1):\nкоробка\n\nTask:\ngo"
    [t] = store.threads(chat.id)
    notices = [m.text_en for m in store.messages(t.id) if m.role == "notice"]
    assert notices.count("Brief sent in Russian: translation unavailable.") == 1
    qtbot.wait(1200)  # the late translations do not send the order again
    assert len(sessions[0].sent) == 1


def test_empty_chat_brief_does_not_wait(benv, qtbot):
    ws, store, tr, sessions = benv
    project, chat = ws.add_project("p", Path("."))
    ws.save_brief("project", project.id, "цели")
    qtbot.waitUntil(lambda: ws.brief_state("project", project.id) == "translated", timeout=3000)
    assert ws.brief_state("chat", chat.id) == "empty" and ws.brief_for_prompt("chat", chat.id) == (None, True)
    ws.post(chat.id, "@claude go", "@claude иди")
    assert sessions[0].sent == ["Project brief:\n[en]цели\n\nTask:\ngo"]  # at once, nothing to wait for


def test_chat_brief_change_signal_names_owner(benv, qtbot):
    ws, store, tr, sessions = benv
    project, chat = ws.add_project("p", Path("."))
    got = []
    ws.brief_changed.connect(lambda owner, owner_id: got.append((owner, owner_id)))
    ws.save_brief("chat", chat.id, "коробка")
    qtbot.waitUntil(lambda: store.chat(chat.id).brief_en == "[en]коробка", timeout=3000)
    assert got == [("chat", chat.id), ("chat", chat.id)]  # saved (translating), then translated
    assert store.project(project.id).brief_ru == ""


def test_delete_chat_while_working(env, qtbot, tmp_path, monkeypatch):
    from agent_panel.agents.events import AgentText
    ws, store, sessions, scripts, *_ = env
    scripts["claude"] = ["WAIT"]
    project, a = ws.add_project("p", tmp_path)
    b = ws.add_chat(project.id, "Phase 1")
    ws.post(a.id, "@claude go", "@claude иди")
    ws.post(b.id, "@claude more", "@claude ещё")
    [ta], [tb] = store.threads(a.id), store.threads(b.id)
    copy = tmp_path / ".babeldeck" / "attachments" / "x.png"
    copy.parent.mkdir(parents=True)
    copy.write_bytes(b"png")
    store.add_attachment(project.id, ".babeldeck/attachments/x.png", "x.png", "image",
                         message_id=store.messages(ta.id)[0].id)
    closed_at_delete = []
    real = store.delete_chat
    monkeypatch.setattr(store, "delete_chat", lambda cid: (closed_at_delete.append(sessions[0].closed), real(cid)))
    ws.delete_chat(a.id)
    assert closed_at_delete == [True]  # the session closes before the data goes
    assert not sessions[1].closed and store.thread_exists(tb.id)
    assert not store.chat_exists(a.id) and not store.thread_exists(ta.id)
    sessions[0].event.emit(AgentText(ta.id, "late"))  # a late event is dropped quietly
    qtbot.wait(50)
    assert copy.exists()  # attachment files stay on disk


def test_archive_chat_closes_its_threads(env):
    ws, store, sessions, scripts, *_ = env
    scripts["claude"] = ["WAIT"]
    project, chat = ws.add_project("p", Path("."))
    ws.post(chat.id, "@claude go", "@claude иди")
    ws.archive_chat(chat.id, True)
    assert sessions[0].closed and store.chat(chat.id).archived
    ws.archive_chat(chat.id, False)
    assert not store.chat(chat.id).archived


def test_activity_items_carry_project_and_chat(env, qtbot):
    ws, store, *_ = env
    ws.add_project("first", Path("."))  # so the ids of project, chat and thread all differ
    project, _ = ws.add_project("p", Path("."))
    phase = ws.add_chat(project.id, "Phase 1")
    ws.post(phase.id, "@claude go", "@claude иди")
    [t] = store.threads(phase.id)
    qtbot.waitUntil(lambda: len(ws.activity()) == 1, timeout=3000)
    [item] = ws.activity()
    assert (item.kind, item.project_id, item.chat_id, item.thread_id) == ("review", project.id, phase.id, t.id)


# ---------------------------------------------------------------- attachments

NOTICE = "Attachments are copied to .babeldeck\\attachments in the project folder."
FILES = [(".babeldeck/attachments/20261201-110512_wheel.png", "wheel.png", "image"), ("Source/Car.as", "Car.as", "file")]


def test_prompt_gets_attached_files_block(env, qtbot):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    ws.post(ch.id, "@claude look", "@claude смотри", files=FILES)
    assert sessions[0].sent == ["Task:\nlook\n\nAttached files:\n"
                                "- `.babeldeck/attachments/20261201-110512_wheel.png`\n- `Source/Car.as`"]
    [t] = store.threads(ch.id)
    [m] = [m for m in store.messages(t.id) if m.role == "user"]
    assert [(a.path_rel, a.name, a.kind) for a in store.attachments_for_message(m.id)] == FILES
    [order] = store.feed(ch.id)
    assert [a.path_rel for a in store.attachments_for_feed(order.id)] == [f[0] for f in FILES]
    qtbot.waitUntil(lambda: task_status(store, t.id) == "needs_review", timeout=3000)
    ws.controller(t.id).composer.send_requested.emit("again", "again", [("x.txt", "x.txt", "file")])
    assert sessions[0].sent[1] == "Task:\nagain\n\nAttached files:\n- `x.txt`"  # any message may carry files


def test_first_attachment_notice_once_per_project(env):
    ws, store, *_ = env
    ch = new_chat(store)
    ws.post(ch.id, "@claude a", "@claude а")
    ws.post(ch.id, "@claude b", "@claude б", files=FILES[:1])
    ws.post(ch.id, "@claude c", "@claude в", files=FILES[1:])
    t0, t1, t2 = store.threads(ch.id)
    notices = lambda t: [m.text_en for m in store.messages(t.id) if m.role == "notice"]  # noqa: E731
    assert (notices(t0), notices(t1), notices(t2)) == ([], [NOTICE], [])
    other = new_chat(store, "other")
    ws.post(other.id, "@claude d", "@claude г", files=FILES[:1])
    assert notices(store.threads(other.id)[0]) == [NOTICE]  # each project gets it once


def test_paths_survive_translation():
    from agent_panel.translate.protect import mask, unmask
    text = "смотри `.babeldeck/attachments/20261201-110512_Скриншот 1.png` и `Source/Car.as`"
    masked, table = mask(text)
    assert ".babeldeck" not in masked and "Скриншот" not in masked and "Car.as" not in masked
    assert unmask(masked, table) == text


# ------------------------------------------------------------ Continue in new thread

from agent_panel.agents.events import AgentText, Notice  # noqa: E402
from agent_panel.orders import HANDOFF_PROMPT  # noqa: E402

NOTE = f"done: {HANDOFF_PROMPT}"  # what the fake agent "writes" for the handoff prompt


def _idle_thread(ws, store, qtbot, ch, text="@claude fix", ru="@claude почини"):
    ws.post(ch.id, text, ru)
    thread = store.threads(ch.id)[-1]
    qtbot.waitUntil(lambda: task_status(store, thread.id) == "needs_review", timeout=3000)
    return thread


def test_continue_creates_thread_with_handoff_context(env, qtbot):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    old = _idle_thread(ws, store, qtbot, ch)
    opened = []
    ws.thread_opened.connect(opened.append)
    ws.continue_thread(old.id, "добавь тест")
    qtbot.waitUntil(lambda: len(store.threads(ch.id)) == 2, timeout=3000)
    new = store.threads(ch.id)[1]
    assert sessions[0].sent[-1] == HANDOFF_PROMPT
    qtbot.waitUntil(lambda: len(sessions) == 2 and bool(sessions[1].sent), timeout=3000)
    assert sessions[1].sent[0] == (f"Context from thread #{old.id} (handoff note):\n{NOTE}\n\n"
                                   "Task:\nContinue the work described in the handoff note.\n\n[en]добавь тест")
    assert new.title == f"{old.title} (cont.)" and new.agent == "claude"
    assert store.thread(old.id).continued_in == new.id
    texts = [m.text_en for m in store.messages(old.id)]
    assert "Writing handoff note…" in texts and f"Continued in #{new.id}" in texts
    assert f"↪ #{old.id} continued in #{new.id}" in [f.text_en for f in store.feed(ch.id)]
    assert opened == [new.id]


def test_continue_without_extra_text(env, qtbot):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    old = _idle_thread(ws, store, qtbot, ch)
    ws.continue_thread(old.id)
    qtbot.waitUntil(lambda: len(sessions) == 2 and bool(sessions[1].sent), timeout=3000)
    assert sessions[1].sent[0].endswith("Task:\nContinue the work described in the handoff note.")


def test_task_moves_to_new_thread(env, qtbot):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    old = _idle_thread(ws, store, qtbot, ch)
    [task] = store.tasks()
    ws.continue_thread(old.id)
    qtbot.waitUntil(lambda: len(store.threads(ch.id)) == 2, timeout=3000)
    new = store.threads(ch.id)[1]
    assert store.task(task.id).thread_id == new.id
    assert store.task(task.id).status in ("working", "needs_review")
    assert store.task_for_thread(old.id) is None
    qtbot.waitUntil(lambda: store.task(task.id).status == "needs_review", timeout=3000)  # new thread's own turn


def test_continue_waits_for_running_turn(env, qtbot):
    ws, store, sessions, scripts, *_ = env
    scripts["claude"] = ["WAIT"] + REPLY
    ch = new_chat(store)
    ws.post(ch.id, "@claude fix", "@claude почини")
    [old] = store.threads(ch.id)
    qtbot.waitUntil(lambda: ws.controller(old.id).busy, timeout=3000)
    ws.continue_thread(old.id)
    assert sessions[0].sent == ["fix"]  # the handoff waits for the running turn
    sessions[0].script = REPLY
    sessions[0].answer_permission("x", "once")  # releases WAIT
    qtbot.waitUntil(lambda: len(store.threads(ch.id)) == 2, timeout=3000)
    assert sessions[0].sent == ["fix", HANDOFF_PROMPT]


@pytest.mark.parametrize("how", ["failed", "stopped"])
def test_handoff_failure_moves_nothing(env, qtbot, how):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    old = _idle_thread(ws, store, qtbot, ch)
    [task] = store.tasks()
    notes_before = len(env[4])
    if how == "failed":
        sessions[0].script = [lambda c, t: AgentFailed(c, "boom"), lambda c, t: TurnDone(c, 1, 1, 0.0)]
    else:
        sessions[0].script = ["WAIT", lambda c, t: Notice(c, "Stopped."), lambda c, t: TurnDone(c, 1, 1, 0.0)]
    ws.continue_thread(old.id)
    if how == "stopped":
        qtbot.waitUntil(lambda: ws.controller(old.id).busy, timeout=3000)
        ws.controller(old.id)._stop()
    reason = "boom" if how == "failed" else "Stopped"
    qtbot.waitUntil(lambda: f"Handoff note failed: {reason}. Nothing was moved."
                    in [m.text_en for m in store.messages(old.id)], timeout=3000)
    qtbot.wait(100)
    assert len(store.threads(ch.id)) == 1 and store.thread(old.id).continued_in is None
    assert store.task(task.id).thread_id == old.id and store.task(task.id).status == "needs_review"
    assert len(env[4]) == notes_before  # no "Ready for review" for the handoff turn
    assert ws.controller(old.id).composer.isEnabled()


def test_new_thread_keeps_model_and_effort(env, qtbot):
    ws, store, sessions, *_ = env
    ch = new_chat(store)
    ws.post(ch.id, "@claude fix", "@claude почини", choice=Choice("opus", "high"))
    [old] = store.threads(ch.id)
    qtbot.waitUntil(lambda: task_status(store, old.id) == "needs_review", timeout=3000)
    ws.continue_thread(old.id)
    qtbot.waitUntil(lambda: len(store.threads(ch.id)) == 2, timeout=3000)
    new = store.threads(ch.id)[1]
    assert (new.model, new.effort) == ("opus", "high")


# ------------------------------------------------------------ slash commands

def test_commands_cached_per_project(env, qtbot):
    from agent_panel.agents.events import CommandsAvailable

    ws, store, sessions, *_ = env
    a, b = new_chat(store, "a"), new_chat(store, "b")
    ws.post(a.id, "@claude fix", "@claude почини")
    [t] = store.threads(a.id)
    qtbot.waitUntil(lambda: bool(sessions), timeout=3000)
    sessions[0].event.emit(CommandsAvailable(t.id, (("review", "Review a PR"),)))
    qtbot.waitUntil(lambda: store.commands(a.project_id) == [("review", "Review a PR")], timeout=3000)
    assert store.commands(b.project_id) == []
    assert ws.controller(t.id).composer.completion_items() == []  # no '/' typed yet
    ws.controller(t.id).composer.edit.setPlainText("/r")
    cursor = ws.controller(t.id).composer.edit.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    ws.controller(t.id).composer.edit.setTextCursor(cursor)
    assert ws.controller(t.id).composer.completion_items() == ["/review — Review a PR"]
    ws.post(b.id, "@agy fix", "@agy почини")
    [tb] = store.threads(b.id)
    agy = ws.controller(tb.id).composer
    agy.edit.setPlainText("/r")
    cursor = agy.edit.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    agy.edit.setTextCursor(cursor)
    assert agy.completion_prefix() == ""  # Antigravity threads offer no commands


# ------------------------------------------------------------ Move to chat…

def test_move_updates_feeds_both_chats(env, qtbot):
    ws, store, *_ = env
    a = new_chat(store)
    b = store.add_chat(a.project_id, "Phase 1")
    ws.post(a.id, "@claude fix", "@claude почини")
    [t] = store.threads(a.id)
    qtbot.waitUntil(lambda: task_status(store, t.id) == "needs_review", timeout=3000)
    badges, activity = [], []
    ws.thread_status.connect(lambda tid, cid, st: badges.append((tid, cid, st)))
    ws.activity_changed.connect(lambda: activity.append(1))
    ws.move_thread(t.id, b.id)
    assert store.threads(a.id) == [] and [x.id for x in store.threads(b.id)] == [t.id]
    assert store.task_for_thread(t.id).chat_id == b.id
    assert [(f.kind, f.text_en) for f in store.feed(a.id)] == [("status", f"→ #{t.id} moved to Phase 1")]
    kinds = [(f.kind, f.thread_id) for f in store.feed(b.id)]
    assert kinds[:2] == [("order", t.id), ("summary", t.id)]
    assert (store.feed(b.id)[-1].kind, store.feed(b.id)[-1].text_en) == ("status", f"← #{t.id} moved from General")
    assert badges == [(t.id, b.id, "new")] and activity  # the unread reply's badge moves along
    assert ws.controller(t.id).chat.id == b.id


def test_move_running_thread_keeps_working(env, qtbot):
    ws, store, sessions, scripts, notes, delay = env
    a = new_chat(store)
    b = store.add_chat(a.project_id, "Phase 1")
    delay["value"] = 0.4
    ws.post(a.id, "@claude fix", "@claude почини")
    [t] = store.threads(a.id)
    qtbot.waitUntil(lambda: ws.controller(t.id).busy, timeout=3000)
    badges = []
    ws.thread_status.connect(lambda tid, cid, st: badges.append((tid, cid, st)))
    ws.move_thread(t.id, b.id)
    assert ws.controller(t.id).busy  # the turn goes on
    qtbot.waitUntil(lambda: task_status(store, t.id) == "needs_review", timeout=3000)
    assert len(sessions) == 1 and not sessions[0].closed
    assert store.task_for_thread(t.id).chat_id == b.id
    assert [f.kind for f in store.feed(b.id) if f.kind == "summary"] == ["summary"]
    assert [f.kind for f in store.feed(a.id)] == ["status"]
    assert all(cid == b.id for _tid, cid, _st in badges)
    assert (f"Ready for review — #{t.id} почини", t.id) in notes


def test_move_to_same_chat_does_nothing(env):
    ws, store, *_ = env
    a = new_chat(store)
    t = store.add_thread(a.id, "t", "claude")
    ws.move_thread(t.id, a.id)
    assert store.feed(a.id) == []
