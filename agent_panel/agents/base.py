"""Common shape of an agent session: one per chat, events come out of the `event` signal."""
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QObject, Signal

from .models import Choice

Decision = Literal["once", "chat", "deny"]


class AgentSession(QObject):
    event = Signal(object)  # one of agents.events.*; may be emitted from a background thread

    def __init__(self, thread_id: int, cwd: Path, session_id: str | None, choice: Choice = Choice()):
        super().__init__()
        self.thread_id = thread_id
        self.cwd = cwd
        self.session_id = session_id
        self._busy = False
        self._choice = choice
        self.turn_choice = choice  # the running turn's choice, or the last one's

    @property
    def choice(self) -> Choice:
        """What the next turn runs with."""
        return self._choice

    def set_choice(self, choice: Choice) -> None:
        """Takes effect from the next turn; a running turn finishes on the old model."""
        raise NotImplementedError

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

    def stop_background(self, task_id: str) -> None:
        """Stops one background task; only sessions that report BackgroundStarted have any."""

    def close(self) -> None:
        raise NotImplementedError
