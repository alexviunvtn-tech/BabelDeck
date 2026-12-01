import hashlib
import json
import sys

import pytest

from agent_panel.store import Store
from agent_panel.translate.engines import DEFAULT_ROUTES, make_translator


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "p.db")


def write_models(root, files):
    for rel in files:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(rel.encode())
    manifest = {"files": {rel: hashlib.sha256(rel.encode()).hexdigest() for rel in files}}
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def engine_of(tr, src, dst):
    return type(tr.routes[(src, dst)]).__name__, getattr(tr.routes[(src, dst)], "_dir", None)


def test_default_routes_are_masters_choice():
    assert DEFAULT_ROUTES == {("ru", "en"): "tgemma4b", ("en", "ru"): "tgemma4b"}


def test_make_translator_uses_settings(store, tmp_path):
    store.set_setting("engine_ru_en", "tcbig")
    store.set_setting("engine_en_ru", "hymt2")
    tr, warnings = make_translator(store, tmp_path, installed=["opus", "tcbig", "hymt2"])
    assert warnings == []
    assert engine_of(tr, "ru", "en") == ("CT2Translator", tmp_path / "opus-mt-tc-big-zle-en")
    assert type(tr.routes[("en", "ru")]).__name__ == "LlamaTranslator"
    assert tr.granularity("en", "ru") == "line"


def test_same_llm_engine_shared_by_both_directions(store, tmp_path):
    tr, _ = make_translator(store, tmp_path, installed=["opus", "tgemma4b"])  # defaults: tgemma4b both ways
    assert tr.routes[("ru", "en")] is tr.routes[("en", "ru")]


def test_missing_engine_falls_back_to_opus_with_warning(store, tmp_path):
    store.set_setting("engine_en_ru", "hymt2")
    tr, warnings = make_translator(store, tmp_path, installed=["opus", "tgemma4b"])
    assert engine_of(tr, "en", "ru") == ("CT2Translator", tmp_path / "opus-mt-en-ru")
    assert warnings == ["Engine Hy-MT2 1.8B is not installed for en → ru: using opus-mt."]


def test_missing_llama_package_falls_back(store, tmp_path, monkeypatch):
    write_models(tmp_path, ["opus-mt-ru-en/model.bin", "opus-mt-en-ru/model.bin",
                            "translategemma-4b-it-Q4_K_M.gguf", "llama-cpp-b12651/llama.dll"])
    monkeypatch.setitem(sys.modules, "llama_cpp", None)
    tr, warnings = make_translator(store, tmp_path)
    assert engine_of(tr, "ru", "en")[0] == engine_of(tr, "en", "ru")[0] == "CT2Translator"
    assert len(warnings) == 2 and all("TranslateGemma 4B is not installed" in w for w in warnings)


def test_no_opus_raises(store, tmp_path):
    with pytest.raises(RuntimeError):
        make_translator(store, tmp_path, installed=[])


def test_rebuild_reuses_loaded_engine_and_drops_unused(store, tmp_path):
    built = {}
    first, _ = make_translator(store, tmp_path, installed=["opus", "tgemma4b"], built=built)
    store.set_setting("engine_en_ru", "opus")
    second, _ = make_translator(store, tmp_path, installed=["opus", "tgemma4b"], built=built)
    assert second.routes[("ru", "en")] is first.routes[("ru", "en")]  # TranslateGemma not loaded twice
    store.set_setting("engine_ru_en", "opus")
    make_translator(store, tmp_path, installed=["opus", "tgemma4b"], built=built)
    assert set(built) == {"opus"}  # nothing keeps the unused LLM alive
