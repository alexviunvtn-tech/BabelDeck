from datetime import datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLabel, QLineEdit, QProgressBar, QPushButton, QTreeWidget

from agent_panel.importers import FoundSession, ImportedMessage
from agent_panel.store import Store
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.import_dialog import ImportDialog
from agent_panel.ui.theme import load_theme
from agent_panel.workspace import Workspace
from conftest import FakeTranslator

NOW = datetime(2026, 12, 1, 12, 0)


def found(sid, folder, title, minutes_ago=60, count=3, open_now=False):
    return FoundSession("claude", sid, Path(folder), title, NOW - timedelta(minutes=minutes_ago), count, open_now)


SESSIONS = [
    found("c1", "E:/Game", "Fix wheel", 10),
    found("c2", "e:/game", "Design doc talk", 30),
    found("a1", "E:/Game", "Shaders", 50, open_now=True),
    found("c3", "E:/NewTool", "Start the tool", 20),
]


@pytest.fixture
def env(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    worker = TranslationWorker(FakeTranslator())
    worker.start()
    ws = Workspace(store, worker, load_theme("default"))
    read = []

    def reader(session, limit=2000):
        read.append(session.session_id)
        if session.session_id == "bad":
            raise OSError("cannot read")
        return [ImportedMessage("user", f"привет {session.session_id}", "2026-11-20T10:00:00Z"),
                ImportedMessage("agent", "Hello.", "2026-11-20T10:01:00Z")], None

    ws.read_session = reader
    game = store.add_project("Game", Path("E:/Game"))
    general = store.add_chat(game.id, "General")
    roadmap = store.add_chat(game.id, "Roadmap")
    scans = []

    def make(sessions=SESSIONS, project_id=None):
        def finder(now):
            scans.append(now)
            return list(sessions)
        d = ImportDialog(store, ws, load_theme("default"), project_id=project_id, finder=finder, now=lambda: NOW)
        qtbot.addWidget(d)
        qtbot.waitUntil(lambda: d.status.text() != "Scanning…", timeout=3000)
        return d

    yield store, ws, make, game, general, roadmap, read, scans
    worker.shutdown()


def tree(d):
    return d.findChild(QTreeWidget, "ImportTree")


def folders(d):
    t = tree(d)
    return [t.topLevelItem(i) for i in range(t.topLevelItemCount())]


def session_row(d, sid):
    for f in folders(d):
        for i in range(f.childCount()):
            if d.session_of(f.child(i)).session_id == sid:
                return f.child(i)
    raise KeyError(sid)


def chat_combo(d, sid) -> QComboBox:
    return tree(d).itemWidget(session_row(d, sid), 2)


def check(d, sid, on=True):
    session_row(d, sid).setCheckState(0, Qt.Checked if on else Qt.Unchecked)


def test_tree_groups_by_folder_and_marks_existing_project(env, qtbot):
    store, ws, make, game, general, roadmap, read, scans = env
    d = make()
    game_row, new_row = folders(d)  # newest session first
    assert game_row.text(1) == "→ project Game (exists)" and game_row.childCount() == 3  # E:/Game and e:/game
    assert new_row.text(1) == "→ new project" and new_row.childCount() == 1
    name = tree(d).itemWidget(new_row, 2)
    assert isinstance(name, QLineEdit) and name.text() == "NewTool"
    assert tree(d).itemWidget(game_row, 2) is None
    assert "Fix wheel" in session_row(d, "c1").text(0) and session_row(d, "c1").text(1) == "3 msgs"
    assert [chat_combo(d, "c1").itemText(i) for i in range(chat_combo(d, "c1").count())] == [
        "General", "Roadmap", "Imported", "New chat…"]
    assert chat_combo(d, "c1").currentText() == "Imported"
    assert [chat_combo(d, "c3").itemText(i) for i in range(chat_combo(d, "c3").count())] == ["Imported", "New chat…"]
    d.findChild(QPushButton, "ImportRescan").click()
    qtbot.waitUntil(lambda: len(scans) == 2 and d.status.text() != "Scanning…", timeout=3000)
    assert folders(d)[0].childCount() == 3 and read == []  # scanning reads no history


def test_already_imported_disabled(env):
    store, ws, make, game, general, *_ = env
    store.add_imported_thread(general.id, "old", "claude", "c2", [], None)
    d = make()
    row = session_row(d, "c2")
    assert not (row.flags() & Qt.ItemIsEnabled)
    assert tree(d).itemWidget(row, 3).text() == "already in BabelDeck"
    folders(d)[0].setCheckState(0, Qt.Checked)  # the whole folder: the imported one stays out
    assert row.checkState(0) == Qt.Unchecked
    assert [i.session.session_id for i in d.plan()] == ["c1", "a1"]


def test_per_row_chat_and_into_chat_bulk(env):
    store, ws, make, game, general, roadmap, *_ = env
    d = make()
    for sid in ("c1", "c2", "c3"):
        check(d, sid)
    combo = chat_combo(d, "c2")
    combo.setCurrentIndex(combo.findText("General"))
    combo.activated.emit(combo.currentIndex())  # Master picked it by hand
    into = d.findChild(QComboBox, "ImportIntoChat")
    assert into.currentText() == "Imported"
    into.setCurrentIndex(into.findText("Roadmap"))
    assert chat_combo(d, "c1").currentText() == "Roadmap"
    assert chat_combo(d, "c2").currentText() == "General"  # touched by hand: left alone
    assert chat_combo(d, "a1").currentText() == "Imported"  # not checked: left alone
    assert chat_combo(d, "c3").currentText() == "Roadmap"  # new project: a new chat by that name
    plan = {i.session.session_id: i for i in d.plan()}
    assert (plan["c1"].chat, plan["c2"].chat, plan["c3"].chat) == (roadmap.id, general.id, "Roadmap")
    assert plan["c3"].project_name == "NewTool"


def test_new_chat_name_creates_chat(env, monkeypatch, qtbot):
    store, ws, make, game, *_ = env
    d = make()
    check(d, "c1")
    monkeypatch.setattr(d, "ask_chat_name", lambda: "Phase 1")
    combo = chat_combo(d, "c1")
    combo.setCurrentIndex(combo.findText("New chat…"))
    combo.activated.emit(combo.currentIndex())
    assert combo.currentText() == "Phase 1"
    [item] = d.plan()
    assert item.chat == "Phase 1"
    d.findChild(QPushButton, "ImportButton").click()
    qtbot.waitUntil(lambda: any(c.title == "Phase 1" for c in store.chats(game.id)), timeout=3000)
    phase = next(c for c in store.chats(game.id) if c.title == "Phase 1")
    qtbot.waitUntil(lambda: len(store.threads(phase.id)) == 1, timeout=3000)


def test_import_creates_project_chat_threads_with_history(env, qtbot):
    store, ws, make, game, general, roadmap, read, _ = env
    d = make()
    for sid in ("c1", "c2", "c3"):
        check(d, sid)
    name = tree(d).itemWidget(folders(d)[1], 2)
    name.setText("Tool")
    finished = []
    ws.import_finished.connect(lambda n, problems: finished.append((n, problems)))
    d.findChild(QPushButton, "ImportButton").click()
    qtbot.waitUntil(lambda: bool(finished), timeout=3000)
    assert finished == [(3, [])]
    imported = [c for c in store.chats(game.id) if c.title == "Imported"]
    assert len(imported) == 1  # c1 and c2 share one new chat
    assert sorted(t.agent_session_id for t in store.threads(imported[0].id)) == ["c1", "c2"]
    tool = store.project_by_path(Path("E:/NewTool"))
    assert tool.name == "Tool" and [c.title for c in store.chats(tool.id)] == ["Imported"]
    [t] = store.threads(store.chats(tool.id)[0].id)
    assert (t.title, t.agent, t.agent_session_id) == ("Start the tool", "claude", "c3")
    user, agent = store.messages(t.id)
    assert (user.text_ru, agent.text_en, user.imported) == ("привет c3", "Hello.", True)
    assert len(store.projects()) == 2  # e:/game went into Game, no second project
    assert sorted(ws.last_imported) == sorted(t.id for c in (imported[0], store.chats(tool.id)[0])
                                              for t in store.threads(c.id))


def test_may_be_open_warning_shown(env):
    store, ws, make, *_ = env
    d = make()
    note = tree(d).itemWidget(session_row(d, "a1"), 3)
    assert note.objectName() == "ImportMayBeOpen" and note.text() == "may be open now"
    assert "Close it in Claude Code before you write here." in note.toolTip()
    warning = d.findChild(QLabel, "ImportWarning")
    assert warning.isHidden()
    check(d, "a1")
    assert not warning.isHidden() and warning.text() == (
        "Some sessions may be open now. Close it in Claude Code before you write here.")
    check(d, "a1", False)
    assert warning.isHidden()


def test_project_menu_limits_to_its_folder(env):
    store, ws, make, game, *_ = env
    d = make(project_id=game.id)
    [row] = folders(d)
    assert row.childCount() == 3 and row.text(1) == "→ project Game (exists)"


def test_import_runs_in_background_and_reports(env, qtbot):
    store, ws, make, game, general, *_ = env
    sessions = SESSIONS + [found("bad", "E:/Game", "Broken", 5)]
    d = make(sessions)
    check(d, "c1")
    check(d, "bad")
    progress = []
    ws.import_progress.connect(lambda done, total: progress.append((done, total)))
    button = d.findChild(QPushButton, "ImportButton")
    button.click()
    assert not button.isEnabled()  # the click returns at once; the work goes on in the background
    qtbot.waitUntil(lambda: d.status.text().startswith("Imported"), timeout=3000)
    assert progress[-1] == (2, 2) and d.findChild(QProgressBar, "ImportProgress").value() == 2
    assert d.status.text() == "Imported 1 of 2. Broken: cannot read"  # the dialog stays to show the problem
    assert [t.agent_session_id for t in store.threads(store.chats(game.id)[-1].id)] == ["c1"]


def test_workspace_import_skips_duplicates(env, qtbot):
    store, ws, make, game, general, *_ = env
    from agent_panel.workspace import ImportItem
    s = SESSIONS[0]
    done = []
    ws.import_finished.connect(lambda n, problems: done.append((n, problems)))
    ws.import_sessions([ImportItem(s, "Game", general.id), ImportItem(s, "Game", general.id)])
    qtbot.waitUntil(lambda: bool(done), timeout=3000)
    assert done == [(1, ["Fix wheel: already in BabelDeck"])]
    assert len(store.threads(general.id)) == 1


def _rows_text(d):
    return sorted(d.tree.topLevelItem(i).child(j).text(0)
                  for i in range(d.tree.topLevelItemCount()) for j in range(d.tree.topLevelItem(i).childCount()))


def test_scan_saved_and_reused(env):
    store, ws, make, game, general, roadmap, read, scans = env
    first = make()
    assert len(scans) == 1
    again = make()
    assert len(scans) == 1  # opened from the saved scan, no new scan
    assert again.status.text().startswith("Last scan") and "Rescan to update" in again.status.text()
    assert _rows_text(again) == _rows_text(first)


def test_rescan_refreshes_saved_scan(env, qtbot):
    store, ws, make, game, general, roadmap, read, scans = env
    make()
    d = make(sessions=SESSIONS[:1])
    assert len(_rows_text(d)) == len(SESSIONS)  # still the saved scan
    d.scan()
    qtbot.waitUntil(lambda: len(scans) == 2 and d.status.text() != "Scanning…", timeout=3000)
    assert len(_rows_text(d)) == 1
    assert len(_rows_text(make())) == 1 and len(scans) == 2  # the new scan is the saved one now


def test_broken_saved_scan_scans_again(env):
    store, ws, make, game, general, roadmap, read, scans = env
    store.set_setting("import_scan", "{broken")
    make()
    assert len(scans) == 1


def test_columns_fit_longest_value_on_screen(env):
    make = env[2]
    d = make([found("c1", "E:/Game", "x" * 120), found("c3", "E:/NewTool", "Start the tool")])
    d.show()
    expanded = d.tree.columnWidth(0)
    d.collapse_button.click()
    assert d.tree.columnWidth(0) < expanded  # the folded long title no longer counts
    name = d.tree.itemWidget(d.tree.topLevelItem(1), 2)
    before = d.tree.columnWidth(2)
    name.setText("A much longer name for the new project")
    assert d.tree.columnWidth(2) > before
    assert d.tree.columnWidth(2) >= name.fontMetrics().horizontalAdvance(name.text())


def test_collapse_all_fits_columns_once(env, monkeypatch):
    calls = []
    fit = ImportDialog._fit_columns
    monkeypatch.setattr(ImportDialog, "_fit_columns", lambda self, *a: (calls.append(1), fit(self)))
    d = env[2]()
    calls.clear()
    d.collapse_button.click()
    d.collapse_button.click()
    assert len(calls) == 2  # once per click, not once per folder (that froze the dialog)


def test_collapse_all_toggles(env):
    store, ws, make, game, general, roadmap, read, scans = env
    d = make()
    folders = [d.tree.topLevelItem(i) for i in range(d.tree.topLevelItemCount())]
    assert folders and all(f.isExpanded() for f in folders)
    d.collapse_button.click()
    assert not any(f.isExpanded() for f in folders) and d.collapse_button.text() == "Expand all"
    d.collapse_button.click()
    assert all(f.isExpanded() for f in folders) and d.collapse_button.text() == "Collapse all"
