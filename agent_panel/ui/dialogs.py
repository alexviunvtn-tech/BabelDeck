"""New channel, New thread, delete confirmation and Settings dialogs."""
from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QWidget)

from agent_panel.paths import THEMES_DIR
from agent_panel.store import Store

from .theme import Theme

AGENTS = [("Claude Code", "claude"), ("Antigravity", "agy")]


class NewChannelDialog(QDialog):
    def __init__(self, theme: Theme, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("NewChannelDialog")
        self.setWindowTitle("New channel")
        self.name_edit = QLineEdit()
        self.path_edit = QLineEdit()
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)

        path_row = QHBoxLayout()
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse)
        form = QFormLayout(self)
        form.addRow("Name", self.name_edit)
        form.addRow("Folder", path_row)
        form.addRow(buttons)
        self.name_edit.textChanged.connect(self._validate)
        self.path_edit.textChanged.connect(self._validate)
        self._validate()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Project folder", self.path_edit.text())
        if folder:
            self.path_edit.setText(folder)
            if not self.name_edit.text():
                self.name_edit.setText(Path(folder).name)

    def _validate(self) -> None:
        path = self.path_edit.text().strip()
        self.ok_button.setEnabled(bool(self.name_edit.text().strip()) and bool(path) and Path(path).is_dir())

    def values(self) -> tuple[str, Path]:
        return self.name_edit.text().strip(), Path(self.path_edit.text().strip())


class NewThreadDialog(QDialog):
    """Another way to give an order besides '@agent' in the channel."""

    def __init__(self, theme: Theme, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("NewThreadDialog")
        self.setWindowTitle("New thread")
        self.agent_combo = QComboBox()
        for label, agent in AGENTS:
            self.agent_combo.addItem(theme.icon(agent), label, agent)
        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText("What should the agent do?")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        form = QFormLayout(self)
        form.addRow("Agent", self.agent_combo)
        form.addRow("Order", self.text_edit)
        form.addRow(buttons)
        self.text_edit.textChanged.connect(lambda: self.ok_button.setEnabled(bool(self.text_edit.toPlainText().strip())))
        self.ok_button.setEnabled(False)

    def values(self) -> tuple[str, str]:
        return self.agent_combo.currentData(), self.text_edit.toPlainText().strip()


def confirm_delete(parent: QWidget | None, what: str) -> bool:
    text = (f"Delete {what}? Messages and tasks in BabelDeck are removed. "
            "Project files and agent sessions on disk are not touched.")
    return QMessageBox.question(parent, "Delete", text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes


class SettingsDialog(QDialog):
    def __init__(self, store: Store, themes_dir: Path = THEMES_DIR, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("SettingsDialog")
        self.setWindowTitle("Settings")
        self._store = store
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(sorted(p.parent.name for p in themes_dir.glob("*/theme.json")))
        self.theme_combo.setCurrentText(store.get_setting("theme", "default"))
        self.splash_check = QCheckBox("Show splash")
        self.splash_check.setChecked(store.get_setting("splash", "1") == "1")
        self.preview_check = QCheckBox("Preview translation")
        self.preview_check.setChecked(store.get_setting("preview", "1") == "1")
        self.claude_settings_check = QCheckBox("Load my Claude settings (plugins, hooks, CLAUDE.md)")
        self.claude_settings_check.setChecked(store.get_setting("claude_user_settings", "1") == "1")
        self.claude_settings_check.setToolTip("Off: about 30% fewer input tokens per Claude turn, but no global "
                                              "plugins, hooks, CLAUDE.md or allow rules. Applies to chats opened "
                                              "after the change.")
        self.notifications_check = QCheckBox("Show notifications")
        self.notifications_check.setChecked(store.get_setting("notifications", "1") == "1")
        self.notifications_check.setToolTip("Windows notifications when a thread needs a permission answer or a review")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form = QFormLayout(self)
        form.addRow("Theme", self.theme_combo)
        form.addRow(self.splash_check)
        form.addRow(self.preview_check)
        form.addRow(self.claude_settings_check)
        form.addRow(self.notifications_check)
        form.addRow(buttons)

    def accept(self) -> None:
        self._store.set_setting("theme", self.theme_combo.currentText())
        self._store.set_setting("splash", "1" if self.splash_check.isChecked() else "0")
        self._store.set_setting("preview", "1" if self.preview_check.isChecked() else "0")
        self._store.set_setting("claude_user_settings", "1" if self.claude_settings_check.isChecked() else "0")
        self._store.set_setting("notifications", "1" if self.notifications_check.isChecked() else "0")
        super().accept()
