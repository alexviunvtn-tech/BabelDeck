"""Antigravity CLI in headless stream-json mode. Facts behind every choice: Docs/agent-probe-notes.md."""
import collections
import json
import shutil
import signal
import subprocess
import threading
from pathlib import Path

from .base import AgentSession, Decision
from .models import Choice
from .events import AgentFailed, AgentText, Notice, SessionStarted, ToolUse, TurnDone, tool_summary

PROMPT_PREFIX = "Always respond in English.\n\n"
RESTART_NOTICE = "Antigravity restarts on your next message (about 35 s)."
FLAGS = ["-p=", "--input-format", "stream-json", "--output-format", "stream-json"]  # "-p=": prompts come via stdin


def find_agy() -> str:
    return shutil.which("agy") or str(Path.home() / ".gemini" / "bin" / "agy.exe")


class AgyStream:
    """Turns agy NDJSON lines into panel events. Stateful: text comes in deltas, tokens are summed per turn."""

    def __init__(self, thread_id: int):
        self.thread_id = thread_id
        self.turn_finished = False  # True right after a `result` line was fed
        self._text: list[str] = []
        self._tokens_in = 0
        self._tokens_out = 0

    def feed(self, line: str) -> list:
        self.turn_finished = False
        try:
            ev = json.loads(line)
        except ValueError:
            return []
        if not isinstance(ev, dict):
            return []
        kind = ev.get("event")
        if kind == "init":
            cid = ev.get("conversation_id")
            return [SessionStarted(self.thread_id, cid)] if isinstance(cid, str) and cid else []
        if kind == "step_update" and isinstance(ev.get("step_update"), dict):
            return self._step(ev["step_update"])
        if kind == "result" and isinstance(ev.get("result"), dict):
            return self._result(ev["result"])
        return []

    def _step(self, su: dict) -> list:
        if su.get("step_type") == "agent_response":
            self._text.append(su.get("text_delta") or "")
            if su.get("state") in ("DONE", "ERROR"):
                usage = su.get("usage") or {}
                # result.usage is cumulative for the whole conversation, so per-turn tokens come from steps
                self._tokens_in += (usage.get("input_tokens") or 0) + (usage.get("cache_read_tokens") or 0)
                self._tokens_out += usage.get("output_tokens") or 0
                return self._flush_text()
        elif su.get("step_type") == "tool" and su.get("state") == "ACTIVE":
            info = su.get("tool_info") or {}
            return [ToolUse(self.thread_id, su.get("tool_name") or info.get("name") or "tool",
                            tool_summary(info.get("parameters") or {}))]
        return []

    def _flush_text(self) -> list:
        text, self._text = "".join(self._text).strip(), []
        return [AgentText(self.thread_id, text)] if text else []

    def _result(self, r: dict) -> list:
        out = self._flush_text()
        for d in r.get("denied_actions") or []:
            out.append(Notice(self.thread_id, f"agy denied \"{d.get('action')}\" ({d.get('display_name')}): headless "
                                            f"mode only allows actions listed in permissions.allow of agy settings."))
        is_error = r.get("status") == "ERROR"
        is_stopped = is_error and r.get("finished_reason") == "interrupted"
        if is_error:
            if is_stopped:
                out.append(Notice(self.thread_id, "Stopped."))
            else:
                out.append(AgentFailed(self.thread_id, r.get("error") or "agy turn failed"))
        out.append(TurnDone(self.thread_id, self._tokens_in or None, self._tokens_out or None, None,
                            failed=is_error and not is_stopped, stopped=is_stopped))
        self._tokens_in = self._tokens_out = 0
        self.turn_finished = True
        return out


class AgySession(AgentSession):
    """One long-lived agy process per chat (startup is ~35 s, a turn on a live process ~4 s)."""

    def __init__(self, thread_id: int, cwd: Path, session_id: str | None, command: list[str] | None = None,
                 choice: Choice = Choice()):
        super().__init__(thread_id, cwd, session_id, choice)
        self._restart = False  # the choice changed: the live process goes after its turn
        self._command = command or [find_agy()]
        self._lock = threading.Lock()
        self._queue: collections.deque[str] = collections.deque()
        self._proc: subprocess.Popen | None = None
        self._in_turn = False
        self._stopping = False

    def send(self, text_en: str) -> None:
        emit: list = []
        with self._lock:
            self._queue.append(text_en)
            self._busy = True
            if not self._in_turn:
                emit = self._drain_queue()
        for e in emit:
            self.event.emit(e)

    def set_choice(self, choice: Choice) -> None:
        """agy takes the model only at start: the process is replaced, `--conversation` keeps the talk."""
        with self._lock:
            if choice == self._choice:
                return
            self._choice = choice
            if self._proc is None:
                return  # the next start already uses the new flags
            self._restart = True
            if not self._in_turn and not self._stopping:  # a stopped process is replaced on its exit path
                self._drop_proc()
        self.event.emit(Notice(self.thread_id, RESTART_NOTICE))

    def answer_permission(self, request_id: str, decision: Decision) -> None:
        pass  # agy headless mode has no interactive permissions: rules only

    def stop_turn(self) -> None:
        with self._lock:
            if self._in_turn and self._proc is not None:
                self._stopping = True
                # Closing stdin does not stop a turn; CTRL_BREAK does (the process then exits).
                try:
                    self._proc.send_signal(getattr(signal, "CTRL_BREAK_EVENT", signal.SIGINT))
                except OSError:
                    pass

    def close(self) -> None:
        with self._lock:
            self._queue.clear()
            proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                pass

    # ------------------------------------------------------------ internals (called with self._lock held)

    def _drain_queue(self) -> list:
        """Starts the next queued turn; collects failures without emitting while self._lock is held."""
        emit: list = []
        while self._queue:
            text = self._queue.popleft()
            try:
                if self._proc is None:
                    self._spawn()
                line = json.dumps({"event": "user", "message": {"role": "user", "content": PROMPT_PREFIX + text}})
                self._proc.stdin.write(line + "\n")
                self._proc.stdin.flush()
                self._in_turn = True
                self._stopping = False
                self.turn_choice = self._choice
                return emit
            except OSError as e:  # binary missing, or the process died before we wrote
                self._proc = None
                self._in_turn = False
                self._stopping = False
                emit.append(AgentFailed(self.thread_id, f"Cannot run agy: {e}"))
        self._busy = False
        return emit

    def _drop_proc(self) -> None:
        """Ends the live process; its reader sees it is no longer ours and stays quiet. No wait: we hold the lock."""
        proc, self._proc, self._restart = self._proc, None, False
        if proc is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.kill()
            except OSError:
                pass

    def _spawn(self) -> None:
        m, e = self._choice.model, self._choice.effort
        cmd = (self._command + FLAGS + (["--conversation", self.session_id] if self.session_id else [])
               + (["--model", m] if m else []) + (["--effort", e] if e else []))
        self._restart = False
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP") else 0
        proc = subprocess.Popen(cmd, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                creationflags=flags)
        self._proc = proc
        stderr: collections.deque[str] = collections.deque(maxlen=20)
        threading.Thread(target=lambda: stderr.extend(proc.stderr), daemon=True).start()
        threading.Thread(target=self._read, args=(proc, stderr), daemon=True,
                         name=f"agy-thread-{self.thread_id}").start()

    def _after_turn(self) -> list:
        self._in_turn = False
        if self._stopping and self._proc is not None:
            return []  # a stopped process exits next; queued turns start on a new one in _read
        self._stopping = False
        if self._restart:
            self._drop_proc()
        if self._queue:
            return self._drain_queue()
        self._busy = False
        return []

    def _read(self, proc: subprocess.Popen, stderr: collections.deque) -> None:
        stream = AgyStream(self.thread_id)
        for line in proc.stdout:
            choice = self.turn_choice  # before _after_turn below may start the next turn
            events = stream.feed(line)
            extra: list = []
            if stream.turn_finished:  # state first, so `busy` is already right when TurnDone arrives
                with self._lock:
                    if proc is self._proc:
                        extra = self._after_turn()
            for e in events:
                if isinstance(e, AgentText):
                    e = AgentText(e.thread_id, e.text_en, choice)
                if isinstance(e, SessionStarted):
                    with self._lock:
                        self.session_id = e.session_id
                self.event.emit(e)
            for e in extra:
                self.event.emit(e)
        code = proc.wait()
        emit: list = []
        with self._lock:
            if proc is not self._proc:
                return  # closed on purpose
            self._proc = None
            if self._in_turn:
                if self._stopping:
                    emit.append(Notice(self.thread_id, "Stopped."))
                else:
                    tail = " ".join(l.strip() for l in stderr if l.strip())[-300:]
                    emit.append(AgentFailed(self.thread_id, f"agy exited with code {code}. {tail}".strip()))
            emit += self._after_turn()  # starts a queued turn on a new process, or clears `busy`
        for e in emit:
            self.event.emit(e)
