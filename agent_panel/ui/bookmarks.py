"""Project bookmarks: project folders, files and web links in the chat header."""
from pathlib import Path
import re

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QMenu,
                               QPushButton, QWidget)

from agent_panel.store import Store

from .theme import Theme

HINT = "Only web links and files can be bookmarked."
_SCHEMES = ("http", "https", "file")
_LOCAL = re.compile(r"^([a-zA-Z]:[\\/]|/(?!/))")  # E:\…, E:/…, /… (no UNC \\server\…)
_EXEC_EXT = {".exe", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
             ".msi", ".msp", ".scr", ".pif", ".lnk", ".hta", ".reg", ".cpl"}


def to_url(target: str) -> QUrl | None:
    """A local path or an http/https/file link; anything else (javascript:, cmd:, ftp:, UNC…) is None."""
    target = target.strip()
    if not target:
        return None
    if _LOCAL.match(target):
        return QUrl.fromLocalFile(target)
    url = QUrl(target)
    if not (url.isValid() and url.scheme().lower() in _SCHEMES):
        return None
    if url.scheme().lower() == "file" and url.host() not in ("", "localhost"):
        return None  # disallow remote file://server/… UNC links
    return url


def open_target(target: str) -> bool:
    url = to_url(target)
    if url is None:
        return False
    if url.isLocalFile():
        path = Path(url.toLocalFile())
        if path.suffix.lower() in _EXEC_EXT:
            url = QUrl.fromLocalFile(str(path.parent))  # never execute scripts/programs directly
    return QDesktopServices.openUrl(url)


class BookmarkDialog(QDialog):
    def __init__(self, theme: Theme, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("BookmarkDialog")
        self.setWindowTitle("Add bookmark")
        self.title_edit = QLineEdit()
        self.target_edit = QLineEdit()
        self.target_edit.setPlaceholderText(r"E:\Project\docs  or  https://…")
        file_button = QPushButton("File…")
        file_button.clicked.connect(self._browse_file)
        folder_button = QPushButton("Folder…")
        folder_button.clicked.connect(self._browse_folder)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        row = QHBoxLayout()
        row.addWidget(self.target_edit, 1)
        row.addWidget(file_button)
        row.addWidget(folder_button)
        form = QFormLayout(self)
        form.addRow("Name", self.title_edit)
        form.addRow("Path or link", row)
        form.addRow(buttons)
        self.title_edit.textChanged.connect(self._validate)
        self.target_edit.textChanged.connect(self._validate)
        self._validate()

    def _browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Bookmark a file")
        self._picked(path)

    def _browse_folder(self) -> None:
        self._picked(QFileDialog.getExistingDirectory(self, "Bookmark a folder"))

    def _picked(self, path: str) -> None:
        if path:
            self.target_edit.setText(path)
            if not self.title_edit.text().strip():
                self.title_edit.setText(path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1])

    def _validate(self) -> None:
        ok = bool(self.title_edit.text().strip()) and to_url(self.target_edit.text()) is not None
        self.ok_button.setEnabled(ok)
        self.target_edit.setToolTip("" if ok or not self.target_edit.text().strip() else HINT)

    def values(self) -> tuple[str, str]:
        return self.title_edit.text().strip(), self.target_edit.text().strip()


class BookmarksBar(QWidget):
    hint = Signal(str)

    def __init__(self, project_id: int, store: Store, theme: Theme):
        super().__init__()
        self.setObjectName("BookmarksBar")
        self.project_id = project_id
        self._store, self._theme = store, theme
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self.add_button = QPushButton("+")
        self.add_button.setObjectName("AddBookmarkButton")
        self.add_button.setToolTip("Add a bookmark: a project folder, a file or a web link")
        self.add_button.clicked.connect(self._add)
        self.reload()

    def reload(self) -> None:
        while self._row.count():
            w = self._row.takeAt(0).widget()
            if w is not None and w is not self.add_button:
                w.setParent(None)  # gone from the bar at once, deleted when Qt is ready
                w.deleteLater()
        for b in self._store.bookmarks(self.project_id):
            button = QPushButton(b.title)
            button.setObjectName("BookmarkButton")
            button.setIcon(self._theme.icon("bookmark"))
            button.setToolTip(b.target)
            button.clicked.connect(lambda _=False, t=b.target: self._open(t))
            button.setContextMenuPolicy(button.contextMenuPolicy().CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pos, bid=b.id, w=button: self.menu_for(bid).exec(w.mapToGlobal(pos)))
            self._row.addWidget(button)
        self._row.addWidget(self.add_button)
        self._row.addStretch(1)

    def menu_for(self, bookmark_id: int) -> QMenu:
        menu = QMenu(self)
        menu.addAction(self._theme.icon("delete"), "Remove").triggered.connect(lambda: self._remove(bookmark_id))
        return menu

    def ask_bookmark(self) -> tuple[str, str] | None:
        dialog = BookmarkDialog(self._theme, self)
        return dialog.values() if dialog.exec() else None

    def _add(self) -> None:
        values = self.ask_bookmark()
        if values is None:
            return
        title, target = values
        if to_url(target) is None:
            self.hint.emit(HINT)
            return
        self._store.add_bookmark(self.project_id, title, target)
        self.reload()

    def _open(self, target: str) -> None:
        if not open_target(target):
            self.hint.emit(HINT if to_url(target) is None else f"Could not open {target}")

    def _remove(self, bookmark_id: int) -> None:
        self._store.delete_bookmark(bookmark_id)
        self.reload()
