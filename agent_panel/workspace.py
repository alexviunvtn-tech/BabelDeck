"""Coordinator of a project's team: thread controllers, task rules, Activity and notifications."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Literal

from PySide6.QtCore import QObject, Signal

from agent_panel.agents.models import AGY_CATALOG, AgyModel, Choice
from agent_panel.app import ChatController, SessionFactory, session_factory as default_session_factory
from agent_panel.orders import OrderError, check_refs, parse_order, strip_mention
from agent_panel.store import Agent, Chat, Store
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.theme import Theme

SUMMARY_CHARS = 300


@dataclass(frozen=True)
class ActivityItem:
    kind: Literal["permission", "review"]
    channel_id: int
    chat_id: int
    title: str
    since: str


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")  # same form as SQLite datetime('now')


class Workspace(QObject):
    activity_changed = Signal()
    thread_opened = Signal(int)  # chat_id
    notify = Signal(str, str, int)  # title, body, chat_id
    brief_changed = Signal(int)  # channel_id: the brief or its translation state changed
    thread_status = Signal(int, int, str)  # chat_id, channel_id, idle | working | needs_permission | new

    def __init__(self, store: Store, worker: TranslationWorker, theme: Theme,
                 session_factory: Callable[[Chat, Store], SessionFactory] = default_session_factory,
                 agy_models: Callable[[], list[AgyModel]] = AGY_CATALOG.models):
        super().__init__()
        self._store, self._worker, self._theme, self._factory = store, worker, theme, session_factory
        self._agy_models = agy_models
        self._controllers: dict[int, ChatController] = {}
        self._waiting: dict[int, str] = {}  # chat_id -> since, threads that wait for a permission answer
        self._summaries: dict[int, int] = {}  # agent message id -> feed item id, to add the Russian text later
        self._jobs: dict[str, Callable[[str | None], None]] = {}  # translation job -> callback(result or None)
        self._brief_jobs: dict[int, str] = {}  # channel_id -> Russian brief being translated now
        self._brief_failed: dict[int, str] = {}  # channel_id -> Russian brief whose translation failed
        self._n = 0
        worker.done.connect(self._on_translated)
        worker.failed.connect(self._on_translation_failed)

    # ------------------------------------------------------------ threads

    def controller(self, chat_id: int) -> ChatController:
        if chat_id not in self._controllers:
            chat = self._store.chat(chat_id)
            ctrl = ChatController(chat, self._store.channel(chat.channel_id), self._store, self._worker,
                                  self._factory(chat, self._store), self._theme,
                                  brief=lambda: self.brief_for_prompt(chat.channel_id), agy_models=self._agy_models)
            ctrl.order_sent.connect(self._on_order_sent)
            ctrl.status_changed.connect(self._on_status_changed)
            ctrl.turn_finished.connect(self._on_turn_finished)
            ctrl.turn_failed.connect(self._on_turn_failed)
            ctrl.permission_waiting.connect(self._on_permission_waiting)
            ctrl.message_translated.connect(self._on_message_translated)
            self._controllers[chat_id] = ctrl
        return self._controllers[chat_id]

    def post(self, channel_id: int, text_en: str, text_ru: str, choice: Choice | None = None) -> None:
        """A channel message. '@agent' first opens a thread with a task; anything else is a note.
        The agent and '#N' refs come from the Russian original only: the translator may mangle them.
        choice: the new thread's model and effort; None = the defaults from Settings."""
        order = parse_order(text_ru)
        if order.agent is None:
            self._store.add_feed(channel_id, "note", text_ru=text_ru, text_en=text_en)
            return
        check_refs(order, self._store, channel_id)
        chat = self._open(channel_id, order.agent, order.body, text_ru, text_en, choice=choice)
        self.controller(chat.id).send_order(strip_mention(text_en), order.body, order.refs)

    def _open(self, channel_id: int, agent: Agent, body_ru: str, text_ru: str, text_en: str | None,
              task_id: int | None = None, choice: Choice | None = None) -> Chat:
        choice = choice or self.default_choice(agent)  # copied: later changes to the defaults leave it alone
        chat = self._store.add_chat(channel_id, body_ru[:60] or "thread", agent, choice.model, choice.effort)
        if task_id is None:
            self._store.add_task(channel_id, body_ru[:80], agent, chat.id, "working")
        else:
            self._store.update_task(task_id, agent=agent, chat_id=chat.id, status="working")
        self._store.add_feed(channel_id, "order", chat.id, text_ru=text_ru, text_en=text_en)
        self.thread_opened.emit(chat.id)
        self.activity_changed.emit()
        return chat

    def default_choice(self, agent: Agent) -> Choice:
        """Settings → Agents; an empty value is Default."""
        return Choice(self._store.get_setting(f"{agent}_model", "") or None,
                      self._store.get_setting(f"{agent}_effort", "") or None)

    def close_thread(self, chat_id: int) -> None:
        ctrl = self._controllers.pop(chat_id, None)
        if ctrl is not None:
            if ctrl.busy:  # the turn is cut off: the task must not stay "working" forever
                self._set_task(chat_id, status="needs_review", note="Stopped before the agent finished.")
            for sig, slot in ((ctrl.order_sent, self._on_order_sent), (ctrl.status_changed, self._on_status_changed),
                              (ctrl.turn_finished, self._on_turn_finished),
                              (ctrl.turn_failed, self._on_turn_failed),
                              (ctrl.permission_waiting, self._on_permission_waiting),
                              (ctrl.message_translated, self._on_message_translated)):
                sig.disconnect(slot)
            ctrl.close()
            ctrl.widget.deleteLater()  # the window took it out of its pane before closing the thread
        if self._waiting.pop(chat_id, None) is not None:
            self.activity_changed.emit()

    def delete_thread(self, chat_id: int) -> None:
        self.close_thread(chat_id)
        self._store.delete_chat(chat_id)
        self.activity_changed.emit()

    def delete_channel(self, channel_id: int) -> None:
        for chat in self._store.chats(channel_id, include_archived=True):
            self.close_thread(chat.id)
        self._store.delete_channel(channel_id)
        self.activity_changed.emit()

    def shutdown(self) -> None:
        for chat_id in list(self._controllers):
            self.close_thread(chat_id)

    # ------------------------------------------------------------ tasks (Done and Return are Master's only)

    def mark_done(self, task_id: int) -> None:
        task = self._store.task(task_id)
        self._store.update_task(task_id, status="done")
        self._store.add_feed(task.channel_id, "status", task.chat_id, text_ru=f"✓ Done: {task.title}",
                             text_en=f"✓ Done: {task.title}")
        self.activity_changed.emit()

    def return_task(self, task_id: int, comment_en: str, comment_ru: str, refs: tuple[int, ...] = ()) -> None:
        task = self._store.task(task_id)
        self._store.update_task(task_id, status="working", note=None)
        self._store.add_feed(task.channel_id, "status", task.chat_id, text_ru=f"↩ Returned: {task.title}",
                             text_en=f"↩ Returned: {task.title}")
        self.controller(task.chat_id).send_order(comment_en, comment_ru, refs)
        self.activity_changed.emit()

    def return_with_comment(self, task_id: int, comment_ru: str) -> None:
        """Return from the UI: checked like a message in the thread ('#N' refs, no other agent), then translated
        (sent in Russian if that fails). Raises OrderError with a hint for the UI."""
        task = self._store.task(task_id)
        hint = self.controller(task.chat_id).validate(comment_ru)
        if hint:
            raise OrderError(hint)
        order = parse_order(comment_ru)
        self.translate(comment_ru, lambda en: self._return_if_alive(
            task.id, task.chat_id, strip_mention(en) if en and order.agent else en or order.body, order.body,
            order.refs))

    def _return_if_alive(self, task_id: int, chat_id: int, comment_en: str, comment_ru: str,
                         refs: tuple[int, ...]) -> None:
        if self._store.chat_exists(chat_id):  # deleted while the comment was being translated
            self.return_task(task_id, comment_en, comment_ru, refs)

    def assign(self, task_id: int, agent: Agent) -> int:
        """A todo task gets a new thread; its title is the order, sent in English once translated."""
        task = self._store.task(task_id)
        chat = self._open(task.channel_id, agent, task.title, task.title, None, task_id)
        self.translate(task.title, lambda en: self._send_if_alive(chat.id, en or task.title, task.title))
        return chat.id

    def _send_if_alive(self, chat_id: int, body_en: str, body_ru: str) -> None:
        if self._store.chat_exists(chat_id):  # deleted while the order was being translated
            self.controller(chat_id).send_order(body_en, body_ru, ())

    def activity(self) -> list[ActivityItem]:
        items = []
        for chat_id, since in self._waiting.items():
            chat = self._store.chat(chat_id)
            items.append(ActivityItem("permission", chat.channel_id, chat_id, self._title(chat_id), since))
        for t in self._store.tasks(status="needs_review"):
            if t.chat_id is not None:
                items.append(ActivityItem("review", t.channel_id, t.chat_id, t.title, t.updated_at))
        return items

    # ------------------------------------------------------------ brief

    def save_brief(self, channel_id: int, brief_ru: str) -> None:
        """Running threads keep what they got; new threads get this brief once its translation is ready."""
        self._store.set_brief(channel_id, brief_ru)
        self._brief_failed.pop(channel_id, None)
        self.brief_for_prompt(channel_id)  # starts the translation unless the cached one is for this text
        self._brief_settled(channel_id)

    def brief_for_prompt(self, channel_id: int) -> tuple[str | None, bool]:
        """(text for the agent, ready). Not ready while the current brief's translation is on its way."""
        ch = self._store.channel(channel_id)
        state = self.brief_state(channel_id)
        if state == "empty":
            return None, True
        if state == "translated":
            return ch.brief_en, True
        if state == "failed":
            return ch.brief_ru, True
        if self._brief_jobs.get(channel_id) != ch.brief_ru:
            source = ch.brief_ru
            self._brief_jobs[channel_id] = source
            self.translate(source, lambda en: self._on_brief(channel_id, source, en), f"brief:{channel_id}")
        return None, False

    def brief_state(self, channel_id: int) -> Literal["empty", "translated", "translating", "failed"]:
        ch = self._store.channel(channel_id)
        if not ch.brief_ru.strip():
            return "empty"
        if ch.brief_en is not None and ch.brief_en_of == ch.brief_ru:
            return "translated"
        return "failed" if self._brief_failed.get(channel_id) == ch.brief_ru else "translating"

    def _on_brief(self, channel_id: int, source_ru: str, brief_en: str | None) -> None:
        if self._brief_jobs.get(channel_id) != source_ru:
            return  # the brief was edited again: a newer translation is on its way
        del self._brief_jobs[channel_id]
        if not self._store.channel_exists(channel_id):
            return
        if brief_en is None:
            self._brief_failed[channel_id] = source_ru
        else:
            self._store.set_brief_en(channel_id, brief_en, source_ru)
        self._brief_settled(channel_id)

    def _brief_settled(self, channel_id: int) -> None:
        for ctrl in list(self._controllers.values()):
            if ctrl.chat.channel_id == channel_id:
                ctrl.brief_ready()
        self.brief_changed.emit(channel_id)

    # ------------------------------------------------------------ controller signals

    def _title(self, chat_id: int) -> str:
        task = self._store.task_for_chat(chat_id)
        return task.title if task else self._store.chat(chat_id).title

    def _set_task(self, chat_id: int, **fields) -> None:
        task = self._store.task_for_chat(chat_id)
        if task is not None and task.status != "done":
            self._store.update_task(task.id, **fields)

    def _on_status_changed(self, chat_id: int, status: str) -> None:
        self.thread_status.emit(chat_id, self._controllers[chat_id].chat.channel_id, status)

    def _on_order_sent(self, chat_id: int) -> None:
        task = self._store.task_for_chat(chat_id)
        if task is not None and task.status != "working":
            self._store.update_task(task.id, status="working")  # Master wrote again: the task is back in work
            self.activity_changed.emit()

    def _on_turn_finished(self, chat_id: int, reply_id: int | None) -> None:
        queued = self._controllers[chat_id].busy  # more of Master's messages are still being worked on
        if reply_id is not None:
            m = self._store.message(reply_id)
            item = self._store.add_feed(self._store.chat(chat_id).channel_id, "summary", chat_id,
                                        text_ru=(m.text_ru or "")[:SUMMARY_CHARS] or None,
                                        text_en=(m.text_en or "")[:SUMMARY_CHARS])
            if not m.text_ru:
                self._summaries[reply_id] = item.id
        if not queued:
            self._set_task(chat_id, status="needs_review")
            self.notify.emit(f"Ready for review — #{chat_id} {self._title(chat_id)}", self._channel_name(chat_id),
                             chat_id)
        self.activity_changed.emit()

    def _on_turn_failed(self, chat_id: int, message: str) -> None:
        if self._controllers[chat_id].busy:
            self._set_task(chat_id, note=message)  # queued messages still run; review comes after them
            self.activity_changed.emit()
            return
        self._set_task(chat_id, status="needs_review", note=message)
        self.notify.emit(f"Agent failed — #{chat_id} {self._title(chat_id)}", message, chat_id)
        self.activity_changed.emit()

    def _on_permission_waiting(self, chat_id: int, waiting: bool) -> None:
        if waiting:
            self._waiting[chat_id] = _now()
            self.notify.emit(f"Permission needed — #{chat_id} {self._title(chat_id)}", self._channel_name(chat_id),
                             chat_id)
        else:
            self._waiting.pop(chat_id, None)
        self.activity_changed.emit()

    def _on_message_translated(self, message_id: int, text_ru: str) -> None:
        if message_id in self._summaries:
            self._store.update_feed(self._summaries.pop(message_id), text_ru=text_ru[:SUMMARY_CHARS])

    def _channel_name(self, chat_id: int) -> str:
        return "# " + self._store.channel(self._store.chat(chat_id).channel_id).name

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
