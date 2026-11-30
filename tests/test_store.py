from pathlib import Path

from agent_panel.store import Store


def test_channel_chat_message_roundtrip(tmp_path):
    s = Store(tmp_path / "p.db")
    ch = s.add_channel("game", Path("E:/Game"), "claude")
    chat = s.add_chat(ch.id, "chat 1")
    m = s.add_message(chat.id, "user", text_ru="привет", text_en="hi")
    s.update_message(m.id, tokens_in=10, tokens_out=20)

    s2 = Store(tmp_path / "p.db")  # reopen: data is on disk
    assert [c.name for c in s2.channels()] == ["game"]
    assert s2.channels()[0].agent == "claude"
    assert [c.title for c in s2.chats(ch.id)] == ["chat 1"]
    [got] = s2.messages(chat.id)
    assert (got.role, got.text_ru, got.text_en, got.tokens_in, got.tokens_out) == ("user", "привет", "hi", 10, 20)
    assert got.created_at


def test_messages_keep_order(tmp_path):
    s = Store(tmp_path / "p.db")
    chat = s.add_chat(s.add_channel("g", Path("E:/G"), "agy").id, "c")
    for i in range(5):
        s.add_message(chat.id, "agent", text_en=str(i))
    assert [m.text_en for m in s.messages(chat.id)] == ["0", "1", "2", "3", "4"]


def test_session_id_persisted(tmp_path):
    s = Store(tmp_path / "p.db")
    chat = s.add_chat(s.add_channel("g", Path("E:/G"), "claude").id, "c")
    assert chat.agent_session_id is None
    s.set_session_id(chat.id, "abc-123")
    assert Store(tmp_path / "p.db").chats(chat.channel_id)[0].agent_session_id == "abc-123"


def test_settings_default_and_set(tmp_path):
    s = Store(tmp_path / "p.db")
    assert s.get_setting("preview", "1") == "1"
    s.set_setting("preview", "0")
    s.set_setting("preview", "0")  # second write replaces, no duplicate error
    assert Store(tmp_path / "p.db").get_setting("preview", "1") == "0"


def test_cyrillic_and_spaces_in_path(tmp_path):
    s = Store(tmp_path / "p.db")
    p = Path(r"E:\Проекты\My Game")
    s.add_channel("рус", p, "claude")
    assert Store(tmp_path / "p.db").channels()[0].path == p


def test_schema_version(tmp_path):
    s = Store(tmp_path / "p.db")
    assert s._db.execute("PRAGMA user_version").fetchone()[0] == 1


def test_read_one_message(tmp_path):
    s = Store(tmp_path / "p.db")
    chat = s.add_chat(s.add_channel("g", Path("E:/G"), "claude").id, "c")
    m = s.add_message(chat.id, "agent", text_en="hi")
    s.update_message(m.id, text_ru="привет")
    assert s.message(m.id).text_ru == "привет"
