"""Import probe (import-sessions plan, Task 0). Only READS agent folders; the SDK and agy turns spend a few tokens.

Usage:  python tools/probe_import.py claude    -> (a) 3-turn SDK session in .probe, (b) its JSONL fields, (c) where
                                                   the Claude Desktop Code tab keeps sessions
        python tools/probe_import.py desktop   -> (d) resume via SDK a Code-tab session made on the .probe folder
        python tools/probe_import.py agy       -> (e)(f)(g) Antigravity conversation files, (h) continue an IDE
                                                   conversation with agy --conversation
Raw output goes to E:\\Slack\\.probe\\import (git-ignored). Raw fixture copies (from .probe sessions only) go to
.probe/import/fixtures; trim them before copying to tests/fixtures/import/. A summary is printed at the end: paste it to Claude. Manual steps are printed too.
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from probe_agents import PROBE, find_agy, to_json

OUT = PROBE / "import"
# raw copies hold account ids and prompts: trim them before they go to tests/fixtures/import
FIX_IMPORT = OUT / "fixtures"
summary: list[str] = []
WORD_DESKTOP, WORD_AGY = "plum", "papaya"


def note(line: str) -> None:
    summary.append(line)
    print(line)


def claude_home() -> Path:
    return Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else Path.home() / ".claude"


def probe_project_dirs() -> list[Path]:
    """Folders of ~/.claude/projects that hold .probe sessions (found by the cwd field, not by guessing the name)."""
    hits = []
    for d in (claude_home() / "projects").iterdir():
        if d.is_dir() and "probe" in d.name.lower():
            hits.append(d)
    return hits


def read_lines(path: Path) -> list[dict]:
    out = []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def field_report(tag: str, path: Path) -> None:
    rows = read_lines(path)
    types = Counter(r.get("type") for r in rows)
    note(f"({tag}) {path.parent.name}/{path.name}: {len(rows)} lines, types {dict(types)}")
    keys: dict[str, set] = {}
    blocks: Counter = Counter()
    for r in rows:
        keys.setdefault(str(r.get("type")), set()).update(r.keys())
        content = (r.get("message") or {}).get("content")
        if isinstance(content, list):
            blocks.update(f"{r.get('type')}:{b.get('type')}" for b in content if isinstance(b, dict))
        elif isinstance(content, str):
            blocks[f"{r.get('type')}:str"] += 1
    for t, ks in keys.items():
        note(f"({tag}) keys of '{t}': {sorted(ks)}")
    note(f"({tag}) content blocks: {dict(blocks)}")
    for k in ("cwd", "entrypoint", "version", "isSidechain", "isMeta", "userType", "gitBranch"):
        vals = Counter(json.dumps(r.get(k), ensure_ascii=False) for r in rows if k in r)
        if vals:
            note(f"({tag}) {k}: {dict(vals)}")
    for r in rows:
        if r.get("type") == "summary":
            note(f"({tag}) summary line: {json.dumps(r, ensure_ascii=False)[:300]}")
        if r.get("type") not in ("user", "assistant", "summary"):
            note(f"({tag}) other line: {json.dumps(r, ensure_ascii=False)[:200]}")


# ---------------------------------------------------------------- claude

def options(**kw):
    import claude_agent_sdk as sdk

    async def can_use_tool(tool_name, tool_input, context):
        if tool_name in ("Read", "Glob", "Grep", "LS"):
            return sdk.PermissionResultAllow(updated_input=tool_input)
        return sdk.PermissionResultDeny(message="Denied by probe")

    return sdk.ClaudeAgentOptions(cwd=str(PROBE), setting_sources=["project", "local"], can_use_tool=can_use_tool,
                                  disallowed_tools=["AskUserQuestion", "ExitPlanMode"], **kw)


async def turn(client, text: str, rec: list) -> tuple[str | None, str]:
    import claude_agent_sdk as sdk

    await client.query(text)
    sid, reply = None, ""
    async for msg in client.receive_response():
        rec.append(to_json(msg))
        if isinstance(msg, sdk.AssistantMessage):
            reply += "".join(b.text for b in msg.content if isinstance(b, sdk.TextBlock))
        if isinstance(msg, sdk.ResultMessage):
            sid = msg.session_id
    return sid, reply


def find_session_file(sid: str) -> Path | None:
    hits = list((claude_home() / "projects").glob(f"*/{sid}.jsonl"))
    return hits[0] if hits else None


def desktop_search() -> None:
    """(c) Where the Code tab of Claude Desktop keeps sessions: names and counts only, no content is read."""
    roots = [Path(os.environ.get(v, "")) / n for v in ("APPDATA", "LOCALAPPDATA") for n in ("Claude", "AnthropicClaude")]
    for root in roots:
        if not root.is_dir():
            note(f"(c) {root}: not there")
            continue
        jsonl = list(root.rglob("*.jsonl"))
        dirs = sorted({str(p.relative_to(root)) for p in root.rglob("*")
                       if p.is_dir() and any(w in p.name.lower() for w in ("session", "claude-code", "transcript"))})
        note(f"(c) {root}: {len(jsonl)} .jsonl files; dirs named like sessions: {dirs[:15]}")
        for p in sorted({j.parent for j in jsonl})[:10]:
            note(f"(c)   jsonl folder: {p.relative_to(root)} ({len(list(p.glob('*.jsonl')))} files)")
    ent: Counter = Counter()
    for f in (claude_home() / "projects").glob("*/*.jsonl"):
        with f.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    e = json.loads(line).get("entrypoint")
                except ValueError:
                    continue
                if e:
                    ent[e] += 1
                    break
    note(f"(c) entrypoint of sessions in {claude_home() / 'projects'}: {dict(ent)}")


async def probe_claude() -> None:
    import claude_agent_sdk as sdk

    (PROBE / "note.txt").write_text("banana split\nsecond line\n", encoding="utf-8")
    rec: list = []
    sid = None
    async with sdk.ClaudeSDKClient(options=options()) as client:
        for text in ("Remember the word kiwi. Reply with exactly one word: ok",
                     "Read the file note.txt with the Read tool and reply with its first word only.",
                     "Отвечай по-русски одним словом: какое слово я просил запомнить?"):
            s, reply = await turn(client, text, rec)
            sid = sid or s
            note(f"(a) turn: session {s}, reply {reply.strip()[:60]!r}")
    (OUT / "a_sdk.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rec) + "\n",
                                     encoding="utf-8")
    (OUT / "claude_sid.txt").write_text(sid or "", encoding="utf-8")
    path = find_session_file(sid or "")
    note(f"(b) CLAUDE_CONFIG_DIR={os.environ.get('CLAUDE_CONFIG_DIR')!r}; cwd {PROBE} -> "
         f"{path.parent.name if path else 'transcript NOT found'}")
    if path:
        field_report("b", path)
        sub = list(path.parent.glob(f"{sid}/**/*.jsonl")) + list(path.parent.glob("agent-*.jsonl"))
        note(f"(b) subagent files next to it: {[str(p.relative_to(path.parent)) for p in sub][:5]}")
        dst = FIX_IMPORT / "claude"
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dst / "three_turns.jsonl")
        note(f"(b) fixture: {dst / 'three_turns.jsonl'}")
    desktop_search()
    note("\nManual (d): open Claude Desktop -> Code tab -> new session on the folder E:\\Slack\\.probe.\n"
         f"   Type: Remember the word {WORD_DESKTOP}. Reply ok   -> wait for the answer, close the session, then run:\n"
         "   .venv\\Scripts\\python tools\\probe_import.py desktop")


async def probe_desktop() -> None:
    import claude_agent_sdk as sdk

    ours = (OUT / "claude_sid.txt").read_text(encoding="utf-8").strip() if (OUT / "claude_sid.txt").exists() else ""
    files = [f for d in probe_project_dirs() for f in d.glob("*.jsonl") if f.stem != ours]
    files = [f for f in files if WORD_DESKTOP in f.read_text(encoding="utf-8", errors="replace")]
    if not files:
        note(f"(d) no .probe session with the word {WORD_DESKTOP} in {claude_home() / 'projects'} — "
             "the Code tab keeps sessions elsewhere (see (c)) or the step was not done")
        desktop_search()
        return
    path = max(files, key=lambda f: f.stat().st_mtime)
    note(f"(d) Code-tab session file: {path.parent.name}/{path.name}")
    field_report("d", path)
    dst = FIX_IMPORT / "claude"
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dst / "desktop.jsonl")
    rec: list = []
    try:
        async with sdk.ClaudeSDKClient(options=options(resume=path.stem)) as client:
            s, reply = await turn(client, "What word did I ask you to remember? Reply with that one word.", rec)
        note(f"(d) SDK resume: session {s} (file {path.stem}), reply {reply.strip()!r} -> "
             f"{'REMEMBERS' if WORD_DESKTOP in reply.lower() else 'does NOT remember'}")
    except Exception as e:
        note(f"(d) SDK resume FAILED: {type(e).__name__}: {e}")


# ---------------------------------------------------------------- agy

def sniff(path: Path) -> str:
    head = path.read_bytes()[:64]
    try:
        json.loads(path.read_text(encoding="utf-8"))
        kind = "json"
    except (ValueError, UnicodeDecodeError):
        kind = "jsonl?" if head[:1] == b"{" else "binary"
    return f"{kind}, {path.stat().st_size} bytes, head {head[:24].hex()}"


def contains(path: Path, needle: str) -> str:
    raw = path.read_bytes()
    found = [enc for enc in ("utf-8", "utf-16-le") if needle.encode(enc) in raw]
    if not found:
        import gzip
        import zlib
        for name, fn in (("gzip", gzip.decompress), ("zlib", zlib.decompress)):
            try:
                if needle.encode() in fn(raw):
                    found.append(name)
            except Exception:
                pass
    return ",".join(found)


def probe_agy() -> None:
    gem = Path.home() / ".gemini"
    newest: list[Path] = []
    for sub in ("antigravity", "antigravity-cli", "antigravity-ide"):
        conv = gem / sub / "conversations"
        if not conv.is_dir():
            note(f"(e) {conv}: not there")
            continue
        files = [p for p in conv.rglob("*") if p.is_file()]
        exts = Counter(p.suffix or "(none)" for p in files)
        note(f"(e) {conv}: {len(files)} files, extensions {dict(exts)}")
        newest += sorted(files, key=lambda p: p.stat().st_mtime)[-5:]
    hits = [p for p in newest if contains(p, WORD_AGY)]
    if not hits:
        hits = [p for sub in ("antigravity", "antigravity-cli", "antigravity-ide")
                for p in (gem / sub).rglob("*") if p.is_file() and p.stat().st_mtime > time.time() - 6 * 3600
                and contains(p, WORD_AGY)]
    note(f"(g) files with the word {WORD_AGY!r}: "
         f"{[(str(p.relative_to(gem)), contains(p, WORD_AGY), sniff(p)) for p in hits][:10]}")
    conv_file = next((p for p in hits if p.parent.name == "conversations"), None) \
        or max(newest, key=lambda p: p.stat().st_mtime, default=None)
    if not conv_file:
        note("(e) no conversation files found")
        return
    cid = conv_file.stem
    note(f"(e) IDE conversation: {conv_file.relative_to(gem)} -> {sniff(conv_file)}")
    for needle in ("Slack\\.probe", "Slack/.probe", "Slack\\\\.probe", ".probe"):
        c = contains(conv_file, needle)
        if c:
            note(f"(f) folder text {needle!r} found in the conversation file ({c})")
            break
    else:
        note("(f) the .probe folder is NOT written in the conversation file as plain text")
    for sub in ("antigravity", "antigravity-cli", "antigravity-ide"):
        brain = gem / sub / "brain" / cid
        if brain.is_dir():
            items = [p for p in brain.rglob("*") if p.is_file()]
            note(f"(f) {brain.relative_to(gem)}: {[(str(p.relative_to(brain)), sniff(p)) for p in items][:15]}")
            for p in items:
                if contains(p, ".probe"):
                    note(f"(f)   folder named in {p.name}")
    dst = FIX_IMPORT / "agy"
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(conv_file, dst / conv_file.name)
    for sub in ("antigravity", "antigravity-cli", "antigravity-ide"):
        brain = gem / sub / "brain" / cid
        if brain.is_dir():
            shutil.copytree(brain, dst / "brain" / cid, dirs_exist_ok=True)
    note(f"(e) fixture copied to {dst} (check it holds nothing but the .probe talk before committing)")
    # (h) continue the IDE conversation from the CLI
    cmd = [find_agy(), "-p=", "--input-format", "stream-json", "--output-format", "stream-json", "--conversation", cid]
    proc = subprocess.run(cmd, cwd=PROBE, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=300, input=json.dumps({"event": "user", "message": {
                              "role": "user", "content": "What word did I ask you to remember? Reply with that one word."}}) + "\n")
    (OUT / "h_agy.jsonl").write_text(proc.stdout, encoding="utf-8")
    (OUT / "h_agy.stderr.txt").write_text(proc.stderr, encoding="utf-8")
    text = ""
    for line in proc.stdout.splitlines():
        try:
            su = json.loads(line).get("step_update") or {}
        except ValueError:
            continue
        if su.get("step_type") == "agent_response":
            text += su.get("text_delta") or ""
    note(f"(h) agy --conversation {cid}: exit {proc.returncode}, reply {text.strip()[:80]!r} -> "
         f"{'REMEMBERS' if WORD_AGY in text.lower() else 'does NOT remember'}; stderr {proc.stderr.strip()[-200:]!r}")


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in ("claude", "desktop", "agy"):
        print(__doc__)
        print(f"Before 'agy': open Antigravity IDE on the folder E:\\Slack\\.probe, new conversation, type:\n"
              f"   Remember the word {WORD_AGY}. Reply ok   -> wait for the answer, close the IDE.")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    {"claude": lambda: asyncio.run(probe_claude()), "desktop": lambda: asyncio.run(probe_desktop()),
     "agy": probe_agy}[sys.argv[1]]()
    print("\n==== SUMMARY ====\n" + "\n".join(summary))
    (OUT / f"summary_{sys.argv[1]}.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
