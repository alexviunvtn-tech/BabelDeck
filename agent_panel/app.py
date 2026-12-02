"""Wiring: one ThreadController per open thread, one shared translation worker, the main window."""
import os
import sqlite3
import sys
import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from agent_panel.agents.base import AgentSession
from agent_panel.agents.models import AgyModel, Choice, fix_choice
from agent_panel.agents.events import (AgentFailed, AgentText, BackgroundDone, BackgroundProgress, BackgroundStarted,
                                       CommandsAvailable, Notice, PermissionAsked, SessionStarted, ToolUse, TurnDone)
from agent_panel.orders import (AGENT_LABELS, HANDOFF_PROMPT, OrderError, build_prompt, check_refs, parse_order,
                                strip_mention, thread_summary_en)
from agent_panel.store import Chat, Project, Store, Thread
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.chat_view import ThreadView
from agent_panel.ui.composer import Composer, FileRef
from agent_panel.ui.permission_card import PermissionCard
from agent_panel.ui.theme import Theme

SessionFactory = Callable[[int, Path, str | None], AgentSession]
BriefSource = Callable[[], tuple[str | None, bool]]  # (brief text for the agent, ready)
_DONE_LINE = {"completed": ("✓", "finished"), "failed": ("✗", "failed"), "stopped": ("■", "stopped")}
ATTACH_NOTICE = "Attachments are copied to .babeldeck\\attachments in the project folder."
HANDOFF_AFTER = "40"  # Settings default: visible messages before the "Continue in new thread" hint; 0 = off


class ThreadController(QObject):
    status_changed = Signal(int, str)  # thread_id, idle | working | needs_permission | new
    order_sent = Signal(int)  # thread_id: Master wrote to the thread
    turn_finished = Signal(int, object)  # thread_id, last agent message id of the turn or None
    turn_failed = Signal(int, str)  # thread_id, error text
    turn_stopped = Signal(int)  # thread_id: turn stopped by Master
    permission_waiting = Signal(int, bool)  # thread_id, waiting
    message_translated = Signal(int, str)  # message_id, text_ru
    continue_requested = Signal(int)  # thread_id: Master clicked Continue in new thread on the hint
    background_changed = Signal(int)  # thread_id: a background task started, changed or ended
    terminal_changed = Signal(int)  # thread_id: opened in a terminal, or Resume here
    brief_wait_ms = 30_000  # the first order waits this long for the briefs' translations, then goes in Russian

    def __init__(self, thread: Thread, chat: Chat, project: Project, store: Store, worker: TranslationWorker,
                 session_factory: SessionFactory, theme: Theme, brief: BriefSource | None = None,
                 chat_brief: BriefSource | None = None, agy_models: Callable[[], list[AgyModel]] = list):
        super().__init__()
        self._brief = brief or (lambda: (None, True))  # the project's
        self._chat_brief = chat_brief or (lambda: (None, True))
        self._closed = False
        # (message id, body_en, context, file paths); the first one gets the briefs
        self._waiting_brief: list[tuple[int, str, list, list[str]]] = []
        self._brief_timer = QTimer(self, singleShot=True)
        self._brief_timer.timeout.connect(self._brief_timeout)
        self.thread, self.chat, self.project = thread, chat, project
        self._store, self._worker, self._factory = store, worker, session_factory
        self._session: AgentSession | None = None
        self._jobs: dict[str, int | None] = {}  # job id -> agent message id (None for the composer's job)
        self._n = 0
        self._cards: dict[str, PermissionCard] = {}
        self._last_agent: int | None = None
        self._active = False
        self._resuming = False  # a saved session id was used and the agent has not confirmed it yet
        self._status = "idle"
        self._handoff: Callable[[str | None], None] | None = None  # the handoff turn is running: its callback
        self._handoff_queued: Callable[[str | None], None] | None = None  # waits for the running turn to end
        self._handoff_reply: str | None = None
        self._handoff_error: str | None = None
        self._swallow_turn_done = False  # the failed handoff's TurnDone may still come: it is not a review
        self._background: dict[str, list] = {}  # task_id -> [kind, description, last_tool], while the session runs
        self.in_terminal = False  # memory only: after a restart the thread is a normal one again

        self.view = ThreadView(theme, project.path, store.attachments_for_message, translate=self.translate_message)
        self._import_jobs: dict[str, tuple[int, str]] = {}  # Translate on imported messages: job -> (id, field)
        self.composer = Composer(store, theme, validate=self.validate, project_root=lambda: self.project.path,
                                 commands=self._commands)
        self.widget = QWidget()
        self.widget.setObjectName("ChatPage")
        lay = QVBoxLayout(self.widget)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view, 1)
        self.handoff_banner = self._make_handoff_banner()
        lay.addWidget(self.handoff_banner)
        self.terminal_banner = QFrame()
        self.terminal_banner.setObjectName("TerminalBanner")
        bar = QHBoxLayout(self.terminal_banner)
        bar.addWidget(QLabel("This thread is open in a terminal. Close it there, then click Resume here."), 1)
        resume = QPushButton("Resume here")
        resume.setObjectName("ResumeHereButton")
        resume.clicked.connect(self.resume_here)
        bar.addWidget(resume)
        self.terminal_banner.hide()
        lay.addWidget(self.terminal_banner)
        lay.addWidget(self.composer)
        self._theme = theme
        self.view.show_messages(store.messages(thread.id), store.attachments_for_thread(thread.id))
        if thread.model or thread.effort:  # a saved choice the agent would now reject goes back to Default
            choice, why = fix_choice(thread.agent, Choice(thread.model, thread.effort),
                                     agy_models() if thread.agent == "agy" else [])
            if why:
                store.set_thread_choice(thread.id, choice.model, choice.effort)
                self.thread = store.thread(thread.id)
                self._add("notice", why)

        self.composer.translate_requested.connect(self._translate_input)
        self.composer.send_requested.connect(self._send)
        self.composer.stop_requested.connect(self._stop)
        worker.done.connect(self._on_translated)
        worker.failed.connect(self._on_translation_failed)

    # ------------------------------------------------------------ public

    def set_active(self, active: bool) -> None:
        self._active = active
        if active and self._status == "new":
            self._set_status("idle")

    def set_choice(self, choice: Choice) -> None:
        """Model and effort for the next turns of this thread; a running turn finishes on the old ones."""
        self._store.set_thread_choice(self.thread.id, choice.model, choice.effort)
        self.thread = self._store.thread(self.thread.id)
        if self._session is not None:
            self._session.set_choice(choice)
        self._add("notice", f"Model: {choice.model or 'Default'} · Effort: {choice.effort or 'Default'} — "
                            "from your next message.")

    def close(self) -> None:
        """Ends the session; events and translations that arrive later are dropped."""
        if self._closed:
            return
        self._closed = True
        self._brief_timer.stop()
        self._handoff = None
        self._handoff_queued = None
        for card in self._cards.values():
            card.lock("deny")
        self._cards.clear()
        try:
            self._worker.done.disconnect(self._on_translated)
            self._worker.failed.disconnect(self._on_translation_failed)
        except RuntimeError:
            pass
        self._drop_session()

    def _drop_session(self) -> None:
        if self._session is not None:
            try:
                self._session.event.disconnect(self._on_event)
            except RuntimeError:
                pass
            self._session.close()
            self._session = None
        if self._background:  # the session's tasks ended with it
            self._background.clear()
            self.background_changed.emit(self.thread.id)

    def detach(self) -> None:
        """Closes the panel's session (a running turn is cut off) so a terminal can own it. The thread stays
        blocked until resume_here(): two writers in one session would mix the conversation."""
        self._waiting_brief = []
        self._brief_timer.stop()
        handoff, self._handoff = self._handoff, None
        queued, self._handoff_queued = self._handoff_queued, None
        self._drop_session()
        self._turn_over()  # locks unanswered permission cards, composer and status back to idle
        if handoff is not None:
            self._add("notice", "Handoff note failed: opened in a terminal. Nothing was moved.")
            handoff(None)
        if queued is not None:
            queued(None)
        self.in_terminal = True
        self.composer.setEnabled(False)
        self.handoff_banner.hide()
        self.terminal_banner.show()
        self.terminal_changed.emit(self.thread.id)

    def resume_here(self) -> None:
        """The session comes back lazily: the next message resumes the saved session id."""
        self.in_terminal = False
        self.composer.setEnabled(True)
        self.terminal_banner.hide()
        self.terminal_changed.emit(self.thread.id)

    @property
    def status(self) -> str:
        return self._status

    @property
    def busy(self) -> bool:
        """The agent still has work from this thread: a running or queued turn, or an order waiting for the brief."""
        return (bool(self._waiting_brief) or self._handoff_queued is not None
                or (self._session is not None and self._session.busy))

    def validate(self, text_ru: str) -> str | None:
        """A hint that blocks sending from this thread's composer, or None."""
        try:
            order = parse_order(text_ru)
            if order.agent is not None and order.agent != self.thread.agent:
                return (f"This thread belongs to {AGENT_LABELS[self.thread.agent]}. "
                        f"Mention @{order.agent} in the chat to start a new thread.")
            check_refs(order, self._store, self.project.id)
        except OrderError as e:
            return str(e)
        return None

    def send_order(self, body_en: str, body_ru: str, refs: tuple[int, ...], files: list[FileRef] = (),
                   notes: list[tuple[int, str, str]] = ()) -> bool:
        """The thread's first message carries the project and chat briefs; '#N' refs add those threads' results;
        files (already in the project folder) are listed by path; notes: extra (thread_id, label, text_en)
        context put before the refs (the handoff note). False: not taken, the thread is open in a terminal."""
        if self.in_terminal:  # one writer per session: the terminal has it until Resume here
            self._add("notice", "Not sent: this thread is open in a terminal. Click Resume here, then send again.")
            return False
        # briefs go only to the start of a new session: an imported thread's talk is already going
        first = (self._store.thread(self.thread.id).imported_at is None
                 and not any(m.role == "user" for m in self._store.messages(self.thread.id)))
        first_in_project = bool(files) and not self._store.has_attachments(self.project.id)
        m = self._store.add_message(self.thread.id, "user", text_ru=body_ru, text_en=body_en)
        for path_rel, name, kind in files:
            self._store.add_attachment(self.project.id, path_rel, name, kind, message_id=m.id)
        self.view.append(m)
        if first_in_project:
            self._add("notice", ATTACH_NOTICE)
        self.order_sent.emit(self.thread.id)
        context = list(notes) + [(n, AGENT_LABELS[self._store.thread(n).agent], thread_summary_en(self._store, n))
                                 for n in refs]
        paths = [f[0] for f in files]
        if self._waiting_brief:  # an earlier order still waits for the brief: keep the messages in order
            self._waiting_brief.append((m.id, body_en, context, paths))
            return True
        if not first:
            self._dispatch(build_prompt(body_en, None, None, context, paths), m.id)
            return True
        (brief, ready), (chat_brief, chat_ready) = self._brief(), self._chat_brief()
        if ready and chat_ready:
            self._dispatch(self._with_brief(body_en, context, paths, brief, chat_brief), m.id)
            return True
        self._waiting_brief.append((m.id, body_en, context, paths))
        self._add("notice", "Waiting for brief translation…")
        self._set_status("working")
        self._brief_timer.start(self.brief_wait_ms)
        return True

    def background(self) -> list[tuple[str, str, str, str | None]]:
        """Running background tasks: (task_id, kind, description, last tool)."""
        return [(tid, *info) for tid, info in self._background.items()]

    def stop_background(self, task_id: str) -> None:
        if self._session is not None and task_id in self._background:
            self._session.stop_background(task_id)

    def _commands(self, agent: str | None) -> list[tuple[str, str]] | None:
        """'/' commands for this thread's composer; only Claude Code reports them."""
        if self.thread.agent != "claude" or agent not in (None, "claude"):
            return None
        return self._store.commands(self.project.id)

    def write_handoff(self, done: Callable[[str | None], None]) -> None:
        """Asks the agent for a handoff note; done(note_en) after the turn, done(None) if it failed or was stopped.
        A running turn finishes first."""
        if self.in_terminal:
            self._add("notice", "Handoff note failed: this thread is open in a terminal. Nothing was moved.")
            return
        if self._handoff is not None or self._handoff_queued is not None:
            return  # already writing or queued: ignore duplicate click
        if self.busy:
            self._handoff_queued = done
            return
        self.handoff_banner.hide()
        self._handoff, self._handoff_reply, self._handoff_error = done, None, None
        self.composer.setEnabled(False)  # one writer: Master's messages would land in the handoff turn
        self._add("notice", "Writing handoff note…")
        self._dispatch(HANDOFF_PROMPT)

    def _finish_handoff(self) -> None:
        done, self._handoff = self._handoff, None
        self.composer.setEnabled(True)
        note = None if self._handoff_error else self._handoff_reply
        if note is None:
            self._add("notice", f"Handoff note failed: {self._handoff_error or 'no note in the reply'}. "
                                "Nothing was moved.")
        done(note)

    def add_notice(self, text_en: str) -> None:
        self._add("notice", text_en)

    def _make_handoff_banner(self) -> QFrame:
        banner = QFrame()
        banner.setObjectName("HandoffBanner")
        row = QHBoxLayout(banner)
        row.addWidget(QLabel("This thread is long: every turn re-reads all of it."), 1)
        go = QPushButton("Continue in new thread")
        go.setObjectName("HandoffContinueButton")
        go.clicked.connect(lambda: self.continue_requested.emit(self.thread.id))
        later = QPushButton("Not now")
        later.setObjectName("HandoffNotNowButton")
        later.clicked.connect(self._handoff_not_now)
        row.addWidget(go)
        row.addWidget(later)
        banner.hide()
        return banner

    def _handoff_not_now(self) -> None:
        self._store.set_setting(f"handoff_not_now:{self.thread.id}", "1")
        self.handoff_banner.hide()

    def _update_handoff_banner(self) -> None:
        try:
            limit = int(self._store.get_setting("handoff_after", HANDOFF_AFTER))
        except ValueError:
            limit = int(HANDOFF_AFTER)
        talk = sum(m.role in ("user", "agent") for m in self._store.messages(self.thread.id))
        show = (0 < limit <= talk and self._handoff is None and self._handoff_queued is None
                and self._store.thread(self.thread.id).continued_in is None
                and self._store.get_setting(f"handoff_not_now:{self.thread.id}", "") != "1")
        self.handoff_banner.setVisible(show)

    def brief_ready(self) -> None:
        """A brief translation (project or chat) finished or failed: send what waited, once both are ready."""
        if self._waiting_brief and not self._closed:
            (brief, ready), (chat_brief, chat_ready) = self._brief(), self._chat_brief()
            if ready and chat_ready:
                self._flush_brief(brief, chat_brief)

    def _brief_timeout(self) -> None:
        """One shared wait: a brief that is still not ready goes in Russian."""
        if self._waiting_brief and not self._closed:
            (brief, ready), (chat_brief, chat_ready) = self._brief(), self._chat_brief()
            self._flush_brief(brief if ready else self._store.project(self.project.id).brief_ru or None,
                              chat_brief if chat_ready else self._store.chat(self.chat.id).brief_ru or None)

    def _flush_brief(self, brief: str | None, chat_brief: str | None) -> None:
        self._brief_timer.stop()
        (message_id, body_en, context, paths), *rest = self._waiting_brief
        self._waiting_brief = []
        self._dispatch(self._with_brief(body_en, context, paths, brief, chat_brief), message_id)
        for mid, body, ctx, files in rest:
            self._dispatch(build_prompt(body, None, None, ctx, files), mid)

    def _with_brief(self, body_en: str, context: list, paths: list[str], brief: str | None,
                    chat_brief: str | None) -> str:
        project, chat = self._store.project(self.project.id), self._store.chat(self.chat.id)
        if any(text and text == row.brief_ru and row.brief_en_of != row.brief_ru
               for text, row in ((brief, project), (chat_brief, chat))):
            self._add("notice", "Brief sent in Russian: translation unavailable.")
        return build_prompt(body_en, brief, (chat.title, chat_brief) if chat_brief else None, context, paths)

    # ------------------------------------------------------------ composer side

    def _translate_input(self, text_ru: str) -> None:
        self._n += 1
        job = f"in:{self.thread.id}:{self._n}"
        self._jobs[job] = None
        self._worker.submit(job, text_ru, "ru", "en")

    def _send(self, text_en: str, text_ru: str, files: list[FileRef]) -> None:
        order = parse_order(text_ru)  # the composer already ran validate()
        body_en = strip_mention(text_en, order.agent, order.body) if order.agent else text_en
        self.send_order(body_en, order.body, order.refs, files)

    def _dispatch(self, prompt_en: str, message_id: int | None = None) -> None:
        """message_id: Master's message this prompt carries; it keeps the full prompt for Show original."""
        self._swallow_turn_done = False
        if message_id is not None and self._store.message(message_id).text_en != prompt_en:
            self._store.update_message(message_id, text_en=prompt_en)
            self.view.update_message(self._store.message(message_id))
        if self._session is None:
            sid = self._store.thread(self.thread.id).agent_session_id
            self._session = self._factory(self.thread.id, self.project.path, sid)
            thread = self._store.thread(self.thread.id)
            self._session.set_choice(Choice(thread.model, thread.effort))
            self._resuming = sid is not None
            self._session.event.connect(self._on_event)
        self.composer.set_busy(True)  # before send(): a failing send reports at once and sets idle
        self._set_status("working")
        self._session.send(prompt_en)

    def _stop(self) -> None:
        if self._handoff is not None:
            self._handoff_error = "Stopped"
        if self._session is not None:
            self._session.stop_turn()

    # ------------------------------------------------------------ translation results

    def translate_message(self, message_id: int) -> None:
        """Translate on an imported message: fills the missing language once; Show original then works."""
        m = self._store.message(message_id)
        if bool(m.text_ru) == bool(m.text_en) or any(i == message_id for i, _f in self._import_jobs.values()):
            return
        src, dst, field = ("ru", "en", "text_en") if m.text_ru else ("en", "ru", "text_ru")
        self._n += 1
        job = f"imp:{self.thread.id}:{self._n}"
        self._import_jobs[job] = (message_id, field)
        self._worker.submit(job, m.text_ru or m.text_en, src, dst)

    def _on_translated(self, job: str, result: str) -> None:
        if not self._closed and job in self._import_jobs:
            message_id, field = self._import_jobs.pop(job)
            self._store.update_message(message_id, **{field: result})
            self.view.update_message(self._store.message(message_id))
            return
        if self._closed or job not in self._jobs:
            return  # another thread's job
        message_id = self._jobs.pop(job)
        if message_id is None:
            self.composer.set_translation(result)
        else:
            self._store.update_message(message_id, text_ru=result)
            self.view.update_message(self._store.message(message_id))
            self.message_translated.emit(message_id, result)

    def _on_translation_failed(self, job: str, error: str) -> None:
        if not self._closed and job in self._import_jobs:
            message_id, _field = self._import_jobs.pop(job)
            self.view.update_message(self._store.message(message_id))  # Translate can be clicked again
            self._add("notice", f"Translation failed. ({error})")
            return
        if self._closed or job not in self._jobs:
            return
        if self._jobs.pop(job) is None:
            self.composer.translation_failed(error)
        else:
            self._add("notice", f"Translation failed, showing the English text. ({error})")

    # ------------------------------------------------------------ agent events

    def _on_event(self, e) -> None:
        if self._closed or self._session is None:
            return  # queued before close() or detach(): drop it
        sender = self.sender()
        if sender is not None and sender is not self._session:
            return  # late event from a previous dropped session
        if isinstance(e, SessionStarted):
            try:
                self._store.set_session_id(self.thread.id, e.session_id)  # at once: survives a crash mid-turn
            except sqlite3.IntegrityError:
                self._add("notice", f"Session {e.session_id} is already linked to another thread.")
            self._resuming = False
        elif isinstance(e, AgentText):
            m = self._add("agent", e.text_en, e.choice if e.choice is not None else self._session.turn_choice)
            self._last_agent = m.id
            if self._handoff is not None:
                self._handoff_reply = e.text_en
            job = f"out:{self.thread.id}:{m.id}"
            self._jobs[job] = m.id
            self._worker.submit(job, e.text_en, "en", "ru")
        elif isinstance(e, BackgroundStarted):
            self._background[e.task_id] = [e.kind, e.description, None]
            self.background_changed.emit(self.thread.id)
        elif isinstance(e, BackgroundProgress):
            if e.task_id in self._background:  # unknown ids are ignored: never invent a task
                self._background[e.task_id][1:] = [e.description or self._background[e.task_id][1], e.last_tool]
                self.background_changed.emit(self.thread.id)
        elif isinstance(e, BackgroundDone):
            info = self._background.pop(e.task_id, None)
            if info is not None:
                mark, verb = _DONE_LINE.get(e.status, ("■", e.status))
                kind = {"command": "Command", "subagent": "Subagent"}.get(
                    info[0], info[0].replace("_", " ").capitalize())
                self._add("tool", f"{mark} {kind} {verb}" + (f": {e.summary}" if e.summary else ""))
                self.background_changed.emit(self.thread.id)
        elif isinstance(e, CommandsAvailable):
            self._store.set_commands(self.project.id, e.commands)
        elif isinstance(e, ToolUse):
            self._add("tool", f"{e.name}: {e.summary}" if e.summary else e.name)
        elif isinstance(e, PermissionAsked):
            card = PermissionCard(e.request_id, e.tool, e.summary, self._theme)
            card.decided.connect(self._on_decided)
            self._cards[e.request_id] = card
            self.view.append_widget(card)
            self._set_status("needs_permission")
            if len(self._cards) == 1:
                self.permission_waiting.emit(self.thread.id, True)
        elif isinstance(e, Notice):
            self._add("notice", e.text_en)
        elif isinstance(e, AgentFailed):
            self._add("error", e.message)
            if self._resuming:
                self._add("notice", "Could not resume the saved session. Start a New thread in this chat "
                                    "for a fresh session.")
            self._last_agent = None  # a later turn's tokens must not land on this turn's reply
            self._swallow_turn_done = True  # a companion TurnDone from ResultMessage must not emit turn_finished
            self._turn_over()
            if self._handoff is not None:
                self._handoff_error = e.message
                self._finish_handoff()
                return
            self.turn_failed.emit(self.thread.id, e.message)
        elif isinstance(e, TurnDone):
            if self._last_agent is not None and (e.tokens_in is not None or e.tokens_out is not None):
                self._store.update_message(self._last_agent, tokens_in=e.tokens_in, tokens_out=e.tokens_out)
                self.view.update_message(self._store.message(self._last_agent))
            reply, self._last_agent = self._last_agent, None
            self._turn_over()
            if self._handoff is not None:
                self._finish_handoff()
            elif e.failed or self._swallow_turn_done:
                self._swallow_turn_done = False
            elif e.stopped:
                self.turn_stopped.emit(self.thread.id)
            else:
                self.turn_finished.emit(self.thread.id, reply)
                self._update_handoff_banner()

    def _on_decided(self, request_id: str, decision: str) -> None:
        self._cards.pop(request_id, None)
        if self._session is not None:
            self._session.answer_permission(request_id, decision)
        if not self._cards:
            self._set_status("working")
            self.permission_waiting.emit(self.thread.id, False)

    def _turn_over(self) -> None:
        for card in self._cards.values():  # the turn ended without an answer: the agent got no permission
            card.lock("deny")
        if self._cards:
            self._cards.clear()
            self.permission_waiting.emit(self.thread.id, False)
        busy = self._session is not None and self._session.busy
        self.composer.set_busy(busy)
        if not busy and self._handoff_queued is not None and self._handoff is None:
            done, self._handoff_queued = self._handoff_queued, None
            QTimer.singleShot(0, lambda: self._closed or self.write_handoff(done))  # after this turn's signals
        self._set_status("working" if busy else "idle" if self._active else "new")

    def _add(self, role: str, text_en: str, choice: Choice | None = None):
        m = self._store.add_message(self.thread.id, role, text_en=text_en, model=choice and choice.model,
                                    effort=choice and choice.effort)
        self.view.append(m)
        return m

    def _set_status(self, status: str) -> None:
        if status != self._status:
            self._status = status
            self.status_changed.emit(self.thread.id, status)


def session_factory(thread: Thread, store: Store) -> SessionFactory:
    from agent_panel.agents.agy import AgySession
    from agent_panel.agents.claude import ClaudeSession

    if thread.agent == "agy":
        return AgySession
    user_settings = store.get_setting("claude_user_settings", "1") == "1"
    return lambda thread_id, cwd, sid: ClaudeSession(thread_id, cwd, sid, user_settings=user_settings)


def connect_engine_switch(window, worker, store, models_dir: Path, make=None, built: dict | None = None) -> None:
    """Settings → Translation changed: next job runs on the new engines, no restart."""
    if make is None:
        from agent_panel.translate.engines import make_translator as make

    def switch():
        try:
            translator, warnings = make(store, models_dir, built=built)
        except RuntimeError as e:
            window.show_warnings([f"Translator models: {e}. Messages can only be sent as is."])
            return
        worker.set_translator(translator)
        if warnings:
            window.show_warnings(warnings)

    window.translation_engines_changed.connect(switch)


def main() -> int:
    from agent_panel.agents.models import AGY_CATALOG
    from agent_panel.checks import run_checks
    from agent_panel.paths import DATA_DIR, MODELS_DIR, ensure_dirs
    from agent_panel.translate.engines import RoutedTranslator, engine_translators, make_translator
    from agent_panel.ui.main_window import MainWindow
    from agent_panel.ui.notifier import Notifier
    from agent_panel.ui.splash import BootSplash
    from agent_panel.ui.theme import apply_theme, load_theme
    from agent_panel.workspace import Workspace

    from agent_panel.console import attach_hidden_console, redirect_output, set_app_id

    # Set before ctranslate2 or llama_cpp loads its OpenMP DLL so switching engines never aborts the process.
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    ensure_dirs()
    redirect_output(DATA_DIR / "panel.log")  # started by the shortcut (pythonw): keep errors
    attach_hidden_console()
    set_app_id("BabelDeck")
    app = QApplication(sys.argv)
    app.setApplicationName("BabelDeck")
    store = Store(DATA_DIR / "panel.db")
    theme = load_theme(store.get_setting("theme", "default"))
    apply_theme(app, theme)
    logo = theme.path(theme.value("splash.logo"))
    if logo:
        app.setWindowIcon(QIcon(str(logo)))
    warnings = list(theme.warnings)
    built: dict = {}  # engine id -> translators, shared with Settings switches so loaded models are reused
    try:
        translator, engine_warnings = make_translator(store, MODELS_DIR, built=built)
        warnings += engine_warnings
    except RuntimeError as e:  # jobs fail and the composer offers "Send as is"
        warnings.append(f"Translator models: {e}. Messages can only be sent as is.")
        translator = RoutedTranslator(engine_translators("opus", MODELS_DIR))
    worker = TranslationWorker(translator)
    del translator  # only the worker may hold it: after a switch the old model must be freeable
    worker.start()

    workspace = Workspace(store, worker, theme)
    window = MainWindow(store, theme, workspace)
    window.show_warnings(warnings)
    connect_engine_switch(window, worker, store, MODELS_DIR, built=built)
    notifier = Notifier(theme, store, window.is_thread_visible)
    window.attach_notifier(notifier)

    splash = None
    if store.get_setting("splash", "1") == "1" and theme.value("splash.enabled"):
        splash = BootSplash(theme)
        splash.finished.connect(lambda _ok: window.showMaximized())
        splash.show()
        splash.start(run_checks(DATA_DIR / "panel.db", MODELS_DIR, theme, agy_catalog=AGY_CATALOG))
    else:
        threading.Thread(target=AGY_CATALOG.models, daemon=True).start()  # the splash check does this otherwise
        window.showMaximized()
    code = app.exec()
    if splash is not None:
        splash.stop()
    notifier.close()
    workspace.shutdown()
    worker.shutdown()
    store.close()
    return code
