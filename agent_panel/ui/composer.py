"""Input line: Russian text -> (translation preview) -> English sent to the agent."""
from typing import Callable, Literal

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QCompleter, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QToolButton, QVBoxLayout, QWidget

from agent_panel.store import Store
from agent_panel.translate.pipeline import needs_translation

from .theme import Theme

Mode = Literal["edit_ru", "translating", "review_en"]


class Composer(QWidget):
    translate_requested = Signal(str)     # text_ru
    send_requested = Signal(str, str)     # text_en, text_ru
    stop_requested = Signal()

    def __init__(self, store: Store, theme: Theme, validate: Callable[[str], str | None] | None = None,
                 completions: Callable[[], list[str]] | None = None):
        """validate(text_ru) returns a hint to show instead of sending, or None.
        completions() gives '@agent' and '#12 title' items offered after '@' or '#'; only the token is inserted."""
        super().__init__()
        self.setObjectName("Composer")
        self._store = store
        self._validate = validate
        self._completions = completions
        self.mode: Mode = "edit_ru"
        self._original_ru = ""

        self.preview_button = QToolButton()
        self.preview_button.setText("Preview")
        self.preview_button.setIcon(theme.icon("preview"))
        self.preview_button.setCheckable(True)
        self.preview_button.setChecked(store.get_setting("preview", "1") == "1")
        self.preview_button.setToolTip("Show the English translation before sending")
        self.preview_button.toggled.connect(lambda on: store.set_setting("preview", "1" if on else "0"))
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText("Message… (Ctrl+Enter to send)")
        self.edit.setFixedHeight(90)
        self.send_button = QPushButton("Send")
        self.send_button.setIcon(theme.icon("send"))
        self.send_button.clicked.connect(self.send)
        self.send_as_is_button = QPushButton("Send as is")
        self.send_as_is_button.setObjectName("SendAsIsButton")
        self.send_as_is_button.setToolTip("Send without translation")
        self.send_as_is_button.clicked.connect(self.send_as_is)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setIcon(theme.icon("stop"))
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_requested)
        QShortcut(QKeySequence("Ctrl+Return"), self.edit, activated=self.send)
        self.completer = QCompleter(self)
        self.completer.setWidget(self.edit)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.activated.connect(self.insert_completion)
        if completions is not None:
            self.edit.textChanged.connect(self._update_completer)

        self.failure_bar = QFrame()
        self.failure_bar.setObjectName("TranslationFailureBar")
        self.failure_label = QLabel()
        self.failure_label.setObjectName("NoticeLine")
        self.send_original_button = QPushButton("Send original")
        self.send_original_button.clicked.connect(self._send_original)
        self.edit_button = QPushButton("Edit")
        self.edit_button.clicked.connect(self.failure_bar.hide)
        bar = QHBoxLayout(self.failure_bar)
        bar.addWidget(self.failure_label, 1)
        bar.addWidget(self.send_original_button)
        bar.addWidget(self.edit_button)
        self.failure_bar.hide()
        self.hint_label = QLabel()
        self.hint_label.setObjectName("ComposerHint")
        self.hint_label.hide()

        buttons = QVBoxLayout()
        for b in (self.send_button, self.send_as_is_button, self.stop_button):
            buttons.addWidget(b)
        row = QHBoxLayout()
        row.addWidget(self.preview_button)
        row.addWidget(self.edit, 1)
        row.addLayout(buttons)
        lay = QVBoxLayout(self)
        lay.addWidget(self.hint_label)
        lay.addWidget(self.failure_bar)
        lay.addLayout(row)

    def send(self) -> None:
        text = self.edit.toPlainText().strip()
        if self.mode == "translating" or not text:
            return
        if self._blocked(self._original_ru if self.mode == "review_en" else text):
            return
        if self.mode == "review_en":
            self._emit_send(text, self._original_ru)
        elif needs_translation(text, "ru"):
            self._original_ru = text
            self._set_mode("translating")
            self.failure_bar.hide()
            self.translate_requested.emit(text)
        else:
            self._emit_send(text, text)

    def send_as_is(self) -> None:
        text = self.edit.toPlainText().strip()
        if text and self.mode != "translating" and not self._blocked(text):
            self._emit_send(text, text)

    def set_translation(self, text_en: str) -> None:
        if self.mode != "translating":
            return
        if self.preview_button.isChecked():
            self.edit.setPlainText(text_en)
            self._set_mode("review_en")
        else:
            self._emit_send(text_en, self._original_ru)

    def translation_failed(self, message: str) -> None:
        if self.mode != "translating":
            return
        self.edit.setPlainText(self._original_ru)
        self._set_mode("edit_ru")
        lost = "placeholder" in message  # protect.PlaceholderError; anything else is another failure
        self.failure_label.setText("Translation lost protected text. Send original?" if lost
                                   else f"Translation failed: {message}. Send original?")
        self.failure_label.setToolTip(message)
        self.failure_bar.show()

    def set_busy(self, busy: bool) -> None:
        self.stop_button.setEnabled(busy)

    def _send_original(self) -> None:
        if not self._blocked(self._original_ru):
            self.failure_bar.hide()
            self._emit_send(self._original_ru, self._original_ru)

    def completion_items(self) -> list[str]:
        return self._completions() if self._completions else []

    def completion_prefix(self) -> str:
        """The '@…' or '#…' token right before the cursor, else ''."""
        before = self.edit.toPlainText()[: self.edit.textCursor().position()]
        token = before.split()[-1] if before and not before[-1].isspace() else ""
        return token if token[:1] in ("@", "#") else ""

    def insert_completion(self, item: str) -> None:
        cursor = self.edit.textCursor()
        for _ in self.completion_prefix():
            cursor.deletePreviousChar()
        cursor.insertText(item.split()[0] + " ")
        self.edit.setTextCursor(cursor)
        self.completer.popup().hide()

    def _update_completer(self) -> None:
        prefix = self.completion_prefix()
        if not prefix:
            self.completer.popup().hide()
            return
        self.completer.setModel(QStringListModel(self.completion_items(), self.completer))
        self.completer.setCompletionPrefix(prefix)
        if self.completer.completionCount():
            rect = self.edit.cursorRect()
            rect.setWidth(260)
            self.completer.complete(rect)
        else:
            self.completer.popup().hide()

    def _blocked(self, text_ru: str) -> bool:
        hint = self._validate(text_ru) if self._validate else None
        self.hint_label.setText(hint or "")
        self.hint_label.setVisible(bool(hint))
        return bool(hint)

    def _emit_send(self, text_en: str, text_ru: str) -> None:
        self.edit.clear()
        self._set_mode("edit_ru")
        self.send_requested.emit(text_en, text_ru)

    def _set_mode(self, mode: Mode) -> None:
        self.mode = mode
        self.edit.setReadOnly(mode == "translating")
        self.send_button.setText({"edit_ru": "Send", "translating": "Translating…", "review_en": "Send English"}[mode])
