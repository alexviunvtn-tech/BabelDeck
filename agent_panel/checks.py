"""Real startup checks shown in the boot splash. None of them raises."""
import shutil
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from agent_panel.agents.models import AgyCatalog
from agent_panel.store import Store
from agent_panel.translate.engine import engine_problem
from agent_panel.translate.engines import ENGINES, chosen_engine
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


def _translator(name: str, store_path: Path, models_dir: Path, pair) -> CheckResult:
    with Store(store_path) as store:
        engine_id = chosen_engine(store, pair)
    problem = engine_problem(models_dir, engine_id)
    if problem is None:
        return CheckResult(name, True, ENGINES[engine_id].label)
    fallback = "using opus-mt" if engine_id != "opus" and engine_problem(models_dir, "opus") is None else         "messages can only be sent as is"
    return CheckResult(name, False, f"{ENGINES[engine_id].label}: {problem}; {fallback}")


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


def _agy_models(path: str | None, catalog) -> CheckResult:
    if not path:
        return CheckResult("ANTIGRAVITY MODELS", False, "agy not found")
    models = (catalog or AgyCatalog(agy_path=lambda: path)).models()
    if not models:
        return CheckResult("ANTIGRAVITY MODELS", False, "agy models returned nothing: Antigravity threads use Default")
    return CheckResult("ANTIGRAVITY MODELS", True, f"{len(models)} found")


def _theme(theme: Theme) -> CheckResult:
    return CheckResult("THEME", True, theme.name + (": " + "; ".join(theme.warnings) if theme.warnings else ""))


def run_checks(store_path: Path, models_dir: Path, theme: Theme,
               which: Callable[[str], str | None] = shutil.which, home: Path | None = None,
               agy_catalog=None) -> Iterator[CheckResult]:
    """agy_catalog: the app passes its shared one, so this check fills the cache the threads then use."""
    home = home or Path.home()

    def agy_path():
        fallback = home / ".gemini" / "bin" / "agy.exe"  # where agy installs itself; often not on PATH
        return which("agy") or (str(fallback) if fallback.is_file() else None)

    steps = [("DATABASE", lambda: _database(store_path)),
             ("TRANSLATOR RU→EN", lambda: _translator("TRANSLATOR RU→EN", store_path, models_dir, ("ru", "en"))),
             ("TRANSLATOR EN→RU", lambda: _translator("TRANSLATOR EN→RU", store_path, models_dir, ("en", "ru"))),
             ("CLAUDE CODE", lambda: _version("CLAUDE CODE", which("claude"))),
             ("ANTIGRAVITY CLI", lambda: _version("ANTIGRAVITY CLI", agy_path())),
             ("ANTIGRAVITY MODELS", lambda: _agy_models(agy_path(), agy_catalog)),
             ("THEME", lambda: _theme(theme))]
    for name, step in steps:
        try:
            yield step()
        except Exception as e:  # a check reports, it never stops the start
            yield CheckResult(name, False, f"{type(e).__name__}: {e}")
