"""Open in terminal: the thread's agent session in Windows Terminal (or a console window) as a normal CLI session."""
import re
import shutil
import subprocess
from pathlib import Path

from agent_panel.store import Agent

SESSION_ID = re.compile(r"^[0-9a-fA-F-]{8,64}$")
# Interactive Antigravity with a conversation, from Docs/thread-tools-probe.md (f): the command line before the id
# (program first). Empty: agy cannot be opened in a terminal.
AGY_TERMINAL: tuple[str, ...] = ()
_CMD_SPECIAL = set('&|<>^%"\r\n')  # `start` goes through cmd.exe: these would be read as commands
_WT_SPECIAL = set(';\r\n')  # wt.exe splits subcommands on `;`


def _safe_dir_arg(project_path: Path) -> str:
    """Avoid a lone trailing backslash (e.g. `E:\\`) which escapes the closing quote on Windows argv."""
    s = str(project_path)
    return s + "." if s.endswith("\\") and not s.endswith("\\\\") else s


def terminal_command(agent: Agent, project_path: Path, session_id: str | None,
                     which=shutil.which) -> list[str] | None:
    """The command line that opens this session in a terminal, or None when it cannot be done safely."""
    if not session_id or not SESSION_ID.match(session_id):
        return None
    if agent == "claude":
        args = ["claude", "--resume", session_id]
    elif AGY_TERMINAL:
        args = [*AGY_TERMINAL, session_id]
    else:
        return None
    path_str = _safe_dir_arg(project_path)
    if which("wt.exe"):
        if _WT_SPECIAL & set(path_str):
            return None
        return ["wt.exe", "-d", path_str, *args]
    if _CMD_SPECIAL & set(path_str):
        return None
    return ["cmd.exe", "/c", "start", "", "/d", path_str, *args]


def open_in_terminal(cmd: list[str]) -> None:
    subprocess.Popen(cmd)  # no shell, no waiting: the terminal lives on its own
