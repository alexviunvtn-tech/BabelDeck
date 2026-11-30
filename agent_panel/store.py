"""SQLite storage: channels (projects), chats (threads), messages, settings. Written from background threads."""
import shutil
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Agent = Literal["claude", "agy"]
Role = Literal["user", "agent", "tool", "notice", "error"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS channels (id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL,
                                     archived INTEGER NOT NULL DEFAULT 0, brief_ru TEXT NOT NULL DEFAULT '',
                                     brief_en TEXT, brief_en_of TEXT);
CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL REFERENCES channels(id),
                                  title TEXT NOT NULL, agent TEXT NOT NULL, agent_session_id TEXT,
                                  archived INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL REFERENCES chats(id),
                                     role TEXT NOT NULL, text_ru TEXT, text_en TEXT,
                                     tokens_in INTEGER, tokens_out INTEGER,
                                     created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_MESSAGE_FIELDS = {"role", "text_ru", "text_en", "tokens_in", "tokens_out"}
_CHANNEL_COLS = "id, name, path, archived, brief_ru, brief_en, brief_en_of"
_CHAT_COLS = "id, channel_id, title, agent, agent_session_id, archived"


@dataclass
class Channel:
    id: int
    name: str
    path: Path
    archived: bool = False
    brief_ru: str = ""
    brief_en: str | None = None
    brief_en_of: str | None = None


@dataclass
class Chat:
    id: int
    channel_id: int
    title: str
    agent: Agent
    agent_session_id: str | None = None
    archived: bool = False


@dataclass
class Message:
    id: int
    chat_id: int
    role: Role
    text_ru: str | None
    text_en: str | None
    tokens_in: int | None
    tokens_out: int | None
    created_at: str


def _channel(row) -> Channel:
    i, n, p, a, br, be, bo = row
    return Channel(i, n, Path(p), bool(a), br, be, bo)


def _chat(row) -> Chat:
    i, c, t, a, sid, arch = row
    return Chat(i, c, t, a, sid, bool(arch))


class Store:
    def __init__(self, db_path: Path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version == 1:  # v1 had the agent on the channel: no automatic merge, keep a copy and start clean
            shutil.copy2(db_path, Path(str(db_path) + ".v1.bak"))
            with self._db:
                self._db.executescript("BEGIN; DROP TABLE IF EXISTS messages; DROP TABLE IF EXISTS chats; "
                                       "DROP TABLE IF EXISTS channels;" + _SCHEMA + "PRAGMA user_version = 2; COMMIT;")
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)
            self._db.execute("PRAGMA user_version = 2")

    def _q(self, sql: str, args=()) -> list[tuple]:
        with self._lock, self._db:
            return self._db.execute(sql, args).fetchall()

    def _insert(self, sql: str, args) -> int:
        with self._lock, self._db:
            return self._db.execute(sql, args).lastrowid

    # ------------------------------------------------------------ channels

    def add_channel(self, name: str, path: Path) -> Channel:
        return self.channel(self._insert("INSERT INTO channels (name, path) VALUES (?, ?)", (name, str(path))))

    def channel(self, channel_id: int) -> Channel:
        [row] = self._q(f"SELECT {_CHANNEL_COLS} FROM channels WHERE id = ?", (channel_id,))
        return _channel(row)

    def channels(self, include_archived: bool = False) -> list[Channel]:
        where = "" if include_archived else "WHERE archived = 0"
        return [_channel(r) for r in self._q(f"SELECT {_CHANNEL_COLS} FROM channels {where} ORDER BY id")]

    def rename_channel(self, channel_id: int, name: str) -> None:
        self._q("UPDATE channels SET name = ? WHERE id = ?", (name, channel_id))

    def set_channel_archived(self, channel_id: int, archived: bool) -> None:
        self._q("UPDATE channels SET archived = ? WHERE id = ?", (int(archived), channel_id))

    def delete_channel(self, channel_id: int) -> None:
        with self._lock, self._db:
            for (chat_id,) in self._db.execute("SELECT id FROM chats WHERE channel_id = ?", (channel_id,)).fetchall():
                self._delete_chat_rows(chat_id)
            self._db.execute("DELETE FROM channels WHERE id = ?", (channel_id,))

    # ------------------------------------------------------------ chats (threads)

    def add_chat(self, channel_id: int, title: str, agent: Agent) -> Chat:
        return self.chat(self._insert("INSERT INTO chats (channel_id, title, agent) VALUES (?, ?, ?)",
                                      (channel_id, title, agent)))

    def chat(self, chat_id: int) -> Chat:
        [row] = self._q(f"SELECT {_CHAT_COLS} FROM chats WHERE id = ?", (chat_id,))
        return _chat(row)

    def chats(self, channel_id: int, include_archived: bool = False) -> list[Chat]:
        where = "" if include_archived else "AND archived = 0"
        rows = self._q(f"SELECT {_CHAT_COLS} FROM chats WHERE channel_id = ? {where} ORDER BY id", (channel_id,))
        return [_chat(r) for r in rows]

    def rename_chat(self, chat_id: int, title: str) -> None:
        self._q("UPDATE chats SET title = ? WHERE id = ?", (title, chat_id))

    def set_chat_archived(self, chat_id: int, archived: bool) -> None:
        self._q("UPDATE chats SET archived = ? WHERE id = ?", (int(archived), chat_id))

    def delete_chat(self, chat_id: int) -> None:
        with self._lock, self._db:
            self._delete_chat_rows(chat_id)

    def _delete_chat_rows(self, chat_id: int) -> None:  # caller holds the lock and the transaction
        self._db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
        self._db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))

    def reply_count(self, chat_id: int) -> int:
        return self._q("SELECT COUNT(*) FROM messages WHERE chat_id = ? AND role = 'agent'", (chat_id,))[0][0]

    def set_session_id(self, chat_id: int, session_id: str) -> None:
        self._q("UPDATE chats SET agent_session_id = ? WHERE id = ?", (session_id, chat_id))

    def add_message(self, chat_id: int, role: Role, text_ru=None, text_en=None, tokens_in=None, tokens_out=None) -> Message:
        mid = self._insert("INSERT INTO messages (chat_id, role, text_ru, text_en, tokens_in, tokens_out) "
                           "VALUES (?, ?, ?, ?, ?, ?)", (chat_id, role, text_ru, text_en, tokens_in, tokens_out))
        return self.message(mid)

    def update_message(self, message_id: int, **fields) -> None:
        unknown = set(fields) - _MESSAGE_FIELDS
        if unknown:  # names go into SQL text, so only known columns are allowed
            raise ValueError(f"unknown message fields: {sorted(unknown)}")
        if fields:
            cols = ", ".join(f"{k} = ?" for k in fields)
            self._q(f"UPDATE messages SET {cols} WHERE id = ?", (*fields.values(), message_id))

    def message(self, message_id: int) -> Message:
        [row] = self._q("SELECT id, chat_id, role, text_ru, text_en, tokens_in, tokens_out, created_at "
                        "FROM messages WHERE id = ?", (message_id,))
        return Message(*row)

    def messages(self, chat_id: int) -> list[Message]:
        rows = self._q("SELECT id, chat_id, role, text_ru, text_en, tokens_in, tokens_out, created_at "
                       "FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))
        return [Message(*r) for r in rows]

    def get_setting(self, key: str, default: str) -> str:
        rows = self._q("SELECT value FROM settings WHERE key = ?", (key,))
        return rows[0][0] if rows else default

    def set_setting(self, key: str, value: str) -> None:
        self._q("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value))
