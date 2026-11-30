import threading
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QPushButton

from agent_panel.agents.base import AgentSession
from agent_panel.agents.events import AgentFailed, AgentText, Notice, PermissionAsked, SessionStarted, TurnDone
from agent_panel.app import ChatController
from agent_panel.store import Store
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.permission_card import PermissionCard
from agent_panel.ui.theme import load_theme
from conftest import FakeTranslator


class FakeSession(AgentSession):
    """Runs a script of events per turn in a thread. 'WAIT' in a script blocks until answer_permission/stop."""

    def __init__(self, chat_id, cwd, session_id, script, delay=0.0):
        super().__init__(chat_id, cwd, session_id)
        self.script, self.delay = script, delay
        self.sent, self.answers, self.stopped = [], [], False
        self._release = threading.Event()
        self._queue = []
        self._lock = threading.Lock()

    def send(self, text_en):
        with self._lock:
            self.sent.append(text_en)
            self._queue.append(text_en)
            if self._busy:
                return
            self._busy = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            with self._lock:
                if not self._queue:
                    self._busy = False
                    return
                text = self._queue.pop(0)
            time.sleep(self.delay)
            for make in self.script:
                if make == "WAIT":
                    self._release.wait(5)
                    self._release.clear()
                    continue
                e = make(self.chat_id, text)
                if isinstance(e, TurnDone):
                    with self._lock:
                        self._busy = bool(self._queue)
                self.event.emit(e)

    def answer_permission(self, request_id, decision):
        self.answers.append((request_id, decision))
        self._release.set()

    def stop_turn(self):
        self.stopped = True
        self._release.set()

    def close(self):
        self._release.set()


REPLY = [lambda c, t: SessionStarted(c, f"sid-{c}"), lambda c, t: AgentText(c, f"done: {t}"),
         lambda c, t: TurnDone(c, 1000, 50, 0.01)]


@pytest.fixture
def env(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    worker = TranslationWorker(FakeTranslator())
    worker.start()
    made = []

    def make(script=REPLY, delay=0.0, agent="claude", preview="0"):
        store.set_setting("preview", preview)
        ch = store.add_channel(f"ch{len(made)}", Path("."))
        chat = store.add_chat(ch.id, "chat 1", agent)
        sessions = []

        def factory(chat_id, cwd, sid):
            s = FakeSession(chat_id, cwd, sid, script, delay)
            sessions.append(s)
            return s

        ctrl = ChatController(chat, ch, store, worker, factory, load_theme("default"))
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
    return any(m.role == "agent" and m.tokens_out for m in store.messages(ctrl.chat.id))


def test_two_chats_run_in_parallel(qtbot, env):
    store, make = env
    a, _, _ = make(delay=0.3)
    b, _, _ = make(delay=0.3)
    t0 = time.perf_counter()
    a.composer.send_requested.emit("hi a", "hi a")
    b.composer.send_requested.emit("hi b", "hi b")
    qtbot.waitUntil(lambda: turn_done(store, a) and turn_done(store, b), timeout=3000)
    assert time.perf_counter() - t0 < 0.55  # one after another would take 0.6 s


def test_reply_translated_and_tokens_saved(qtbot, env):
    store, make = env
    c, sessions, statuses = make()
    c.set_active(True)
    c.composer.send_requested.emit("fix it", "почини")
    qtbot.waitUntil(lambda: any(m.role == "agent" and m.text_ru for m in store.messages(c.chat.id)), timeout=3000)
    qtbot.waitUntil(lambda: turn_done(store, c), timeout=3000)
    user, agent = store.messages(c.chat.id)
    assert (user.role, user.text_ru, user.text_en) == ("user", "почини", "fix it")
    assert (agent.text_en, agent.text_ru, agent.tokens_in, agent.tokens_out) == ("done: fix it", "[ru]done: fix it",
                                                                                1000, 50)
    assert sessions[0].sent == ["fix it"]
    assert statuses[0] == "working" and statuses[-1] == "idle"


def test_inactive_chat_turns_new(qtbot, env):
    store, make = env
    c, _, statuses = make()
    c.composer.send_requested.emit("x", "x")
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
    c.composer.send_requested.emit("x", "x")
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
    c.composer.send_requested.emit("x", "x")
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
    c.composer.send_requested.emit("x", "x")
    qtbot.waitUntil(lambda: store.chats(c.channel.id)[0].agent_session_id == "early-id", timeout=3000)
    assert not any(m.tokens_out for m in store.messages(c.chat.id))  # turn still running
    sessions[0].stop_turn()


def test_session_resumes_with_saved_id(qtbot, env):
    store, make = env
    c, sessions, _ = make()
    store.set_session_id(c.chat.id, "saved")
    c.composer.send_requested.emit("x", "x")
    qtbot.waitUntil(lambda: bool(sessions), timeout=3000)
    assert sessions[0].session_id == "saved"


def test_failed_agent_does_not_affect_other_chat(qtbot, env):
    store, make = env
    bad, _, bad_status = make(script=[lambda c, t: AgentFailed(c, "claude not found")])
    good, _, _ = make()
    bad.composer.send_requested.emit("x", "x")
    good.composer.send_requested.emit("y", "y")
    qtbot.waitUntil(lambda: turn_done(store, good), timeout=3000)
    qtbot.waitUntil(lambda: any(m.role == "error" for m in store.messages(bad.chat.id)), timeout=3000)
    assert store.messages(bad.chat.id)[-1].text_en == "claude not found"
    assert bad_status[-1] in ("idle", "new")


def test_message_while_busy_is_queued(qtbot, env):
    store, make = env
    c, sessions, _ = make(delay=0.1)
    c.composer.send_requested.emit("one", "one")
    c.composer.send_requested.emit("two", "two")
    qtbot.waitUntil(lambda: sum(1 for m in store.messages(c.chat.id) if m.tokens_out) == 2, timeout=3000)
    roles = [(m.role, m.text_en) for m in store.messages(c.chat.id)]
    assert roles == [("user", "one"), ("user", "two"), ("agent", "done: one"), ("agent", "done: two")]


def test_history_shown_on_open(qtbot, env):
    store, make = env
    c, _, _ = make()
    c.composer.send_requested.emit("x", "x")
    qtbot.waitUntil(lambda: turn_done(store, c), timeout=3000)
    reopened = ChatController(c.chat, c.channel, store, c._worker, lambda *a: None, load_theme("default"))
    qtbot.addWidget(reopened.widget)
    assert len(reopened.view.message_ids()) == 2


def test_missing_agy_binary_leaves_chat_idle(qtbot, env):
    from agent_panel.agents.agy import AgySession
    store, make = env
    c, _, statuses = make()
    c._factory = lambda chat_id, cwd, sid: AgySession(chat_id, cwd, sid, command=[r"Z:\nope\agy.exe"])
    c.set_active(True)
    c.composer.send_requested.emit("x", "x")
    qtbot.waitUntil(lambda: any(m.role == "error" for m in store.messages(c.chat.id)), timeout=5000)
    qtbot.wait(100)
    assert statuses[-1] == "idle" and not c.composer.stop_button.isEnabled()


def test_session_factory_follows_settings(tmp_path):
    from agent_panel.agents.agy import AgySession
    from agent_panel.agents.claude import ClaudeSession
    from agent_panel.app import session_factory
    store = Store(tmp_path / "p.db")
    ch = store.add_channel("c", Path("."))
    claude = store.add_chat(ch.id, "c", "claude")
    agy = store.add_chat(ch.id, "a", "agy")
    assert session_factory(claude, store)(1, Path("."), None)._user_settings is True
    store.set_setting("claude_user_settings", "0")
    assert session_factory(claude, store)(1, Path("."), None)._user_settings is False
    assert isinstance(session_factory(agy, store)(2, Path("."), None), AgySession)


def test_failed_turn_tokens_do_not_land_on_old_reply(qtbot, env):
    store, make = env
    # turn 1: a reply, then the process dies (no TurnDone); turn 2: no text, only TurnDone with tokens
    c, _, _ = make(script=[lambda ch, t: AgentText(ch, "first reply") if t == "one" else TurnDone(ch, 999, 999, None),
                           lambda ch, t: AgentFailed(ch, "crashed") if t == "one" else Notice(ch, "ok")])
    c.composer.send_requested.emit("one", "one")
    qtbot.waitUntil(lambda: any(m.role == "error" for m in store.messages(c.chat.id)), timeout=3000)
    c.composer.send_requested.emit("two", "two")
    qtbot.waitUntil(lambda: any(m.role == "notice" for m in store.messages(c.chat.id)), timeout=3000)
    [reply] = [m for m in store.messages(c.chat.id) if m.role == "agent"]
    assert (reply.tokens_in, reply.tokens_out) == (None, None)


def test_resume_failure_suggests_new_chat(qtbot, env):
    store, make = env
    c, _, _ = make(script=[lambda ch, t: AgentFailed(ch, "No conversation found with session ID: old")])
    store.set_session_id(c.chat.id, "old")
    c.composer.send_requested.emit("x", "x")
    qtbot.waitUntil(lambda: any(m.role == "notice" for m in store.messages(c.chat.id)), timeout=3000)
    notice = [m for m in store.messages(c.chat.id) if m.role == "notice"][-1]
    assert "New chat" in notice.text_en


def test_plain_failure_without_resume_has_no_hint(qtbot, env):
    store, make = env
    c, _, _ = make(script=[lambda ch, t: AgentFailed(ch, "boom")])
    c.composer.send_requested.emit("x", "x")
    qtbot.waitUntil(lambda: any(m.role == "error" for m in store.messages(c.chat.id)), timeout=3000)
    qtbot.wait(50)
    assert not any(m.role == "notice" for m in store.messages(c.chat.id))
