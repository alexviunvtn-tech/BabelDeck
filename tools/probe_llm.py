"""Task 0 probe: does a GGUF translator load in the stock llama-cpp-python wheel, and how fast is it?

Run in the app venv after `tools/convert_models.py --engine <id>`:
    .venv\\Scripts\\python tools\\probe_llm.py hymt2
    .venv\\Scripts\\python tools\\probe_llm.py tgemma4b
Prints the GGUF chat template, then for three phrases: raw output, placeholders intact, ms. Then peak RAM.
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from agent_panel.translate import protect  # noqa: E402
from convert_models import HYMT2, LLAMA_RUNTIME, MODELS, TGEMMA  # noqa: E402
from eval_translation import EVAL, items  # noqa: E402

NAMES = {"ru": "Russian", "en": "English"}
INSTRUCTION = ("Translate from {src} to {dst}. Output only the translation. Keep every token like ZXQ0QXZ exactly "
               "as is. Keep Markdown symbols. Do not translate product names and technical terms from programming, "
               "Unreal Engine and Blender.")


def hymt2_plain(text, src, dst):  # official English "Default Translation" prompt, no system prompt
    return [{"role": "user", "content": f"Translate the following text into {NAMES[dst]}. Note that you should "
                                        f"only output the translated result without any additional explanation:"
                                        f"\n\n{text}"}]


def hymt2_instr(text, src, dst):  # the plan's instruction in front of the official prompt
    return [{"role": "user", "content": INSTRUCTION.format(src=NAMES[src], dst=NAMES[dst]) + "\n\n"
             + hymt2_plain(text, src, dst)[0]["content"]}]


def tgemma(text, src, dst):  # official structured user content; the model accepts no free-form instruction
    return [{"role": "user", "content": [{"type": "text", "source_lang_code": src, "target_lang_code": dst,
                                          "text": text}]}]


MODELS_BY_ID = {"hymt2": (HYMT2[2], {"plain": hymt2_plain, "instr": hymt2_instr}),
                "tgemma4b": (TGEMMA[2], {"structured": tgemma})}


def peak_ram_mb() -> int:
    class PMC(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD)] + [
            (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                           "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                           "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    pmc = PMC(cb=ctypes.sizeof(PMC))
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wt.HANDLE
    k32.K32GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD]
    k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return pmc.PeakWorkingSetSize >> 20


def load_llama_runtime():
    """Official llama.cpp DLLs from models/ instead of the wheel's (those crash on AVX2-only CPUs)."""
    runtime = str(MODELS / LLAMA_RUNTIME)
    os.environ["LLAMA_CPP_LIB_PATH"] = runtime
    import llama_cpp

    ggml = ctypes.CDLL(os.path.join(runtime, "ggml.dll"))
    ggml.ggml_backend_load_all_from_path.argtypes = [ctypes.c_char_p]
    ggml.ggml_backend_load_all_from_path(runtime.encode())
    return llama_cpp


def main() -> int:
    llama_cpp = load_llama_runtime()

    model_id = sys.argv[1] if len(sys.argv) > 1 else sys.exit("usage: probe_llm.py hymt2|tgemma4b")
    gguf, styles = MODELS_BY_ID[model_id]
    print(f"llama-cpp-python {llama_cpp.__version__}, model {gguf}")
    t0 = time.perf_counter()
    llm = llama_cpp.Llama(str(MODELS / gguf), n_gpu_layers=0, n_threads=4, n_ctx=4096, verbose=False)
    print(f"loaded in {time.perf_counter() - t0:.1f} s")
    print("--- chat template ---\n" + llm.metadata.get("tokenizer.chat_template", "(none)") + "\n---")
    cases = [(t, "en", "ru") for t in items(EVAL / "replies_en.txt")[:3]] + \
            [(t, "ru", "en") for t in items(EVAL / "messages_ru.txt")[:1]]
    for style, build in styles.items():
        for text, src, dst in cases:
            masked, table = protect.mask(text)
            t0 = time.perf_counter()
            out = llm.create_chat_completion(messages=build(masked, src, dst), temperature=0, repeat_penalty=1.05,
                                             max_tokens=min(3 * len(masked) // 2 + 64, 2048))
            ms = round((time.perf_counter() - t0) * 1000)
            raw = out["choices"][0]["message"]["content"]
            try:
                protect.unmask(raw, table)
                intact = "yes"
            except protect.PlaceholderError as e:
                intact = f"NO, lost {e.missing}"
            print(f"\n[{style}] {src}->{dst}  {ms} ms  placeholders intact: {intact}\nIN:  {masked}\nOUT: {raw!r}")
    print(f"\npeak RAM: {peak_ram_mb()} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
