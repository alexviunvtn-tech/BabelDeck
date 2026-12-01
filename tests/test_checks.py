import hashlib
import json
import sys
from pathlib import Path

from agent_panel.agents.models import AgyModel
from agent_panel.checks import CheckResult, run_checks
from agent_panel.store import Store
from agent_panel.ui.theme import load_theme

NAMES = ["DATABASE", "TRANSLATOR RU→EN", "TRANSLATOR EN→RU", "CLAUDE CODE", "ANTIGRAVITY CLI", "ANTIGRAVITY MODELS",
         "THEME"]


def good_models(root: Path, files=("opus-mt-ru-en/model.bin", "opus-mt-en-ru/model.bin")) -> Path:
    """opus-mt for both directions, chosen in the settings of the store at root/p.db."""
    for rel in files:
        (root / "m" / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / "m" / rel).write_bytes(b"x")
    digests = {rel: hashlib.sha256(b"x").hexdigest() for rel in files}
    (root / "m" / "manifest.json").write_text(json.dumps({"files": digests}))
    store = Store(root / "p.db")
    store.set_setting("engine_ru_en", "opus")
    store.set_setting("engine_en_ru", "opus")
    return root / "m"


class FakeCatalog:
    def __init__(self, models):
        self.list = models

    def models(self, refresh=False):
        return self.list


NEON = AgyModel("gemini-4-neon", "Gemini 4 Neon", ("low",))


def by_name(results):
    return {r.name: r for r in results}


def test_all_ok_with_fakes(tmp_path):
    Store(tmp_path / "p.db")
    results = list(run_checks(tmp_path / "p.db", good_models(tmp_path), load_theme("default"),
                              which=lambda name: sys.executable, home=tmp_path, agy_catalog=FakeCatalog([NEON])))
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
    assert not r["DATABASE"].ok and not r["TRANSLATOR RU→EN"].ok and not r["CLAUDE CODE"].ok


def test_theme_warnings_are_ok_with_detail(tmp_path):
    theme = load_theme("default")
    theme.warnings.append("missing icon send.svg, taken from default")
    r = by_name(run_checks(tmp_path / "p.db", tmp_path, theme, which=lambda n: None, home=tmp_path))
    assert r["THEME"].ok and "send.svg" in r["THEME"].detail


def test_checks_report_engine_per_direction(tmp_path):
    models = good_models(tmp_path, ("opus-mt-ru-en/model.bin", "opus-mt-en-ru/model.bin",
                                    "opus-mt-tc-big-en-zle/model.bin", "opus-mt-tc-big-zle-en/model.bin"))
    Store(tmp_path / "p.db").set_setting("engine_en_ru", "tcbig")
    Store(tmp_path / "p.db").set_setting("engine_ru_en", "hymt2")  # not installed
    r = by_name(run_checks(tmp_path / "p.db", models, load_theme("default"), which=lambda n: None, home=tmp_path))
    assert r["TRANSLATOR EN→RU"].ok and r["TRANSLATOR EN→RU"].detail == "opus-mt tc-big"
    assert not r["TRANSLATOR RU→EN"].ok
    assert r["TRANSLATOR RU→EN"].detail.startswith("Hy-MT2 1.8B: ") and r["TRANSLATOR RU→EN"].detail.endswith(
        "using opus-mt")


def test_check_reports_agy_models(tmp_path):
    def check(catalog, which=lambda n: sys.executable):
        return by_name(run_checks(tmp_path / "p.db", tmp_path, load_theme("default"), which=which, home=tmp_path,
                                  agy_catalog=catalog))["ANTIGRAVITY MODELS"]

    r = check(FakeCatalog([NEON, AgyModel("gemini-pro-orchestrator", "Orchestrator", ())]))
    assert r.ok and r.detail == "2 found"
    r = check(FakeCatalog([]))
    assert not r.ok and "agy models returned nothing" in r.detail
    r = check(FakeCatalog([NEON]), which=lambda n: None)
    assert not r.ok and "not found" in r.detail
