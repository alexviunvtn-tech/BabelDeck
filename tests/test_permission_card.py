import pytest
from PySide6.QtWidgets import QPushButton

from agent_panel.ui.permission_card import PermissionCard
from agent_panel.ui.theme import load_theme


def card(qtbot):
    c = PermissionCard("req-1", "Bash", "git status", load_theme("default"))
    qtbot.addWidget(c)
    return c


@pytest.mark.parametrize("button, decision", [("AllowOnceButton", "once"), ("AllowChatButton", "chat"),
                                              ("DenyButton", "deny")])
def test_each_button_emits_decision(qtbot, button, decision):
    c = card(qtbot)
    assert "Bash" in c.title.text() and "git status" in c.summary.text()
    with qtbot.waitSignal(c.decided, timeout=1000) as sig:
        c.findChild(QPushButton, button).click()
    assert sig.args == ["req-1", decision]


def test_card_locks_after_decision(qtbot):
    c = card(qtbot)
    got = []
    c.decided.connect(lambda *a: got.append(a))
    c.findChild(QPushButton, "DenyButton").click()
    assert all(not b.isEnabled() for b in c.findChildren(QPushButton))
    assert "Denied" in c.result.text()
    c.findChild(QPushButton, "AllowOnceButton").click()  # disabled: no second decision
    assert got == [("req-1", "deny")]


def test_lock_from_outside(qtbot):
    c = card(qtbot)
    c.lock("deny")  # e.g. the turn was stopped while the card waited
    assert all(not b.isEnabled() for b in c.findChildren(QPushButton))
