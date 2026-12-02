"""Message feed of one thread. Agent replies are shown in Russian, the English original folds out; attached
files show as chips under the text."""
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from agent_panel.store import Attachment, Message

from .composer import chip_row
from .theme import Theme

_LINE_NAMES = {"tool": "ToolLine", "notice": "NoticeLine", "error": "ErrorLine"}


def _tokens(m: Message) -> str:
    """`1.2k tokens · opus · high`; Default parts are left out."""
    parts = []
    if m.tokens_in is not None or m.tokens_out is not None:
        total = (m.tokens_in or 0) + (m.tokens_out or 0)
        parts.append(f"{total / 1000:.1f}k tokens" if total >= 1000 else f"{total} tokens")
    return " · ".join(parts + [p for p in (m.model, m.effort) if p])


def _text_label(name: str, markdown: bool) -> QLabel:
    label = QLabel()
    label.setObjectName(name)
    label.setWordWrap(True)
    label.setTextFormat(Qt.MarkdownText if markdown else Qt.PlainText)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


class _Bubble(QFrame):
    """User or agent message: main text, folded original, token count."""

    def __init__(self, m: Message, theme: Theme, root: Path | None = None, files: list[Attachment] = (),
                 translate: Callable[[int], None] | None = None):
        super().__init__()
        self.setObjectName("UserBubble" if m.role == "user" else "AgentBubble")
        self.text = _text_label("MessageText", markdown=m.role == "agent")
        self.original = _text_label("OriginalText", markdown=m.role == "agent")
        self.toggle = QPushButton("Show original")
        self.toggle.setObjectName("ShowOriginalButton")
        self.toggle.setIcon(theme.icon("original"))
        self.toggle.clicked.connect(self._toggle)
        self.tokens = QLabel()
        self.tokens.setObjectName("TokenLabel")
        self.translate = None
        if m.imported and translate is not None:  # imported history comes as is: translated on demand
            self.translate = QPushButton()
            self.translate.setObjectName("TranslateButton")
            self.translate.setIcon(theme.icon("original"))
            self.translate.clicked.connect(lambda: self._translate(translate, m.id))
        lay = QVBoxLayout(self)
        for w in (self.text, chip_row(theme, root, files) if root else None, self.original, self.toggle,
                  self.translate, self.tokens):
            if w is not None:
                lay.addWidget(w)
        self.original.hide()  # after parenting: hiding a parentless widget does not stick
        self.set_message(m)

    def set_message(self, m: Message) -> None:
        shown = m.text_ru if m.text_ru is not None else m.text_en
        other = m.text_en
        self.text.setText(shown or "")
        self.original.setText(other or "")
        self.toggle.setVisible(bool(m.text_ru) and bool(other) and other != shown)
        self.tokens.setText(_tokens(m))
        self.tokens.setVisible(bool(self.tokens.text()))
        if self.translate is not None:
            self.translate.setText("Translate")
            self.translate.setEnabled(True)
            self.translate.setVisible(bool(m.text_ru) != bool(m.text_en))

    def _translate(self, translate: Callable[[int], None], message_id: int) -> None:
        self.translate.setText("Translating…")
        self.translate.setEnabled(False)
        translate(message_id)

    def _toggle(self) -> None:
        self.original.setHidden(not self.original.isHidden())
        self.toggle.setText("Show original" if self.original.isHidden() else "Hide original")


class ThreadView(QWidget):
    def __init__(self, theme: Theme, project_root: Path | None = None,
                 attachments: Callable[[int], list[Attachment]] = lambda _message_id: [],
                 translate: Callable[[int], None] | None = None):
        super().__init__()
        self.setObjectName("ThreadView")
        self._theme = theme
        self._root, self._attachments, self._translate = project_root, attachments, translate
        self._imported_label: QLabel | None = None  # above the first imported message
        self._items: dict[int, QWidget] = {}
        self._feed = QWidget()
        self._feed.setObjectName("ThreadFeed")
        self._layout = QVBoxLayout(self._feed)
        self._layout.addStretch(1)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(self._feed)
        bar = self._scroll.verticalScrollBar()
        self._stick = True  # follow new messages only while the view is at the bottom
        bar.valueChanged.connect(lambda v: setattr(self, "_stick", v >= bar.maximum() - 4))
        bar.rangeChanged.connect(lambda _low, top: self._stick and bar.setValue(top))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._scroll)

    def show_messages(self, messages: list[Message],
                      attachments_by_message: dict[int, list[Attachment]] | None = None) -> None:
        for w in self._items.values():
            w.setParent(None)
            w.deleteLater()
        self._items.clear()
        if self._imported_label is not None:
            self._imported_label.setParent(None)  # gone at once, deleted when Qt is ready
            self._imported_label.deleteLater()
            self._imported_label = None
        for m in messages:
            files = attachments_by_message.get(m.id, ()) if attachments_by_message is not None else None
            self.append(m, files)

    def append(self, m: Message, files: list[Attachment] | None = None) -> None:
        if m.imported and self._imported_label is None:
            self._imported_label = QLabel("imported")
            self._imported_label.setObjectName("ImportedLabel")
            self._imported_label.setToolTip("Copied from the agent's own session as is")
            self.append_widget(self._imported_label)
        if m.role in _LINE_NAMES:
            w = _text_label(_LINE_NAMES[m.role], markdown=False)
            w.setText(m.text_ru or m.text_en or "")
        else:
            att = files if files is not None else (self._attachments(m.id) if self._root else [])
            w = _Bubble(m, self._theme, self._root, att, self._translate)
        self._items[m.id] = w
        self.append_widget(w)

    def update_message(self, m: Message) -> None:
        w = self._items.get(m.id)
        if isinstance(w, _Bubble):
            w.set_message(m)
        elif w is not None:
            w.setText(m.text_ru or m.text_en or "")

    def append_widget(self, w: QWidget) -> None:
        self._layout.insertWidget(self._layout.count() - 1, w)  # above the stretch

    def bubble(self, message_id: int) -> QWidget:
        return self._items[message_id]

    def message_ids(self) -> list[int]:
        return list(self._items)
