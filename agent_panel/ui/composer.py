"""Input line: Russian text -> (translation preview) -> English sent to the agent. Files and images dropped or
pasted (Ctrl+V) are attached: copied into the project at once and shown as chips above the field."""
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QPixmap, QShortcut, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QCompleter, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QToolButton,
                               QVBoxLayout, QWidget)

from agent_panel.attachments import AttachError, prepare, save_clipboard_image
from agent_panel.orders import AGENT_ALIASES
from agent_panel.store import Store
from agent_panel.translate.pipeline import needs_translation

from .theme import Theme

Mode = Literal["edit_ru", "translating", "review_en"]
FileRef = tuple[str, str, str]  # (path relative to the project, original name, "image" | "file")
ONLY_FILES = "(see attached files)"  # the order when Master sends files without text
# a click opens only these with their usual program; anything else (.py, .bat, .exe, .lnk…) shows its folder:
# opening a script or a program would run it
SAFE_TO_OPEN = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".txt", ".md", ".log", ".pdf", ".json", ".csv"}
_THUMB_CACHE: OrderedDict[tuple[str, int, int], QPixmap] = OrderedDict()
_THUMB_LIMIT = 128


def _cached_thumb(path: Path, size: int) -> QPixmap:
    try:
        key = (str(path), size, path.stat().st_mtime_ns)
    except OSError:
        return QPixmap()
    cached = _THUMB_CACHE.get(key)
    if cached is not None:
        _THUMB_CACHE.move_to_end(key)
        return cached
    pixmap = QPixmap(str(path))
    if not pixmap.isNull() and max(pixmap.width(), pixmap.height()) > size:
        pixmap = pixmap.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if not pixmap.isNull():
        _THUMB_CACHE[key] = pixmap
        if len(_THUMB_CACHE) > _THUMB_LIMIT:
            _THUMB_CACHE.popitem(last=False)
    return pixmap


class AttachmentChip(QFrame):
    """A file under a message or above the input: thumbnail or file icon, name; × in the composer.
    In messages a click opens the file with its usual program, never anything else."""
    removed = Signal()

    def __init__(self, theme: Theme, root: Path, path_rel: str, name: str, kind: str, size: int = 48,
                 removable: bool = False):
        super().__init__()
        self.setObjectName("AttachmentChip")
        self.setProperty("kind", kind)
        self.setToolTip(path_rel)
        self._root = root
        self._path = root / path_rel
        self._opens = not removable
        thumb = QLabel()
        thumb.setObjectName("AttachmentThumb")
        pixmap = _cached_thumb(self._path, size) if kind == "image" else QPixmap()
        if pixmap.isNull():
            pixmap = theme.icon("image" if kind == "image" else "file").pixmap(24, 24)
        thumb.setPixmap(pixmap)
        label = QLabel(name)
        label.setObjectName("AttachmentName")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.addWidget(thumb)
        lay.addWidget(label)
        if removable:
            remove = QToolButton()
            remove.setObjectName("RemoveAttachmentButton")
            remove.setText("×")
            remove.setToolTip("Remove from this message (the copy stays in the project)")
            remove.clicked.connect(self.removed)
            lay.addWidget(remove)
        else:
            self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if self._opens and event.button() == Qt.LeftButton:
            try:
                inside = self._path.resolve().is_relative_to(self._root.resolve())
            except OSError:
                inside = False
            if inside:
                target = self._path if self._path.suffix.lower() in SAFE_TO_OPEN else self._path.parent
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        super().mouseReleaseEvent(event)


def chip_row(theme: Theme, root: Path, files, size: int = 160) -> QWidget | None:
    """Chips of a message or a feed item (Attachment rows), or None when it has no files."""
    if not files:
        return None
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    for a in files:
        lay.addWidget(AttachmentChip(theme, root, a.path_rel, a.name, a.kind, size))
    lay.addStretch(1)
    return row


class _Edit(QPlainTextEdit):
    """Dropped files and pasted images go to the composer as attachments; plain text stays text."""

    def __init__(self, composer: "Composer"):
        super().__init__()
        self._composer = composer

    def canInsertFromMimeData(self, source) -> bool:
        return self._composer.takes(source) or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source) -> None:
        if self._composer.takes(source):
            self._composer.attach_mime(source)
        else:
            super().insertFromMimeData(source)


COMMANDS_HINT = "Commands appear after the first Claude reply in this project."
Commands = Callable[[str | None], list[tuple[str, str]] | None]


class Composer(QWidget):
    translate_requested = Signal(str)     # text_ru
    send_requested = Signal(str, str, list)  # text_en, text_ru, files: list[FileRef]
    stop_requested = Signal()

    def __init__(self, store: Store, theme: Theme, validate: Callable[[str], str | None] | None = None,
                 completions: Callable[[], list[str]] | None = None,
                 project_root: Callable[[], Path] | None = None, commands: Commands | None = None):
        """validate(text_ru) returns a hint to show instead of sending, or None.
        completions() gives '@agent' and '#12 title' items offered after '@' or '#'; only the token is inserted.
        project_root() is where attachments are copied; without it nothing can be attached.
        commands(agent) gives the '/' commands offered at the start of a message (agent None) or right after a
        leading '@agent': (name, description); None = no commands here, [] = none known yet."""
        super().__init__()
        self.setObjectName("Composer")
        self.setAcceptDrops(project_root is not None)
        self._store = store
        self._theme = theme
        self._validate = validate
        self._completions = completions
        self._commands = commands
        self._project_root = project_root
        self._files: list[tuple[FileRef, AttachmentChip]] = []
        self.mode: Mode = "edit_ru"
        self._original_ru = ""

        self.preview_button = QToolButton()
        self.preview_button.setText("Preview")
        self.preview_button.setIcon(theme.icon("preview"))
        self.preview_button.setCheckable(True)
        self.preview_button.setChecked(store.get_setting("preview", "1") == "1")
        self.preview_button.setToolTip("Show the English translation before sending")
        self.preview_button.toggled.connect(lambda on: store.set_setting("preview", "1" if on else "0"))
        self.edit = _Edit(self)
        self.edit.setPlaceholderText("Message… (Ctrl+Enter to send)")
        self.edit.setFixedHeight(90)
        self.send_button = QPushButton("Send")
        self.send_button.setIcon(theme.icon("send"))
        self.send_button.clicked.connect(self.send)
        self.send_as_is_button = QPushButton("Send as is")
        self.send_as_is_button.setObjectName("SendAsIsButton")
        self.send_as_is_button.setToolTip("Send without translation")
        self.send_as_is_button.clicked.connect(self.send_as_is)
        self.back_button = QPushButton("Back")
        self.back_button.setObjectName("BackToRussianButton")
        self.back_button.setToolTip("Return to your Russian text to edit it")
        self.back_button.clicked.connect(self.cancel_review)
        self.back_button.hide()
        self.stop_button = QPushButton("Stop")
        self.stop_button.setIcon(theme.icon("stop"))
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_requested)
        QShortcut(QKeySequence("Ctrl+Return"), self.edit, activated=self.send)
        QShortcut(QKeySequence("Ctrl+Enter"), self.edit, activated=self.send)
        self.completer = QCompleter(self)
        self.completer.setWidget(self.edit)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.activated.connect(self.insert_completion)
        if completions is not None or commands is not None:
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
        self.attachment_bar = QWidget()
        self.attachment_bar.setObjectName("AttachmentBar")
        self._chips = QHBoxLayout(self.attachment_bar)
        self._chips.setContentsMargins(0, 0, 0, 0)
        clip = QLabel()
        clip.setPixmap(theme.icon("attach").pixmap(16, 16))
        self._chips.addWidget(clip)
        self._chips.addStretch(1)
        self.attachment_bar.hide()

        buttons = QVBoxLayout()
        for b in (self.send_button, self.back_button, self.send_as_is_button, self.stop_button):
            buttons.addWidget(b)
        row = QHBoxLayout()
        row.addWidget(self.preview_button)
        row.addWidget(self.edit, 1)
        row.addLayout(buttons)
        lay = QVBoxLayout(self)
        lay.addWidget(self.hint_label)
        lay.addWidget(self.failure_bar)
        lay.addWidget(self.attachment_bar)
        lay.addLayout(row)

    # ------------------------------------------------------------ attachments

    def files(self) -> list[FileRef]:
        return [ref for ref, _chip in self._files]

    def takes(self, mime) -> bool:
        """Local files and images become attachments, when this composer has a project to copy them into."""
        if self._project_root is None:
            return False
        # Excel and other Office apps put a picture next to copied text: then the text is what Master pastes
        files = mime.hasUrls() and any(u.isLocalFile() for u in mime.urls())
        return files or (mime.hasImage() and not mime.hasText())

    def attach_mime(self, mime) -> None:
        if mime.hasUrls() and any(u.isLocalFile() for u in mime.urls()):
            self.attach_paths([Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()])
        elif mime.hasImage():
            img = mime.imageData()
            if img is not None and hasattr(img, "save"):
                self._attach(lambda root, now: save_clipboard_image(root, img, now))

    def attach_paths(self, paths: list[Path]) -> None:
        """Each file is copied now; what fails gets a hint, the rest is attached."""
        hints = []
        for p in paths:
            hint = self._attach(lambda root, now, p=p: prepare(root, p, now), show_hint=False)
            if hint and hint not in hints:
                hints.append(hint)
        self.hint_label.setText(" ".join(hints))
        self.hint_label.setVisible(bool(hints))

    def _attach(self, make, show_hint: bool = True) -> str | None:
        try:
            ref = make(self._project_root(), datetime.now())
        except AttachError as e:
            if show_hint:
                self.hint_label.setText(str(e))
                self.hint_label.show()
            return str(e)
        chip = AttachmentChip(self._theme, self._project_root(), *ref, removable=True)
        chip.removed.connect(lambda: self._remove(chip))
        self._files.append((ref, chip))
        self._chips.insertWidget(self._chips.count() - 1, chip)
        self.attachment_bar.show()
        return None

    def _remove(self, chip: AttachmentChip) -> None:
        """Only out of this message: the copy already in the project stays there."""
        self._files = [(ref, c) for ref, c in self._files if c is not chip]
        chip.setParent(None)
        chip.deleteLater()
        self.attachment_bar.setVisible(bool(self._files))

    def _clear_files(self) -> None:
        for _ref, chip in self._files:
            chip.setParent(None)
            chip.deleteLater()
        self._files = []
        self.attachment_bar.hide()

    def dragEnterEvent(self, event) -> None:
        if self.takes(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        if self.takes(event.mimeData()):
            self.attach_mime(event.mimeData())
            event.acceptProposedAction()

    # ------------------------------------------------------------ sending

    def _text(self) -> str:
        """The typed text; with files only (or only '@agent') the order is ONLY_FILES."""
        text = self.edit.toPlainText().strip()
        if self._files and self.mode == "edit_ru" and (not text or (text.startswith("@") and len(text.split()) == 1)):
            return f"{text} {ONLY_FILES}".strip()
        return text

    def send(self) -> None:
        text = self._text()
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
        if self.mode == "translating":
            return
        text = self._original_ru if self.mode == "review_en" else self._text()
        if text and not self._blocked(text):
            self._emit_send(text, text)

    def cancel_review(self) -> None:
        """Leaves review_en mode and restores the Russian original in the editor."""
        if self.mode != "review_en":
            return
        self.edit.setPlainText(self._original_ru)
        self._set_mode("edit_ru")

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
        text = self._text() or self._original_ru
        if text and not self._blocked(text):
            self.failure_bar.hide()
            self._emit_send(text, text)

    def completion_items(self) -> list[str]:
        if self.completion_prefix().startswith("/"):
            commands = self._slash_commands() or []
            return [f"/{n} — {d}" if d else f"/{n}" for n, d in commands] or [COMMANDS_HINT]
        return self._completions() if self._completions else []

    def _before_cursor(self) -> str:
        return self.edit.toPlainText()[: self.edit.textCursor().position()]

    def _slash_commands(self) -> list[tuple[str, str]] | None:
        """The commands for a '/' token at the start of the message or right after a leading '@agent'."""
        if self._commands is None:
            return None
        head = self._before_cursor().rsplit("/", 1)[0].split()
        if not head:
            return self._commands(None)
        if len(head) == 1 and head[0].startswith("@"):
            agent = AGENT_ALIASES.get(head[0][1:].rstrip(",:;.!?").lower())
            return self._commands(agent) if agent else None
        return None

    def completion_prefix(self) -> str:
        """The '@…', '#…' or '/…' token right before the cursor, else ''."""
        before = self._before_cursor()
        token = before.split()[-1] if before and not before[-1].isspace() else ""
        if token.startswith("/") and "/" not in token[1:]:
            return token if self._slash_commands() is not None else ""
        return token if token[:1] in ("@", "#") else ""

    def insert_completion(self, item: str) -> None:
        cursor = self.edit.textCursor()
        cursor.beginEditBlock()
        for _ in self.completion_prefix():
            cursor.deletePreviousChar()
        cursor.insertText(item.split()[0] + " ")
        cursor.endEditBlock()
        self.edit.setTextCursor(cursor)
        self.completer.popup().hide()

    def _update_completer(self) -> None:
        prefix = self.completion_prefix()
        if not prefix:
            self.completer.popup().hide()
            return
        model = QStandardItemModel(self.completer)
        items = self.completion_items()
        for text in items:
            item = QStandardItem(text)
            if text == COMMANDS_HINT:
                item.setFlags(Qt.NoItemFlags)  # a hint, not something to insert
            model.appendRow(item)
        self.completer.setModel(model)
        self.completer.setCompletionPrefix("" if items == [COMMANDS_HINT] else prefix)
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
        files = self.files()
        self.edit.clear()
        self._clear_files()
        self._set_mode("edit_ru")
        self.send_requested.emit(text_en, text_ru, files)

    def _set_mode(self, mode: Mode) -> None:
        self.mode = mode
        self.edit.setReadOnly(mode == "translating")
        self.back_button.setVisible(mode == "review_en")
        self.send_button.setText({"edit_ru": "Send", "translating": "Translating…", "review_en": "Send English"}[mode])
