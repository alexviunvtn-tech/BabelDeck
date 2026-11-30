"""Left panel: search, Activity, channels (projects) with the worst status of their threads."""
from typing import Literal

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QPushButton, QVBoxLayout, QWidget)

from agent_panel.store import Store

from .theme import Theme

Status = Literal["idle", "working", "needs_permission", "new"]
_URGENCY = {"idle": 0, "new": 1, "working": 2, "needs_permission": 3}
_BADGE_TEXT = {"idle": "", "new": "new", "working": "working", "needs_permission": "needs permission"}


def set_badge(badge: QLabel, status: Status) -> None:
    badge.setProperty("status", status)
    badge.setText(_BADGE_TEXT[status])
    badge.style().unpolish(badge)  # re-read the [status="..."] selector
    badge.style().polish(badge)


class Sidebar(QWidget):
    channel_selected = Signal(int)
    activity_selected = Signal()
    search_submitted = Signal(str)
    new_channel_requested = Signal()
    channel_action = Signal(int, str)  # channel_id, rename | archive | unarchive | delete

    def __init__(self, theme: Theme):
        super().__init__()
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WA_StyledBackground)
        self._theme = theme
        self._store: Store | None = None
        self._status: dict[int, tuple[int, Status]] = {}  # chat_id -> (channel_id, status)
        self._rows: dict[int, QWidget] = {}
        self._badges: dict[int, QLabel] = {}
        self._archived: dict[int, bool] = {}

        self.search_box = QLineEdit()
        self.search_box.setObjectName("SearchBox")
        self.search_box.setPlaceholderText("Search all projects (Ctrl+K)")
        self.search_box.addAction(theme.icon("search"), QLineEdit.LeadingPosition)
        self.search_box.returnPressed.connect(self._submit_search)
        self.search_shortcut = QShortcut(QKeySequence("Ctrl+K"), self, context=Qt.WindowShortcut)
        self.search_shortcut.activated.connect(self.focus_search)

        self.activity_button = QPushButton()
        self.activity_button.setObjectName("ActivityItem")
        self.activity_button.setIcon(theme.icon("activity"))
        self.activity_button.setText("Activity")
        self.activity_count = QLabel()
        self.activity_count.setObjectName("ActivityCount")
        self.activity_count.hide()
        act = QHBoxLayout(self.activity_button)
        act.setContentsMargins(0, 0, 8, 0)
        act.addStretch(1)
        act.addWidget(self.activity_count)
        self.activity_button.clicked.connect(self.activity_selected)

        title = QLabel("CHANNELS")
        title.setObjectName("ChannelListTitle")
        self.list = QListWidget()
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        self.list.currentItemChanged.connect(lambda item, _prev: self._emit_selected(item))
        self.list.itemClicked.connect(self._emit_selected)
        self.show_archived_toggle = QCheckBox("Show archived")
        self.show_archived_toggle.setObjectName("ShowArchivedToggle")
        self.show_archived_toggle.toggled.connect(lambda _on: self._store and self.reload(self._store))
        self.new_channel_button = QPushButton("New channel")
        self.new_channel_button.setIcon(theme.icon("add"))
        self.new_channel_button.clicked.connect(self.new_channel_requested)

        lay = QVBoxLayout(self)
        lay.addWidget(self.search_box)
        lay.addWidget(self.activity_button)
        lay.addWidget(title)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.show_archived_toggle)
        lay.addWidget(self.new_channel_button)

    # ------------------------------------------------------------ public

    def reload(self, store: Store) -> None:
        self._store = store
        keep = self.current_channel()
        self.list.blockSignals(True)
        self.list.clear()
        self._rows.clear()
        self._badges.clear()
        self._archived.clear()
        for ch in store.channels(include_archived=self.show_archived_toggle.isChecked()):
            self._add_row(ch.id, ch.name, str(ch.path), ch.archived)
        for channel_id in self._rows:
            self._refresh_badge(channel_id)
        if keep in self._rows:
            self.list.setCurrentRow(list(self._rows).index(keep))
        self.list.blockSignals(False)

    def channel_ids(self) -> list[int]:
        return list(self._rows)

    def row(self, channel_id: int) -> QWidget:
        return self._rows[channel_id]

    def badge(self, channel_id: int) -> QLabel:
        return self._badges[channel_id]

    def current_channel(self) -> int | None:
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def select_channel(self, channel_id: int) -> None:
        if channel_id in self._rows:
            self.list.setCurrentRow(list(self._rows).index(channel_id))
            self.channel_selected.emit(channel_id)

    def set_thread_status(self, chat_id: int, channel_id: int, status: Status) -> None:
        self._status[chat_id] = (channel_id, status)
        if channel_id in self._badges:
            self._refresh_badge(channel_id)

    def forget_thread(self, chat_id: int) -> None:
        channel_id, _status = self._status.pop(chat_id, (None, None))
        if channel_id in self._badges:
            self._refresh_badge(channel_id)

    def set_activity_count(self, n: int) -> None:
        self.activity_count.setText(str(n))
        self.activity_count.setVisible(n > 0)

    def focus_search(self) -> None:
        self.search_box.setFocus(Qt.ShortcutFocusReason)
        self.search_box.selectAll()

    def menu_for(self, channel_id: int) -> QMenu:
        menu = QMenu(self)
        archived = self._archived.get(channel_id, False)
        for text, action in (("Rename…", "rename"), ("Unarchive" if archived else "Archive",
                                                     "unarchive" if archived else "archive")):
            menu.addAction(text).triggered.connect(lambda _=False, a=action: self.channel_action.emit(channel_id, a))
        menu.addSeparator()
        delete = menu.addAction(self._theme.icon("delete"), "Delete…")
        delete.triggered.connect(lambda: self.channel_action.emit(channel_id, "delete"))
        return menu

    # ------------------------------------------------------------ internals

    def _add_row(self, channel_id: int, name: str, path: str, archived: bool) -> None:
        item = QListWidgetItem()
        item.setData(Qt.UserRole, channel_id)
        self.list.addItem(item)
        row = QWidget()
        row.setObjectName("ChannelItem")
        row.setProperty("archived", archived)
        row.setToolTip(path)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(2, 2, 2, 2)
        icon = QLabel()
        icon.setPixmap(self._theme.icon("archive" if archived else "channel").pixmap(16, 16))
        label = QLabel(f"# {name}")
        label.setObjectName("ChannelName")
        badge = QLabel()
        badge.setObjectName("StatusBadge")
        set_badge(badge, "idle")
        lay.addWidget(icon)
        lay.addWidget(label, 1)
        lay.addWidget(badge)
        item.setSizeHint(row.sizeHint())
        self.list.setItemWidget(item, row)
        self._rows[channel_id], self._badges[channel_id], self._archived[channel_id] = row, badge, archived

    def _refresh_badge(self, channel_id: int) -> None:
        statuses = [st for ch, st in self._status.values() if ch == channel_id]
        set_badge(self._badges[channel_id], max(statuses, key=_URGENCY.__getitem__, default="idle"))

    def _emit_selected(self, item) -> None:
        if item is not None:
            self.channel_selected.emit(item.data(Qt.UserRole))

    def _context_menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if item is not None:
            self.menu_for(item.data(Qt.UserRole)).exec(self.list.viewport().mapToGlobal(pos))

    def _submit_search(self) -> None:
        query = self.search_box.text().strip()
        if query:
            self.search_submitted.emit(query)
