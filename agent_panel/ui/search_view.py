"""Search across all projects: messages, feed, tasks and briefs. Runs on Enter in the sidebar's search box."""
import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from agent_panel.store import SearchHit, Store

from .theme import Theme

_KIND_ICON = {"message": "chat", "feed": "note", "task": "task", "brief": "brief"}


def highlight(text: str, query: str) -> str:
    """Rich text: the first match in bold, everything escaped."""
    at = text.casefold().find(query.casefold())
    if at < 0 or len(text.casefold()) != len(text):  # casefold changed lengths: indexes would not line up
        return html.escape(text)
    end = at + len(query)
    return html.escape(text[:at]) + "<b>" + html.escape(text[at:end]) + "</b>" + html.escape(text[end:])


class _Result(QFrame):
    activated = Signal()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.activated.emit()
        super().mouseReleaseEvent(event)


class SearchView(QWidget):
    thread_requested = Signal(int)  # thread_id
    project_requested = Signal(int)  # project_id
    chat_requested = Signal(int)  # chat_id

    def __init__(self, store: Store, theme: Theme):
        super().__init__()
        self.setObjectName("SearchView")
        self._store, self._theme = store, theme
        self.title = QLabel("Search")
        self.title.setObjectName("SearchTitle")
        self.empty = QLabel()
        self.empty.setObjectName("SearchEmpty")
        self.empty.hide()
        self._inner = QWidget()
        self._list = QVBoxLayout(self._inner)
        self._list.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._inner)
        lay = QVBoxLayout(self)
        lay.addWidget(self.title)
        lay.addWidget(self.empty)
        lay.addWidget(scroll, 1)

    def run(self, query: str) -> None:
        while self._list.count() > 1:  # keep the stretch at the end
            old = self._list.takeAt(0).widget()
            old.setParent(None)
            old.deleteLater()
        hits = self._store.search(query)
        self.title.setText(f"Search: {query}")
        self.empty.setText(f"No results for “{query}”")
        self.empty.setVisible(not hits)
        for hit in hits:
            self._list.insertWidget(self._list.count() - 1, self._row(hit, query))

    def _row(self, hit: SearchHit, query: str) -> QWidget:
        row = _Result()
        row.setObjectName("SearchResult")
        row.setCursor(Qt.PointingHandCursor)
        icon = QLabel()
        icon.setPixmap(self._theme.icon(_KIND_ICON[hit.kind]).pixmap(16, 16))
        place = self._store.project(hit.project_id).name
        if hit.chat_id is not None and self._store.chat_exists(hit.chat_id):
            place += f" / {self._store.chat(hit.chat_id).title}"
        if hit.thread_id is not None and self._store.thread_exists(hit.thread_id):
            place += f"  ·  #{hit.thread_id} {self._store.thread(hit.thread_id).title}"
        place_label = QLabel(place)
        place_label.setObjectName("SearchPlace")
        snippet = QLabel(highlight(hit.snippet, query))
        snippet.setObjectName("SearchSnippet")
        snippet.setTextFormat(Qt.RichText)
        snippet.setWordWrap(True)
        text = QVBoxLayout()
        text.addWidget(place_label)
        text.addWidget(snippet)
        lay = QHBoxLayout(row)
        lay.addWidget(icon, 0, Qt.AlignTop)
        lay.addLayout(text, 1)
        if hit.thread_id is not None and hit.kind != "brief":
            row.activated.connect(lambda c=hit.thread_id: self.thread_requested.emit(c))
        elif hit.chat_id is not None:
            row.activated.connect(lambda c=hit.chat_id: self.chat_requested.emit(c))
        else:
            row.activated.connect(lambda c=hit.project_id: self.project_requested.emit(c))
        return row
