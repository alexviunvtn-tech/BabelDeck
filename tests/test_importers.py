import builtins
import json
import os
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from agent_panel.importers.claude import BROKEN, claude_roots, find_claude, read_claude

FIXTURE = Path(__file__).parent / "fixtures" / "import" / "claude" / "three_turns.jsonl"
SID = "285ff03e-0e4c-4d20-a48b-63a175eee946"


def install(tmp_path, lines=None) -> Path:
    """A config dir holding the probe session (optionally with other lines)."""
    root = tmp_path / "cfg"
    folder = root / "projects" / "E--Slack--probe"
    folder.mkdir(parents=True)
    if lines is None:
        shutil.copy(FIXTURE, folder / f"{SID}.jsonl")
    else:
        (folder / f"{SID}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return root


def fixture_lines() -> list[str]:
    return FIXTURE.read_text(encoding="utf-8").splitlines()


def one(root):
    [s] = find_claude([root], datetime.now() + timedelta(hours=1))
    return s


def test_claude_find_title_folder_count(tmp_path):
    s = one(install(tmp_path))
    assert (s.agent, s.session_id, s.title) == ("claude", SID, "Kiwi word memory")
    assert s.folder == Path(r"E:\Slack\.probe")
    assert s.message_count == 7 and not s.may_be_open
    assert s.path.name == f"{SID}.jsonl"


def test_claude_read_roles_and_tools(tmp_path):
    messages, note = read_claude(one(install(tmp_path)))
    assert note is None
    assert [m.role for m in messages] == ["user", "agent", "user", "tool", "agent", "user", "agent"]
    assert messages[0].text.startswith("Remember the word kiwi") and messages[0].at == "2026-12-01T10:31:44.406Z"
    assert messages[1].text == "ok"
    assert messages[3].text.startswith("Read: ") and messages[3].text.endswith("note.txt")
    assert messages[5].text.startswith("Отвечай по-русски")  # tool_result and thinking are not messages


def test_claude_skips_meta_sidechain_results(tmp_path):
    base = json.loads(next(l for l in fixture_lines() if '"type": "user"' in l))

    def user(content, **flags):
        return json.dumps({**base, **flags, "message": {"role": "user", "content": content}}, ensure_ascii=False)

    extra = [user("meta text", isMeta=True), user("side text", isSidechain=True),
             user("<command-name>/clear</command-name>"),
             user([{"type": "image", "source": {}}, {"type": "text", "text": "look"}])]
    messages, _ = read_claude(one(install(tmp_path, fixture_lines() + extra)))
    texts = [m.text for m in messages]
    assert not any("meta text" in t or "side text" in t or "command-name" in t for t in texts)
    assert texts[-1] == "[image]\nlook"


def test_claude_broken_lines_skipped_with_notice(tmp_path):
    lines = fixture_lines()
    last_user = next(l for l in lines if '"type": "user"' in l)
    broken = lines[:5] + ["not json {"] + lines[5:] + [last_user[: len(last_user) // 2]]  # cut mid-write
    s = one(install(tmp_path, broken))
    messages, note = read_claude(s)
    assert len(messages) == 7 and s.message_count == 7
    assert note == BROKEN == "Some lines of this session could not be read."


def test_claude_limit_keeps_last_and_notice(tmp_path):
    messages, note = read_claude(one(install(tmp_path)), limit=3)
    assert [m.role for m in messages] == ["agent", "user", "agent"]
    assert note == "Only the last 3 messages were imported."


def test_may_be_open_by_mtime(tmp_path):
    root = install(tmp_path)
    path = next((root / "projects").rglob("*.jsonl"))
    now = datetime(2026, 12, 1, 12, 0)
    os.utime(path, (now.timestamp() - 30,) * 2)
    [s] = find_claude([root], now)
    assert s.may_be_open and s.updated_at == now - timedelta(seconds=30)
    os.utime(path, (now.timestamp() - 600,) * 2)
    assert not find_claude([root], now)[0].may_be_open


def test_claude_config_dir_env():
    assert claude_roots({"CLAUDE_CONFIG_DIR": r"D:\cfg"}) == [Path(r"D:\cfg")]
    assert claude_roots({}) == [Path.home() / ".claude"]


def test_importers_open_read_only(tmp_path, monkeypatch):
    root = install(tmp_path)
    modes = []
    real_open = builtins.open

    def spy(file, mode="r", *args, **kwargs):
        modes.append(mode)
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    read_claude(one(root))
    assert modes and set(modes) == {"r"}


def test_claude_skips_sessions_without_messages(tmp_path):
    root = install(tmp_path, [l for l in fixture_lines() if '"type": "ai-title"' in l])
    assert find_claude([root], datetime.now()) == []


def test_claude_folder_is_the_first_cwd(tmp_path):
    base = json.loads(next(l for l in fixture_lines() if '"type": "user"' in l))
    later = json.dumps({**base, "cwd": r"E:\Slack\.probe\Source", "message": {"role": "user", "content": "go on"}})
    assert one(install(tmp_path, fixture_lines() + [later])).folder == Path(r"E:\Slack\.probe")  # the agent ran cd


def test_claude_odd_lines_counted_as_bad(tmp_path):
    base = json.loads(next(l for l in fixture_lines() if '"type": "user"' in l))
    odd = [json.dumps({**base, "message": "hello"}),
           json.dumps({**base, "message": {"role": "user", "content": [{"type": "text", "text": None}]}}),
           json.dumps(["a list"])]
    s = one(install(tmp_path, fixture_lines() + odd))
    messages, note = read_claude(s)
    assert len(messages) == 7 and note == BROKEN


def test_claude_one_bad_file_does_not_hide_others(tmp_path, monkeypatch):
    root = install(tmp_path)
    (root / "projects" / "E--Other").mkdir()
    (root / "projects" / "E--Other" / "x.jsonl").write_text("{}", encoding="utf-8")
    import agent_panel.importers.claude as claude
    real = claude._parse
    monkeypatch.setattr(claude, "_parse", lambda p: (_ for _ in ()).throw(ValueError("odd")) if p.stem == "x" else real(p))
    assert [s.session_id for s in find_claude([root], datetime.now())] == [SID]
