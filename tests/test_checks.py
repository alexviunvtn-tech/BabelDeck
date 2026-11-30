import hashlib
import json
import sys
from pathlib import Path

from agent_panel.checks import CheckResult, run_checks
from agent_panel.store import Store
from agent_panel.ui.theme import load_theme

NAMES = ["DATABASE", "TRANSLATOR MODELS", "CLAUDE CODE", "ANTIGRAVITY CLI", "THEME"]


def good_models(root: Path) -> Path:
    (root / "m").mkdir()
    (root / "m" / "a.bin").write_bytes(b"x")
    (root / "m" / "manifest.json").write_text(json.dumps({"files": {"a.bin": hashlib.sha256(b"x").hexdigest()}}))
    return root / "m"


def by_name(results):
    return {r.name: r for r in results}


def test_all_ok_with_fakes(tmp_path):
    Store(tmp_path / "p.db")
    results = list(run_checks(tmp_path / "p.db", good_models(tmp_path), load_theme("default"),
                              which=lambda name: sys.executable, home=tmp_path))
    assert [r.name for r in results] == NAMES
    assert all(isinstance(r, CheckResult) and r.ok for r in results), results
    assert "Python" in by_name(results)["CLAUDE CODE"].detail  # the fake binary's --version output


def test_missing_cli_reports_fail(tmp_path):
    Store(tmp_path / "p.db")
    r = by_name(run_checks(tmp_path / "p.db", good_models(tmp_path), load_theme("default"),
                           which=lambda name: None, home=tmp_path))
    assert not r["CLAUDE CODE"].ok and "not found" in r["CLAUDE CODE"].detail
    assert not r["ANTIGRAVITY CLI"].ok


def test_agy_found_in_gemini_bin(tmp_path):
    (tmp_path / ".gemini" / "bin").mkdir(parents=True)
    agy = tmp_path / ".gemini" / "bin" / "agy.exe"
    agy.write_bytes(b"")
    calls = []

    def which(name):
        calls.append(name)
        return None

    r = by_name(run_checks(tmp_path / "p.db", tmp_path, load_theme("default"), which=which, home=tmp_path))
    assert str(agy) in r["ANTIGRAVITY CLI"].detail  # found there; this empty file cannot run, the detail says where


def test_check_never_raises(tmp_path):
    (tmp_path / "p.db").write_bytes(b"this is not a database" * 100)

    def which(name):
        raise OSError("boom")

    r = by_name(run_checks(tmp_path / "p.db", tmp_path / "no-models", load_theme("default"), which=which,
                           home=tmp_path))
    assert list(r) == NAMES
    assert not r["DATABASE"].ok and not r["TRANSLATOR MODELS"].ok and not r["CLAUDE CODE"].ok


def test_theme_warnings_are_ok_with_detail(tmp_path):
    theme = load_theme("default")
    theme.warnings.append("missing icon send.svg, taken from default")
    r = by_name(run_checks(tmp_path / "p.db", tmp_path, theme, which=lambda n: None, home=tmp_path))
    assert r["THEME"].ok and "send.svg" in r["THEME"].detail
