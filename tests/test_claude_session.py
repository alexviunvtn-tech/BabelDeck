import asyncio
import json
from pathlib import Path

import claude_agent_sdk as sdk
import pytest

from agent_panel.agents.claude import ClaudeSession, claude_message_to_events
from agent_panel.agents.models import Choice
from agent_panel.agents.events import (AgentFailed, AgentText, Notice, PermissionAsked, SessionStarted, ToolUse,
                                       TurnDone)

FIX = Path(__file__).parent / "fixtures" / "claude"


def revive(o):
    """Fixture JSON -> the SDK objects the probe recorded."""
    if isinstance(o, dict):
        t = o.get("_type")
        kw = {k: revive(v) for k, v in o.items() if k not in ("_type", "_t")}
        return getattr(sdk, t)(**kw) if t and hasattr(sdk, t) else kw
    if isinstance(o, list):
        return [revive(v) for v in o]
    return o


def messages(name):
    recs = [json.loads(l) for l in (FIX / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
    return [revive(r) for r in recs if r["_type"] != "CanUseToolCall"]


def events_of(name):
    return [e for m in messages(name) for e in claude_message_to_events(7, m)]


# ---------------------------------------------------------------- converter on real fixtures

def test_init_emits_session_started_first():
    evs = events_of("simple_reply")
    assert isinstance(evs[0], SessionStarted) and evs[0].session_id and evs[0].thread_id == 7


def test_result_has_tokens():
    [done] = [e for e in events_of("simple_reply") if isinstance(e, TurnDone)]
    assert done.tokens_out > 0 and done.tokens_in > 0 and done.cost_usd > 0


def test_reply_text():
    assert [e.text_en for e in events_of("simple_reply") if isinstance(e, AgentText)] == ["pong"]


def test_tool_call_is_one_line():
    [tool] = [e for e in events_of("tool_call") if isinstance(e, ToolUse)]
    assert tool.name == "PowerShell" and "Get-ChildItem" in tool.summary and "\n" not in tool.summary


def test_error_result_becomes_failed():
    evs = events_of("interrupted")
    assert any(isinstance(e, AgentFailed) for e in evs) and isinstance(evs[-1], TurnDone)


# ---------------------------------------------------------------- session with a fake SDK client

class FakeClient:
    """Replays fixture messages; records the call order."""

    server_info = None  # get_server_info() answer

    def __init__(self, script, log, hold: asyncio.Event | None = None):
        self.script, self.log, self.hold = script, log, hold
        self.prompts = []
        self.later = asyncio.Queue()  # messages that arrive between turns (background tasks)

    async def receive_messages(self):
        while True:
            yield await self.later.get()

    async def stop_task(self, task_id):
        self.log.append(f"stop_task:{task_id}")

    async def get_server_info(self):
        return self.server_info

    async def connect(self):
        self.log.append("connect")

    async def query(self, prompt):
        self.log.append(f"query:{prompt}")
        self.prompts.append(prompt)

    async def receive_response(self):
        for m in self.script(self.prompts[-1]):
            if self.hold and isinstance(m, sdk.ResultMessage):
                await self.hold.wait()
            yield m
        self.log.append(f"end:{self.prompts[-1]}")

    async def interrupt(self):
        self.log.append("interrupt")
        if self.hold:
            self.hold.set()

    async def disconnect(self):
        self.log.append("disconnect")


@pytest.fixture
def session_with(qtbot):
    made = []

    def make(script, hold=False, **kw):
        log = []
        s = ClaudeSession(7, Path("."), None, **kw)

        def factory(options):
            s._options_seen = options
            s._fake = FakeClient(script, log, asyncio.Event() if hold else None)
            return s._fake

        s._client_factory = factory
        got = []
        s.event.connect(got.append)
        made.append(s)
        return s, got, log

    yield make
    for s in made:
        s.close()


def test_turn_events_in_order(qtbot, session_with):
    s, got, _ = session_with(lambda p: messages("simple_reply"))
    s.send("say pong")
    qtbot.waitUntil(lambda: any(isinstance(e, TurnDone) for e in got), timeout=5000)
    kinds = [type(e) for e in got]
    assert kinds.index(SessionStarted) < kinds.index(AgentText) < kinds.index(TurnDone)
    assert not s.busy


def test_options_follow_rules(qtbot, session_with):
    s, got, _ = session_with(lambda p: messages("simple_reply"))
    s.send("x")
    qtbot.waitUntil(lambda: any(isinstance(e, TurnDone) for e in got), timeout=5000)
    o = s._options_seen
    assert o.permission_mode is None and o.can_use_tool is not None
    assert "Always respond in English" in o.system_prompt["append"]
    assert {"AskUserQuestion", "ExitPlanMode"} <= set(o.disallowed_tools)
    assert o.cwd == "."


def test_message_while_busy_is_queued(qtbot, session_with):
    s, got, log = session_with(lambda p: messages("simple_reply"), hold=True)
    s.send("one")
    qtbot.waitUntil(lambda: "query:one" in log, timeout=5000)
    s.send("two")
    assert s.busy
    s._loop().call_soon_threadsafe(s._fake.hold.set)
    qtbot.waitUntil(lambda: sum(isinstance(e, TurnDone) for e in got) == 2, timeout=5000)
    assert [x for x in log if x != "connect"] == ["query:one", "end:one", "query:two", "end:two"]
    assert log.count("connect") == 1


def test_session_id_known_before_turn_ends(qtbot, session_with):
    s, got, _ = session_with(lambda p: messages("simple_reply"), hold=True)
    s.send("x")
    qtbot.waitUntil(lambda: any(isinstance(e, SessionStarted) for e in got), timeout=5000)
    assert not any(isinstance(e, TurnDone) for e in got)  # the turn is still running
    assert s.session_id == got[0].session_id
    s.stop_turn()
    qtbot.waitUntil(lambda: any(isinstance(e, TurnDone) for e in got), timeout=5000)


def test_stop_turn_gives_notice_not_failure(qtbot, session_with):
    s, got, log = session_with(lambda p: messages("interrupted"), hold=True)
    s.send("count")
    qtbot.waitUntil(lambda: any(isinstance(e, SessionStarted) for e in got), timeout=5000)
    s.stop_turn()
    qtbot.waitUntil(lambda: any(isinstance(e, TurnDone) for e in got), timeout=5000)
    assert "interrupt" in log
    assert not any(isinstance(e, AgentFailed) for e in got)
    assert any(isinstance(e, Notice) for e in got)


# ---------------------------------------------------------------- permissions

def ask(s, tool, tool_input):
    ctx = sdk.ToolPermissionContext(signal=None, suggestions=[], tool_use_id=None)
    return asyncio.run_coroutine_threadsafe(s._can_use_tool(tool, tool_input, ctx), s._loop())


def test_allow_in_chat_remembered(qtbot):
    s = ClaudeSession(7, Path("."), None)
    got = []
    s.event.connect(got.append)
    try:
        fut = ask(s, "Bash", {"command": "git status"})
        qtbot.waitUntil(lambda: any(isinstance(e, PermissionAsked) for e in got), timeout=5000)
        [asked] = got
        assert (asked.tool, asked.summary) == ("Bash", "git status")
        s.answer_permission(asked.request_id, "chat")
        assert isinstance(fut.result(timeout=5), sdk.PermissionResultAllow)

        second = ask(s, "Bash", {"command": "git status"})
        assert isinstance(second.result(timeout=5), sdk.PermissionResultAllow)
        assert len(got) == 1  # no second card
    finally:
        s.close()


def test_allow_once_asks_again_and_deny_denies(qtbot):
    s = ClaudeSession(7, Path("."), None)
    got = []
    s.event.connect(got.append)
    try:
        fut = ask(s, "Write", {"file_path": "a.txt", "content": "x"})
        qtbot.waitUntil(lambda: len(got) == 1, timeout=5000)
        s.answer_permission(got[0].request_id, "once")
        assert isinstance(fut.result(timeout=5), sdk.PermissionResultAllow)

        fut = ask(s, "Write", {"file_path": "a.txt", "content": "x"})
        qtbot.waitUntil(lambda: len(got) == 2, timeout=5000)
        s.answer_permission(got[1].request_id, "deny")
        assert isinstance(fut.result(timeout=5), sdk.PermissionResultDeny)
    finally:
        s.close()


# ---------------------------------------------------------------- failures

def test_cli_missing_emits_failed(qtbot):
    s = ClaudeSession(7, Path("."), None, cli_path=r"Z:\nope\claude.exe")
    try:
        with qtbot.waitSignal(s.event, timeout=15000, check_params_cb=lambda e: isinstance(e, AgentFailed)) as sig:
            s.send("hi")
        assert sig.args[0].thread_id == 7
        qtbot.waitUntil(lambda: not s.busy, timeout=5000)
    finally:
        s.close()


def test_not_busy_when_turn_done_arrives(qtbot, session_with):
    s, got, _ = session_with(lambda p: messages("simple_reply"))
    seen = []
    s.event.connect(lambda e: isinstance(e, TurnDone) and seen.append(s.busy))
    s.send("x")
    qtbot.waitUntil(lambda: bool(seen), timeout=5000)
    assert seen == [False]


def test_not_busy_when_failure_arrives(qtbot):
    from PySide6.QtCore import Qt
    s = ClaudeSession(7, Path("."), None, cli_path=r"Z:\nope\claude.exe")
    seen = []
    s.event.connect(lambda e: isinstance(e, AgentFailed) and seen.append(s.busy), Qt.DirectConnection)
    try:
        s.send("hi")
        qtbot.waitUntil(lambda: bool(seen), timeout=15000)
        assert seen == [False]
    finally:
        s.close()


def test_card_gets_full_command(qtbot):
    s = ClaudeSession(7, Path("."), None)
    got = []
    s.event.connect(got.append)
    command = "cd build &&\n  make all && " + "x" * 200 + " | sh"
    try:
        ask(s, "Bash", {"command": command})
        qtbot.waitUntil(lambda: bool(got), timeout=5000)
        assert got[0].summary == command
        s.answer_permission(got[0].request_id, "deny")
    finally:
        s.close()


def test_allow_in_chat_is_per_command(qtbot):
    s = ClaudeSession(7, Path("."), None)
    got = []
    s.event.connect(got.append)
    try:
        fut = ask(s, "Bash", {"command": "git status"})
        qtbot.waitUntil(lambda: len(got) == 1, timeout=5000)
        s.answer_permission(got[0].request_id, "chat")
        fut.result(timeout=5)
        other = ask(s, "Bash", {"command": "rm -rf build"})
        qtbot.waitUntil(lambda: len(got) == 2, timeout=5000)  # a different command asks again
        s.answer_permission(got[1].request_id, "deny")
        assert isinstance(other.result(timeout=5), sdk.PermissionResultDeny)
    finally:
        s.close()


def test_user_settings_can_be_left_out(qtbot, session_with):
    s, got, _ = session_with(lambda p: messages("simple_reply"), user_settings=False)
    s.send("x")
    qtbot.waitUntil(lambda: any(isinstance(e, TurnDone) for e in got), timeout=5000)
    assert s._options_seen.setting_sources == ["project", "local"]


def test_user_settings_loaded_by_default(qtbot, session_with):
    s, got, _ = session_with(lambda p: messages("simple_reply"))
    s.send("x")
    qtbot.waitUntil(lambda: any(isinstance(e, TurnDone) for e in got), timeout=5000)
    assert s._options_seen.setting_sources is None  # SDK default: user, project and local settings


# ---------------------------------------------------------------- model and effort

def _two_clients(s, hold_first=False):
    """Factory for a session whose clients are recorded; only the first client may hold its turn."""
    s._clients = []

    def factory(options):
        hold = asyncio.Event() if hold_first and not s._clients else None
        c = FakeClient(lambda p: messages("simple_reply"), [], hold)
        c.options = options
        s._clients.append(c)
        return c

    s._client_factory = factory


def test_claude_default_passes_nothing(qtbot, session_with):
    s, got, _ = session_with(lambda p: messages("simple_reply"))
    s.send("x")
    qtbot.waitUntil(lambda: any(isinstance(e, TurnDone) for e in got), timeout=5000)
    assert s._options_seen.model is None and s._options_seen.effort is None
    assert [e.choice for e in got if isinstance(e, AgentText)] == [Choice()]


def test_claude_choice_in_options(qtbot, session_with):
    s, got, _ = session_with(lambda p: messages("simple_reply"), choice=Choice("opus", "high"))
    s.send("x")
    qtbot.waitUntil(lambda: any(isinstance(e, TurnDone) for e in got), timeout=5000)
    assert (s._options_seen.model, s._options_seen.effort) == ("opus", "high")
    assert s.turn_choice == Choice("opus", "high")


def test_claude_switch_recreates_client_with_resume(qtbot):
    s = ClaudeSession(7, Path("."), None)
    _two_clients(s)
    got = []
    s.event.connect(got.append)
    try:
        s.send("one")
        qtbot.waitUntil(lambda: sum(isinstance(e, TurnDone) for e in got) == 1, timeout=5000)
        sid = s.session_id
        s.set_choice(Choice("sonnet", None))
        assert s.choice == Choice("sonnet", None)
        s.send("two")
        qtbot.waitUntil(lambda: sum(isinstance(e, TurnDone) for e in got) == 2, timeout=5000)
        first, second = s._clients
        assert "disconnect" in first.log
        assert (second.options.resume, second.options.model, second.options.effort) == (sid, "sonnet", None)
    finally:
        s.close()


def test_claude_switch_during_turn_applies_next(qtbot):
    s = ClaudeSession(7, Path("."), None, choice=Choice("opus", "high"))
    _two_clients(s, hold_first=True)
    got = []
    s.event.connect(got.append)
    try:
        s.send("one")
        qtbot.waitUntil(lambda: any(isinstance(e, AgentText) for e in got), timeout=5000)
        s.set_choice(Choice("haiku", "low"))  # turn one is still running
        s.send("two")
        assert s.turn_choice == Choice("opus", "high")
        s._loop().call_soon_threadsafe(s._clients[0].hold.set)
        qtbot.waitUntil(lambda: sum(isinstance(e, TurnDone) for e in got) == 2, timeout=5000)
        assert [e.choice for e in got if isinstance(e, AgentText)] == [Choice("opus", "high"), Choice("haiku", "low")]
        assert s.turn_choice == Choice("haiku", "low")
        assert s._clients[0].options.model == "opus" and s._clients[1].options.model == "haiku"
    finally:
        s.close()


# ---------------------------------------------------------------- slash commands

def test_session_emits_commands_from_server_info(qtbot, session_with, monkeypatch):
    from agent_panel.agents.events import CommandsAvailable

    monkeypatch.setattr(FakeClient, "server_info", {"commands": [
        {"name": "review", "description": "Review a pull request", "argumentHint": "<pr>"},
        {"name": "/compact", "description": ""}, "init", {"description": "no name"}]})
    s, got, _ = session_with(lambda p: messages("simple_reply"))
    s.send("a")
    s.send("b")
    qtbot.waitUntil(lambda: sum(isinstance(e, TurnDone) for e in got) == 2, timeout=5000)
    cmds = [e for e in got if isinstance(e, CommandsAvailable)]
    assert len(cmds) == 1  # once per connected client
    assert cmds[0].thread_id == 7
    assert cmds[0].commands == (("review", "Review a pull request"), ("compact", ""), ("init", ""))


def test_no_server_info_no_commands(qtbot, session_with):
    from agent_panel.agents.events import CommandsAvailable

    s, got, _ = session_with(lambda p: messages("simple_reply"))
    s.send("a")
    qtbot.waitUntil(lambda: any(isinstance(e, TurnDone) for e in got), timeout=5000)
    assert not any(isinstance(e, CommandsAvailable) for e in got)


# ---------------------------------------------------------------- background tasks

def _task_msgs():
    return [
        sdk.TaskStartedMessage(subtype="task_started", data={}, task_id="b1", description="ping -n 60 127.0.0.1",
                               uuid="u1", session_id="s", task_type="local_bash"),
        sdk.TaskStartedMessage(subtype="task_started", data={}, task_id="a1", description="List files",
                               uuid="u2", session_id="s", task_type="local_agent"),
        sdk.TaskStartedMessage(subtype="task_started", data={}, task_id="r1", description="remote",
                               uuid="u3", session_id="s", task_type="remote_agent"),
        sdk.TaskProgressMessage(subtype="task_progress", data={}, task_id="a1", description="List files",
                                usage={"total_tokens": 1, "tool_uses": 1, "duration_ms": 5}, uuid="u4",
                                session_id="s", last_tool_name="Glob"),
        sdk.TaskNotificationMessage(subtype="task_notification", data={}, task_id="a1", status="completed",
                                    output_file="", summary="3 files", uuid="u5", session_id="s"),
        sdk.TaskUpdatedMessage(subtype="task_updated", data={}, task_id="b1", patch={"status": "killed"},
                               status="killed"),
        sdk.TaskUpdatedMessage(subtype="task_updated", data={}, task_id="r1", patch={"description": "x"}),
    ]


def test_task_messages_to_events():
    from agent_panel.agents.events import BackgroundDone, BackgroundProgress, BackgroundStarted

    evs = [e for m in _task_msgs() for e in claude_message_to_events(7, m)]
    assert evs == [
        BackgroundStarted(7, "b1", "command", "ping -n 60 127.0.0.1"),
        BackgroundStarted(7, "a1", "subagent", "List files"),
        BackgroundStarted(7, "r1", "remote_agent", "remote"),
        BackgroundProgress(7, "a1", "List files", "Glob"),
        BackgroundDone(7, "a1", "completed", "3 files"),
        BackgroundDone(7, "b1", "stopped", ""),
    ]


def test_stop_calls_stop_task(qtbot, session_with):
    s, got, log = session_with(lambda p: messages("simple_reply"))
    s.send("x")
    qtbot.waitUntil(lambda: any(isinstance(e, TurnDone) for e in got), timeout=5000)
    s.stop_background("b1")
    qtbot.waitUntil(lambda: "stop_task:b1" in log, timeout=5000)


def test_background_events_after_turn_end(qtbot, session_with):
    from agent_panel.agents.events import BackgroundDone

    s, got, log = session_with(lambda p: messages("simple_reply"))
    s.send("x")
    qtbot.waitUntil(lambda: any(isinstance(e, TurnDone) for e in got), timeout=5000)
    s._ev_loop.call_soon_threadsafe(s._fake.later.put_nowait, _task_msgs()[4])  # finishes while no turn runs
    qtbot.waitUntil(lambda: any(isinstance(e, BackgroundDone) for e in got), timeout=5000)
    s.send("y")  # the next turn still gets its own reply
    qtbot.waitUntil(lambda: sum(isinstance(e, TurnDone) for e in got) == 2, timeout=5000)
    assert not s.busy
