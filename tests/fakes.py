"""Test doubles shared by controller and workspace tests."""
import threading
import time

from agent_panel.agents.base import AgentSession
from agent_panel.agents.events import AgentText, SessionStarted, TurnDone


class FakeSession(AgentSession):
    """Runs a script of events per turn in a thread. 'WAIT' in a script blocks until answer_permission/stop."""

    def __init__(self, thread_id, cwd, session_id, script, delay=0.0):
        super().__init__(thread_id, cwd, session_id)
        self.script, self.delay = script, delay
        self.sent, self.answers, self.stopped, self.closed = [], [], False, False
        self.stopped_background = []
        self._release = threading.Event()
        self._queue = []
        self._lock = threading.Lock()

    def send(self, text_en):
        with self._lock:
            self.sent.append(text_en)
            self._queue.append(text_en)
            if self._busy:
                return
            self._busy = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            with self._lock:
                if not self._queue:
                    self._busy = False
                    return
                text = self._queue.pop(0)
                self.turn_choice = self._choice
            time.sleep(self.delay)
            for make in self.script:
                if make == "WAIT":
                    self._release.wait(5)
                    self._release.clear()
                    continue
                e = make(self.thread_id, text)
                if isinstance(e, TurnDone):
                    with self._lock:
                        self._busy = bool(self._queue)
                self.event.emit(e)

    def set_choice(self, choice):
        self._choice = choice

    def answer_permission(self, request_id, decision):
        self.answers.append((request_id, decision))
        self._release.set()

    def stop_turn(self):
        self.stopped = True
        self._release.set()

    def stop_background(self, task_id):
        self.stopped_background.append(task_id)

    def close(self):
        self.closed = True
        self._release.set()


REPLY = [lambda c, t: SessionStarted(c, f"sid-{c}"), lambda c, t: AgentText(c, f"done: {t}"),
         lambda c, t: TurnDone(c, 1000, 50, 0.01)]
