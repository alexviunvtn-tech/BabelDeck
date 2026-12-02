"""Model and Effort lists for one agent: thread header, New thread dialog, Settings → Agents."""
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QComboBox

from agent_panel.agents.models import CLAUDE_MODELS, EFFORTS, AgyModel, Choice, agy_efforts
from agent_panel.store import Agent

DEFAULT = "Default"  # item data None: nothing is passed to the agent
RESTART_HINT = "Changing restarts Antigravity on your next message."
EMPTY_HINT = "agy models returned nothing: try Refresh Antigravity models in Settings"


def _index(combo: QComboBox, value: str | None) -> int:
    return next((i for i in range(combo.count()) if combo.itemData(i) == value), 0)


class ChoicePicker(QObject):
    changed = Signal(object)  # Choice; only when Master changes a list, not on fill()

    def __init__(self, model_name: str = "ModelCombo", effort_name: str = "EffortCombo", restart_hint: bool = False,
                 parent: QObject | None = None):
        super().__init__(parent)
        self.model_combo, self.effort_combo = QComboBox(), QComboBox()
        self.model_combo.setObjectName(model_name)
        self.effort_combo.setObjectName(effort_name)
        self._restart_hint = restart_hint
        self._agent: Agent = "claude"
        self._agy: list[AgyModel] = []
        self.model_combo.currentIndexChanged.connect(self._model_changed)
        self.effort_combo.currentIndexChanged.connect(lambda _i: self.changed.emit(self.choice()))

    def fill(self, agent: Agent, choice: Choice, agy_models: list[AgyModel]) -> None:
        self._agent, self._agy = agent, agy_models
        for c in (self.model_combo, self.effort_combo):
            c.blockSignals(True)
            c.clear()
            c.addItem(DEFAULT, None)
        if agent == "claude":
            for m in CLAUDE_MODELS:
                self.model_combo.addItem(m, m)
        else:
            for m in agy_models:
                self.model_combo.addItem(m.label, m.slug)
        if choice.model and _index(self.model_combo, choice.model) == 0:
            self.model_combo.addItem(choice.model, choice.model)  # a full Claude name, or agy did not answer now
        self.model_combo.setCurrentIndex(_index(self.model_combo, choice.model))
        for e in EFFORTS:
            self.effort_combo.addItem(e, e)
        self.effort_combo.setCurrentIndex(_index(self.effort_combo, choice.effort))
        self._update_efforts()
        hints = [EMPTY_HINT] if agent == "agy" and not agy_models else []
        hints += [RESTART_HINT] if agent == "agy" and self._restart_hint else []
        for c in (self.model_combo, self.effort_combo):
            c.setToolTip("\n".join(hints))
            c.blockSignals(False)

    def choice(self) -> Choice:
        return Choice(self.model_combo.currentData(), self.effort_combo.currentData())

    def _update_efforts(self) -> None:
        """agy: only the efforts the chosen model has; a model it did not list keeps them all."""
        allowed = agy_efforts(self.model_combo.currentData(), self._agy) if self._agent == "agy" else EFFORTS
        for i in range(1, self.effort_combo.count()):
            self.effort_combo.model().item(i).setEnabled(self.effort_combo.itemData(i) in allowed)
        if self.effort_combo.currentData() not in (None, *allowed):
            self.effort_combo.setCurrentIndex(0)

    def _model_changed(self, _i: int) -> None:
        self.effort_combo.blockSignals(True)  # one `changed` for the pair, not two
        self._update_efforts()
        self.effort_combo.blockSignals(False)
        self.changed.emit(self.choice())
