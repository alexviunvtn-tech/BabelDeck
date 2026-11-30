"""Real startup checks shown in the boot splash. None of them raises."""
import shutil
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from agent_panel.translate.engine import verify_models
from agent_panel.ui.theme import Theme


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str


def _database(store_path: Path) -> CheckResult:
    con = sqlite3.connect(store_path)
    try:
        result = con.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        con.close()
    return CheckResult("DATABASE", result == "ok", store_path.name if result == "ok" else result)


def _models(models_dir: Path) -> CheckResult:
    verify_models(models_dir)
    return CheckResult("TRANSLATOR MODELS", True, "opus-mt ru-en, en-ru")


def _version(name: str, path: str | None) -> CheckResult:
    if not path:
        return CheckResult(name, False, "not found in PATH")
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=5,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        return CheckResult(name, False, f"cannot run {path}: {e}")
    text = (out.stdout or out.stderr).strip().splitlines()
    return CheckResult(name, out.returncode == 0, text[0] if text else f"exit code {out.returncode}")


def _theme(theme: Theme) -> CheckResult:
    return CheckResult("THEME", True, theme.name + (": " + "; ".join(theme.warnings) if theme.warnings else ""))


def run_checks(store_path: Path, models_dir: Path, theme: Theme,
               which: Callable[[str], str | None] = shutil.which, home: Path | None = None) -> Iterator[CheckResult]:
    home = home or Path.home()

    def agy_path():
        fallback = home / ".gemini" / "bin" / "agy.exe"  # where agy installs itself; often not on PATH
        return which("agy") or (str(fallback) if fallback.is_file() else None)

    steps = [("DATABASE", lambda: _database(store_path)),
             ("TRANSLATOR MODELS", lambda: _models(models_dir)),
             ("CLAUDE CODE", lambda: _version("CLAUDE CODE", which("claude"))),
             ("ANTIGRAVITY CLI", lambda: _version("ANTIGRAVITY CLI", agy_path())),
             ("THEME", lambda: _theme(theme))]
    for name, step in steps:
        try:
            yield step()
        except Exception as e:  # a check reports, it never stops the start
            yield CheckResult(name, False, f"{type(e).__name__}: {e}")
