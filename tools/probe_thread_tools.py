"""Thread tools probe (thread-tools plan, Task 0). Runs the real CLIs and spends tokens.

Usage:  python tools/probe_thread_tools.py claude   -> (a) uuids, (b) edit = fork + rewind, (c) server info, (d) tasks
        python tools/probe_thread_tools.py agy      -> (f)(g) agy --help and init output
Raw output goes to E:\\Slack\\.probe\\thread-tools (git-ignored); task messages also to
tests/fixtures/claude/background_tasks.jsonl (Task 4 tests read it). Summary is printed at the end: paste it to Claude.
Manual steps (e) and (f, interactive) are printed at the end too.
"""
import asyncio
import json
import subprocess
import sys
import time
import uuid as uuidlib
from pathlib import Path

from probe_agents import FIX, PROBE, find_agy, to_json

OUT = PROBE / "thread-tools"
summary: list[str] = []
SAFE_TOOLS = {"Agent", "Task", "Read", "Glob", "Grep", "LS", "BashOutput", "TaskOutput", "TaskStop", "KillShell",
              "Monitor"}


def note(line: str) -> None:
    summary.append(line)
    print(line)


def dump(name: str, records: list) -> None:
    with (OUT / f"{name}.jsonl").open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- claude

def options(**kw):
    import claude_agent_sdk as sdk

    async def can_use_tool(tool_name, tool_input, context):
        # Probe folder only: subagents, reads and a harmless `ping` may run, everything else is denied.
        if tool_name in SAFE_TOOLS or (tool_name == "Bash" and str(tool_input.get("command", "")).startswith("ping")):
            return sdk.PermissionResultAllow(updated_input=tool_input)
        return sdk.PermissionResultDeny(message="Denied by probe")

    return sdk.ClaudeAgentOptions(cwd=str(PROBE), setting_sources=["project", "local"], can_use_tool=can_use_tool,
                                  disallowed_tools=["AskUserQuestion", "ExitPlanMode"], **kw)


def user_msg(text: str, uid: str) -> dict:
    return {"type": "user", "uuid": uid, "message": {"role": "user", "content": text}, "parent_tool_use_id": None}


async def one(msg: dict):
    yield msg


async def turn(client, text: str, records: list) -> dict:
    """One turn with our own prompt uuid; returns the uuids seen."""
    import claude_agent_sdk as sdk

    uid = str(uuidlib.uuid4())
    await client.query(one(user_msg(text, uid)))
    seen = {"prompt_uuid": uid, "user_uuids": [], "assistant_uuids": [], "text": "", "session_id": None,
            "result_user_message_uuid": None}
    async for msg in client.receive_response():
        records.append(to_json(msg))
        if isinstance(msg, sdk.SystemMessage) and msg.subtype == "init":
            seen["session_id"] = msg.data.get("session_id")
        if isinstance(msg, sdk.UserMessage):
            seen["user_uuids"].append(msg.uuid)
        if isinstance(msg, sdk.AssistantMessage):
            seen["assistant_uuids"].append(msg.uuid)
            seen["text"] += "".join(b.text for b in msg.content if isinstance(b, sdk.TextBlock))
            seen["session_id"] = seen["session_id"] or msg.session_id
        if isinstance(msg, sdk.ResultMessage):
            seen["result_user_message_uuid"] = msg.user_message_uuid
            seen["session_id"] = seen["session_id"] or msg.session_id
    return seen


def transcript_has(session_id: str, needle: str) -> str:
    hits = list((Path.home() / ".claude" / "projects").glob(f"*/{session_id}.jsonl"))
    if not hits:
        return "transcript not found"
    return f"{hits[0].name}: {'contains' if needle in hits[0].read_text(encoding='utf-8') else 'does NOT contain'}"


async def probe_claude() -> None:
    import claude_agent_sdk as sdk

    # (a) three turns, (c) server info
    rec: list = []
    turns = []
    async with sdk.ClaudeSDKClient(options=options()) as client:
        info = await client.get_server_info()
        (OUT / "server_info.json").write_text(json.dumps(to_json(info), indent=2, ensure_ascii=False),
                                              encoding="utf-8")
        keys = sorted((info or {}).keys())
        cmds = (info or {}).get("commands") or []
        note(f"(c) server_info keys: {keys}")
        note(f"(c) commands: {len(cmds)}; first two: {json.dumps(to_json(cmds[:2]), ensure_ascii=False)[:400]}")
        for k in keys:
            if k != "commands" and isinstance(info[k], list):
                note(f"(c) list '{k}': {len(info[k])}; first: {json.dumps(to_json(info[k][:1]), ensure_ascii=False)[:300]}")
        for text in ("Remember the word kiwi. Reply with exactly one word: ok",
                     "Also remember the word mango. Reply with exactly one word: ok",
                     "Reply with exactly one word: done"):
            turns.append(await turn(client, text, rec))
    dump("a_three_turns", rec)
    sid = turns[0]["session_id"]
    for i, t in enumerate(turns, 1):
        note(f"(a) turn {i}: session {t['session_id']}, prompt uuid {t['prompt_uuid']}, "
             f"replayed user uuids {t['user_uuids']}, assistant uuids {t['assistant_uuids']}, "
             f"result.user_message_uuid {t['result_user_message_uuid']}, reply {t['text'][:40]!r}")
    note(f"(a) our prompt uuid in transcript: {transcript_has(sid, turns[1]['prompt_uuid'])}")

    # (b) fork at the end of turn 1, drop turn 2
    at, drop = turns[0]["assistant_uuids"][-1], turns[1]["prompt_uuid"]
    rec = []
    try:
        async with sdk.ClaudeSDKClient(options=options(resume=sid, resume_session_at=at, fork_session=True,
                                                       resume_drops_turn=drop)) as client:
            t = await turn(client, "List every word I asked you to remember, comma separated. Nothing else.", rec)
        note(f"(b) fork: new session {t['session_id']} (old {sid}), reply {t['text']!r} "
             f"-> {'mango FORGOTTEN' if 'mango' not in t['text'].lower() else 'mango REMEMBERED'}")
        fork_sid = t["session_id"]
        rec2: list = []
        async with sdk.ClaudeSDKClient(options=options(resume=sid)) as client:
            t2 = await turn(client, "List every word I asked you to remember, comma separated. Nothing else.", rec2)
        dump("b_old_session_after_fork", rec2)
        note(f"(b) old session still intact: reply {t2['text']!r}")
        note(f"(b) forked transcript has old turn-2 prompt: {transcript_has(fork_sid, drop)}")
    except Exception as e:
        note(f"(b) fork FAILED: {type(e).__name__}: {e}")
    dump("b_fork", rec)

    # (b2) fork at turn 1 with the first prompt dropped: what does "edit the first message" need?
    rec = []
    try:
        async with sdk.ClaudeSDKClient(options=options(resume=sid, resume_session_at=turns[0]["prompt_uuid"],
                                                       fork_session=True)) as client:
            t = await turn(client, "List every word I asked you to remember, comma separated. Nothing else.", rec)
        note(f"(b2) fork at turn-1 prompt uuid: reply {t['text']!r}")
    except Exception as e:
        note(f"(b2) fork at prompt FAILED: {type(e).__name__}: {e}")
    dump("b2_fork_at_prompt", rec)

    # (d) background command and subagent
    rec = []
    stopped = []
    async with sdk.ClaudeSDKClient(options=options()) as client:
        await client.query(one(user_msg(
            "Do two things. 1) Run `ping -n 60 127.0.0.1` with the Bash tool in the background "
            "(run_in_background: true). 2) Launch one subagent with the Agent tool that lists the files in the "
            "current folder and reports how many there are. Then reply: started.", str(uuidlib.uuid4()))))
        t0 = time.time()

        async def read():
            async for msg in client.receive_messages():
                r = to_json(msg)
                r["_t"] = round(time.time() - t0, 1)
                rec.append(r)
                if isinstance(msg, sdk.TaskStartedMessage) and msg.task_type == "local_bash" and not stopped:
                    stopped.append(msg.task_id)
                    await asyncio.sleep(3)
                    try:
                        await client.stop_task(msg.task_id)
                        note(f"(d) stop_task({msg.task_id}) sent at {round(time.time() - t0, 1)}s")
                    except Exception as e:
                        note(f"(d) stop_task FAILED: {type(e).__name__}: {e}")

        try:
            await asyncio.wait_for(read(), timeout=150)
        except asyncio.TimeoutError:
            pass
    dump("d_background", rec)
    task_recs = [r for r in rec if r.get("_type", "").startswith("Task")]
    dump_path = FIX / "claude" / "background_tasks.jsonl"
    dump_path.parent.mkdir(parents=True, exist_ok=True)
    with dump_path.open("w", encoding="utf-8") as f:
        for r in task_recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for r in task_recs:
        note(f"(d) {r['_t']}s {r['_type']}: " + json.dumps({k: v for k, v in r.items()
                                                             if k not in ('data', '_type', '_t', 'usage')},
                                                            ensure_ascii=False)[:300])
    note(f"(d) results seen: {sum(r.get('_type') == 'ResultMessage' for r in rec)}")
    note(f"\nManual (e): wt.exe -d {PROBE} claude --resume {sid}\n"
         "   in the terminal: 'Remember the word plum. Reply ok', then close the terminal and run:\n"
         f"   python tools/probe_thread_tools.py after-terminal {sid}")


async def after_terminal(sid: str) -> None:
    import claude_agent_sdk as sdk

    rec: list = []
    async with sdk.ClaudeSDKClient(options=options(resume=sid)) as client:
        t = await turn(client, "List every word I asked you to remember, comma separated. Nothing else.", rec)
    dump("e_after_terminal", rec)
    note(f"(e) after terminal: session {t['session_id']} (was {sid}), reply {t['text']!r} "
         f"-> {'plum SEEN' if 'plum' in t['text'].lower() else 'plum NOT seen'}")


# ---------------------------------------------------------------- agy

def agy_plain(args: list[str], name: str) -> None:
    r = subprocess.run([find_agy(), *args], cwd=PROBE, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    text = f"exit {r.returncode}\n--- stdout\n{r.stdout}\n--- stderr\n{r.stderr}"
    (OUT / f"{name}.txt").write_text(text, encoding="utf-8")
    note(f"agy {' '.join(args)}: exit {r.returncode}")
    print(text)


def probe_agy() -> None:
    agy_plain(["--version"], "agy_version")
    agy_plain(["--help"], "agy_help")
    for line in (OUT / "agy_help.txt").read_text(encoding="utf-8").splitlines():
        if any(w in line.lower() for w in ("conversation", "resume", "continue", "interactive", "command", "/")):
            note(f"(f/g) help: {line.strip()}")
    note("\nManual (f): in a terminal, cd E:\\Slack\\.probe and run  agy --conversation <id from an earlier agy turn>\n"
         "   (no -p). Does it open an interactive chat that remembers the conversation?\n"
         "Manual (g): in that interactive agy, type /  — is there a list of commands? Write down what you see.")


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in ("agy", "claude", "after-terminal"):
        print(__doc__)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] == "agy":
        probe_agy()
    elif sys.argv[1] == "claude":
        asyncio.run(probe_claude())
    else:
        asyncio.run(after_terminal(sys.argv[2]))
    print("\n==== SUMMARY ====\n" + "\n".join(summary))
    (OUT / f"summary_{sys.argv[1]}.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
