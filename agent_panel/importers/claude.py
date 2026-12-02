"""Claude Code sessions: <config dir>/projects/<cwd with : \\ . as ->/<session id>.jsonl.
The Code tab of Claude Desktop writes there too (Docs/import-probe.md)."""
import json
import os
from datetime import datetime
from pathlib import Path

from ..agents.events import tool_summary
from . import FoundSession, ImportedMessage

BROKEN = "Some lines of this session could not be read."
OPEN_SECONDS = 120


def claude_roots(env=os.environ) -> list[Path]:
    base = env.get("CLAUDE_CONFIG_DIR")
    return [Path(base) if base else Path.home() / ".claude"]


def _parse(path: Path) -> tuple[list[ImportedMessage], int, str, str]:
    """(messages, bad lines, title, cwd). Opens the file only for reading."""
    messages: list[ImportedMessage] = []
    bad, title, cwd = 0, "", ""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip():
                continue
            try:  # valid JSON of an unexpected shape counts as a bad line too
                d = json.loads(line)
                kind = d.get("type")
                if kind == "ai-title":
                    title = d.get("aiTitle") or title
                elif kind == "summary" and not title:
                    title = d.get("summary") or ""
                if kind not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
                    continue
                new = _messages(kind, (d.get("message") or {}).get("content"), d.get("timestamp") or "")
            except (ValueError, AttributeError, TypeError):
                bad += 1
                continue
            messages += new
            cwd = cwd or d.get("cwd") or ""  # the first one: the agent may cd later, the session stays filed there
    return messages, bad, title, cwd


def _messages(kind: str, content, at: str) -> list[ImportedMessage]:
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    if not isinstance(content, list):
        return []
    out: list[ImportedMessage] = []
    texts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and (block.get("text") or "").strip():
            texts.append(block["text"])
        elif block.get("type") == "image":
            texts.append("[image]")
        elif block.get("type") == "tool_use" and kind == "assistant":
            summary = tool_summary(block.get("input") or {})
            name = block.get("name") or "tool"
            out.append(ImportedMessage("tool", f"{name}: {summary}" if summary else name, at))
    text = "\n".join(texts).strip()
    if text and not (kind == "user" and text.startswith(("<command-", "<local-command"))):
        out.insert(0, ImportedMessage("user" if kind == "user" else "agent", text, at))
    return out


def find_claude(roots: list[Path], now: datetime) -> list[FoundSession]:
    found = []
    for root in roots:
        for path in (root / "projects").glob("*/*.jsonl"):
            if path.name.startswith("agent-"):  # subagent sidecar files are not standalone sessions
                continue
            try:
                messages, _, title, cwd = _parse(path)
                mtime = path.stat().st_mtime
                updated = datetime.fromtimestamp(mtime, tz=now.tzinfo) if now.tzinfo else datetime.fromtimestamp(mtime)
            except Exception:  # one unreadable file must not hide the others
                continue
            if not messages or not cwd:
                continue
            title = title or next((m.text for m in messages if m.role == "user"), path.stem)
            found.append(FoundSession("claude", path.stem, Path(cwd), " ".join(title.split())[:80], updated,
                                      len(messages), (now - updated).total_seconds() < OPEN_SECONDS, path))
    return found


def read_claude(session: FoundSession, limit: int = 2000) -> tuple[list[ImportedMessage], str | None]:
    messages, bad, _, _ = _parse(session.path)
    notes = [BROKEN] if bad else []
    if len(messages) > limit:
        messages = messages[-limit:]
        notes.append(f"Only the last {limit} messages were imported.")
    return messages, " ".join(notes) or None
