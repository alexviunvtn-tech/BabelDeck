"""Coordinator of a project's team: thread controllers, task rules, Activity and notifications."""
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime, timezone
from typing import Callable, Literal

from PySide6.QtCore import QObject, Signal

from agent_panel.agents.models import AGY_CATALOG, AgyModel, Choice, default_choice
from agent_panel.app import (ATTACH_NOTICE, SessionFactory, ThreadController,
                             session_factory as default_session_factory)
from agent_panel.importers import FoundSession, read_session
from agent_panel.orders import HANDOFF_TASK, OrderError, check_refs, parse_order, strip_mention
from agent_panel.store import Agent, Chat, Project, Store, Thread
from agent_panel.terminal import open_in_terminal, terminal_command
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.composer import FileRef
from agent_panel.ui.theme import Theme

SUMMARY_CHARS = 300
BriefOwner = Literal["project", "chat"]


@dataclass(frozen=True)
class ImportItem:
    session: FoundSession
    project_name: str  # used when the folder has no project yet
    chat: int | str  # an existing chat's id, or the title of a chat to make (or find) in the target project


@dataclass(frozen=True)
class ActivityItem:
    kind: Literal["permission", "review"]
    project_id: int
    chat_id: int
    thread_id: int
    title: str
    since: str


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")  # same form as SQLite datetime('now')


class Workspace(QObject):
    activity_changed = Signal()
    thread_opened = Signal(int)  # thread_id
    notify = Signal(str, str, int)  # title, body, thread_id
    brief_changed = Signal(str, int)  # owner ("project" | "chat") and its id: the brief or its state changed
    thread_status = Signal(int, int, str)  # thread_id, chat_id, idle | working | needs_permission | new
    import_progress = Signal(int, int)  # sessions done, total
    chat_added = Signal(int)  # a chat made outside MainWindow.new_chat (Move to chat… → New chat…)
    import_finished = Signal(int, list)  # threads imported, problems (one line each); ids in last_imported

    def __init__(self, store: Store, worker: TranslationWorker, theme: Theme,
                 session_factory: Callable[[Thread, Store], SessionFactory] = default_session_factory,
                 agy_models: Callable[[], list[AgyModel]] | None = None):
        super().__init__()
        self._store, self._worker, self._theme, self._factory = store, worker, theme, session_factory
        self.agy_models = agy_models or AGY_CATALOG.models  # Antigravity models for pickers and stale choices
        self._controllers: dict[int, ThreadController] = {}
        self._waiting: dict[int, str] = {}  # thread_id -> since, threads that wait for a permission answer
        self._summaries: dict[int, int] = {}  # agent message id -> feed item id, to add the Russian text later
        self._jobs: dict[str, Callable[[str | None], None]] = {}  # translation job -> callback(result or None)
        self._error_jobs: dict[str, Callable[[str], None]] = {}  # optional error callback(error_text)
        self._brief_jobs: dict[tuple[str, int], str] = {}  # (owner, id) -> Russian brief being translated now
        self._brief_failed: dict[tuple[str, int], str] = {}  # (owner, id) -> Russian brief whose translation failed
        self._n = 0
        self._import_lock = threading.Lock()
        self._import_thread: threading.Thread | None = None
        self.read_session = read_session  # tests put a fake here
        self.last_imported: list[int] = []  # thread ids of the last finished import, in plan order
        worker.done.connect(self._on_translated)
        worker.failed.connect(self._on_translation_failed)

    # ------------------------------------------------------------ threads

    def controller(self, thread_id: int) -> ThreadController:
        if thread_id not in self._controllers:
            thread = self._store.thread(thread_id)
            chat = self._store.chat(thread.chat_id)
            project = self._store.project(chat.project_id)
            ctrl = ThreadController(
                thread, chat, project, self._store, self._worker,
                self._factory(thread, self._store), self._theme,
                brief=lambda pid=project.id: self.brief_for_prompt("project", pid),
                chat_brief=lambda tid=thread_id: self.brief_for_prompt(
                    "chat", self._controllers[tid].chat.id if tid in self._controllers else self._store.thread(tid).chat_id),
                agy_models=self.agy_models)
            ctrl.order_sent.connect(self._on_order_sent)
            ctrl.status_changed.connect(self._on_status_changed)
            ctrl.turn_finished.connect(self._on_turn_finished)
            ctrl.turn_failed.connect(self._on_turn_failed)
            ctrl.turn_stopped.connect(self._on_turn_stopped)
            ctrl.permission_waiting.connect(self._on_permission_waiting)
            ctrl.message_translated.connect(self._on_message_translated)
            ctrl.continue_requested.connect(self._on_continue_requested)
            self._controllers[thread_id] = ctrl
        return self._controllers[thread_id]

    def add_project(self, name: str, path: Path, first_chat: str = "General") -> tuple[Project, Chat]:
        """A project never starts empty: it gets its first chat at once."""
        project = self._store.add_project(name, path)
        return project, self._store.add_chat(project.id, first_chat)

    def add_chat(self, project_id: int, title: str) -> Chat:
        chat = self._store.add_chat(project_id, title)
        self.chat_added.emit(chat.id)
        return chat

    @property
    def importing(self) -> bool:
        with self._import_lock:
            return self._import_thread is not None and self._import_thread.is_alive()

    def import_sessions(self, plan: list[ImportItem]) -> bool:
        """Import sessions in the background: projects and chats are made as needed, each session's history is read
        and stored with its thread in one transaction. import_progress / import_finished report back.
        Returns False if another import is already running."""
        with self._import_lock:
            if self._import_thread is not None and self._import_thread.is_alive():
                return False
            t = threading.Thread(target=self._import, args=(list(plan),), daemon=True, name="import-sessions")
            self._import_thread = t
            t.start()
            return True

    def _import(self, plan: list[ImportItem]) -> None:
        problems: list[str] = []
        done: list[int] = []
        made: dict[tuple[int, str], int] = {}  # (project id, chat title casefolded) -> chat id, made in this run
        for n, item in enumerate(plan, 1):
            s = item.session
            try:
                chat_id = self._import_chat(item, made)
                messages, note = self.read_session(s)
                thread = self._store.add_imported_thread(chat_id, s.title or s.session_id[:8], s.agent, s.session_id,
                                                         messages, note)
                done.append(thread.id)
            except sqlite3.IntegrityError:
                problems.append(f"{s.title}: already in BabelDeck")
            except Exception as e:  # one bad session must not stop the rest
                problems.append(f"{s.title}: {e}")
            self.import_progress.emit(n, len(plan))
        self.last_imported = done
        self.import_finished.emit(len(done), problems)

    def _import_chat(self, item: ImportItem, made: dict[tuple[int, str], int]) -> int:
        if isinstance(item.chat, int):
            return item.chat
        key_title = item.chat.casefold()
        project = self._store.project_by_path(item.session.folder)
        if project is None:
            project, chat = self.add_project(item.project_name or item.session.folder.name, item.session.folder,
                                             first_chat=item.chat)
            made[(project.id, key_title)] = chat.id
        key = (project.id, key_title)
        if key not in made:  # a chat of that title already there ("Imported" from an earlier import) is reused
            same = next((c for c in self._store.chats(project.id) if c.title.casefold() == key_title), None)
            made[key] = same.id if same else self._store.add_chat(project.id, item.chat).id
        return made[key]

    def move_thread(self, thread_id: int, chat_id: int) -> None:
        """The thread, its task and its feed rows go to another chat of the same project. A running turn goes on:
        the session is not touched, only the controller learns its new chat (badges, the new chat's brief)."""
        old_id = self._store.thread(thread_id).chat_id
        if old_id == chat_id:
            return
        self._store.move_thread(thread_id, chat_id)
        old, new = self._store.chat(old_id), self._store.chat(chat_id)
        # no thread_id on these rows: they stay in their chat if the thread moves again
        for at, text in ((old, f"→ #{thread_id} moved to {new.title}"), (new, f"← #{thread_id} moved from {old.title}")):
            self._store.add_feed(at.id, "status", text_ru=text, text_en=text)
        ctrl = self._controllers.get(thread_id)
        if ctrl is not None:
            ctrl.chat = new
            ctrl.thread = self._store.thread(thread_id)
            self.thread_status.emit(thread_id, chat_id, ctrl.status)
        self.activity_changed.emit()

    def post(self, chat_id: int, text_en: str, text_ru: str, choice: Choice | None = None,
             files: list[FileRef] = ()) -> None:
        """A chat message. '@agent' first opens a thread with a task; anything else is a note.
        The agent and '#N' refs come from the Russian original only: the translator may mangle them.
        choice: the new thread's model and effort; None = the defaults from Settings.
        files: already in the project folder (the composer copied them); shown in the feed, listed to the agent."""
        order = parse_order(text_ru)
        project_id = self._store.chat(chat_id).project_id
        if order.agent is None:
            first_in_project = bool(files) and not self._store.has_attachments(project_id)
            item = self._store.add_feed(chat_id, "note", text_ru=text_ru, text_en=text_en)
            self._attach_to_feed(project_id, item.id, files)
            if first_in_project:
                self._store.add_feed(chat_id, "status", text_ru=ATTACH_NOTICE, text_en=ATTACH_NOTICE)
            return
        check_refs(order, self._store, project_id)
        thread, order_feed_id = self._open(chat_id, order.agent, order.body, text_ru, text_en, choice=choice)
        self.controller(thread.id).send_order(strip_mention(text_en, order.agent, order.body), order.body,
                                              order.refs, files)
        # after the thread's own rows: its first-attachment notice must see an empty project
        self._attach_to_feed(project_id, order_feed_id, files)

    def _attach_to_feed(self, project_id: int, feed_id: int, files: list[FileRef]) -> None:
        for path_rel, name, kind in files:
            self._store.add_attachment(project_id, path_rel, name, kind, feed_id=feed_id)

    def _open(self, chat_id: int, agent: Agent, body_ru: str, text_ru: str, text_en: str | None,
              task_id: int | None = None, choice: Choice | None = None) -> tuple[Thread, int]:
        choice = choice or self.default_choice(agent)  # copied: later changes to the defaults leave it alone
        thread = self._store.add_thread(chat_id, body_ru[:60] or "thread", agent, choice.model, choice.effort)
        if task_id is None:
            self._store.add_task(chat_id, body_ru[:80], agent, thread.id, "working")
        else:
            self._store.update_task(task_id, agent=agent, thread_id=thread.id, status="working")
        feed_item = self._store.add_feed(chat_id, "order", thread.id, text_ru=text_ru, text_en=text_en)
        self.thread_opened.emit(thread.id)
        self.activity_changed.emit()
        return thread, feed_item.id

    def continue_thread(self, thread_id: int, extra_ru: str = "") -> None:
        """The thread writes a handoff note (after its running turn); a new thread of the same chat, agent, model
        and effort starts from it and takes over the task. extra_ru: Master's addition, translated like a message.
        No note (failure, Stop): nothing moves, the old thread says why."""
        self.controller(thread_id).write_handoff(
            lambda note: note is not None and self._continue_from(thread_id, note, extra_ru))

    def _on_continue_requested(self, thread_id: int) -> None:
        self.continue_thread(thread_id)

    def _continue_from(self, old_id: int, note_en: str, extra_ru: str) -> None:
        if not self._store.thread_exists(old_id):  # deleted while the note was being written
            return
        old = self._store.thread(old_id)
        new = self._store.add_thread(old.chat_id, f"{old.title} (cont.)", old.agent, old.model, old.effort)
        self._store.set_thread_continued_in(old_id, new.id)
        task = self._store.task_for_thread(old_id)
        if task is not None:
            self._store.update_task(task.id, thread_id=new.id, status="working")
        self.controller(old_id).add_notice(f"Continued in #{new.id}")
        line = f"↪ #{old_id} continued in #{new.id}"
        self._store.add_feed(old.chat_id, "status", new.id, text_ru=line, text_en=line)
        self.thread_opened.emit(new.id)
        self.activity_changed.emit()
        body_ru = f"↪ #{old_id}" + (f"\n\n{extra_ru}" if extra_ru.strip() else "")

        def send(extra_en: str) -> None:
            if self._store.thread_exists(new.id):
                body_en = HANDOFF_TASK + (f"\n\n{extra_en}" if extra_en else "")
                self.controller(new.id).send_order(body_en, body_ru, (), notes=[(old_id, "handoff note", note_en)])

        if extra_ru.strip():
            self.translate(extra_ru, lambda en: send(en or extra_ru))
        else:
            send("")

    def terminal_command(self, thread_id: int) -> tuple[list[str] | None, str]:
        """(command, why not) for Open in terminal."""
        thread = self._store.thread(thread_id)
        if not thread.agent_session_id:
            return None, "This thread has no session yet: send a message first."
        cmd = terminal_command(thread.agent, self._store.project_of_thread(thread_id).path, thread.agent_session_id)
        if cmd is None:
            return None, ("Antigravity cannot be opened in a terminal." if thread.agent == "agy"
                          else "This session cannot be opened in a terminal.")
        return cmd, ""

    def open_in_terminal(self, thread_id: int) -> str | None:
        """Hands the session to a terminal; a running turn is cut off. Returns an error text or None."""
        cmd, why = self.terminal_command(thread_id)
        if cmd is None:
            return why
        ctrl = self.controller(thread_id)
        if ctrl.busy:  # the turn is cut off: the task must not stay "working" forever
            self._set_task(thread_id, status="needs_review", note="Stopped before the agent finished.")
        ctrl.detach()
        self._waiting.pop(thread_id, None)
        self.activity_changed.emit()
        try:
            open_in_terminal(cmd)
        except OSError as e:
            ctrl.resume_here()
            return f"Could not open a terminal: {e}"
        return None

    def default_choice(self, agent: Agent) -> Choice:
        return default_choice(self._store, agent)

    def close_thread(self, thread_id: int) -> None:
        ctrl = self._controllers.pop(thread_id, None)
        if ctrl is not None:
            if ctrl.busy:  # the turn is cut off: the task must not stay "working" forever
                self._set_task(thread_id, status="needs_review", note="Stopped before the agent finished.")
            for sig, slot in ((ctrl.order_sent, self._on_order_sent), (ctrl.status_changed, self._on_status_changed),
                              (ctrl.turn_finished, self._on_turn_finished),
                              (ctrl.turn_failed, self._on_turn_failed),
                              (ctrl.turn_stopped, self._on_turn_stopped),
                              (ctrl.permission_waiting, self._on_permission_waiting),
                              (ctrl.message_translated, self._on_message_translated),
                              (ctrl.continue_requested, self._on_continue_requested)):
                try:
                    sig.disconnect(slot)
                except RuntimeError:
                    pass
            ctrl.close()
            ctrl.widget.deleteLater()  # the window took it out of its pane before closing the thread
        if self._waiting.pop(thread_id, None) is not None:
            self.activity_changed.emit()

    def delete_thread(self, thread_id: int) -> None:
        self.close_thread(thread_id)
        self._store.delete_thread(thread_id)
        self.activity_changed.emit()

    def _close_chat_threads(self, chat_id: int) -> None:
        for thread in self._store.threads(chat_id, include_archived=True):
            self.close_thread(thread.id)

    def delete_chat(self, chat_id: int) -> None:
        """Sessions close first, then the panel's rows go; attachment files stay in the project folder."""
        self._close_chat_threads(chat_id)
        self._store.delete_chat(chat_id)
        self.activity_changed.emit()

    def archive_chat(self, chat_id: int, archived: bool) -> None:
        if archived:
            self._close_chat_threads(chat_id)
        self._store.set_chat_archived(chat_id, archived)
        self.activity_changed.emit()

    def delete_project(self, project_id: int) -> None:
        for chat in self._store.chats(project_id, include_archived=True):
            self._close_chat_threads(chat.id)
        self._store.delete_project(project_id)
        self.activity_changed.emit()

    def shutdown(self) -> None:
        for thread_id in list(self._controllers):
            self.close_thread(thread_id)
        with self._import_lock:
            imp = self._import_thread
        if imp is not None and imp.is_alive():
            imp.join(timeout=10)

    # ------------------------------------------------------------ tasks (Done and Return are Master's only)

    def mark_done(self, task_id: int) -> None:
        task = self._store.task(task_id)
        self._store.update_task(task_id, status="done")
        self._store.add_feed(task.chat_id, "status", task.thread_id, text_ru=f"✓ Done: {task.title}",
                             text_en=f"✓ Done: {task.title}")
        self.activity_changed.emit()

    def return_task(self, task_id: int, comment_en: str, comment_ru: str, refs: tuple[int, ...] = ()) -> None:
        task = self._store.task(task_id)
        if task.thread_id is None:
            return
        if not self.controller(task.thread_id).send_order(comment_en, comment_ru, refs):
            return  # open in a terminal: the thread said why, the task stays as it was
        self._store.update_task(task_id, status="working", note=None)
        self._store.add_feed(task.chat_id, "status", task.thread_id, text_ru=f"↩ Returned: {task.title}",
                             text_en=f"↩ Returned: {task.title}")
        self.activity_changed.emit()

    def return_with_comment(self, task_id: int, comment_ru: str) -> None:
        """Return from the UI: checked like a message in the thread ('#N' refs, no other agent), then translated
        (sent in Russian if that fails). Raises OrderError with a hint for the UI."""
        task = self._store.task(task_id)
        if task.thread_id is None:
            raise OrderError("This task has no thread yet.")
        hint = self.controller(task.thread_id).validate(comment_ru)
        if hint:
            raise OrderError(hint)
        order = parse_order(comment_ru)
        self.translate(comment_ru, lambda en: self._return_if_alive(
            task.id, task.thread_id,
            strip_mention(en, order.agent, order.body) if en and order.agent else en or order.body,
            order.body, order.refs))

    def _return_if_alive(self, task_id: int, thread_id: int, comment_en: str, comment_ru: str,
                         refs: tuple[int, ...]) -> None:
        if self._store.thread_exists(thread_id):  # deleted while the comment was being translated
            self.return_task(task_id, comment_en, comment_ru, refs)

    def assign(self, task_id: int, agent: Agent) -> int:
        """A todo task gets a new thread; its title is the order, sent in English once translated."""
        task = self._store.task(task_id)
        thread, _feed_id = self._open(task.chat_id, agent, task.title, task.title, None, task_id)
        self.translate(task.title, lambda en: self._send_if_alive(thread.id, en or task.title, task.title))
        return thread.id

    def _send_if_alive(self, thread_id: int, body_en: str, body_ru: str) -> None:
        if self._store.thread_exists(thread_id):  # deleted while the order was being translated
            self.controller(thread_id).send_order(body_en, body_ru, ())

    def activity(self) -> list[ActivityItem]:
        items = []
        for thread_id, since in self._waiting.items():
            chat = self._store.chat(self._store.thread(thread_id).chat_id)
            items.append(ActivityItem("permission", chat.project_id, chat.id, thread_id, self._title(thread_id), since))
        for t in self._store.tasks(status="needs_review"):
            if t.thread_id is not None:
                items.append(ActivityItem("review", self._store.chat(t.chat_id).project_id, t.chat_id, t.thread_id,
                                          t.title, t.updated_at))
        return items

    # ------------------------------------------------------------ briefs: one per project, one per chat

    def _brief_row(self, owner: BriefOwner, owner_id: int) -> Project | Chat:
        return self._store.project(owner_id) if owner == "project" else self._store.chat(owner_id)

    def save_brief(self, owner: BriefOwner, owner_id: int, brief_ru: str) -> None:
        """Running threads keep what they got; new threads get this brief once its translation is ready."""
        (self._store.set_project_brief if owner == "project" else self._store.set_chat_brief)(owner_id, brief_ru)
        self._brief_failed.pop((owner, owner_id), None)
        self.brief_for_prompt(owner, owner_id)  # starts the translation unless the cached one is for this text
        self._brief_settled(owner, owner_id)

    def brief_for_prompt(self, owner: BriefOwner, owner_id: int) -> tuple[str | None, bool]:
        """(text for the agent, ready). Not ready while the current brief's translation is on its way."""
        row = self._brief_row(owner, owner_id)
        state = self.brief_state(owner, owner_id)
        if state == "empty":
            return None, True
        if state == "translated":
            return row.brief_en, True
        if state == "failed":
            return row.brief_ru, True
        key = (owner, owner_id)
        if self._brief_jobs.get(key) != row.brief_ru:
            source = row.brief_ru
            self._brief_jobs[key] = source
            self.translate(source, lambda en: self._on_brief(owner, owner_id, source, en),
                           f"brief:{owner}:{owner_id}")
        return None, False

    def brief_state(self, owner: BriefOwner, owner_id: int) -> Literal["empty", "translated", "translating", "failed"]:
        row = self._brief_row(owner, owner_id)
        if not row.brief_ru.strip():
            return "empty"
        if row.brief_en is not None and row.brief_en_of == row.brief_ru:
            return "translated"
        return "failed" if self._brief_failed.get((owner, owner_id)) == row.brief_ru else "translating"

    def _on_brief(self, owner: BriefOwner, owner_id: int, source_ru: str, brief_en: str | None) -> None:
        key = (owner, owner_id)
        if self._brief_jobs.get(key) != source_ru:
            return  # the brief was edited again: a newer translation is on its way
        del self._brief_jobs[key]
        if not (self._store.project_exists if owner == "project" else self._store.chat_exists)(owner_id):
            return
        if brief_en is None:
            self._brief_failed[key] = source_ru
        elif owner == "project":
            self._store.set_project_brief_en(owner_id, brief_en, source_ru)
        else:
            self._store.set_chat_brief_en(owner_id, brief_en, source_ru)
        self._brief_settled(owner, owner_id)

    def _brief_settled(self, owner: BriefOwner, owner_id: int) -> None:
        for ctrl in list(self._controllers.values()):
            if (ctrl.project if owner == "project" else ctrl.chat).id == owner_id:
                ctrl.brief_ready()
        self.brief_changed.emit(owner, owner_id)

    # ------------------------------------------------------------ controller signals

    def _title(self, thread_id: int) -> str:
        task = self._store.task_for_thread(thread_id)
        return task.title if task else self._store.thread(thread_id).title

    def _set_task(self, thread_id: int, **fields) -> None:
        task = self._store.task_for_thread(thread_id)
        if task is not None and task.status != "done":
            self._store.update_task(task.id, **fields)

    def _on_status_changed(self, thread_id: int, status: str) -> None:
        self.thread_status.emit(thread_id, self._controllers[thread_id].chat.id, status)

    def _on_order_sent(self, thread_id: int) -> None:
        task = self._store.task_for_thread(thread_id)
        if task is not None and task.status != "working":
            self._store.update_task(task.id, status="working")  # Master wrote again: the task is back in work
            self.activity_changed.emit()

    def _on_turn_finished(self, thread_id: int, reply_id: int | None) -> None:
        queued = self._controllers[thread_id].busy  # more of Master's messages are still being worked on
        if reply_id is not None:
            m = self._store.message(reply_id)
            item = self._store.add_feed(self._store.thread(thread_id).chat_id, "summary", thread_id,
                                        text_ru=(m.text_ru or "")[:SUMMARY_CHARS] or None,
                                        text_en=(m.text_en or "")[:SUMMARY_CHARS])
            if not m.text_ru:
                self._summaries[reply_id] = item.id
        if not queued:
            self._set_task(thread_id, status="needs_review")
            self.notify.emit(f"Ready for review — #{thread_id} {self._title(thread_id)}", self._place(thread_id),
                             thread_id)
        self.activity_changed.emit()

    def _on_turn_failed(self, thread_id: int, message: str) -> None:
        if self._controllers[thread_id].busy:
            self._set_task(thread_id, note=message)  # queued messages still run; review comes after them
            self.activity_changed.emit()
            return
        self._set_task(thread_id, status="needs_review", note=message)
        self.notify.emit(f"Agent failed — #{thread_id} {self._title(thread_id)}", message, thread_id)
        self.activity_changed.emit()

    def _on_turn_stopped(self, thread_id: int) -> None:
        if not self._controllers[thread_id].busy:
            self._set_task(thread_id, status="needs_review", note="Stopped.")
        self.activity_changed.emit()

    def _on_permission_waiting(self, thread_id: int, waiting: bool) -> None:
        if waiting:
            self._waiting[thread_id] = _now()
            self.notify.emit(f"Permission needed — #{thread_id} {self._title(thread_id)}", self._place(thread_id),
                             thread_id)
        else:
            self._waiting.pop(thread_id, None)
        self.activity_changed.emit()

    def _on_message_translated(self, message_id: int, text_ru: str) -> None:
        if message_id in self._summaries:
            self._store.update_feed(self._summaries.pop(message_id), text_ru=text_ru[:SUMMARY_CHARS])

    def _place(self, thread_id: int) -> str:
        chat = self._store.chat(self._store.thread(thread_id).chat_id)
        return f"{self._store.project(chat.project_id).name} / {chat.title}"

    # ------------------------------------------------------------ own translations

    def translate(self, text_ru: str, then: Callable[[str | None], None], kind: str = "ws",
                  on_error: Callable[[str], None] | None = None) -> None:
        """Russian -> English on the shared worker; then(result) runs in the GUI thread, result None on failure.
        When on_error is given, failures call on_error(error_text) instead of then(None)."""
        self._n += 1
        job = f"{kind}:{self._n}"
        self._jobs[job] = then
        if on_error is not None:
            self._error_jobs[job] = on_error
        self._worker.submit(job, text_ru, "ru", "en")

    def _on_translation_failed(self, job: str, error: str) -> None:
        # worker signals come from its thread; a lambda here made a cycle that GC broke mid-emit and crashed PySide
        if job.startswith("out:"):
            parts = job.split(":")
            if len(parts) == 3 and parts[2].isdigit():
                self._summaries.pop(int(parts[2]), None)
        on_error = self._error_jobs.pop(job, None)
        if on_error is not None:
            self._jobs.pop(job, None)
            on_error(error)
            return
        self._on_translated(job, None)

    def _on_translated(self, job: str, result: str | None) -> None:
        self._error_jobs.pop(job, None)
        then = self._jobs.pop(job, None)
        if then is not None:
            then(result)
