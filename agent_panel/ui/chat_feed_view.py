"""A chat (a topic inside a project): header with both briefs, Tasks, the project's bookmarks; the feed of
orders, notes and results; the composer.
'@claude …' / '@agy …' as the first word opens a thread; any other message is a note for Master."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget
from shiboken6 import isValid

from agent_panel.orders import AGENT_ALIASES, OrderError, check_refs, parse_order
from agent_panel.store import FeedItem, Store
from agent_panel.workspace import Workspace

from .bookmarks import BookmarksBar
from .composer import Composer, FileRef, chip_row
from .dialogs import NewThreadDialog
from .theme import Theme

_FEED_NAMES = {"order": "FeedOrder", "note": "FeedNote", "summary": "FeedSummary", "status": "FeedStatus"}
_STATUS_TEXT = {"todo": "to do", "working": "working", "needs_review": "needs review", "done": "done"}


def _text(name: str, text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


class ChatHeader(QFrame):
    def __init__(self, theme: Theme):
        super().__init__()
        self.setObjectName("ChatHeader")
        self.title = QLabel()
        self.title.setObjectName("ChatTitle")
        self.path = QLabel()
        self.path.setObjectName("ChatPath")
        self.chat_brief_button = QPushButton("Chat brief")
        self.chat_brief_button.setObjectName("ChatBriefButton")
        self.chat_brief_button.setIcon(theme.icon("brief"))
        self.project_brief_button = QPushButton("Project brief")
        self.project_brief_button.setObjectName("ProjectBriefButton")
        self.project_brief_button.setIcon(theme.icon("project"))
        self.tasks_button = QPushButton("Tasks")
        self.tasks_button.setObjectName("TasksButton")
        self.tasks_button.setIcon(theme.icon("task"))
        self.new_thread_button = QPushButton("New thread")
        self.new_thread_button.setObjectName("NewThreadButton")
        self.new_thread_button.setIcon(theme.icon("thread"))
        self.bookmarks_slot = QHBoxLayout()  # the bookmarks bar goes here
        names = QVBoxLayout()
        names.addWidget(self.title)
        names.addWidget(self.path)
        top = QHBoxLayout()
        top.addLayout(names, 1)
        for b in (self.chat_brief_button, self.project_brief_button, self.tasks_button, self.new_thread_button):
            top.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addLayout(self.bookmarks_slot)


class ChatFeedView(QWidget):
    thread_requested = Signal(int)  # thread_id
    brief_requested = Signal(str, int)  # "chat" | "project", its id
    tasks_requested = Signal(int)  # chat_id
    hint = Signal(str)  # a short message for the status bar

    def __init__(self, chat_id: int, store: Store, workspace: Workspace, theme: Theme):
        super().__init__()
        self.setObjectName("ChatFeedView")
        self.chat_id = chat_id
        self.project_id = store.chat(chat_id).project_id
        self._store, self._ws, self._theme = store, workspace, theme
        self._next_choice = None  # model and effort picked in New thread, for the order it puts in the composer
        self._active = True  # MainWindow marks hidden chat views inactive to skip offscreen rebuilds
        self._dirty = False
        self._closed = False
        self._loaded_once = False

        self.header = ChatHeader(theme)
        self.header.chat_brief_button.clicked.connect(lambda: self.brief_requested.emit("chat", chat_id))
        self.header.project_brief_button.clicked.connect(lambda: self.brief_requested.emit("project", self.project_id))
        self.header.tasks_button.clicked.connect(lambda: self.tasks_requested.emit(chat_id))
        self.header.new_thread_button.clicked.connect(self._new_thread)
        self.bookmarks = BookmarksBar(self.project_id, store, theme)
        self.bookmarks.hint.connect(self.hint)
        self.header.bookmarks_slot.addWidget(self.bookmarks)

        self.feed_widget = QWidget()
        self.feed_widget.setObjectName("ChatFeed")
        self._feed = QVBoxLayout(self.feed_widget)
        self._feed.addStretch(1)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(self.feed_widget)

        self.composer = Composer(store, theme, validate=self.validate, completions=self.completions,
                                 project_root=lambda: store.project(self.project_id).path,
                                 commands=lambda agent: store.commands(self.project_id) if agent == "claude" else None)
        self.composer.edit.setPlaceholderText("Message… @claude or @agy first gives an order (Ctrl+Enter to send)")
        self.composer.translate_requested.connect(self._translate)
        self.composer.send_requested.connect(self._post)
        self.composer.stop_button.hide()  # stopping happens in a thread

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.header)
        lay.addWidget(self._scroll, 1)
        lay.addWidget(self.composer)
        workspace.activity_changed.connect(self._on_activity_changed)
        self.refresh()

    # ------------------------------------------------------------ public

    def set_active(self, active: bool) -> None:
        self._active = active
        if active and self._dirty:
            self.refresh()

    def release(self) -> None:
        self._closed = True
        try:
            self._ws.activity_changed.disconnect(self._on_activity_changed)
        except RuntimeError:
            pass

    def _on_activity_changed(self) -> None:
        if self._closed or not isValid(self):
            return
        if not self._active:
            self._dirty = True
            return
        self.refresh()

    def refresh(self) -> None:
        if self._closed or not isValid(self) or not self._store.chat_exists(self.chat_id):
            return  # deleted; the window drops this view
        self._dirty = False
        bar = self._scroll.verticalScrollBar()
        stick = (not self._loaded_once) or (bar.value() >= bar.maximum() - 4)
        saved_scroll = bar.value()
        project, chat = self._store.project(self.project_id), self._store.chat(self.chat_id)
        self.header.title.setText(f"{project.name} / # {chat.title}")
        self.header.path.setText(str(project.path))
        open_tasks = [t for t in self._store.tasks(chat_id=self.chat_id) if t.status != "done"]
        self.header.tasks_button.setText(f"Tasks ({len(open_tasks)})")
        while self._feed.count() > 1:  # keep the stretch at the end
            old = self._feed.takeAt(0).widget()
            old.setParent(None)  # gone at once, deleted when Qt is ready
            old.deleteLater()
        attachments_by_feed = self._store.attachments_for_chat_feeds(self.chat_id)
        for item in self._store.feed(self.chat_id):
            self._feed.insertWidget(self._feed.count() - 1,
                                    self._item(item, project.path, attachments_by_feed.get(item.id, ())))
        self._loaded_once = True
        bar.setValue(bar.maximum() if stick else min(saved_scroll, bar.maximum()))

    def feed_items(self) -> list[QWidget]:
        return [self._feed.itemAt(i).widget() for i in range(self._feed.count() - 1)]

    def validate(self, text_ru: str) -> str | None:
        try:
            check_refs(parse_order(text_ru), self._store, self.project_id)
        except OrderError as e:
            return str(e)
        return None

    def completions(self) -> list[str]:
        agents = [f"@{a}" for a in dict.fromkeys(AGENT_ALIASES.values())]
        chats = sorted(self._store.chats(self.project_id), key=lambda c: c.id != self.chat_id)  # this chat first
        return agents + [f"#{t.id} {c.title} · {t.title}" for c in chats for t in self._store.threads(c.id)]

    # ------------------------------------------------------------ feed items

    def _item(self, item: FeedItem, project_path=None, attachments=None) -> QWidget:
        frame = QFrame()
        frame.setObjectName(_FEED_NAMES[item.kind])
        lay = QVBoxLayout(frame)
        lay.addWidget(_text("FeedText", item.text_ru if item.text_ru is not None else item.text_en or ""))
        root = project_path if project_path is not None else self._store.project(self.project_id).path
        files = attachments if attachments is not None else self._store.attachments_for_feed(item.id)
        chips = chip_row(self._theme, root, files)
        if chips is not None:
            lay.addWidget(chips)
        if item.thread_id is not None and self._store.thread_exists(item.thread_id):
            if item.kind == "order":
                lay.addWidget(self._preview(item.thread_id))
            elif item.kind == "summary":
                link = QPushButton(f"Open thread #{item.thread_id}")
                link.setObjectName("OpenThreadButton")
                link.clicked.connect(lambda _=False, c=item.thread_id: self.thread_requested.emit(c))
                lay.addWidget(link, 0, Qt.AlignLeft)
        return frame

    def _preview(self, thread_id: int) -> QPushButton:
        thread = self._store.thread(thread_id)
        task = self._store.task_for_thread(thread_id)
        status = task.status if task else "working"
        n = self._store.reply_count(thread_id)
        button = QPushButton(f"#{thread_id} {thread.title}  ·  {_STATUS_TEXT[status]}  ·  "
                             f"{n} {'reply' if n == 1 else 'replies'}")
        button.setObjectName("ThreadPreview")
        button.setProperty("status", status)
        button.setIcon(self._theme.icon(thread.agent))
        button.clicked.connect(lambda: self.thread_requested.emit(thread_id))
        return button

    # ------------------------------------------------------------ sending

    def _translate(self, text_ru: str) -> None:
        self._ws.translate(text_ru, self._on_translated, on_error=self._on_translation_failed)

    def _on_translated(self, text_en: str | None) -> None:
        if self._closed or not isValid(self) or not isValid(self.composer):
            return
        if text_en is None:
            self.composer.translation_failed("the translator is not available")
        else:
            self.composer.set_translation(text_en)

    def _on_translation_failed(self, error: str) -> None:
        if self._closed or not isValid(self) or not isValid(self.composer):
            return
        self.composer.translation_failed(error)

    def _post(self, text_en: str, text_ru: str, files: list[FileRef] = ()) -> None:
        pick, self._next_choice = self._next_choice, None
        # only for the order the dialog wrote; anything else (None) takes the Settings defaults
        try:
            choice = pick[1] if pick and parse_order(text_ru).agent == pick[0] else None
            self._ws.post(self.chat_id, text_en, text_ru, choice, files)
        except OrderError as e:
            self.composer.edit.setPlainText(text_ru)
            self.composer.hint_label.setText(str(e))
            self.composer.hint_label.show()
            return
        self.refresh()

    def _new_thread(self) -> None:
        dialog = NewThreadDialog(self._theme, self, defaults=self._ws.default_choice, agy_models=self._ws.agy_models)
        if dialog.exec():
            agent, text = dialog.values()
            self._next_choice = (agent, dialog.choice())
            self.composer.edit.setPlainText(f"@{agent} {text}")
            self.composer.send()  # the same path as typing it: validation, translation, preview
