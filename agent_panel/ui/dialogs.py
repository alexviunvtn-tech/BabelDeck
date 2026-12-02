"""New project, New chat, Move to chat, New thread, delete confirmation and Settings dialogs."""
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QWidget)

from agent_panel.agents.models import AGY_CATALOG, AgyCatalog, AgyModel, Choice, default_choice
from agent_panel.paths import APP_ROOT, MODELS_DIR, THEMES_DIR
from agent_panel.store import Chat, Store
from agent_panel.translate.engine import installed_engines
from agent_panel.translate.engines import ENGINES, SETTING_KEYS, chosen_engine, direction, report_speeds

from .choice_picker import ChoicePicker
from .theme import Theme

AGENTS = [("Claude Code", "claude"), ("Antigravity", "agy")]


class NewProjectDialog(QDialog):
    """Name, folder and the first chat: a project never starts empty."""

    def __init__(self, theme: Theme, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("NewProjectDialog")
        self.setWindowTitle("New project")
        self.name_edit = QLineEdit()
        self.path_edit = QLineEdit()
        self.first_chat_edit = QLineEdit("General")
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
        form.addRow("First chat", self.first_chat_edit)
        form.addRow(buttons)
        for edit in (self.name_edit, self.path_edit, self.first_chat_edit):
            edit.textChanged.connect(self._validate)
        self._validate()

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Project folder", self.path_edit.text())
        if folder:
            self.path_edit.setText(folder)
            if not self.name_edit.text():
                self.name_edit.setText(Path(folder).name)

    def _validate(self) -> None:
        path = self.path_edit.text().strip()
        self.ok_button.setEnabled(bool(self.name_edit.text().strip()) and bool(path) and Path(path).is_dir()
                                  and bool(self.first_chat_edit.text().strip()))

    def values(self) -> tuple[str, Path, str]:
        return self.name_edit.text().strip(), Path(self.path_edit.text().strip()), self.first_chat_edit.text().strip()


class NewChatDialog(QDialog):
    """A topic inside a project: "Design doc", "Roadmap", "Phase 1"…"""

    def __init__(self, theme: Theme, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("NewChatDialog")
        self.setWindowTitle("New chat")
        self.title_edit = QLineEdit()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        self.ok_button.setIcon(theme.icon("add_chat"))
        form = QFormLayout(self)
        form.addRow("Title", self.title_edit)
        form.addRow(buttons)
        self.title_edit.textChanged.connect(lambda text: self.ok_button.setEnabled(bool(text.strip())))
        self.ok_button.setEnabled(False)

    def value(self) -> str:
        return self.title_edit.text().strip()


class MoveThreadDialog(QDialog):
    """Move to chat…: another chat of the same project, or a new one."""

    def __init__(self, chats: list[Chat], theme: Theme, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("MoveThreadDialog")
        self.setWindowTitle("Move to chat")
        self.chat_combo = QComboBox()
        self.chat_combo.setObjectName("MoveChatCombo")
        for chat in chats:
            self.chat_combo.addItem(chat.title, chat.id)
        self.chat_combo.addItem(theme.icon("add_chat"), "New chat…", None)
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("MoveNewChatEdit")
        self.name_edit.setPlaceholderText("New chat title")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.move_button = buttons.button(QDialogButtonBox.Ok)
        self.move_button.setText("Move")
        self.move_button.setIcon(theme.icon("chat"))
        form = QFormLayout(self)
        form.addRow("Chat", self.chat_combo)
        form.addRow(self.name_edit)
        form.addRow(buttons)
        self.chat_combo.currentIndexChanged.connect(self._update)
        self.name_edit.textChanged.connect(self._update)
        self._update()

    def _update(self) -> None:
        new = self.chat_combo.currentData() is None
        self.name_edit.setVisible(new)
        self.move_button.setEnabled(not new or bool(self.name_edit.text().strip()))

    def value(self) -> int | str:
        """A chat id, or the title of a new chat."""
        chat_id = self.chat_combo.currentData()
        return self.name_edit.text().strip() if chat_id is None else chat_id


class NewThreadDialog(QDialog):
    """Another way to give an order besides '@agent' in the chat."""

    def __init__(self, theme: Theme, parent: QWidget | None = None,
                 defaults: Callable[[str], Choice] = lambda agent: Choice(),
                 agy_models: Callable[[], list[AgyModel]] = list):
        super().__init__(parent)
        self.setObjectName("NewThreadDialog")
        self._defaults, self._agy_models = defaults, agy_models
        self.picker = ChoicePicker(parent=self)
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
        form.addRow("Model", self.picker.model_combo)
        form.addRow("Effort", self.picker.effort_combo)
        form.addRow("Order", self.text_edit)
        self.agent_combo.currentIndexChanged.connect(self._fill_choice)
        self._fill_choice()
        form.addRow(buttons)
        self.text_edit.textChanged.connect(lambda: self.ok_button.setEnabled(bool(self.text_edit.toPlainText().strip())))
        self.ok_button.setEnabled(False)

    def values(self) -> tuple[str, str]:
        return self.agent_combo.currentData(), self.text_edit.toPlainText().strip()

    def choice(self) -> Choice:
        return self.picker.choice()

    def _fill_choice(self) -> None:
        agent = self.agent_combo.currentData()
        self.picker.fill(agent, self._defaults(agent), self._agy_models() if agent == "agy" else [])


def confirm_delete(parent: QWidget | None, what: str) -> bool:
    text = (f"Delete {what}? Messages and tasks in BabelDeck are removed. "
            "Project files and agent sessions on disk are not touched. "
            "Files in .babeldeck\\attachments are kept.")
    return QMessageBox.question(parent, "Delete", text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes


class SettingsDialog(QDialog):
    translation_engines_changed = Signal()

    def __init__(self, store: Store, themes_dir: Path = THEMES_DIR, parent: QWidget | None = None,
                 installed: list[str] | None = None, agy_catalog: AgyCatalog | None = None):
        super().__init__(parent)
        self.setObjectName("SettingsDialog")
        self._agy_catalog = agy_catalog or AGY_CATALOG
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
        self.handoff_spin = QSpinBox()
        self.handoff_spin.setObjectName("HandoffAfter")
        self.handoff_spin.setRange(0, 1000)
        try:
            handoff_val = int(store.get_setting("handoff_after", "40") or 0)
        except ValueError:
            handoff_val = 40
        self.handoff_spin.setValue(max(0, min(1000, handoff_val)))
        self.handoff_spin.setToolTip("Messages in a thread (yours and the agent's) before the panel suggests "
                                     "Continue in new thread. 0 turns the hint off.")
        if installed is None:
            installed = installed_engines(MODELS_DIR)
        speeds = report_speeds(APP_ROOT / "Docs" / "translation-compare.md")
        self._engine_combos = {}
        for pair in SETTING_KEYS:
            combo = QComboBox()
            combo.setObjectName("EngineRuEn" if pair == ("ru", "en") else "EngineEnRu")
            for engine_id in installed:
                combo.addItem(ENGINES[engine_id].label, engine_id)
                ms = speeds.get((engine_id, direction(pair)))
                if ms is not None:
                    combo.setItemData(combo.count() - 1, f"About {ms} ms per phrase (Docs/translation-compare.md)",
                                      Qt.ToolTipRole)
            current = chosen_engine(store, pair)
            combo.setCurrentIndex(max(combo.findData(current if current in installed else "opus"), 0))
            self._engine_combos[pair] = combo
        self.engine_ru_en, self.engine_en_ru = self._engine_combos[("ru", "en")], self._engine_combos[("en", "ru")]
        translation = QGroupBox("Translation")
        translation_form = QFormLayout(translation)
        translation_form.addRow("Your messages (ru → en)", self.engine_ru_en)
        translation_form.addRow("Agent replies (en → ru)", self.engine_en_ru)
        self.claude_picker = ChoicePicker("DefaultClaudeModel", "DefaultClaudeEffort", parent=self)
        self.claude_picker.fill("claude", default_choice(store, "claude"), [])
        self.agy_picker = ChoicePicker("DefaultAgyModel", "DefaultAgyEffort", parent=self)
        self.agy_picker.fill("agy", default_choice(store, "agy"), self._agy_catalog.models())
        refresh = QPushButton("Refresh Antigravity models")
        refresh.setObjectName("RefreshAgyModels")
        refresh.setToolTip("Asks `agy models` again")
        refresh.clicked.connect(
            lambda: self.agy_picker.fill("agy", self.agy_picker.choice(), self._agy_catalog.models(refresh=True)))
        agents = QGroupBox("Agents")
        agents.setToolTip("Model and effort for new threads. Old threads keep theirs; change them in the thread header.")
        agents_form = QFormLayout(agents)
        agents_form.addRow("Claude Code model", self.claude_picker.model_combo)
        agents_form.addRow("Claude Code effort", self.claude_picker.effort_combo)
        agents_form.addRow("Antigravity model", self.agy_picker.model_combo)
        agents_form.addRow("Antigravity effort", self.agy_picker.effort_combo)
        agents_form.addRow(refresh)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form = QFormLayout(self)
        form.addRow("Theme", self.theme_combo)
        form.addRow(self.splash_check)
        form.addRow(self.preview_check)
        form.addRow(self.claude_settings_check)
        form.addRow(self.notifications_check)
        form.addRow("Suggest a new thread after", self.handoff_spin)
        form.addRow(agents)
        form.addRow(translation)
        form.addRow(buttons)

    def accept(self) -> None:
        self._store.set_setting("theme", self.theme_combo.currentText())
        self._store.set_setting("splash", "1" if self.splash_check.isChecked() else "0")
        self._store.set_setting("preview", "1" if self.preview_check.isChecked() else "0")
        self._store.set_setting("claude_user_settings", "1" if self.claude_settings_check.isChecked() else "0")
        self._store.set_setting("notifications", "1" if self.notifications_check.isChecked() else "0")
        self._store.set_setting("handoff_after", str(self.handoff_spin.value()))
        for agent, picker in (("claude", self.claude_picker), ("agy", self.agy_picker)):
            choice = picker.choice()
            self._store.set_setting(f"{agent}_model", choice.model or "")
            self._store.set_setting(f"{agent}_effort", choice.effort or "")
        changed = False
        for pair, combo in self._engine_combos.items():
            engine_id = combo.currentData()
            if engine_id is None:
                continue
            changed |= engine_id != chosen_engine(self._store, pair)
            self._store.set_setting(SETTING_KEYS[pair], engine_id)
        super().accept()
        if changed:
            self.translation_engines_changed.emit()
