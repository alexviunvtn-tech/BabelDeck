"""Project or chat brief: written in Russian (Markdown), translated once, put at the start of every new thread
(the project brief first, then the chat brief)."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPlainTextEdit, QScrollArea,
                               QVBoxLayout, QWidget)

from agent_panel.store import Store
from agent_panel.workspace import BriefOwner, Workspace

from .theme import Theme

_STATUS = {"empty": "No brief yet", "translating": "Translating…", "translated": "Translated",
           "failed": "Not translated: sent in Russian"}


class BriefEditor(QDialog):
    def __init__(self, owner: BriefOwner, owner_id: int, store: Store, workspace: Workspace, theme: Theme,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("BriefEditor")
        self.owner, self.owner_id = owner, owner_id
        self._ws = workspace
        if owner == "project":
            row = store.project(owner_id)
            self.setWindowTitle(f"Project brief — {row.name}")
            hint = "Goals, rules, key paths… Every new thread starts with this brief."
        else:
            row = store.chat(owner_id)
            self.setWindowTitle(f"Chat brief — {store.project(row.project_id).name} / {row.title}")
            hint = ("What this chat is about: goals, scope, done criteria… "
                    "Every new thread in this chat starts with it, after the project brief.")

        self.text = QPlainTextEdit(row.brief_ru)
        self.text.setObjectName("BriefText")
        self.text.setPlaceholderText(hint)
        self.preview = QLabel()
        self.preview.setObjectName("BriefPreview")
        self.preview.setTextFormat(Qt.MarkdownText)
        self.preview.setWordWrap(True)
        self.preview.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.preview)
        self.status = QLabel()
        self.status.setObjectName("BriefStatus")
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Close)
        self.save_button = buttons.button(QDialogButtonBox.Save)
        self.save_button.setIcon(theme.icon("brief"))
        self.save_button.clicked.connect(self.save)
        buttons.rejected.connect(self.reject)

        panes = QHBoxLayout()
        panes.addWidget(self.text, 1)
        panes.addWidget(scroll, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(buttons)
        lay = QVBoxLayout(self)
        lay.addLayout(panes, 1)
        lay.addLayout(bottom)
        self.resize(900, 520)

        self.text.textChanged.connect(self._update_preview)
        workspace.brief_changed.connect(self._on_brief_changed)
        self._update_preview()
        self._update_status()

    def save(self) -> None:
        """Stays open: the status line shows when the translation is ready."""
        self._ws.save_brief(self.owner, self.owner_id, self.text.toPlainText().strip())

    def _update_preview(self) -> None:
        self.preview.setText(self.text.toPlainText())

    def _on_brief_changed(self, owner: str, owner_id: int) -> None:
        if (owner, owner_id) == (self.owner, self.owner_id):
            self._update_status()

    def _update_status(self) -> None:
        state = self._ws.brief_state(self.owner, self.owner_id)
        self.status.setText(_STATUS[state])
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
