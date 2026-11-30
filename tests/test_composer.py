import pytest
from PySide6.QtWidgets import QPushButton

from agent_panel.store import Store
from agent_panel.ui.composer import Composer
from agent_panel.ui.theme import load_theme


@pytest.fixture
def make(qtbot, tmp_path):
    def make(preview=True):
        store = Store(tmp_path / "p.db")
        store.set_setting("preview", "1" if preview else "0")
        c = Composer(store, load_theme("default"))
        qtbot.addWidget(c)
        sent, asked = [], []
        c.send_requested.connect(lambda en, ru: sent.append((en, ru)))
        c.translate_requested.connect(asked.append)
        return c, store, sent, asked

    return make


def test_preview_on_shows_english_and_waits(make):
    c, _, sent, asked = make(preview=True)
    c.edit.setPlainText("почини колесо")
    c.send_button.click()
    assert asked == ["почини колесо"] and c.mode == "translating" and c.edit.isReadOnly()
    c.set_translation("fix the wheel")
    assert c.mode == "review_en" and c.edit.toPlainText() == "fix the wheel" and sent == []
    c.edit.setPlainText("fix the wheel now")
    c.send_button.click()
    assert sent == [("fix the wheel now", "почини колесо")]
    assert c.mode == "edit_ru" and c.edit.toPlainText() == "" and not c.edit.isReadOnly()


def test_preview_off_sends_immediately(make):
    c, _, sent, asked = make(preview=False)
    c.edit.setPlainText("почини")
    c.send_button.click()
    c.set_translation("fix")
    assert asked == ["почини"] and sent == [("fix", "почини")] and c.mode == "edit_ru"


def test_english_input_skips_translation(make):
    c, _, sent, asked = make()
    c.edit.setPlainText("fix the bug in a.py")
    c.send_button.click()
    assert asked == [] and sent == [("fix the bug in a.py", "fix the bug in a.py")]


def test_send_as_is_bypasses_translation(make):
    c, _, sent, asked = make()
    c.edit.setPlainText("почини")
    c.findChild(QPushButton, "SendAsIsButton").click()
    assert asked == [] and sent == [("почини", "почини")]


def test_empty_text_not_sent(make):
    c, _, sent, asked = make()
    c.edit.setPlainText("   ")
    c.send_button.click()
    assert sent == [] and asked == []


def test_translation_failure_offers_original(make):
    c, _, sent, _ = make()
    c.edit.setPlainText("открой `a.py`")
    c.send_button.click()
    c.translation_failed("placeholders lost")
    assert c.failure_bar.isVisibleTo(c) and c.mode == "edit_ru"
    assert "Translation lost protected text. Send original?" in c.failure_label.text()
    c.send_original_button.click()
    assert sent == [("открой `a.py`", "открой `a.py`")] and not c.failure_bar.isVisibleTo(c)


def test_translation_failure_edit_keeps_text(make):
    c, _, sent, _ = make()
    c.edit.setPlainText("открой `a.py`")
    c.send_button.click()
    c.translation_failed("x")
    c.edit_button.click()
    assert sent == [] and c.edit.toPlainText() == "открой `a.py`" and not c.edit.isReadOnly()
    assert not c.failure_bar.isVisibleTo(c)


def test_preview_toggle_saved(make):
    c, store, _, _ = make(preview=True)
    assert c.preview_button.isChecked()
    c.preview_button.click()
    assert store.get_setting("preview", "1") == "0"


def test_stop_enabled_only_when_busy(qtbot, make):
    c, _, _, _ = make()
    assert not c.stop_button.isEnabled()
    c.set_busy(True)
    with qtbot.waitSignal(c.stop_requested, timeout=1000):
        c.stop_button.click()
    c.set_busy(False)
    assert not c.stop_button.isEnabled()


def test_failure_other_than_placeholders_says_so(make):
    c, _, _, _ = make()
    c.edit.setPlainText("почини")
    c.send_button.click()
    c.translation_failed("model file missing or changed: E:/Slack/models/manifest.json")
    assert "Translation failed" in c.failure_label.text() and "manifest.json" in c.failure_label.text()
    assert "protected text" not in c.failure_label.text()
