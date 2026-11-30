"""Orders in a channel: '@agent' as the first word starts a thread, '#N' pulls in another thread's result."""
import re
from dataclasses import dataclass

from agent_panel.store import Agent, Store

AGENT_ALIASES = {"claude": "claude", "agy": "agy", "antigravity": "agy"}
AGENT_LABELS = {"claude": "Claude Code", "agy": "Antigravity"}

_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)
_REF = re.compile(r"(?<![\w#])#(\d+)\b")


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


def strip_mention(text_en: str) -> str:
    """Drops the agent's name the translator kept as the first word ('@claude', 'Claude,'); else text as is."""
    first, *rest = text_en.split(maxsplit=1) or [""]
    return (rest[0] if rest else "") if first.lstrip("@").rstrip(",:;.!?").lower() in AGENT_ALIASES else text_en


def check_refs(order: Order, store: Store, channel_id: int) -> None:
    for n in order.refs:
        try:
            ok = store.chat(n).channel_id == channel_id
        except ValueError:  # no such row
            ok = False
        if not ok:
            raise OrderError(f"Thread #{n} not found")


def thread_summary_en(store: Store, chat_id: int, limit: int = 2000) -> str:
    """A thread's result: its last agent reply, in English."""
    reply = next((m for m in reversed(store.messages(chat_id)) if m.role == "agent" and m.text_en), None)
    return reply.text_en[:limit] if reply else ""


def build_prompt(body_en: str, brief: str | None, refs: list[tuple[int, str, str]]) -> str:
    """refs: (chat_id, agent_label, summary_en). Agents read this text, keep its wording stable."""
    parts = [f"Project brief:\n{brief}"] if brief else []
    parts += [f"Context from thread #{n} ({label}):\n{summary}" for n, label, summary in refs]
    return "\n\n".join(parts + [f"Task:\n{body_en}"]) if parts else body_en
