"""In-process LLM translator (llama-cpp-python on CPU). No server, no port. Formats: Docs/llm-probe-notes.md."""
import ctypes
import os
import re
import sys
import threading
from pathlib import Path
from typing import Literal

from .engine import Lang
from .protect import placeholder_re

Style = Literal["translategemma", "hymt2"]
NAMES = {"ru": "Russian", "en": "English"}
INSTRUCTION = ("Translate from {src} to {dst}. Output only the translation. Keep every token like ZXQ0QXZ exactly as "
               "is. Keep Markdown symbols. Do not translate product names and technical terms from programming, "
               "Unreal Engine and Blender.")
_PREAMBLE = re.compile(r"^\s*(?:here is the translation|here's the translation|translation|перевод)\s*:\s*", re.I)
_CHATTER = re.compile(r"^\s*(?:\(|\*?(?:note|notes|explanation|translator'?s note|примечание|пояснение)\b)", re.I)
_QUOTES = {'"': '"', "«": "»", "“": "”", "'": "'"}
_CYRILLIC, _LATIN = re.compile(r"[А-Яа-яЁё]"), re.compile(r"[A-Za-z]")
_lock = threading.Lock()
_backends_loaded = False


def _llama_class(runtime: Path):
    """llama_cpp.Llama bound to the official llama.cpp DLLs in `runtime`: the wheel's own crash on AVX2-only CPUs."""
    # ctranslate2 loads Intel's libiomp5md.dll, llama.cpp loads LLVM's libomp.dll; the second OpenMP aborts the
    # process unless allowed. Safe enough here: the worker runs one translation at a time (Master's decision).
    os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"
    global _backends_loaded
    with _lock:
        if "llama_cpp" not in sys.modules:
            os.environ["LLAMA_CPP_LIB_PATH"] = str(runtime)
        import llama_cpp  # first import loads llama.dll from LLAMA_CPP_LIB_PATH

        if not _backends_loaded:  # a flag, not sys.modules: a failed backend load is retried, not skipped
            ggml = ctypes.CDLL(str(runtime / "ggml.dll"))
            ggml.ggml_backend_load_all_from_path.argtypes = [ctypes.c_char_p]
            ggml.ggml_backend_load_all_from_path(str(runtime).encode())  # picks the ggml-cpu-* for this CPU
            _backends_loaded = True
        return llama_cpp.Llama


def build_llm_messages(style: Style, text: str, src: Lang, dst: Lang) -> list[dict]:
    if style == "translategemma":  # official structured content; the template adds its own instruction
        return [{"role": "user", "content": [{"type": "text", "source_lang_code": src, "target_lang_code": dst,
                                              "text": text}]}]
    official = (f"Translate the following text into {NAMES[dst]}. Note that you should only output the translated "
                f"result without any additional explanation:\n\n{text}")
    return [{"role": "user", "content": INSTRUCTION.format(src=NAMES[src], dst=NAMES[dst]) + "\n\n" + official}]


def _is_chatter(paragraph: str, source: str, dst: Lang | None = None) -> bool:
    """A note, or a paragraph with no letter of the target language (an echo or a remark in the source language)."""
    if dst is not None:
        target = _CYRILLIC if dst == "ru" else _LATIN
    else:
        target = _LATIN if _CYRILLIC.search(source) else _CYRILLIC
    return bool(_CHATTER.match(paragraph) or not target.search(placeholder_re().sub("", paragraph)))


def clean_llm_output(raw: str, source: str, dst: Lang | None = None) -> str:
    out = raw.strip()
    if not _PREAMBLE.match(source):
        out = _PREAMBLE.sub("", out, count=1).strip()
    if "\n\n" not in source:  # the source is one line: extra paragraphs are its parts, or a note to drop
        paragraphs = [p.strip() for p in out.split("\n\n") if p.strip()]
        keep = next((i for i, p in enumerate(paragraphs) if i and _is_chatter(p, source, dst)), len(paragraphs))
        out = " ".join(paragraphs[:keep])
    src = source.strip()
    if len(out) >= 2 and out[0] in _QUOTES and out[-1] == _QUOTES[out[0]] and not (src and src[0] in _QUOTES):
        inner = out[1:-1]
        if out[0] not in inner and _QUOTES[out[0]] not in inner:
            out = inner.strip()
    return out


class LlamaTranslator:
    granularity = "line"

    def __init__(self, gguf: Path, style: Style, threads: int = 4, n_ctx: int = 4096):
        from .engines import LLAMA_RUNTIME

        self._gguf, self._style, self._threads, self._n_ctx = gguf, style, threads, n_ctx
        self._runtime = gguf.parent / LLAMA_RUNTIME
        self._llm = None
        self._error: str | None = None

    def _load(self):
        if self._error:  # loading takes seconds: a broken model fails every next job at once
            raise RuntimeError(self._error)
        if self._llm is None:
            try:
                self._llm = _llama_class(self._runtime)(str(self._gguf), n_gpu_layers=0, n_threads=self._threads,
                                                        n_ctx=self._n_ctx, verbose=False)
            except Exception as e:
                self._error = f"Cannot load {self._gguf.name}: {e}. Choose another engine in Settings."
                raise RuntimeError(self._error) from e
        return self._llm

    def translate(self, text: str, src: Lang, dst: Lang) -> str:
        if not text.strip():
            return text
        out = self._load().create_chat_completion(
            messages=build_llm_messages(self._style, text, src, dst), temperature=0, repeat_penalty=1.05,
            max_tokens=min(3 * len(text) // 2 + 64, self._n_ctx // 2))
        choice = out["choices"][0]
        if choice.get("finish_reason") == "length":  # cut off or looping: never deliver half a translation
            raise RuntimeError("The translation did not finish (too long or repeating).")
        return clean_llm_output(choice["message"]["content"], text, dst)
