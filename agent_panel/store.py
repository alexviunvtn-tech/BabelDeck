"""SQLite storage: projects → chats (topics) → threads (agent sessions) → messages; tasks, feed, bookmarks,
attachments, settings. Written from background threads."""
import json
import os
import re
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
AttachKind = Literal["image", "file"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL,
                                     archived INTEGER NOT NULL DEFAULT 0, brief_ru TEXT NOT NULL DEFAULT '',
                                     brief_en TEXT, brief_en_of TEXT);
CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
                                  title TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0,
                                  brief_ru TEXT NOT NULL DEFAULT '', brief_en TEXT, brief_en_of TEXT,
                                  created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS threads (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL REFERENCES chats(id),
                                    title TEXT NOT NULL, agent TEXT NOT NULL, agent_session_id TEXT,
                                    archived INTEGER NOT NULL DEFAULT 0, model TEXT, effort TEXT,
                                    continued_in INTEGER, imported_at TEXT);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, thread_id INTEGER NOT NULL REFERENCES threads(id),
                                     role TEXT NOT NULL, text_ru TEXT, text_en TEXT,
                                     tokens_in INTEGER, tokens_out INTEGER,
                                     created_at TEXT NOT NULL DEFAULT (datetime('now')), model TEXT, effort TEXT,
                                     hidden INTEGER NOT NULL DEFAULT 0, sdk_uuid TEXT,
                                     imported INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL REFERENCES chats(id),
                                  thread_id INTEGER, title TEXT NOT NULL, agent TEXT, status TEXT NOT NULL,
                                  note TEXT, updated_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS feed (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL REFERENCES chats(id),
                                 kind TEXT NOT NULL, thread_id INTEGER, text_ru TEXT, text_en TEXT,
                                 created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS bookmarks (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
                                      title TEXT NOT NULL, target TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attachments (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
                                        path_rel TEXT NOT NULL, name TEXT NOT NULL,
                                        kind TEXT NOT NULL CHECK(kind IN ('image', 'file')),
                                        message_id INTEGER, feed_id INTEGER,
                                        created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE UNIQUE INDEX IF NOT EXISTS threads_session ON threads(agent, agent_session_id)
  WHERE agent_session_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_chats_project ON chats(project_id);
CREATE INDEX IF NOT EXISTS idx_threads_chat ON threads(chat_id);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id);
CREATE INDEX IF NOT EXISTS idx_tasks_chat ON tasks(chat_id);
CREATE INDEX IF NOT EXISTS idx_tasks_thread ON tasks(thread_id);
CREATE INDEX IF NOT EXISTS idx_feed_chat ON feed(chat_id);
CREATE INDEX IF NOT EXISTS idx_feed_thread ON feed(thread_id);
CREATE INDEX IF NOT EXISTS idx_bookmarks_project ON bookmarks(project_id);
CREATE INDEX IF NOT EXISTS idx_attachments_project ON attachments(project_id);
CREATE INDEX IF NOT EXISTS idx_attachments_message ON attachments(message_id);
CREATE INDEX IF NOT EXISTS idx_attachments_feed ON attachments(feed_id);
"""
VERSION = 6
# v2 -> v3: model and effort per thread and per reply. Columns are only added, nothing is dropped.
_V3 = ("BEGIN; ALTER TABLE chats ADD COLUMN model TEXT; ALTER TABLE chats ADD COLUMN effort TEXT; "
       "ALTER TABLE messages ADD COLUMN model TEXT; ALTER TABLE messages ADD COLUMN effort TEXT; "
       "PRAGMA user_version = 3; COMMIT;")
# v2 bases may predate tasks, feed and bookmarks; v3 → v4 reads them, so they must exist
_V3_EXTRAS = """
CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, chat_id INTEGER,
                                  title TEXT NOT NULL, agent TEXT, status TEXT NOT NULL, note TEXT,
                                  updated_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS feed (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, kind TEXT NOT NULL,
                                 chat_id INTEGER, text_ru TEXT, text_en TEXT,
                                 created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE IF NOT EXISTS bookmarks (id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, title TEXT NOT NULL,
                                      target TEXT NOT NULL);
"""
_OLD_TABLES = ("channels", "chats", "messages", "tasks", "feed", "bookmarks")
# v3 -> v4: channel → project with one chat "General"; old chats → threads with the same ids. Old tables are
# moved aside, the v4 ones are created under the working names, rows are copied, then the old ones go.
_V4 = ("BEGIN;" + "".join(f"ALTER TABLE {t} RENAME TO {t}_v3;" for t in _OLD_TABLES) + _SCHEMA + """
INSERT INTO projects (id, name, path, archived, brief_ru, brief_en, brief_en_of)
  SELECT id, name, path, archived, brief_ru, brief_en, brief_en_of FROM channels_v3 ORDER BY id;
INSERT INTO chats (project_id, title) SELECT id, 'General' FROM channels_v3 ORDER BY id;
INSERT INTO threads (id, chat_id, title, agent, agent_session_id, archived, model, effort)
  SELECT t.id, g.id, t.title, t.agent, t.agent_session_id, t.archived, t.model, t.effort
  FROM chats_v3 t JOIN chats g ON g.project_id = t.channel_id;
INSERT INTO messages (id, thread_id, role, text_ru, text_en, tokens_in, tokens_out, created_at, model, effort)
  SELECT id, chat_id, role, text_ru, text_en, tokens_in, tokens_out, created_at, model, effort FROM messages_v3;
INSERT INTO tasks (id, chat_id, thread_id, title, agent, status, note, updated_at)
  SELECT t.id, g.id, t.chat_id, t.title, t.agent, t.status, t.note, t.updated_at
  FROM tasks_v3 t JOIN chats g ON g.project_id = t.channel_id;
INSERT INTO feed (id, chat_id, kind, thread_id, text_ru, text_en, created_at)
  SELECT f.id, g.id, f.kind, f.chat_id, f.text_ru, f.text_en, f.created_at
  FROM feed_v3 f JOIN chats g ON g.project_id = f.channel_id;
INSERT INTO bookmarks (id, project_id, title, target) SELECT id, channel_id, title, target FROM bookmarks_v3;
""" + "".join(f"DROP TABLE {t}_v3;" for t in _OLD_TABLES) + f"PRAGMA user_version = {VERSION}; COMMIT;")
# v4 -> v5: hidden messages (Edit), the SDK's message uuids, thread continuations. Columns are only added.
_V5 = ("BEGIN; ALTER TABLE messages ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0; "
       "ALTER TABLE messages ADD COLUMN sdk_uuid TEXT; ALTER TABLE threads ADD COLUMN continued_in INTEGER; "
       "PRAGMA user_version = 5; COMMIT;")
# v5 -> v6: imported threads and messages; one thread per agent session. Columns and an index are only added.
# Any duplicate (agent, agent_session_id) rows from v5 keep the newest thread's link so the unique index builds cleanly.
_V6 = ("BEGIN; ALTER TABLE messages ADD COLUMN imported INTEGER NOT NULL DEFAULT 0; "
       "ALTER TABLE threads ADD COLUMN imported_at TEXT; "
       "UPDATE threads SET agent_session_id = NULL WHERE agent_session_id IS NOT NULL AND id NOT IN "
       "(SELECT MAX(id) FROM threads WHERE agent_session_id IS NOT NULL GROUP BY agent, agent_session_id); "
       "CREATE UNIQUE INDEX threads_session ON threads(agent, agent_session_id) WHERE agent_session_id IS NOT NULL; "
       "PRAGMA user_version = 6; COMMIT;")

_MESSAGE_FIELDS = {"role", "text_ru", "text_en", "tokens_in", "tokens_out", "model", "effort", "hidden", "sdk_uuid"}
_TASK_FIELDS = {"title", "agent", "thread_id", "status", "note"}
_FEED_FIELDS = {"text_ru", "text_en"}
_PROJECT_COLS = "id, name, path, archived, brief_ru, brief_en, brief_en_of"
_CHAT_COLS = "id, project_id, title, archived, brief_ru, brief_en, brief_en_of"
_THREAD_COLS = "id, chat_id, title, agent, agent_session_id, archived, model, effort, continued_in, imported_at"
_MESSAGE_COLS = ("id, thread_id, role, text_ru, text_en, tokens_in, tokens_out, created_at, model, effort, hidden, "
                 "sdk_uuid, imported")
_TASK_COLS = "id, chat_id, thread_id, title, agent, status, note, updated_at"
_FEED_COLS = "id, chat_id, kind, thread_id, text_ru, text_en, created_at"
_ATTACH_COLS = "id, project_id, path_rel, name, kind, message_id, feed_id"


@dataclass
class Project:
    id: int
    name: str
    path: Path
    archived: bool = False
    brief_ru: str = ""
    brief_en: str | None = None
    brief_en_of: str | None = None


@dataclass
class Chat:
    """A topic inside a project, like a Slack channel: its own feed, brief and tasks."""
    id: int
    project_id: int
    title: str
    archived: bool = False
    brief_ru: str = ""
    brief_en: str | None = None
    brief_en_of: str | None = None


@dataclass
class Thread:
    """One agent session inside a chat."""
    id: int
    chat_id: int
    title: str
    agent: Agent
    agent_session_id: str | None = None
    archived: bool = False
    model: str | None = None  # None = Default: the agent's own choice
    effort: str | None = None
    continued_in: int | None = None  # the thread that took over this one's work
    imported_at: str | None = None  # set when the thread came from Import sessions


@dataclass
class Message:
    id: int
    thread_id: int
    role: Role
    text_ru: str | None
    text_en: str | None
    tokens_in: int | None
    tokens_out: int | None
    created_at: str
    model: str | None = None  # what the reply was made with
    effort: str | None = None
    hidden: bool = False  # replaced by an Edit: kept in the base, left out of the thread and search
    sdk_uuid: str | None = None  # the agent's own id of this message, for Edit
    imported: bool = False  # copied from an agent's session file, as is


@dataclass
class Task:
    id: int
    chat_id: int
    thread_id: int | None
    title: str
    agent: Agent | None
    status: TaskStatus
    note: str | None
    updated_at: str


@dataclass
class FeedItem:
    id: int
    chat_id: int
    kind: FeedKind
    thread_id: int | None
    text_ru: str | None
    text_en: str | None
    created_at: str


@dataclass
class Bookmark:
    id: int
    project_id: int
    title: str
    target: str


@dataclass
class Attachment:
    id: int
    project_id: int
    path_rel: str  # relative to the project folder, forward slashes
    name: str  # the original file name
    kind: AttachKind
    message_id: int | None
    feed_id: int | None


@dataclass
class SearchHit:
    kind: Literal["message", "feed", "task", "brief"]
    project_id: int
    chat_id: int | None
    thread_id: int | None
    item_id: int
    snippet: str


_CYRILLIC = re.compile("[\u0400-\u04FF]")


def norm_path(path) -> str:
    try:
        resolved = str(Path(path).resolve())
    except OSError:
        resolved = os.path.normpath(str(path))
    return os.path.normcase(resolved)


def _snippet(text: str, query: str, width: int = 120) -> str:
    at = max(text.casefold().find(query.casefold()), 0)
    start = max(0, min(at - width // 3, len(text) - width))
    return " ".join(text[start:start + width].split())


# instr over cf() instead of LIKE: '%' and '_' are searched literally, Cyrillic case folds too
_SEARCH = """
SELECT 'message', p.id, c.id, m.thread_id, m.id, m.text_ru, m.text_en, m.created_at FROM messages m
  JOIN threads t ON t.id = m.thread_id JOIN chats c ON c.id = t.chat_id JOIN projects p ON p.id = c.project_id
  WHERE p.archived = 0 AND c.archived = 0 AND t.archived = 0 AND m.hidden = 0
    AND (instr(cf(m.text_ru), cf(:q)) > 0 OR instr(cf(m.text_en), cf(:q)) > 0)
UNION ALL
SELECT 'feed', p.id, c.id, f.thread_id, f.id, f.text_ru, f.text_en, f.created_at FROM feed f
  JOIN chats c ON c.id = f.chat_id JOIN projects p ON p.id = c.project_id
  WHERE p.archived = 0 AND c.archived = 0 AND (instr(cf(f.text_ru), cf(:q)) > 0 OR instr(cf(f.text_en), cf(:q)) > 0)
UNION ALL
SELECT 'task', p.id, c.id, t.thread_id, t.id, t.title, NULL, t.updated_at FROM tasks t
  JOIN chats c ON c.id = t.chat_id JOIN projects p ON p.id = c.project_id
  WHERE p.archived = 0 AND c.archived = 0 AND instr(cf(t.title), cf(:q)) > 0
UNION ALL
SELECT 'brief', p.id, NULL, NULL, p.id, p.brief_ru, NULL, '' FROM projects p
  WHERE p.archived = 0 AND instr(cf(p.brief_ru), cf(:q)) > 0
UNION ALL
SELECT 'brief', p.id, c.id, NULL, c.id, c.brief_ru, NULL, c.created_at FROM chats c
  JOIN projects p ON p.id = c.project_id WHERE p.archived = 0 AND c.archived = 0 AND instr(cf(c.brief_ru), cf(:q)) > 0
ORDER BY 8 DESC, 5 DESC LIMIT :limit
"""
_LIVE_CHATS = "SELECT c.id FROM chats c JOIN projects p ON p.id = c.project_id WHERE p.archived = 0 AND c.archived = 0"


def _set_clause(fields: dict, allowed: set[str]) -> str:
    unknown = set(fields) - allowed
    if unknown:  # names go into SQL text, so only known columns are allowed
        raise ValueError(f"unknown fields: {sorted(unknown)}")
    return ", ".join(f"{k} = ?" for k in fields)


def _project(row) -> Project:
    i, n, p, a, br, be, bo = row
    return Project(i, n, Path(p), bool(a), br, be, bo)


def _chat(row) -> Chat:
    i, p, t, a, br, be, bo = row
    return Chat(i, p, t, bool(a), br, be, bo)


def _thread(row) -> Thread:
    i, c, t, a, sid, arch, m, e, cont, imp = row
    return Thread(i, c, t, a, sid, bool(arch), m, e, cont, imp)


def _message(row) -> Message:
    return Message(*row[:-3], bool(row[-3]), row[-2], bool(row[-1]))


class Store:
    def __init__(self, db_path: Path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute("PRAGMA busy_timeout = 5000")
        self._db.create_function("cf", 1, lambda t: t.casefold() if isinstance(t, str) else t, deterministic=True)
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version > VERSION:
            self._db.close()
            raise RuntimeError(f"Database schema v{version} is newer than supported v{VERSION}.")
        if version == 1:  # v1 had the agent on the channel: no automatic merge, keep a copy and start clean
            shutil.copy2(db_path, Path(str(db_path) + ".v1.bak"))
            with self._db:
                self._db.executescript("BEGIN;" + "".join(f"DROP TABLE IF EXISTS {t};" for t in _OLD_TABLES)
                                       + _SCHEMA + f"PRAGMA user_version = {VERSION}; COMMIT;")
        elif version == 2:
            shutil.copy2(db_path, Path(str(db_path) + ".v2.bak"))
            with self._db:
                self._db.executescript(_V3)
            version = 3
        if version == 3:
            shutil.copy2(db_path, Path(str(db_path) + ".v3.bak"))
            with self._db:
                self._db.executescript(_V3_EXTRAS)
                self._db.executescript(_V4)
        elif version == 4:
            shutil.copy2(db_path, Path(str(db_path) + ".v4.bak"))
            with self._db:
                self._db.executescript(_V5)
            version = 5
        if version == 5:
            shutil.copy2(db_path, Path(str(db_path) + ".v5.bak"))
            with self._db:
                self._db.executescript(_V6)
        with self._lock, self._db:
            self._db.executescript(_SCHEMA)
            self._db.execute(f"PRAGMA user_version = {VERSION}")
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _q(self, sql: str, args=()) -> list[tuple]:
        with self._lock, self._db:
            return self._db.execute(sql, args).fetchall()

    def _insert(self, sql: str, args) -> int:
        with self._lock, self._db:
            return self._db.execute(sql, args).lastrowid

    # ------------------------------------------------------------ projects

    def add_project(self, name: str, path: Path) -> Project:
        return self.project(self._insert("INSERT INTO projects (name, path) VALUES (?, ?)", (name, str(path))))

    def project(self, project_id: int) -> Project:
        [row] = self._q(f"SELECT {_PROJECT_COLS} FROM projects WHERE id = ?", (project_id,))
        return _project(row)

    def projects(self, include_archived: bool = False) -> list[Project]:
        where = "" if include_archived else "WHERE archived = 0"
        return [_project(r) for r in self._q(f"SELECT {_PROJECT_COLS} FROM projects {where} ORDER BY id")]

    def project_exists(self, project_id: int) -> bool:
        return bool(self._q("SELECT 1 FROM projects WHERE id = ?", (project_id,)))

    def rename_project(self, project_id: int, name: str) -> None:
        self._q("UPDATE projects SET name = ? WHERE id = ?", (name, project_id))

    def set_project_archived(self, project_id: int, archived: bool) -> None:
        self._q("UPDATE projects SET archived = ? WHERE id = ?", (int(archived), project_id))

    def delete_project(self, project_id: int) -> None:
        """Removes the panel's rows only; nothing in the project folder is touched."""
        with self._lock, self._db:
            for (chat_id,) in self._db.execute("SELECT id FROM chats WHERE project_id = ?", (project_id,)).fetchall():
                self._delete_chat_rows(chat_id)
            for table in ("bookmarks", "attachments"):
                self._db.execute(f"DELETE FROM {table} WHERE project_id = ?", (project_id,))
            self._db.execute("DELETE FROM settings WHERE key = ?", (f"commands:{project_id}",))
            self._db.execute("DELETE FROM projects WHERE id = ?", (project_id,))

    def project_by_path(self, path: Path) -> Project | None:
        """The live project of this folder: same path after resolve(), case and slashes ignored."""
        want = norm_path(path)
        return next((p for p in self.projects() if norm_path(p.path) == want), None)

    def project_of_chat(self, chat_id: int) -> Project:
        [row] = self._q(f"SELECT {_PROJECT_COLS} FROM projects WHERE id = "
                        "(SELECT project_id FROM chats WHERE id = ?)", (chat_id,))
        return _project(row)

    def project_of_thread(self, thread_id: int) -> Project:
        return self.project_of_chat(self.thread(thread_id).chat_id)

    # ------------------------------------------------------------ chats (topics)

    def add_chat(self, project_id: int, title: str) -> Chat:
        return self.chat(self._insert("INSERT INTO chats (project_id, title) VALUES (?, ?)", (project_id, title)))

    def chat(self, chat_id: int) -> Chat:
        [row] = self._q(f"SELECT {_CHAT_COLS} FROM chats WHERE id = ?", (chat_id,))
        return _chat(row)

    def chats(self, project_id: int, include_archived: bool = False) -> list[Chat]:
        where = "" if include_archived else "AND archived = 0"
        rows = self._q(f"SELECT {_CHAT_COLS} FROM chats WHERE project_id = ? {where} ORDER BY id", (project_id,))
        return [_chat(r) for r in rows]

    def chat_exists(self, chat_id: int) -> bool:
        return bool(self._q("SELECT 1 FROM chats WHERE id = ?", (chat_id,)))

    def rename_chat(self, chat_id: int, title: str) -> None:
        self._q("UPDATE chats SET title = ? WHERE id = ?", (title, chat_id))

    def set_chat_archived(self, chat_id: int, archived: bool) -> None:
        self._q("UPDATE chats SET archived = ? WHERE id = ?", (int(archived), chat_id))

    def delete_chat(self, chat_id: int) -> None:
        """Removes the panel's rows only; attachment files stay on disk."""
        with self._lock, self._db:
            self._delete_chat_rows(chat_id)

    def _delete_chat_rows(self, chat_id: int) -> None:  # caller holds the lock and the transaction
        for (thread_id,) in self._db.execute("SELECT id FROM threads WHERE chat_id = ?", (chat_id,)).fetchall():
            self._delete_thread_rows(thread_id)
        for table in ("tasks", "feed"):
            self._db.execute(f"DELETE FROM {table} WHERE chat_id = ?", (chat_id,))
        self._db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
        self._drop_orphan_attachments()

    # ------------------------------------------------------------ threads (agent sessions)

    def add_thread(self, chat_id: int, title: str, agent: Agent, model: str | None = None,
                   effort: str | None = None) -> Thread:
        return self.thread(self._insert("INSERT INTO threads (chat_id, title, agent, model, effort) "
                                        "VALUES (?, ?, ?, ?, ?)", (chat_id, title, agent, model, effort)))

    def set_thread_choice(self, thread_id: int, model: str | None, effort: str | None) -> None:
        self._q("UPDATE threads SET model = ?, effort = ? WHERE id = ?", (model, effort, thread_id))

    def thread(self, thread_id: int) -> Thread:
        [row] = self._q(f"SELECT {_THREAD_COLS} FROM threads WHERE id = ?", (thread_id,))
        return _thread(row)

    def thread_exists(self, thread_id: int) -> bool:
        return bool(self._q("SELECT 1 FROM threads WHERE id = ?", (thread_id,)))

    def threads(self, chat_id: int, include_archived: bool = False) -> list[Thread]:
        where = "" if include_archived else "AND archived = 0"
        rows = self._q(f"SELECT {_THREAD_COLS} FROM threads WHERE chat_id = ? {where} ORDER BY id", (chat_id,))
        return [_thread(r) for r in rows]

    def rename_thread(self, thread_id: int, title: str) -> None:
        self._q("UPDATE threads SET title = ? WHERE id = ?", (title, thread_id))

    def set_thread_archived(self, thread_id: int, archived: bool) -> None:
        self._q("UPDATE threads SET archived = ? WHERE id = ?", (int(archived), thread_id))

    def delete_thread(self, thread_id: int) -> None:
        with self._lock, self._db:
            self._delete_thread_rows(thread_id)
            self._drop_orphan_attachments()

    def _delete_thread_rows(self, thread_id: int) -> None:  # caller holds the lock and the transaction
        for table in ("messages", "tasks", "feed"):
            self._db.execute(f"DELETE FROM {table} WHERE thread_id = ?", (thread_id,))
        self._db.execute("UPDATE threads SET continued_in = NULL WHERE continued_in = ?", (thread_id,))
        self._db.execute("DELETE FROM settings WHERE key = ?", (f"handoff_not_now:{thread_id}",))
        self._db.execute("DELETE FROM threads WHERE id = ?", (thread_id,))

    def _drop_orphan_attachments(self) -> None:  # rows only: the copied files stay in the project folder
        self._db.execute("DELETE FROM attachments WHERE (message_id IS NOT NULL AND message_id NOT IN "
                         "(SELECT id FROM messages)) OR (feed_id IS NOT NULL AND feed_id NOT IN (SELECT id FROM feed))")

    def reply_count(self, thread_id: int) -> int:
        return self._q("SELECT COUNT(*) FROM messages WHERE thread_id = ? AND role = 'agent' AND hidden = 0",
                       (thread_id,))[0][0]

    def set_thread_continued_in(self, thread_id: int, new_thread_id: int) -> None:
        self._q("UPDATE threads SET continued_in = ? WHERE id = ?", (new_thread_id, thread_id))

    def set_session_id(self, thread_id: int, session_id: str) -> None:
        self._q("UPDATE threads SET agent_session_id = ? WHERE id = ?", (session_id, thread_id))

    def thread_by_session(self, agent: Agent, session_id: str) -> Thread | None:
        rows = self._q(f"SELECT {_THREAD_COLS} FROM threads WHERE agent = ? AND agent_session_id = ?",
                       (agent, session_id))
        return _thread(rows[0]) if rows else None

    def add_imported_thread(self, chat_id: int, title: str, agent: Agent, session_id: str, messages,
                            note: str | None) -> Thread:
        """One transaction: the thread, its notice (if any) and every message as is. Cyrillic text goes to text_ru,
        the rest to text_en; Translate fills the other one later. A session already here raises
        sqlite3.IntegrityError and nothing is written."""
        with self._lock, self._db:
            tid = self._db.execute("INSERT INTO threads (chat_id, title, agent, agent_session_id, imported_at) "
                                   "VALUES (?, ?, ?, ?, datetime('now'))", (chat_id, title, agent, session_id)).lastrowid
            first_at = messages[0].at if messages else ""
            rows = ([("notice", note, first_at)] if note else []) + [(m.role, m.text, m.at) for m in messages]
            for role, text, at in rows:
                ru = isinstance(text, str) and bool(_CYRILLIC.search(text))
                self._db.execute("INSERT INTO messages (thread_id, role, text_ru, text_en, created_at, imported) "
                                 "VALUES (?, ?, ?, ?, COALESCE(datetime(?), datetime('now')), 1)",
                                 (tid, role, text if ru else None, None if ru else text, at))
        return self.thread(tid)

    def move_thread(self, thread_id: int, chat_id: int) -> None:
        """Moves the thread with its task and its feed rows to another chat of the same project."""
        with self._lock, self._db:
            same = self._db.execute("SELECT (SELECT project_id FROM chats WHERE id = t.chat_id) = "
                                    "(SELECT project_id FROM chats WHERE id = ?) FROM threads t WHERE t.id = ?",
                                    (chat_id, thread_id)).fetchone()
            if not same or not same[0]:
                raise ValueError("a thread moves only to a chat of its own project")
            for table in ("tasks", "feed"):
                self._db.execute(f"UPDATE {table} SET chat_id = ? WHERE thread_id = ?", (chat_id, thread_id))
            self._db.execute("UPDATE threads SET chat_id = ? WHERE id = ?", (chat_id, thread_id))

    # ------------------------------------------------------------ messages

    def add_message(self, thread_id: int, role: Role, text_ru=None, text_en=None, tokens_in=None, tokens_out=None,
                    model=None, effort=None) -> Message:
        mid = self._insert("INSERT INTO messages (thread_id, role, text_ru, text_en, tokens_in, tokens_out, model, "
                           "effort) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (thread_id, role, text_ru, text_en, tokens_in, tokens_out, model, effort))
        return self.message(mid)

    def update_message(self, message_id: int, **fields) -> None:
        cols = _set_clause(fields, _MESSAGE_FIELDS)
        if fields:
            self._q(f"UPDATE messages SET {cols} WHERE id = ?", (*fields.values(), message_id))

    def message(self, message_id: int) -> Message:
        [row] = self._q(f"SELECT {_MESSAGE_COLS} FROM messages WHERE id = ?", (message_id,))
        return _message(row)

    def messages(self, thread_id: int, include_hidden: bool = False) -> list[Message]:
        where = "" if include_hidden else "AND hidden = 0"
        rows = self._q(f"SELECT {_MESSAGE_COLS} FROM messages WHERE thread_id = ? {where} ORDER BY id", (thread_id,))
        return [_message(r) for r in rows]

    def get_setting(self, key: str, default: str) -> str:
        rows = self._q("SELECT value FROM settings WHERE key = ?", (key,))
        return rows[0][0] if rows else default

    def set_setting(self, key: str, value: str) -> None:
        self._q("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value))

    def commands(self, project_id: int) -> list[tuple[str, str]]:
        """The last '/' command list Claude sent in this project: (name, description)."""
        try:
            return [(str(n), str(d)) for n, d in json.loads(self.get_setting(f"commands:{project_id}", "[]"))]
        except (ValueError, TypeError):
            return []

    def set_commands(self, project_id: int, commands) -> None:
        self.set_setting(f"commands:{project_id}", json.dumps([list(c) for c in commands], ensure_ascii=False))

    # ------------------------------------------------------------ tasks

    def add_task(self, chat_id: int, title: str, agent: Agent | None = None, thread_id: int | None = None,
                 status: TaskStatus = "todo") -> Task:
        return self.task(self._insert("INSERT INTO tasks (chat_id, thread_id, title, agent, status) "
                                      "VALUES (?, ?, ?, ?, ?)", (chat_id, thread_id, title, agent, status)))

    def task(self, task_id: int) -> Task:
        [row] = self._q(f"SELECT {_TASK_COLS} FROM tasks WHERE id = ?", (task_id,))
        return Task(*row)

    def task_for_thread(self, thread_id: int) -> Task | None:
        rows = self._q(f"SELECT {_TASK_COLS} FROM tasks WHERE thread_id = ? ORDER BY id LIMIT 1", (thread_id,))
        return Task(*rows[0]) if rows else None

    def tasks(self, chat_id: int | None = None, project_id: int | None = None,
              status: TaskStatus | None = None) -> list[Task]:
        """Tasks of live projects; archived projects are left out."""
        sql = f"SELECT {_TASK_COLS} FROM tasks WHERE chat_id IN ({_LIVE_CHATS})"
        args = []
        if chat_id is not None:
            sql += " AND chat_id = ?"
            args.append(chat_id)
        if project_id is not None:
            sql += " AND chat_id IN (SELECT id FROM chats WHERE project_id = ?)"
            args.append(project_id)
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

    # ------------------------------------------------------------ chat feed

    def add_feed(self, chat_id: int, kind: FeedKind, thread_id: int | None = None, text_ru: str | None = None,
                 text_en: str | None = None) -> FeedItem:
        fid = self._insert("INSERT INTO feed (chat_id, kind, thread_id, text_ru, text_en) VALUES (?, ?, ?, ?, ?)",
                           (chat_id, kind, thread_id, text_ru, text_en))
        [row] = self._q(f"SELECT {_FEED_COLS} FROM feed WHERE id = ?", (fid,))
        return FeedItem(*row)

    def update_feed(self, item_id: int, **fields) -> None:
        cols = _set_clause(fields, _FEED_FIELDS)
        if fields:
            self._q(f"UPDATE feed SET {cols} WHERE id = ?", (*fields.values(), item_id))

    def feed(self, chat_id: int) -> list[FeedItem]:
        rows = self._q(f"SELECT {_FEED_COLS} FROM feed WHERE chat_id = ? ORDER BY id", (chat_id,))
        return [FeedItem(*r) for r in rows]

    # ------------------------------------------------------------ briefs

    def set_project_brief(self, project_id: int, brief_ru: str) -> None:
        """brief_en stays; brief_en_of tells which Russian text it was made from."""
        self._q("UPDATE projects SET brief_ru = ? WHERE id = ?", (brief_ru, project_id))

    def set_project_brief_en(self, project_id: int, brief_en: str, source_ru: str) -> None:
        self._q("UPDATE projects SET brief_en = ?, brief_en_of = ? WHERE id = ?", (brief_en, source_ru, project_id))

    def set_chat_brief(self, chat_id: int, brief_ru: str) -> None:
        self._q("UPDATE chats SET brief_ru = ? WHERE id = ?", (brief_ru, chat_id))

    def set_chat_brief_en(self, chat_id: int, brief_en: str, source_ru: str) -> None:
        self._q("UPDATE chats SET brief_en = ?, brief_en_of = ? WHERE id = ?", (brief_en, source_ru, chat_id))

    # ------------------------------------------------------------ bookmarks

    def add_bookmark(self, project_id: int, title: str, target: str) -> Bookmark:
        return Bookmark(self._insert("INSERT INTO bookmarks (project_id, title, target) VALUES (?, ?, ?)",
                                     (project_id, title, target)), project_id, title, target)

    def bookmarks(self, project_id: int) -> list[Bookmark]:
        return [Bookmark(*r) for r in self._q("SELECT id, project_id, title, target FROM bookmarks "
                                              "WHERE project_id = ? ORDER BY id", (project_id,))]

    def delete_bookmark(self, bookmark_id: int) -> None:
        self._q("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,))

    # ------------------------------------------------------------ attachments

    def add_attachment(self, project_id: int, path_rel: str, name: str, kind: AttachKind,
                       message_id: int | None = None, feed_id: int | None = None) -> Attachment:
        aid = self._insert("INSERT INTO attachments (project_id, path_rel, name, kind, message_id, feed_id) "
                           "VALUES (?, ?, ?, ?, ?, ?)", (project_id, path_rel, name, kind, message_id, feed_id))
        return Attachment(aid, project_id, path_rel, name, kind, message_id, feed_id)

    def attachments_for_message(self, message_id: int) -> list[Attachment]:
        return [Attachment(*r) for r in self._q(f"SELECT {_ATTACH_COLS} FROM attachments WHERE message_id = ? "
                                                "ORDER BY id", (message_id,))]

    def attachments_for_thread(self, thread_id: int) -> dict[int, list[Attachment]]:
        """Batch lookup for every message of a thread: avoids N+1 queries when opening long threads."""
        out: dict[int, list[Attachment]] = {}
        rows = self._q(f"SELECT a.id, a.project_id, a.path_rel, a.name, a.kind, a.message_id, a.feed_id "
                       "FROM attachments a JOIN messages m ON m.id = a.message_id "
                       "WHERE m.thread_id = ? ORDER BY a.id", (thread_id,))
        for r in rows:
            att = Attachment(*r)
            out.setdefault(att.message_id, []).append(att)
        return out

    def attachments_for_feed(self, feed_id: int) -> list[Attachment]:
        return [Attachment(*r) for r in self._q(f"SELECT {_ATTACH_COLS} FROM attachments WHERE feed_id = ? "
                                                "ORDER BY id", (feed_id,))]

    def attachments_for_chat_feeds(self, chat_id: int) -> dict[int, list[Attachment]]:
        """Batch lookup for every feed item of a chat: avoids N+1 queries on refresh."""
        out: dict[int, list[Attachment]] = {}
        rows = self._q(f"SELECT a.id, a.project_id, a.path_rel, a.name, a.kind, a.message_id, a.feed_id "
                       "FROM attachments a JOIN feed f ON f.id = a.feed_id "
                       "WHERE f.chat_id = ? ORDER BY a.id", (chat_id,))
        for r in rows:
            att = Attachment(*r)
            out.setdefault(att.feed_id, []).append(att)
        return out

    def has_attachments(self, project_id: int) -> bool:
        return bool(self._q("SELECT 1 FROM attachments WHERE project_id = ? LIMIT 1", (project_id,)))

    # ------------------------------------------------------------ search

    def search(self, query: str, limit: int = 50) -> list[SearchHit]:
        """Newest first, across live projects: messages and feed (both languages), task titles, briefs."""
        if not query.strip():
            return []
        hits = []
        for kind, project_id, chat_id, thread_id, item_id, ru, en, _ in self._q(_SEARCH, {"q": query, "limit": limit}):
            text = next(t for t in (ru, en) if t and query.casefold() in t.casefold())
            hits.append(SearchHit(kind, project_id, chat_id, thread_id, item_id, _snippet(text, query)))
        return hits
