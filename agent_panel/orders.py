"""Orders in a chat: '@agent' as the first word starts a thread, '#N' pulls in another thread's result."""
import re
from collections.abc import Sequence
from dataclasses import dataclass

from agent_panel.store import Agent, Store

AGENT_ALIASES = {"claude": "claude", "agy": "agy", "antigravity": "agy"}
AGENT_LABELS = {"claude": "Claude Code", "agy": "Antigravity"}

# Agents read these as is: keep the wording stable.
HANDOFF_PROMPT = (
    "Write a handoff note for a fresh session that will continue this work.\n"
    "Include: the goal, what is done, decisions made and why, files touched, open problems, the next steps.\n"
    "At most 300 words. Output only the note."
)
HANDOFF_TASK = "Continue the work described in the handoff note."

_CODE = re.compile(r"```.*?```|`[^`\n]*`|\b(?:https?|ftp|file)://\S+", re.S)
_REF = re.compile(r"(?<![\w#])#([1-9]\d{0,4})\b")


@dataclass(frozen=True)
class Order:
    agent: Agent | None
    refs: tuple[int, ...]
    body: str


class OrderError(ValueError):
    """The message is a ready English hint for the UI."""


def parse_order(text: str) -> Order:
    text = text.strip()
    agent = None
    if text.startswith("@"):
        first, *rest = text.split(maxsplit=1)
        name = first[1:].rstrip(",:;.!?").lower()
        if name not in AGENT_ALIASES:
            raise OrderError(f"Unknown agent @{name}. Use @claude or @agy.")
        agent, text = AGENT_ALIASES[name], (rest[0].strip() if rest else "")
        if not text:
            raise OrderError(f"Write the order after @{name}.")
    refs = dict.fromkeys(int(n) for n in _REF.findall(_CODE.sub(" ", text)))  # keeps order, drops repeats
    return Order(agent, tuple(refs), text)


def strip_mention(text_en: str, agent: Agent | None = None, body_ru: str = "") -> str:
    """Drops the agent's name the translator kept as the first word ('@claude', 'Claude,'); else text as is.
    When agent and body_ru are given, avoids stripping a different agent's name or a legitimate sentence that
    already began with the agent's name after the mention."""
    first, *rest = text_en.split(maxsplit=1) or [""]
    cleaned = first.lstrip("@").rstrip(",:;.!?").lower()
    if cleaned not in AGENT_ALIASES:
        return text_en
    if agent is not None and AGENT_ALIASES[cleaned] != agent:
        return text_en
    if not first.startswith("@") and body_ru:
        body_first = (body_ru.split(maxsplit=1) or [""])[0].lstrip("@").rstrip(",:;.!?").lower()
        if AGENT_ALIASES.get(body_first) == AGENT_ALIASES[cleaned]:
            next_word = (rest[0].split(maxsplit=1) or [""])[0].lstrip("@").rstrip(",:;.!?").lower() if rest else ""
            if AGENT_ALIASES.get(next_word) != AGENT_ALIASES[cleaned]:
                return text_en
    return rest[0] if rest else ""


def check_refs(order: Order, store: Store, project_id: int) -> None:
    """'#N' may point to any thread of the project, in any of its chats."""
    for n in order.refs:
        try:
            ok = store.project_of_thread(n).id == project_id
        except ValueError:  # no such row
            ok = False
        if not ok:
            raise OrderError(f"Thread #{n} not found")


def thread_summary_en(store: Store, thread_id: int, limit: int = 2000) -> str:
    """A thread's result: its last agent reply, in English."""
    reply = next((m for m in reversed(store.messages(thread_id)) if m.role == "agent" and m.text_en), None)
    return reply.text_en[:limit] if reply else ""


def build_prompt(body_en: str, project_brief: str | None, chat_brief: tuple[str, str] | None,
                 refs: list[tuple[int, str, str]], files: Sequence[str] = ()) -> str:
    """chat_brief: (chat title, text); refs: (thread_id, agent_label, summary_en); files: paths relative to the
    project folder, forward slashes. Agents read this text, keep its wording stable. Empty sections are left out."""
    parts = [f"Project brief:\n{project_brief}"] if project_brief and project_brief.strip() else []
    if chat_brief and chat_brief[1].strip():
        parts.append(f"Chat brief ({chat_brief[0]}):\n{chat_brief[1]}")
    parts += [f"Context from thread #{n} ({label}):\n{summary}" for n, label, summary in refs]
    tail = ["Attached files:\n" + "\n".join(f"- `{f}`" for f in files)] if files else []
    return "\n\n".join(parts + [f"Task:\n{body_en}"] + tail) if parts or tail else body_en
