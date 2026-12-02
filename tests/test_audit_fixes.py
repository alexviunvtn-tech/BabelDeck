"""Regression tests for all P0-P3 findings from the full project audit."""
import asyncio
import json
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import claude_agent_sdk as sdk
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication

from agent_panel import attachments, console, orders, terminal
from agent_panel.agents.agy import AgySession, AgyStream
from agent_panel.agents.claude import ClaudeSession, claude_message_to_events
from agent_panel.agents.events import AgentFailed, AgentText, PermissionAsked, TurnDone, permission_summary
from agent_panel.agents.models import AgyCatalog, Choice
from agent_panel.importers.claude import find_claude
from agent_panel.store import Store
from agent_panel.translate import llm, protect
from agent_panel.translate.worker import TranslationWorker
from agent_panel.ui import bookmarks as bm
from agent_panel.ui.chat_feed_view import ChatFeedView
from agent_panel.ui.composer import Composer
from agent_panel.ui.dialogs import SettingsDialog
from agent_panel.ui.import_dialog import ImportDialog
from agent_panel.ui.notifier import Notifier
from agent_panel.ui.sidebar import Sidebar
from agent_panel.ui.theme import load_theme, render_qss
from agent_panel.ui.thread_pane import ThreadPane
from agent_panel.workspace import Workspace
from conftest import FakeTranslator
from fakes import REPLY, FakeSession


def _flush_deletes() -> None:
    app = QApplication.instance()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()


# ------------------------------------------------------------ P0: security & crashes

def test_permission_cache_does_not_collide_on_different_params(qtbot):
    s = ClaudeSession(7, Path("."), None)
    got = []
    s.event.connect(got.append)
    ctx = sdk.ToolPermissionContext(signal=None, suggestions=[], tool_use_id=None)
    try:
        f1 = asyncio.run_coroutine_threadsafe(
            s._can_use_tool("McpRun", {"action": "run", "script": "echo safe"}, ctx), s._loop())
        qtbot.waitUntil(lambda: len(got) == 1, timeout=5000)
        assert "echo safe" in got[0].summary and "run" in got[0].summary
        s.answer_permission(got[0].request_id, "chat")
        assert isinstance(f1.result(timeout=5), sdk.PermissionResultAllow)

        # Different script with identical first field MUST ask again, never reuse cache!
        f2 = asyncio.run_coroutine_threadsafe(
            s._can_use_tool("McpRun", {"action": "run", "script": "rm -rf /"}, ctx), s._loop())
        qtbot.waitUntil(lambda: len(got) == 2, timeout=5000)
        assert "rm -rf /" in got[1].summary
        s.answer_permission(got[1].request_id, "deny")
        assert isinstance(f2.result(timeout=5), sdk.PermissionResultDeny)
    finally:
        s.close()


def test_permission_summary_formats_single_and_multi_param():
    assert permission_summary({"command": "git status"}) == "git status"
    multi = permission_summary({"file_path": "a.py", "content": "print(1)"})
    assert "a.py" in multi and "content: print(1)" in multi


def test_thread_pane_release_disconnects_terminal_changed(qtbot, tmp_path):
    with Store(tmp_path / "p.db") as store:
        theme = load_theme("default")
        worker = TranslationWorker(FakeTranslator())
        ws = Workspace(store, worker, theme,
                       session_factory=lambda t, s: lambda tid, cwd, sid: FakeSession(tid, cwd, sid, REPLY))
        _, chat = ws.add_project("P", tmp_path)
        th = store.add_thread(chat.id, "T", "claude")
        ctrl = ws.controller(th.id)
        pane = ThreadPane(ctrl, store, ws, theme)
        pane.release()
        pane.setParent(None)
        pane.deleteLater()
        del pane
        _flush_deletes()
        # Must not raise RuntimeError on deleted QLabel
        ctrl.terminal_changed.emit(th.id)
        ws.shutdown()


def test_chat_feed_view_deleted_during_translation_does_not_crash(qtbot, tmp_path):
    with Store(tmp_path / "p.db") as store:
        theme = load_theme("default")
        worker = TranslationWorker(FakeTranslator())
        ws = Workspace(store, worker, theme,
                       session_factory=lambda t, s: lambda tid, cwd, sid: FakeSession(tid, cwd, sid, REPLY))
        _, chat = ws.add_project("P", tmp_path)
        view = ChatFeedView(chat.id, store, ws, theme)
        view.composer.edit.setPlainText("привет")
        view.composer.send()
        view.release()
        view.setParent(None)
        view.deleteLater()
        del view
        _flush_deletes()
        ws._on_translated("ws:1", "hello")
        ws._on_translation_failed("ws:1", "boom")
        ws.shutdown()


def test_detach_ignores_late_events_and_cancels_handoff(qtbot, tmp_path):
    with Store(tmp_path / "p.db") as store:
        theme = load_theme("default")
        worker = TranslationWorker(FakeTranslator())
        ws = Workspace(store, worker, theme,
                       session_factory=lambda t, s: lambda tid, cwd, sid: FakeSession(tid, cwd, sid, ["WAIT"]))
        _, chat = ws.add_project("P", tmp_path)
        th = store.add_thread(chat.id, "T", "claude")
        ctrl = ws.controller(th.id)
        ctrl.send_order("hi", "hi", ())
        handoff_results = []
        ctrl.write_handoff(handoff_results.append)
        ctrl.detach()
        assert ctrl._handoff is None and ctrl._handoff_queued is None
        assert handoff_results == [None]
        # Late queued event must be dropped quietly without AttributeError on self._session
        ctrl._on_event(AgentText(th.id, "late reply", choice=None))
        ws.shutdown()


def test_terminal_command_rejects_wt_semicolon_and_normalizes_root():
    sid = "12345678-1234-1234-1234-1234567890ab"
    wt = lambda name: "wt.exe" if name == "wt.exe" else None
    assert terminal.terminal_command("claude", Path(r"C:\proj; new-tab cmd /c calc"), sid, wt) is None
    assert terminal.terminal_command("claude", Path("C:\\proj\ncalc"), sid, wt) is None
    cmd = terminal.terminal_command("claude", Path("E:\\"), sid, wt)
    assert cmd == ["wt.exe", "-d", "E:\\.", "claude", "--resume", sid]


# ------------------------------------------------------------ P1: logic, translation, concurrency, shutdown

def test_failed_turn_with_turn_done_notifies_once(qtbot, tmp_path):
    with Store(tmp_path / "p.db") as store:
        theme = load_theme("default")
        worker = TranslationWorker(FakeTranslator())
        ws = Workspace(store, worker, theme,
                       session_factory=lambda t, s: lambda tid, cwd, sid: FakeSession(tid, cwd, sid, []))
        notifs = []
        ws.notify.connect(lambda title, body, tid: notifs.append(title))
        _, chat = ws.add_project("P", tmp_path)
        th = store.add_thread(chat.id, "T", "claude")
        store.add_task(chat.id, "T", "claude", th.id, "working")
        ctrl = ws.controller(th.id)
        ctrl.send_order("hi", "hi", ())
        rm = sdk.ResultMessage(subtype="error", duration_ms=1, duration_api_ms=1, is_error=True, num_turns=1,
                               session_id="s1", errors=["boom"])
        for ev in claude_message_to_events(th.id, rm):
            ctrl._session.event.emit(ev)
        QApplication.instance().processEvents()
        assert len(notifs) == 1 and notifs[0].startswith("Agent failed")
        ws.shutdown()


def test_stopped_turn_moves_task_without_ready_notification(qtbot, tmp_path):
    with Store(tmp_path / "p.db") as store:
        theme = load_theme("default")
        worker = TranslationWorker(FakeTranslator())
        ws = Workspace(store, worker, theme,
                       session_factory=lambda t, s: lambda tid, cwd, sid: FakeSession(tid, cwd, sid, []))
        notifs = []
        ws.notify.connect(lambda title, body, tid: notifs.append(title))
        _, chat = ws.add_project("P", tmp_path)
        th = store.add_thread(chat.id, "T", "agy")
        store.add_task(chat.id, "T", "agy", th.id, "working")
        ctrl = ws.controller(th.id)
        ctrl.send_order("hi", "hi", ())
        agy_stream = AgyStream(th.id)
        evs = agy_stream.feed(json.dumps({"event": "result",
                                          "result": {"status": "ERROR", "finished_reason": "interrupted"}}))
        for ev in evs:
            ctrl._session.event.emit(ev)
        QApplication.instance().processEvents()
        assert notifs == []
        assert store.task_for_thread(th.id).status == "needs_review"
        assert store.task_for_thread(th.id).note == "Stopped."
        ws.shutdown()


def test_move_thread_switches_controller_chat_brief(qtbot, tmp_path):
    with Store(tmp_path / "p.db") as store:
        theme = load_theme("default")
        worker = TranslationWorker(FakeTranslator())
        ws = Workspace(store, worker, theme,
                       session_factory=lambda t, s: lambda tid, cwd, sid: FakeSession(tid, cwd, sid, REPLY))
        proj, c1 = ws.add_project("P", tmp_path, "Chat1")
        c2 = ws.add_chat(proj.id, "Chat2")
        store.set_chat_brief(c1.id, "Старый")
        store.set_chat_brief_en(c1.id, "OLD_BRIEF", "Старый")
        store.set_chat_brief(c2.id, "Новый")
        store.set_chat_brief_en(c2.id, "NEW_BRIEF", "Новый")
        th = store.add_thread(c1.id, "T", "claude")
        ctrl = ws.controller(th.id)
        ws.move_thread(th.id, c2.id)
        assert ctrl._chat_brief() == ("NEW_BRIEF", True)
        ws.shutdown()


def test_winpath_preserves_russian_between_two_paths():
    src = r"Открой файл C:\foo\bar и проверь папку D:\baz\qux сейчас"
    masked, table = protect.mask(src)
    assert "и проверь папку" in masked
    assert set(table.values()) == {r"C:\foo\bar", r"D:\baz\qux"}
    assert protect.unmask(masked, table) == src


def test_clean_llm_output_respects_explicit_dst_with_cyrillic_in_source():
    raw = "Первый абзац перевода.\n\nВторой абзац перевода."
    src = 'Fix the button labeled "Отмена" in the dialog.'
    assert llm.clean_llm_output(raw, src, dst="ru") == "Первый абзац перевода. Второй абзац перевода."


def test_agy_failed_spawn_reentrant_slot_no_deadlock(qtbot):
    s = AgySession(5, Path("."), None, command=[r"Z:\nope\agy.exe"])
    seen = []

    def on_event(e):
        if isinstance(e, AgentFailed):
            seen.append(e.message)
            s.set_choice(Choice("gemini-4-neon", None))
            s.stop_turn()

    s.event.connect(on_event, Qt.DirectConnection)
    s.send("hi")
    assert len(seen) == 1 and not s.busy
    s.close()


def test_worker_shutdown_drops_pending_jobs(qtbot):
    started = threading.Event()
    calls = []

    class Slow(FakeTranslator):
        def translate(self, text, src, dst):
            calls.append(text)
            started.set()
            time.sleep(0.15)
            return super().translate(text, src, dst)

    w = TranslationWorker(Slow())
    w.start()
    for i in range(10):
        w.submit(f"j{i}", f"текст {i}", "ru", "en")
    assert started.wait(2)
    t0 = time.perf_counter()
    w.shutdown()
    assert time.perf_counter() - t0 < 0.8
    assert len(calls) < 5  # dropped pending queue instead of waiting for all 10


def test_claude_session_close_closes_event_loop_and_blocks_post_close(qtbot):
    s = ClaudeSession(7, Path("."), None)
    loop = s._loop()
    assert not loop.is_closed()
    s.close()
    assert loop.is_closed()
    # Calling methods after close must not spawn a new loop
    s.answer_permission("r1", "deny")
    s.stop_background("t1")
    s.stop_turn()
    assert s._ev_loop is None


def test_notifier_close_hides_tray(qtbot, tmp_path, monkeypatch):
    from agent_panel.ui import notifier as nmod
    monkeypatch.setattr(nmod.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    with Store(tmp_path / "p.db") as store:
        n = Notifier(load_theme("default"), store, lambda _tid: False)
        hidden = []
        monkeypatch.setattr(n.tray, "hide", lambda: hidden.append(1))
        n.close()
        assert hidden == [1]


# ------------------------------------------------------------ P2: store, performance, UI, security

def test_store_pragmas_indexes_and_future_version_guard(tmp_path):
    db = tmp_path / "p.db"
    with Store(db) as s:
        assert s._db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert s._db.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        idxs = {r[0] for r in s._db.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        assert {"idx_messages_thread", "idx_attachments_message", "idx_attachments_feed", "idx_feed_chat"} <= idxs
        s._db.execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="newer"):
        Store(db)


def test_store_v5_to_v6_migration_deduplicates_sessions(tmp_path):
    db = tmp_path / "dup.db"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL,
                               archived INTEGER NOT NULL DEFAULT 0, brief_ru TEXT NOT NULL DEFAULT '',
                               brief_en TEXT, brief_en_of TEXT);
        CREATE TABLE chats (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, title TEXT NOT NULL,
                            archived INTEGER NOT NULL DEFAULT 0, brief_ru TEXT NOT NULL DEFAULT '',
                            brief_en TEXT, brief_en_of TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now')));
        CREATE TABLE threads (id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, title TEXT NOT NULL,
                              agent TEXT NOT NULL, agent_session_id TEXT, archived INTEGER NOT NULL DEFAULT 0,
                              model TEXT, effort TEXT, continued_in INTEGER);
        CREATE TABLE messages (id INTEGER PRIMARY KEY, thread_id INTEGER NOT NULL, role TEXT NOT NULL,
                               text_ru TEXT, text_en TEXT, tokens_in INTEGER, tokens_out INTEGER,
                               created_at TEXT NOT NULL DEFAULT (datetime('now')), model TEXT, effort TEXT,
                               hidden INTEGER NOT NULL DEFAULT 0, sdk_uuid TEXT);
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO projects (id, name, path) VALUES (1, 'P', 'E:/P');
        INSERT INTO chats (id, project_id, title) VALUES (1, 1, 'G');
        INSERT INTO threads VALUES (1, 1, 'old', 'claude', 'dup-sid', 0, NULL, NULL, NULL);
        INSERT INTO threads VALUES (2, 1, 'new', 'claude', 'dup-sid', 0, NULL, NULL, NULL);
        PRAGMA user_version = 5;
    """)
    con.commit()
    con.close()
    with Store(db) as s:
        assert s.thread(1).agent_session_id is None
        assert s.thread(2).agent_session_id == "dup-sid"


def test_store_deletes_clean_orphan_settings_and_continued_in(tmp_path):
    with Store(tmp_path / "p.db") as s:
        p = s.add_project("P", tmp_path)
        c = s.add_chat(p.id, "G")
        t1 = s.add_thread(c.id, "t1", "claude")
        t2 = s.add_thread(c.id, "t2", "claude")
        s.set_thread_continued_in(t1.id, t2.id)
        s.set_setting(f"handoff_not_now:{t2.id}", "1")
        s.set_commands(p.id, [("review", "PR")])
        s.delete_thread(t2.id)
        assert s.thread(t1.id).continued_in is None
        assert s.get_setting(f"handoff_not_now:{t2.id}", "") == ""
        s.delete_project(p.id)
        assert s.commands(p.id) == []


def test_store_search_and_tasks_skip_archived_chats_and_threads(tmp_path):
    with Store(tmp_path / "p.db") as s:
        p = s.add_project("P", tmp_path)
        live = s.add_chat(p.id, "Live")
        arch_chat = s.add_chat(p.id, "OldChat")
        t_live = s.add_thread(live.id, "tl", "claude")
        t_arch = s.add_thread(live.id, "ta", "claude")
        s.add_message(t_live.id, "user", text_ru="уникальное слово")
        s.add_message(t_arch.id, "user", text_ru="уникальное слово")
        s.add_task(live.id, "уникальное задание", status="needs_review")
        s.add_task(arch_chat.id, "уникальное задание", status="needs_review")
        s.set_thread_archived(t_arch.id, True)
        s.set_chat_archived(arch_chat.id, True)
        hits = s.search("уникальное")
        assert all(h.chat_id == live.id and h.thread_id != t_arch.id for h in hits)
        assert [t.chat_id for t in s.tasks(status="needs_review")] == [live.id]


def test_find_claude_skips_agent_sidecar_and_handles_aware_now(tmp_path):
    proj = tmp_path / "projects" / "E--P"
    proj.mkdir(parents=True)
    line = json.dumps({"type": "user", "cwd": str(tmp_path), "timestamp": "2026-12-01T10:00:00Z",
                       "message": {"role": "user", "content": "hello"}})
    (proj / "agent-12345.jsonl").write_text(line + "\n", encoding="utf-8")
    (proj / "285ff03e-0e4c-4d20-a48b-63a175eee946.jsonl").write_text(line + "\n", encoding="utf-8")
    found = find_claude([tmp_path], datetime.now(timezone.utc))
    assert [s.session_id for s in found] == ["285ff03e-0e4c-4d20-a48b-63a175eee946"]


def test_agy_catalog_thread_safe_single_subprocess():
    calls = []

    def slow_run(cmd, **kw):
        calls.append(cmd)
        time.sleep(0.1)
        return subprocess.CompletedProcess(cmd, 0, "gemini-4-neon-low\tGemini 4 Neon (Low)\n", "")

    cat = AgyCatalog(run=slow_run, agy_path=lambda: "agy.exe")
    results = []
    threads = [threading.Thread(target=lambda: results.append(cat.models())) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1
    assert all(len(r) == 1 for r in results)


def test_chat_feed_view_inactive_defers_refresh_until_active(qtbot, tmp_path):
    with Store(tmp_path / "p.db") as store:
        theme = load_theme("default")
        worker = TranslationWorker(FakeTranslator())
        ws = Workspace(store, worker, theme,
                       session_factory=lambda t, s: lambda tid, cwd, sid: FakeSession(tid, cwd, sid, REPLY))
        _, chat = ws.add_project("P", tmp_path)
        view = ChatFeedView(chat.id, store, ws, theme)
        qtbot.addWidget(view)
        view.set_active(False)
        store.add_feed(chat.id, "note", text_ru="новая заметка")
        ws.activity_changed.emit()
        assert view.feed_items() == []  # deferred while hidden
        view.set_active(True)
        assert len(view.feed_items()) == 1  # flushed when shown again
        view.release()
        ws.shutdown()


def test_parse_order_ignores_hex_colors_and_url_fragments():
    assert orders.parse_order("@claude поменяй цвет на #123456 и #000").refs == ()
    assert orders.parse_order("@claude см. https://example.com/a#42 и #12").refs == (12,)


def test_strip_mention_preserves_other_agent_and_legit_subject():
    assert orders.strip_mention("Antigravity crashed", "claude", "Antigravity упал") == "Antigravity crashed"
    assert orders.strip_mention("Claude is not responding", "claude", "Claude не отвечает") == "Claude is not responding"
    assert orders.strip_mention("@claude Claude is not responding", "claude", "Claude не отвечает") == "Claude is not responding"
    assert orders.strip_mention("Claude, fix it", "claude", "почини") == "fix it"


def test_chat_feed_view_reports_real_placeholder_error(qtbot, tmp_path):
    class Lossy(FakeTranslator):
        def translate(self, text, src, dst):
            return "no placeholders"

    with Store(tmp_path / "p.db") as store:
        worker = TranslationWorker(Lossy())
        worker.start()
        try:
            ws = Workspace(store, worker, load_theme("default"))
            _, chat = ws.add_project("P", tmp_path)
            view = ChatFeedView(chat.id, store, ws, load_theme("default"))
            qtbot.addWidget(view)
            view.composer.edit.setPlainText("открой `a.py`")
            view.composer.send_button.click()
            qtbot.waitUntil(lambda: not view.composer.failure_bar.isHidden(), timeout=3000)
            assert "protected text" in view.composer.failure_label.text()
            view.release()
            ws.shutdown()
        finally:
            worker.shutdown()


def test_composer_back_to_russian_and_send_as_is_in_review(qtbot, tmp_path):
    with Store(tmp_path / "p.db") as store:
        store.set_setting("preview", "1")
        c = Composer(store, load_theme("default"))
        qtbot.addWidget(c)
        sent = []
        c.send_requested.connect(lambda en, ru, _f: sent.append((en, ru)))
        c.edit.setPlainText("почини колесо")
        c.send_button.click()
        c.set_translation("fix wheel")
        assert c.mode == "review_en" and not c.back_button.isHidden()
        c.back_button.click()
        assert c.mode == "edit_ru" and c.edit.toPlainText() == "почини колесо" and c.back_button.isHidden()
        # Send as is from review_en sends original Russian, not mangled English
        c.send_button.click()
        c.set_translation("fix wheel")
        c.send_as_is_button.click()
        assert sent == [("почини колесо", "почини колесо")]


def test_attachments_write_error_cleans_partial_file(tmp_path, monkeypatch):
    root, outside = tmp_path / "proj", tmp_path / "out"
    root.mkdir()
    outside.mkdir()
    src = outside / "big.txt"
    src.write_bytes(b"hello world")

    real_new = attachments._new_file

    class FailingTarget:
        def __init__(self, f):
            self._f = f

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self._f.close()

        def write(self, data):
            raise OSError("disk full")

    def fake_new(project_root, name, now):
        p, f = real_new(project_root, name, now)
        return p, FailingTarget(f)

    monkeypatch.setattr(attachments, "_new_file", fake_new)
    with pytest.raises(attachments.AttachError, match="Can't write"):
        attachments.prepare(root, src, datetime(2026, 12, 1, 10, 0))
    assert list((root / ".babeldeck" / "attachments").iterdir()) == []


def test_console_rotates_large_log(tmp_path, monkeypatch):
    log_path = tmp_path / "panel.log"
    log_path.write_text("x" * 200, encoding="utf-8")
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    console.redirect_output(log_path, max_bytes=100)
    try:
        print("fresh", file=sys.stderr)
        sys.stderr.flush()
    finally:
        sys.stderr.close()
    assert (tmp_path / "panel.log.1").read_text(encoding="utf-8") == "x" * 200
    assert "fresh" in log_path.read_text(encoding="utf-8")


def test_theme_blocks_path_traversal(tmp_path):
    import shutil
    from agent_panel.paths import THEMES_DIR
    shutil.copytree(THEMES_DIR / "default", tmp_path / "default")
    (tmp_path / "secret.txt").write_text("top-secret", encoding="utf-8")
    (tmp_path / "evil").mkdir()
    (tmp_path / "evil" / "theme.json").write_text("{}", encoding="utf-8")
    (tmp_path / "evil" / "style.qss").write_text('QWidget { image: url("{{file:../secret.txt}}"); }', encoding="utf-8")
    t = load_theme("evil", tmp_path)
    assert t.path("../secret.txt") is None
    qss = render_qss(t)
    assert "secret.txt" not in qss and any("missing file" in w for w in t.warnings)
    # Traversal in theme name falls back to default
    t2 = load_theme("../evil", tmp_path)
    assert t2.name == "default" and t2.warnings


def test_bookmarks_blocks_unc_and_opens_parent_for_executables(monkeypatch):
    opened = []
    monkeypatch.setattr(bm.QDesktopServices, "openUrl", lambda url: opened.append(url) or True)
    assert bm.to_url(r"\\evil-server\share\run.exe") is None
    assert bm.to_url("file://evil-server/share/a.txt") is None
    assert bm.open_target(r"E:\Tools\run.exe") is True
    assert opened[-1].toLocalFile() == "E:/Tools"  # parent folder, never executes .exe


def test_dialogs_and_sidebar_survive_corrupt_int_settings(qtbot, tmp_path):
    with Store(tmp_path / "p.db") as store:
        store.set_setting("handoff_after", "not-a-number")
        store.set_setting("last_chat", "bad")
        store.set_setting("sidebar_expanded", "1,bad,2")
        d = SettingsDialog(store, installed=[])
        qtbot.addWidget(d)
        assert d.handoff_spin.value() == 40
        sb = Sidebar(load_theme("default"))
        qtbot.addWidget(sb)
        sb.reload(store)
        assert sb._expanded_setting() == {1, 2}


def test_import_dialog_disables_rescan_during_scan_and_deduplicates_into_chat(qtbot, tmp_path, monkeypatch):
    from agent_panel.importers import FoundSession
    with Store(tmp_path / "p.db") as store:
        worker = TranslationWorker(FakeTranslator())
        ws = Workspace(store, worker, load_theme("default"))
        p, _ = ws.add_project("Game", Path("E:/Game"))
        store.add_chat(p.id, "Roadmap")
        gate = threading.Event()
        s = FoundSession("claude", "c1", Path("E:/Game"), "Fix", datetime(2026, 12, 1, 11, 0), 2, False)

        def slow_finder(_now):
            gate.wait(2)
            return [s]

        d = ImportDialog(store, ws, load_theme("default"), finder=slow_finder)
        qtbot.addWidget(d)
        assert not d.rescan_button.isEnabled()
        gate.set()
        qtbot.waitUntil(lambda: d.rescan_button.isEnabled(), timeout=3000)
        # Picking New chat… with an existing name must not duplicate the item in Into chat
        monkeypatch.setattr(d, "ask_chat_name", lambda: "Roadmap")
        before = [d.into.itemText(i) for i in range(d.into.count())]
        d.into.setCurrentIndex(d.into.findText("New chat…"))
        after = [d.into.itemText(i) for i in range(d.into.count())]
        assert after == before and d.into.currentText() == "Roadmap"
        ws.shutdown()
