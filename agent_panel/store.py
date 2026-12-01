"""SQLite storage: channels (projects), chats (threads), messages, settings. Written from background threads."""
import shutil
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Agent = Literal["claude", "agy"]
Role = Literal["user", "agent", "tool", "notice", "error"]
TaskStatus = Literal["todo", "working", "needs_review", "done"]
FeedKind = Literal["order", "note", "summary", "status"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS channels (id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL,
                                     archived INTEGER NOT NULL DEFAULT 0, brief_ru TEXT NOT NULL DEFAULT '',
                                     brief_en TEXT, brief_en_of TEXT);
CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL REFERENCES channels(id),
                                  title TEXT NOT NULL, agent TEXT NOT NULL, agent_session_id TEXT,
                                  archived INTEGER NOT NULL DEFAULT 0, model TEXT, effort TEXT);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL REFERENCES chats(id),
                                     role TEXT NOT NULL, text_ru TEXT, text_en TEXT,
                                     tokens_in INTEGER, tokens_out INTEGER,
                                     created_at TEXT NOT NULL DEFAULT (datetime('now')), model TEXT, effort TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL REFERENCES channels(id),
                                  chat_id INTEGER, title TEXT NOT NULL, agent TEXT, status TEXT NOT NULL,
                                  note TEXT, updated_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS feed (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL REFERENCES channels(id),
                                 kind TEXT NOT NULL, chat_id INTEGER, text_ru TEXT, text_en TEXT,
                                 created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS bookmarks (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL REFERENCES channels(id),
                                      title TEXT NOT NULL, target TEXT NOT NULL);
"""
_MESSAGE_FIELDS = {"role", "text_ru", "text_en", "tokens_in", "tokens_out", "model", "effort"}
_TASK_FIELDS = {"title", "agent", "chat_id", "status", "note"}
_FEED_FIELDS = {"text_ru", "text_en"}
_TASK_COLS = "id, channel_id, chat_id, title, agent, status, note, updated_at"
_FEED_COLS = "id, channel_id, kind, chat_id, text_ru, text_en, created_at"
_CHANNEL_COLS = "id, name, path, archived, brief_ru, brief_en, brief_en_of"
_CHAT_COLS = "id, channel_id, title, agent, agent_session_id, archived, model, effort"
_MESSAGE_COLS = "id, chat_id, role, text_ru, text_en, tokens_in, tokens_out, created_at, model, effort"
# v2 -> v3: model and effort per thread and per reply. Columns are only added, nothing is dropped.
_V3 = ("BEGIN; ALTER TABLE chats ADD COLUMN model TEXT; ALTER TABLE chats ADD COLUMN effort TEXT; "
       "ALTER TABLE messages ADD COLUMN model TEXT; ALTER TABLE messages ADD COLUMN effort TEXT; "
       "PRAGMA user_version = 3; COMMIT;")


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
    model: str | None = None  # None = Default: the agent's own choice
    effort: str | None = None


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
    model: str | None = None  # what the reply was made with
    effort: str | None = None


@dataclass
class Task:
    id: int
    channel_id: int
    chat_id: int | None
    title: str
    agent: Agent | None
    status: TaskStatus
    note: str | None
    updated_at: str


@dataclass
class FeedItem:
    id: int
    channel_id: int
    kind: FeedKind
    chat_id: int | None
    text_ru: str | None
    text_en: str | None
    created_at: str


@dataclass
class Bookmark:
    id: int
    channel_id: int
    title: str
    target: str


@dataclass
class SearchHit:
    kind: Literal["message", "feed", "task", "brief"]
    channel_id: int
    chat_id: int | None
    item_id: int
    snippet: str


def _snippet(text: str, query: str, width: int = 120) -> str:
    at = max(text.casefold().find(query.casefold()), 0)
    start = max(0, min(at - width // 3, len(text) - width))
    return " ".join(text[start:start + width].split())


# instr over cf() instead of LIKE: '%' and '_' are searched literally, Cyrillic case folds too
_SEARCH = """
SELECT 'message', c.channel_id, m.chat_id, m.id, m.text_ru, m.text_en, m.created_at FROM messages m
  JOIN chats c ON c.id = m.chat_id JOIN channels ch ON ch.id = c.channel_id
  WHERE ch.archived = 0 AND (instr(cf(m.text_ru), cf(:q)) > 0 OR instr(cf(m.text_en), cf(:q)) > 0)
UNION ALL
SELECT 'feed', f.channel_id, f.chat_id, f.id, f.text_ru, f.text_en, f.created_at FROM feed f
  JOIN channels ch ON ch.id = f.channel_id
  WHERE ch.archived = 0 AND (instr(cf(f.text_ru), cf(:q)) > 0 OR instr(cf(f.text_en), cf(:q)) > 0)
UNION ALL
SELECT 'task', t.channel_id, t.chat_id, t.id, t.title, NULL, t.updated_at FROM tasks t
  JOIN channels ch ON ch.id = t.channel_id WHERE ch.archived = 0 AND instr(cf(t.title), cf(:q)) > 0
UNION ALL
SELECT 'brief', ch.id, NULL, ch.id, ch.brief_ru, NULL, '' FROM channels ch
  WHERE ch.archived = 0 AND instr(cf(ch.brief_ru), cf(:q)) > 0
ORDER BY 7 DESC, 4 DESC LIMIT :limit
"""


def _set_clause(fields: dict, allowed: set[str]) -> str:
    unknown = set(fields) - allowed
    if unknown:  # names go into SQL text, so only known columns are allowed
        raise ValueError(f"unknown fields: {sorted(unknown)}")
    return ", ".join(f"{k} = ?" for k in fields)


def _channel(row) -> Channel:
    i, n, p, a, br, be, bo = row
    return Channel(i, n, Path(p), bool(a), br, be, bo)


def _chat(row) -> Chat:
    i, c, t, a, sid, arch, m, e = row
    return Chat(i, c, t, a, sid, bool(arch), m, e)


class Store:
    def __init__(self, db_path: Path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.create_function("cf", 1, lambda t: t.casefold() if isinstance(t, str) else t, deterministic=True)
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version == 1:  # v1 had the agent on the channel: no automatic merge, keep a copy and start clean
            shutil.copy2(db_path, Path(str(db_path) + ".v1.bak"))
            with self._db:
                self._db.executescript("BEGIN; DROP TABLE IF EXISTS messages; DROP TABLE IF EXISTS chats; "
                                       "DROP TABLE IF EXISTS channels;" + _SCHEMA + "PRAGMA user_version = 3; COMMIT;")
        elif version == 2:
            shutil.copy2(db_path, Path(str(db_path) + ".v2.bak"))
            with self._db:
                self._db.executescript(_V3)
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)
            self._db.execute("PRAGMA user_version = 3")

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
            for table in ("tasks", "feed", "bookmarks"):
                self._db.execute(f"DELETE FROM {table} WHERE channel_id = ?", (channel_id,))
            self._db.execute("DELETE FROM channels WHERE id = ?", (channel_id,))

    # ------------------------------------------------------------ chats (threads)

    def add_chat(self, channel_id: int, title: str, agent: Agent, model: str | None = None,
                 effort: str | None = None) -> Chat:
        return self.chat(self._insert("INSERT INTO chats (channel_id, title, agent, model, effort) "
                                      "VALUES (?, ?, ?, ?, ?)", (channel_id, title, agent, model, effort)))

    def set_chat_choice(self, chat_id: int, model: str | None, effort: str | None) -> None:
        self._q("UPDATE chats SET model = ?, effort = ? WHERE id = ?", (model, effort, chat_id))

    def chat(self, chat_id: int) -> Chat:
        [row] = self._q(f"SELECT {_CHAT_COLS} FROM chats WHERE id = ?", (chat_id,))
        return _chat(row)

    def channel_exists(self, channel_id: int) -> bool:
        return bool(self._q("SELECT 1 FROM channels WHERE id = ?", (channel_id,)))

    def chat_exists(self, chat_id: int) -> bool:
        return bool(self._q("SELECT 1 FROM chats WHERE id = ?", (chat_id,)))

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
        for table in ("messages", "tasks", "feed"):
            self._db.execute(f"DELETE FROM {table} WHERE chat_id = ?", (chat_id,))
        self._db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))

    def reply_count(self, chat_id: int) -> int:
        return self._q("SELECT COUNT(*) FROM messages WHERE chat_id = ? AND role = 'agent'", (chat_id,))[0][0]

    def set_session_id(self, chat_id: int, session_id: str) -> None:
        self._q("UPDATE chats SET agent_session_id = ? WHERE id = ?", (session_id, chat_id))

    def add_message(self, chat_id: int, role: Role, text_ru=None, text_en=None, tokens_in=None, tokens_out=None,
                    model=None, effort=None) -> Message:
        mid = self._insert("INSERT INTO messages (chat_id, role, text_ru, text_en, tokens_in, tokens_out, model, "
                           "effort) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (chat_id, role, text_ru, text_en, tokens_in, tokens_out, model, effort))
        return self.message(mid)

    def update_message(self, message_id: int, **fields) -> None:
        cols = _set_clause(fields, _MESSAGE_FIELDS)
        if fields:
            self._q(f"UPDATE messages SET {cols} WHERE id = ?", (*fields.values(), message_id))

    def message(self, message_id: int) -> Message:
        [row] = self._q(f"SELECT {_MESSAGE_COLS} FROM messages WHERE id = ?", (message_id,))
        return Message(*row)

    def messages(self, chat_id: int) -> list[Message]:
        rows = self._q(f"SELECT {_MESSAGE_COLS} FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))
        return [Message(*r) for r in rows]

    def get_setting(self, key: str, default: str) -> str:
        rows = self._q("SELECT value FROM settings WHERE key = ?", (key,))
        return rows[0][0] if rows else default

    def set_setting(self, key: str, value: str) -> None:
        self._q("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value))

    # ------------------------------------------------------------ tasks

    def add_task(self, channel_id: int, title: str, agent: Agent | None = None, chat_id: int | None = None,
                 status: TaskStatus = "todo") -> Task:
        return self.task(self._insert("INSERT INTO tasks (channel_id, chat_id, title, agent, status) "
                                      "VALUES (?, ?, ?, ?, ?)", (channel_id, chat_id, title, agent, status)))

    def task(self, task_id: int) -> Task:
        [row] = self._q(f"SELECT {_TASK_COLS} FROM tasks WHERE id = ?", (task_id,))
        return Task(*row)

    def task_for_chat(self, chat_id: int) -> Task | None:
        rows = self._q(f"SELECT {_TASK_COLS} FROM tasks WHERE chat_id = ? ORDER BY id LIMIT 1", (chat_id,))
        return Task(*rows[0]) if rows else None

    def tasks(self, channel_id: int | None = None, status: TaskStatus | None = None) -> list[Task]:
        """Tasks of live channels; archived channels are left out."""
        sql = (f"SELECT {_TASK_COLS} FROM tasks WHERE channel_id IN (SELECT id FROM channels WHERE archived = 0)")
        args = []
        if channel_id is not None:
            sql += " AND channel_id = ?"
            args.append(channel_id)
        if status is not None:
            sql += " AND status = ?"
            args.append(status)
        return [Task(*r) for r in self._q(sql + " ORDER BY id", args)]

    def update_task(self, task_id: int, **fields) -> None:
        cols = _set_clause(fields, _TASK_FIELDS)
        if fields:
            self._q(f"UPDATE tasks SET {cols}, updated_at = datetime('now') WHERE id = ?", (*fields.values(), task_id))

    def delete_task(self, task_id: int) -> None:
        self._q("DELETE FROM tasks WHERE id = ?", (task_id,))

    # ------------------------------------------------------------ channel feed

    def add_feed(self, channel_id: int, kind: FeedKind, chat_id: int | None = None, text_ru: str | None = None,
                 text_en: str | None = None) -> FeedItem:
        fid = self._insert("INSERT INTO feed (channel_id, kind, chat_id, text_ru, text_en) VALUES (?, ?, ?, ?, ?)",
                           (channel_id, kind, chat_id, text_ru, text_en))
        [row] = self._q(f"SELECT {_FEED_COLS} FROM feed WHERE id = ?", (fid,))
        return FeedItem(*row)

    def update_feed(self, item_id: int, **fields) -> None:
        cols = _set_clause(fields, _FEED_FIELDS)
        if fields:
            self._q(f"UPDATE feed SET {cols} WHERE id = ?", (*fields.values(), item_id))

    def feed(self, channel_id: int) -> list[FeedItem]:
        rows = self._q(f"SELECT {_FEED_COLS} FROM feed WHERE channel_id = ? ORDER BY id", (channel_id,))
        return [FeedItem(*r) for r in rows]

    # ------------------------------------------------------------ brief

    def set_brief(self, channel_id: int, brief_ru: str) -> None:
        """brief_en stays; brief_en_of tells which Russian text it was made from."""
        self._q("UPDATE channels SET brief_ru = ? WHERE id = ?", (brief_ru, channel_id))

    def set_brief_en(self, channel_id: int, brief_en: str, source_ru: str) -> None:
        self._q("UPDATE channels SET brief_en = ?, brief_en_of = ? WHERE id = ?", (brief_en, source_ru, channel_id))

    # ------------------------------------------------------------ bookmarks

    def add_bookmark(self, channel_id: int, title: str, target: str) -> Bookmark:
        return Bookmark(self._insert("INSERT INTO bookmarks (channel_id, title, target) VALUES (?, ?, ?)",
                                     (channel_id, title, target)), channel_id, title, target)

    def bookmarks(self, channel_id: int) -> list[Bookmark]:
        return [Bookmark(*r) for r in self._q("SELECT id, channel_id, title, target FROM bookmarks "
                                              "WHERE channel_id = ? ORDER BY id", (channel_id,))]

    def delete_bookmark(self, bookmark_id: int) -> None:
        self._q("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,))

    # ------------------------------------------------------------ search

    def search(self, query: str, limit: int = 50) -> list[SearchHit]:
        """Newest first, across live channels: messages and feed (both languages), task titles, briefs."""
        if not query.strip():
            return []
        hits = []
        for kind, channel_id, chat_id, item_id, ru, en, _ in self._q(_SEARCH, {"q": query, "limit": limit}):
            text = next(t for t in (ru, en) if t and query.casefold() in t.casefold())
            hits.append(SearchHit(kind, channel_id, chat_id, item_id, _snippet(text, query)))
        return hits
