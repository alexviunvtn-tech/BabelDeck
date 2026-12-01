"""Model and effort probe (thread-model-effort plan, Task 0). Runs the real CLIs and spends tokens.

Usage:  python tools/probe_models.py agy [MODEL_A MODEL_B]   (models default to the first two from `agy models`)
        python tools/probe_models.py claude
Raw output goes to E:\\Slack\\.probe\\model-probe (git-ignored); `agy models` output also to
tests/fixtures/agy/models.txt (the parser test reads it). Summary is printed at the end: paste it to Claude.
"""
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

from probe_agents import FIX, PROBE, find_agy, find_key, to_json

OUT = PROBE / "model-probe"
REMEMBER = "Remember this word: kiwi. Reply with exactly one word: ok"
RECALL = "What word did I ask you to remember? Reply with that one word."
summary: list[str] = []


def note(line: str) -> None:
    summary.append(line)
    print(line)


# ---------------------------------------------------------------- agy

def agy_plain(args: list[str], name: str) -> str:
    r = subprocess.run([find_agy(), *args], cwd=PROBE, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    (OUT / f"{name}.txt").write_text(f"exit {r.returncode}\n--- stdout\n{r.stdout}\n--- stderr\n{r.stderr}",
                                     encoding="utf-8")
    note(f"agy {' '.join(args)}: exit {r.returncode}")
    return r.stdout


def agy_turn(name: str, prompt: str, extra: list[str], conversation: str | None = None) -> str | None:
    cmd = [find_agy(), "-p=", "--input-format", "stream-json", "--output-format", "stream-json", *extra]
    if conversation:
        cmd += ["--conversation", conversation]
    t0 = time.time()
    proc = subprocess.Popen(cmd, cwd=PROBE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace")
    proc.stdin.write(json.dumps({"event": "user", "message": {"role": "user", "content": prompt}}) + "\n")
    proc.stdin.close()
    lines, first_at = [], None
    for line in proc.stdout:
        first_at = first_at or round(time.time() - t0, 1)
        lines.append(line.rstrip("\n"))
    err = proc.stderr.read()
    code = proc.wait(timeout=30)
    path = OUT / f"{name}.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (OUT / f"{name}.stderr.txt").write_text(err, encoding="utf-8")
    texts = []
    for l in lines:
        try:
            su = json.loads(l).get("step_update") or {}
        except ValueError:
            continue
        if su.get("step_type") == "agent_response":
            texts.append(su.get("text_delta") or "")
    note(f"agy {name}: args {extra} conv={bool(conversation)} exit {code}, first line {first_at}s, "
         f"total {round(time.time() - t0, 1)}s, reply {''.join(texts).strip()[:80]!r}, stderr {err.strip()[-200:]!r}")
    return find_key(path, "conversation_id")


def probe_agy(models: list[str]) -> None:
    agy_plain(["--version"], "agy_version")
    agy_plain(["--help"], "agy_help")
    raw = agy_plain(["models"], "agy_models")
    (FIX / "agy" / "models.txt").write_text(raw, encoding="utf-8")
    print("---- agy models ----\n" + raw + "--------------------")
    if len(models) < 2:  # guess: first word of the first two lines that look like slugs
        models = [l.split()[0] for l in raw.splitlines() if l.strip() and l.split()[0][0].isalnum()][:2]
        note(f"guessed models: {models} (if wrong, rerun: python tools/probe_models.py agy MODEL_A MODEL_B)")
    if len(models) < 2:
        note("need two models, stopping")
        return
    a, b = models[:2]
    # Probe run 1 showed: `--model gemini-4-neon-high --effort low|max` -> "conflicts with --effort".
    # So the switch is tested by model alone; effort combinations are checked separately (fail fast, ~4 s).
    conv = agy_turn("agy_turn1", REMEMBER, ["--model", a])
    note(f"conversation id: {conv}")
    if conv:
        agy_turn("agy_turn2_switched", RECALL, ["--model", b], conversation=conv)
    agy_turn("agy_unknown_model", "Reply with exactly one word: pong", ["--model", "no-such-model-xyz"])
    family = a.rsplit("-", 1)[0]
    for extra in (["--model", a, "--effort", a.rsplit("-", 1)[1]],  # same effort as the slug suffix
                  ["--model", family, "--effort", "high"],  # family without suffix
                  ["--model", family],  # family, Default effort
                  ["--effort", "high"],  # effort without model
                  ["--model", "gemini-pro-orchestrator", "--effort", "high"]):  # slug without effort suffix
        agy_turn("agy_effort_" + "_".join(extra[1::2]), "Reply with exactly one word: pong", extra)


# ---------------------------------------------------------------- claude

async def claude_turn(name: str, prompt: str, model: str | None, effort: str | None,
                      resume: str | None = None) -> tuple[str | None, str | None]:
    import claude_agent_sdk as sdk

    kw = {k: v for k, v in (("model", model), ("effort", effort)) if v}
    options = sdk.ClaudeAgentOptions(cwd=str(PROBE), resume=resume, setting_sources=["project", "local"],
                                     disallowed_tools=["AskUserQuestion", "ExitPlanMode"], **kw)
    t0 = time.time()
    records, sid, init_model, reply_models, text, error = [], None, None, set(), [], None
    try:
        async with sdk.ClaudeSDKClient(options=options) as client:
            await client.query(prompt)
            async for msg in client.receive_response():
                records.append(to_json(msg))
                if isinstance(msg, sdk.SystemMessage) and msg.subtype == "init":
                    sid, init_model = msg.data.get("session_id"), msg.data.get("model")
                if isinstance(msg, sdk.AssistantMessage):
                    reply_models.add(getattr(msg, "model", None))
                    text += [b.text for b in msg.content if isinstance(b, sdk.TextBlock)]
                if isinstance(msg, sdk.ResultMessage) and msg.is_error:
                    error = "; ".join(msg.errors or []) or msg.result
    except Exception as e:
        error = f"{type(e).__name__}: {e}"
    with (OUT / f"{name}.jsonl").open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    note(f"claude {name}: model={model} effort={effort} resume={bool(resume)} -> init model {init_model}, "
         f"reply model {sorted(map(str, reply_models))}, {round(time.time() - t0, 1)}s, "
         f"reply {''.join(text).strip()[:80]!r}, error {error!r}")
    return sid, init_model


async def probe_claude() -> None:
    sid, _ = await claude_turn("claude_turn1", REMEMBER, "sonnet", "low")
    full = None
    if sid:
        _, full = await claude_turn("claude_turn2_switched", RECALL, "opus", "high", resume=sid)
    await claude_turn("claude_haiku", "Reply with exactly one word: pong", "haiku", None)
    if full:
        await claude_turn("claude_full_name", "Reply with exactly one word: pong", full, "xhigh")
    await claude_turn("claude_unknown_model", "Reply with exactly one word: pong", "no-such-model-xyz", None)


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in ("agy", "claude"):
        print(__doc__)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] == "agy":
        probe_agy(sys.argv[2:])
    else:
        asyncio.run(probe_claude())
    print("\n==== SUMMARY ====\n" + "\n".join(summary))
    (OUT / f"summary_{sys.argv[1]}.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
