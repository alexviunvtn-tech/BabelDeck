"""Activity: everything that waits for Master, across all projects — permission answers first, then reviews."""
from datetime import datetime, timezone

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from agent_panel.store import Store
from agent_panel.workspace import Workspace

from .theme import Theme

_GROUPS = (("permission", "Needs permission"), ("review", "Needs review"))


def local_time(utc: str) -> str:
    """SQLite 'YYYY-MM-DD HH:MM:SS' in UTC → local 'YYYY-MM-DD HH:MM'."""
    try:
        t = datetime.strptime(utc, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone()
    except ValueError:
        return utc
    return t.strftime("%Y-%m-%d %H:%M")


class ActivityView(QWidget):
    thread_requested = Signal(int)  # thread_id

    def __init__(self, store: Store, workspace: Workspace, theme: Theme):
        super().__init__()
        self.setObjectName("ActivityView")
        self._store, self._ws, self._theme = store, workspace, theme
        self._count = 0
        title = QLabel("Activity")
        title.setObjectName("ActivityTitle")
        self.empty = QLabel("Nothing needs you right now.")
        self.empty.setObjectName("ActivityEmpty")
        self._inner = QWidget()
        self._list = QVBoxLayout(self._inner)
        self._list.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._inner)
        lay = QVBoxLayout(self)
        lay.addWidget(title)
        lay.addWidget(self.empty)
        lay.addWidget(scroll, 1)
        workspace.activity_changed.connect(self.refresh)
        self.refresh()

    def count(self) -> int:
        return self._count

    def refresh(self) -> None:
        while self._list.count() > 1:  # keep the stretch at the end
            old = self._list.takeAt(0).widget()
            old.setParent(None)
            old.deleteLater()
        items = self._ws.activity()
        self._count = len(items)
        self.empty.setVisible(not items)
        for kind, heading in _GROUPS:
            group = [i for i in items if i.kind == kind]
            if not group:
                continue
            label = QLabel(heading)
            label.setObjectName("ActivityGroup")
            self._list.insertWidget(self._list.count() - 1, label)
            for item in group:
                self._list.insertWidget(self._list.count() - 1, self._row(item))

    def _row(self, item) -> QPushButton:
        place = f"{self._store.project(item.project_id).name} / {self._store.chat(item.chat_id).title}"
        row = QPushButton(f"{place}  ·  #{item.thread_id} {item.title}  ·  {local_time(item.since)}")
        row.setObjectName("ActivityRow")
        row.setProperty("kind", item.kind)
        row.setIcon(self._theme.icon("warning" if item.kind == "permission" else "task"))
        row.clicked.connect(lambda _=False, c=item.thread_id: self.thread_requested.emit(c))
        return row
