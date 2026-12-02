"""Import sessions: Claude Code sessions found on disk, grouped by folder, each with its own target
chat. The agents' files are only read; the import itself runs in the background (Workspace.import_sessions)."""
import json
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from agent_panel.importers import FoundSession, find_sessions
from agent_panel.store import Store, norm_path
from agent_panel.workspace import ImportItem, Workspace

from .theme import Theme

IMPORTED = "Imported"
NEW_CHAT = "New chat…"
OPEN_TIP = "Close it in Claude Code before you write here."
SCAN_KEY = "import_scan"  # setting: the last scan, so the dialog opens with it; Rescan refreshes it
OPEN_WINDOW = timedelta(minutes=2)


def _scan_to_json(at: datetime, sessions: list[FoundSession]) -> str:
    return json.dumps({"at": at.isoformat(), "sessions": [
        {"agent": s.agent, "session_id": s.session_id, "folder": str(s.folder), "title": s.title,
         "updated_at": s.updated_at.isoformat(), "message_count": s.message_count,
         "may_be_open": s.may_be_open, "path": str(s.path) if s.path else None} for s in sessions]})


def _scan_from_json(text: str, now: datetime) -> tuple[datetime, list[FoundSession]] | None:
    """The saved scan; "may be open" is checked again against the session file, the rest is as scanned."""
    try:
        data = json.loads(text)
        sessions = []
        for d in data["sessions"]:
            path = Path(d["path"]) if d.get("path") else None
            may_be_open = bool(d.get("may_be_open"))
            if path is not None:
                try:
                    may_be_open = now - datetime.fromtimestamp(path.stat().st_mtime) < OPEN_WINDOW
                except OSError:
                    pass
            sessions.append(FoundSession(d["agent"], d["session_id"], Path(d["folder"]), d["title"],
                                         datetime.fromisoformat(d["updated_at"]), int(d["message_count"]),
                                         may_be_open, path))
        return datetime.fromisoformat(data["at"]), sessions
    except (ValueError, KeyError, TypeError):
        return None  # a broken cache is just a reason to scan again


class ImportDialog(QDialog):
    _scanned = Signal(list)  # FoundSession list, from the scanning thread

    def __init__(self, store: Store, workspace: Workspace, theme: Theme, project_id: int | None = None,
                 parent: QWidget | None = None,
                 finder: Callable[[datetime], list[FoundSession]] | None = None,
                 now: Callable[[], datetime] = datetime.now):
        super().__init__(parent)
        self.setObjectName("ImportDialog")
        self.setWindowTitle("Import sessions")
        self.resize(900, 600)
        self._store, self._ws, self._theme = store, workspace, theme
        self._project_id, self._now = project_id, now
        self._finder = finder or (lambda at: find_sessions(at))  # looked up at call time
        self._sessions: list[FoundSession] = []
        self._manual: set[int] = set()  # session indexes whose Chat Master picked by hand
        self._total = 0
        self._running = False
        self._scanning = False
        self._scan_seq = 0

        self.collapse_button = QPushButton("Collapse all")
        self.collapse_button.setObjectName("ImportCollapseAll")
        self.collapse_button.setToolTip("Fold or unfold the sessions of every folder")
        self.collapse_button.clicked.connect(self.toggle_collapse)
        self.rescan_button = QPushButton("Rescan")
        self.rescan_button.setObjectName("ImportRescan")
        self.rescan_button.setToolTip("Look for sessions on disk again")
        self.rescan_button.clicked.connect(self.scan)
        top = QHBoxLayout()
        top.addWidget(self.collapse_button)
        top.addStretch(1)
        top.addWidget(self.rescan_button)

        self.tree = QTreeWidget()
        self.tree.setObjectName("ImportTree")
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Session", "", "Chat", ""])
        self.tree.itemChanged.connect(self._update)
        self.tree.itemExpanded.connect(self._fit_columns)
        self.tree.itemCollapsed.connect(self._fit_columns)

        self.into = QComboBox()
        self.into.setObjectName("ImportIntoChat")
        self.into.setToolTip("Chat for all checked sessions whose Chat you did not pick by hand")
        self.into.currentIndexChanged.connect(self._into_changed)
        self.warning = QLabel(f"Some sessions may be open now. {OPEN_TIP}")
        self.warning.setObjectName("ImportWarning")
        self.warning.setWordWrap(True)
        self.status = QLabel()
        self.status.setObjectName("ImportStatus")
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setObjectName("ImportProgress")
        self.import_button = QPushButton("Import")
        self.import_button.setObjectName("ImportButton")
        self.import_button.clicked.connect(self._import)
        bottom = QHBoxLayout()
        bottom.addWidget(QLabel("Into chat"))
        bottom.addWidget(self.into, 1)
        bottom.addWidget(self.progress, 1)
        bottom.addWidget(self.import_button)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.warning)
        lay.addWidget(self.status)
        lay.addLayout(bottom)
        self.warning.hide()
        self.progress.hide()
        self._scanned.connect(self._on_scanned)
        workspace.import_progress.connect(self._on_progress)
        workspace.import_finished.connect(self._on_finished)
        raw_saved = store.get_setting(SCAN_KEY, "")
        saved = _scan_from_json(raw_saved, now()) if raw_saved else None
        if saved is None:
            self.scan()  # the first time: nothing saved yet
        else:
            at, sessions = saved
            self._fill(sessions)
            self.status.setText(f"Last scan {at:%Y-%m-%d %H:%M} · {len(self._sessions)} sessions. "
                                "Rescan to update.")

    # ------------------------------------------------------------ public

    def scan(self) -> None:
        """Looks for sessions in the background; reading the history waits for Import."""
        if self._scanning or self._running:
            return
        self._scanning = True
        self._scan_seq += 1
        seq = self._scan_seq
        self.status.setText("Scanning…")
        self.import_button.setEnabled(False)
        self.rescan_button.setEnabled(False)
        now = self._now()

        def run():
            try:
                found = self._finder(now)
            except Exception as e:  # a broken folder must not kill the dialog
                found = [e]
            try:
                self._scanned.emit([seq, now, found])
            except RuntimeError:  # the dialog is gone
                pass

        threading.Thread(target=run, daemon=True, name="import-scan").start()

    def toggle_collapse(self) -> None:
        self.tree.blockSignals(True)  # collapseAll reports every item: fitting the columns each time froze the dialog
        try:
            if self.collapse_button.text() == "Collapse all":
                self.tree.collapseAll()
                self.collapse_button.setText("Expand all")
            else:
                self.tree.expandAll()
                self.collapse_button.setText("Collapse all")
        finally:
            self.tree.blockSignals(False)
        self._fit_columns()

    def _fit_columns(self) -> None:
        """Every column as wide as its longest value on screen; the sessions of a folded folder don't count."""
        for col in (0, 1, 3):
            self.tree.resizeColumnToContents(col)
        # Qt leaves out the styled check box and item padding of the first column
        self.tree.setColumnWidth(0, self.tree.columnWidth(0) + 24)
        widths = [self.tree.header().sectionSizeHint(2)]
        for folder in self._folders():
            rows = [folder] + ([folder.child(i) for i in range(folder.childCount())] if folder.isExpanded() else [])
            for row in rows:
                w = self.tree.itemWidget(row, 2)
                if isinstance(w, QLineEdit):  # its size hint ignores the text
                    widths.append(w.fontMetrics().horizontalAdvance(w.text()) + 24)
                elif w is not None:
                    widths.append(w.sizeHint().width())
        self.tree.setColumnWidth(2, max(widths))

    def session_of(self, item: QTreeWidgetItem) -> FoundSession:
        return self._sessions[item.data(0, Qt.UserRole)]

    def plan(self) -> list[ImportItem]:
        items = []
        for folder in self._folders():
            name = self._project_name(folder)
            for i in range(folder.childCount()):
                row = folder.child(i)
                if row.checkState(0) == Qt.Checked and row.flags() & Qt.ItemIsEnabled:
                    items.append(ImportItem(self.session_of(row), name, self._combo(row).currentData()))
        return items

    def ask_chat_name(self) -> str | None:
        text, ok = QInputDialog.getText(self, "New chat", "Title:")
        return text.strip() if ok and text.strip() else None

    # ------------------------------------------------------------ tree

    def _on_scanned(self, result: list) -> None:
        seq, at, found = result
        if seq != self._scan_seq:
            return
        self._scanning = False
        self.rescan_button.setEnabled(not self._running)
        if not (found and isinstance(found[0], Exception)):
            self._store.set_setting(SCAN_KEY, _scan_to_json(at, found))
        self._fill(found)

    def _fill(self, found: list) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        self._manual.clear()
        scan_error = found and isinstance(found[0], Exception)
        if scan_error:
            self.status.setText(f"Scan failed: {found[0]}")
            found = []
        want = norm_path(self._store.project(self._project_id).path) if self._project_id is not None else None
        self._sessions = [s for s in found if want is None or norm_path(s.folder) == want]
        groups: dict[str, list[int]] = {}
        for i, s in enumerate(self._sessions):  # the finder gives newest first: folders keep that order
            groups.setdefault(norm_path(s.folder), []).append(i)
        for indexes in groups.values():
            self._add_folder(indexes)
        self.tree.expandAll()
        self.collapse_button.setText("Collapse all")
        self._fit_columns()
        self.tree.blockSignals(False)
        if not scan_error:
            self.status.setText(f"{len(self._sessions)} sessions" if self._sessions else "No sessions found.")
        self._fill_into()
        self._update()

    def _add_folder(self, indexes: list[int]) -> None:
        folder = self._sessions[indexes[0]].folder
        project = self._store.project_by_path(folder)
        item = QTreeWidgetItem([str(folder), f"→ project {project.name} (exists)" if project else "→ new project"])
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate)
        item.setCheckState(0, Qt.Unchecked)
        item.setData(1, Qt.UserRole, project.id if project else None)
        self.tree.addTopLevelItem(item)
        if project is None:
            name = QLineEdit(folder.name)
            name.setObjectName("ImportProjectName")
            name.setToolTip("Name of the new project")
            name.textChanged.connect(self._fit_columns)
            self.tree.setItemWidget(item, 2, name)
        chats = self._store.chats(project.id) if project else []
        for i in indexes:
            self._add_session(item, i, chats)

    def _add_session(self, folder: QTreeWidgetItem, index: int, chats) -> None:
        s = self._sessions[index]
        row = QTreeWidgetItem([f"{s.updated_at:%Y-%m-%d %H:%M} · {s.title}", f"{s.message_count} msgs"])
        row.setIcon(0, self._theme.icon(s.agent))
        row.setData(0, Qt.UserRole, index)
        row.setToolTip(0, s.session_id)
        folder.addChild(row)
        note = None
        if self._store.thread_by_session(s.agent, s.session_id) is not None:
            row.setFlags(Qt.NoItemFlags)  # no check state at all: a folder click cannot pick it either
            note = QLabel("already in BabelDeck")
            note.setObjectName("ImportAlready")
        else:
            row.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            row.setCheckState(0, Qt.Unchecked)
            if s.may_be_open:
                note = QLabel("may be open now")
                note.setObjectName("ImportMayBeOpen")
                note.setToolTip(f"The session changed in the last 2 minutes. {OPEN_TIP}")
        combo = QComboBox()
        combo.setObjectName("ImportChatCombo")
        combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        for chat in chats:
            combo.addItem(chat.title, chat.id)
        if combo.findText(IMPORTED, Qt.MatchFixedString) < 0:
            combo.addItem(IMPORTED, IMPORTED)
        combo.addItem(NEW_CHAT, None)
        combo.setCurrentIndex(combo.findText(IMPORTED, Qt.MatchFixedString))
        combo.setProperty("prev", combo.currentIndex())
        combo.setEnabled(bool(row.flags() & Qt.ItemIsEnabled))
        combo.activated.connect(lambda i, r=row: self._picked(r, i))
        self.tree.setItemWidget(row, 2, combo)
        if note is not None:
            self.tree.setItemWidget(row, 3, note)

    def _folders(self) -> list[QTreeWidgetItem]:
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def _rows(self) -> list[QTreeWidgetItem]:
        return [f.child(i) for f in self._folders() for i in range(f.childCount())]

    def _combo(self, row: QTreeWidgetItem) -> QComboBox:
        return self.tree.itemWidget(row, 2)

    def _project_name(self, folder: QTreeWidgetItem) -> str:
        edit = self.tree.itemWidget(folder, 2)
        if edit is not None:
            return edit.text().strip() or Path(folder.text(0)).name
        return self._store.project(folder.data(1, Qt.UserRole)).name

    # ------------------------------------------------------------ chats

    def _picked(self, row: QTreeWidgetItem, index: int) -> None:
        combo = self._combo(row)
        self._manual.add(row.data(0, Qt.UserRole))
        if combo.itemData(index) is None:  # New chat…
            name = self.ask_chat_name()
            if not name:
                combo.setCurrentIndex(combo.property("prev"))
                return
            self._select_title(combo, name)
        combo.setProperty("prev", combo.currentIndex())

    @staticmethod
    def _select_title(combo: QComboBox, title: str) -> None:
        """Selects the chat of that title, adding it as a new chat before New chat… when the project has none."""
        at = combo.findText(title, Qt.MatchFixedString)
        if at < 0:
            at = combo.count() - 1
            combo.insertItem(at, title, title)
        combo.setCurrentIndex(at)
        combo.setProperty("prev", at)

    def _fill_into(self) -> None:
        self.into.blockSignals(True)
        self.into.clear()
        titles = [IMPORTED]
        for folder in self._folders():
            if folder.data(1, Qt.UserRole) is not None:
                titles += [c.title for c in self._store.chats(folder.data(1, Qt.UserRole))]
        for title in dict.fromkeys(titles):
            self.into.addItem(title, title)
        self.into.addItem(NEW_CHAT, None)
        self.into.setProperty("prev", 0)
        self.into.blockSignals(False)

    def _into_changed(self, index: int) -> None:
        title = self.into.itemData(index)
        if title is None:  # New chat…
            title = self.ask_chat_name()
            if not title:
                self.into.blockSignals(True)
                self.into.setCurrentIndex(self.into.property("prev"))
                self.into.blockSignals(False)
                return
            self.into.blockSignals(True)
            existing = self.into.findText(title, Qt.MatchFixedString)
            if existing >= 0:
                self.into.setCurrentIndex(existing)
            else:
                self.into.insertItem(self.into.count() - 1, title, title)
                self.into.setCurrentIndex(self.into.count() - 2)
            self.into.blockSignals(False)
        self.into.setProperty("prev", self.into.currentIndex())
        for row in self._rows():
            if (row.checkState(0) == Qt.Checked and row.flags() & Qt.ItemIsEnabled
                    and row.data(0, Qt.UserRole) not in self._manual):
                self._select_title(self._combo(row), title)

    # ------------------------------------------------------------ import

    def _update(self, *_args) -> None:
        checked = [r for r in self._rows() if r.checkState(0) == Qt.Checked and r.flags() & Qt.ItemIsEnabled]
        self.warning.setVisible(any(self.session_of(r).may_be_open for r in checked))
        self.import_button.setEnabled(bool(checked) and not self._running and not self._scanning)

    def _import(self) -> None:
        plan = self.plan()
        if not plan or self._running or self._scanning:
            return
        self._running, self._total = True, len(plan)
        self.import_button.setEnabled(False)
        self.rescan_button.setEnabled(False)
        self.progress.setRange(0, len(plan))
        self.progress.setValue(0)
        self.progress.show()
        self.status.setText("Importing…")
        if not self._ws.import_sessions(plan):
            self._running = False
            self.progress.hide()
            self.rescan_button.setEnabled(True)
            self.status.setText("Another import is already running.")
            self._update()

    def _on_progress(self, done: int, _total: int) -> None:
        if self._running:
            self.progress.setValue(done)

    def _on_finished(self, imported: int, problems: list) -> None:
        if not self._running:
            return
        self._running = False
        self.rescan_button.setEnabled(not self._scanning)
        if not problems:
            self.accept()
            return
        self.progress.hide()
        self.status.setText(f"Imported {imported} of {self._total}. " + "; ".join(problems))
        self.tree.blockSignals(True)
        for row in self._rows():  # disable rows that were imported so they cannot be picked again
            s = self.session_of(row)
            if self._store.thread_by_session(s.agent, s.session_id) is not None:
                row.setCheckState(0, Qt.Unchecked)
                row.setFlags(Qt.NoItemFlags)
                combo = self._combo(row)
                if combo is not None:
                    combo.setEnabled(False)
                note = QLabel("already in BabelDeck")
                note.setObjectName("ImportAlready")
                self.tree.setItemWidget(row, 3, note)
            elif row.checkState(0) == Qt.Checked:
                row.setCheckState(0, Qt.Unchecked)
        self.tree.blockSignals(False)
        self._update()
