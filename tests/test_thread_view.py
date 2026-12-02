from pathlib import Path

from PySide6.QtWidgets import QLabel, QPushButton

from agent_panel.store import Message
from agent_panel.ui.chat_view import ThreadView
from agent_panel.ui.theme import load_theme


def msg(id, role, ru=None, en=None, tin=None, tout=None, model=None, effort=None):
    return Message(id, 1, role, ru, en, tin, tout, "2026-11-30 12:00:00", model, effort)


def view(qtbot):
    v = ThreadView(load_theme("default"))
    qtbot.addWidget(v)
    return v


def test_show_original_toggles(qtbot):
    v = view(qtbot)
    v.append(msg(1, "agent", ru="Я нашёл причину", en="I found the cause"))
    bubble = v.bubble(1)
    original = bubble.findChild(QLabel, "OriginalText")
    assert not original.isVisibleTo(bubble)
    bubble.findChild(QPushButton, "ShowOriginalButton").click()
    assert original.isVisibleTo(bubble) and "I found the cause" in original.text()
    bubble.findChild(QPushButton, "ShowOriginalButton").click()
    assert not original.isVisibleTo(bubble)


def test_roles_get_object_names(qtbot):
    v = view(qtbot)
    v.show_messages([msg(1, "user", ru="почини", en="fix"), msg(2, "agent", ru="готово", en="done"),
                     msg(3, "tool", en="Bash: git status"), msg(4, "notice", en="Stopped."),
                     msg(5, "error", en="agy exited with code 3")])
    assert [v.bubble(i).objectName() for i in range(1, 6)] == ["UserBubble", "AgentBubble", "ToolLine", "NoticeLine",
                                                               "ErrorLine"]


def test_agent_text_waits_for_translation_then_updates(qtbot):
    v = view(qtbot)
    v.append(msg(1, "agent", en="I fixed it."))
    assert "I fixed it." in v.bubble(1).findChild(QLabel, "MessageText").text()
    v.update_message(msg(1, "agent", ru="Я исправил.", en="I fixed it.", tin=1100, tout=200))
    assert "Я исправил." in v.bubble(1).findChild(QLabel, "MessageText").text()
    assert v.bubble(1).findChild(QLabel, "TokenLabel").text() == "1.3k tokens"


def test_no_token_label_without_tokens(qtbot):
    v = view(qtbot)
    v.append(msg(1, "agent", ru="а", en="a"))
    assert not v.bubble(1).findChild(QLabel, "TokenLabel").isVisibleTo(v.bubble(1))


def test_show_messages_replaces_feed(qtbot):
    v = view(qtbot)
    v.append(msg(1, "user", ru="а", en="a"))
    v.show_messages([msg(2, "user", ru="б", en="b")])
    assert v.message_ids() == [2]


def test_extra_widget_goes_into_feed(qtbot):
    v = view(qtbot)
    extra = QLabel("card")
    v.append_widget(extra)
    assert extra.parent() is not None and extra.isVisibleTo(v)


def fill(v, n):
    for i in range(1, n + 1):
        v.append(msg(i, "agent", ru="строка\n" * 5, en="line"))


def test_feed_follows_new_messages_at_bottom(qtbot):
    v = view(qtbot)
    v.resize(400, 300)
    v.show()
    fill(v, 15)
    bar = v._scroll.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 0, timeout=3000)  # the layout settles later under load
    qtbot.waitUntil(lambda: bar.value() == bar.maximum(), timeout=3000)


def test_feed_stays_put_when_reading_history(qtbot):
    v = view(qtbot)
    v.resize(400, 300)
    v.show()
    fill(v, 15)
    bar = v._scroll.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 0 and bar.value() == bar.maximum(), timeout=3000)
    bar.setValue(0)  # Master scrolled up to read
    v.append(msg(99, "agent", ru="новое\n" * 5, en="new"))
    v.update_message(msg(3, "agent", ru="перевод\n" * 8, en="line"))
    qtbot.wait(50)
    assert bar.value() == 0


def token_text(v, m):
    v.append(m)
    label = v.bubble(m.id).findChild(QLabel, "TokenLabel")
    return label.text() if label.isVisibleTo(v.bubble(m.id)) else None


def test_token_label_with_choice(qtbot):
    v = view(qtbot)
    assert token_text(v, msg(1, "agent", en="hi", tin=1000, tout=200, model="opus", effort="high")) == \
        "1.2k tokens · opus · high"
    assert token_text(v, msg(2, "agent", en="hi", model="opus", effort="high")) == "opus · high"


def test_token_label_hides_default(qtbot):
    v = view(qtbot)
    assert token_text(v, msg(1, "agent", en="hi", tin=10, tout=5, effort="low")) == "15 tokens · low"
    assert token_text(v, msg(2, "agent", en="hi", tin=10, tout=5)) == "15 tokens"
    assert token_text(v, msg(3, "agent", en="hi")) is None


def test_chips_rendered_in_thread(qtbot, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QWidget

    from agent_panel.store import Attachment
    from agent_panel.ui import composer
    img = tmp_path / ".babeldeck" / "attachments" / "x.png"
    img.parent.mkdir(parents=True)
    QImage(400, 200, QImage.Format_RGB32).save(str(img))
    files = {1: [Attachment(1, 1, ".babeldeck/attachments/x.png", "x.png", "image", 1, None),
                 Attachment(2, 1, "Source/Car.as", "Car.as", "file", 1, None)]}
    v = ThreadView(load_theme("default"), tmp_path, lambda mid: files.get(mid, []))
    qtbot.addWidget(v)
    v.append(msg(1, "user", ru="смотри", en="look"))
    v.append(msg(2, "agent", ru="вижу", en="I see"))
    chips = v.bubble(1).findChildren(QWidget, "AttachmentChip")
    assert [c.property("kind") for c in chips] == ["image", "file"]
    assert v.bubble(2).findChildren(QWidget, "AttachmentChip") == []
    thumb = chips[0].findChild(QLabel, "AttachmentThumb").pixmap()
    assert (thumb.width(), thumb.height()) == (160, 80)
    opened = []
    monkeypatch.setattr(composer.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    qtbot.mouseClick(chips[0], Qt.LeftButton)
    qtbot.mouseClick(chips[1], Qt.LeftButton)
    # the image opens; a .as file could be anything: its folder opens instead, it is never run
    assert [Path(p) for p in opened] == [img, tmp_path / "Source"]


def test_chip_click_never_runs_a_file(qtbot, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    from agent_panel.store import Attachment
    from agent_panel.ui import composer
    names = ["fix.py", "run.bat", "setup.exe", "a.lnk", "x.vbs", "notes.md", "spec.pdf", "log.TXT"]
    files = {1: [Attachment(i, 1, f"in/{n}", n, "file", 1, None) for i, n in enumerate(names)]}
    v = ThreadView(load_theme("default"), tmp_path, lambda mid: files.get(mid, []))
    qtbot.addWidget(v)
    v.append(msg(1, "user", ru="смотри", en="look"))
    opened = []
    monkeypatch.setattr(composer.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    for chip in v.bubble(1).findChildren(QWidget, "AttachmentChip"):
        qtbot.mouseClick(chip, Qt.LeftButton)
    folder = tmp_path / "in"
    assert [Path(p) for p in opened] == [folder] * 5 + [folder / "notes.md", folder / "spec.pdf", folder / "log.TXT"]


# ------------------------------------------------------------ imported history

def imp(id, role, ru=None, en=None):
    return Message(id, 1, role, ru, en, None, None, "2026-11-20 10:00:00", imported=True)


def test_imported_marker_and_translate_button(qtbot):
    asked = []
    v = ThreadView(load_theme("default"), translate=asked.append)
    qtbot.addWidget(v)
    v.show_messages([msg(1, "user", ru="живое", en="live"), imp(2, "notice", en="Some lines of this session could not be read."),
                     imp(3, "user", ru="почини подвеску"), imp(4, "agent", en="Fixed."), imp(5, "tool", en="Read a.py"),
                     imp(6, "agent", ru="готово", en="done")])
    [label] = v.findChildren(QLabel, "ImportedLabel")
    assert label.text() == "imported"
    widgets = [v._layout.itemAt(i).widget() for i in range(v._layout.count() - 1)]
    assert widgets.index(label) == widgets.index(v.bubble(2)) - 1  # above the first imported message
    button = lambda mid: v.bubble(mid).findChild(QPushButton, "TranslateButton")  # noqa: E731
    assert button(1) is None and button(6).isHidden()
    assert not button(3).isHidden() and not button(4).isHidden()
    button(4).click()
    assert asked == [4] and button(4).text() == "Translating…" and not button(4).isEnabled()
    v.update_message(imp(4, "agent", ru="Исправлено.", en="Fixed."))
    assert button(4).isHidden()
    assert v.bubble(4).text.text() == "Исправлено." and not v.bubble(4).toggle.isHidden()
    v.update_message(imp(3, "user", ru="почини подвеску"))  # failed: the button is back
    assert button(3).isEnabled() and button(3).text() == "Translate"
    v.show_messages([imp(7, "agent", en="x")])  # a reload keeps one marker
    assert len(v.findChildren(QLabel, "ImportedLabel")) == 1
