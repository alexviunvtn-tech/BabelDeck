"""One open thread on the right: header (agent, #id title, task status, Model / Effort, Done / Return / Split /
Close) and the chat."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QInputDialog, QLabel, QMenu, QMessageBox, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

from agent_panel.agents.models import Choice
from agent_panel.app import ThreadController
from agent_panel.orders import OrderError
from agent_panel.store import Store
from agent_panel.workspace import Workspace

from .choice_picker import ChoicePicker
from .dialogs import MoveThreadDialog
from .theme import Theme

_STATUS_TEXT = {"todo": "to do", "working": "working", "needs_review": "needs review", "done": "done"}


class ThreadPane(QWidget):
    split_requested = Signal(int)  # thread_id
    close_requested = Signal(int)  # thread_id
    thread_action = Signal(int, str)  # thread_id, rename | archive | delete

    def __init__(self, controller: ThreadController, store: Store, workspace: Workspace, theme: Theme):
        super().__init__()
        self.setObjectName("ThreadPane")
        self.controller = controller
        self.thread_id = controller.thread.id
        self._store, self._ws = store, workspace

        header = QFrame()
        header.setObjectName("ThreadHeader")
        icon = QLabel()
        icon.setPixmap(theme.icon(controller.thread.agent).pixmap(18, 18))
        self.title = QLabel()
        self.title.setObjectName("ThreadTitle")
        self.status = QLabel()
        self.status.setObjectName("ThreadStatus")
        self.done_button = self._button("Done", "DoneButton", theme.icon("done"), "Accept the work: the task is done")
        self.return_button = self._button("Return", "ReturnButton", theme.icon("return"),
                                          "Send the work back with a comment")
        self.split_button = self._button("Split", "SplitButton", theme.icon("split"),
                                         "Open the next thread beside this one")
        self.close_button = self._button("Close", "ClosePaneButton", theme.icon("deny"), "Close this pane")
        self.done_button.clicked.connect(self._done)
        self.return_button.clicked.connect(self._return)
        self.split_button.clicked.connect(lambda: self.split_requested.emit(self.thread_id))
        self.close_button.clicked.connect(lambda: self.close_requested.emit(self.thread_id))
        row = QHBoxLayout(header)
        row.addWidget(icon)
        row.addWidget(self.title, 1)
        row.addWidget(self.status)
        self.terminal_badge = QLabel("In terminal")
        self.terminal_badge.setObjectName("InTerminalBadge")
        self.terminal_badge.setToolTip("The session runs in a terminal; the panel waits for Resume here")
        self.terminal_badge.setVisible(controller.in_terminal)
        controller.terminal_changed.connect(self._refresh_terminal_badge)
        row.addWidget(self.terminal_badge)
        self.background_counter = QToolButton()
        self.background_counter.setObjectName("BackgroundCounter")
        self.background_counter.setToolTip("Background tasks of this thread: commands, subagents")
        self.background_counter.clicked.connect(self.show_background)
        self.background_list: QFrame | None = None
        row.addWidget(self.background_counter)
        controller.background_changed.connect(self._refresh_background)
        self._refresh_background()
        thread = store.thread(self.thread_id)
        self.picker = ChoicePicker(restart_hint=True, parent=self)
        self.picker.fill(thread.agent, Choice(thread.model, thread.effort),
                         workspace.agy_models() if thread.agent == "agy" else [])
        self.picker.changed.connect(controller.set_choice)
        row.addWidget(self.picker.model_combo)
        row.addWidget(self.picker.effort_combo)
        self._menu = QMenu(self)
        self._menu.addAction(theme.icon("split"), "Continue in new thread…").triggered.connect(self._continue)
        self.terminal_action = self._menu.addAction("Open in terminal")
        self.terminal_action.triggered.connect(self._open_terminal)
        self._menu.setToolTipsVisible(True)
        self._menu.aboutToShow.connect(self._refresh_terminal_action)
        self._theme = theme
        self._menu.addAction(theme.icon("chat"), "Move to chat…").triggered.connect(self._move)
        for text, action, icon in (("Rename…", "rename", "chat"), ("Archive", "archive", "archive"),
                                   ("Delete…", "delete", "delete")):
            self._menu.addAction(theme.icon(icon), text).triggered.connect(
                lambda _=False, a=action: self.thread_action.emit(self.thread_id, a))
        menu_button = QToolButton()
        menu_button.setObjectName("ThreadMenuButton")
        menu_button.setText("…")
        menu_button.setToolTip("Continue in a new thread, move to another chat, rename, archive or delete this thread")
        menu_button.setPopupMode(QToolButton.InstantPopup)
        menu_button.setMenu(self._menu)
        for b in (self.done_button, self.return_button, self.split_button, menu_button, self.close_button):
            row.addWidget(b)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(header)
        lay.addWidget(controller.widget, 1)
        controller.widget.show()
        workspace.activity_changed.connect(self.refresh)
        self.refresh()

    def _button(self, text, name, icon, tip) -> QPushButton:
        b = QPushButton(text)
        b.setObjectName(name)
        b.setIcon(icon)
        b.setToolTip(tip)
        return b

    def menu(self) -> QMenu:
        return self._menu

    def release(self) -> None:
        """Takes the chat widget back out before this pane is deleted: the thread's controller keeps it."""
        for sig, slot in ((self.controller.terminal_changed, self._refresh_terminal_badge),
                          (self.controller.background_changed, self._refresh_background),
                          (self.picker.changed, self.controller.set_choice),
                          (self._ws.activity_changed, self.refresh)):
            try:
                sig.disconnect(slot)
            except RuntimeError:
                pass
        if self.background_list is not None:
            self.background_list.close()
            self.background_list.deleteLater()
            self.background_list = None
        self.controller.widget.setParent(None)

    def _refresh_terminal_badge(self, _thread_id: int = 0) -> None:
        self.terminal_badge.setVisible(self.controller.in_terminal)

    def refresh(self) -> None:
        if not self._store.thread_exists(self.thread_id):
            return
        thread = self._store.thread(self.thread_id)
        self.title.setText(f"#{thread.id} {thread.title}")
        task = self._store.task_for_thread(self.thread_id)
        self.status.setText(_STATUS_TEXT[task.status] if task else "")
        self.status.setProperty("status", task.status if task else "")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        review = task is not None and task.status == "needs_review"
        self.done_button.setEnabled(review)
        self.return_button.setEnabled(review)

    def ask_comment(self) -> str | None:
        text, ok = QInputDialog.getMultiLineText(self, "Return", "What should be fixed?")
        return text.strip() if ok and text.strip() else None

    def _refresh_background(self, _thread_id: int = 0) -> None:
        running = len(self.controller.background())
        self.background_counter.setText(f"⚙ {running} running")
        self.background_counter.setVisible(running > 0)
        if self.background_list is not None and self.background_list.isVisible():
            self.show_background()  # keep the open list in step

    def show_background(self) -> None:
        """A popup list under the counter: description, kind, last tool and Stop for each task."""
        if self.background_list is not None:
            self.background_list.close()
            self.background_list.deleteLater()
        tasks = self.controller.background()
        if not tasks:
            self.background_list = None
            return
        box = QFrame(self, Qt.Popup)
        box.setObjectName("BackgroundList")
        lay = QVBoxLayout(box)
        for task_id, kind, description, last_tool in tasks:
            line = QHBoxLayout()
            line.addWidget(QLabel(" · ".join(x for x in (description, kind, last_tool) if x)), 1)
            stop = QPushButton("Stop")
            stop.setObjectName("BackgroundStopButton")
            stop.clicked.connect(lambda _=False, t=task_id: self.controller.stop_background(t))
            line.addWidget(stop)
            lay.addLayout(line)
        box.move(self.background_counter.mapToGlobal(self.background_counter.rect().bottomLeft()))
        box.show()
        self.background_list = box

    def _refresh_terminal_action(self) -> None:
        cmd, why = self._ws.terminal_command(self.thread_id)
        self.terminal_action.setEnabled(cmd is not None and not self.controller.in_terminal)
        self.terminal_action.setToolTip(why or "Open this session in Windows Terminal as a normal CLI session")

    def ask_stop_and_open(self) -> bool:
        return QMessageBox.question(self, "Open in terminal", "The agent is still working. Stop and open?") \
            == QMessageBox.Yes

    def _open_terminal(self) -> None:
        if self.controller.busy and not self.ask_stop_and_open():
            return
        error = self._ws.open_in_terminal(self.thread_id)
        if error:
            self.controller.composer.hint_label.setText(error)
            self.controller.composer.hint_label.show()

    def ask_continue(self) -> str | None:
        """Master's addition for the new thread ('' = nothing), or None on Cancel."""
        text, ok = QInputDialog.getMultiLineText(self, "Continue in new thread", "Anything to add?")
        return text.strip() if ok else None

    def _continue(self) -> None:
        extra = self.ask_continue()
        if extra is not None:
            self._ws.continue_thread(self.thread_id, extra)

    def move_dialog(self) -> MoveThreadDialog:
        chat_id = self._store.thread(self.thread_id).chat_id
        project_id = self._store.chat(chat_id).project_id
        return MoveThreadDialog([c for c in self._store.chats(project_id) if c.id != chat_id], self._theme, self)

    def ask_move(self) -> int | str | None:
        """A chat id, a new chat's title, or None on Cancel."""
        dialog = self.move_dialog()
        return dialog.value() if dialog.exec() else None

    def _move(self) -> None:
        target = self.ask_move()
        if target is None:
            return
        if isinstance(target, str):
            target = self._ws.add_chat(self._store.chat(self._store.thread(self.thread_id).chat_id).project_id,
                                       target).id
        self._ws.move_thread(self.thread_id, target)

    def _done(self) -> None:
        task = self._store.task_for_thread(self.thread_id)
        if task is not None:
            self._ws.mark_done(task.id)

    def _return(self) -> None:
        task = self._store.task_for_thread(self.thread_id)
        comment = self.ask_comment() if task is not None else None
        if comment:
            try:
                self._ws.return_with_comment(task.id, comment)
            except OrderError as e:  # shown where the thread's own hints appear
                self.controller.composer.hint_label.setText(str(e))
                self.controller.composer.hint_label.show()
