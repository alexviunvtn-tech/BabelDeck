from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

from agent_panel.store import Store
from agent_panel.ui.search_view import SearchView
from agent_panel.ui.theme import load_theme


@pytest.fixture
def env(qtbot, tmp_path):
    store = Store(tmp_path / "p.db")
    ch = store.add_chat(store.add_project("game", Path(".")).id, 'General')
    chat = store.add_thread(ch.id, "колесо", "claude")
    view = SearchView(store, load_theme("default"))
    qtbot.addWidget(view)
    return view, store, ch, chat


def results(view):
    return view.findChildren(QWidget, "SearchResult")


def test_results_rendered(env):
    view, store, ch, chat = env
    store.add_message(chat.id, "agent", text_ru="Колесо <b>готово</b>", text_en="Wheel done")
    view.run("колесо")
    [r] = results(view)
    text = r.findChild(QLabel, "SearchSnippet").text()
    assert "<b>Колесо</b>" in text and "&lt;b&gt;готово&lt;/b&gt;" in text  # match highlighted, the rest escaped
    assert f"game / General  ·  #{chat.id} колесо" in r.findChild(QLabel, "SearchPlace").text()
    assert view.findChild(QLabel, "SearchEmpty").isHidden()


def test_click_message_opens_thread(env, qtbot):
    view, store, ch, chat = env
    store.add_message(chat.id, "user", text_ru="почини колесо")
    view.run("почини")
    with qtbot.waitSignal(view.thread_requested, timeout=1000) as sig:
        qtbot.mouseClick(results(view)[0], Qt.LeftButton)
    assert sig.args == [chat.id]


def test_click_brief_opens_project(env, qtbot):
    view, store, ch, chat = env
    store.set_project_brief(ch.project_id, "Цели: гонки")
    view.run("гонки")
    [r] = results(view)
    with qtbot.waitSignal(view.project_requested, timeout=1000) as sig:
        qtbot.mouseClick(r, Qt.LeftButton)
    assert sig.args == [ch.project_id]


def test_click_note_or_chat_brief_opens_its_chat(env, qtbot):
    view, store, ch, chat = env
    phase = store.add_chat(ch.project_id, "Phase 1")
    store.add_feed(phase.id, "note", text_ru="заметка про гонки")
    store.set_chat_brief(phase.id, "гонки в фазе 1")
    store.add_task(phase.id, "гонки: задача")
    view.run("гонки")
    assert len(results(view)) == 3
    for r in results(view):
        with qtbot.waitSignal(view.chat_requested, timeout=1000) as sig:
            qtbot.mouseClick(r, Qt.LeftButton)
        assert sig.args == [phase.id]


def test_no_results_message(env):
    view, *_ = env
    view.run("ничего")
    empty = view.findChild(QLabel, "SearchEmpty")
    assert not empty.isHidden() and empty.text() == "No results for “ничего”"
    assert results(view) == []


def test_new_search_replaces_results(env):
    view, store, ch, chat = env
    store.add_message(chat.id, "user", text_ru="альфа")
    store.add_message(chat.id, "user", text_ru="бета")
    view.run("альфа")
    view.run("бета")
    assert len(results(view)) == 1
