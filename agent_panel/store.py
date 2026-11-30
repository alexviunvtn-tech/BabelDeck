"""SQLite storage: channels, chats, messages, settings. Written from background threads."""
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Agent = Literal["claude", "agy"]
Role = Literal["user", "agent", "tool", "notice", "error"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS channels (id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL, agent TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL REFERENCES channels(id),
                                  title TEXT NOT NULL, agent_session_id TEXT);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL REFERENCES chats(id),
                                     role TEXT NOT NULL, text_ru TEXT, text_en TEXT,
                                     tokens_in INTEGER, tokens_out INTEGER,
                                     created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_MESSAGE_FIELDS = {"role", "text_ru", "text_en", "tokens_in", "tokens_out"}


@dataclass
class Channel:
    id: int
    name: str
    path: Path
    agent: Agent


@dataclass
class Chat:
    id: int
    channel_id: int
    title: str
    agent_session_id: str | None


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


class Store:
    def __init__(self, db_path: Path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)
            self._db.execute("PRAGMA user_version = 1")

    def _q(self, sql: str, args=()) -> list[tuple]:
        with self._lock, self._db:
            return self._db.execute(sql, args).fetchall()

    def _insert(self, sql: str, args) -> int:
        with self._lock, self._db:
            return self._db.execute(sql, args).lastrowid

    def add_channel(self, name: str, path: Path, agent: Agent) -> Channel:
        cid = self._insert("INSERT INTO channels (name, path, agent) VALUES (?, ?, ?)", (name, str(path), agent))
        return Channel(cid, name, Path(path), agent)

    def channels(self) -> list[Channel]:
        return [Channel(i, n, Path(p), a) for i, n, p, a in self._q("SELECT id, name, path, agent FROM channels ORDER BY id")]

    def add_chat(self, channel_id: int, title: str) -> Chat:
        return Chat(self._insert("INSERT INTO chats (channel_id, title) VALUES (?, ?)", (channel_id, title)),
                    channel_id, title, None)

    def chats(self, channel_id: int) -> list[Chat]:
        rows = self._q("SELECT id, channel_id, title, agent_session_id FROM chats WHERE channel_id = ? ORDER BY id",
                       (channel_id,))
        return [Chat(*r) for r in rows]

    def set_session_id(self, chat_id: int, session_id: str) -> None:
        self._q("UPDATE chats SET agent_session_id = ? WHERE id = ?", (session_id, chat_id))

    def add_message(self, chat_id: int, role: Role, text_ru=None, text_en=None, tokens_in=None, tokens_out=None) -> Message:
        mid = self._insert("INSERT INTO messages (chat_id, role, text_ru, text_en, tokens_in, tokens_out) "
                           "VALUES (?, ?, ?, ?, ?, ?)", (chat_id, role, text_ru, text_en, tokens_in, tokens_out))
        return self._message(mid)

    def update_message(self, message_id: int, **fields) -> None:
        unknown = set(fields) - _MESSAGE_FIELDS
        if unknown:  # names go into SQL text, so only known columns are allowed
            raise ValueError(f"unknown message fields: {sorted(unknown)}")
        if fields:
            cols = ", ".join(f"{k} = ?" for k in fields)
            self._q(f"UPDATE messages SET {cols} WHERE id = ?", (*fields.values(), message_id))

    def _message(self, message_id: int) -> Message:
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
