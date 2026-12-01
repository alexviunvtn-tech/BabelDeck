"""Readers of the agents' own session files. They only read: nothing under ~/.claude or ~/.gemini is changed."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

Agent = Literal["claude", "agy"]


@dataclass(frozen=True)
class ImportedMessage:
    role: Literal["user", "agent", "tool", "notice"]
    text: str
    at: str  # the session's own timestamp (ISO); '' when unknown


@dataclass(frozen=True)
class FoundSession:
    agent: Agent
    session_id: str
    folder: Path  # the project folder the session ran in
    title: str
    updated_at: datetime
    message_count: int
    may_be_open: bool  # the file changed less than 2 minutes ago


def find_sessions(sources: set[str], now: datetime) -> list[FoundSession]:
    """All sessions of the chosen agents ("claude", "agy"), newest first."""
    found: list[FoundSession] = []
    if "claude" in sources:
        from .claude import claude_roots, find_claude
        found += find_claude(claude_roots(), now)
    if "agy" in sources:
        from .agy import find_agy
        found += find_agy(Path.home(), now)
    return sorted(found, key=lambda s: s.updated_at, reverse=True)


def read_session(session: FoundSession, limit: int = 2000) -> tuple[list[ImportedMessage], str | None]:
    """(messages, notice for the top of the thread or None)."""
    if session.agent == "claude":
        from .claude import read_claude
        return read_claude(session, limit)
    from .agy import read_agy
    return read_agy(session, limit)
