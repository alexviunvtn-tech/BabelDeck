"""Left panel: channels (project + agent) with their chats and status badges."""
from typing import Literal

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from agent_panel.store import Store

from .theme import Theme

Status = Literal["idle", "working", "needs_permission", "new"]
_URGENCY = {"idle": 0, "new": 1, "working": 2, "needs_permission": 3}
_BADGE_TEXT = {"idle": "", "new": "new", "working": "working", "needs_permission": "needs permission"}
_AGENT_LABEL = {"claude": "C", "agy": "A"}


def _set_badge(badge: QLabel, status: Status) -> None:
    badge.setProperty("status", status)
    badge.setText(_BADGE_TEXT[status])
    badge.style().unpolish(badge)  # re-read the [status="..."] selector
    badge.style().polish(badge)


class ChannelList(QWidget):
    chat_selected = Signal(int)
    new_chat_requested = Signal(int)
    new_channel_requested = Signal()

    def __init__(self, theme: Theme):
        super().__init__()
        self.setObjectName("ChannelList")
        self.setAttribute(Qt.WA_StyledBackground)
        self._theme = theme
        self._status: dict[int, Status] = {}
        self._chat_channel: dict[int, int] = {}
        self._badges: dict[tuple[str, int], QLabel] = {}

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.currentItemChanged.connect(self._on_current)
        self.tree.itemClicked.connect(self._on_clicked)
        self.new_channel_button = QPushButton("New channel")
        self.new_channel_button.setIcon(theme.icon("add"))
        self.new_channel_button.clicked.connect(self.new_channel_requested)

        title = QLabel("CHANNELS")
        title.setObjectName("ChannelListTitle")
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.new_channel_button)

    def badge(self, kind: str, item_id: int) -> QLabel:
        return self._badges[(kind, item_id)]

    def reload(self, store: Store) -> None:
        current = self.tree.currentItem()
        keep = current.data(0, Qt.UserRole) if current else None
        self.tree.blockSignals(True)
        self.tree.clear()
        self._badges.clear()
        self._chat_channel.clear()
        for ch in store.channels():
            top = self._row(None, ("channel", ch.id), "ChannelItem", "ChannelName",
                            f"# {ch.name}  {_AGENT_LABEL.get(ch.agent, '?')}", ch.agent, f"{ch.path}")
            for chat in store.chats(ch.id):
                self._chat_channel[chat.id] = ch.id
                self._row(top, ("chat", chat.id), "ChatItem", "ChatName", chat.title, "chat", "")
            self._row(top, ("new_chat", ch.id), "NewChatItem", "NewChatName", "New chat", "add", "")
            top.setExpanded(True)
        for chat_id, status in self._status.items():
            if ("chat", chat_id) in self._badges:
                _set_badge(self._badges[("chat", chat_id)], status)
        for ch in store.channels():
            self._refresh_channel(ch.id)
        if keep:
            self._select(keep)
        self.tree.blockSignals(False)

    def set_status(self, chat_id: int, status: Status) -> None:
        self._status[chat_id] = status
        if ("chat", chat_id) in self._badges:
            _set_badge(self._badges[("chat", chat_id)], status)
        if chat_id in self._chat_channel:
            self._refresh_channel(self._chat_channel[chat_id])

    # ------------------------------------------------------------ internals

    def _row(self, parent, key, row_name, label_name, text, icon, tooltip) -> QTreeWidgetItem:
        item = QTreeWidgetItem()
        item.setData(0, Qt.UserRole, key)
        if parent is None:
            self.tree.addTopLevelItem(item)
        else:
            parent.addChild(item)
        row = QWidget()
        row.setObjectName(row_name)
        row.setToolTip(tooltip)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(2, 2, 2, 2)
        icon_label = QLabel()
        icon_label.setPixmap(self._theme.icon(icon).pixmap(16, 16))
        name = QLabel(text)
        name.setObjectName(label_name)
        lay.addWidget(icon_label)
        lay.addWidget(name, 1)
        if key[0] != "new_chat":
            badge = QLabel()
            badge.setObjectName("StatusBadge")
            _set_badge(badge, "idle")
            lay.addWidget(badge)
            self._badges[key] = badge
        self.tree.setItemWidget(item, 0, row)
        return item

    def _refresh_channel(self, channel_id: int) -> None:
        chats = [c for c, ch in self._chat_channel.items() if ch == channel_id]
        worst = max((self._status.get(c, "idle") for c in chats), key=_URGENCY.__getitem__, default="idle")
        _set_badge(self._badges[("channel", channel_id)], worst)

    def _select(self, key) -> None:
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for item in [top] + [top.child(j) for j in range(top.childCount())]:
                if item.data(0, Qt.UserRole) == key:
                    self.tree.setCurrentItem(item)
                    return

    def _on_current(self, item, _previous) -> None:
        key = item.data(0, Qt.UserRole) if item else None
        if key and key[0] == "chat":
            self.chat_selected.emit(key[1])

    def _on_clicked(self, item, _column) -> None:
        key = item.data(0, Qt.UserRole)
        if key and key[0] == "new_chat":
            self.new_chat_requested.emit(key[1])
