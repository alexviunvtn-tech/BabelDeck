"""Events an agent session sends to the panel. All carry thread_id so they land in the right thread."""
import json
from dataclasses import dataclass

from .models import Choice


@dataclass(frozen=True)
class SessionStarted:
    thread_id: int
    session_id: str


@dataclass(frozen=True)
class AgentText:
    thread_id: int
    text_en: str
    choice: Choice | None = None  # model and effort of the turn that wrote it; sessions stamp it on emit


@dataclass(frozen=True)
class ToolUse:
    thread_id: int
    name: str
    summary: str


@dataclass(frozen=True)
class PermissionAsked:
    thread_id: int
    request_id: str
    tool: str
    summary: str


@dataclass(frozen=True)
class TurnDone:
    thread_id: int
    tokens_in: int | None
    tokens_out: int | None
    cost_usd: float | None
    failed: bool = False
    stopped: bool = False


@dataclass(frozen=True)
class BackgroundStarted:
    """A background task of the agent: a command run in the background, a subagent, a monitor…"""
    thread_id: int
    task_id: str
    kind: str  # command | subagent | the agent's own name for other kinds
    description: str


@dataclass(frozen=True)
class BackgroundProgress:
    thread_id: int
    task_id: str
    description: str
    last_tool: str | None


@dataclass(frozen=True)
class BackgroundDone:
    thread_id: int
    task_id: str
    status: str  # completed | failed | stopped
    summary: str


@dataclass(frozen=True)
class CommandsAvailable:
    """The agent's '/' commands and skills: (name without '/', description)."""
    thread_id: int
    commands: tuple[tuple[str, str], ...]


def commands_from_server_info(info: dict | None) -> tuple[tuple[str, str], ...]:
    out = []
    for item in (info or {}).get("commands") or []:
        if isinstance(item, str):
            name, desc = item, ""
        elif isinstance(item, dict):
            name, desc = item.get("name"), item.get("description") or ""
        else:
            continue
        if isinstance(name, str) and name.strip("/"):
            out.append((name.strip().lstrip("/"), str(desc)))
    return tuple(out)


@dataclass(frozen=True)
class Notice:
    thread_id: int
    text_en: str


@dataclass(frozen=True)
class AgentFailed:
    thread_id: int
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


def permission_key(tool_name: str, tool_input: dict) -> tuple[str, str]:
    """Canonical cache key for 'Allow in this chat': covers every parameter of the tool call."""
    return tool_name, json.dumps(tool_input or {}, sort_keys=True, ensure_ascii=False, default=str)


def permission_summary(tool_input: dict) -> str:
    """Full text for PermissionCard: single-string calls show the string as is; multi-param calls show all params."""
    if not tool_input:
        return ""
    if len(tool_input) == 1:
        val = next(iter(tool_input.values()))
        if isinstance(val, str):
            return val
    primary = None
    for key in ("command", "CommandLine", "file_path", "Path", "path", "pattern", "url", "query"):
        if isinstance(tool_input.get(key), str):
            primary = key
            break
    lines = [tool_input[primary]] if primary is not None else []
    for k, v in tool_input.items():
        if k == primary:
            continue
        rendered = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
        lines.append(f"{k}: {rendered}")
    return "\n".join(lines)
