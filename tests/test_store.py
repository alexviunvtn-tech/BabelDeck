import sqlite3
from pathlib import Path

import pytest

from agent_panel.store import Store


def _proj(s, name="a"):
    return s.add_project(name, Path(f"E:/{name}"))


def _chat(s, project=None, title="General"):
    return s.add_chat((project or _proj(s)).id, title)


def _thread(s, chat=None, title="t", agent="claude", **kw):
    return s.add_thread((chat or _chat(s)).id, title, agent, **kw)


def test_project_chat_thread_message_roundtrip(tmp_path):
    s = Store(tmp_path / "p.db")
    p = s.add_project("game", Path("E:/Game"))
    c = s.add_chat(p.id, "Design doc")
    t = s.add_thread(c.id, "thread 1", "claude")
    m = s.add_message(t.id, "user", text_ru="привет", text_en="hi")
    s.update_message(m.id, tokens_in=10, tokens_out=20)

    s2 = Store(tmp_path / "p.db")  # reopen: data is on disk
    assert [x.name for x in s2.projects()] == ["game"]
    assert [x.title for x in s2.chats(p.id)] == ["Design doc"]
    assert [x.title for x in s2.threads(c.id)] == ["thread 1"]
    [got] = s2.messages(t.id)
    assert (got.thread_id, got.role, got.text_ru, got.text_en, got.tokens_in, got.tokens_out) == (
        t.id, "user", "привет", "hi", 10, 20)
    assert got.created_at


def test_messages_keep_order(tmp_path):
    s = Store(tmp_path / "p.db")
    t = _thread(s, agent="agy")
    for i in range(5):
        s.add_message(t.id, "agent", text_en=str(i))
    assert [m.text_en for m in s.messages(t.id)] == ["0", "1", "2", "3", "4"]


def test_session_id_persisted(tmp_path):
    s = Store(tmp_path / "p.db")
    t = _thread(s)
    assert t.agent_session_id is None
    s.set_session_id(t.id, "abc-123")
    assert Store(tmp_path / "p.db").thread(t.id).agent_session_id == "abc-123"


def test_settings_default_and_set(tmp_path):
    s = Store(tmp_path / "p.db")
    assert s.get_setting("preview", "1") == "1"
    s.set_setting("preview", "0")
    s.set_setting("preview", "0")  # second write replaces, no duplicate error
    assert Store(tmp_path / "p.db").get_setting("preview", "1") == "0"


def test_cyrillic_and_spaces_in_path(tmp_path):
    s = Store(tmp_path / "p.db")
    p = Path(r"E:\Проекты\My Game")
    s.add_project("рус", p)
    assert Store(tmp_path / "p.db").projects()[0].path == p


def test_read_one_message(tmp_path):
    s = Store(tmp_path / "p.db")
    m = s.add_message(_thread(s).id, "agent", text_en="hi")
    s.update_message(m.id, text_ru="привет")
    assert s.message(m.id).text_ru == "привет"


def test_fresh_db_is_v5(tmp_path):
    s = Store(tmp_path / "p.db")
    assert s._db.execute("PRAGMA user_version").fetchone()[0] == 6
    assert not list(tmp_path.glob("*.bak"))


def test_agent_lives_on_thread(tmp_path):
    s = Store(tmp_path / "p.db")
    p = _proj(s, "g")
    c = s.add_chat(p.id, "General")
    a = s.add_thread(c.id, "a", "claude")
    b = s.add_thread(c.id, "b", "agy")
    assert (s.thread(a.id).agent, s.thread(b.id).agent) == ("claude", "agy")
    assert s.thread(a.id).chat_id == c.id and s.chat(c.id).project_id == p.id
    assert s.project_of_thread(a.id).name == "g" and s.project_of_chat(c.id).id == p.id


def test_archived_hidden_by_default(tmp_path):
    s = Store(tmp_path / "p.db")
    a, b = _proj(s, "a"), _proj(s, "b")
    s.set_project_archived(b.id, True)
    assert [x.name for x in s.projects()] == ["a"]
    assert [x.name for x in s.projects(include_archived=True)] == ["a", "b"]
    assert s.project(b.id).archived is True
    c = s.add_chat(a.id, "General")
    t1 = s.add_thread(c.id, "t1", "claude")
    s.add_thread(c.id, "t2", "claude")
    s.set_thread_archived(t1.id, True)
    assert [x.title for x in s.threads(c.id)] == ["t2"]
    assert [x.title for x in s.threads(c.id, include_archived=True)] == ["t1", "t2"]
    s.set_project_archived(b.id, False)
    assert len(s.projects()) == 2


def test_rename_project_chat_thread(tmp_path):
    s = Store(tmp_path / "p.db")
    p = _proj(s)
    c = s.add_chat(p.id, "c")
    t = s.add_thread(c.id, "t", "claude")
    s.rename_project(p.id, "b")
    s.rename_chat(c.id, "d")
    s.rename_thread(t.id, "u")
    assert (s.project(p.id).name, s.chat(c.id).title, s.thread(t.id).title) == ("b", "d", "u")


def test_delete_thread_removes_messages_task_feed(tmp_path):
    s = Store(tmp_path / "p.db")
    c = _chat(s)
    t1, t2 = s.add_thread(c.id, "1", "claude"), s.add_thread(c.id, "2", "agy")
    s.add_message(t1.id, "user", text_en="x")
    s.add_task(c.id, "a", "claude", t1.id)
    s.add_task(c.id, "b", "agy", t2.id)
    s.add_feed(c.id, "order", thread_id=t1.id)
    s.add_feed(c.id, "note")
    s.delete_thread(t1.id)
    assert [x.id for x in s.threads(c.id, include_archived=True)] == [t2.id]
    assert s.messages(t1.id) == []
    assert [t.title for t in s.tasks()] == ["b"]
    assert [f.kind for f in s.feed(c.id)] == ["note"]


def test_reply_count(tmp_path):
    s = Store(tmp_path / "p.db")
    t = _thread(s)
    for role in ("user", "agent", "tool", "agent", "notice"):
        s.add_message(t.id, role, text_en="x")
    assert s.reply_count(t.id) == 2


def test_thread_choice_roundtrip(tmp_path):
    s = Store(tmp_path / "p.db")
    t = _thread(s)
    assert (t.model, t.effort) == (None, None)
    s.set_thread_choice(t.id, "sonnet", "low")
    assert (Store(tmp_path / "p.db").thread(t.id).model, s.thread(t.id).effort) == ("sonnet", "low")
    s.set_thread_choice(t.id, None, None)
    assert (s.thread(t.id).model, s.thread(t.id).effort) == (None, None)
    assert _thread(s, model="opus", effort="high").model == "opus"


def test_message_remembers_choice(tmp_path):
    s = Store(tmp_path / "p.db")
    t = _thread(s)
    a = s.add_message(t.id, "agent", text_en="hi", model="opus", effort="high")
    b = s.add_message(t.id, "agent", text_en="hey")
    s.update_message(b.id, model="sonnet", effort=None)
    got = {m.id: (m.model, m.effort) for m in s.messages(t.id)}
    assert got == {a.id: ("opus", "high"), b.id: ("sonnet", None)}


# ------------------------------------------------------------ tasks, feed, briefs, bookmarks


def test_task_lifecycle_fields(tmp_path):
    s = Store(tmp_path / "p.db")
    t = s.add_task(_chat(s).id, "fix wheel")
    assert (t.status, t.agent, t.thread_id, t.note) == ("todo", None, None, None)
    s._q("UPDATE tasks SET updated_at = '2000-01-01 00:00:00' WHERE id = ?", (t.id,))
    s.update_task(t.id, status="needs_review", note="boom")
    got = s.task(t.id)
    assert (got.status, got.note) == ("needs_review", "boom")
    assert got.updated_at > "2000-01-01 00:00:00"


def test_task_for_thread(tmp_path):
    s = Store(tmp_path / "p.db")
    c = _chat(s)
    th = s.add_thread(c.id, "t", "claude")
    assert s.task_for_thread(th.id) is None
    t = s.add_task(c.id, "x", agent="claude", thread_id=th.id, status="working")
    assert s.task_for_thread(th.id).id == t.id


def test_tasks_filter_by_status_across_projects(tmp_path):
    s = Store(tmp_path / "p.db")
    a, b, arch = _chat(s, _proj(s, "a")), _chat(s, _proj(s, "b")), _chat(s, _proj(s, "c"))
    s.add_task(a.id, "1", status="needs_review")
    s.add_task(b.id, "2", status="needs_review")
    s.add_task(b.id, "3", status="done")
    s.add_task(arch.id, "4", status="needs_review")
    s.set_project_archived(arch.project_id, True)
    assert [t.title for t in s.tasks(status="needs_review")] == ["1", "2"]
    assert [t.title for t in s.tasks(chat_id=b.id)] == ["2", "3"]
    assert [t.title for t in s.tasks(chat_id=b.id, status="done")] == ["3"]


def test_tasks_by_chat_and_project(tmp_path):
    s = Store(tmp_path / "p.db")
    p, other = _proj(s, "p"), _proj(s, "o")
    c1, c2, c3 = s.add_chat(p.id, "Roadmap"), s.add_chat(p.id, "Phase 1"), s.add_chat(other.id, "General")
    s.add_task(c1.id, "r")
    s.add_task(c2.id, "f")
    s.add_task(c3.id, "x")
    assert [t.title for t in s.tasks(chat_id=c2.id)] == ["f"]
    assert [t.title for t in s.tasks(project_id=p.id)] == ["r", "f"]
    assert [t.chat_id for t in s.tasks(project_id=p.id)] == [c1.id, c2.id]


def test_update_task_rejects_unknown_field(tmp_path):
    s = Store(tmp_path / "p.db")
    t = s.add_task(_chat(s).id, "x")
    with pytest.raises(ValueError):
        s.update_task(t.id, chat_id=5)
    s.delete_task(t.id)
    assert s.tasks() == []


def test_feed_order_and_update(tmp_path):
    s = Store(tmp_path / "p.db")
    c = _chat(s)
    th = s.add_thread(c.id, "t", "claude")
    n = s.add_feed(c.id, "note", text_ru="заметка")
    o = s.add_feed(c.id, "order", thread_id=th.id, text_ru="почини", text_en="fix")
    s.update_feed(o.id, text_ru="почини!")
    with pytest.raises(ValueError):
        s.update_feed(o.id, kind="note")
    items = s.feed(c.id)
    assert [(i.id, i.chat_id, i.kind, i.thread_id, i.text_ru) for i in items] == [
        (n.id, c.id, "note", None, "заметка"), (o.id, c.id, "order", th.id, "почини!")]
    assert items[0].created_at


def test_project_brief_stale_after_edit(tmp_path):
    s = Store(tmp_path / "p.db")
    p = _proj(s)
    s.set_project_brief(p.id, "цели")
    s.set_project_brief_en(p.id, "goals", "цели")
    x = s.project(p.id)
    assert (x.brief_ru, x.brief_en, x.brief_en_of) == ("цели", "goals", "цели")
    s.set_project_brief(p.id, "новые цели")
    x = s.project(p.id)
    assert x.brief_en == "goals" and x.brief_en_of != x.brief_ru


def test_chat_brief_stale_after_edit(tmp_path):
    s = Store(tmp_path / "p.db")
    c = _chat(s)
    assert (c.brief_ru, c.brief_en, c.brief_en_of) == ("", None, None)
    s.set_chat_brief(c.id, "фаза 1")
    s.set_chat_brief_en(c.id, "phase 1", "фаза 1")
    x = s.chat(c.id)
    assert (x.brief_ru, x.brief_en, x.brief_en_of) == ("фаза 1", "phase 1", "фаза 1")
    s.set_chat_brief(c.id, "фаза 2")
    x = s.chat(c.id)
    assert x.brief_en == "phase 1" and x.brief_en_of != x.brief_ru
    assert s.project(c.project_id).brief_ru == ""  # the project brief is separate


def test_chat_crud_and_archive(tmp_path):
    s = Store(tmp_path / "p.db")
    p = _proj(s)
    a, b = s.add_chat(p.id, "Design doc"), s.add_chat(p.id, "Roadmap")
    assert (a.project_id, a.title, a.archived) == (p.id, "Design doc", False)
    assert [c.title for c in s.chats(p.id)] == ["Design doc", "Roadmap"]
    s.rename_chat(b.id, "Roadmap v2")
    s.set_chat_archived(a.id, True)
    assert [c.title for c in s.chats(p.id)] == ["Roadmap v2"]
    assert [c.title for c in s.chats(p.id, include_archived=True)] == ["Design doc", "Roadmap v2"]
    assert s.chat(a.id).archived is True
    assert s.chat_exists(a.id) and not s.chat_exists(999)


def test_delete_chat_removes_its_threads_tasks_feed_only(tmp_path):
    s = Store(tmp_path / "p.db")
    p = _proj(s)
    a, b = s.add_chat(p.id, "a"), s.add_chat(p.id, "b")
    ta, tb = s.add_thread(a.id, "ta", "claude"), s.add_thread(b.id, "tb", "agy")
    ma = s.add_message(ta.id, "user", text_en="x")
    s.add_message(tb.id, "user", text_en="y")
    s.add_task(a.id, "task a", thread_id=ta.id)
    s.add_task(b.id, "task b", thread_id=tb.id)
    fa = s.add_feed(a.id, "note", text_ru="a")
    s.add_feed(b.id, "note", text_ru="b")
    s.add_attachment(p.id, "x.png", "x.png", "image", message_id=ma.id)
    s.add_attachment(p.id, "y.txt", "y.txt", "file", feed_id=fa.id)
    s.add_bookmark(p.id, "docs", "E:/docs")
    s.delete_chat(a.id)
    assert [c.title for c in s.chats(p.id, include_archived=True)] == ["b"]
    assert not s.thread_exists(ta.id) and s.messages(ta.id) == []
    assert [t.title for t in s.tasks()] == ["task b"]
    assert s.feed(a.id) == [] and [f.text_ru for f in s.feed(b.id)] == ["b"]
    assert s.attachments_for_message(ma.id) == [] and s.attachments_for_feed(fa.id) == []
    assert [m.text_en for m in s.messages(tb.id)] == ["y"]
    assert len(s.bookmarks(p.id)) == 1 and s.project_exists(p.id)


def test_delete_project_removes_chats(tmp_path):
    s = Store(tmp_path / "p.db")
    a, b = _proj(s, "a"), _proj(s, "b")
    for p in (a, b):
        c = s.add_chat(p.id, "General")
        t = s.add_thread(c.id, "t", "claude")
        m = s.add_message(t.id, "user", text_en=p.name)
        s.add_task(c.id, "t", thread_id=t.id)
        s.add_feed(c.id, "note")
        s.add_bookmark(p.id, "docs", "E:/docs")
        s.add_attachment(p.id, "f.txt", "f.txt", "file", message_id=m.id)
    [ca] = s.chats(a.id)
    [ta] = s.threads(ca.id)
    s.delete_project(a.id)
    assert [p.name for p in s.projects(include_archived=True)] == ["b"]
    assert s.chats(a.id, include_archived=True) == [] and not s.chat_exists(ca.id)
    assert s.messages(ta.id) == [] and s.bookmarks(a.id) == [] and not s.has_attachments(a.id)
    [cb] = s.chats(b.id)
    assert [t.chat_id for t in s.tasks()] == [cb.id]
    assert len(s.feed(cb.id)) == 1 and len(s.bookmarks(b.id)) == 1 and s.has_attachments(b.id)


def test_bookmarks_crud(tmp_path):
    s = Store(tmp_path / "p.db")
    p = _proj(s)
    b1 = s.add_bookmark(p.id, "repo", "https://example.com")
    b2 = s.add_bookmark(p.id, "folder", "E:/Game")
    assert [(b.project_id, b.title, b.target) for b in s.bookmarks(p.id)] == [
        (p.id, "repo", "https://example.com"), (p.id, "folder", "E:/Game")]
    s.delete_bookmark(b1.id)
    assert [b.id for b in s.bookmarks(p.id)] == [b2.id]


def test_attachments_link_to_message_and_feed(tmp_path):
    s = Store(tmp_path / "p.db")
    c = _chat(s)
    t = s.add_thread(c.id, "t", "claude")
    m = s.add_message(t.id, "user", text_en="look")
    f = s.add_feed(c.id, "note", text_ru="смотри")
    assert not s.has_attachments(c.project_id)
    a = s.add_attachment(c.project_id, ".babeldeck/attachments/20261201-110512_wheel.png", "wheel.png", "image",
                         message_id=m.id)
    b = s.add_attachment(c.project_id, "Source/Wheel.as", "Wheel.as", "file", feed_id=f.id)
    assert (a.project_id, a.path_rel, a.name, a.kind, a.message_id, a.feed_id) == (
        c.project_id, ".babeldeck/attachments/20261201-110512_wheel.png", "wheel.png", "image", m.id, None)
    assert s.attachments_for_message(m.id) == [a]
    assert s.attachments_for_feed(f.id) == [b]
    assert s.has_attachments(c.project_id)
    with pytest.raises(sqlite3.IntegrityError):
        s.add_attachment(c.project_id, "x", "x", "folder")


# ------------------------------------------------------------ search


def test_search_cyrillic_case_insensitive(tmp_path):
    s = Store(tmp_path / "p.db")
    t = _thread(s)
    m = s.add_message(t.id, "user", text_ru="почини колесо", text_en="fix the wheel")
    [hit] = s.search("Колесо")
    assert (hit.kind, hit.thread_id, hit.item_id) == ("message", t.id, m.id)


def test_search_special_chars_literal(tmp_path):
    s = Store(tmp_path / "p.db")
    c = _chat(s)
    s.add_feed(c.id, "note", text_ru="прогресс 1000")
    pct = s.add_feed(c.id, "note", text_ru="готово на 100%")
    s.add_task(c.id, "rename snakeXcase")
    snake = s.add_task(c.id, "rename snake_case")
    assert [(h.kind, h.item_id) for h in s.search("100%")] == [("feed", pct.id)]
    assert [(h.kind, h.item_id) for h in s.search("snake_case")] == [("task", snake.id)]


def test_search_both_languages(tmp_path):
    s = Store(tmp_path / "p.db")
    p = _proj(s)
    c = s.add_chat(p.id, "General")
    t = s.add_thread(c.id, "t", "claude")
    s.add_message(t.id, "agent", text_ru="готово", text_en="Wheel fixed")
    s.set_project_brief(p.id, "Цели: колесо")
    assert [h.kind for h in s.search("wheel")] == ["message"]
    [brief] = s.search("цели")
    assert (brief.kind, brief.project_id, brief.chat_id, brief.thread_id) == ("brief", p.id, None, None)


def test_search_finds_chat_brief_with_ids(tmp_path):
    s = Store(tmp_path / "p.db")
    p = _proj(s)
    c = s.add_chat(p.id, "Phase 1")
    t = s.add_thread(c.id, "t", "claude")
    m = s.add_message(t.id, "agent", text_en="gearbox done")
    f = s.add_feed(c.id, "order", thread_id=t.id, text_ru="коробка передач")
    s.set_chat_brief(c.id, "Фаза 1: коробка передач")
    hits = {h.kind: h for h in s.search("коробка")}
    assert (hits["brief"].project_id, hits["brief"].chat_id, hits["brief"].thread_id, hits["brief"].item_id) == (
        p.id, c.id, None, c.id)
    assert (hits["feed"].project_id, hits["feed"].chat_id, hits["feed"].thread_id, hits["feed"].item_id) == (
        p.id, c.id, t.id, f.id)
    [msg] = s.search("gearbox")
    assert (msg.project_id, msg.chat_id, msg.thread_id, msg.item_id) == (p.id, c.id, t.id, m.id)


def test_search_skips_archived_projects(tmp_path):
    s = Store(tmp_path / "p.db")
    a, b = _proj(s, "a"), _proj(s, "b")
    for p in (a, b):
        s.add_message(_thread(s, _chat(s, p)).id, "user", text_ru="колесо")
    s.set_project_archived(b.id, True)
    assert [h.project_id for h in s.search("колесо")] == [a.id]


def test_search_newest_first_and_limit(tmp_path):
    s = Store(tmp_path / "p.db")
    t = _thread(s)
    ids = [s.add_message(t.id, "user", text_ru=f"колесо {i}").id for i in range(3)]
    assert [h.item_id for h in s.search("колесо")] == ids[::-1]
    assert len(s.search("колесо", limit=2)) == 2


def test_snippet_contains_match(tmp_path):
    s = Store(tmp_path / "p.db")
    s.add_message(_thread(s).id, "agent", text_en="a" * 500 + " NEEDLE " + "b" * 500)
    [hit] = s.search("needle")
    assert "NEEDLE" in hit.snippet and len(hit.snippet) <= 120


# ------------------------------------------------------------ migrations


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


_V3_SCHEMA = """
CREATE TABLE channels (id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL,
                       archived INTEGER NOT NULL DEFAULT 0, brief_ru TEXT NOT NULL DEFAULT '',
                       brief_en TEXT, brief_en_of TEXT);
CREATE TABLE chats (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL REFERENCES channels(id),
                    title TEXT NOT NULL, agent TEXT NOT NULL, agent_session_id TEXT,
                    archived INTEGER NOT NULL DEFAULT 0, model TEXT, effort TEXT);
CREATE TABLE messages (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL REFERENCES chats(id),
                       role TEXT NOT NULL, text_ru TEXT, text_en TEXT, tokens_in INTEGER, tokens_out INTEGER,
                       created_at TEXT NOT NULL DEFAULT (datetime('now')), model TEXT, effort TEXT);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE tasks (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL REFERENCES channels(id),
                    chat_id INTEGER, title TEXT NOT NULL, agent TEXT, status TEXT NOT NULL,
                    note TEXT, updated_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE feed (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL REFERENCES channels(id),
                   kind TEXT NOT NULL, chat_id INTEGER, text_ru TEXT, text_en TEXT,
                   created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE bookmarks (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL REFERENCES channels(id),
                        title TEXT NOT NULL, target TEXT NOT NULL);
"""


def _make_v3(db: Path) -> None:
    con = sqlite3.connect(db)
    con.executescript(_V3_SCHEMA + """
        INSERT INTO channels VALUES (3, 'game', 'E:/Game', 0, 'цели', 'goals', 'цели');
        INSERT INTO channels VALUES (7, 'tool', 'E:/Tool', 1, '', NULL, NULL);
        INSERT INTO chats VALUES (12, 3, 'wheel', 'claude', 'sid-12', 0, 'opus', 'high');
        INSERT INTO chats VALUES (15, 7, 'old', 'agy', NULL, 1, NULL, NULL);
        INSERT INTO chats VALUES (21, 3, 'audit', 'agy', 'sid-21', 0, NULL, NULL);
        INSERT INTO messages VALUES (100, 12, 'user', 'почини', 'fix', NULL, NULL, '2026-11-30 10:00:00', NULL, NULL);
        INSERT INTO messages VALUES (101, 12, 'agent', 'готово', 'done', 5, 9, '2026-11-30 10:01:00', 'opus', 'high');
        INSERT INTO messages VALUES (102, 15, 'agent', NULL, 'x', NULL, NULL, '2026-11-30 11:00:00', NULL, NULL);
        INSERT INTO tasks VALUES (40, 3, 12, 'fix wheel', 'claude', 'needs_review', 'note', '2026-11-30 10:02:00');
        INSERT INTO tasks VALUES (41, 7, NULL, 'later', NULL, 'todo', NULL, '2026-11-30 10:03:00');
        INSERT INTO feed VALUES (50, 3, 'order', 12, 'почини', 'fix', '2026-11-30 10:00:00');
        INSERT INTO feed VALUES (51, 7, 'note', NULL, 'заметка', NULL, '2026-11-30 10:05:00');
        INSERT INTO bookmarks VALUES (60, 3, 'repo', 'https://example.com');
        INSERT INTO settings VALUES ('theme', 'neon');
        PRAGMA user_version = 3;
    """)
    con.commit()
    con.close()


def test_migration_v3_to_v4_keeps_everything(tmp_path):
    db = tmp_path / "panel.db"
    _make_v3(db)
    s = Store(db)
    assert s._db.execute("PRAGMA user_version").fetchone()[0] == 6
    bak = sqlite3.connect(tmp_path / "panel.db.v3.bak")
    assert bak.execute("PRAGMA user_version").fetchone()[0] == 3  # the copy is taken before the change
    bak.close()

    game, tool = s.projects(include_archived=True)
    assert (game.id, game.name, game.path, game.archived, game.brief_ru, game.brief_en, game.brief_en_of) == (
        3, "game", Path("E:/Game"), False, "цели", "goals", "цели")
    assert (tool.id, tool.archived) == (7, True)
    [gg] = s.chats(game.id, include_archived=True)
    [tg] = s.chats(tool.id, include_archived=True)
    assert (gg.title, gg.brief_ru, tg.title) == ("General", "", "General")

    wheel, audit = s.threads(gg.id, include_archived=True)
    assert (wheel.id, wheel.title, wheel.agent, wheel.agent_session_id, wheel.model, wheel.effort) == (
        12, "wheel", "claude", "sid-12", "opus", "high")
    assert (audit.id, audit.agent_session_id) == (21, "sid-21")
    [old] = s.threads(tg.id, include_archived=True)
    assert (old.id, old.archived) == (15, True)

    m100, m101 = s.messages(12)
    assert (m100.id, m100.thread_id, m100.text_ru, m100.created_at) == (100, 12, "почини", "2026-11-30 10:00:00")
    assert (m101.id, m101.tokens_in, m101.tokens_out, m101.model, m101.effort) == (101, 5, 9, "opus", "high")
    assert [m.id for m in s.messages(15)] == [102]

    t40 = s.task(40)
    assert (t40.chat_id, t40.thread_id, t40.title, t40.agent, t40.status, t40.note) == (
        gg.id, 12, "fix wheel", "claude", "needs_review", "note")
    assert s.task(41).chat_id == tg.id
    [f50] = s.feed(gg.id)
    assert (f50.id, f50.kind, f50.thread_id, f50.text_en, f50.created_at) == (
        50, "order", 12, "fix", "2026-11-30 10:00:00")
    assert [f.id for f in s.feed(tg.id)] == [51]
    [bm] = s.bookmarks(game.id)
    assert (bm.id, bm.title, bm.target) == (60, "repo", "https://example.com")
    assert s.get_setting("theme", "default") == "neon"

    t = s.add_thread(gg.id, "new", "claude")  # ids keep growing after the old ones
    assert t.id > 21
    assert Store(db).thread(12).title == "wheel"  # reopening a v4 base changes nothing


def test_migration_v1_and_v2_reach_v4(tmp_path):
    db1 = tmp_path / "v1" / "panel.db"
    db1.parent.mkdir()
    _make_v1(db1)
    s1 = Store(db1)
    assert s1._db.execute("PRAGMA user_version").fetchone()[0] == 6
    assert s1.projects() == [] and s1.get_setting("theme", "default") == "neon"
    assert (db1.parent / "panel.db.v1.bak").exists()
    assert _thread(s1, model="opus").model == "opus"  # v4 tables work

    db2 = tmp_path / "v2" / "panel.db"
    db2.parent.mkdir()
    _make_v2(db2)
    s2 = Store(db2)
    assert s2._db.execute("PRAGMA user_version").fetchone()[0] == 6
    assert (db2.parent / "panel.db.v2.bak").exists()
    [p] = s2.projects()
    [c] = s2.chats(p.id)
    [t] = s2.threads(c.id)
    assert (p.name, c.title, t.id, t.title, t.agent, t.agent_session_id, t.model) == (
        "game", "General", 1, "chat 1", "agy", "sid", None)
    [m] = s2.messages(t.id)
    assert (m.text_ru, m.tokens_in, m.model) == ("привет", 5, None)
    assert s2.get_setting("theme", "default") == "neon"


_V4_SCHEMA = """
CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL,
                       archived INTEGER NOT NULL DEFAULT 0, brief_ru TEXT NOT NULL DEFAULT '',
                       brief_en TEXT, brief_en_of TEXT);
CREATE TABLE chats (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, title TEXT NOT NULL,
                    archived INTEGER NOT NULL DEFAULT 0, brief_ru TEXT NOT NULL DEFAULT '', brief_en TEXT,
                    brief_en_of TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE threads (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, title TEXT NOT NULL, agent TEXT NOT NULL,
                      agent_session_id TEXT, archived INTEGER NOT NULL DEFAULT 0, model TEXT, effort TEXT);
CREATE TABLE messages (id INTEGER PRIMARY KEY, thread_id INTEGER NOT NULL, role TEXT NOT NULL, text_ru TEXT,
                       text_en TEXT, tokens_in INTEGER, tokens_out INTEGER,
                       created_at TEXT NOT NULL DEFAULT (datetime('now')), model TEXT, effort TEXT);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO projects (id, name, path) VALUES (1, 'game', 'E:/Game');
INSERT INTO chats (id, project_id, title) VALUES (2, 1, 'General');
INSERT INTO threads VALUES (3, 2, 'wheel', 'claude', 'sid-3', 0, 'opus', 'high');
INSERT INTO messages VALUES (4, 3, 'user', 'почини', 'fix', NULL, NULL, '2026-12-01 10:00:00', NULL, NULL);
INSERT INTO messages VALUES (5, 3, 'agent', 'готово', 'done', 5, 9, '2026-12-01 10:01:00', 'opus', 'high');
INSERT INTO settings VALUES ('theme', 'neon');
PRAGMA user_version = 4;
"""


def test_migration_v4_to_v5(tmp_path):
    db = tmp_path / "panel.db"
    con = sqlite3.connect(db)
    con.executescript(_V4_SCHEMA)
    con.commit()
    con.close()
    s = Store(db)
    assert s._db.execute("PRAGMA user_version").fetchone()[0] == 6
    bak = sqlite3.connect(tmp_path / "panel.db.v4.bak")
    assert bak.execute("PRAGMA user_version").fetchone()[0] == 4
    bak.close()
    t = s.thread(3)
    assert (t.title, t.agent_session_id, t.model, t.effort, t.continued_in) == ("wheel", "sid-3", "opus", "high", None)
    m4, m5 = s.messages(3)
    assert (m4.text_ru, m4.hidden, m4.sdk_uuid) == ("почини", False, None)
    assert (m5.text_en, m5.tokens_out, m5.model) == ("done", 9, "opus")
    assert s.get_setting("theme", "default") == "neon"
    assert Store(db).thread(3).title == "wheel"  # reopening a v5 base changes nothing


def test_hidden_messages_left_out(tmp_path):
    s = Store(tmp_path / "p.db")
    t = _thread(s)
    a = s.add_message(t.id, "user", text_ru="первое", text_en="first")
    b = s.add_message(t.id, "agent", text_en="second reply")
    s.update_message(b.id, hidden=1, sdk_uuid="u-1")
    assert [m.id for m in s.messages(t.id)] == [a.id]
    assert [m.id for m in s.messages(t.id, include_hidden=True)] == [a.id, b.id]
    assert s.message(b.id).hidden and s.message(b.id).sdk_uuid == "u-1"
    assert s.search("second") == [] and len(s.search("first")) == 1
    assert s.reply_count(t.id) == 0


def test_thread_continued_in(tmp_path):
    s = Store(tmp_path / "p.db")
    t = _thread(s)
    s.set_thread_continued_in(t.id, 99)
    assert s.thread(t.id).continued_in == 99


# ------------------------------------------------------------ v6: imported threads, move between chats

_V5_SCHEMA = _V4_SCHEMA.replace("PRAGMA user_version = 4;", """
ALTER TABLE messages ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0;
ALTER TABLE messages ADD COLUMN sdk_uuid TEXT;
ALTER TABLE threads ADD COLUMN continued_in INTEGER;
INSERT INTO threads VALUES (6, 2, 'agy one', 'agy', 'sid-3', 0, NULL, NULL, NULL);
PRAGMA user_version = 5;""")


def test_migration_v5_to_v6(tmp_path):
    db = tmp_path / "panel.db"
    con = sqlite3.connect(db)
    con.executescript(_V5_SCHEMA)
    con.commit()
    con.close()
    s = Store(db)
    assert s._db.execute("PRAGMA user_version").fetchone()[0] == 6
    bak = sqlite3.connect(tmp_path / "panel.db.v5.bak")
    assert bak.execute("PRAGMA user_version").fetchone()[0] == 5
    bak.close()
    t = s.thread(3)
    assert (t.title, t.agent_session_id, t.model, t.imported_at) == ("wheel", "sid-3", "opus", None)
    assert s.thread(6).agent_session_id == "sid-3"  # same id, other agent: allowed
    m4, m5 = s.messages(3)
    assert (m4.text_ru, m4.imported, m5.tokens_out) == ("почини", False, 9)
    assert s.get_setting("theme", "default") == "neon"
    assert s.thread_by_session("claude", "sid-3").id == 3
    with pytest.raises(sqlite3.IntegrityError):
        s.set_session_id(_thread(s, s.chat(2)).id, "sid-3")
    assert Store(db).thread(3).title == "wheel"  # reopening a v6 base changes nothing


def _msgs():
    from agent_panel.importers import ImportedMessage as M
    return [M("user", "почини подвеску", "2026-11-20T10:00:00.000Z"), M("agent", "Done, fixed.", "2026-11-20T10:01:00Z"),
            M("tool", "Read wheel.py", "2026-11-20T10:00:30Z")]


def test_add_imported_thread(tmp_path):
    s = Store(tmp_path / "p.db")
    c = _chat(s)
    t = s.add_imported_thread(c.id, "Fix wheel", "claude", "sess-1", _msgs(), "Some lines of this session could not be read.")
    assert (t.chat_id, t.title, t.agent, t.agent_session_id) == (c.id, "Fix wheel", "claude", "sess-1")
    assert t.imported_at
    note, user, agent, tool = s.messages(t.id)
    assert (note.role, note.text_en, note.imported) == ("notice", "Some lines of this session could not be read.", True)
    assert (user.role, user.text_ru, user.text_en, user.imported) == ("user", "почини подвеску", None, True)
    assert (agent.role, agent.text_ru, agent.text_en) == ("agent", None, "Done, fixed.")
    assert (tool.role, tool.text_en) == ("tool", "Read wheel.py")
    assert user.created_at == "2026-11-20 10:00:00" and agent.created_at == "2026-11-20 10:01:00"
    assert s.thread_by_session("claude", "sess-1").id == t.id
    assert s.thread_by_session("agy", "sess-1") is None
    plain = s.add_imported_thread(c.id, "No note", "agy", "sess-1", [], None)  # same id, other agent
    assert s.messages(plain.id) == []


def test_unique_session_per_agent(tmp_path):
    s = Store(tmp_path / "p.db")
    c = _chat(s)
    s.add_imported_thread(c.id, "a", "claude", "sess-1", _msgs(), None)
    with pytest.raises(sqlite3.IntegrityError):
        s.add_imported_thread(c.id, "a again", "claude", "sess-1", _msgs(), None)
    assert [t.title for t in s.threads(c.id)] == ["a"]
    assert len(s.messages(s.threads(c.id)[0].id)) == 3


def test_add_imported_thread_atomic(tmp_path):
    from agent_panel.importers import ImportedMessage as M
    s = Store(tmp_path / "p.db")
    c = _chat(s)
    bad = _msgs() + [M("agent", object(), "")]  # cannot be stored: fails after the thread and two messages
    with pytest.raises(sqlite3.Error):
        s.add_imported_thread(c.id, "broken", "claude", "sess-x", bad, None)
    assert s.threads(c.id, include_archived=True) == []
    assert s._db.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
    assert s.thread_by_session("claude", "sess-x") is None


def test_project_by_path_normalizes(tmp_path):
    s = Store(tmp_path / "p.db")
    p = s.add_project("X", Path(r"E:\Unreal Projects\X"))
    s.add_project("Y", Path("E:/Unreal Projects/Y"))
    assert s.project_by_path(Path("e:/unreal projects/x")).id == p.id
    assert s.project_by_path(Path("E:\\Unreal Projects\\X\\")).id == p.id
    assert s.project_by_path(Path("E:/Unreal Projects/X/../X")).id == p.id
    assert s.project_by_path(Path("E:/Unreal Projects/X2")) is None
    s.set_project_archived(p.id, True)
    assert s.project_by_path(Path("e:/unreal projects/x")) is None  # archived projects take no imports


def test_move_thread_moves_task_and_feed(tmp_path):
    s = Store(tmp_path / "p.db")
    p = _proj(s)
    a, b = s.add_chat(p.id, "General"), s.add_chat(p.id, "Phase 1")
    t, other = _thread(s, a), _thread(s, a, title="stays")
    task = s.add_task(a.id, "fix", "claude", t.id, "working")
    mine = s.add_feed(a.id, "order", t.id, text_ru="почини")
    theirs = s.add_feed(a.id, "order", other.id, text_ru="другое")
    loose = s.add_feed(a.id, "note", None, text_ru="заметка")
    s.move_thread(t.id, b.id)
    assert s.thread(t.id).chat_id == b.id and s.thread(other.id).chat_id == a.id
    assert s.task(task.id).chat_id == b.id
    assert [f.id for f in s.feed(b.id)] == [mine.id]
    assert [f.id for f in s.feed(a.id)] == [theirs.id, loose.id]


def test_move_to_other_project_rejected(tmp_path):
    s = Store(tmp_path / "p.db")
    a = _chat(s, _proj(s, "a"))
    far = _chat(s, _proj(s, "b"))
    t = _thread(s, a)
    task = s.add_task(a.id, "fix", "claude", t.id)
    with pytest.raises(ValueError):
        s.move_thread(t.id, far.id)
    assert s.thread(t.id).chat_id == a.id and s.task(task.id).chat_id == a.id
