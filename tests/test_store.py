import sqlite3
from pathlib import Path

from agent_panel.store import Store


def test_channel_chat_message_roundtrip(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = s.add_channel("game", Path("E:/Game"))
    chat = s.add_chat(ch.id, "chat 1", "claude")
    m = s.add_message(chat.id, "user", text_ru="привет", text_en="hi")
    s.update_message(m.id, tokens_in=10, tokens_out=20)

    s2 = Store(tmp_path / "p.db")  # reopen: data is on disk
    assert [c.name for c in s2.channels()] == ["game"]
    assert [c.title for c in s2.chats(ch.id)] == ["chat 1"]
    [got] = s2.messages(chat.id)
    assert (got.role, got.text_ru, got.text_en, got.tokens_in, got.tokens_out) == ("user", "привет", "hi", 10, 20)
    assert got.created_at


def test_messages_keep_order(tmp_path):
    s = Store(tmp_path / "p.db")
    chat = s.add_chat(s.add_channel("g", Path("E:/G")).id, "c", "agy")
    for i in range(5):
        s.add_message(chat.id, "agent", text_en=str(i))
    assert [m.text_en for m in s.messages(chat.id)] == ["0", "1", "2", "3", "4"]


def test_session_id_persisted(tmp_path):
    s = Store(tmp_path / "p.db")
    chat = s.add_chat(s.add_channel("g", Path("E:/G")).id, "c", "claude")
    assert chat.agent_session_id is None
    s.set_session_id(chat.id, "abc-123")
    assert Store(tmp_path / "p.db").chat(chat.id).agent_session_id == "abc-123"


def test_settings_default_and_set(tmp_path):
    s = Store(tmp_path / "p.db")
    assert s.get_setting("preview", "1") == "1"
    s.set_setting("preview", "0")
    s.set_setting("preview", "0")  # second write replaces, no duplicate error
    assert Store(tmp_path / "p.db").get_setting("preview", "1") == "0"


def test_cyrillic_and_spaces_in_path(tmp_path):
    s = Store(tmp_path / "p.db")
    p = Path(r"E:\Проекты\My Game")
    s.add_channel("рус", p)
    assert Store(tmp_path / "p.db").channels()[0].path == p


def test_read_one_message(tmp_path):
    s = Store(tmp_path / "p.db")
    chat = s.add_chat(s.add_channel("g", Path("E:/G")).id, "c", "claude")
    m = s.add_message(chat.id, "agent", text_en="hi")
    s.update_message(m.id, text_ru="привет")
    assert s.message(m.id).text_ru == "привет"


def _make_v1(db: Path) -> None:
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE channels (id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL, agent TEXT NOT NULL);
        CREATE TABLE chats (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, title TEXT NOT NULL,
                            agent_session_id TEXT);
        CREATE TABLE messages (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, role TEXT NOT NULL, text_ru TEXT,
                               text_en TEXT, tokens_in INTEGER, tokens_out INTEGER,
                               created_at TEXT NOT NULL DEFAULT (datetime('now')));
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO channels VALUES (1, 'old', 'E:/Old', 'claude');
        INSERT INTO chats VALUES (1, 1, 'chat 1', 'sid');
        INSERT INTO messages (chat_id, role, text_en) VALUES (1, 'user', 'hi');
        INSERT INTO settings VALUES ('theme', 'neon');
        PRAGMA user_version = 1;
    """)
    con.commit()
    con.close()


def test_migration_from_v1_drops_channels_keeps_settings(tmp_path):
    db = tmp_path / "panel.db"
    _make_v1(db)
    s = Store(db)
    assert s.channels() == []
    assert s.get_setting("theme", "default") == "neon"
    assert (tmp_path / "panel.db.v1.bak").exists()
    assert s._db.execute("PRAGMA user_version").fetchone()[0] == 3
    ch = s.add_channel("new", Path("E:/New"))  # v2 tables work after migration
    assert s.add_chat(ch.id, "t", "agy").agent == "agy"
    bak = sqlite3.connect(tmp_path / "panel.db.v1.bak")
    assert bak.execute("SELECT name FROM channels").fetchall() == [("old",)]  # the backup keeps the old data
    bak.close()


def test_fresh_db_is_v3(tmp_path):
    s = Store(tmp_path / "p.db")
    assert s._db.execute("PRAGMA user_version").fetchone()[0] == 3
    assert not (tmp_path / "p.db.v1.bak").exists()


def test_agent_lives_on_chat(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = s.add_channel("g", Path("E:/G"))
    a = s.add_chat(ch.id, "a", "claude")
    b = s.add_chat(ch.id, "b", "agy")
    assert (s.chat(a.id).agent, s.chat(b.id).agent) == ("claude", "agy")
    assert s.chat(a.id).channel_id == ch.id and s.channel(ch.id).name == "g"


def test_archived_hidden_by_default(tmp_path):
    s = Store(tmp_path / "p.db")
    a = s.add_channel("a", Path("E:/A"))
    b = s.add_channel("b", Path("E:/B"))
    s.set_channel_archived(b.id, True)
    assert [c.name for c in s.channels()] == ["a"]
    assert [c.name for c in s.channels(include_archived=True)] == ["a", "b"]
    assert s.channel(b.id).archived is True
    t1 = s.add_chat(a.id, "t1", "claude")
    s.add_chat(a.id, "t2", "claude")
    s.set_chat_archived(t1.id, True)
    assert [c.title for c in s.chats(a.id)] == ["t2"]
    assert [c.title for c in s.chats(a.id, include_archived=True)] == ["t1", "t2"]
    s.set_channel_archived(b.id, False)
    assert len(s.channels()) == 2


def test_rename_channel_and_chat(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = s.add_channel("a", Path("E:/A"))
    t = s.add_chat(ch.id, "t", "claude")
    s.rename_channel(ch.id, "b")
    s.rename_chat(t.id, "u")
    assert (s.channel(ch.id).name, s.chat(t.id).title) == ("b", "u")


def test_delete_channel_removes_its_chats_and_messages(tmp_path):
    s = Store(tmp_path / "p.db")
    a = s.add_channel("a", Path("E:/A"))
    b = s.add_channel("b", Path("E:/B"))
    ta = s.add_chat(a.id, "ta", "claude")
    tb = s.add_chat(b.id, "tb", "agy")
    s.add_message(ta.id, "user", text_en="x")
    s.add_message(tb.id, "user", text_en="y")
    s.delete_channel(a.id)
    assert [c.name for c in s.channels(include_archived=True)] == ["b"]
    assert s.chats(a.id, include_archived=True) == []
    assert s.messages(ta.id) == []
    assert [m.text_en for m in s.messages(tb.id)] == ["y"]


def test_delete_chat_removes_messages(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = s.add_channel("a", Path("E:/A"))
    t1, t2 = s.add_chat(ch.id, "1", "claude"), s.add_chat(ch.id, "2", "claude")
    s.add_message(t1.id, "user", text_en="x")
    s.delete_chat(t1.id)
    assert [c.id for c in s.chats(ch.id, include_archived=True)] == [t2.id]
    assert s.messages(t1.id) == []


def test_reply_count(tmp_path):
    s = Store(tmp_path / "p.db")
    t = s.add_chat(s.add_channel("a", Path("E:/A")).id, "t", "claude")
    for role in ("user", "agent", "tool", "agent", "notice"):
        s.add_message(t.id, role, text_en="x")
    assert s.reply_count(t.id) == 2


# ------------------------------------------------------------ A2: tasks, feed, brief, bookmarks

import pytest


def _ch(s, name="a"):
    return s.add_channel(name, Path(f"E:/{name}"))


def test_task_lifecycle_fields(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = _ch(s)
    t = s.add_task(ch.id, "fix wheel")
    assert (t.status, t.agent, t.chat_id, t.note) == ("todo", None, None, None)
    s._q("UPDATE tasks SET updated_at = '2000-01-01 00:00:00' WHERE id = ?", (t.id,))
    s.update_task(t.id, status="needs_review", note="boom")
    got = s.task(t.id)
    assert (got.status, got.note) == ("needs_review", "boom")
    assert got.updated_at > "2000-01-01 00:00:00"


def test_task_for_chat(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = _ch(s)
    chat = s.add_chat(ch.id, "t", "claude")
    assert s.task_for_chat(chat.id) is None
    t = s.add_task(ch.id, "x", agent="claude", chat_id=chat.id, status="working")
    assert s.task_for_chat(chat.id).id == t.id


def test_tasks_filter_by_status_across_channels(tmp_path):
    s = Store(tmp_path / "p.db")
    a, b, arch = _ch(s, "a"), _ch(s, "b"), _ch(s, "c")
    s.add_task(a.id, "1", status="needs_review")
    s.add_task(b.id, "2", status="needs_review")
    s.add_task(b.id, "3", status="done")
    s.add_task(arch.id, "4", status="needs_review")
    s.set_channel_archived(arch.id, True)
    assert [t.title for t in s.tasks(status="needs_review")] == ["1", "2"]
    assert [t.title for t in s.tasks(b.id)] == ["2", "3"]
    assert [t.title for t in s.tasks(b.id, "done")] == ["3"]


def test_update_task_rejects_unknown_field(tmp_path):
    s = Store(tmp_path / "p.db")
    t = s.add_task(_ch(s).id, "x")
    with pytest.raises(ValueError):
        s.update_task(t.id, channel_id=5)
    s.delete_task(t.id)
    assert s.tasks() == []


def test_feed_order_and_update(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = _ch(s)
    chat = s.add_chat(ch.id, "t", "claude")
    n = s.add_feed(ch.id, "note", text_ru="заметка")
    o = s.add_feed(ch.id, "order", chat_id=chat.id, text_ru="почини", text_en="fix")
    s.update_feed(o.id, text_ru="почини!")
    with pytest.raises(ValueError):
        s.update_feed(o.id, kind="note")
    items = s.feed(ch.id)
    assert [(i.id, i.kind, i.chat_id, i.text_ru) for i in items] == [(n.id, "note", None, "заметка"),
                                                                     (o.id, "order", chat.id, "почини!")]
    assert items[0].created_at


def test_brief_translation_is_stale_after_edit(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = _ch(s)
    s.set_brief(ch.id, "цели")
    s.set_brief_en(ch.id, "goals", "цели")
    c = s.channel(ch.id)
    assert (c.brief_ru, c.brief_en, c.brief_en_of) == ("цели", "goals", "цели")
    s.set_brief(ch.id, "новые цели")
    c = s.channel(ch.id)
    assert c.brief_en == "goals" and c.brief_en_of != c.brief_ru


def test_delete_chat_removes_task_and_feed(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = _ch(s)
    t1, t2 = s.add_chat(ch.id, "1", "claude"), s.add_chat(ch.id, "2", "agy")
    s.add_task(ch.id, "a", "claude", t1.id)
    s.add_task(ch.id, "b", "agy", t2.id)
    s.add_feed(ch.id, "order", chat_id=t1.id)
    s.add_feed(ch.id, "note")
    s.delete_chat(t1.id)
    assert [t.title for t in s.tasks()] == ["b"]
    assert [f.kind for f in s.feed(ch.id)] == ["note"]


def test_delete_channel_removes_tasks_feed_bookmarks(tmp_path):
    s = Store(tmp_path / "p.db")
    a, b = _ch(s, "a"), _ch(s, "b")
    for ch in (a, b):
        s.add_task(ch.id, "t")
        s.add_feed(ch.id, "note")
        s.add_bookmark(ch.id, "docs", "E:/docs")
    s.delete_channel(a.id)
    assert [t.channel_id for t in s.tasks()] == [b.id]
    assert s.feed(a.id) == [] and s.bookmarks(a.id) == []
    assert len(s.feed(b.id)) == 1 and len(s.bookmarks(b.id)) == 1


def test_bookmarks_crud(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = _ch(s)
    b1 = s.add_bookmark(ch.id, "repo", "https://example.com")
    b2 = s.add_bookmark(ch.id, "folder", "E:/Game")
    assert [(b.title, b.target) for b in s.bookmarks(ch.id)] == [("repo", "https://example.com"), ("folder", "E:/Game")]
    s.delete_bookmark(b1.id)
    assert [b.id for b in s.bookmarks(ch.id)] == [b2.id]


# ------------------------------------------------------------ A3: search


def test_search_cyrillic_case_insensitive(tmp_path):
    s = Store(tmp_path / "p.db")
    t = s.add_chat(_ch(s).id, "t", "claude")
    m = s.add_message(t.id, "user", text_ru="почини колесо", text_en="fix the wheel")
    [hit] = s.search("Колесо")
    assert (hit.kind, hit.chat_id, hit.item_id) == ("message", t.id, m.id)


def test_search_special_chars_literal(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = _ch(s)
    s.add_feed(ch.id, "note", text_ru="прогресс 1000")
    pct = s.add_feed(ch.id, "note", text_ru="готово на 100%")
    s.add_task(ch.id, "rename snakeXcase")
    snake = s.add_task(ch.id, "rename snake_case")
    assert [(h.kind, h.item_id) for h in s.search("100%")] == [("feed", pct.id)]
    assert [(h.kind, h.item_id) for h in s.search("snake_case")] == [("task", snake.id)]


def test_search_both_languages(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = _ch(s)
    t = s.add_chat(ch.id, "t", "claude")
    s.add_message(t.id, "agent", text_ru="готово", text_en="Wheel fixed")
    s.set_brief(ch.id, "Цели: колесо")
    assert [h.kind for h in s.search("wheel")] == ["message"]
    [brief] = s.search("цели")
    assert (brief.kind, brief.channel_id, brief.chat_id) == ("brief", ch.id, None)


def test_search_skips_archived_channels(tmp_path):
    s = Store(tmp_path / "p.db")
    a, b = _ch(s, "a"), _ch(s, "b")
    for ch in (a, b):
        s.add_message(s.add_chat(ch.id, "t", "claude").id, "user", text_ru="колесо")
    s.set_channel_archived(b.id, True)
    assert [h.channel_id for h in s.search("колесо")] == [a.id]


def test_search_newest_first_and_limit(tmp_path):
    s = Store(tmp_path / "p.db")
    t = s.add_chat(_ch(s).id, "t", "claude")
    ids = [s.add_message(t.id, "user", text_ru=f"колесо {i}").id for i in range(3)]
    assert [h.item_id for h in s.search("колесо")] == ids[::-1]
    assert len(s.search("колесо", limit=2)) == 2


def test_snippet_contains_match(tmp_path):
    s = Store(tmp_path / "p.db")
    t = s.add_chat(_ch(s).id, "t", "claude")
    s.add_message(t.id, "agent", text_en="a" * 500 + " NEEDLE " + "b" * 500)
    [hit] = s.search("needle")
    assert "NEEDLE" in hit.snippet and len(hit.snippet) <= 120


def test_migration_v1_goes_to_v3(tmp_path):
    db = tmp_path / "panel.db"
    _make_v1(db)
    s = Store(db)
    assert s._db.execute("PRAGMA user_version").fetchone()[0] == 3
    chat = s.add_chat(s.add_channel("n", Path("E:/N")).id, "t", "claude", model="opus", effort="high")
    assert (chat.model, chat.effort) == ("opus", "high")
    assert not (tmp_path / "panel.db.v2.bak").exists()
    assert Store(db).chat(chat.id).model == "opus"  # reopening a v3 base changes nothing


def _make_v2(db: Path) -> None:
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE channels (id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL,
                               archived INTEGER NOT NULL DEFAULT 0, brief_ru TEXT NOT NULL DEFAULT '',
                               brief_en TEXT, brief_en_of TEXT);
        CREATE TABLE chats (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, title TEXT NOT NULL,
                            agent TEXT NOT NULL, agent_session_id TEXT, archived INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE messages (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, role TEXT NOT NULL, text_ru TEXT,
                               text_en TEXT, tokens_in INTEGER, tokens_out INTEGER,
                               created_at TEXT NOT NULL DEFAULT (datetime('now')));
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO channels (id, name, path) VALUES (1, 'game', 'E:/Game');
        INSERT INTO chats (id, channel_id, title, agent, agent_session_id) VALUES (1, 1, 'chat 1', 'agy', 'sid');
        INSERT INTO messages (chat_id, role, text_ru, text_en, tokens_in) VALUES (1, 'agent', 'привет', 'hi', 5);
        INSERT INTO settings VALUES ('theme', 'neon');
        PRAGMA user_version = 2;
    """)
    con.commit()
    con.close()


def test_migration_v2_to_v3_keeps_data(tmp_path):
    db = tmp_path / "panel.db"
    _make_v2(db)
    s = Store(db)
    assert s._db.execute("PRAGMA user_version").fetchone()[0] == 3
    assert (tmp_path / "panel.db.v2.bak").exists()
    [ch] = s.channels()
    assert ch.name == "game"
    [chat] = s.chats(ch.id)
    assert (chat.title, chat.agent, chat.agent_session_id, chat.model, chat.effort) == ("chat 1", "agy", "sid",
                                                                                        None, None)
    [m] = s.messages(chat.id)
    assert (m.text_ru, m.text_en, m.tokens_in, m.model, m.effort) == ("привет", "hi", 5, None, None)
    assert s.get_setting("theme", "default") == "neon"
    bak = sqlite3.connect(tmp_path / "panel.db.v2.bak")
    assert bak.execute("PRAGMA user_version").fetchone()[0] == 2  # the copy is taken before the change
    bak.close()


def test_chat_choice_roundtrip(tmp_path):
    s = Store(tmp_path / "p.db")
    chat = s.add_chat(s.add_channel("g", Path("E:/G")).id, "c", "claude")
    assert (chat.model, chat.effort) == (None, None)
    s.set_chat_choice(chat.id, "sonnet", "low")
    assert (Store(tmp_path / "p.db").chat(chat.id).model, s.chat(chat.id).effort) == ("sonnet", "low")
    s.set_chat_choice(chat.id, None, None)
    assert (s.chat(chat.id).model, s.chat(chat.id).effort) == (None, None)


def test_message_remembers_choice(tmp_path):
    s = Store(tmp_path / "p.db")
    chat = s.add_chat(s.add_channel("g", Path("E:/G")).id, "c", "claude")
    a = s.add_message(chat.id, "agent", text_en="hi", model="opus", effort="high")
    b = s.add_message(chat.id, "agent", text_en="hey")
    s.update_message(b.id, model="sonnet", effort=None)
    got = {m.id: (m.model, m.effort) for m in s.messages(chat.id)}
    assert got == {a.id: ("opus", "high"), b.id: ("sonnet", None)}
