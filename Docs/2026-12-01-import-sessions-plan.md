# Импорт существующих сессий и перенос тредов между чатами — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Подключить к BabelDeck уже существующие разговоры Master, чтобы продолжать их из пульта и начать тестировать на настоящей работе:
- сессии Claude Code (CLI и вкладка Code в Claude Desktop);
- разговоры Antigravity (IDE и CLI).

Каждая сессия становится тредом в нужном чате нужного проекта; проекты для новых папок создаются сами. Плюс **Move to chat…** — перенос треда в другой чат того же проекта.

**Architecture:** Модуль `agent_panel/importers/` только читает файлы сессий агентов: Claude — JSONL в `~/.claude/projects`, Antigravity — по формату из пробы. Он возвращает список найденных сессий с папкой, заголовком, датой и сообщениями. Диалог **Import sessions** показывает их деревом «папка → сессии», у каждой строки свой столбец **Chat**. Импорт в фоне создаёт проекты, чаты, треды (`agent_session_id` = id сессии) и копирует историю в `messages` как есть, с пометкой `imported`. Продолжение работает как обычно: Claude через `resume`, Antigravity через `--conversation`.

**Tech Stack:** без изменений, новых зависимостей нет.

**Spec — решения Master в чате 2026-12-01:**
1. Подключаем **сессии Claude Code** и **разговоры Antigravity**. Обычные чаты Claude Desktop / claude.ai — нет: они в облаке, CLI их не продолжит.
2. История старой сессии **показывается в треде как есть, без перевода**; у каждого сообщения кнопка **Translate**.
3. В диалоге импорта **у каждой сессии свой столбец Chat**, чтобы сразу разложить их по чатам (Design doc, Roadmap, фазы…). Есть и общий выбор чата для всех отмеченных, по умолчанию **Imported**.
4. В меню треда **Move to chat…** — перенос в другой чат того же проекта вместе с задачей и историей.

**Решения строителя при планировании** (Master может поправить):
- Папка сессии совпадает с проектом BabelDeck, если пути равны после нормализации (`Path.resolve()`, без учёта регистра, `\` = `/`). Новая папка → новый проект с именем папки (имя можно поправить в диалоге) и чатом из столбца Chat.
- Заголовок треда:
  - Claude — строка `summary` сессии, если есть, иначе первое настоящее сообщение пользователя (без служебных `<command-…>` и `isMeta`), до 60 символов;
  - Antigravity — по пробе.
- Язык импортированного сообщения определяется по наличию кириллицы: есть — текст идёт в `text_ru`, нет — в `text_en`. **Translate** заполняет второе поле, дальше работает **Show original**.
- Из истории берутся текст пользователя и агента и вызовы инструментов (короткими строками, как в живых тредах). Результаты инструментов и размышления не берутся. Картинка в истории → строка `[image]`. Больше 2000 сообщений в сессии → берутся последние 2000 и плашка `N earlier messages are not shown. The agent still remembers them.`
- Сессия, файл которой менялся за последние 2 минуты, помечается в диалоге `may be open now` и предупреждает: `Close it in Claude Code / Antigravity before you write here.`
- Подагенты Claude (`isSidechain` / файлы `agent-*.jsonl`) не импортируются как отдельные треды.

## Global Constraints

- Все Global Constraints прошлых планов действуют: без сокетов, без `shell=True`, без правки `settings.json` агентов, без цветов и иконок в коде UI, интерфейс на английском.
- Файлы сессий агентов только **читаются**: никакой записи, переименования или удаления в `~/.claude` и `~/.gemini`. Есть тест: импортёр открывает файлы только на чтение.
- Учитывается `CLAUDE_CONFIG_DIR`, если переменная задана. Иначе — `%USERPROFILE%\.claude`.
- Фикстуры тестов делаются **только** из сессий, созданных пробой в `E:\Slack\.probe`, никогда из реальных разговоров Master.
- Миграция базы v5 → v6 без потери данных: только `ADD COLUMN` и уникальный индекс, копия `panel.db.v5.bak`.
- Разбор больших файлов — в фоновом потоке, окно не замирает.
- `.venv\Scripts\python -m pytest -q` зелёный после каждой задачи.

## Review Focus

1. **Повторный импорт той же сессии.** Не создаёт второй тред: строка в диалоге выключена с пометкой `already in BabelDeck`. База держит уникальность `(agent, agent_session_id)`. Тест в Task 1.
2. **Испорченные или недописанные строки JSONL** (сессия обрывается посреди записи) и очень большие файлы. Плохие строки пропускаются, импорт идёт дальше, в треде плашка `Some lines of this session could not be read.` Тест в Task 2.
3. **Один путь, разное написание** (`E:\Unreal Projects\X` и `e:/unreal projects/x`). Сессия попадает в существующий проект, второй не создаётся. Тест в Task 2.
4. **Move to chat, пока тред работает.** Работа не прерывается, бейджи и Activity обновляются, задача и записи ленты переезжают; в старом чате строка `→ #N moved to <chat>`. Тест в Task 4.
5. **Translate импортированного английского ответа.** Русский текст сохраняется, **Show original** показывает английский; повторное нажатие перевод не дублирует. Тест в Task 5.

---

### Task 0: Проба — [Windows]

**Files:**
- Create: `tools/probe_import.py`, `Docs/import-probe.md`, `tests/fixtures/import/` (только из `.probe`)

- [x] **Step 1: [Windows] Claude Code.**
  - (a) В `E:\Slack\.probe` создать через SDK сессию из трёх ходов, один с инструментом.
  - (b) Найти её JSONL в `~/.claude/projects` (как имя папки зависит от пути). Записать используемые поля: `type`, `sessionId`, `cwd`, `timestamp`, `message.role/content`, `isSidechain`, `isMeta`, строки `summary`.
  - (c) Где хранит сессии вкладка **Code** в Claude Desktop: в той же папке или нет (поискать по `%APPDATA%\Claude` и `~/.claude`). Если в другой — путь и формат.
  - (d) Продолжается ли через SDK с `resume` сессия, начатая во вкладке Code.
  - Скопировать JSONL из (a) в `tests/fixtures/import/claude/`.
- [x] **Step 2: [Windows] Antigravity.**
  - (e) Формат файлов в `~/.gemini/antigravity/conversations`, `antigravity-cli/conversations`, `antigravity-ide/conversations`: JSON, protobuf или другой.
  - (f) Где записана папка проекта разговора и откуда взять заголовок (например, `brain/<id>/`).
  - (g) Читается ли из файлов история сообщений.
  - (h) Продолжает ли `agy -p= … --conversation <id>` разговор, начатый в окне Antigravity IDE (спросить «что я просил в прошлый раз?»).
  - Создать разговор в IDE на папке `.probe`, скопировать его файлы в `tests/fixtures/import/agy/`.
- [x] **Step 3:** Итог в `Docs/import-probe.md`. **Ворота по Antigravity:**
  - (h) не работает → Antigravity выпадает из импорта, остановиться и сказать Master;
  - (h) работает, а (g) нет → импорт Antigravity **без истории**: тред пустой, плашка `History is not available for this Antigravity conversation. The agent still remembers it.`
- [x] **Step 4: Commit** `chore: import probe`.

### Task 1: База v6

**Files:**
- Modify: `agent_panel/store.py`, `tests/test_store.py`

**Interfaces:**
- `messages.imported INTEGER NOT NULL DEFAULT 0`; `threads.imported_at TEXT`; `CREATE UNIQUE INDEX threads_session ON threads(agent, agent_session_id) WHERE agent_session_id IS NOT NULL`.
- `Store.thread_by_session(agent, session_id) -> Thread | None`
- `Store.project_by_path(path: Path) -> Project | None` — нормализация из «Решений строителя».
- `Store.add_imported_thread(chat_id, title, agent, session_id, messages: list[ImportedMessage], note: str | None) -> Thread` — одна транзакция: тред + все сообщения (`imported=1`, `created_at` из сессии) + плашка-сообщение `note`, если есть.
- `Store.move_thread(thread_id, chat_id) -> None` — проверяет, что чат того же проекта, иначе `ValueError`. Переносит `threads.chat_id`, задачу треда (`tasks.chat_id`) и записи ленты с этим `thread_id`. Одна транзакция.

- [x] **Step 1: Тесты:** `test_migration_v5_to_v6`; `test_unique_session_per_agent` (Review Focus 1); `test_project_by_path_normalizes` (Review Focus 3); `test_add_imported_thread_atomic` (ошибка посреди → ничего не записано); `test_move_thread_moves_task_and_feed`; `test_move_to_other_project_rejected`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(store): v6 — imported threads, move between chats`.

### Task 2: Читатели сессий

**Files:**
- Create: `agent_panel/importers/__init__.py`, `agent_panel/importers/claude.py`, `agent_panel/importers/agy.py`, `tests/test_importers.py`

**Interfaces:**
```python
@dataclass(frozen=True) class ImportedMessage: role: Literal["user","agent","tool","notice"]; text: str; at: str
@dataclass(frozen=True) class FoundSession:
    agent: Agent; session_id: str; folder: Path; title: str; updated_at: datetime
    message_count: int; may_be_open: bool          # mtime < 2 мин назад
def claude_roots(env=os.environ) -> list[Path]     # CLAUDE_CONFIG_DIR или ~/.claude, + путь вкладки Code из пробы
def find_claude(roots: list[Path], now: datetime) -> list[FoundSession]     # быстрый проход: заголовок, папка, счётчик
def read_claude(session: FoundSession, limit: int = 2000) -> tuple[list[ImportedMessage], str | None]   # (сообщения, плашка)
def find_agy(home: Path, now: datetime) -> list[FoundSession]               # по формату из import-probe.md
def read_agy(session: FoundSession, limit: int = 2000) -> tuple[list[ImportedMessage], str | None]
```
- Claude: строки `user`/`assistant`. Текст — блоки `text`. `tool_use` → `ToolUse`-строка через существующий `tool_summary`. `tool_result`, `thinking` пропускаются, картинка → `[image]`. `isSidechain`, `isMeta`, служебные `<command-…>` пропускаются. Папка — поле `cwd` (у последней строки, где оно есть).
- Плохие строки JSON пропускаются, считаются. Если пропущено > 0 → плашка из Review Focus 2.
- Файлы открываются только `open(..., "r", encoding="utf-8", errors="replace")`.

- [x] **Step 1: Тесты** (на фикстурах из пробы):
  - `test_claude_find_title_folder_count`;
  - `test_claude_read_roles_and_tools`;
  - `test_claude_skips_meta_sidechain_results`;
  - `test_claude_broken_lines_skipped_with_notice` (Review Focus 2: фикстура с обрезанной последней строкой и мусорной строкой);
  - `test_claude_limit_keeps_last_and_notice`;
  - `test_may_be_open_by_mtime`;
  - `test_claude_config_dir_env`;
  - `test_agy_find_and_read` (или `test_agy_without_history_notice` — по итогам ворот);
  - `test_importers_open_read_only` (подмена `open`: ни одного режима записи).
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: read Claude Code and Antigravity sessions`.

### Task 3: Диалог Import sessions

**Files:**
- Create: `agent_panel/ui/import_dialog.py`, `tests/test_import_dialog.py`
- Modify: `agent_panel/workspace.py`, `agent_panel/ui/main_window.py` (**File → Import sessions…**), `agent_panel/ui/sidebar.py` (меню проекта **Import sessions…**), `tests/test_workspace.py`

**Interfaces:**
- `Workspace.import_sessions(plan: list[ImportItem]) -> None`, где `ImportItem(session: FoundSession, project_name: str, chat: int | str)`: `int` — существующий чат, `str` — имя нового. Работает в фоне (`QThread`): `project_by_path` или `add_project(name, folder, first_chat=<chat>)` → `add_chat`, если нужен → `read_*` → `add_imported_thread`. Сигналы `import_progress(int done, int total)`, `import_finished(int imported, list[str] problems)`.
- `ImportDialog(store, workspace, theme, project_id: int | None = None)` (objectName `ImportDialog`). Из меню проекта — показывает только папку этого проекта.
  - Сверху флажки источников `Claude Code` / `Antigravity` (`ImportSourceClaude`, `ImportSourceAgy`), кнопка `Rescan`.
  - Дерево `ImportTree`:
    - строка папки — флажок, путь, `→ project <имя> (exists)` или `→ new project` с редактируемым именем;
    - строка сессии — флажок, значок агента, дата, заголовок, `N msgs`, столбец **Chat** (`QComboBox`: чаты целевого проекта + `Imported` + `New chat…`), пометки `may be open now` (`ImportMayBeOpen`) и `already in BabelDeck` (строка выключена).
  - Внизу общий список `Into chat` (`ImportIntoChat`): меняет столбец **Chat** у всех отмеченных строк, где Master его не трогал руками. Кнопка `Import` (`ImportButton`) и полоса прогресса.
  - Поиск сессий идёт в фоне; пока он не закончен — `Scanning…`.
- По окончании: список проблем (если есть), сайдбар перечитывается, открывается первый импортированный тред.

- [x] **Step 1: Тесты** (найденные сессии подменяются):
  - `test_tree_groups_by_folder_and_marks_existing_project`;
  - `test_already_imported_disabled`;
  - `test_per_row_chat_and_into_chat_bulk` (общий выбор не перетирает строки, изменённые вручную);
  - `test_new_chat_name_creates_chat`;
  - `test_import_creates_project_chat_threads_with_history`;
  - `test_may_be_open_warning_shown`;
  - `test_project_menu_limits_to_its_folder`;
  - `test_import_runs_in_background_and_reports`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): import sessions dialog`.

### Task 4: Move to chat…

**Files:**
- Modify: `agent_panel/workspace.py`, `agent_panel/ui/thread_pane.py`, `agent_panel/ui/dialogs.py`, `tests/test_workspace.py`, `tests/test_thread_pane.py`

**Interfaces:**
- `Workspace.move_thread(thread_id, chat_id) -> None`:
  - `store.move_thread`;
  - в старом чате запись ленты `status`: `→ #N moved to <chat>`;
  - в новом: `← #N moved from <chat>`;
  - обновить бейджи (`thread_status`) и `activity_changed`;
  - контроллер и сессия треда не трогаются.
- Меню треда `⋯` → `Move to chat…` (иконка `chat`) → `MoveThreadDialog` (`QComboBox` чатов того же проекта, без текущего, + `New chat…`). Если других чатов нет и имя не введено — кнопка `Move` неактивна.
- Первое сообщение треда (с брифами старого чата) не пересылается. Новые треды того же агента в новом чате получают бриф нового чата как обычно.

- [x] **Step 1: Тесты:** `test_move_updates_feeds_both_chats`; `test_move_running_thread_keeps_working` (Review Focus 4: `FakeSession` продолжает ход, `TurnDone` приходит, задача в новом чате → `needs_review`); `test_move_dialog_lists_other_chats_only`; `test_move_to_new_chat`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: move a thread to another chat`.

### Task 5: Импортированная история в треде

**Files:**
- Modify: `agent_panel/ui/chat_view.py` (`ThreadView`), `agent_panel/app.py` (`ThreadController`), `tests/test_thread_view.py`, `tests/test_controller.py`

**Interfaces:**
- Импортированные сообщения рисуются как обычные. Отличия:
  - мелкая метка `imported` (`ImportedLabel`) у первого импортированного сообщения;
  - кнопка **Translate** (`TranslateButton`) у сообщения, где заполнено только одно из `text_ru` / `text_en`.
- `ThreadController.translate_message(message_id)` → задача переводчику (`ru→en` или `en→ru` по тому, что есть) → `update_message` → перерисовка. Пока идёт — `Translating…`; кнопка недоступна. После перевода кнопка исчезает, появляется **Show original**.
- Первое новое сообщение в импортированном треде **не** получает брифы: разговор уже идёт, брифы шлются только в начало новой сессии.
- Импортированный Antigravity-тред без истории — пустая лента с плашкой из Task 0.

- [x] **Step 1: Тесты:** `test_imported_marker_and_translate_button`; `test_translate_fills_other_language_once` (Review Focus 5); `test_no_brief_on_first_message_of_imported_thread`; `test_resume_uses_imported_session_id` (`FakeSession` получает `session_id` из импорта).
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: imported history with on-demand translation`.

### Task 6: Проверка Master и документация

- [ ] **Step 1: [Windows] Проверка:**
  1. **File → Import sessions…** — в дереве твои папки проектов (DieselDrive, VoxelGame, dcc-mcp…) с сессиями Claude Code и, если проба разрешила, Antigravity.
  2. Разложить сессии одного проекта по чатам столбцом **Chat** (Design doc / Roadmap / Phase 1), остальное — в **Imported**. Нажать **Import**.
  3. В импортированном треде видна старая история; **Translate** у английского ответа; написать новое сообщение — агент помнит прошлый разговор.
  4. Повторный импорт — эти сессии отмечены `already in BabelDeck`.
  5. **Move to chat…** у старого треда из General → в Phase 1; задача и строки ленты переехали.
  6. Сессия, открытая сейчас в Claude Code, помечена `may be open now`.
- [x] **Step 2:** README — раздел «Импорт сессий»:
  - что импортируется и что нет (облачные чаты claude.ai);
  - история без перевода и **Translate**;
  - пульт только читает файлы агентов;
  - «закрой сессию там, прежде чем писать здесь»;
  - **Move to chat…**.

  `themes/README.md` — новые objectName. `CLAUDE.md` — план выполнен.
- [x] **Step 3: Commit** `docs: import sessions and move threads`.

---

## Порядок

| Веха | Что видит Master | Задачи |
|---|---|---|
| I1 | Где и в каком виде лежат его сессии; решение по Antigravity | T0 |
| I2 | База и чтение сессий (тесты) | T1–T2 |
| I3 | Диалог импорта, перенос тредов | T3–T4 |
| I4 | Старая история в тредах, перевод по кнопке, проверка | T5–T6 |

Не делаем: импорт облачных чатов claude.ai, двустороннюю синхронизацию с Claude Code / Antigravity, перенос треда в другой проект, импорт сессий подагентов отдельными тредами.
