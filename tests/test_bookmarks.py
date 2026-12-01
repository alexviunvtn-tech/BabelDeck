from pathlib import Path

import pytest
from PySide6.QtWidgets import QPushButton

from agent_panel.store import Store
from agent_panel.ui import bookmarks as bm
from agent_panel.ui.bookmarks import BookmarkDialog, BookmarksBar, open_target
from agent_panel.ui.theme import load_theme


@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(bm.QDesktopServices, "openUrl", lambda url: urls.append(url) or True)
    return urls


@pytest.fixture
def bar(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    ch = store.add_project("game", Path("."))
    b = BookmarksBar(ch.id, store, load_theme("default"))
    qtbot.addWidget(b)
    return b, store, ch


def buttons(b):
    return b.findChildren(QPushButton, "BookmarkButton")


def test_add_and_render_bookmark(bar, opened):
    b, store, ch = bar
    b.ask_bookmark = lambda: ("Repo", "https://example.com/repo")
    b.add_button.click()
    assert [(x.title, x.target) for x in store.bookmarks(ch.id)] == [("Repo", "https://example.com/repo")]
    [btn] = buttons(b)
    assert btn.text() == "Repo" and btn.toolTip() == "https://example.com/repo"
    btn.click()
    assert [u.toString() for u in opened] == ["https://example.com/repo"]


def test_add_rejects_other_schemes(bar, qtbot):
    b, store, ch = bar
    b.ask_bookmark = lambda: ("Evil", "javascript:alert(1)")
    with qtbot.waitSignal(b.hint, timeout=1000) as sig:
        b.add_button.click()
    assert sig.args == ["Only web links and files can be bookmarked."]
    assert store.bookmarks(ch.id) == []


def test_open_rejects_other_schemes(opened):
    for target in ("javascript:alert(1)", "ftp://host/file", "cmd:calc", "  ", "vbscript:x"):
        assert open_target(target) is False, target
    assert opened == []


def test_open_local_path_uses_file_url(opened, tmp_path):
    assert open_target(r"E:\Проекты\My Game") is True
    assert open_target(str(tmp_path)) is True
    assert open_target("file:///C:/docs/a.txt") is True
    assert open_target("http://localhost:8080") is True
    assert all(u.isLocalFile() for u in opened[:3])
    assert opened[0].toLocalFile() == "E:/Проекты/My Game"
    assert opened[3].toString() == "http://localhost:8080"


def test_remove_bookmark(bar):
    b, store, ch = bar
    keep = store.add_bookmark(ch.id, "keep", "E:/a")
    gone = store.add_bookmark(ch.id, "gone", "E:/b")
    b.reload()
    assert [x.text() for x in buttons(b)] == ["keep", "gone"]
    menu = b.menu_for(gone.id)
    next(a for a in menu.actions() if a.text() == "Remove").trigger()
    assert [x.id for x in store.bookmarks(ch.id)] == [keep.id]
    assert [x.text() for x in buttons(b)] == ["keep"]


def test_dialog_values_and_validation(qtbot):
    d = BookmarkDialog(load_theme("default"))
    qtbot.addWidget(d)
    assert not d.ok_button.isEnabled()
    d.title_edit.setText("Docs")
    d.target_edit.setText("ftp://x")
    assert not d.ok_button.isEnabled()
    d.target_edit.setText(r"E:\Docs")
    assert d.ok_button.isEnabled()
    assert d.values() == ("Docs", r"E:\Docs")
