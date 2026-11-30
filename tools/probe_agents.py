"""Record real agent events into test fixtures (Task 0.5). Runs the real CLIs and spends tokens.

Usage:  python tools/probe_agents.py agy      -> tests/fixtures/agy/<scenario>.jsonl (+ .stderr.txt, .meta.json)
        python tools/probe_agents.py claude   -> tests/fixtures/claude/<scenario>.jsonl (+ .meta.json)
All runs use the scratch folder E:\\Slack\\.probe (git-ignored). Nothing is auto-approved:
claude permission requests are recorded, then denied; agy runs with its own permission rules.
"""
import asyncio
import dataclasses
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / ".probe"
FIX = ROOT / "tests" / "fixtures"

# Unknown before the probe: the exact NDJSON user message agy expects. Tried in order; the first that yields a
# result line wins and is written into the .meta.json files.
AGY_INPUTS = [
    lambda t: {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": t}]}},
    lambda t: {"type": "user", "message": {"role": "user", "content": t}},
    lambda t: {"type": "user", "text": t},
]


def find_agy() -> str:
    return shutil.which("agy") or str(Path.home() / ".gemini" / "bin" / "agy.exe")


def write_meta(path: Path, meta: dict) -> None:
    path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- agy

def agy_run(name: str, prompt: str, conversation: str | None = None, stop: str | None = None,
            input_fmt: int | None = None, timeout: float = 300) -> dict:
    """Run one agy turn; stop = None | 'close_stdin' | 'ctrl_break' | 'kill' (after the first stdout line)."""
    out_dir = FIX / "agy"
    out_dir.mkdir(parents=True, exist_ok=True)
    formats = [input_fmt] if input_fmt is not None else range(len(AGY_INPUTS))
    for fmt in formats:
        cmd = [find_agy(), "-p", "--input-format", "stream-json", "--output-format", "stream-json"]
        if conversation:
            cmd += ["--conversation", conversation]
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        t0 = time.time()
        proc = subprocess.Popen(cmd, cwd=PROBE, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding="utf-8", creationflags=flags)
        lines: list[str] = []
        err: list[str] = []
        threading.Thread(target=lambda: err.extend(proc.stderr), daemon=True).start()
        proc.stdin.write(json.dumps(AGY_INPUTS[fmt](prompt)) + "\n")
        proc.stdin.flush()
        if stop is None:
            proc.stdin.close()
        stopped_at = None
        for line in proc.stdout:
            lines.append(line.rstrip("\n"))
            if stop and '"result"' in line and not proc.stdin.closed:
                proc.stdin.close()  # turn ended before we could stop it: let the process exit
            if stop and stopped_at is None and len(lines) >= 2 and not proc.stdin.closed:
                stopped_at = round(time.time() - t0, 2)
                if stop == "close_stdin":
                    proc.stdin.close()
                elif stop == "ctrl_break":
                    proc.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    proc.kill()
            if time.time() - t0 > timeout:
                proc.kill()
                break
        code = proc.wait(timeout=30)
        got_result = any('"result"' in l for l in lines)
        if got_result or stop or fmt == formats[-1]:
            (out_dir / f"{name}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
            (out_dir / f"{name}.stderr.txt").write_text("".join(err), encoding="utf-8")
            meta = {"cmd": cmd[1:], "input_format_index": fmt, "input_example": AGY_INPUTS[fmt](prompt),
                    "exit_code": code, "seconds": round(time.time() - t0, 2), "stop": stop,
                    "stopped_after_s": stopped_at, "got_result_line": got_result, "lines": len(lines)}
            write_meta(out_dir / f"{name}.meta.json", meta)
            print(f"agy {name}: exit {code}, {len(lines)} lines, result={got_result}, input format #{fmt}")
            return meta
    raise AssertionError("unreachable")


def find_key(lines_path: Path, *keys: str) -> str | None:
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in keys and isinstance(v, str) and v:
                    return v
                if (r := walk(v)) is not None:
                    return r
        elif isinstance(o, list):
            for v in o:
                if (r := walk(v)) is not None:
                    return r
        return None

    for line in lines_path.read_text(encoding="utf-8").splitlines():
        try:
            if (r := walk(json.loads(line))) is not None:
                return r
        except ValueError:
            pass
    return None


def probe_agy() -> None:
    first = agy_run("simple_reply", "Reply with exactly one word: pong")
    fmt = first["input_format_index"]
    conv = find_key(FIX / "agy" / "simple_reply.jsonl", "conversation_id", "conversationId")
    print(f"conversation id: {conv}")
    if conv:
        agy_run("resume", "What exact word did you reply with last time?", conversation=conv, input_fmt=fmt)
    agy_run("tool_call", "List the files in the current folder. Use a tool, do not guess.", input_fmt=fmt)
    agy_run("permission_soft_deny", "Create a file named probe_written.txt containing the text hi.", input_fmt=fmt)
    for how in ("close_stdin", "ctrl_break", "kill"):
        agy_run(f"interrupted_{how}", "Count from 1 to 300, one number per line, no tools.", stop=how, input_fmt=fmt)
        conv_i = find_key(FIX / "agy" / f"interrupted_{how}.jsonl", "conversation_id", "conversationId")
        if conv_i:
            agy_run(f"after_interrupted_{how}", "What was the last number you wrote?", conversation=conv_i,
                    input_fmt=fmt)


# ---------------------------------------------------------------- claude

def to_json(o):
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return {"_type": type(o).__name__, **{f.name: to_json(getattr(o, f.name)) for f in dataclasses.fields(o)}}
    if isinstance(o, dict):
        return {str(k): to_json(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [to_json(v) for v in o]
    if isinstance(o, (str, int, float, bool)) or o is None:
        return o
    return repr(o)


async def claude_run(name: str, prompt: str, resume: str | None = None, interrupt: bool = False) -> str | None:
    import claude_agent_sdk as sdk

    out_dir = FIX / "claude"
    out_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []
    asked: list[dict] = []

    async def can_use_tool(tool_name, tool_input, context):
        asked.append({"tool": tool_name, "input": to_json(tool_input), "context": to_json(context)})
        records.append({"_type": "CanUseToolCall", "tool": tool_name, "input": to_json(tool_input)})
        if tool_name in ("Read", "Glob", "Grep", "LS"):
            return sdk.PermissionResultAllow()
        return sdk.PermissionResultDeny(message="Denied by probe")

    options = sdk.ClaudeAgentOptions(
        cwd=str(PROBE), resume=resume, can_use_tool=can_use_tool,
        system_prompt={"type": "preset", "preset": "claude_code",
                       "append": "Always respond in English. Ask questions in plain text."},
        disallowed_tools=["AskUserQuestion", "ExitPlanMode"],
    )
    t0 = time.time()
    session_id = None
    error = None
    try:
        async with sdk.ClaudeSDKClient(options=options) as client:
            await client.query(prompt)
            async for msg in client.receive_response():
                rec = to_json(msg)
                rec["_t"] = round(time.time() - t0, 2)
                records.append(rec)
                session_id = session_id or getattr(msg, "session_id", None) or (
                    getattr(msg, "data", {}) or {}).get("session_id")
                if interrupt and len(records) == 2:
                    await client.interrupt()
    except Exception as e:  # recorded, not hidden: this is what the panel must survive
        error = f"{type(e).__name__}: {e}"
    with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    write_meta(out_dir / f"{name}.meta.json", {"prompt": prompt, "resume": resume, "session_id": session_id,
                                               "permission_calls": asked, "error": error,
                                               "seconds": round(time.time() - t0, 2)})
    print(f"claude {name}: {len(records)} messages, session {session_id}, error={error}")
    return session_id


async def probe_claude() -> None:
    sid = await claude_run("simple_reply", "Reply with exactly one word: pong")
    if sid:
        await claude_run("resume", "What exact word did you reply with last time?", resume=sid)
    await claude_run("tool_call", "List the files in the current folder. Use a tool, do not guess.")
    await claude_run("permission_request", "Create a file named probe_written.txt containing the text hi.")
    await claude_run("interrupted", "Count from 1 to 300, one number per line, no tools.", interrupt=True)


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ("agy", "claude"):
        print(__doc__)
        return 2
    PROBE.mkdir(exist_ok=True)
    (PROBE / "readme.txt").write_text("Probe folder for Agent Panel.\n", encoding="utf-8")
    if sys.argv[1] == "agy":
        probe_agy()
    else:
        asyncio.run(probe_claude())
    return 0


if __name__ == "__main__":
    sys.exit(main())
