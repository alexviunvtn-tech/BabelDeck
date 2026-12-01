"""Readers of the agents' own session files. They only read: nothing under ~/.claude or ~/.gemini is changed."""
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ImportedMessage:
    role: Literal["user", "agent", "tool", "notice"]
    text: str
    at: str  # the session's own timestamp (ISO); '' when unknown
