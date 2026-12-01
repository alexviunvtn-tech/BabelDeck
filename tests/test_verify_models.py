import hashlib
import json
import sys

import pytest

from agent_panel.translate.engine import ModelIntegrityError, verify_models


def make_models(root):
    f = root / "a" / "model.bin"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"weights")
    manifest = {"files": {"a/model.bin": hashlib.sha256(b"weights").hexdigest()}}
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_verify_ok(tmp_path):
    make_models(tmp_path)
    verify_models(tmp_path)  # no raise


def test_verify_tampered(tmp_path):
    make_models(tmp_path)
    (tmp_path / "a" / "model.bin").write_bytes(b"x")
    with pytest.raises(ModelIntegrityError):
        verify_models(tmp_path)


def test_verify_missing_manifest(tmp_path):
    with pytest.raises(ModelIntegrityError):
        verify_models(tmp_path)


def test_verify_missing_file(tmp_path):
    make_models(tmp_path)
    (tmp_path / "a" / "model.bin").unlink()
    with pytest.raises(ModelIntegrityError):
        verify_models(tmp_path)


def make_engines(root):
    files = {"opus-mt-ru-en/model.bin": b"o1", "opus-mt-en-ru/model.bin": b"o2",
             "opus-mt-tc-big-zle-en/model.bin": b"t1", "opus-mt-tc-big-en-zle/model.bin": b"t2",
             "Hy-MT2-1.8B-Q8_0.gguf": b"h", "llama-cpp-b12651/llama.dll": b"d"}
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    manifest = {"files": {rel: hashlib.sha256(data).hexdigest() for rel, data in files.items()}}
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_verify_engine_only_checks_its_files(tmp_path):
    from agent_panel.translate.engine import verify_engine
    make_engines(tmp_path)
    (tmp_path / "opus-mt-tc-big-en-zle" / "model.bin").write_bytes(b"broken")
    verify_engine(tmp_path, "opus")  # no raise
    with pytest.raises(ModelIntegrityError):
        verify_engine(tmp_path, "tcbig")


def test_verify_engine_not_in_manifest(tmp_path):
    from agent_panel.translate.engine import verify_engine
    make_engines(tmp_path)
    with pytest.raises(ModelIntegrityError):
        verify_engine(tmp_path, "tgemma4b")


def test_llama_engine_needs_runtime(tmp_path):
    from agent_panel.translate.engine import verify_engine
    make_engines(tmp_path)
    (tmp_path / "llama-cpp-b12651" / "llama.dll").unlink()
    with pytest.raises(ModelIntegrityError):
        verify_engine(tmp_path, "hymt2")


def test_installed_engines(tmp_path, monkeypatch):
    import types
    from agent_panel.translate.engine import installed_engines
    make_engines(tmp_path)
    monkeypatch.setitem(sys.modules, "llama_cpp", types.ModuleType("llama_cpp"))
    assert installed_engines(tmp_path) == ["opus", "tcbig", "hymt2"]


def test_installed_engines_skips_llama_without_package(tmp_path, monkeypatch):
    from agent_panel.translate.engine import installed_engines
    make_engines(tmp_path)
    monkeypatch.setitem(sys.modules, "llama_cpp", None)  # import llama_cpp -> ImportError
    assert installed_engines(tmp_path) == ["opus", "tcbig"]


def test_file_hashed_once_per_run(tmp_path, monkeypatch):
    from agent_panel.translate import engine
    make_engines(tmp_path)
    calls = []
    real = engine._hash_file
    monkeypatch.setattr(engine, "_hash_file", lambda p: calls.append(p) or real(p))
    engine.installed_engines(tmp_path)
    n = len(calls)
    engine.installed_engines(tmp_path)
    assert len(calls) == n


def test_changed_file_rehashed(tmp_path):
    make_engines(tmp_path)
    from agent_panel.translate.engine import verify_engine
    verify_engine(tmp_path, "opus")
    (tmp_path / "opus-mt-ru-en" / "model.bin").write_bytes(b"other content")
    with pytest.raises(ModelIntegrityError):
        verify_engine(tmp_path, "opus")


def test_hash_cache_survives_restart(tmp_path, monkeypatch):
    from agent_panel.translate import engine
    make_engines(tmp_path)
    engine.verify_engine(tmp_path, "opus")
    monkeypatch.setattr(engine, "_HASHES", {}, raising=False)  # a new run: nothing in memory
    monkeypatch.setattr(engine, "_hash_file", lambda p: pytest.fail(f"rehashed {p}"))
    engine.verify_engine(tmp_path, "opus")  # size and mtime unchanged: digest from models/.hash-cache.json


def test_broken_hash_cache_ignored(tmp_path):
    from agent_panel.translate.engine import verify_engine
    make_engines(tmp_path)
    (tmp_path / ".hash-cache.json").write_text("not json", encoding="utf-8")
    verify_engine(tmp_path, "opus")  # no raise
