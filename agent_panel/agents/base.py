"""Common shape of an agent session: one per chat, events come out of the `event` signal."""
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QObject, Signal

Decision = Literal["once", "chat", "deny"]


class AgentSession(QObject):
    event = Signal(object)  # one of agents.events.*; may be emitted from a background thread

    def __init__(self, chat_id: int, cwd: Path, session_id: str | None):
        super().__init__()
        self.chat_id = chat_id
        self.cwd = cwd
        self.session_id = session_id
        self._busy = False

    @property
    def busy(self) -> bool:
        return self._busy

    def send(self, text_en: str) -> None:
        """Start a turn, or queue it if a turn is running."""
        raise NotImplementedError

    def answer_permission(self, request_id: str, decision: Decision) -> None:
        raise NotImplementedError

    def stop_turn(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError
