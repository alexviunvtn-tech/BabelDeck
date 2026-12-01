import subprocess
from pathlib import Path

from agent_panel.agents.models import (CLAUDE_MODELS, EFFORTS, AgyCatalog, AgyModel, Choice, fix_choice,
                                       parse_agy_models)

FIX = Path(__file__).parent / "fixtures" / "agy"


def test_parse_agy_models_fixture():
    models = parse_agy_models((FIX / "models.txt").read_text(encoding="utf-8"))
    by_slug = {m.slug: m for m in models}
    assert by_slug["gemini-4-neon"] == AgyModel("gemini-4-neon", "Gemini 4 Neon", ("low", "medium", "high", "xhigh"))
    assert by_slug["gemini-4-carbon"].efforts == ("low", "medium", "high")
    assert by_slug["claude-opus-5-5"].label == "Claude Opus 5.5"
    assert by_slug["gemini-pro-orchestrator"] == AgyModel("gemini-pro-orchestrator", "Orchestrator (Carbon)", ())
    assert len(models) == 8  # 20 lines: 5 families with effort suffixes + 3 orchestrators
    assert [m.slug for m in models][:2] == ["gemini-4-neon", "gemini-4-carbon"]  # agy's own order


def test_parse_garbage_returns_empty():
    assert parse_agy_models("") == []
    assert parse_agy_models("error: not logged in\n\n  \n") == []


def _run(calls, stdout="gemini-4-neon-low\tGemini 4 Neon (Low)\n", code=0):
    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, code, stdout, "")
    return run


def test_catalog_caches_and_refreshes():
    calls = []
    cat = AgyCatalog(run=_run(calls), agy_path=lambda: "agy.exe")
    assert [m.slug for m in cat.models()] == ["gemini-4-neon"]
    cat.models()
    assert calls == [["agy.exe", "models"]]
    cat.models(refresh=True)
    assert len(calls) == 2


def test_catalog_error_returns_empty():
    def boom(cmd, **kw):
        raise FileNotFoundError("agy")
    assert AgyCatalog(run=boom, agy_path=lambda: "agy.exe").models() == []
    calls = []
    cat = AgyCatalog(run=_run(calls, code=1), agy_path=lambda: "agy.exe")
    assert cat.models() == []
    cat.models()
    assert len(calls) == 1  # a failure is cached too: the UI thread must not wait for agy again and again
    cat.models(refresh=True)
    assert len(calls) == 2  # Refresh Antigravity models tries again


NEON = AgyModel("gemini-4-neon", "Gemini 4 Neon", ("low", "high"))
ORCH = AgyModel("gemini-pro-orchestrator", "Orchestrator (Carbon)", ())


def test_fix_choice_unknown_agy_model():
    choice, why = fix_choice("agy", Choice("gemini-3-old", "high"), [NEON])
    assert choice == Choice(None, None)
    assert why == "Model gemini-3-old is no longer available: using Default."


def test_fix_choice_unsupported_effort():
    assert fix_choice("agy", Choice("gemini-4-neon", "xhigh"), [NEON]) == (
        Choice("gemini-4-neon", None), "Effort xhigh is not available for gemini-4-neon: using Default.")
    assert fix_choice("agy", Choice("gemini-pro-orchestrator", "low"), [ORCH])[0] == Choice("gemini-pro-orchestrator")
    assert fix_choice("agy", Choice("gemini-4-neon", "low"), [NEON]) == (Choice("gemini-4-neon", "low"), None)
    assert fix_choice("agy", Choice(None, "high"), [NEON]) == (Choice(None, "high"), None)  # `--effort` alone works
    # agy's own default model (gemini-4-neon in the probe) has no "max": only efforts agy lists are kept
    assert fix_choice("agy", Choice(None, "max"), [NEON, ORCH]) == (Choice(), "Effort max is not available: using Default.")


def test_fix_choice_empty_agy_catalog_keeps_choice():
    assert fix_choice("agy", Choice("gemini-4-neon", "low"), []) == (Choice("gemini-4-neon", "low"), None)


def test_fix_choice_claude_full_name_kept():
    assert fix_choice("claude", Choice("claude-opus-5-5", "xhigh"), []) == (Choice("claude-opus-5-5", "xhigh"), None)
    assert fix_choice("claude", Choice("opus", "turbo"), []) == (
        Choice("opus", None), "Effort turbo is not available: using Default.")
    assert "opus" in CLAUDE_MODELS and EFFORTS == ("low", "medium", "high", "xhigh", "max")
