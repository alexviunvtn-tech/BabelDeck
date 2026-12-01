import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QPushButton

from agent_panel.agents.events import AgentFailed, AgentText, Notice, PermissionAsked, SessionStarted, TurnDone
from agent_panel.agents.models import Choice
from agent_panel.app import ThreadController
from agent_panel.store import Store
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.permission_card import PermissionCard
from agent_panel.ui.theme import load_theme
from conftest import FakeTranslator
from fakes import REPLY, FakeSession


@pytest.fixture
def env(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    worker = TranslationWorker(FakeTranslator())
    worker.start()
    made = []

    def make(script=REPLY, delay=0.0, agent="claude", preview="0"):
        store.set_setting("preview", preview)
        ch = store.add_project(f"ch{len(made)}", Path("."))
        chat = store.add_chat(ch.id, "General")
        thread = store.add_thread(chat.id, "chat 1", agent)
        sessions = []

        def factory(thread_id, cwd, sid):
            s = FakeSession(thread_id, cwd, sid, script, delay)
            sessions.append(s)
            return s

        ctrl = ThreadController(thread, chat, ch, store, worker, factory, load_theme("default"))
        qtbot.addWidget(ctrl.widget)
        statuses = []
        ctrl.status_changed.connect(lambda cid, st: statuses.append(st))
        made.append(ctrl)
        return ctrl, sessions, statuses

    yield store, make
    for c in made:
        c.close()
    worker.shutdown()


def turn_done(store, ctrl):
    return any(m.role == "agent" and m.tokens_out for m in store.messages(ctrl.thread.id))


def test_two_chats_run_in_parallel(qtbot, env):
    store, make = env
    a, _, _ = make(delay=0.3)
    b, _, _ = make(delay=0.3)
    t0 = time.perf_counter()
    a.composer.send_requested.emit("hi a", "hi a", [])
    b.composer.send_requested.emit("hi b", "hi b", [])
    qtbot.waitUntil(lambda: turn_done(store, a) and turn_done(store, b), timeout=3000)
    assert time.perf_counter() - t0 < 0.55  # one after another would take 0.6 s


def test_reply_translated_and_tokens_saved(qtbot, env):
    store, make = env
    c, sessions, statuses = make()
    c.set_active(True)
    c.composer.send_requested.emit("fix it", "почини", [])
    qtbot.waitUntil(lambda: any(m.role == "agent" and m.text_ru for m in store.messages(c.thread.id)), timeout=3000)
    qtbot.waitUntil(lambda: turn_done(store, c), timeout=3000)
    user, agent = store.messages(c.thread.id)
    assert (user.role, user.text_ru, user.text_en) == ("user", "почини", "fix it")
    assert (agent.text_en, agent.text_ru, agent.tokens_in, agent.tokens_out) == ("done: fix it", "[ru]done: fix it",
                                                                                1000, 50)
    assert sessions[0].sent == ["fix it"]
    assert statuses[0] == "working" and statuses[-1] == "idle"


def test_inactive_chat_turns_new(qtbot, env):
    store, make = env
    c, _, statuses = make()
    c.composer.send_requested.emit("x", "x", [])
    qtbot.waitUntil(lambda: turn_done(store, c), timeout=3000)
    qtbot.waitUntil(lambda: statuses[-1] == "new", timeout=3000)
    c.set_active(True)
    assert statuses[-1] == "idle"


def test_composer_translation_round_trip(qtbot, env):
    store, make = env
    c, sessions, _ = make(preview="1")
    c.composer.edit.setPlainText("почини колесо")
    c.composer.send_button.click()
    qtbot.waitUntil(lambda: c.composer.mode == "review_en", timeout=3000)
    assert c.composer.edit.toPlainText() == "[en]почини колесо"
    c.composer.send_button.click()
    qtbot.waitUntil(lambda: bool(sessions and sessions[0].sent), timeout=3000)
    assert sessions[0].sent == ["[en]почини колесо"]


def test_permission_in_background_chat_sets_badge(qtbot, env):
    store, make = env
    script = [lambda c, t: PermissionAsked(c, "r1", "Bash", "git status"), "WAIT",
              lambda c, t: TurnDone(c, None, None, None)]
    c, sessions, statuses = make(script=script)
    c.composer.send_requested.emit("x", "x", [])
    qtbot.waitUntil(lambda: "needs_permission" in statuses, timeout=3000)
    [card] = c.widget.findChildren(PermissionCard)
    assert card.findChild(QPushButton, "AllowOnceButton").isEnabled()  # waits for Master
    card.findChild(QPushButton, "AllowChatButton").click()
    assert sessions[0].answers == [("r1", "chat")]
    qtbot.waitUntil(lambda: statuses[-1] == "new", timeout=3000)


def test_unanswered_card_locked_when_turn_ends(qtbot, env):
    store, make = env
    script = [lambda c, t: PermissionAsked(c, "r1", "Bash", "rm x"), "WAIT",
              lambda c, t: TurnDone(c, None, None, None)]
    c, sessions, statuses = make(script=script)
    c.composer.send_requested.emit("x", "x", [])
    qtbot.waitUntil(lambda: "needs_permission" in statuses, timeout=3000)
    c.composer.stop_requested.emit()
    assert sessions[0].stopped
    qtbot.waitUntil(lambda: statuses[-1] in ("idle", "new"), timeout=3000)
    [card] = c.widget.findChildren(PermissionCard)
    assert not card.findChild(QPushButton, "DenyButton").isEnabled()


def test_session_id_saved_on_start(qtbot, env):
    store, make = env
    script = [lambda c, t: SessionStarted(c, "early-id"), "WAIT", lambda c, t: TurnDone(c, None, None, None)]
    c, sessions, _ = make(script=script)
    c.composer.send_requested.emit("x", "x", [])
    qtbot.waitUntil(lambda: store.thread(c.thread.id).agent_session_id == "early-id", timeout=3000)
    assert not any(m.tokens_out for m in store.messages(c.thread.id))  # turn still running
    sessions[0].stop_turn()


def test_session_resumes_with_saved_id(qtbot, env):
    store, make = env
    c, sessions, _ = make()
    store.set_session_id(c.thread.id, "saved")
    c.composer.send_requested.emit("x", "x", [])
    qtbot.waitUntil(lambda: bool(sessions), timeout=3000)
    assert sessions[0].session_id == "saved"


def test_failed_agent_does_not_affect_other_chat(qtbot, env):
    store, make = env
    bad, _, bad_status = make(script=[lambda c, t: AgentFailed(c, "claude not found")])
    good, _, _ = make()
    bad.composer.send_requested.emit("x", "x", [])
    good.composer.send_requested.emit("y", "y", [])
    qtbot.waitUntil(lambda: turn_done(store, good), timeout=3000)
    qtbot.waitUntil(lambda: any(m.role == "error" for m in store.messages(bad.thread.id)), timeout=3000)
    assert store.messages(bad.thread.id)[-1].text_en == "claude not found"
    assert bad_status[-1] in ("idle", "new")


def test_message_while_busy_is_queued(qtbot, env):
    store, make = env
    c, sessions, _ = make(delay=0.1)
    c.composer.send_requested.emit("one", "one", [])
    c.composer.send_requested.emit("two", "two", [])
    qtbot.waitUntil(lambda: sum(1 for m in store.messages(c.thread.id) if m.tokens_out) == 2, timeout=3000)
    roles = [(m.role, m.text_en) for m in store.messages(c.thread.id)]
    assert roles == [("user", "one"), ("user", "two"), ("agent", "done: one"), ("agent", "done: two")]


def test_history_shown_on_open(qtbot, env):
    store, make = env
    c, _, _ = make()
    c.composer.send_requested.emit("x", "x", [])
    qtbot.waitUntil(lambda: turn_done(store, c), timeout=3000)
    reopened = ThreadController(c.thread, c.chat, c.project, store, c._worker, lambda *a: None, load_theme("default"))
    qtbot.addWidget(reopened.widget)
    assert len(reopened.view.message_ids()) == 2


def test_missing_agy_binary_leaves_thread_idle(qtbot, env):
    from agent_panel.agents.agy import AgySession
    store, make = env
    c, _, statuses = make()
    c._factory = lambda thread_id, cwd, sid: AgySession(thread_id, cwd, sid, command=[r"Z:\nope\agy.exe"])
    c.set_active(True)
    c.composer.send_requested.emit("x", "x", [])
    qtbot.waitUntil(lambda: any(m.role == "error" for m in store.messages(c.thread.id)), timeout=5000)
    qtbot.wait(100)
    assert statuses[-1] == "idle" and not c.composer.stop_button.isEnabled()


def test_session_factory_follows_settings(tmp_path):
    from agent_panel.agents.agy import AgySession
    from agent_panel.agents.claude import ClaudeSession
    from agent_panel.app import session_factory
    store = Store(tmp_path / "p.db")
    chat = store.add_chat(store.add_project("c", Path(".")).id, "General")
    claude = store.add_thread(chat.id, "c", "claude")
    agy = store.add_thread(chat.id, "a", "agy")
    assert session_factory(claude, store)(1, Path("."), None)._user_settings is True
    store.set_setting("claude_user_settings", "0")
    assert session_factory(claude, store)(1, Path("."), None)._user_settings is False
    assert isinstance(session_factory(agy, store)(2, Path("."), None), AgySession)


def test_failed_turn_tokens_do_not_land_on_old_reply(qtbot, env):
    store, make = env
    # turn 1: a reply, then the process dies (no TurnDone); turn 2: no text, only TurnDone with tokens
    c, _, _ = make(script=[lambda ch, t: AgentText(ch, "first reply") if t == "one" else TurnDone(ch, 999, 999, None),
                           lambda ch, t: AgentFailed(ch, "crashed") if t == "one" else Notice(ch, "ok")])
    c.composer.send_requested.emit("one", "one", [])
    qtbot.waitUntil(lambda: any(m.role == "error" for m in store.messages(c.thread.id)), timeout=3000)
    c.composer.send_requested.emit("two", "two", [])
    qtbot.waitUntil(lambda: any(m.role == "notice" for m in store.messages(c.thread.id)), timeout=3000)
    [reply] = [m for m in store.messages(c.thread.id) if m.role == "agent"]
    assert (reply.tokens_in, reply.tokens_out) == (None, None)


def test_resume_failure_suggests_new_thread(qtbot, env):
    store, make = env
    c, _, _ = make(script=[lambda ch, t: AgentFailed(ch, "No conversation found with session ID: old")])
    store.set_session_id(c.thread.id, "old")
    c.composer.send_requested.emit("x", "x", [])
    qtbot.waitUntil(lambda: any(m.role == "notice" for m in store.messages(c.thread.id)), timeout=3000)
    notice = [m for m in store.messages(c.thread.id) if m.role == "notice"][-1]
    assert "New thread" in notice.text_en


def test_plain_failure_without_resume_has_no_hint(qtbot, env):
    store, make = env
    c, _, _ = make(script=[lambda ch, t: AgentFailed(ch, "boom")])
    c.composer.send_requested.emit("x", "x", [])
    qtbot.waitUntil(lambda: any(m.role == "error" for m in store.messages(c.thread.id)), timeout=3000)
    qtbot.wait(50)
    assert not any(m.role == "notice" for m in store.messages(c.thread.id))


# ---------------------------------------------------------------- model and effort

def test_set_choice_saves_and_notifies(qtbot, env):
    store, make = env
    c, sessions, _ = make()
    c.set_choice(Choice("opus", "high"))  # before the first message: the session starts with it
    thread = store.thread(c.thread.id)
    assert (thread.model, thread.effort) == ("opus", "high")
    assert store.messages(c.thread.id)[-1].text_en == "Model: opus · Effort: high — from your next message."
    c.composer.send_requested.emit("hi", "hi", [])
    qtbot.waitUntil(lambda: turn_done(store, c), timeout=3000)
    assert sessions[0].choice == Choice("opus", "high")
    c.set_choice(Choice(None, "low"))  # a live session gets it too
    assert sessions[0].choice == Choice(None, "low")
    assert store.messages(c.thread.id)[-1].text_en == "Model: Default · Effort: low — from your next message."


def test_reply_signed_with_turn_choice(qtbot, env):
    store, make = env
    c, sessions, _ = make()
    c.set_choice(Choice("sonnet", "low"))
    c.composer.send_requested.emit("hi", "hi", [])
    qtbot.waitUntil(lambda: turn_done(store, c), timeout=3000)
    [reply] = [m for m in store.messages(c.thread.id) if m.role == "agent"]
    assert (reply.model, reply.effort) == ("sonnet", "low")  # FakeSession does not stamp: turn_choice is used


def test_reply_signed_with_stamped_choice(qtbot, env):
    store, make = env
    c, _, _ = make(script=[lambda ch, t: AgentText(ch, "r", Choice("opus", None)), lambda ch, t: TurnDone(ch, 1, 1, None)])
    c.composer.send_requested.emit("hi", "hi", [])
    qtbot.waitUntil(lambda: turn_done(store, c), timeout=3000)
    [reply] = [m for m in store.messages(c.thread.id) if m.role == "agent"]
    assert (reply.model, reply.effort) == ("opus", None)


# ------------------------------------------------------------ imported threads

def _imported(store, agent="claude", messages=None, sid="old-sid"):
    from agent_panel.importers import ImportedMessage as M
    p = store.add_project("imp", Path("."))
    chat = store.add_chat(p.id, "Imported")
    if messages is None:
        messages = [M("user", "почини подвеску", "2026-11-20T10:00:00Z"), M("agent", "Fixed the wheel.", "2026-11-20T10:01:00Z")]
    t = store.add_imported_thread(chat.id, "old", agent, sid, messages, None)
    return t, chat, p


def _ctrl(qtbot, store, worker, t, chat, p, sessions, brief=None):
    def factory(thread_id, cwd, sid):
        s = FakeSession(thread_id, cwd, sid, REPLY)
        sessions.append(s)
        return s
    ctrl = ThreadController(t, chat, p, store, worker, factory, load_theme("default"),
                            brief=brief, chat_brief=brief)
    qtbot.addWidget(ctrl.widget)
    return ctrl


@pytest.fixture
def raw(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    store.set_setting("preview", "0")
    worker = TranslationWorker(FakeTranslator())
    worker.start()
    made = []
    yield store, worker, made
    for c in made:
        c.close()
    worker.shutdown()


def test_translate_fills_other_language_once(qtbot, raw):
    store, worker, made = raw
    t, chat, p = _imported(store)
    ctrl = _ctrl(qtbot, store, worker, t, chat, p, [])
    made.append(ctrl)
    user, agent = store.messages(t.id)
    submitted = []
    real = worker.submit
    worker.submit = lambda *a: (submitted.append(a), real(*a))
    ctrl.translate_message(agent.id)
    ctrl.translate_message(agent.id)  # a second click while it runs: no second job
    ctrl.translate_message(user.id)
    qtbot.waitUntil(lambda: bool(store.message(agent.id).text_ru and store.message(user.id).text_en), timeout=3000)
    assert [(a[2], a[3]) for a in submitted] == [("en", "ru"), ("ru", "en")]
    a, u = store.message(agent.id), store.message(user.id)
    assert (a.text_ru, a.text_en) == ("[ru]Fixed the wheel.", "Fixed the wheel.")
    assert (u.text_ru, u.text_en) == ("почини подвеску", "[en]почини подвеску")
    ctrl.translate_message(agent.id)  # done already: nothing more
    assert len(submitted) == 2
    assert ctrl.view.bubble(agent.id).text.text() == "[ru]Fixed the wheel."
    assert ctrl.view.bubble(agent.id).findChild(QPushButton, "TranslateButton").isHidden()


def test_no_brief_on_first_message_of_imported_thread(qtbot, raw):
    from agent_panel.importers import ImportedMessage as M
    store, worker, made = raw
    for i, messages in enumerate((None, [M("agent", "Hello", "")], [])):  # with history, without user messages, agy without history
        t, chat, p = _imported(store, messages=messages, sid=f"imp-{i}")
        sessions = []
        ctrl = _ctrl(qtbot, store, worker, t, chat, p, sessions, brief=lambda: ("PROJECT BRIEF", True))
        made.append(ctrl)
        ctrl.composer.send_requested.emit("go on", "продолжай", [])
        qtbot.waitUntil(lambda: len(sessions) == 1 and bool(sessions[0].sent), timeout=3000)
        assert sessions[0].sent == ["go on"]


def test_resume_uses_imported_session_id(qtbot, raw):
    store, worker, made = raw
    t, chat, p = _imported(store, agent="agy")
    sessions = []
    ctrl = _ctrl(qtbot, store, worker, t, chat, p, sessions)
    made.append(ctrl)
    ctrl.composer.send_requested.emit("what did I ask?", "что я просил?", [])
    qtbot.waitUntil(lambda: bool(sessions), timeout=3000)
    assert sessions[0].session_id == "old-sid"
