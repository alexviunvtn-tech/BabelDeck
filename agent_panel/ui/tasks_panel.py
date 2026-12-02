"""Tasks of a chat, or of its whole project: todo → working → needs_review → done. Done and Return are
Master's only. New tasks always go to the chat the panel was opened from."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from agent_panel.orders import AGENT_LABELS, OrderError
from agent_panel.store import Store, Task
from agent_panel.workspace import Workspace

from .activity_view import local_time
from .theme import Theme

STATUS_TEXT = {"todo": "to do", "working": "working", "needs_review": "needs review", "done": "done"}
_STATUS_ICON = {"todo": "task", "working": "thread", "needs_review": "warning", "done": "done"}


class TasksPanel(QDialog):
    thread_requested = Signal(int)  # thread_id

    def __init__(self, chat_id: int, store: Store, workspace: Workspace, theme: Theme,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("TasksPanel")
        chat = store.chat(chat_id)
        self.setWindowTitle(f"Tasks — {store.project(chat.project_id).name} / # {chat.title}")
        self.setModal(False)
        self.chat_id, self.project_id = chat_id, chat.project_id
        self._store, self._ws, self._theme = store, workspace, theme
        self._tasks: list[Task] = []

        self.filter = QComboBox()
        self.filter.setObjectName("TaskFilter")
        self.filter.addItem("All", None)
        for status, text in STATUS_TEXT.items():
            self.filter.addItem(theme.icon(_STATUS_ICON[status]), text, status)
        self.filter.currentIndexChanged.connect(self.refresh)
        self.scope = QComboBox()
        self.scope.setObjectName("TaskScope")
        self.scope.addItem("This chat", "chat")
        self.scope.addItem("Whole project", "project")
        self.scope.currentIndexChanged.connect(self.refresh)
        self.table = QTableWidget(0, 4)
        self.table.setObjectName("TasksTable")
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.cellDoubleClicked.connect(lambda row, _col: self._open(row))

        self.add_button = self._button("Add task", "add", self._add)
        self.assign_button = self._button("Assign…", "thread", self._assign)
        self.open_button = self._button("Open thread", "chat", lambda: self._open(self._row()))
        self.done_button = self._button("Done", "done", self._done)
        self.return_button = self._button("Return…", "return", self._return)
        self.delete_button = self._button("Delete", "delete", self._delete)
        self.hint = QLabel()
        self.hint.setObjectName("TasksHint")
        self.hint.hide()

        top = QHBoxLayout()
        top.addWidget(self.scope)
        top.addWidget(self.filter)
        top.addStretch(1)
        top.addWidget(self.add_button)
        buttons = QHBoxLayout()
        for b in (self.assign_button, self.open_button, self.done_button, self.return_button):
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(self.delete_button)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.hint)
        lay.addLayout(buttons)
        self.resize(760, 420)

        workspace.activity_changed.connect(self.refresh)
        self.refresh()

    def _button(self, text: str, icon: str, slot) -> QPushButton:
        b = QPushButton(text)
        b.setIcon(self._theme.icon(icon))
        b.clicked.connect(slot)
        return b

    # ------------------------------------------------------------ table

    def refresh(self) -> None:
        if not self._store.chat_exists(self.chat_id):
            return
        keep = self._selected()
        whole = self.scope.currentData() == "project"
        where = {"project_id": self.project_id} if whole else {"chat_id": self.chat_id}
        self._tasks = self._store.tasks(**where, status=self.filter.currentData())
        titles = {c.id: c.title for c in self._store.chats(self.project_id, include_archived=True)}
        headers = ["Status", "Task"] + (["Chat"] if whole else []) + ["Agent", "Updated"]
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setRowCount(len(self._tasks))
        for row, t in enumerate(self._tasks):
            status = QTableWidgetItem(self._theme.icon(_STATUS_ICON[t.status]), STATUS_TEXT[t.status])
            chat = [QTableWidgetItem(titles.get(t.chat_id, ""))] if whole else []
            cells = (status, QTableWidgetItem(t.title), *chat, QTableWidgetItem(AGENT_LABELS.get(t.agent, "")),
                     QTableWidgetItem(local_time(t.updated_at)))
            for col, cell in enumerate(cells):
                cell.setData(Qt.UserRole, t.id)
                self.table.setItem(row, col, cell)
        rows = [r for r, t in enumerate(self._tasks) if keep is not None and t.id == keep.id]
        if rows:
            self.table.selectRow(rows[0])
        else:
            self.table.clearSelection()
        self._update_buttons()

    def _row(self) -> int:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def _selected(self) -> Task | None:
        row = self._row()
        return self._tasks[row] if 0 <= row < len(self._tasks) else None

    def _update_buttons(self) -> None:
        t = self._selected()
        status = t.status if t else None
        self.assign_button.setEnabled(status == "todo")
        self.open_button.setEnabled(t is not None and t.thread_id is not None)
        self.done_button.setEnabled(status == "needs_review")
        self.return_button.setEnabled(status == "needs_review" and t is not None and t.thread_id is not None)
        self.delete_button.setEnabled(t is not None)

    # ------------------------------------------------------------ questions (replaced in tests)

    def ask_title(self) -> str | None:
        text, ok = QInputDialog.getText(self, "Add task", "Task:")
        return text.strip() if ok and text.strip() else None

    def ask_agent(self) -> str | None:
        labels = list(AGENT_LABELS.values())
        label, ok = QInputDialog.getItem(self, "Assign", "Agent:", labels, 0, False)
        return next(a for a, l in AGENT_LABELS.items() if l == label) if ok else None

    def ask_comment(self) -> str | None:
        text, ok = QInputDialog.getMultiLineText(self, "Return", "What should be fixed?")
        return text.strip() if ok and text.strip() else None

    # ------------------------------------------------------------ actions

    def _add(self) -> None:
        title = self.ask_title()
        if title:
            self._store.add_task(self.chat_id, title)
            self._ws.activity_changed.emit()  # this panel and the chat header both refresh

    def _assign(self) -> None:
        t = self._selected()
        agent = self.ask_agent() if t else None
        if agent:
            thread_id = self._ws.assign(t.id, agent)
            self.refresh()
            self.thread_requested.emit(thread_id)

    def _open(self, row: int) -> None:
        if 0 <= row < len(self._tasks) and self._tasks[row].thread_id is not None:
            self.thread_requested.emit(self._tasks[row].thread_id)

    def _done(self) -> None:
        t = self._selected()
        if t:
            self._ws.mark_done(t.id)

    def _return(self) -> None:
        t = self._selected()
        comment = self.ask_comment() if t else None
        if comment:
            try:
                self._ws.return_with_comment(t.id, comment)
                self.hint.hide()
            except OrderError as e:
                self.hint.setText(str(e))
                self.hint.show()

    def _delete(self) -> None:
        t = self._selected()
        if t:
            self._store.delete_task(t.id)
            self._ws.activity_changed.emit()
