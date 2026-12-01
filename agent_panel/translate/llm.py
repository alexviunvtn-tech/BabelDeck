"""In-process LLM translator (llama-cpp-python on CPU). No server, no port. Formats: Docs/llm-probe-notes.md."""
import ctypes
import os
import re
import sys
import threading
from pathlib import Path
from typing import Literal

from .engine import Lang

Style = Literal["translategemma", "hymt2"]
NAMES = {"ru": "Russian", "en": "English"}
INSTRUCTION = ("Translate from {src} to {dst}. Output only the translation. Keep every token like ZXQ0QXZ exactly as "
               "is. Keep Markdown symbols. Do not translate product names and technical terms from programming, "
               "Unreal Engine and Blender.")
_PREAMBLE = re.compile(r"^\s*(?:here is the translation|here's the translation|translation|перевод)\s*:\s*", re.I)
_QUOTES = {'"': '"', "«": "»", "“": "”", "'": "'"}
_lock = threading.Lock()


def _llama_class(runtime: Path):
    """llama_cpp.Llama bound to the official llama.cpp DLLs in `runtime`: the wheel's own crash on AVX2-only CPUs."""
    # ctranslate2 loads Intel's libiomp5md.dll, llama.cpp loads LLVM's libomp.dll; the second OpenMP aborts the
    # process unless allowed. Safe enough here: the worker runs one translation at a time (Master's decision).
    os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"
    with _lock:
        if "llama_cpp" not in sys.modules:
            os.environ["LLAMA_CPP_LIB_PATH"] = str(runtime)
            import llama_cpp  # noqa: F401  loads llama.dll from LLAMA_CPP_LIB_PATH

            ggml = ctypes.CDLL(str(runtime / "ggml.dll"))
            ggml.ggml_backend_load_all_from_path.argtypes = [ctypes.c_char_p]
            ggml.ggml_backend_load_all_from_path(str(runtime).encode())  # picks the ggml-cpu-* for this CPU
        import llama_cpp

        return llama_cpp.Llama


def build_llm_messages(style: Style, text: str, src: Lang, dst: Lang) -> list[dict]:
    if style == "translategemma":  # official structured content; the template adds its own instruction
        return [{"role": "user", "content": [{"type": "text", "source_lang_code": src, "target_lang_code": dst,
                                              "text": text}]}]
    official = (f"Translate the following text into {NAMES[dst]}. Note that you should only output the translated "
                f"result without any additional explanation:\n\n{text}")
    return [{"role": "user", "content": INSTRUCTION.format(src=NAMES[src], dst=NAMES[dst]) + "\n\n" + official}]


def clean_llm_output(raw: str, source: str) -> str:
    out = _PREAMBLE.sub("", raw.strip(), count=1).strip()
    if "\n\n" not in source:  # the model added an explanation after the translation
        out = out.split("\n\n", 1)[0].strip()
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

    def _load(self):
        if self._llm is None:
            self._llm = _llama_class(self._runtime)(str(self._gguf), n_gpu_layers=0, n_threads=self._threads,
                                                    n_ctx=self._n_ctx, verbose=False)
        return self._llm

    def translate(self, text: str, src: Lang, dst: Lang) -> str:
        if not text.strip():
            return text
        out = self._load().create_chat_completion(
            messages=build_llm_messages(self._style, text, src, dst), temperature=0, repeat_penalty=1.05,
            max_tokens=min(3 * len(text) // 2 + 64, self._n_ctx // 2))
        return clean_llm_output(out["choices"][0]["message"]["content"], text)
