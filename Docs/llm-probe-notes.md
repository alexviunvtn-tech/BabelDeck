# LLM probe notes (Task 0, 2026-12-01)

Machine: Intel Core i7-10750H (AVX2, no AVX-512), CPU only (`n_gpu_layers=0`), 4 threads, `n_ctx=4096`.
Probe: `tools/probe_llm.py <engine>` — three replies from `tests/fixtures/eval/replies_en.txt` (en→ru) and one message
from `messages_ru.txt` (ru→en), masked with the real `protect.mask` (`ZXQ{n}QXZ`), `temperature=0`, `repeat_penalty=1.05`.

## Runtime

- Wheel: `llama-cpp-python==0.3.38`, CPU index `https://abetlen.github.io/llama-cpp-python/whl/cpu`
  (`py3-none-win_amd64`, installed with `--only-binary llama-cpp-python`, no compiler).
- **The wheel's own DLLs crash on this CPU**: `llama_backend_init` → `OSError: [WinError -1073741795] 0xc000001d`
  (illegal instruction). Its CI builds Windows without `GGML_NATIVE=off` (Linux and macOS have it), so `ggml-cpu.dll`
  targets the build runner's CPU.
- **Decision (Master, 2026-12-01):** keep the wheel's Python code, load the official llama.cpp release DLLs of the same
  commit instead: tag `b12651` (= `vendor/llama.cpp` of llama-cpp-python v0.3.38), `llama-b12651-bin-win-cpu-x64.zip`,
  sha256 `b2d794fa…0855d`. `tools/convert_models.py` copies `llama.dll ggml.dll ggml-base.dll mtmd.dll libomp.dll`
  and every `ggml-cpu-*.dll` into `models/llama-cpp-b12651/` and hashes them in `manifest.json`.
- Loading (exactly what works):
  ```python
  os.environ["LLAMA_CPP_LIB_PATH"] = str(models_dir / "llama-cpp-b12651")   # before `import llama_cpp`
  import llama_cpp
  ggml = ctypes.CDLL(str(runtime / "ggml.dll"))
  ggml.ggml_backend_load_all_from_path.argtypes = [ctypes.c_char_p]
  ggml.ggml_backend_load_all_from_path(str(runtime).encode())   # picks ggml-cpu-haswell.dll here
  ```
  Without the `ggml_backend_load_all_from_path` call there is no CPU backend (release DLLs are built with backend DL).
- No compilation anywhere; `.venv` is not modified.

## Hy-MT2 1.8B — loads

- File: `tencent/Hy-MT2-1.8B-GGUF` @ `a0c709d9`, `Hy-MT2-1.8B-Q8_0.gguf` (1.9 GB). The card's "STQ kernel" note does not
  apply to Q8_0: it loads in stock llama.cpp b12651.
- Prompt (official English "Default Translation", no system prompt), via `create_chat_completion`, GGUF chat template:
  ```
  messages = [{"role": "user", "content":
      "Translate the following text into {Russian|English}. Note that you should only output the translated result "
      "without any additional explanation:\n\n{text}"}]
  ```
- The plan's instruction is accepted: prepended as `{instruction}\n\n{official prompt}` in the same user message.
  Output stays clean; wording barely changes.
- Load 0.4 s. en→ru 6.3–7.3 s per phrase (plain), 8.0–9.3 s (with instruction); ru→en 2.7–4.0 s. Peak RAM 2.2 GB.
- Placeholders intact 8/8, no preamble or quotes. Term errors: "unwrapping" → «разархивирование данных»,
  invented «Приоритетный модификатор».

## TranslateGemma 4B — loads

- File: `google/translategemma-4b-it` @ `10042cb0`, converted by llama.cpp `b12651` `convert_hf_to_gguf.py` (f16) →
  release `llama-quantize` `Q4_K_M` → `translategemma-4b-it-Q4_K_M.gguf` (2.5 GB).
- Prompt: the official structured user content; llama-cpp-python renders it with the GGUF's own chat template:
  ```
  messages = [{"role": "user", "content": [{"type": "text", "source_lang_code": "en", "target_lang_code": "ru",
                                            "text": text}]}]
  ```
  The template writes its own fixed instruction ("You are a professional English (en) to Russian (ru) translator…
  Produce only the Russian translation…"). **No separate instruction is possible**: the content must be exactly one
  item with lang codes and text, so the plan's instruction is not added for this style.
- Load 1.7 s. en→ru 6.9–9.1 s per phrase, ru→en 4.0 s. Peak RAM 4.5 GB.
- Placeholders intact 4/4, no preamble. Translated "Subdivision Surface" (a Blender name) and added a clause
  («Чтобы использовать этот модификатор»).

## For Tasks 1–5

- `ENGINES["hymt2"]` file: `Hy-MT2-1.8B-Q8_0.gguf`; `ENGINES["tgemma4b"]`: `translategemma-4b-it-Q4_K_M.gguf`.
  Both also need `llama-cpp-b12651/` (runtime) in `verify_engine`.
- `LlamaTranslator` must load the runtime as above, once per process, before the first `import llama_cpp`.
- Both models stay on the plan.
