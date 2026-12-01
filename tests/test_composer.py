import pytest
from PySide6.QtCore import Qt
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
        c.send_requested.connect(lambda en, ru, files: sent.append((en, ru)))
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


# ---------------------------------------------------------------- attachments: drop and paste

from pathlib import Path

from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QLabel, QWidget


@pytest.fixture
def drop(qtbot, tmp_path):
    root, outside = tmp_path / "game", tmp_path / "Downloads"
    root.mkdir()
    outside.mkdir()
    store = Store(tmp_path / "p.db")
    store.set_setting("preview", "0")
    c = Composer(store, load_theme("default"), project_root=lambda: root)
    qtbot.addWidget(c)
    sent = []
    c.send_requested.connect(lambda en, ru, files: sent.append((en, ru, files)))
    return c, root, outside, sent


def urls(*paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    return mime


def chips(c):
    return c.findChildren(QWidget, "AttachmentChip")


def test_drop_files_adds_chips(drop):
    c, root, outside, _ = drop
    (outside / "wheel.png").write_bytes(b"png")
    (root / "Car.as").write_text("x")
    mime = urls(outside / "wheel.png", root / "Car.as")
    assert c.edit.canInsertFromMimeData(mime)
    c.edit.insertFromMimeData(mime)  # what a drop on the text field and Ctrl+V both do
    assert [f[0] for f in c.files()] == [c.files()[0][0], "Car.as"]
    assert c.files()[0][0].startswith(".babeldeck/attachments/") and c.files()[0][2] == "image"
    assert [ch.findChild(QLabel, "AttachmentName").text() for ch in chips(c)] == ["wheel.png", "Car.as"]
    assert [ch.property("kind") for ch in chips(c)] == ["image", "file"]
    assert c.edit.toPlainText() == ""  # no file URLs pasted as text
    assert not c.findChild(QWidget, "AttachmentBar").isHidden()


def test_drop_folder_shows_hint(drop):
    c, root, outside, _ = drop
    (outside / "a.txt").write_text("a")
    c.edit.insertFromMimeData(urls(outside, outside / "a.txt"))
    assert c.hint_label.text() == "Folders can't be attached: drop the files."
    assert not c.hint_label.isHidden()
    assert [f[1] for f in c.files()] == ["a.txt"]  # the rest is attached


def test_remove_chip_keeps_file_on_disk(drop):
    c, root, outside, _ = drop
    (outside / "a.txt").write_text("a")
    c.edit.insertFromMimeData(urls(outside / "a.txt"))
    [(rel, _name, _kind)] = c.files()
    [chip] = chips(c)
    chip.findChild(QWidget, "RemoveAttachmentButton").click()
    assert c.files() == [] and chips(c) == []
    assert (root / rel).read_text() == "a"


def test_paste_image_creates_png_chip(drop):
    c, root, outside, _ = drop
    image = QImage(8, 8, QImage.Format_RGB32)
    image.fill(QColor(200, 10, 10))
    mime = QMimeData()
    mime.setImageData(image)
    c.edit.insertFromMimeData(mime)
    [(rel, name, kind)] = c.files()
    assert rel.endswith("_clipboard.png") and (name, kind) == ("clipboard.png", "image")
    assert QImage(str(root / rel)).width() == 8


def test_office_paste_with_text_and_image_stays_text(drop):
    c, root, *_ = drop
    image = QImage(8, 8, QImage.Format_RGB32)
    image.fill(QColor(1, 2, 3))
    mime = QMimeData()
    mime.setText("A1\tB1")
    mime.setImageData(image)
    c.edit.insertFromMimeData(mime)
    assert c.edit.toPlainText() == "A1\tB1" and c.files() == []
    assert not (root / ".babeldeck").exists()


def test_plain_text_paste_still_works(drop):
    c, *_ = drop
    mime = QMimeData()
    mime.setText("просто текст")
    c.edit.insertFromMimeData(mime)
    assert c.edit.toPlainText() == "просто текст" and c.files() == []


def test_send_with_only_files(drop):
    c, root, outside, sent = drop
    (outside / "a.txt").write_text("a")
    c.send_button.click()
    assert sent == []  # nothing to send
    c.edit.insertFromMimeData(urls(outside / "a.txt"))
    files = c.files()
    c.send_button.click()
    assert sent == [("(see attached files)", "(see attached files)", files)]
    assert c.files() == [] and chips(c) == []
    c.edit.insertFromMimeData(urls(outside / "a.txt"))
    files = c.files()
    c.edit.setPlainText("@claude")
    c.send_button.click()
    assert sent[-1] == ("@claude (see attached files)", "@claude (see attached files)", files)


def test_no_project_root_no_attachments(make):
    c, *_ = make()
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(Path(__file__)))])
    assert not c.edit.canInsertFromMimeData(mime) or c.files() == []


# ---------------------------------------------------------------- slash commands

from agent_panel.ui.composer import COMMANDS_HINT  # noqa: E402

CMDS = [("review", "Review a PR"), ("compact", "")]


def _type(c, text):
    c.edit.setPlainText(text)
    cursor = c.edit.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    c.edit.setTextCursor(cursor)


def _with_commands(qtbot, tmp_path, commands):
    c = Composer(Store(tmp_path / "c.db"), load_theme("default"), commands=commands)
    qtbot.addWidget(c)
    return c


def test_completer_shows_commands_after_slash(qtbot, tmp_path):
    c = _with_commands(qtbot, tmp_path, lambda agent: CMDS if agent in (None, "claude") else None)
    _type(c, "/re")
    assert c.completion_prefix() == "/re"
    assert c.completion_items() == ["/review — Review a PR", "/compact"]
    c.insert_completion("/review — Review a PR")
    assert c.edit.toPlainText() == "/review "
    _type(c, "почини /re")  # not the start of the message
    assert c.completion_prefix() == ""
    _type(c, "@claude /co")
    assert c.completion_prefix() == "/co"
    _type(c, "@agy /co")
    assert c.completion_prefix() == ""


def test_no_commands_callback_no_slash_completion(qtbot, tmp_path):
    c = _with_commands(qtbot, tmp_path, None)
    _type(c, "/re")
    assert c.completion_prefix() == ""


def test_empty_cache_hint(qtbot, tmp_path):
    c = _with_commands(qtbot, tmp_path, lambda agent: [])
    _type(c, "/")
    assert c.completion_items() == [COMMANDS_HINT]
    c._update_completer()  # typing does this; setPlainText left the cursor at the start
    model = c.completer.model()
    assert model.rowCount() == 1 and not (model.flags(model.index(0, 0)) & Qt.ItemIsEnabled)
