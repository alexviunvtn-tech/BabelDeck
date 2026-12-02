"""Left panel: search, Activity, PROJECTS — a tree of projects and their chats, each with the worst status of its
threads. Remembers which projects are open and the last chat."""
from typing import Literal

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from agent_panel.store import Store

from .theme import Theme

Status = Literal["idle", "working", "needs_permission", "new"]
_URGENCY = {"idle": 0, "new": 1, "working": 2, "needs_permission": 3}
_BADGE_TEXT = {"idle": "", "new": "new", "working": "working", "needs_permission": "needs permission"}
_PROJECT, _CHAT = "project", "chat"


def set_badge(badge: QLabel, status: Status) -> None:
    badge.setProperty("status", status)
    badge.setText(_BADGE_TEXT[status])
    badge.style().unpolish(badge)  # re-read the [status="..."] selector
    badge.style().polish(badge)


def _worst(statuses) -> Status:
    return max(statuses, key=_URGENCY.__getitem__, default="idle")


class Sidebar(QWidget):
    chat_selected = Signal(int)
    activity_selected = Signal()
    search_submitted = Signal(str)
    add_project_requested = Signal()
    add_chat_requested = Signal(int)  # project_id
    project_action = Signal(int, str)  # project_id, brief | rename | archive | unarchive | delete
    chat_action = Signal(int, str)  # chat_id, brief | rename | archive | unarchive | delete

    def __init__(self, theme: Theme):
        super().__init__()
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WA_StyledBackground)
        self._theme = theme
        self._store: Store | None = None
        self._status: dict[int, tuple[int, Status]] = {}  # thread_id -> (chat_id, status)
        self._chat_project: dict[int, int] = {}  # chat_id -> project_id
        self._items: dict[tuple[str, int], QTreeWidgetItem] = {}
        self._rows: dict[tuple[str, int], QWidget] = {}
        self._badges: dict[tuple[str, int], QLabel] = {}
        self._loading = False

        self.search_box = QLineEdit()
        self.search_box.setObjectName("SearchBox")
        self.search_box.setPlaceholderText("Search all projects (Ctrl+K)")
        self._search_action = self.search_box.addAction(theme.icon("search"), QLineEdit.LeadingPosition)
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

        title = QLabel("PROJECTS")
        title.setObjectName("ProjectsHeader")
        self.tree = QTreeWidget()
        self.tree.setObjectName("ProjectTree")
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.currentItemChanged.connect(lambda item, _prev: self._on_current(item))
        self.tree.itemExpanded.connect(lambda item: self._save_expanded(item, True))
        self.tree.itemCollapsed.connect(lambda item: self._save_expanded(item, False))
        self.show_archived_toggle = QCheckBox("Show archived")
        self.show_archived_toggle.setObjectName("ShowArchivedToggle")
        self.show_archived_toggle.toggled.connect(lambda _on: self._store and self.reload(self._store))
        self.add_project_button = QPushButton("Add")
        self.add_project_button.setObjectName("AddProjectButton")
        self.add_project_button.setIcon(theme.icon("add"))
        self.add_project_button.setToolTip("New project")
        self.add_project_button.clicked.connect(self.add_project_requested)

        lay = QVBoxLayout(self)
        lay.addWidget(self.search_box)
        lay.addWidget(self.activity_button)
        lay.addWidget(title)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.add_project_button)
        lay.addWidget(self.show_archived_toggle)

    # ------------------------------------------------------------ public

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self._search_action.setIcon(theme.icon("search"))
        self.activity_button.setIcon(theme.icon("activity"))
        self.add_project_button.setIcon(theme.icon("add"))
        if self._store is not None:
            self.reload(self._store)

    def reload(self, store: Store) -> None:
        self._store = store
        try:
            last_saved = int(store.get_setting("last_chat", "0") or 0)
        except ValueError:
            last_saved = 0
        keep = self.current_chat() or last_saved
        archived = self.show_archived_toggle.isChecked()
        expanded = self._expanded_setting()
        self._loading = True
        self.tree.blockSignals(True)
        self.tree.clear()
        self._chat_project.clear()
        self._items.clear()
        self._rows.clear()
        self._badges.clear()
        for project in store.projects(include_archived=archived):
            top = self._add_item(None, _PROJECT, project.id, project.name, str(project.path), project.archived)
            for chat in store.chats(project.id, include_archived=archived or project.archived):
                self._chat_project[chat.id] = project.id
                self._add_item(top, _CHAT, chat.id, f"# {chat.title}", chat.title, chat.archived)
            top.setExpanded(expanded is None or project.id in expanded)
        for kind, item_id in self._items:
            self._refresh_badge(kind, item_id)
        if (_CHAT, keep) in self._items:
            self.tree.setCurrentItem(self._items[(_CHAT, keep)])
        self.tree.blockSignals(False)
        self._loading = False

    def project_ids(self) -> list[int]:
        return [i for k, i in self._items if k == _PROJECT]

    def chat_ids(self, project_id: int) -> list[int]:
        top = self._items[(_PROJECT, project_id)]
        return [top.child(n).data(0, Qt.UserRole)[1] for n in range(top.childCount())]

    def project_row(self, project_id: int) -> QWidget:
        return self._rows[(_PROJECT, project_id)]

    def chat_row(self, chat_id: int) -> QWidget:
        return self._rows[(_CHAT, chat_id)]

    def project_badge(self, project_id: int) -> QLabel:
        return self._badges[(_PROJECT, project_id)]

    def chat_badge(self, chat_id: int) -> QLabel:
        return self._badges[(_CHAT, chat_id)]

    def current_chat(self) -> int | None:
        item = self.tree.currentItem()
        kind, item_id = item.data(0, Qt.UserRole) if item else (None, None)
        return item_id if kind == _CHAT else None

    def current_project(self) -> int | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        kind, item_id = item.data(0, Qt.UserRole)
        return item_id if kind == _PROJECT else self._chat_project.get(item_id)

    def select_chat(self, chat_id: int) -> None:
        item = self._items.get((_CHAT, chat_id))
        if item is not None:
            item.parent().setExpanded(True)
            if self.tree.currentItem() is item:
                self.chat_selected.emit(chat_id)
            else:
                self.tree.setCurrentItem(item)  # emits chat_selected

    def select_project(self, project_id: int) -> None:
        """Opens the project's first chat."""
        if (_PROJECT, project_id) in self._items and self.chat_ids(project_id):
            self.select_chat(self.chat_ids(project_id)[0])

    def is_expanded(self, project_id: int) -> bool:
        return self._items[(_PROJECT, project_id)].isExpanded()

    def set_expanded(self, project_id: int, expanded: bool) -> None:
        self._items[(_PROJECT, project_id)].setExpanded(expanded)

    def set_thread_status(self, thread_id: int, chat_id: int, status: Status) -> None:
        old_chat, _old = self._status.get(thread_id, (chat_id, None))
        self._status[thread_id] = (chat_id, status)
        self._refresh_chat_and_project(chat_id)
        if old_chat != chat_id:  # Move to chat…: the old chat loses this thread's badge
            self._refresh_chat_and_project(old_chat)

    def forget_thread(self, thread_id: int) -> None:
        chat_id, _status = self._status.pop(thread_id, (None, None))
        if chat_id is not None:
            self._refresh_chat_and_project(chat_id)

    def set_activity_count(self, n: int) -> None:
        self.activity_count.setText(str(n))
        self.activity_count.setVisible(n > 0)

    def focus_search(self) -> None:
        self.search_box.setFocus(Qt.ShortcutFocusReason)
        self.search_box.selectAll()

    def project_menu(self, project_id: int) -> QMenu:
        menu = QMenu(self)
        menu.addAction(self._theme.icon("add_chat"), "New chat").triggered.connect(
            lambda: self.add_chat_requested.emit(project_id))
        menu.addAction("Import sessions…").triggered.connect(lambda: self.project_action.emit(project_id, "import"))
        self._fill_menu(menu, "Project brief…", self._is_archived(_PROJECT, project_id),
                        lambda action: self.project_action.emit(project_id, action))
        return menu

    def chat_menu(self, chat_id: int) -> QMenu:
        menu = QMenu(self)
        self._fill_menu(menu, "Chat brief…", self._is_archived(_CHAT, chat_id),
                        lambda action: self.chat_action.emit(chat_id, action))
        return menu

    # ------------------------------------------------------------ internals

    def _fill_menu(self, menu: QMenu, brief: str, archived: bool, emit) -> None:
        menu.addAction(self._theme.icon("brief"), brief).triggered.connect(lambda: emit("brief"))
        for text, action in (("Rename…", "rename"), ("Unarchive" if archived else "Archive",
                                                     "unarchive" if archived else "archive")):
            menu.addAction(text).triggered.connect(lambda _=False, a=action: emit(a))
        menu.addSeparator()
        menu.addAction(self._theme.icon("delete"), "Delete…").triggered.connect(lambda: emit("delete"))

    def _is_archived(self, kind: str, item_id: int) -> bool:
        row = self._rows.get((kind, item_id))
        return bool(row and row.property("archived"))

    def _add_item(self, parent: QTreeWidgetItem | None, kind: str, item_id: int, text: str, tip: str,
                  archived: bool) -> QTreeWidgetItem:
        item = QTreeWidgetItem()
        item.setData(0, Qt.UserRole, (kind, item_id))
        if parent is None:
            self.tree.addTopLevelItem(item)
        else:
            parent.addChild(item)
        icon = QLabel()
        icon.setPixmap(self._theme.icon("archive" if archived else kind).pixmap(16, 16))
        label = QLabel(text)
        badge = QLabel()
        badge.setObjectName("StatusBadge")
        set_badge(badge, "idle")
        if kind == _PROJECT:
            plus = QToolButton()
            plus.setObjectName("AddChatButton")
            plus.setIcon(self._theme.icon("add_chat"))
            plus.setToolTip("New chat")
            plus.clicked.connect(lambda: self.add_chat_requested.emit(item_id))
            row = QWidget()
            row.setObjectName("ProjectItem")
            label.setObjectName("ProjectName")
        else:
            plus = None
            row = QWidget()
            row.setObjectName("ChatItem")
            label.setObjectName("ChatName")
        row.setProperty("archived", archived)
        row.setToolTip(tip)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.addWidget(icon)
        lay.addWidget(label, 1)
        if plus is not None:
            lay.addWidget(plus)
        lay.addWidget(badge)
        item.setSizeHint(0, row.sizeHint())
        self.tree.setItemWidget(item, 0, row)
        key = (kind, item_id)
        self._items[key], self._rows[key], self._badges[key] = item, row, badge
        return item

    def _project_of(self, chat_id: int) -> int | None:
        if chat_id not in self._chat_project and self._store is not None and self._store.chat_exists(chat_id):
            self._chat_project[chat_id] = self._store.chat(chat_id).project_id
        return self._chat_project.get(chat_id)

    def _refresh_chat_and_project(self, chat_id: int) -> None:
        self._refresh_badge(_CHAT, chat_id)
        project_id = self._project_of(chat_id)
        if project_id is not None:
            self._refresh_badge(_PROJECT, project_id)

    def _refresh_badge(self, kind: str, item_id: int) -> None:
        badge = self._badges.get((kind, item_id))
        if badge is None:
            return
        if kind == _CHAT:
            statuses = (st for chat, st in self._status.values() if chat == item_id)
        else:
            statuses = (st for chat, st in self._status.values() if self._project_of(chat) == item_id)
        set_badge(badge, _worst(statuses))

    def _on_current(self, item) -> None:
        if item is None:
            return
        kind, item_id = item.data(0, Qt.UserRole)
        if kind == _CHAT:
            if self._store is not None:
                self._store.set_setting("last_chat", str(item_id))
            self.chat_selected.emit(item_id)

    def _expanded_setting(self) -> set[int] | None:
        """None until Master opened or closed a project: then all projects start open."""
        raw = self._store.get_setting("sidebar_expanded", "-") if self._store else "-"
        if raw == "-":
            return None
        ids = set()
        for x in raw.split(","):
            if x.strip().isdigit():
                ids.add(int(x.strip()))
        return ids

    def _save_expanded(self, item: QTreeWidgetItem, expanded: bool) -> None:
        kind, item_id = item.data(0, Qt.UserRole)
        if self._loading or kind != _PROJECT or self._store is None:
            return
        saved = self._expanded_setting()
        ids = set(self.project_ids()) if saved is None else saved  # hidden (archived) projects keep their state
        ids = ids | {item_id} if expanded else ids - {item_id}
        self._store.set_setting("sidebar_expanded", ",".join(str(i) for i in sorted(ids)))

    def _context_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        if item is not None:
            kind, item_id = item.data(0, Qt.UserRole)
            menu = self.project_menu(item_id) if kind == _PROJECT else self.chat_menu(item_id)
            menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _submit_search(self) -> None:
        query = self.search_box.text().strip()
        if query:
            self.search_submitted.emit(query)
