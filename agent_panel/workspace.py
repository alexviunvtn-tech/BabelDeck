"""Coordinator of a project's team: thread controllers, task rules, Activity and notifications."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Literal

from PySide6.QtCore import QObject, Signal

from agent_panel.agents.models import AGY_CATALOG, AgyModel, Choice, default_choice
from agent_panel.app import ThreadController, SessionFactory, session_factory as default_session_factory
from agent_panel.orders import OrderError, check_refs, parse_order, strip_mention
from agent_panel.store import Agent, Store, Thread
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.theme import Theme

SUMMARY_CHARS = 300


@dataclass(frozen=True)
class ActivityItem:
    kind: Literal["permission", "review"]
    project_id: int
    thread_id: int
    title: str
    since: str


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")  # same form as SQLite datetime('now')


class Workspace(QObject):
    activity_changed = Signal()
    thread_opened = Signal(int)  # thread_id
    notify = Signal(str, str, int)  # title, body, thread_id
    brief_changed = Signal(int)  # project_id: the brief or its translation state changed
    thread_status = Signal(int, int, str)  # thread_id, project_id, idle | working | needs_permission | new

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
        self._brief_jobs: dict[int, str] = {}  # project_id -> Russian brief being translated now
        self._brief_failed: dict[int, str] = {}  # project_id -> Russian brief whose translation failed
        self._n = 0
        worker.done.connect(self._on_translated)
        worker.failed.connect(self._on_translation_failed)

    # ------------------------------------------------------------ threads

    def controller(self, thread_id: int) -> ThreadController:
        if thread_id not in self._controllers:
            thread = self._store.thread(thread_id)
            chat = self._store.chat(thread.chat_id)
            project = self._store.project(chat.project_id)
            ctrl = ThreadController(thread, chat, project, self._store, self._worker,
                                    self._factory(thread, self._store), self._theme,
                                    brief=lambda: self.brief_for_prompt(project.id), agy_models=self.agy_models)
            ctrl.order_sent.connect(self._on_order_sent)
            ctrl.status_changed.connect(self._on_status_changed)
            ctrl.turn_finished.connect(self._on_turn_finished)
            ctrl.turn_failed.connect(self._on_turn_failed)
            ctrl.permission_waiting.connect(self._on_permission_waiting)
            ctrl.message_translated.connect(self._on_message_translated)
            self._controllers[thread_id] = ctrl
        return self._controllers[thread_id]

    def post(self, chat_id: int, text_en: str, text_ru: str, choice: Choice | None = None) -> None:
        """A chat message. '@agent' first opens a thread with a task; anything else is a note.
        The agent and '#N' refs come from the Russian original only: the translator may mangle them.
        choice: the new thread's model and effort; None = the defaults from Settings."""
        order = parse_order(text_ru)
        if order.agent is None:
            self._store.add_feed(chat_id, "note", text_ru=text_ru, text_en=text_en)
            return
        check_refs(order, self._store, self._store.chat(chat_id).project_id)
        thread = self._open(chat_id, order.agent, order.body, text_ru, text_en, choice=choice)
        self.controller(thread.id).send_order(strip_mention(text_en), order.body, order.refs)

    def _open(self, chat_id: int, agent: Agent, body_ru: str, text_ru: str, text_en: str | None,
              task_id: int | None = None, choice: Choice | None = None) -> Thread:
        choice = choice or self.default_choice(agent)  # copied: later changes to the defaults leave it alone
        thread = self._store.add_thread(chat_id, body_ru[:60] or "thread", agent, choice.model, choice.effort)
        if task_id is None:
            self._store.add_task(chat_id, body_ru[:80], agent, thread.id, "working")
        else:
            self._store.update_task(task_id, agent=agent, thread_id=thread.id, status="working")
        self._store.add_feed(chat_id, "order", thread.id, text_ru=text_ru, text_en=text_en)
        self.thread_opened.emit(thread.id)
        self.activity_changed.emit()
        return thread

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
                              (ctrl.permission_waiting, self._on_permission_waiting),
                              (ctrl.message_translated, self._on_message_translated)):
                sig.disconnect(slot)
            ctrl.close()
            ctrl.widget.deleteLater()  # the window took it out of its pane before closing the thread
        if self._waiting.pop(thread_id, None) is not None:
            self.activity_changed.emit()

    def delete_thread(self, thread_id: int) -> None:
        self.close_thread(thread_id)
        self._store.delete_thread(thread_id)
        self.activity_changed.emit()

    def delete_project(self, project_id: int) -> None:
        for chat in self._store.chats(project_id, include_archived=True):
            for thread in self._store.threads(chat.id, include_archived=True):
                self.close_thread(thread.id)
        self._store.delete_project(project_id)
        self.activity_changed.emit()

    def shutdown(self) -> None:
        for thread_id in list(self._controllers):
            self.close_thread(thread_id)

    # ------------------------------------------------------------ tasks (Done and Return are Master's only)

    def mark_done(self, task_id: int) -> None:
        task = self._store.task(task_id)
        self._store.update_task(task_id, status="done")
        self._store.add_feed(task.chat_id, "status", task.thread_id, text_ru=f"✓ Done: {task.title}",
                             text_en=f"✓ Done: {task.title}")
        self.activity_changed.emit()

    def return_task(self, task_id: int, comment_en: str, comment_ru: str, refs: tuple[int, ...] = ()) -> None:
        task = self._store.task(task_id)
        self._store.update_task(task_id, status="working", note=None)
        self._store.add_feed(task.chat_id, "status", task.thread_id, text_ru=f"↩ Returned: {task.title}",
                             text_en=f"↩ Returned: {task.title}")
        self.controller(task.thread_id).send_order(comment_en, comment_ru, refs)
        self.activity_changed.emit()

    def return_with_comment(self, task_id: int, comment_ru: str) -> None:
        """Return from the UI: checked like a message in the thread ('#N' refs, no other agent), then translated
        (sent in Russian if that fails). Raises OrderError with a hint for the UI."""
        task = self._store.task(task_id)
        hint = self.controller(task.thread_id).validate(comment_ru)
        if hint:
            raise OrderError(hint)
        order = parse_order(comment_ru)
        self.translate(comment_ru, lambda en: self._return_if_alive(
            task.id, task.thread_id, strip_mention(en) if en and order.agent else en or order.body, order.body,
            order.refs))

    def _return_if_alive(self, task_id: int, thread_id: int, comment_en: str, comment_ru: str,
                         refs: tuple[int, ...]) -> None:
        if self._store.thread_exists(thread_id):  # deleted while the comment was being translated
            self.return_task(task_id, comment_en, comment_ru, refs)

    def assign(self, task_id: int, agent: Agent) -> int:
        """A todo task gets a new thread; its title is the order, sent in English once translated."""
        task = self._store.task(task_id)
        thread = self._open(task.chat_id, agent, task.title, task.title, None, task_id)
        self.translate(task.title, lambda en: self._send_if_alive(thread.id, en or task.title, task.title))
        return thread.id

    def _send_if_alive(self, thread_id: int, body_en: str, body_ru: str) -> None:
        if self._store.thread_exists(thread_id):  # deleted while the order was being translated
            self.controller(thread_id).send_order(body_en, body_ru, ())

    def activity(self) -> list[ActivityItem]:
        items = []
        for thread_id, since in self._waiting.items():
            project = self._store.project_of_thread(thread_id)
            items.append(ActivityItem("permission", project.id, thread_id, self._title(thread_id), since))
        for t in self._store.tasks(status="needs_review"):
            if t.thread_id is not None:
                items.append(ActivityItem("review", self._store.project_of_chat(t.chat_id).id, t.thread_id, t.title,
                                          t.updated_at))
        return items

    # ------------------------------------------------------------ brief

    def save_brief(self, project_id: int, brief_ru: str) -> None:
        """Running threads keep what they got; new threads get this brief once its translation is ready."""
        self._store.set_project_brief(project_id, brief_ru)
        self._brief_failed.pop(project_id, None)
        self.brief_for_prompt(project_id)  # starts the translation unless the cached one is for this text
        self._brief_settled(project_id)

    def brief_for_prompt(self, project_id: int) -> tuple[str | None, bool]:
        """(text for the agent, ready). Not ready while the current brief's translation is on its way."""
        ch = self._store.project(project_id)
        state = self.brief_state(project_id)
        if state == "empty":
            return None, True
        if state == "translated":
            return ch.brief_en, True
        if state == "failed":
            return ch.brief_ru, True
        if self._brief_jobs.get(project_id) != ch.brief_ru:
            source = ch.brief_ru
            self._brief_jobs[project_id] = source
            self.translate(source, lambda en: self._on_brief(project_id, source, en), f"brief:{project_id}")
        return None, False

    def brief_state(self, project_id: int) -> Literal["empty", "translated", "translating", "failed"]:
        ch = self._store.project(project_id)
        if not ch.brief_ru.strip():
            return "empty"
        if ch.brief_en is not None and ch.brief_en_of == ch.brief_ru:
            return "translated"
        return "failed" if self._brief_failed.get(project_id) == ch.brief_ru else "translating"

    def _on_brief(self, project_id: int, source_ru: str, brief_en: str | None) -> None:
        if self._brief_jobs.get(project_id) != source_ru:
            return  # the brief was edited again: a newer translation is on its way
        del self._brief_jobs[project_id]
        if not self._store.project_exists(project_id):
            return
        if brief_en is None:
            self._brief_failed[project_id] = source_ru
        else:
            self._store.set_project_brief_en(project_id, brief_en, source_ru)
        self._brief_settled(project_id)

    def _brief_settled(self, project_id: int) -> None:
        for ctrl in list(self._controllers.values()):
            if ctrl.project.id == project_id:
                ctrl.brief_ready()
        self.brief_changed.emit(project_id)

    # ------------------------------------------------------------ controller signals

    def _title(self, thread_id: int) -> str:
        task = self._store.task_for_thread(thread_id)
        return task.title if task else self._store.thread(thread_id).title

    def _set_task(self, thread_id: int, **fields) -> None:
        task = self._store.task_for_thread(thread_id)
        if task is not None and task.status != "done":
            self._store.update_task(task.id, **fields)

    def _on_status_changed(self, thread_id: int, status: str) -> None:
        self.thread_status.emit(thread_id, self._controllers[thread_id].project.id, status)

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
            self.notify.emit(f"Ready for review — #{thread_id} {self._title(thread_id)}", self._project_name(thread_id),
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

    def _on_permission_waiting(self, thread_id: int, waiting: bool) -> None:
        if waiting:
            self._waiting[thread_id] = _now()
            self.notify.emit(f"Permission needed — #{thread_id} {self._title(thread_id)}", self._project_name(thread_id),
                             thread_id)
        else:
            self._waiting.pop(thread_id, None)
        self.activity_changed.emit()

    def _on_message_translated(self, message_id: int, text_ru: str) -> None:
        if message_id in self._summaries:
            self._store.update_feed(self._summaries.pop(message_id), text_ru=text_ru[:SUMMARY_CHARS])

    def _project_name(self, thread_id: int) -> str:
        return "# " + self._store.project_of_thread(thread_id).name

    # ------------------------------------------------------------ own translations

    def translate(self, text_ru: str, then: Callable[[str | None], None], kind: str = "ws") -> None:
        """Russian -> English on the shared worker; then(result) runs in the GUI thread, result None on failure."""
        self._n += 1
        job = f"{kind}:{self._n}"
        self._jobs[job] = then
        self._worker.submit(job, text_ru, "ru", "en")

    def _on_translation_failed(self, job: str, _error: str) -> None:
        # worker signals come from its thread; a lambda here made a cycle that GC broke mid-emit and crashed PySide
        self._on_translated(job, None)

    def _on_translated(self, job: str, result: str | None) -> None:
        then = self._jobs.pop(job, None)
        if then is not None:
            then(result)
