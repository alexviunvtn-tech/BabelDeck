"""Events an agent session sends to the panel. All carry chat_id so they land in the right chat."""
from dataclasses import dataclass

from .models import Choice


@dataclass(frozen=True)
class SessionStarted:
    chat_id: int
    session_id: str


@dataclass(frozen=True)
class AgentText:
    chat_id: int
    text_en: str
    choice: Choice | None = None  # model and effort of the turn that wrote it; sessions stamp it on emit


@dataclass(frozen=True)
class ToolUse:
    chat_id: int
    name: str
    summary: str


@dataclass(frozen=True)
class PermissionAsked:
    chat_id: int
    request_id: str
    tool: str
    summary: str


@dataclass(frozen=True)
class TurnDone:
    chat_id: int
    tokens_in: int | None
    tokens_out: int | None
    cost_usd: float | None


@dataclass(frozen=True)
class Notice:
    chat_id: int
    text_en: str


@dataclass(frozen=True)
class AgentFailed:
    chat_id: int
    message: str


def tool_summary(tool_input: dict, limit: int | None = 120) -> str:
    """One short line for a tool call: the command or path if there is one, else the first text value.
    limit=None returns that text untouched (for permission cards)."""
    for key in ("command", "CommandLine", "file_path", "Path", "path", "pattern", "url", "query"):
        if isinstance(tool_input.get(key), str):
            text = tool_input[key]
            break
    else:
        text = next((v for v in tool_input.values() if isinstance(v, str)), "")
    if limit is None:
        return text
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
