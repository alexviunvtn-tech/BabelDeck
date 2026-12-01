"""Readers of Claude Code session files. They only read: nothing under ~/.claude is changed.
Antigravity is not imported: agy cannot continue a conversation started in the IDE (Docs/import-probe.md)."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal


@dataclass(frozen=True)
class ImportedMessage:
    role: Literal["user", "agent", "tool", "notice"]
    text: str
    at: str  # the session's own timestamp (ISO); '' when unknown


@dataclass(frozen=True)
class FoundSession:
    agent: Literal["claude"]
    session_id: str
    folder: Path  # the project folder the session ran in
    title: str
    updated_at: datetime
    message_count: int
    may_be_open: bool  # the file changed less than 2 minutes ago
    path: Path | None = None  # the session file


def find_sessions(now: datetime) -> list[FoundSession]:
    """All Claude Code sessions, newest first."""
    from .claude import claude_roots, find_claude
    return sorted(find_claude(claude_roots(), now), key=lambda s: s.updated_at, reverse=True)


def read_session(session: FoundSession, limit: int = 2000) -> tuple[list[ImportedMessage], str | None]:
    """(messages, notice for the top of the thread or None)."""
    from .claude import read_claude
    return read_claude(session, limit)
