"""Agent asks to do something: Allow once / Allow in this chat / Deny. Waits in the feed until answered."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .theme import Theme

_RESULT = {"once": "Allowed once", "chat": "Allowed in this chat", "deny": "Denied"}


class PermissionCard(QFrame):
    decided = Signal(str, str)  # request_id, decision

    def __init__(self, request_id: str, tool: str, summary: str, theme: Theme):
        super().__init__()
        self.setObjectName("PermissionCard")
        self.request_id = request_id
        self.title = QLabel(f"Permission: {tool}")
        self.title.setObjectName("PermissionTitle")
        self.summary = QLabel(summary)
        self.summary.setObjectName("ToolLine")
        self.summary.setWordWrap(True)
        self.result = QLabel()
        self.result.setObjectName("PermissionResult")
        self.result.hide()
        row = QHBoxLayout()
        row.addStretch(1)
        self._buttons = []
        for text, name, icon, decision in (("Allow once", "AllowOnceButton", "allow", "once"),
                                           ("Allow in this chat", "AllowChatButton", "allow", "chat"),
                                           ("Deny", "DenyButton", "deny", "deny")):
            b = QPushButton(text)
            b.setObjectName(name)
            b.setIcon(theme.icon(icon))
            b.clicked.connect(lambda _=False, d=decision: self._decide(d))
            row.addWidget(b)
            self._buttons.append(b)
        lay = QVBoxLayout(self)
        lay.addWidget(self.title)
        lay.addWidget(self.summary)
        lay.addLayout(row)
        lay.addWidget(self.result)

    def lock(self, decision: str) -> None:
        for b in self._buttons:
            b.setEnabled(False)
        self.result.setText(_RESULT.get(decision, decision))
        self.result.show()

    def _decide(self, decision: str) -> None:
        if not self._buttons[0].isEnabled():
            return
        self.lock(decision)
        self.decided.emit(self.request_id, decision)
