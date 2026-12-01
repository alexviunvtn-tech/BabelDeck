# Движки перевода: сравнение и выбор в Settings — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Добавить к opus-mt три движка перевода: opus-mt tc-big, TranslateGemma 4B и Hy-MT2-1.8B. Сравнить их на тех же фразах, что и в `Docs/translation-eval.md`. Дать Master выбирать движок в **Settings** отдельно для каждого направления: свои сообщения (ru → en) и ответы агентов (en → ru).

**Architecture:** Каждый движок — объект с контрактом `Translator` для одного направления. `RoutedTranslator` выбирает движок по паре языков и подменяется на лету из Settings: текущая задача доходит на старом движке, следующая идёт на новом. Движки CTranslate2 (opus, tc-big) работают как сейчас. LLM-движки работают через `llama-cpp-python` внутри процесса пульта: без сервера, без порта, на CPU.

**Tech Stack:** как сейчас + `llama-cpp-python` как **необязательная** зависимость (`pip install -e .[llm]`). Без неё пульт работает только с opus и tc-big.

**Spec:** решения Master в чате 2026-12-01:
- делаем только пункты 2 и 3: сравнение моделей и выбор движка по направлению в Settings;
- глоссарий терминов **не делаем**;
- «в настройках можно переключать модели» — переключение в **Settings**, без правки файлов.

Остальное — `Docs/2026-11-30-agent-panel-design.md`, раздел 5.2: запасной движок работает внутри процесса, Ollama и любой локальный сервер запрещены.

## Global Constraints

- Все Global Constraints из `Docs/2026-11-30-agent-panel-roadmap.md` и `Docs/2026-11-30-babeldeck-team-plan.md` действуют. Главное: в коде `agent_panel/` ни одного сетевого сокета. `llama_cpp.server` не импортируется и не запускается; `tests/test_security_rules.py` остаётся зелёным, в его список запретов добавить `llama_cpp.server`.
- LLM-движки работают на CPU: `n_gpu_layers=0`, видеопамять остаётся Unreal Engine.
- Модели берутся только у их авторов: Helsinki-NLP (tc-big), Google (`google/translategemma-4b-it`), Tencent (`tencent/Hy-MT2-1.8B-GGUF`). Чужие готовые конвертации и GGUF от третьих лиц не используются. TranslateGemma конвертируется в GGUF самостоятельно, скриптами llama.cpp в отдельном окружении `tools\.venv-convert`.
- Всё скачивание — только в `tools/convert_models.py`, как сейчас. Хэши всех файлов в `models/manifest.json`, проверка при запуске.
- Токен Hugging Face (TranslateGemma закрыта лицензией Gemma) берётся из переменной окружения `HF_TOKEN` только в скрипте конвертации. В пульте и в файлах проекта его нет.
- Перед загрузкой каждой модели Master читает и принимает её лицензию сам (Gemma Terms of Use, Tencent Hy Community License). Скрипт печатает ссылку на лицензию и ждёт `y`.
- Текст интерфейса — на английском. Плейсхолдеры маски (`ZXQ{n}QXZ`) и маскировка (`protect.py`) не меняются.
- `.venv\Scripts\python -m pytest -q` зелёный после каждой задачи.

## Review Focus

1. **LLM добавляет болтовню** («Here is the translation:», кавычки вокруг, пояснение после) или переводит плейсхолдер. Болтовня вычищается; потерянный плейсхолдер идёт по существующему пути `PlaceholderError` → `Translation lost protected text. Send original?`. Тесты в Task 3.
2. **Выбранного движка нет на диске или не установлен `llama-cpp-python`.** Пульт запускается, направление уходит на opus, в заставке `[FAIL]` с причиной, в Settings движок недоступен. Тест в Task 5.
3. **Смена движка в Settings во время перевода.** Идущая задача доходит на старом движке, следующая — на новом, без падения и без потери задачи. Тест в Task 5.
4. **Длинный ответ агента на LLM-движке.** Режется по абзацам и строкам до 1500 символов, ничего не обрезается и не теряется. Тест в Task 1.
5. **Строки без слов** (только код, пути, пустые) движок не вызывают, как и сейчас. Тест в Task 1.

---

## Карта изменений

```
agent_panel/translate/
  engine.py        CT2Translator → одно направление + target_token; verify_engine(); installed_engines()   (T1, T2)
  engines.py       NEW: ENGINES-реестр, RoutedTranslator, make_translator(store, models_dir)                (T1, T5)
  llm.py           NEW: LlamaTranslator, build_llm_messages(), clean_llm_output()                          (T3)
  pipeline.py      granularity "sentence" | "line" от движка, предел куска 1500 для line                  (T1)
  worker.py        set_translator() между задачами                                                       (T5)
agent_panel/checks.py   TRANSLATOR MODELS: по движку на направление                                      (T5)
agent_panel/app.py      make_translator вместо CT2Translator(MODELS_DIR)                                 (T5)
agent_panel/ui/dialogs.py  Settings: два выпадающих списка движков                                       (T5)
tools/convert_models.py   --engine opus|tcbig|tgemma4b|hymt2, слияние manifest                          (T2)
tools/eval_translation.py --engines …, отчёт сравнения Docs/translation-compare.md                      (T4)
tools/probe_llm.py        NEW: проба llama-cpp-python и форматов промпта                                (T0)
pyproject.toml            [project.optional-dependencies] llm = ["llama-cpp-python==<pin>"]              (T0)
```

---

### Task 0: Проба LLM на Windows — [Windows]

Проверить три вещи, на которых держится весь план. Только после этого строится остальное.

**Files:**
- Create: `tools/probe_llm.py`, `Docs/llm-probe-notes.md`
- Modify: `pyproject.toml` (extra `llm`), `.gitignore` (уже игнорирует `models/`)

- [x] **Step 1:** Найти последнюю версию `llama-cpp-python`, у которой есть готовое CPU-колесо для Windows и Python 3.12 (официальная страница проекта и его индекс колёс). Закрепить её в `[project.optional-dependencies] llm`. Сборка из исходников не допускается: если колеса нет, остановиться и сказать Master.
- [x] **Step 2: [Windows]** `uv pip install -p .venv\Scripts\python.exe -e .[llm]` — ставится без компилятора.
- [x] **Step 3: [Windows]** `tools/probe_llm.py hymt2`: скачивает из `tencent/Hy-MT2-1.8B-GGUF` обычную квантизацию Q4_K_M или Q8_0 (не 2-bit и не 1.25-bit), грузит её стандартным `llama_cpp.Llama` и переводит три фразы из `tests/fixtures/eval/replies_en.txt`. Формат промпта — из официальной карточки модели. Записать: загрузилась ли модель (официальная документация упоминает своё ядро STQ для llama.cpp), время на фразу, перевод.
- [x] **Step 4: [Windows]** `tools/probe_llm.py tgemma4b`: в `tools\.venv-convert` склонировать llama.cpp на закреплённом теге, `convert_hf_to_gguf.py google/translategemma-4b-it` → `llama-quantize Q4_K_M`. Загрузить в `llama_cpp.Llama`, перевести те же три фразы. Формат промпта — из официальной карточки `google/translategemma-4b-it` (поля исходного и целевого языка). Записать время и перевод.
- [x] **Step 5:** В `Docs/llm-probe-notes.md`: версия колеса; для каждой модели — загрузилась ли, точный рабочий формат промпта, мс на фразу, RAM. **Правило:** модель, которая не грузится стандартным колесом, выпадает из плана. Её строки в Task 2–5 пропускаются с пометкой в заметках, свой llama.cpp не собирается.
- [x] **Step 6: Commit** `chore: llm probe and optional llm extra`.

### Task 1: Движок на направление, маршрутизация, гранулярность

**Files:**
- Modify: `agent_panel/translate/engine.py`, `agent_panel/translate/pipeline.py`, `tests/test_engine_contract.py`, `tests/test_pipeline.py`
- Create: `agent_panel/translate/engines.py`, `tests/test_engines.py`

**Interfaces:**
- `engine.py`:
```python
Granularity = Literal["sentence", "line"]
class CT2Translator:          # теперь одно направление
    granularity: Granularity = "sentence"
    def __init__(self, model_dir: Path, target_token: str | None = None, device="cpu", threads=4)
    def translate(self, text: str, src: Lang, dst: Lang) -> str
def ct2_tokens(pieces: list[str], target_token: str | None) -> list[str]
    # [target_token] + pieces + ["</s>"]; tc-big en→ru требует ">>rus<<" отдельным токеном словаря
```
- `engines.py`:
```python
@dataclass(frozen=True) class EngineSpec: id: str; label: str; kind: Literal["ct2", "llama"]
    dirs: dict[tuple[Lang, Lang], str]   # пара → папка или .gguf внутри models/
    target_token: dict[tuple[Lang, Lang], str]   # только tcbig: ("en","ru") → ">>rus<<"
ENGINES: dict[str, EngineSpec]   # "opus", "tcbig", "tgemma4b", "hymt2"; label: "opus-mt", "opus-mt tc-big", "TranslateGemma 4B", "Hy-MT2 1.8B"
class RoutedTranslator:
    def __init__(self, routes: dict[tuple[Lang, Lang], Translator])
    def translate(self, text, src, dst) -> str            # делегирует движку пары
    def granularity(self, src, dst) -> Granularity        # гранулярность движка пары
```
  Папки: opus — `opus-mt-ru-en`, `opus-mt-en-ru` (без изменений); tcbig — `opus-mt-tc-big-zle-en`, `opus-mt-tc-big-en-zle`; tgemma4b — `translategemma-4b-it-Q4_K_M.gguf` (одна модель на обе пары); hymt2 — имя файла из Task 0.
- `pipeline.py`: `translate_text(tr, text, src, dst)` берёт `getattr(tr, "granularity", None)`: функцию `(src, dst)` или атрибут; по умолчанию `"sentence"`. Для `"line"` строка не режется на предложения, только на куски ≤ `MAX_LINE_CHUNK = 1500` по границе предложения. Для `"sentence"` поведение прежнее.

- [x] **Step 1: Тесты:**
  - `test_ct2_tokens_with_target_token` — `ct2_tokens(["▁Hi"], ">>rus<<") == [">>rus<<", "▁Hi", "</s>"]`;
  - `test_ct2_tokens_without_token`;
  - `test_routed_uses_engine_per_direction` (два FakeTranslator с разными метками);
  - `test_line_granularity_keeps_sentences_together` — одна строка из трёх предложений → один вызов движка;
  - `test_sentence_granularity_unchanged` — три вызова;
  - `test_line_granularity_splits_over_1500` (Review Focus 4: 4000 символов → ≥3 вызова, ничего не потеряно);
  - `test_code_only_line_skips_engine` (Review Focus 5).
- [x] **Step 2–4: FAIL → реализовать → PASS.** Существующие вызовы `CT2Translator(MODELS_DIR)` временно заменить на `RoutedTranslator` из двух opus `CT2Translator` (финальная сборка — в Task 5).
- [x] **Step 5: Commit** `refactor(translate): engine per direction, routing, granularity`.

### Task 2: Конвертация и проверка по движкам

**Files:**
- Modify: `tools/convert_models.py`, `agent_panel/translate/engine.py`, `tests/test_verify_models.py`

**Interfaces:**
- `convert_models.py --engine {opus,tcbig,tgemma4b,hymt2}` (по умолчанию `opus`, как раньше):
  - `opus`, `tcbig` — `TransformersConverter` + `int8`, как сейчас;
  - `tgemma4b` — шаги из Task 0, Step 4;
  - `hymt2` — скачать файл из Task 0 у `tencent/Hy-MT2-1.8B-GGUF` (`huggingface_hub.hf_hub_download`, закреплённый `revision`).
  - Перед загрузкой: напечатать лицензию модели (ссылку) и ждать `y`. После: **слить** файлы движка в `manifest.json`, не трогая записи других движков.
- `engine.py`: `verify_engine(models_dir, engine_id) -> None` — проверяет только файлы движка (по префиксам его папок или имени `.gguf`), бросает `ModelIntegrityError`. `installed_engines(models_dir) -> list[str]` — движки, у которых все файлы есть в manifest и проходят проверку. Для `llama`-движков ещё нужно, чтобы импортировался `llama_cpp`. `verify_models` остаётся (проверяет весь manifest) для совместимости.

- [x] **Step 1: Тесты:** `test_manifest_merge_keeps_other_engines` (функция слияния вынесена в `tools/convert_models.py` как `merge_manifest(old, engine_files)` и импортируется в тест); `test_verify_engine_only_checks_its_files` (испорченный файл tc-big не роняет проверку opus); `test_installed_engines_skips_llama_without_package` (`monkeypatch` подменяет импорт `llama_cpp` на ошибку).
- [x] **Step 2–4: FAIL → реализовать → PASS.**
- [x] **Step 5: [Windows]** По очереди: `--engine tcbig`, `--engine tgemma4b`, `--engine hymt2` (только модели, прошедшие Task 0). Ожидается: `models\manifest.json` содержит все движки, и `python -c "from agent_panel.translate.engine import installed_engines; from agent_panel.paths import MODELS_DIR; print(installed_engines(MODELS_DIR))"` печатает их все.
- [x] **Step 6: Commit** `feat(translate): per-engine models, conversion and integrity`.

### Task 3: LLM-движок

**Files:**
- Create: `agent_panel/translate/llm.py`, `tests/test_llm.py`

**Interfaces:**
```python
class LlamaTranslator:
    granularity = "line"
    def __init__(self, gguf: Path, style: Literal["translategemma", "hymt2"], threads: int = 4, n_ctx: int = 4096)
        # ленивая загрузка llama_cpp.Llama(model_path, n_gpu_layers=0, n_threads=threads, n_ctx=n_ctx, verbose=False)
    def translate(self, text: str, src: Lang, dst: Lang) -> str
        # create_chat_completion(messages=build_llm_messages(...), temperature=0, max_tokens=min(3*len(text)//2+64, n_ctx//2))
        # → clean_llm_output(...)
def build_llm_messages(style: str, text: str, src: Lang, dst: Lang) -> list[dict]
def clean_llm_output(raw: str, source: str) -> str
```
- `build_llm_messages` — формат каждого стиля точно как в `Docs/llm-probe-notes.md` (Task 0), плюс одна инструкция, где модель её принимает. Точный текст инструкции:
  `Translate from {Russian|English} to {English|Russian}. Output only the translation. Keep every token like ZXQ0QXZ exactly as is. Keep Markdown symbols. Do not translate product names and technical terms from programming, Unreal Engine and Blender.`
  Если формат модели не принимает отдельную инструкцию (например, только поля языков и текст), инструкция не добавляется, и в `llm-probe-notes.md` это отмечено.
- `clean_llm_output`: убрать обрамляющие кавычки, если в исходнике их не было; убрать ведущие `Translation:` / `Перевод:` / `Here is the translation:` (без учёта регистра); отрезать всё после первой пустой строки, если в исходнике пустых строк не было; обрезать пробелы по краям.

- [x] **Step 1: Тесты** (без настоящей модели, `Llama` подменяется заглушкой с заданным ответом):
  - `test_messages_contain_text_and_languages` (для обоих стилей);
  - `test_clean_strips_preamble_and_quotes` (Review Focus 1);
  - `test_clean_drops_trailing_explanation`;
  - `test_clean_keeps_legit_quotes`;
  - `test_lost_placeholder_raises_in_pipeline` (заглушка «съедает» `ZXQ0QXZ` → `translate_text` бросает `PlaceholderError`);
  - `test_gpu_layers_zero` (заглушка запоминает аргументы `Llama`).
- [x] **Step 2–4: FAIL → реализовать → PASS.**
- [x] **Step 5: [Windows]** Однострочник: `LlamaTranslator` на каждом установленном LLM-движке переводит одну фразу ru→en и одну en→ru, без болтовни в результате.
- [x] **Step 6: Commit** `feat(translate): in-process LLM translator`.

### Task 4: Сравнение — ВОРОТА [Windows]

**Files:**
- Modify: `tools/eval_translation.py`
- Create: `Docs/translation-compare.md` (генерируется)

**Interfaces:**
- `python tools/eval_translation.py --engines opus,tcbig,tgemma4b,hymt2` (по умолчанию — все установленные). Фразы — те же `tests/fixtures/eval/*.txt`, через настоящий конвейер `translate_text` с `RoutedTranslator` одного движка на оба направления. Формат плейсхолдеров — текущий `ZXQ{n}QXZ`, перебор форматов при `--engines` не делается.
- Отчёт `Docs/translation-compare.md`:
  1. сводная таблица: движок | направление | плейсхолдеры целы (x/16) | среднее мс | максимум мс | «потеряно предложений» (исходных `.!?` минус в переводе, сумма по фразам, только если положительно);
  2. для каждого направления — таблица «оригинал | opus | tc-big | TranslateGemma | Hy-MT2»;
  3. время загрузки каждой модели отдельной строкой.
- Без оценок «лучше/хуже» от скрипта: качество оценивает Master.

- [x] **Step 1: Тест** `test_compare_report_shape` (с FakeTranslator вместо движков через внедрение зависимостей: таблица на каждое направление, столбец на движок, строки сводки).
- [x] **Step 2–4: FAIL → реализовать → PASS.**
- [x] **Step 5: [Windows]** Прогнать на всех установленных движках.
- [ ] **Step 6: ВОРОТА — Master читает `Docs/translation-compare.md`** и называет движок по умолчанию для **ru → en** и для **en → ru**. Его выбор записывается в `Docs/translation-compare.md` (раздел «Решение Master») и используется в Task 5 как `DEFAULT_ROUTES`.
- [ ] **Step 7: Commit** `docs: translation engines comparison`.

### Task 5: Выбор движка в Settings

**Files:**
- Modify: `agent_panel/translate/engines.py`, `agent_panel/translate/worker.py`, `agent_panel/app.py`, `agent_panel/checks.py`, `agent_panel/ui/dialogs.py`, `tests/test_worker.py`, `tests/test_checks.py`, `tests/test_dialogs.py`
- Create: `tests/test_make_translator.py`

**Interfaces:**
- `engines.py`:
  - `DEFAULT_ROUTES = {("ru","en"): "<выбор Master>", ("en","ru"): "<выбор Master>"}`;
  - ключи настроек `engine_ru_en`, `engine_en_ru`;
  - `make_translator(store, models_dir, installed: list[str] | None = None) -> tuple[RoutedTranslator, list[str]]` — для каждого направления берёт движок из настроек, иначе из `DEFAULT_ROUTES`. Если движок не установлен — `opus` и предупреждение `Engine {label} is not installed for {ru → en}: using opus-mt.`. Если не установлен и opus — `RuntimeError`, обрабатывается как сейчас: сообщения только «Send as is». Движки создаются лениво: модель грузится при первом переводе.
- `worker.py`: `TranslationWorker.set_translator(tr: Translator) -> None` — новый переводчик кладётся в очередь как особая задача, поэтому смена происходит строго между задачами.
- `dialogs.py` → `SettingsDialog`: группа **Translation** с двумя `QComboBox`: `Your messages (ru → en)` (objectName `EngineRuEn`) и `Agent replies (en → ru)` (objectName `EngineEnRu`). В списках только установленные движки, `label` + подсказка «скорость по отчёту сравнения, если он есть». При сохранении — `set_setting` и сигнал `translation_engines_changed` → `app.py` пересобирает `make_translator` и вызывает `worker.set_translator`. Перезапуск не нужен.
- `checks.py`: проверка `TRANSLATOR MODELS` превращается в две строки: `TRANSLATOR RU→EN` и `TRANSLATOR EN→RU` — имя движка и `verify_engine`. Отсутствующий или откатившийся на opus движок → `[FAIL]` с причиной, запуск продолжается.

- [ ] **Step 1: Тесты:**
  - `test_make_translator_uses_settings`;
  - `test_missing_engine_falls_back_to_opus_with_warning` (Review Focus 2);
  - `test_missing_llama_package_falls_back` (Review Focus 2);
  - `test_switch_between_jobs` (Review Focus 3: медленный FakeTranslator A, `set_translator(B)` во время задачи 1 → задача 1 от A, задача 2 от B, обе выполнены);
  - `test_settings_lists_only_installed_engines`;
  - `test_settings_save_emits_change`;
  - `test_checks_report_engine_per_direction`.
- [ ] **Step 2–4: FAIL → реализовать → PASS** (весь набор зелёный, включая `test_security_rules.py` с новым запретом `llama_cpp.server`).
- [ ] **Step 5: [Windows] Проверка Master:**
  1. заставка показывает две строки переводчика с выбранными движками;
  2. в **Settings** поменять движок ответов агента → следующий ответ переведён новым, без перезапуска;
  3. переименовать файл модели выбранного LLM → при запуске `[FAIL]`, перевод работает на opus-mt;
  4. сообщение с кодом и путём — код и путь не тронуты на любом движке.
- [ ] **Step 6: Commit** `feat: choose translation engine per direction in Settings`.

### Task 6: Документация

**Files:**
- Modify: `README.md`, `CLAUDE.md`

- [ ] **Step 1:** В README раздел «Движки перевода»:
  - список четырёх движков, что каждому нужно (только CTranslate2 или `.[llm]`);
  - команды `tools/convert_models.py --engine …`;
  - лицензии (Gemma Terms of Use, Tencent Hy Community License) — читаются и принимаются самим пользователем;
  - выбор в **Settings → Translation**;
  - ссылка на `Docs/translation-compare.md`;
  - примечание: LLM-движки работают на CPU и медленнее opus-mt.
- [ ] **Step 2:** `CLAUDE.md` — текущий план: этот файл выполнен.
- [ ] **Step 3: Commit** `docs: translation engines`.

---

## Порядок

| Веха | Что видит Master | Задачи |
|---|---|---|
| E1 | Какие модели реально запускаются на его ноутбуке и как быстро | T0 |
| E2 | Движки на диске, проверка хэшей, LLM переводит без болтовни | T1–T3 |
| E3 | **Отчёт сравнения → решение Master по умолчанию для каждого направления** | T4 |
| E4 | Переключение движков в Settings на лету | T5–T6 |

Не делаем: глоссарий терминов (решение Master), перевод на видеокарте, Ollama и любые локальные серверы, сборку llama.cpp из исходников для пульта.
