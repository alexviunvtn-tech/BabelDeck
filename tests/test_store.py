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
    assert s._db.execute("PRAGMA user_version").fetchone()[0] == 2
    ch = s.add_channel("new", Path("E:/New"))  # v2 tables work after migration
    assert s.add_chat(ch.id, "t", "agy").agent == "agy"
    bak = sqlite3.connect(tmp_path / "panel.db.v1.bak")
    assert bak.execute("SELECT name FROM channels").fetchall() == [("old",)]  # the backup keeps the old data
    bak.close()


def test_fresh_db_is_v2(tmp_path):
    s = Store(tmp_path / "p.db")
    assert s._db.execute("PRAGMA user_version").fetchone()[0] == 2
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
