from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QPushButton

from agent_panel.store import Store
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui.activity_view import ActivityView, local_time
from agent_panel.ui.theme import load_theme
from agent_panel.workspace import ActivityItem, Workspace
from conftest import FakeTranslator


@pytest.fixture
def env(qtbot, tmp_path, monkeypatch):
    store = Store(tmp_path / "p.db")
    worker = TranslationWorker(FakeTranslator())
    worker.start()
    ws = Workspace(store, worker, load_theme("default"))
    a = store.add_chat(store.add_project("game", Path(".")).id, 'General')
    b = store.add_chat(store.add_project("tools", Path(".")).id, 'General')
    ta = store.add_thread(a.id, "колесо", "claude")
    tb = store.add_thread(b.id, "скрипт", "agy")
    items = []
    monkeypatch.setattr(ws, "activity", lambda: list(items))
    view = ActivityView(store, ws, load_theme("default"))
    qtbot.addWidget(view)
    yield view, ws, items, (a, b), (ta, tb)
    ws.shutdown()
    worker.shutdown()


def rows(view):
    return view.findChildren(QPushButton, "ActivityRow")


def test_empty_state(env):
    view, *_ = env
    empty = view.findChild(QLabel, "ActivityEmpty")
    assert empty.text() == "Nothing needs you right now." and not empty.isHidden()
    assert rows(view) == []


def test_rows_grouped(env):
    view, ws, items, (a, b), (ta, tb) = env
    items += [ActivityItem("review", a.project_id, a.id, ta.id, "почини колесо", "2026-11-30 10:00:00"),
              ActivityItem("permission", b.project_id, b.id, tb.id, "скрипт", "2026-11-30 10:05:00")]
    ws.activity_changed.emit()
    groups = [l.text() for l in view.findChildren(QLabel, "ActivityGroup")]
    assert groups == ["Needs permission", "Needs review"]
    texts = [r.text() for r in rows(view)]
    assert texts[0] == f"tools / General  ·  #{tb.id} скрипт  ·  {local_time('2026-11-30 10:05:00')}"
    assert texts[1].startswith(f"game / General  ·  #{ta.id} почини колесо")
    assert view.findChild(QLabel, "ActivityEmpty").isHidden()


def test_click_requests_thread(env, qtbot):
    view, ws, items, (a, b), (ta, tb) = env
    items.append(ActivityItem("review", a.project_id, a.id, ta.id, "x", "2026-11-30 10:00:00"))
    ws.activity_changed.emit()
    with qtbot.waitSignal(view.thread_requested, timeout=1000) as sig:
        rows(view)[0].click()
    assert sig.args == [ta.id]


def test_updates_on_activity_changed(env):
    view, ws, items, (a, b), (ta, tb) = env
    items.append(ActivityItem("review", a.project_id, a.id, ta.id, "x", "2026-11-30 10:00:00"))
    ws.activity_changed.emit()
    assert len(rows(view)) == 1 and view.count() == 1
    items.clear()
    ws.activity_changed.emit()
    assert rows(view) == [] and view.count() == 0


def test_local_time():
    from datetime import datetime, timezone
    want = datetime(2026, 11, 30, 10, 5, tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    assert local_time("2026-11-30 10:05:00") == want
    assert local_time("garbage") == "garbage"
