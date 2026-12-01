from pathlib import Path

import pytest
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton

from agent_panel.agents.events import TurnDone
from agent_panel.agents.models import AgyModel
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
        def make(thread_id, cwd, sid):
            s = FakeSession(thread_id, cwd, sid, script["value"])
            sessions.append(s)
            return s
        return make

    ws = Workspace(store, worker, load_theme("default"), session_factory=session_factory)
    ch = store.add_chat(store.add_project("game", Path(".")).id, 'General')

    def pane(thread_id):
        p = ThreadPane(ws.controller(thread_id), store, ws, load_theme("default"))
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
    [chat] = store.threads(ch.id)
    p = pane(chat.id)
    assert p.objectName() == "ThreadPane"
    assert p.findChild(QLabel, "ThreadTitle").text() == f"#{chat.id} почини"
    assert p.findChild(QLabel, "ThreadStatus").text() == "working"
    assert p.thread_id == chat.id
    assert ws.controller(chat.id).widget.parent() is not None
    sessions[0].close()


def test_done_return_enabled_only_in_review(env, qtbot):
    store, ws, ch, pane, *_ = env
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.threads(ch.id)
    p = pane(chat.id)
    qtbot.waitUntil(lambda: store.task_for_thread(chat.id).status == "needs_review", timeout=3000)
    qtbot.waitUntil(lambda: btn(p, "DoneButton").isEnabled(), timeout=3000)
    assert btn(p, "ReturnButton").isEnabled()
    assert p.findChild(QLabel, "ThreadStatus").text() == "needs review"
    btn(p, "DoneButton").click()
    assert store.task_for_thread(chat.id).status == "done"
    assert not btn(p, "DoneButton").isEnabled() and not btn(p, "ReturnButton").isEnabled()


def test_return_asks_comment_and_calls_workspace(env, qtbot):
    store, ws, ch, pane, sessions, _ = env
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.threads(ch.id)
    p = pane(chat.id)
    qtbot.waitUntil(lambda: btn(p, "ReturnButton").isEnabled(), timeout=3000)
    p.ask_comment = lambda: None  # Cancel: nothing happens
    btn(p, "ReturnButton").click()
    assert store.task_for_thread(chat.id).status == "needs_review"
    p.ask_comment = lambda: "переделай ось"
    btn(p, "ReturnButton").click()
    qtbot.waitUntil(lambda: sessions[0].sent[-1] == "[en]переделай ось", timeout=3000)
    assert any(f.kind == "status" and f.text_ru.startswith("↩ Returned") for f in store.feed(ch.id))


def test_split_and_close_buttons(env, qtbot):
    store, ws, ch, pane, sessions, script = env
    script["value"] = [lambda c, t: TurnDone(c, None, None, None)]
    ws.post(ch.id, "@claude fix", "@claude почини")
    [chat] = store.threads(ch.id)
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
    [chat] = store.threads(ch.id)
    p = pane(chat.id)
    qtbot.waitUntil(lambda: btn(p, "ReturnButton").isEnabled(), timeout=3000)
    p.ask_comment = lambda: "как в #999"
    btn(p, "ReturnButton").click()
    hint = ws.controller(chat.id).composer.hint_label
    assert hint.text() == "Thread #999 not found" and not hint.isHidden()
    assert store.task_for_thread(chat.id).status == "needs_review"


# ---------------------------------------------------------------- model and effort

def combo(pane, name):
    return pane.findChild(QComboBox, name)


def items(c):
    return [c.itemText(i) for i in range(c.count())]


def enabled(c):
    return [c.itemText(i) for i in range(c.count()) if c.model().item(i).isEnabled()]


def test_header_lists_claude_models_with_default(env):
    store, ws, ch, pane, *_ = env
    chat = store.add_thread(ch.id, "t", "claude", model="sonnet")
    p = pane(chat.id)
    assert items(combo(p, "ModelCombo")) == ["Default", "fable", "opus", "sonnet", "haiku"]
    assert combo(p, "ModelCombo").currentText() == "sonnet"
    assert items(combo(p, "EffortCombo")) == ["Default", "low", "medium", "high", "xhigh", "max"]
    assert combo(p, "EffortCombo").currentText() == "Default"


def test_header_keeps_unknown_claude_name(env):
    store, ws, ch, pane, *_ = env
    chat = store.add_thread(ch.id, "t", "claude", model="claude-opus-5-5")
    assert combo(pane(chat.id), "ModelCombo").currentText() == "claude-opus-5-5"


def test_header_agy_disables_unsupported_effort(env):
    store, ws, ch, pane, *_ = env
    ws.agy_models = lambda: [AgyModel("gemini-4-neon", "Gemini 4 Neon", ("low", "high")),
                             AgyModel("gemini-pro-orchestrator", "Orchestrator (Carbon)", ())]
    chat = store.add_thread(ch.id, "t", "agy", model="gemini-4-neon", effort="high")
    p = pane(chat.id)
    model, effort = combo(p, "ModelCombo"), combo(p, "EffortCombo")
    assert items(model) == ["Default", "Gemini 4 Neon", "Orchestrator (Carbon)"]
    assert enabled(effort) == ["Default", "low", "high"] and effort.currentText() == "high"
    assert "restarts Antigravity" in model.toolTip()
    model.setCurrentIndex(0)  # Default model: efforts that agy lists for any model
    assert enabled(effort) == ["Default", "low", "high"]
    model.setCurrentIndex(2)
    assert enabled(effort) == ["Default"] and effort.currentText() == "Default"
    assert (store.thread(chat.id).model, store.thread(chat.id).effort) == ("gemini-pro-orchestrator", None)


def test_header_agy_empty_catalog(env):
    store, ws, ch, pane, *_ = env
    chat = store.add_thread(ch.id, "t", "agy")
    model = combo(pane(chat.id), "ModelCombo")
    assert items(model) == ["Default"] and "agy models returned nothing" in model.toolTip()


def test_header_change_calls_controller(env):
    store, ws, ch, pane, *_ = env
    chat = store.add_thread(ch.id, "t", "claude")
    p = pane(chat.id)
    combo(p, "ModelCombo").setCurrentText("opus")
    combo(p, "EffortCombo").setCurrentText("high")
    assert (store.thread(chat.id).model, store.thread(chat.id).effort) == ("opus", "high")
    assert store.messages(chat.id)[-1].text_en == "Model: opus · Effort: high — from your next message."


# ------------------------------------------------------------ Continue in new thread

from PySide6.QtWidgets import QFrame  # noqa: E402


def _turn(ws, store, qtbot, thread_id, n):
    ws.controller(thread_id)._send(f"more {n}", f"ещё {n}", [])
    qtbot.waitUntil(lambda: store.task_for_thread(thread_id).status == "needs_review"
                    and len([m for m in store.messages(thread_id) if m.role == "agent"]) == n + 1, timeout=3000)


def test_banner_after_threshold_and_not_now_remembered(env, qtbot):
    store, ws, ch, pane, *_ = env
    store.set_setting("handoff_after", "3")
    ws.post(ch.id, "@claude fix", "@claude почини")
    [t] = store.threads(ch.id)
    p = pane(t.id)
    qtbot.waitUntil(lambda: store.task_for_thread(t.id).status == "needs_review", timeout=3000)
    banner = p.findChild(QFrame, "HandoffBanner")
    assert banner.isHidden()  # 2 messages
    _turn(ws, store, qtbot, t.id, 1)
    qtbot.waitUntil(lambda: not banner.isHidden(), timeout=3000)  # 4 messages
    assert "every turn re-reads all of it" in banner.findChild(QLabel).text()
    btn(p, "HandoffNotNowButton").click()
    assert banner.isHidden()
    _turn(ws, store, qtbot, t.id, 2)
    qtbot.wait(50)
    assert banner.isHidden()
    assert store.get_setting(f"handoff_not_now:{t.id}", "") == "1"


def test_banner_continue_button_starts_handoff(env, qtbot):
    store, ws, ch, pane, sessions, script = env
    store.set_setting("handoff_after", "2")
    ws.post(ch.id, "@claude fix", "@claude почини")
    [t] = store.threads(ch.id)
    p = pane(t.id)
    qtbot.waitUntil(lambda: not p.findChild(QFrame, "HandoffBanner").isHidden(), timeout=3000)
    btn(p, "HandoffContinueButton").click()
    qtbot.waitUntil(lambda: len(store.threads(ch.id)) == 2, timeout=3000)
    assert p.findChild(QFrame, "HandoffBanner").isHidden()


def test_threshold_zero_disables_banner(env, qtbot):
    store, ws, ch, pane, *_ = env
    store.set_setting("handoff_after", "0")
    ws.post(ch.id, "@claude fix", "@claude почини")
    [t] = store.threads(ch.id)
    p = pane(t.id)
    _turn(ws, store, qtbot, t.id, 1)
    assert p.findChild(QFrame, "HandoffBanner").isHidden()


def test_menu_continue_asks_and_calls_workspace(env, qtbot, monkeypatch):
    store, ws, ch, pane, *_ = env
    ws.post(ch.id, "@claude fix", "@claude почини")
    [t] = store.threads(ch.id)
    p = pane(t.id)
    calls = []
    monkeypatch.setattr(ws, "continue_thread", lambda tid, extra="": calls.append((tid, extra)))
    monkeypatch.setattr(p, "ask_continue", lambda: "и тесты")
    [action] = [a for a in p.menu().actions() if a.text() == "Continue in new thread…"]
    action.trigger()
    monkeypatch.setattr(p, "ask_continue", lambda: None)  # Cancel
    action.trigger()
    assert calls == [(t.id, "и тесты")]


# ------------------------------------------------------------ background tasks

from PySide6.QtWidgets import QToolButton  # noqa: E402

from agent_panel.agents.events import BackgroundDone, BackgroundProgress, BackgroundStarted  # noqa: E402


def _bg_pane(env, qtbot):
    store, ws, ch, pane, sessions, script = env
    ws.post(ch.id, "@claude fix", "@claude почини")
    [t] = store.threads(ch.id)
    p = pane(t.id)
    qtbot.waitUntil(lambda: store.task_for_thread(t.id).status == "needs_review", timeout=3000)
    return store, ws, t, p, sessions[0]


def _counter(p):
    return p.findChild(QToolButton, "BackgroundCounter")


def test_counter_counts_and_hides(env, qtbot):
    store, ws, t, p, s = _bg_pane(env, qtbot)
    assert _counter(p).isHidden()
    s.event.emit(BackgroundStarted(t.id, "b1", "command", "ping"))
    s.event.emit(BackgroundStarted(t.id, "a1", "subagent", "List files"))
    qtbot.waitUntil(lambda: _counter(p).text() == "⚙ 2 running" and not _counter(p).isHidden(), timeout=3000)
    s.event.emit(BackgroundProgress(t.id, "a1", "List files", "Glob"))
    s.event.emit(BackgroundDone(t.id, "a1", "completed", "3 files"))
    qtbot.waitUntil(lambda: _counter(p).text() == "⚙ 1 running", timeout=3000)
    s.event.emit(BackgroundDone(t.id, "b1", "stopped", ""))
    qtbot.waitUntil(lambda: _counter(p).isHidden(), timeout=3000)
    lines = [(m.role, m.text_en) for m in store.messages(t.id) if m.role == "tool"]
    assert ("tool", "✓ Subagent finished: 3 files") in lines and ("tool", "■ Command stopped") in lines


def test_failed_line(env, qtbot):
    store, ws, t, p, s = _bg_pane(env, qtbot)
    s.event.emit(BackgroundStarted(t.id, "r1", "remote_agent", "remote"))
    s.event.emit(BackgroundDone(t.id, "r1", "failed", "timeout"))
    qtbot.waitUntil(lambda: "✗ Remote agent failed: timeout" in [m.text_en for m in store.messages(t.id)],
                    timeout=3000)


def test_unknown_task_notification_ignored(env, qtbot):
    store, ws, t, p, s = _bg_pane(env, qtbot)
    before = len(store.messages(t.id))
    s.event.emit(BackgroundProgress(t.id, "zz", "ghost", "Bash"))
    s.event.emit(BackgroundDone(t.id, "zz", "completed", "ghost"))
    qtbot.wait(100)
    assert len(store.messages(t.id)) == before and _counter(p).isHidden()
    assert ws.controller(t.id).background() == []


def test_counter_survives_turn_done(env, qtbot):
    store, ws, t, p, s = _bg_pane(env, qtbot)
    s.event.emit(BackgroundStarted(t.id, "b1", "command", "ping"))
    ws.controller(t.id)._send("more", "ещё", [])
    qtbot.waitUntil(lambda: len([m for m in store.messages(t.id) if m.role == "agent"]) == 2, timeout=3000)
    assert _counter(p).text() == "⚙ 1 running" and not _counter(p).isHidden()


def test_background_list_and_stop(env, qtbot):
    store, ws, t, p, s = _bg_pane(env, qtbot)
    s.event.emit(BackgroundStarted(t.id, "a1", "subagent", "List files"))
    s.event.emit(BackgroundProgress(t.id, "a1", "List files", "Glob"))
    qtbot.waitUntil(lambda: not _counter(p).isHidden(), timeout=3000)
    assert ws.controller(t.id).background() == [("a1", "subagent", "List files", "Glob")]
    _counter(p).click()
    lst = p.background_list
    assert lst.objectName() == "BackgroundList" and lst.isVisible()
    assert "List files" in lst.findChild(QLabel).text() and "Glob" in lst.findChild(QLabel).text()
    lst.findChild(QPushButton, "BackgroundStopButton").click()
    assert s.stopped_background == ["a1"]
    lst.close()


def test_counter_cleared_on_close(env, qtbot):
    store, ws, t, p, s = _bg_pane(env, qtbot)
    ctrl = ws.controller(t.id)
    s.event.emit(BackgroundStarted(t.id, "b1", "command", "ping"))
    qtbot.waitUntil(lambda: not _counter(p).isHidden(), timeout=3000)
    ctrl.close()
    assert ctrl.background() == [] and _counter(p).isHidden()


# ------------------------------------------------------------ Open in terminal

def _menu_action(p, text):
    [a] = [a for a in p.menu().actions() if a.text() == text]
    return a


def test_menu_disabled_without_session(env, qtbot):
    store, ws, ch, pane, sessions, script = env
    t = store.add_thread(ch.id, "empty", "claude")
    p = pane(t.id)
    p.menu().aboutToShow.emit()
    action = _menu_action(p, "Open in terminal")
    assert not action.isEnabled() and "no session" in action.toolTip().lower()


def test_detach_blocks_composer_until_resume(env, qtbot, monkeypatch):
    store, ws, ch, pane, sessions, script = env
    from agent_panel import workspace as workspace_mod

    opened = []
    monkeypatch.setattr(workspace_mod, "open_in_terminal", opened.append)
    monkeypatch.setattr(workspace_mod, "terminal_command", lambda agent, path, sid: ["wt.exe", "claude", sid])
    ws.post(ch.id, "@claude fix", "@claude почини")
    [t] = store.threads(ch.id)
    p = pane(t.id)
    qtbot.waitUntil(lambda: store.task_for_thread(t.id).status == "needs_review", timeout=3000)
    ctrl = ws.controller(t.id)
    p.menu().aboutToShow.emit()
    action = _menu_action(p, "Open in terminal")
    assert action.isEnabled()
    action.trigger()
    assert opened == [["wt.exe", "claude", f"sid-{t.id}"]]
    assert sessions[0].closed and ctrl.in_terminal
    assert not ctrl.composer.isEnabled() and not p.findChild(QLabel, "InTerminalBadge").isHidden()
    banner = ctrl.widget.findChild(QFrame, "TerminalBanner")
    assert not banner.isHidden() and "Resume here" in banner.findChild(QLabel).text()
    btn(p, "ResumeHereButton").click()
    assert not ctrl.in_terminal and ctrl.composer.isEnabled() and banner.isHidden()
    assert p.findChild(QLabel, "InTerminalBadge").isHidden()
    ctrl._send("again", "снова", [])  # the session comes back lazily, resuming the saved id
    qtbot.waitUntil(lambda: len(sessions) == 2, timeout=3000)
    assert sessions[1].session_id == f"sid-{t.id}"


def test_open_busy_thread_asks_first(env, qtbot, monkeypatch):
    store, ws, ch, pane, sessions, script = env
    from agent_panel import workspace as workspace_mod

    opened = []
    monkeypatch.setattr(workspace_mod, "open_in_terminal", opened.append)
    monkeypatch.setattr(workspace_mod, "terminal_command", lambda agent, path, sid: ["wt.exe", sid])
    script["value"] = [REPLY[0], "WAIT"]
    ws.post(ch.id, "@claude fix", "@claude почини")
    [t] = store.threads(ch.id)
    p = pane(t.id)
    qtbot.waitUntil(lambda: store.thread(t.id).agent_session_id is not None, timeout=3000)
    monkeypatch.setattr(p, "ask_stop_and_open", lambda: False)
    p.menu().aboutToShow.emit()
    _menu_action(p, "Open in terminal").trigger()
    assert opened == [] and not ws.controller(t.id).in_terminal
    monkeypatch.setattr(p, "ask_stop_and_open", lambda: True)
    _menu_action(p, "Open in terminal").trigger()
    assert opened and ws.controller(t.id).in_terminal
    assert store.task_for_thread(t.id).status == "needs_review"


def test_nothing_reaches_the_session_while_in_terminal(env, qtbot, monkeypatch):
    store, ws, ch, pane, sessions, script = env
    from agent_panel import workspace as workspace_mod

    monkeypatch.setattr(workspace_mod, "open_in_terminal", lambda cmd: None)
    monkeypatch.setattr(workspace_mod, "terminal_command", lambda agent, path, sid: ["wt.exe", sid])
    ws.post(ch.id, "@claude fix", "@claude почини")
    [t] = store.threads(ch.id)
    qtbot.waitUntil(lambda: store.task_for_thread(t.id).status == "needs_review", timeout=3000)
    assert ws.open_in_terminal(t.id) is None
    task = store.task_for_thread(t.id)
    ws.return_task(task.id, "fix more", "доделай")  # from the Tasks panel
    ws.continue_thread(t.id)
    qtbot.wait(100)
    assert len(sessions) == 1 and sessions[0].sent == ["fix"]
    texts = [m.text_en for m in store.messages(t.id)]
    assert any("open in a terminal" in (x or "") for x in texts)
    assert len(store.threads(ch.id)) == 1
    assert store.task_for_thread(t.id).status == "needs_review"  # the Return did not take


# ------------------------------------------------------------ Move to chat…

def _move_action(pane):
    return next(a for a in pane.menu().actions() if a.text() == "Move to chat…")


def test_move_dialog_lists_other_chats_only(env):
    store, ws, ch, pane, *_ = env
    t = store.add_thread(ch.id, "t", "claude")
    p = pane(t.id)
    alone = p.move_dialog()
    assert [alone.chat_combo.itemText(i) for i in range(alone.chat_combo.count())] == ["New chat…"]
    assert not alone.move_button.isEnabled()  # no other chat and no name yet
    alone.name_edit.setText("Phase 1")
    assert alone.move_button.isEnabled() and alone.value() == "Phase 1"
    other = store.add_chat(ch.project_id, "Roadmap")
    store.add_chat(store.add_project("far", Path(".")).id, "Elsewhere")
    d = p.move_dialog()
    assert [d.chat_combo.itemText(i) for i in range(d.chat_combo.count())] == ["Roadmap", "New chat…"]
    assert d.move_button.isEnabled() and d.value() == other.id
    assert not d.name_edit.isVisibleTo(d)


def test_move_to_new_chat(env, monkeypatch):
    store, ws, ch, pane, *_ = env
    t = store.add_thread(ch.id, "t", "claude")
    p = pane(t.id)
    monkeypatch.setattr(p, "ask_move", lambda: "Phase 1")
    _move_action(p).trigger()
    [general, phase] = store.chats(ch.project_id)
    assert phase.title == "Phase 1" and store.thread(t.id).chat_id == phase.id
    monkeypatch.setattr(p, "ask_move", lambda: None)  # Cancel: nothing moves
    _move_action(p).trigger()
    assert store.thread(t.id).chat_id == phase.id and len(store.chats(ch.project_id)) == 2
    monkeypatch.setattr(p, "ask_move", lambda: general.id)
    _move_action(p).trigger()
    assert store.thread(t.id).chat_id == general.id
