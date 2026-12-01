from pathlib import Path

from agent_panel.terminal import terminal_command

SID = "0b6c1a52-3f0e-4c8e-9a51-2d7f3c9e8a10"
P = Path(r"E:\My Game")


def test_wt_command():
    which = lambda name: r"C:\WindowsApps\wt.exe" if name == "wt.exe" else None
    assert terminal_command("claude", P, SID, which) == ["wt.exe", "-d", str(P), "claude", "--resume", SID]


def test_cmd_fallback_without_wt():
    assert terminal_command("claude", P, SID, lambda name: None) == [
        "cmd.exe", "/c", "start", "", "/d", str(P), "claude", "--resume", SID]


def test_cmd_fallback_refuses_shell_characters():
    assert terminal_command("claude", Path(r"E:\a&calc"), SID, lambda name: None) is None


def test_bad_session_id_gives_none():
    which = lambda name: "wt.exe"
    for sid in (None, "", "abc", "x" * 10, f"{SID} & calc", "../../etc", "0" * 65):
        assert terminal_command("claude", P, sid, which) is None, sid


def test_agy_per_probe():
    # Docs/thread-tools-probe.md (f): see AGY_TERMINAL in agent_panel/terminal.py
    from agent_panel.terminal import AGY_TERMINAL

    got = terminal_command("agy", P, SID, lambda name: "wt.exe")
    assert got == (None if not AGY_TERMINAL else ["wt.exe", "-d", str(P), *AGY_TERMINAL, SID])
