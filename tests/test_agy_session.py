import json
import sys
from pathlib import Path

import pytest

from agent_panel.agents.agy import AgySession, AgyStream
from agent_panel.agents.events import AgentFailed, AgentText, Notice, SessionStarted, ToolUse, TurnDone

FIX = Path(__file__).parent / "fixtures" / "agy"
FAKE_AGY = [sys.executable, str(Path(__file__).parent / "fake_agy.py")]


def events_of(name):
    s = AgyStream(5)
    return [e for line in (FIX / f"{name}.jsonl").read_text(encoding="utf-8").splitlines() for e in s.feed(line)]


def result_of(name):
    lines = (FIX / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(l)["result"] for l in lines if '"event":"result"' in l][-1]


# ---------------------------------------------------------------- stream parser on real fixtures

def test_init_maps_conversation_id():
    evs = events_of("simple_reply")
    assert evs[0] == SessionStarted(5, result_of("simple_reply")["conversation_id"])


def test_result_maps_turn_done():
    evs = events_of("simple_reply")
    assert [e.text_en for e in evs if isinstance(e, AgentText)] == ["pong"]
    assert isinstance(evs[-1], TurnDone) and evs[-1].tokens_out > 0 and evs[-1].tokens_in > 0


def test_text_deltas_joined():
    [text] = [e for e in events_of("after_interrupted_kill") if isinstance(e, AgentText)]
    assert text.text_en.startswith("I haven't written any numbers yet") and text.text_en.endswith("now?")


def test_garbage_line_ignored():
    s = AgyStream(5)
    for line in ("not json", "[1, 2]", '{"event": "weird"}', "", '{"event": "step_update", "step_update": null}'):
        assert s.feed(line) == []


def test_tool_call_mapped():
    [tool] = [e for e in events_of("tool_call") if isinstance(e, ToolUse)]
    assert tool.name == "run_command" and "Get-ChildItem" in tool.summary


def test_soft_deny_becomes_notice():
    notices = [e for e in events_of("permission_soft_deny") if isinstance(e, Notice)]
    assert notices and "write_file" in notices[0].text_en


def test_turn_tokens_not_cumulative():
    [done] = [e for e in events_of("resume") if isinstance(e, TurnDone)]
    usage = result_of("resume")["usage"]
    assert done.tokens_in < usage["input_tokens"] + usage["cache_read_tokens"]


def test_interrupted_is_not_failure():
    evs = events_of("interrupted_ctrl_break")
    assert not any(isinstance(e, AgentFailed) for e in evs)
    assert Notice(5, "Stopped.") in evs and isinstance(evs[-1], TurnDone)


def test_error_result_is_failure():
    s = AgyStream(5)
    evs = s.feed(json.dumps({"event": "result", "result": {"status": "ERROR", "error": "model overloaded"}}))
    assert AgentFailed(5, "model overloaded") in evs


# ---------------------------------------------------------------- session process

@pytest.fixture
def session(qtbot):
    made = []

    def make(cmd=FAKE_AGY, session_id=None):
        s = AgySession(5, Path("."), session_id, command=cmd)
        got = []
        s.event.connect(got.append)
        made.append(s)
        return s, got

    yield make
    for s in made:
        s.close()


def done_count(got):
    return sum(isinstance(e, TurnDone) for e in got)


def test_turn_through_process(qtbot, session):
    s, got = session()
    s.send("hello")
    assert s.busy
    qtbot.waitUntil(lambda: done_count(got) == 1, timeout=10000)
    [text] = [e.text_en for e in got if isinstance(e, AgentText)]
    assert text == "echo: Always respond in English.\n\nhello"
    assert s.session_id == "fake-conv-1" and not s.busy


def test_queued_messages_keep_one_process(qtbot, session):
    s, got = session()
    s.send("one")
    s.send("two")
    qtbot.waitUntil(lambda: done_count(got) == 2, timeout=10000)
    texts = [e.text_en for e in got if isinstance(e, AgentText)]
    assert [t.rsplit("\n", 1)[-1] for t in texts] == ["one", "two"]
    assert sum(isinstance(e, SessionStarted) for e in got) == 1  # same process served both turns


def test_resume_passes_conversation(qtbot, session):
    s, got = session(session_id="old-conv")
    s.send("hi")
    qtbot.waitUntil(lambda: done_count(got) == 1, timeout=10000)
    assert got[0] == SessionStarted(5, "old-conv")


def test_process_crash_emits_failed(qtbot, session):
    s, got = session(cmd=[sys.executable, "-c", "import sys; sys.exit(3)"])
    s.send("hi")
    qtbot.waitUntil(lambda: any(isinstance(e, AgentFailed) for e in got), timeout=10000)
    assert "3" in next(e for e in got if isinstance(e, AgentFailed)).message
    qtbot.waitUntil(lambda: not s.busy, timeout=5000)


def test_missing_binary_emits_failed(qtbot, session):
    s, got = session(cmd=[r"Z:\nope\agy.exe"])
    s.send("hi")
    qtbot.waitUntil(lambda: any(isinstance(e, AgentFailed) for e in got), timeout=5000)
    assert not s.busy


def test_stop_then_continue(qtbot, session):
    s, got = session()
    s.send("please hang")
    qtbot.waitUntil(lambda: any(isinstance(e, SessionStarted) for e in got), timeout=10000)
    s.stop_turn()
    qtbot.waitUntil(lambda: not s.busy, timeout=10000)
    assert Notice(5, "Stopped.") in got and not any(isinstance(e, AgentFailed) for e in got)
    s.send("after")  # a new process resumes the same conversation
    qtbot.waitUntil(lambda: done_count(got) >= 1 and any(
        isinstance(e, AgentText) and e.text_en.endswith("after") for e in got), timeout=10000)
    assert sum(isinstance(e, SessionStarted) for e in got) == 2


def test_not_busy_when_turn_done_arrives(qtbot, session):
    s, got = session()
    seen = []
    s.event.connect(lambda e: isinstance(e, TurnDone) and seen.append(s.busy))
    s.send("x")
    qtbot.waitUntil(lambda: bool(seen), timeout=10000)
    assert seen == [False]


def test_stop_keeps_queued_message(qtbot, session):
    s, got = session()
    s.send("please hang")
    qtbot.waitUntil(lambda: any(isinstance(e, SessionStarted) for e in got), timeout=10000)
    s.send("queued")
    s.stop_turn()
    qtbot.waitUntil(lambda: any(isinstance(e, AgentText) and e.text_en.endswith("queued") for e in got),
                    timeout=10000)
    assert Notice(5, "Stopped.") in got
    assert not any(isinstance(e, AgentFailed) for e in got)


def test_not_busy_when_failure_arrives(qtbot):
    from PySide6.QtCore import Qt
    s = AgySession(5, Path("."), None, command=[r"Z:\nope\agy.exe"])
    seen = []
    s.event.connect(lambda e: isinstance(e, AgentFailed) and seen.append(s.busy), Qt.DirectConnection)
    s.send("hi")
    qtbot.waitUntil(lambda: bool(seen), timeout=5000)
    assert seen == [False]
    s.close()
