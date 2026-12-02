import hashlib
import importlib.util
import json
import os
import sys
import threading
from pathlib import Path
from typing import Literal, Protocol

_CACHE_LOCK = threading.Lock()

Lang = Literal["ru", "en"]
Granularity = Literal["sentence", "line"]


class Translator(Protocol):
    def translate(self, text: str, src: Lang, dst: Lang) -> str:
        """Translate one segment. No masking here: the pipeline does it."""
        ...


def ct2_tokens(pieces: list[str], target_token: str | None) -> list[str]:
    """Marian input: optional target-language token (tc-big en->zle needs ">>rus<<"), pieces, end token."""
    return ([target_token] if target_token else []) + pieces + ["</s>"]


class CT2Translator(Translator):
    """One opus-mt direction via CTranslate2 + sentencepiece, loaded lazily on first use."""

    granularity: Granularity = "sentence"  # opus-mt drops sentences when given several at once

    def __init__(self, model_dir: Path, target_token: str | None = None, device: str = "cpu", threads: int = 4):
        self._dir, self._token, self._device, self._threads = model_dir, target_token, device, threads
        self._loaded = None

    def _load(self):
        if self._loaded is None:
            os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
            import ctranslate2
            import sentencepiece as spm

            model = ctranslate2.Translator(str(self._dir), device=self._device, intra_threads=self._threads)
            sp_src = spm.SentencePieceProcessor(model_file=str(self._dir / "source.spm"))
            sp_dst = spm.SentencePieceProcessor(model_file=str(self._dir / "target.spm"))
            self._loaded = (model, sp_src, sp_dst)
        return self._loaded

    def translate(self, text: str, src: Lang, dst: Lang) -> str:
        if not text.strip():
            return text
        model, sp_src, sp_dst = self._load()
        tokens = ct2_tokens(sp_src.encode(text, out_type=str), self._token)
        result = model.translate_batch([tokens], beam_size=4, max_decoding_length=512)
        return sp_dst.decode(result[0].hypotheses[0])


class ModelIntegrityError(Exception):
    def __init__(self, path):
        super().__init__(f"model file missing or changed: {path}")
        self.path = path


def _check_files(models_dir: Path, files: dict[str, str]) -> None:
    """Each file must exist and match its manifest digest. Digests are cached in models/.hash-cache.json by
    size and mtime: hashing the LLM models takes seconds on every start otherwise."""
    # shortcut: a same-size edit that also restores mtime is missed; whoever can do that can edit manifest.json too
    cache_path = models_dir / ".hash-cache.json"
    with _CACHE_LOCK:
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
            cache = cache if isinstance(cache, dict) else {}
        except (OSError, ValueError):
            cache = {}
        changed = False
        try:
            for rel, digest in files.items():
                path = models_dir / rel
                if not path.is_file():
                    raise ModelIntegrityError(path)
                st = path.stat()
                key = f"{rel}|{st.st_size}|{st.st_mtime_ns}"
                if key not in cache:
                    cache[key], changed = _hash_file(path), True
                if cache[key] != digest:
                    raise ModelIntegrityError(path)
        finally:
            if changed:
                tmp = cache_path.with_name(f".hash-cache.{os.getpid()}.{threading.get_ident()}.tmp")
                try:
                    tmp.write_text(json.dumps(cache), encoding="utf-8")
                    os.replace(tmp, cache_path)
                except OSError:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass  # no cache: the next start hashes again


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_models(models_dir: Path) -> None:
    manifest = models_dir / "manifest.json"
    try:
        files = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ModelIntegrityError(manifest) from None
    _check_files(models_dir, files)


def _llama_available() -> bool:
    # find_spec, not import: importing llama_cpp now would bind it to the wheel's DLLs (see translate/llm.py)
    if "llama_cpp" in sys.modules:
        return sys.modules["llama_cpp"] is not None
    return importlib.util.find_spec("llama_cpp") is not None


def verify_engine(models_dir: Path, engine_id: str) -> None:
    """Check only this engine's files (its folders/.gguf, plus the llama.cpp runtime for LLM engines)."""
    from .engines import ENGINES, LLAMA_RUNTIME

    spec = ENGINES[engine_id]
    names = set(spec.dirs.values()) | ({LLAMA_RUNTIME} if spec.kind == "llama" else set())
    manifest = models_dir / "manifest.json"
    try:
        files = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ModelIntegrityError(manifest) from None
    for name in sorted(names):
        mine = {rel: d for rel, d in files.items() if rel == name or rel.startswith(name + "/")}
        if not mine:
            raise ModelIntegrityError(models_dir / name)
        _check_files(models_dir, mine)


def engine_problem(models_dir: Path, engine_id: str) -> str | None:
    """Why this engine cannot run, or None."""
    from .engines import ENGINES

    if ENGINES[engine_id].kind == "llama" and not _llama_available():
        return "llama-cpp-python is not installed (pip install -e .[llm])"
    try:
        verify_engine(models_dir, engine_id)
    except ModelIntegrityError as e:
        return str(e)
    return None


def installed_engines(models_dir: Path) -> list[str]:
    from .engines import ENGINES

    return [e for e in ENGINES if engine_problem(models_dir, e) is None]
