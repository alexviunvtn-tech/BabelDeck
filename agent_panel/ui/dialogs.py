"""New channel and Settings dialogs."""
from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLineEdit, QPushButton, QWidget)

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
        self.agent_combo = QComboBox()
        for label, agent in AGENTS:
            self.agent_combo.addItem(theme.icon(agent), label, agent)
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
        form.addRow("Agent", self.agent_combo)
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

    def values(self) -> tuple[str, Path, str]:
        return self.name_edit.text().strip(), Path(self.path_edit.text().strip()), self.agent_combo.currentData()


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
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form = QFormLayout(self)
        form.addRow("Theme", self.theme_combo)
        form.addRow(self.splash_check)
        form.addRow(self.preview_check)
        form.addRow(self.claude_settings_check)
        form.addRow(buttons)

    def accept(self) -> None:
        self._store.set_setting("theme", self.theme_combo.currentText())
        self._store.set_setting("splash", "1" if self.splash_check.isChecked() else "0")
        self._store.set_setting("preview", "1" if self.preview_check.isChecked() else "0")
        self._store.set_setting("claude_user_settings", "1" if self.claude_settings_check.isChecked() else "0")
        super().accept()
