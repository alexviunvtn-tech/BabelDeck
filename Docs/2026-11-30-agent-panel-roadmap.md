# Agent Panel — роадмап и план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Свой локальный пульт под Windows в стиле Slack: каналы-проекты, чаты Claude Code и Antigravity CLI, перевод ru↔en локальной моделью, заменяемое оформление и high-tech заставка.

**Architecture:** Python-приложение на PySide6 без сетевых сокетов. Каждый активный чат держит свой процесс агента в фоновом потоке и общается с интерфейсом через сигналы Qt. Перевод идёт через одну общую очередь на CTranslate2 (opus-mt) с маскировкой кода. Оформление целиком лежит в папке темы.

**Tech Stack:** Python 3.12, PySide6, claude-agent-sdk, ctranslate2, sentencepiece, sqlite3 (stdlib), pytest, pytest-qt.

**Spec:** `Docs/2026-11-30-agent-panel-design.md`

## Global Constraints

- Платформа: Windows 10/11, корень проекта `E:\Slack`. Данные: `%APPDATA%\AgentPanel\` (`panel.db`).
- Ни одного сетевого сокета в коде пульта. Интернет нужен только для одноразовой конвертации моделей (`tools/convert_models.py`).
- Зависимости рантайма — только: PySide6, claude-agent-sdk, ctranslate2, sentencepiece. Версии фиксируются в `pyproject.toml`. transformers и torch — только в отдельном окружении для `tools/convert_models.py`.
- Интерфейс пульта на английском. На русском только переведённые сообщения.
- Пульт никогда не пишет в `settings.json` агентов, не использует `--dangerously-skip-permissions` и `bypassPermissions`, не хранит ключи и пароли.
- Аргументы процессов передаются списком (без `shell=True`), промпт — через stdin.
- Код, пути, URL, команды, флаги и идентификаторы не переводятся ни в одну сторону.
- В Python-коде `agent_panel/ui/` нет литералов цветов, имён шрифтов и путей к иконкам — всё берётся из темы.
- Агенту всегда добавляется инструкция «Always respond in English».

## Review Focus

1. **Длинный ответ агента** (больше лимита opus-mt ~512 токенов на сегмент) — переводится целиком, по сегментам, без обрезки. Тест в Task 1.2.
2. **Сообщение без кириллицы** (Master написал по-английски) — уходит без перевода, даже если превью включено. Тест в Task 1.2.
3. **Агент не найден, не залогинен или процесс упал** — в чате видна ошибка, остальные чаты работают дальше. Тесты в Task 1.4 и 1.5.
4. **Пульт закрыли во время хода агента** — id сессии сохраняется сразу при событии init, а не только в конце хода. После перезапуска чат продолжается. Тест в Task 1.4.
5. **Сломанная или неполная своя тема** (нет ключа, иконки, ошибка в QSS) — пульт запускается с откатом на `default` и предупреждением. Тест в Task 2.1.

---

## Где и как выполняется

- Код и тесты, которым не нужны настоящие `claude` и `agy`, можно писать и гонять где угодно, включая облачную среду (Qt в режиме `QT_QPA_PLATFORM=offscreen`).
- Шаги с пометкой **[Windows]** выполняются на ноутбуке Master: в них участвуют настоящие CLI, модели, видеопамять или глаз Master.
- Проект — git-репозиторий в `E:\Slack`. `models/` и `.venv/` в `.gitignore`.

## Карта файлов

```
E:\Slack\
  pyproject.toml            зависимости, pytest-настройки
  .gitignore
  README.md                 запуск, безопасность (без --bare: хуки и .mcp.json проекта грузятся)
  agent_panel/
    __main__.py             python -m agent_panel
    app.py                  сборка: тема → заставка → главное окно
    paths.py                APP_ROOT, DATA_DIR, MODELS_DIR, THEMES_DIR
    store.py                SQLite: каналы, чаты, сообщения, настройки
    checks.py               стартовые проверки (для заставки)
    translate/
      protect.py            маскировка кода и разметки
      engine.py             Translator, CT2Translator, verify_models
      pipeline.py           translate_text: детект, сегменты, маска
      worker.py             TranslationWorker — общая очередь (QThread)
    agents/
      events.py             датаклассы событий агента
      base.py               AgentSession (QObject, сигнал events)
      claude.py             ClaudeSession через claude-agent-sdk
      agy.py                AgySession через agy -p stream-json
    ui/
      theme.py              загрузка темы, QSS, иконки, шрифты, hot reload
      splash.py             BootSplash
      main_window.py        окно, связывание всего
      channel_list.py       каналы + чаты + бейджи статуса
      chat_view.py          лента сообщений
      composer.py           ввод, превью перевода, Send/Stop
      permission_card.py    Allow once / Allow in this chat / Deny
      dialogs.py            New channel, Settings
  themes/
    README.md               список objectName и ключей theme.json
    default/ theme.json  style.qss  icons/*.svg  fonts/  splash/logo.svg
  tools/
    convert_models.py       HF → CTranslate2 + manifest.json с sha256
    eval_translation.py     отчёт по качеству перевода
    probe_agents.py         запись реальных событий claude/agy в фикстуры
  tests/
    fixtures/  agy/*.jsonl  claude/*.jsonl  eval/messages_ru.txt  eval/replies_en.txt
    test_*.py
  models/                   (gitignore) opus-mt-ru-en/  opus-mt-en-ru/  manifest.json
  Docs/
```

---

## Этап 0 — Разведка и ворота качества

Цель этапа: до основной работы убедиться, что перевод годится и что `agy` и Claude SDK ведут себя так, как написано в документации. **Ворота:** Master смотрит отчёт и решает, идём ли дальше на opus-mt или меняем движок (см. спек 5.2).

### Task 0.1: Скелет проекта

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `agent_panel/__init__.py`, `agent_panel/__main__.py`, `agent_panel/paths.py`, `tests/test_paths.py`

**Interfaces:**
- Produces: `paths.APP_ROOT: Path` (папка с `pyproject.toml`), `paths.DATA_DIR: Path` (`%APPDATA%\AgentPanel`, переопределяется env `AGENT_PANEL_DATA`), `paths.MODELS_DIR = APP_ROOT / "models"`, `paths.THEMES_DIR = APP_ROOT / "themes"`, `paths.ensure_dirs() -> None`.

- [x] **Step 1: Тест**

```python
def test_data_dir_override(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_PANEL_DATA", str(tmp_path / "d"))
    import importlib, agent_panel.paths as p; importlib.reload(p)
    p.ensure_dirs()
    assert p.DATA_DIR == tmp_path / "d" and p.DATA_DIR.is_dir()
    assert (p.APP_ROOT / "pyproject.toml").exists()
```

- [x] **Step 2: Прогнать — FAIL** (`pytest tests/test_paths.py -v`, модуля нет).
- [x] **Step 3: Реализовать `paths.py`, `pyproject.toml`** (зависимости из Global Constraints, `[project.optional-dependencies] dev = ["pytest", "pytest-qt"]`), `.gitignore` (`models/`, `.venv/`, `__pycache__/`), `__main__.py` (пока `print("Agent Panel")`).
- [x] **Step 4: Прогнать — PASS.**
- [x] **Step 5: [Windows]** `cd E:\Slack && git init && py -3.12 -m venv .venv && .venv\Scripts\pip install -e .[dev]` — ставится без ошибок.
- [x] **Step 6: Commit** `chore: project skeleton`.

### Task 0.2: Конвертация и проверка моделей

**Files:**
- Create: `tools/convert_models.py`, `agent_panel/translate/__init__.py`, `agent_panel/translate/engine.py` (только `verify_models` и `ModelIntegrityError`), `tests/test_verify_models.py`

**Interfaces:**
- Produces: `verify_models(models_dir: Path) -> None` — читает `models_dir/"manifest.json"` (`{"files": {"<relpath>": "<sha256>"}}`), бросает `ModelIntegrityError(path)` при отсутствии файла или несовпадении хэша.
- `tools/convert_models.py`: конвертирует `Helsinki-NLP/opus-mt-ru-en` и `Helsinki-NLP/opus-mt-en-ru` через `ctranslate2.converters.TransformersConverter` с `quantization="int8"` в `models/opus-mt-ru-en`, `models/opus-mt-en-ru`, копирует `source.spm`/`target.spm`, пишет `manifest.json`.

- [x] **Step 1: Тесты**

```python
def test_verify_ok(tmp_path): make_models(tmp_path); verify_models(tmp_path)  # no raise
def test_verify_tampered(tmp_path):
    make_models(tmp_path); (tmp_path/"a"/"model.bin").write_bytes(b"x")
    with pytest.raises(ModelIntegrityError): verify_models(tmp_path)
def test_verify_missing_manifest(tmp_path):
    with pytest.raises(ModelIntegrityError): verify_models(tmp_path)
```
(`make_models` — хелпер в тесте: пишет файл и правильный manifest.)

- [x] **Step 2: FAIL. Step 3: реализовать `verify_models` (hashlib.sha256, чтение кусками по 1 МБ). Step 4: PASS.**
- [x] **Step 5: [Windows]** в отдельном venv `tools\.venv-convert` (`pip install ctranslate2 transformers torch sentencepiece`) выполнить `python tools/convert_models.py`. Ожидается: появились `models\opus-mt-*`, `manifest.json`, и `python -c "from agent_panel.translate.engine import verify_models; from agent_panel.paths import MODELS_DIR; verify_models(MODELS_DIR)"` молчит.
- [x] **Step 6: Commit** `feat: model conversion and integrity check`.

### Task 0.3: Маскировка кода и разметки

**Files:**
- Create: `agent_panel/translate/protect.py`, `tests/test_protect.py`

**Interfaces:**
- Produces: `mask(text: str) -> tuple[str, dict[str, str]]`; `unmask(text: str, table: dict[str, str]) -> str` — бросает `PlaceholderError(missing: list[str])`, если какой-то метки нет в тексте или она встречается дважды; `PLACEHOLDER_FORMAT: str` (шаблон метки, напр. `"ZXQ{n}QXZ"` — окончательный выбирается в Task 0.4).
- Маскируется: блоки ``` ``` ```, `` `инлайн` ``, URL, пути Windows/Unix (`E:\Slack\x.py`, `./a/b`), имена файлов с расширением, `CamelCase`/`snake_case`/`a.b.c`/`Foo::Bar`, флаги `--x`/`-x`, слова на латинице внутри русского текста, Markdown-префиксы строк (`#`, `- `, `* `, `1. `, `> `) — префикс отделяется от строки и не переводится.

- [x] **Step 1: Тесты** (минимум эти; значения — как ниже)

```python
@pytest.mark.parametrize("src", [
    "Почини `WheelMesh::Deform` в E:\\Unreal Projects\\Diesel\\Wheel.as",
    "Запусти ```\nagy -p --output-format stream-json\n``` и покажи вывод",
    "открой https://antigravity.google/docs/cli/headless и флаг --conversation",
    "- первый пункт\n1. второй\n> цитата",
])
def test_roundtrip_identity(src):
    masked, table = mask(src)
    assert unmask(masked, table) == src

def test_code_not_visible_after_mask():
    masked, _ = mask("исправь `do_not_translate_me()`")
    assert "do_not_translate_me" not in masked

def test_lost_placeholder_raises():
    masked, table = mask("файл `a.py`")
    with pytest.raises(PlaceholderError):
        unmask(masked.replace(next(iter(table)), ""), table)
```

- [x] **Step 2: FAIL. Step 3: реализовать** (регулярки по порядку: блоки кода → инлайн → URL → пути → идентификаторы → флаги; нумерация меток сквозная). **Step 4: PASS.**
- [x] **Step 5: Commit** `feat: protect code and markup from translation`.

### Task 0.4: Оценка качества перевода — ВОРОТА

**Files:**
- Create: `agent_panel/translate/engine.py` (добавить `Translator`, `CT2Translator`), `tools/eval_translation.py`, `tests/fixtures/eval/messages_ru.txt`, `tests/fixtures/eval/replies_en.txt`, `tests/test_engine_contract.py`

**Interfaces:**
- Consumes: `verify_models`, `mask`/`unmask`.
- Produces:
  - `class Translator(Protocol): def translate(self, text: str, src: Literal["ru","en"], dst: Literal["ru","en"]) -> str` — один сегмент без маскировки.
  - `class CT2Translator(Translator): __init__(self, models_dir: Path, device: str = "cpu", threads: int = 4)` — ленивая загрузка, `ctranslate2.Translator` + `sentencepiece`.
  - `class FakeTranslator(Translator)` в `tests/conftest.py`: возвращает `f"[{dst}]{text}"` — для всех тестов без моделей.

- [x] **Step 1: Тест контракта** (`test_fake_translator_contract`: FakeTranslator оставляет метки нетронутыми и меняет текст) — PASS сразу после добавления Protocol и FakeTranslator.
- [x] **Step 2: Реализовать `CT2Translator`** и `tools/eval_translation.py`: для каждой строки из `messages_ru.txt` (ru→en) и `replies_en.txt` (en→ru) печатает в `Docs/translation-eval.md` таблицу: оригинал | перевод | метки целы (да/нет) | время, мс. Скрипт прогоняет 2–3 кандидата `PLACEHOLDER_FORMAT` и отмечает, какой формат модель сохраняет лучше.
- [x] **Step 3: [Windows] Master** кладёт в `messages_ru.txt` 20–30 своих реальных сообщений агентам (UE, AngelScript, Blender, dcc-mcp), в `replies_en.txt` — 20–30 абзацев реальных ответов Claude. Запускает `python tools/eval_translation.py`.
- [x] **Step 4: ВОРОТА — Master читает `Docs/translation-eval.md`** (решение 2026-11-30: (а), opus-mt) и решает: (а) opus-mt годится → фиксируем лучший `PLACEHOLDER_FORMAT` в `protect.py` и идём дальше; (б) не годится → отдельная задача: второй движок внутри процесса (NLLB в CTranslate2 или LLM через llama-cpp, спек 5.2), тот же контракт `Translator`, повтор Task 0.4.
- [x] **Step 5: Commit** `feat: CT2 translator and eval report`.

### Task 0.5: Пробы агентов — запись реальных событий

**Files:**
- Create: `tools/probe_agents.py`, `tests/fixtures/agy/*.jsonl`, `tests/fixtures/claude/*.jsonl`, `Docs/agent-probe-notes.md`

**Interfaces:**
- Produces: фикстуры — сырые строки stream-json, по одной на событие, для сценариев: `simple_reply`, `resume`, `tool_call`, `permission_soft_deny` (agy), `permission_request` (claude, через SDK — запись сообщений SDK в JSON), `interrupted` (остановка посреди хода), `not_logged_in` (если воспроизводимо).

- [x] **Step 1: [Windows]** `python tools/probe_agents.py agy` и `... claude` в тестовой папке `E:\Slack\.probe` (gitignore). Скрипт запускает сценарии и сохраняет фикстуры.
- [x] **Step 2:** В `Docs/agent-probe-notes.md` записать фактические ответы: точные имена событий и полей (`conversation_id`, где текст ответа, где расход токенов); как выглядит soft-deny в stderr; чем останавливается ход `agy` (закрытие stdin / Ctrl+C / kill) и что после этого с `--conversation`; видна ли сессия `agy` в окне Antigravity IDE; работает ли SDK по подписке без API-ключа.
- [x] **Step 3:** Если факты расходятся со спеком 5.1, поправить спек и Interfaces в Task 1.4/1.5 **до** их начала.
- [x] **Step 4: Commit** `test: record real agent event fixtures`.

---

## Этап 1 — Ядро без интерфейса

### Task 1.1: Хранилище

**Files:**
- Create: `agent_panel/store.py`, `tests/test_store.py`

**Interfaces:**
- Produces:
```python
@dataclass class Channel: id: int; name: str; path: Path; agent: Literal["claude","agy"]
@dataclass class Chat: id: int; channel_id: int; title: str; agent_session_id: str | None
@dataclass class Message: id: int; chat_id: int; role: Literal["user","agent","tool","notice","error"]
                          text_ru: str | None; text_en: str | None
                          tokens_in: int | None; tokens_out: int | None; created_at: str
class Store:
    def __init__(self, db_path: Path)            # создаёт схему, PRAGMA user_version = 1
    def add_channel(self, name, path, agent) -> Channel
    def channels(self) -> list[Channel]
    def add_chat(self, channel_id, title) -> Chat
    def chats(self, channel_id) -> list[Chat]
    def set_session_id(self, chat_id, session_id: str) -> None
    def add_message(self, chat_id, role, text_ru=None, text_en=None, tokens_in=None, tokens_out=None) -> Message
    def update_message(self, message_id, **fields) -> None   # дописать перевод/токены позже
    def messages(self, chat_id) -> list[Message]
    def get_setting(self, key, default: str) -> str
    def set_setting(self, key, value: str) -> None
```
Ключи настроек: `preview` (`"1"`/`"0"`, по умолчанию `"1"`), `theme` (`"default"`), `splash` (`"1"`).

- [x] **Step 1: Тесты:** `test_channel_chat_message_roundtrip`, `test_session_id_persisted`, `test_settings_default_and_set`, `test_cyrillic_and_spaces_in_path` (канал с путём `E:\Проекты\My Game` читается обратно тем же `Path`).
- [x] **Step 2: FAIL. Step 3: реализовать** (sqlite3, `check_same_thread=False` + `threading.Lock`, потому что пишут фоновые потоки). **Step 4: PASS. Step 5: Commit** `feat: sqlite store`.

### Task 1.2: Конвейер перевода

**Files:**
- Create: `agent_panel/translate/pipeline.py`, `tests/test_pipeline.py`

**Interfaces:**
- Consumes: `Translator`, `mask`, `unmask`, `PlaceholderError`.
- Produces:
  - `needs_translation(text: str, src: str) -> bool` — для `src="ru"`: в тексте есть кириллица; для `src="en"`: в тексте (после маски) есть латинские слова.
  - `translate_text(tr: Translator, text: str, src: str, dst: str) -> str` — маска → построчно и по предложениям, каждое предложение — отдельный вызов `translate` (если предложение длиннее 400 символов — режется дальше; opus-mt выбрасывает предложения, если дать ему несколько сразу, см. `Docs/translation-eval.md`) → перевод → сборка с исходными переводами строк → `unmask`. При `PlaceholderError` пробрасывает исключение.

- [x] **Step 1: Тесты** (с `FakeTranslator`):

```python
def test_english_message_skips_translation(): assert not needs_translation("fix the bug in a.py", "ru")
def test_long_text_fully_translated():
    text = ("Это предложение номер один. " * 80).strip()
    out = translate_text(FakeTranslator(), text, "ru", "en")
    assert out.count("Это предложение") == 80          # ничего не обрезано
def test_line_structure_preserved():
    out = translate_text(FakeTranslator(), "# Заголовок\n- пункт\n\nабзац", "ru", "en")
    assert out.splitlines()[0].startswith("# ") and out.splitlines()[1].startswith("- ") and out.splitlines()[2] == ""
def test_code_untouched():
    src = "поправь ```\nint x = 1;\n``` срочно"
    assert "```\nint x = 1;\n```" in translate_text(FakeTranslator(), src, "ru", "en")
```

- [x] **Step 2: FAIL. Step 3: реализовать. Step 4: PASS. Step 5: Commit** `feat: translation pipeline`.

### Task 1.3: Общая очередь перевода

**Files:**
- Create: `agent_panel/translate/worker.py`, `tests/test_worker.py`

**Interfaces:**
- Consumes: `translate_text`, `Translator`.
- Produces: `class TranslationWorker(QObject)`: `__init__(translator: Translator)`; `start() -> None` (свой `QThread`); `submit(job_id: str, text: str, src: str, dst: str) -> None`; сигналы `done(str job_id, str result)`, `failed(str job_id, str error)`; `shutdown() -> None`. Задачи обрабатываются строго по одной (FIFO), независимо от того, из какого чата пришли.

- [x] **Step 1: Тесты (pytest-qt `qtbot.waitSignal`):** `test_done_signal`, `test_fifo_order` (3 задачи → `done` в порядке отправки), `test_placeholder_error_goes_to_failed` (переводчик-заглушка теряет метку → сигнал `failed`).
- [x] **Step 2: FAIL. Step 3: реализовать** (`queue.Queue` + цикл в `QThread`). **Step 4: PASS. Step 5: Commit** `feat: shared translation worker`.

### Task 1.4: События агентов и Claude Code

**Files:**
- Create: `agent_panel/agents/events.py`, `agent_panel/agents/base.py`, `agent_panel/agents/claude.py`, `tests/test_claude_session.py`

**Interfaces:**
- Produces (`events.py`), все `@dataclass(frozen=True)` с полем `chat_id: int`:
  `SessionStarted(session_id: str)`, `AgentText(text_en: str)` (готовый абзац или сообщение), `ToolUse(name: str, summary: str)`, `PermissionAsked(request_id: str, tool: str, summary: str)`, `TurnDone(tokens_in: int | None, tokens_out: int | None, cost_usd: float | None)`, `Notice(text_en: str)`, `AgentFailed(message: str)`.
- Produces (`base.py`):
```python
class AgentSession(QObject):
    event = Signal(object)                     # один из events.*
    def __init__(self, chat_id: int, cwd: Path, session_id: str | None): ...
    def send(self, text_en: str) -> None       # ставит ход в очередь, если ход уже идёт
    def answer_permission(self, request_id: str, decision: Literal["once","chat","deny"]) -> None
    def stop_turn(self) -> None
    def close(self) -> None
    busy: bool                                 # свойство: идёт ли ход
```
- `ClaudeSession(AgentSession)`: свой поток с asyncio-циклом и `ClaudeSDKClient`. Опции: `cwd`, `resume=session_id`, `system_prompt={"type": "preset", "preset": "claude_code", "append": "Always respond in English. Ask questions in plain text."}` (в SDK 0.2.189 нет `append_system_prompt`), `disallowed_tools=["AskUserQuestion","ExitPlanMode"]`, `permission_mode` не задаётся (ручной), `can_use_tool` = callback, который эмитит `PermissionAsked` и ждёт `answer_permission`. Решение `"chat"` кладёт имя инструмента в `self._allowed_in_chat: set[str]` (только в памяти). Точные имена опций сверить с установленной версией SDK.
- Конвертер сообщений SDK → событий выделен в чистую функцию `claude_message_to_events(chat_id, msg) -> list[event]` — её тестируем на фикстурах Task 0.5.

- [x] **Step 1: Тесты:**
  - `test_init_emits_session_started_first` — на фикстуре `simple_reply` первое событие `SessionStarted` с непустым id (Review Focus 4: id известен до конца хода);
  - `test_result_has_tokens` — `TurnDone.tokens_out > 0`;
  - `test_allow_in_chat_remembered` — после `answer_permission(id, "chat")` второй запрос того же инструмента одобряется без `PermissionAsked`;
  - `test_cli_missing_emits_failed` — подмена пути к CLI на несуществующий → `AgentFailed`, исключение не вылетает (Review Focus 3).
- [x] **Step 2: FAIL. Step 3: реализовать. Step 4: PASS.**
- [x] **Step 5: [Windows]** ручная проба: скрипт-однострочник создаёт `ClaudeSession` на `E:\Slack\.probe`, отправляет «list files», получает ответ и `TurnDone`.
- [x] **Step 6: Commit** `feat: claude code session`.

### Task 1.5: Antigravity CLI

**Files:**
- Create: `agent_panel/agents/agy.py`, `tests/test_agy_session.py`

**Interfaces:**
- Consumes: `AgentSession`, events.
- Produces: `AgySession(AgentSession)` — процесс `[agy_path, "-p=", "--input-format", "stream-json", "--output-format", "stream-json"] + (["--conversation", session_id] if session_id else [])` с `cwd`, поток-читатель stdout (NDJSON) и stderr. `agy_path` = `shutil.which("agy")` или `%USERPROFILE%\.gemini\bin\agy.exe`. Процесс создаётся с `CREATE_NEW_PROCESS_GROUP`. Каждый промпт отправляется в stdin строкой `{"event":"user","message":{"role":"user","content":text}}`; к тексту спереди добавляется строка `"Always respond in English.\n\n"`. `answer_permission` ничего не делает (в agy разрешения только по правилам). `result.denied_actions` → `Notice` (строка `jetski: ...` из stderr — тоже `Notice`, если `result` не пришёл). `stop_turn` = `CTRL_BREAK_EVENT` (закрытие stdin ход не останавливает); после остановки процесс завершается, следующий `send` запускает новый с `--conversation`.
- Разбор вывода — `class AgyStream(chat_id)` с методом `feed(line: str) -> list[event]` (состояние нужно: текст приходит кусками, токены надо суммировать): `init` → `SessionStarted(conversation_id)`; `step_update` `agent_response` копит `text_delta`, на `state: DONE` → `AgentText` (текст шага) и прибавляет `usage` шага к счётчику хода; `step_update` `tool` ACTIVE → `ToolUse`; `result` → `TurnDone` с суммой токенов по шагам (`result.usage` накопительный за весь разговор — не брать) + `Notice` на каждый `denied_actions`; `result` с `status: ERROR`, кроме `finished_reason: interrupted`, → `AgentFailed(error)`; невалидный JSON → пусто (без исключения). Форматы — `Docs/agent-probe-notes.md`.

- [x] **Step 1: Тесты на фикстурах:** `test_init_maps_conversation_id`, `test_result_maps_turn_done`, `test_garbage_line_ignored`, `test_soft_deny_becomes_notice` (фикстура `permission_soft_deny`), `test_turn_tokens_not_cumulative` (фикстура `resume`: токены хода меньше `result.usage`), `test_interrupted_is_not_failure` (фикстура `interrupted_ctrl_break`), `test_process_crash_emits_failed` (подмена команды на `python -c "import sys; sys.exit(3)"` → `AgentFailed`).
- [x] **Step 2: FAIL. Step 3: реализовать. Step 4: PASS.**
- [x] **Step 5: [Windows]** ручная проба, как в 1.4.
- [x] **Step 6: Commit** `feat: antigravity cli session`.

---

## Этап 2 — Интерфейс

### Task 2.1: Система тем

**Files:**
- Create: `agent_panel/ui/theme.py`, `themes/default/theme.json`, `themes/default/style.qss`, `themes/default/icons/*.svg`, `themes/default/splash/logo.svg`, `themes/README.md`, `tests/test_theme.py`, `tests/test_no_hardcoded_style.py`

**Interfaces:**
- Produces:
```python
class Theme:
    name: str
    def value(self, dotted_key: str) -> Any         # "colors.accent", "splash.duration_ms"
    def color(self, key: str) -> QColor             # из colors.*
    def icon(self, name: str) -> QIcon              # icons/<name>.svg, fallback на default
    def path(self, rel: str) -> Path | None         # файл темы с fallback
    warnings: list[str]                             # что откатилось на default
def load_theme(name: str, themes_dir: Path = THEMES_DIR) -> Theme   # глубокое слияние с default
def apply_theme(app: QApplication, theme: Theme) -> None             # шрифты + QSS с подстановкой {{a.b}}
```
- `theme.json` default — ключи (значения выбирает строитель, тёмная sci-fi палитра):
  `colors.{bg, panel, panel_alt, text, text_dim, accent, accent2, ok, warn, error, border, user_bubble, agent_bubble}`, `fonts.{ui, mono, size}`, `radius`, `spacing`, `splash.{enabled, duration_ms, grid_color, glow_color, logo}`.
- Иконки (минимум): `send, stop, preview, claude, agy, channel, chat, add, settings, allow, deny, original, warning`.
- Горячая перезагрузка: `Ctrl+Shift+R` в главном окне → `load_theme` + `apply_theme` (подключается в Task 2.3).

- [x] **Step 1: Тесты:**
  - `test_missing_key_falls_back` — тема `custom` без `colors.accent` → значение из default, в `warnings` есть запись;
  - `test_missing_icon_falls_back`;
  - `test_broken_json_falls_back_to_default` — битый `theme.json` → `load_theme` возвращает default + warning, без исключения (Review Focus 5);
  - `test_qss_placeholders_resolved` — после подстановки в QSS нет `{{`;
  - `test_no_hardcoded_style` — в `agent_panel/ui/*.py` нет регулярок `#[0-9a-fA-F]{3,8}\b`, `QColor\(\d`, `\.svg"`, `setFont\(QFont\("` (кроме `theme.py`).
- [x] **Step 2: FAIL. Step 3: реализовать** + `themes/README.md` (таблица ключей `theme.json` и список `objectName`, который пополняется в задачах 2.2–2.5). **Step 4: PASS. Step 5: Commit** `feat: replaceable themes`.

### Task 2.2: Главное окно и каналы

**Files:**
- Create: `agent_panel/ui/main_window.py`, `agent_panel/ui/channel_list.py`, `agent_panel/ui/dialogs.py`, `tests/test_channel_list.py`

**Interfaces:**
- Consumes: `Store`, `Theme`.
- Produces:
  - `ChannelList(QWidget)` (objectName `ChannelList`): `reload(store)`, сигналы `chat_selected(int chat_id)`, `new_chat_requested(int channel_id)`, `new_channel_requested()`; `set_status(chat_id: int, status: Literal["idle","working","needs_permission","new"])` — бейдж у чата и у его канала (у канала — «самый срочный» статус: `needs_permission` > `working` > `new` > `idle`).
  - `NewChannelDialog` — имя, папка (`QFileDialog`), агент `Claude Code` / `Antigravity`; возвращает `(name, Path, agent)`.
  - `SettingsDialog` — тема (список папок в `themes/`), `Show splash`, `Preview translation`.
  - `MainWindow(QMainWindow)` — слева `ChannelList`, справа стек чатов; меню `File > New channel`, `Settings`; `Ctrl+Shift+R` — перезагрузка темы.
- objectName: `ChannelList`, `ChannelItem`, `ChatItem`, `StatusBadge`, `NewChannelDialog`, `SettingsDialog`.

- [x] **Step 1: Тесты (pytest-qt, offscreen):** `test_channels_render_from_store`, `test_channel_badge_priority` (у одного чата `working`, у другого `needs_permission` → у канала `needs_permission`), `test_selecting_chat_emits_signal`.
- [x] **Step 2: FAIL. Step 3: реализовать. Step 4: PASS. Step 5: Commit** `feat: main window and channel list`.

### Task 2.3: Лента чата и поле ввода с превью

**Files:**
- Create: `agent_panel/ui/chat_view.py`, `agent_panel/ui/composer.py`, `tests/test_composer.py`, `tests/test_chat_view.py`

**Interfaces:**
- Consumes: `Message`, `Theme`.
- Produces:
  - `ChatView(QWidget)` (objectName `ChatView`): `show_messages(list[Message])`, `append(Message)`, `update(Message)`. Сообщения агента — Markdown (`QTextBrowser.setMarkdown`) на русском, кнопка `Show original` разворачивает `text_en`. Под ответом — `1.2k tokens`, если есть. `tool` — одна компактная строка, `notice`/`error` — плашки. objectName: `UserBubble`, `AgentBubble`, `ToolLine`, `NoticeLine`, `ErrorLine`, `TokenLabel`, `ShowOriginalButton`.
  - `Composer(QWidget)` (objectName `Composer`): переключатель `Preview` (состояние из `store` `preview`), кнопки `Send` и `Stop`, режимы `"edit_ru" | "translating" | "review_en"`.
    - Send в `edit_ru`: если `needs_translation` → сигнал `translate_requested(str text_ru)` и режим `translating`; иначе сразу `send_requested(str text_en, str text_ru)`.
    - `set_translation(text_en)`: при `Preview` включённом → режим `review_en`, в поле английский текст, его можно править, второй Send → `send_requested(edited_en, original_ru)`; при выключенном → сразу `send_requested`.
    - `translation_failed(msg)` → плашка `Translation lost protected text. Send original?` с кнопками `Send original` / `Edit`.
    - `Stop` активна, пока у чата `busy`; сигнал `stop_requested()`.
    - Кнопка `Send as is` (objectName `SendAsIsButton`) — отправить текст без перевода: `send_requested(text, text)`.

- [x] **Step 1: Тесты:** `test_preview_on_shows_english_and_waits`, `test_preview_off_sends_immediately`, `test_english_input_skips_translation`, `test_send_as_is_bypasses_translation`, `test_translation_failure_offers_original`, `test_show_original_toggles`.
- [x] **Step 2: FAIL. Step 3: реализовать. Step 4: PASS. Step 5: Commit** `feat: chat view and composer with preview`.

### Task 2.4: Карточка разрешения

**Files:**
- Create: `agent_panel/ui/permission_card.py`, `tests/test_permission_card.py`

**Interfaces:**
- Produces: `PermissionCard(QFrame)` (objectName `PermissionCard`): `__init__(request_id, tool, summary)`; кнопки `Allow once`, `Allow in this chat`, `Deny` (objectName `AllowOnceButton`, `AllowChatButton`, `DenyButton`); сигнал `decided(str request_id, str decision)`; после решения карточка блокируется и показывает выбор.

- [x] **Step 1: Тесты:** `test_each_button_emits_decision`, `test_card_locks_after_decision`. **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: permission card`.

### Task 2.5: Связывание: чаты работают параллельно

**Files:**
- Create: `agent_panel/app.py` (класс `ChatController`, функция `main()`), `tests/test_controller.py`
- Modify: `agent_panel/__main__.py` (вызвать `app.main()`), `agent_panel/ui/main_window.py`

**Interfaces:**
- Consumes: всё выше.
- Produces: `ChatController(QObject)` — один на чат:
  - `__init__(chat: Chat, channel: Channel, store: Store, worker: TranslationWorker, session_factory: Callable[[int, Path, str | None], AgentSession])`;
  - сессия агента создаётся лениво при первом `send`, живёт до закрытия пульта;
  - поток данных: Composer `translate_requested` → `worker.submit(f"in:{chat_id}:{n}", ..., "ru","en")` → `Composer.set_translation`; `send_requested` → `store.add_message(role="user")` + `session.send`; `SessionStarted` → `store.set_session_id` **сразу**; `AgentText` → `store.add_message(role="agent", text_en=...)` + `worker.submit(f"out:...","en","ru")` → `store.update_message(text_ru=...)` + `ChatView.update`; `PermissionAsked` → `PermissionCard` в ленте + статус `needs_permission`; `TurnDone` → токены в последнее сообщение агента, статус `idle` или `new` (если чат не открыт); `AgentFailed`/`Notice` → плашки; Composer `stop_requested` → `session.stop_turn()`;
  - сигнал `status_changed(int chat_id, str status)` → `ChannelList.set_status`.
- `session_factory` по `channel.agent`: `ClaudeSession` или `AgySession`. В тестах — `FakeSession`, которая по `send` эмитит заданный список событий.

- [x] **Step 1: Тесты:**
  - `test_two_chats_run_in_parallel` — два контроллера с `FakeSession` (задержка 200 мс), оба получают `TurnDone`, ни один не ждал другого;
  - `test_permission_in_background_chat_sets_badge` — `PermissionAsked` в неоткрытом чате → статус `needs_permission`, карточка ждёт;
  - `test_session_id_saved_on_start` — после `SessionStarted` (до `TurnDone`) в `store` есть id;
  - `test_failed_agent_does_not_affect_other_chat`;
  - `test_message_while_busy_is_queued` — второй `send` во время хода выполняется после `TurnDone`.
- [x] **Step 2: FAIL. Step 3: реализовать. Step 4: PASS.**
- [ ] **Step 5: [Windows]** `python -m agent_panel` (пока без заставки): создать канал `E:\Slack\.probe` с Claude Code, второй — с Antigravity; отправить в оба по сообщению одновременно; оба отвечают по-русски, `Show original` показывает английский, `Ctrl+Shift+R` применяет правку цвета в `theme.json`.
- [ ] **Step 6: Commit** `feat: wire chats, parallel sessions`.

---

## Этап 3 — High-tech заставка

### Task 3.1: Стартовые проверки

**Files:**
- Create: `agent_panel/checks.py`, `tests/test_checks.py`

**Interfaces:**
- Produces: `@dataclass CheckResult(name: str, ok: bool, detail: str)`; `run_checks(store_path: Path, models_dir: Path, theme: Theme, which: Callable[[str], str | None] = shutil.which) -> Iterator[CheckResult]` — по порядку: `DATABASE`, `TRANSLATOR MODELS` (verify_models), `CLAUDE CODE` (`claude --version`, таймаут 5 с), `ANTIGRAVITY CLI` (`agy --version`), `THEME` (`theme.warnings` пусто → OK, иначе `ok=True`, detail с предупреждениями). Ни одна проверка не бросает исключение.

- [x] **Step 1: Тесты:** `test_missing_cli_reports_fail` (`which` → `None`), `test_all_ok_with_fakes`, `test_check_never_raises` (повреждённая база → `ok=False`).
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: startup checks`.

### Task 3.2: Заставка BootSplash

**Files:**
- Create: `agent_panel/ui/splash.py`, `tests/test_splash.py`
- Modify: `agent_panel/app.py` (порядок: тема → заставка с проверками в фоне → главное окно)

**Interfaces:**
- Consumes: `Theme`, `run_checks`.
- Produces: `BootSplash(QWidget)` (objectName `BootSplash`, без рамки, по центру экрана, 900×520):
  - `start(checks: Iterator[CheckResult]) -> None` — проверки идут в `QThread`, каждая строка лога появляется с эффектом печати;
  - сигнал `finished(bool all_ok)`; закрывается сам через `splash.duration_ms` после последней проверки, если все OK; при `FAIL` остаётся и показывает `Continue` (objectName `SplashContinueButton`);
  - `Esc` или клик — пропуск (проверки дорабатывают в фоне, их результат пишется в журнал);
  - отрисовка `paintEvent` при ~60 FPS через `QTimer(16 мс)`. Слои (все цвета из `theme.splash.*`/`theme.colors.*`): перспективная сетка, уходящая к горизонту, с медленным движением; горизонтальная линия сканирования сверху вниз; два-три концентрических кольца HUD с разрывами, вращающиеся в разные стороны, вокруг `splash/logo.svg`; надпись `AGENT PANEL` с мерцающим свечением; внизу лог моноширинным шрифтом: `> DATABASE ............ [ OK ]`;
  - если в настройках `splash = "0"` — заставка не создаётся.
- Анимационная математика (что именно двигается и как) — на усмотрение строителя, в рамках этих слоёв.

- [ ] **Step 1: Тесты:** `test_ok_checks_finish_and_close` (фейковые проверки → `finished(True)`), `test_fail_keeps_splash_with_continue`, `test_escape_skips`, `test_uses_theme_colors` (подменённый `glow_color` попадает в отрисовку: рендер в `QImage` и проверка, что пиксель цвета свечения присутствует).
- [ ] **Step 2–4: FAIL → реализовать → PASS.**
- [ ] **Step 5: [Windows]** запуск `python -m agent_panel`: заставка плавная (без рывков на GL65), лог показывает реальные версии `claude` и `agy`, при переименованной папке `models` видна строка `[FAIL]` и кнопка `Continue`. Master смотрит и даёт добро на вид.
- [ ] **Step 6: Commit** `feat: high-tech boot splash`.

---

## Этап 4 — Доводка и замер экономии

### Task 4.1: README и проверка безопасности

**Files:**
- Create: `README.md`, `tests/test_security_rules.py`

- [ ] **Step 1: Тест `test_security_rules`:** в исходниках `agent_panel/` нет `import socket`, `http.server`, `urllib.request`, `requests`, `shell=True`, `dangerously-skip-permissions`, `bypassPermissions`, `settings.json` (кроме строки в комментарии README).
- [ ] **Step 2: PASS** (если FAIL — исправить код, не тест).
- [ ] **Step 3: README:** установка (Task 0.1 Step 5), конвертация моделей, запуск, как сделать свою тему (ссылка на `themes/README.md`), безопасность: что пульт делает и не делает; предупреждение про запуск без `--bare` (хуки и `.mcp.json` проекта подгружаются — добавлять в каналы только свои проекты).
- [ ] **Step 4: Commit** `docs: readme and security rules test`.

### Task 4.2: Замер экономии токенов — [Windows]

**Files:**
- Create: `Docs/token-savings.md`

- [ ] **Step 1:** Взять 5 типичных задач Master. Каждую выполнить дважды на одном и том же коммите проекта: напрямую в Claude Code на русском и через пульт.
- [ ] **Step 2:** Записать `tokens_in`/`tokens_out` и стоимость из `TurnDone` / `--output-format json` в таблицу, посчитать разницу в процентах.
- [ ] **Step 3:** Вывод в 2–3 строки: оправдалась ли оценка 3–5%. Commit `docs: token savings measurement`.

---

## Порядок и вехи

| Веха | Что Master видит | Задачи |
|---|---|---|
| M0 | Отчёт о качестве перевода и записки о поведении агентов. **Решение: идём дальше?** | 0.1–0.5 |
| M1 | Ядро проверено тестами, агенты отвечают из скрипта | 1.1–1.5 |
| M2 | Рабочий пульт: каналы, параллельные чаты, превью, разрешения, свои темы | 2.1–2.5 |
| M3 | High-tech заставка с настоящими проверками | 3.1–3.2 |
| M4 | README, тест безопасности, замер экономии | 4.1–4.2 |

Отложено (не в этом плане): голосовой ввод Whisper, автоматизация окон desktop-приложений, другие агенты, импорт старой истории, упаковка в exe.
