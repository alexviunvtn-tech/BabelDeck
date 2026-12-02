# Инструменты треда: продолжение в новом треде, `/`-команды, правка сообщения, фоновые задачи, открыть в терминале — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Порядок:** начинать **после** `Docs/2026-12-01-projects-chats-plan.md` (BabelDeck v3). Здесь уже есть Project → Chat → Thread, `ThreadController`, `ThreadView`, база v4.

**Goal:** Пять улучшений треда, подсмотренных у Mr. Mak Workspace (только идеи, код не берём):
1. **Continue in new thread** — длинный тред передаёт работу новому треду через передаточную записку. Это экономит токены: новый тред начинается коротким.
2. **`/`-команды и скиллы** — автодополнение в поле ввода, переводчик их не трогает.
3. **Edit** своего сообщения в треде Claude Code — разговор откатывается к этому месту и продолжается с исправленным текстом.
4. **Счётчик фоновых задач** Claude Code (субагенты, фоновые команды) в шапке треда, с остановкой.
5. **Open in terminal** — тред открывается в Windows Terminal как обычная сессия CLI.

**Architecture:**
- **Continue in new thread.** Старый тред по фиксированному промпту пишет записку, новый тред того же чата получает её как контекст по ссылке.
- **Команды.** Список берётся из `ClaudeSDKClient.get_server_info()` и кэшируется по проекту; маска перевода прячет `/команду`.
- **Edit.** Сессия Claude пересоздаётся с `resume` + `resume_session_at` + `fork_session`; сообщения после правки скрываются в пульте.
- **Фоновые задачи.** `TaskStartedMessage`, `TaskProgressMessage`, `TaskNotificationMessage` превращаются в события пульта; остановка — `stop_task`.
- **Терминал.** Пульт закрывает свою сессию треда и запускает `wt.exe … claude --resume <id>`; тред блокируется до **Resume here**.

**Tech Stack:** без изменений и без новых зависимостей.

**Spec:**
- Выбор Master в чате 2026-12-01: пункты 1–4 и 7 из разбора Mr. Mak Workspace. Голос и шаблоны тредов — потом, отдельно.
- Официальная документация Claude Agent SDK (Python):
  - `fork_session: bool` — при `resume` создать новую сессию вместо продолжения исходной;
  - `resume_session_at: str | None` — при возобновлении загрузить разговор только до сообщения с этим UUID включительно (SDK ≥ 0.2.137);
  - `resume_drops_turn: str | None` — UUID отбрасываемого промпта; CLI откажется, если в отбрасываемом диапазоне есть чужие записи (SDK ≥ 0.2.137, Claude Code ≥ 2.1.223);
  - `ClaudeSDKClient.get_server_info()` — информация инициализации, включая доступные команды;
  - `TaskStartedMessage`, `TaskProgressMessage`, `TaskNotificationMessage` — фоновые задачи: Bash в фоне, Monitor, субагенты, удалённые агенты. Статусы `completed`, `failed`, `stopped`;
  - `stop_task(task_id)`.

  У Master: SDK 0.2.189, Claude Code 2.1.332 — требования выполнены.

**Решения строителя при планировании** (Master может поправить):
- Порог «длинного треда» — **40 сообщений** (твои + ответы агента), как у Mr. Mak. Меняется в **Settings**, `0` выключает подсказку. Кнопка в меню треда работает всегда.
- Задача при продолжении **переезжает** в новый тред. Старый тред остаётся как есть, с плашкой `Continued in #N`.
- **Edit** — только в тредах Claude Code и только когда тред не работает. Файлы, изменённые агентом, **не откатываются** (как у Mr. Mak): плашка честно говорит об этом. Скрытые сообщения не удаляются из базы, а помечаются скрытыми, поиск их не находит.
- `/`-команды: список появляется после первого ответа Claude в проекте (до этого — подсказка). Для Antigravity — только если Task 0 найдёт у `agy` список команд, иначе нет.
- **Open in terminal**: для Antigravity — только если Task 0 найдёт интерактивный запуск с продолжением разговора, иначе пункт выключен с подсказкой.

## Global Constraints

- Все Global Constraints прошлых планов действуют: без сокетов, без `shell=True`, аргументы процессов списком, без правки `settings.json` агентов, без цветов и иконок в коде UI, интерфейс на английском.
- Id сессии перед подстановкой в командную строку проверяется регуляркой `^[0-9a-fA-F-]{8,64}$`, иначе действие недоступно.
- Миграция базы v4 → v5 **без потери данных**: только `ADD COLUMN`, копия `panel.db.v4.bak`.
- Точный текст промпта передаточной записки (агенты видят его как есть):
```
Write a handoff note for a fresh session that will continue this work.
Include: the goal, what is done, decisions made and why, files touched, open problems, the next steps.
At most 300 words. Output only the note.
```
- Первое сообщение нового треда при продолжении собирается обычным `build_prompt` (брифы проекта и чата + вложения, если есть) со ссылкой на записку:
```
Context from thread #12 (handoff note):
<записка>

Task:
Continue the work described in the handoff note.<если Master дописал текст: пустая строка и его текст>
```
- `.venv\Scripts\python -m pytest -q` зелёный после каждой задачи.

## Review Focus

1. **Правка раннего сообщения.** Всё после него скрыто в пульте; агент действительно «не помнит» скрытые ходы (новая ветка сессии); задача снова `working`. Пока тред работает, **Edit** недоступен. Тесты в Task 3, факт про память — в Task 0.
2. **Продолжение, пока тред работает, или записка не пришла** (ошибка агента, Stop). Продолжение ждёт конца хода. Без записки новый тред не создаётся, в старом — плашка с причиной. Тест в Task 1.
3. **Тред открыт в терминале, а Master пишет в пульте.** Поле ввода заблокировано до **Resume here**, двух писателей в одну сессию нет. Тест в Task 5.
4. **`/команда` с русскими аргументами** (`/review проверь подвеску`). Команда уходит дословно, аргументы переводятся. Тест в Task 2.
5. **Фоновые задачи после конца хода, после Stop, после перезапуска пульта.** Счётчик живёт, пока сессия открыта. Уведомление о неизвестной задаче игнорируется. После перезапуска счётчик пуст и не выдумывает задачи. Тест в Task 4.

---

### Task 0: Проба — [Windows]

**Files:**
- Create: `tools/probe_thread_tools.py`, `Docs/thread-tools-probe.md`

- [ ] **Step 1: [Windows]** Claude, тестовая папка `E:\Slack\.probe`:
  - (a) три хода в одной сессии. Записать, откуда брать UUID сообщений пользователя и агента: поля `uuid` у `UserMessage`/`AssistantMessage` в Python SDK или файл сессии в `%USERPROFILE%\.claude\projects\…\<session>.jsonl`;
  - (b) новый клиент с `resume`, `resume_session_at=<uuid ответа на ход 1>`, `fork_session=True`, `resume_drops_turn=<uuid промпта хода 2>`. Спросить «что я просил во втором сообщении?» и записать, забыт ли ход 2 и какой новый `session_id`;
  - (c) `get_server_info()` — точные ключи списка команд и скиллов, есть ли описание;
  - (d) ход с субагентом и ход с фоновой командой — какие `Task*Message` пришли, с какими полями; работает ли `stop_task`.
- [ ] **Step 2: [Windows]** Терминал:
  - (e) `wt.exe -d E:\Slack\.probe claude --resume <id>` — открылась та же сессия. Сделать в терминале один ход, закрыть, затем ход из SDK с `resume` — видит ли Claude ход из терминала;
  - (f) есть ли у `agy` интерактивный запуск с продолжением разговора (`agy --help`; попробовать `agy --conversation <id>` без `-p`);
  - (g) есть ли у `agy` список `/`-команд (справка, вывод `init`).
- [ ] **Step 3:** Всё записать в `Docs/thread-tools-probe.md`. **Ворота:** если (b) не забывает ход 2 или CLI отказывает — остановиться и сказать Master: тогда **Edit** станет «новый тред с исправленным сообщением», а Task 3 меняется.
- [ ] **Step 4: Commit** `chore: thread tools probe`.

### Task 1: Continue in new thread

**Files:**
- Modify: `agent_panel/store.py` (v5), `agent_panel/workspace.py`, `agent_panel/app.py`, `agent_panel/ui/thread_pane.py`, `agent_panel/ui/dialogs.py` (Settings), `tests/test_store.py`, `tests/test_workspace.py`, `tests/test_thread_pane.py`

**Interfaces:**
- База v5: `messages.hidden INTEGER NOT NULL DEFAULT 0`, `messages.sdk_uuid TEXT`, `threads.continued_in INTEGER`. Миграция v4 → v5 по правилам Global Constraints. `messages(thread_id)` по умолчанию без скрытых; `search` их не ищет.
- `HANDOFF_PROMPT` — константа с точным текстом из Global Constraints, в `agent_panel/orders.py`.
- `Workspace.continue_thread(thread_id: int, extra_ru: str = "") -> None`:
  1. если тред работает — ставит продолжение в очередь до `TurnDone`;
  2. отправляет в старый тред `HANDOFF_PROMPT` (без перевода, в ленте треда — строка `Writing handoff note…`);
  3. по `TurnDone`: последний ответ агента — записка. Создаётся тред в том же чате, тот же агент, модель и effort, заголовок `<старый> (cont.)`;
  4. первое сообщение нового треда — `build_prompt` со ссылкой на записку и текстом из Global Constraints;
  5. задача переезжает (`task.thread_id = новый`, статус `working`); `threads.continued_in = новый`; в старом треде плашка `Continued in #N`; в ленте чата `↪ #12 continued in #15`.

  `AgentFailed` или Stop вместо записки → плашка `Handoff note failed: <причина>. Nothing was moved.`
- Подсказка: после каждого `TurnDone`, если видимых сообщений в треде ≥ `handoff_after` (Settings, по умолчанию `40`, `0` = выкл.) и подсказка в этом треде ещё не закрывалась, над полем ввода полоса `HandoffBanner`: `This thread is long: every turn re-reads all of it.` и кнопки `Continue in new thread` / `Not now`.
- Меню треда `⋯` → `Continue in new thread…` → диалог с необязательным полем `Anything to add?` (по-русски, переводится как обычное сообщение).

- [ ] **Step 1: Тесты:**
  - `test_migration_v4_to_v5`;
  - `test_continue_creates_thread_with_handoff_context` (точный текст промпта);
  - `test_task_moves_to_new_thread`;
  - `test_continue_waits_for_running_turn`;
  - `test_handoff_failure_moves_nothing` (Review Focus 2);
  - `test_banner_after_threshold_and_not_now_remembered`;
  - `test_threshold_zero_disables_banner`;
  - `test_new_thread_keeps_model_and_effort`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: continue a long thread in a new one`.

### Task 2: `/`-команды и скиллы

**Files:**
- Modify: `agent_panel/agents/claude.py`, `agent_panel/agents/events.py`, `agent_panel/translate/protect.py`, `agent_panel/ui/composer.py`, `agent_panel/ui/chat_feed_view.py`, `agent_panel/app.py`, `tests/test_protect.py`, `tests/test_composer.py`, `tests/test_claude_session.py`

**Interfaces:**
- Событие `CommandsAvailable(thread_id, commands: tuple[tuple[str, str], ...])` — имя без `/` и описание. Эмитится `ClaudeSession` один раз после подключения клиента, из `get_server_info()`; ключи — по `Docs/thread-tools-probe.md`.
- Кэш по проекту: настройка `commands:<project_id>` (JSON, последний полученный список). Composer треда и чата берёт `completions` отсюда.
- `Composer`: `/` в начале сообщения, или сразу после `@claude ` в ленте чата, открывает список `/name — description`. Вставляется `/name `. Пустой кэш → одна неактивная строка `Commands appear after the first Claude reply in this project.`
- `protect.mask`: `/команда` (латиница, цифры, `-`, `_`, `:`) в начале строки или после ведущего `@агент ` маскируется целиком. Аргументы после неё переводятся.

- [ ] **Step 1: Тесты:** `test_mask_slash_command_keeps_args_translatable` (Review Focus 4: `/review проверь подвеску` → `/review` под маской, `проверь подвеску` нет); `test_slash_in_middle_not_masked` (`путь a/b`); `test_session_emits_commands_from_server_info` (фейковый клиент); `test_commands_cached_per_project`; `test_completer_shows_commands_after_slash`; `test_completer_after_mention_in_feed`; `test_empty_cache_hint`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: slash commands and skills autocomplete`.

### Task 3: Edit сообщения

**Files:**
- Modify: `agent_panel/agents/claude.py`, `agent_panel/agents/base.py`, `agent_panel/app.py`, `agent_panel/ui/chat_view.py` (`ThreadView`), `agent_panel/ui/composer.py`, `agent_panel/store.py`, `tests/test_claude_session.py`, `tests/test_controller.py`, `tests/test_thread_view.py`

**Interfaces:**
- `UUID` сообщений: `ClaudeSession` эмитит их вместе с событиями (`SessionStarted` уже есть; добавить `sdk_uuid` в `AgentText` и новое `UserAccepted(thread_id, sdk_uuid)`) по способу из пробы. `ThreadController` пишет их в `messages.sdk_uuid`.
- `AgentSession.supports_edit: bool` — `True` у Claude, `False` у Antigravity.
- `ClaudeSession.rewind(at_uuid: str | None, drop_turn_uuid: str) -> None`:
  - закрывает клиента;
  - следующий клиент создаётся с `resume=session_id`, `resume_session_at=at_uuid`, `fork_session=True`, `resume_drops_turn=drop_turn_uuid`;
  - `at_uuid=None` (правится первое сообщение треда) → новая сессия без `resume`, первое сообщение снова собирается с брифами.
- `ThreadController.edit(message_id: int, text_en: str, text_ru: str) -> None`:
  - сообщение и всё после него → `hidden=1`;
  - `rewind(at = sdk_uuid последнего видимого ответа агента до него, drop = sdk_uuid правленого)`;
  - отправка нового текста; задача → `working`;
  - плашка `Edited: the agent continues from here. Files it changed after this point were not undone.`
- `ThreadView`: у своих сообщений в треде Claude при наведении кнопка **Edit** (`EditMessageButton`), неактивна, пока тред работает или у сообщения нет `sdk_uuid`. Нажатие → `Composer` в режиме правки: русский текст сообщения в поле, полоса `EditBanner`: `Editing a sent message: everything after it in this thread will be replaced.` + `Cancel`. Дальше — обычный перевод и превью.

- [ ] **Step 1: Тесты:**
  - `test_edit_hides_message_and_after` (Review Focus 1);
  - `test_rewind_options` (фабрика клиента запоминает `resume`, `resume_session_at`, `fork_session`, `resume_drops_turn`);
  - `test_edit_first_message_starts_fresh_with_briefs`;
  - `test_edit_disabled_while_busy_or_no_uuid`;
  - `test_agy_thread_has_no_edit`;
  - `test_new_session_id_saved_after_fork`;
  - `test_hidden_not_found_by_search`;
  - `test_cancel_edit_restores_composer`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: edit a sent message in Claude threads`.

### Task 4: Фоновые задачи

**Files:**
- Modify: `agent_panel/agents/events.py`, `agent_panel/agents/claude.py`, `agent_panel/app.py`, `agent_panel/ui/thread_pane.py`, `tests/test_claude_session.py`, `tests/test_thread_pane.py`

**Interfaces:**
- События: `BackgroundStarted(thread_id, task_id, kind, description)` (`kind` из `task_type`: `local_bash` → `command`, `local_agent` → `subagent`, остальное — как есть), `BackgroundProgress(thread_id, task_id, description, last_tool)`, `BackgroundDone(thread_id, task_id, status, summary)`. Переводятся из `TaskStartedMessage`, `TaskProgressMessage`, `TaskNotificationMessage` в `claude_message_to_events`.
- `ClaudeSession.stop_background(task_id)` → `stop_task(task_id)` в цикле сессии.
- `ThreadHeader`: значок `BackgroundCounter` (`⚙ 2 running`), скрыт при нуле. Клик → список `BackgroundList`: описание, тип, последний инструмент, кнопка `Stop` у каждого.
- `BackgroundDone` → строка в ленте треда (стиль `ToolLine`): `✓ Subagent finished: <summary>` / `✗ … failed` / `■ … stopped`. Описания и итоги идут без перевода, как строки инструментов.
- Закрытие сессии (закрытие пульта, Open in terminal, удаление треда) обнуляет счётчик.

- [ ] **Step 1: Тесты:** `test_task_messages_to_events` (на структурах из пробы); `test_counter_counts_and_hides`; `test_stop_calls_stop_task`; `test_unknown_task_notification_ignored` (Review Focus 5); `test_counter_survives_turn_done`; `test_counter_cleared_on_close`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: background tasks counter`.

### Task 5: Open in terminal

**Files:**
- Create: `agent_panel/terminal.py`, `tests/test_terminal.py`
- Modify: `agent_panel/app.py`, `agent_panel/ui/thread_pane.py`, `agent_panel/ui/composer.py`, `tests/test_thread_pane.py`

**Interfaces:**
```python
def terminal_command(agent: Agent, project_path: Path, session_id: str,
                     which=shutil.which) -> list[str] | None
    # claude: ["wt.exe", "-d", str(project_path), "claude", "--resume", session_id]
    #         без wt.exe → ["cmd.exe", "/c", "start", "", "/d", str(project_path), "claude", "--resume", session_id]
    # agy: команда из Docs/thread-tools-probe.md или None
    # session_id не проходит регулярку из Global Constraints → None
def open_in_terminal(cmd: list[str]) -> None   # subprocess.Popen(cmd), без shell=True, без ожидания
```
- Меню треда `⋯` → `Open in terminal`. Недоступно, если у треда нет сессии или `terminal_command` вернул `None`; подсказка с причиной.
- Перед запуском — `ThreadController.detach()`: закрыть сессию пульта (дождаться конца хода или спросить `Stop and open?`). Затем тред в состоянии `in_terminal`: значок `InTerminalBadge` в шапке; поле ввода заблокировано, полоса `This thread is open in a terminal. Close it there, then click Resume here.` + кнопка `Resume here` (`ResumeHereButton`). Клик снимает блок, сессия поднимется лениво с `resume` при следующем сообщении.
- Состояние `in_terminal` хранится только в памяти: после перезапуска пульта тред снова обычный.

- [ ] **Step 1: Тесты:** `test_wt_command`; `test_cmd_fallback_without_wt`; `test_bad_session_id_gives_none`; `test_agy_per_probe` (по `thread-tools-probe.md`); `test_detach_blocks_composer_until_resume` (Review Focus 3); `test_menu_disabled_without_session`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: open a thread in the terminal`.

### Task 6: Проверка Master и документация

- [ ] **Step 1: [Windows] Проверка:**
  1. Тред Claude, `/` в поле ввода → список твоих скиллов и команд; `/review проверь…` уходит с командой как есть.
  2. Отправить два сообщения, **Edit** первого → второе скрыто, агент его не помнит, плашка про файлы.
  3. Попросить агента запустить субагента или фоновую команду → в шапке `⚙ 1 running`, `Stop` работает, по окончании строка в ленте.
  4. Меню `⋯` → `Continue in new thread…` → записка в старом треде, новый тред `(cont.)` продолжает работу, задача переехала, в ленте чата `↪`.
  5. **Settings:** порог 3 сообщения → полоса подсказки появляется; вернуть 40.
  6. `Open in terminal` → Windows Terminal с той же сессией; поле ввода в пульте заблокировано; после закрытия терминала **Resume here** → агент помнит ход из терминала.
- [ ] **Step 2:** README — раздел «Инструменты треда» по всем пяти пунктам, с ограничениями: Edit и фоновые задачи — только Claude Code; Edit не откатывает файлы; Antigravity в терминале — по итогам пробы. `themes/README.md` — новые objectName. `CLAUDE.md` — план выполнен.
- [ ] **Step 3: Commit** `docs: thread tools`.

---

## Порядок

| Веха | Что видит Master | Задачи |
|---|---|---|
| T1 | Факты пробы; если откат не работает — его решение | T0 |
| T2 | Продолжение длинного треда | T1 |
| T3 | `/`-команды, правка сообщения | T2–T3 |
| T4 | Фоновые задачи, открыть в терминале | T4–T5 |
| T5 | Проверка, документация | T6 |

Не делаем: откат файлов при правке (`enable_file_checkpointing`/`rewind_files` — возможно позже), правку в тредах Antigravity, разбор экрана терминала для кнопок разрешений, голосовой ввод и шаблоны тредов (отдельный план).
