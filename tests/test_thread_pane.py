from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QPushButton

from agent_panel.agents.events import TurnDone
from agent_panel.store import Store
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.theme import load_theme
from agent_panel.ui.thread_pane import ThreadPane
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
    script = {"value": REPLY}

    def session_factory(chat, _store):
        def make(chat_id, cwd, sid):
            s = FakeSession(chat_id, cwd, sid, script["value"])
            sessions.append(s)
            return s
        return make

    ws = Workspace(store, worker, load_theme("default"), session_factory=session_factory)
    ch = store.add_channel("game", Path("."))

    def pane(chat_id):
        p = ThreadPane(ws.controller(chat_id), store, ws, load_theme("default"))
        qtbot.addWidget(p)
        return p

    yield store, ws, ch, pane, sessions, script
    ws.shutdown()
    worker.shutdown()


def btn(pane, name):
    return pane.findChild(QPushButton, name)


def test_header_shows_thread(env):
    store, ws, ch, pane, sessions, script = env
    script["value"] = ["WAIT"]
    ws.post(ch.id, "@agy fix", "@agy почини")
    [chat] = store.chats(ch.id)
    p = pane(chat.id)
    assert p.objectName() == "ThreadPane"
    assert p.findChild(QLabel, "ThreadTitle").text() == f"#{chat.id} почини"
    assert p.findChild(QLabel, "ThreadStatus").text() == "working"
    assert p.chat_id == chat.id
    assert ws.controller(chat.id).widget.parent() is not None
    sessions[0].close()


def test_done_return_enabled_only_in_review(env, qtbot):
    store, ws, ch, pane, *_ = env
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.chats(ch.id)
    p = pane(chat.id)
    qtbot.waitUntil(lambda: store.task_for_chat(chat.id).status == "needs_review", timeout=3000)
    qtbot.waitUntil(lambda: btn(p, "DoneButton").isEnabled(), timeout=3000)
    assert btn(p, "ReturnButton").isEnabled()
    assert p.findChild(QLabel, "ThreadStatus").text() == "needs review"
    btn(p, "DoneButton").click()
    assert store.task_for_chat(chat.id).status == "done"
    assert not btn(p, "DoneButton").isEnabled() and not btn(p, "ReturnButton").isEnabled()


def test_return_asks_comment_and_calls_workspace(env, qtbot):
    store, ws, ch, pane, sessions, _ = env
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.chats(ch.id)
    p = pane(chat.id)
    qtbot.waitUntil(lambda: btn(p, "ReturnButton").isEnabled(), timeout=3000)
    p.ask_comment = lambda: None  # Cancel: nothing happens
    btn(p, "ReturnButton").click()
    assert store.task_for_chat(chat.id).status == "needs_review"
    p.ask_comment = lambda: "переделай ось"
    btn(p, "ReturnButton").click()
    qtbot.waitUntil(lambda: sessions[0].sent[-1] == "[en]переделай ось", timeout=3000)
    assert any(f.kind == "status" and f.text_ru.startswith("↩ Returned") for f in store.feed(ch.id))


def test_split_and_close_buttons(env, qtbot):
    store, ws, ch, pane, sessions, script = env
    script["value"] = [lambda c, t: TurnDone(c, None, None, None)]
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.chats(ch.id)
    p = pane(chat.id)
    with qtbot.waitSignal(p.split_requested, timeout=1000) as sig:
        btn(p, "SplitButton").click()
    assert sig.args == [chat.id]
    with qtbot.waitSignal(p.close_requested, timeout=1000) as sig:
        btn(p, "ClosePaneButton").click()
    assert sig.args == [chat.id]


def test_return_with_missing_ref_shows_hint(env, qtbot):
    store, ws, ch, pane, sessions, _ = env
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.chats(ch.id)
    p = pane(chat.id)
    qtbot.waitUntil(lambda: btn(p, "ReturnButton").isEnabled(), timeout=3000)
    p.ask_comment = lambda: "как в #999"
    btn(p, "ReturnButton").click()
    hint = ws.controller(chat.id).composer.hint_label
    assert hint.text() == "Thread #999 not found" and not hint.isHidden()
    assert store.task_for_chat(chat.id).status == "needs_review"
