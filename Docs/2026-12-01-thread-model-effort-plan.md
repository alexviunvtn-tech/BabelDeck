# Модель и effort для каждого треда — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Порядок:** этот план начинается **только после** того, как выполнен `Docs/2026-12-01-translation-engines-plan.md`.

**Goal:** Master выбирает модель и effort для каждого треда: при создании и в любой момент из шапки треда. Значения по умолчанию для Claude Code и Antigravity задаются в **Settings**. Под каждым ответом видно, какой моделью и с каким effort он сделан.

**Architecture:** Выбор хранится у треда, ответ агента помнит выбор, с которым был сделан. Сессия получает выбор при создании и метод `set_choice()`, который действует со следующего хода:
- Claude Code: клиент SDK пересоздаётся с `resume` и новыми `model`/`effort`;
- Antigravity: процесс `agy` перезапускается с `--conversation`, `--model`, `--effort`.

Список моделей Claude — константа из официальной документации. Список моделей Antigravity берётся из `agy models` на ноутбуке Master, потому что неизвестное имя модели роняет `agy`.

**Tech Stack:** без изменений и без новых зависимостей.

**Spec:** решение Master в чате 2026-12-01: «могу ли я для тредов выбирать модель и effort» → да. Предложение, которое Master принял, запуская этот план:
- в шапке треда списки **Model** и **Effort**, действуют со следующего хода;
- в **Settings** значения по умолчанию для каждого агента;
- в **New thread** те же списки;
- под ответом — модель и effort рядом с токенами.

Официальные факты:
- Claude Agent SDK, `ClaudeAgentOptions`: `model: str | None` (псевдоним или полное имя), `effort: Literal["low","medium","high","xhigh","max"] | None`. На моделях без `xhigh` он откатывается на `high`.
- Antigravity CLI: `--model <slug>`, список — `agy models`; `--effort low|medium|high|xhigh|max`, доступные значения зависят от модели. Неизвестная модель → `agy` завершается с ошибкой, без отката на другую.

## Global Constraints

- Все Global Constraints из прошлых планов действуют: без сокетов, без `shell=True`, аргументы процесса — списком, без правки `settings.json` агентов, без цветов и иконок в коде UI, интерфейс на английском.
- Пункт **Default** в любом списке = флаг или поле **не передаётся**: агент работает со своим выбором по умолчанию.
- Пульт не угадывает названия моделей Antigravity: в списке только то, что вернул `agy models`.
- Миграция базы v2 → v3 **без потери данных**: только `ALTER TABLE … ADD COLUMN`, копия `panel.db.v2.bak` перед ней.
- `.venv\Scripts\python -m pytest -q` зелёный после каждой задачи.

## Review Focus

1. **Смена модели во время хода.** Идущий ход доходит на старой модели, следующий — на новой. Ответ подписан той моделью, которая его сделала. Тест в Task 3.
2. **Сохранённой модели Antigravity больше нет** (Google убрал её из `agy models`). Тред работает на **Default**, в треде появляется плашка, падения нет. Тест в Task 4.
3. **Antigravity перезапускается при смене.** Разговор продолжается: `--conversation` с тем же id. Master видит плашку `Antigravity restarts on your next message (about 35 s).`. Тест в Task 3.
4. **Default ничего не передаёт:** ни `--model`/`--effort`, ни `model`/`effort` в опциях SDK. Тест в Task 3.
5. **Effort, который выбранная модель Antigravity не поддерживает.** В списке недоступен. Если сохранён раньше — сбрасывается на Default с плашкой. Тест в Task 4.

---

## Карта изменений

```
agent_panel/store.py            v3: chats.model, chats.effort; messages.model, messages.effort        (T1)
agent_panel/agents/models.py    NEW: CLAUDE_MODELS, EFFORTS, Choice, AgyCatalog (agy models), fix_choice (T2)
agent_panel/agents/claude.py    model/effort в опциях, set_choice()                                 (T3)
agent_panel/agents/agy.py       --model/--effort, set_choice() → перезапуск процесса                 (T3)
agent_panel/agents/base.py      set_choice() в общем контракте                                       (T3)
agent_panel/app.py              session_factory передаёт выбор; ChatController подписывает ответы      (T4)
agent_panel/workspace.py        новый тред берёт значения по умолчанию из Settings                    (T4)
agent_panel/ui/thread_pane.py   ModelCombo, EffortCombo в шапке                                     (T5)
agent_panel/ui/dialogs.py       NewThreadDialog + Settings → Agents                                  (T5)
agent_panel/ui/chat_view.py     TokenLabel: «1.2k tokens · opus · high»                              (T5)
agent_panel/checks.py           ANTIGRAVITY MODELS: n found                                         (T5)
tools/probe_models.py           NEW (T0)          Docs/model-effort-probe.md  NEW (T0)
```

---

### Task 0: Проба — [Windows]

**Files:**
- Create: `tools/probe_models.py`, `Docs/model-effort-probe.md`

- [ ] **Step 1: [Windows]** `python tools/probe_models.py agy` запускает `agy models` и сохраняет сырой вывод. Затем на тестовой папке `E:\Slack\.probe`: один ход `agy -p … --model <первая модель> --effort low`; второй ход с `--conversation <id>` и **другой** моделью. Записать: формат вывода `agy models` (как в нём видны допустимые effort для модели, если видны), помнит ли агент первый ход после смены модели, время старта процесса.
- [ ] **Step 2: [Windows]** `python tools/probe_models.py claude`: через SDK один ход с `model="sonnet", effort="low"`, затем новый клиент с `resume=<session_id>`, `model="opus", effort="high"`. Записать: принимаются ли псевдонимы `opus`, `sonnet`, `haiku` и полные имена; помнит ли агент первый ход; где в событиях SDK видна фактическая модель (если видна).
- [ ] **Step 3:** Итог в `Docs/model-effort-probe.md`:
  - точный список псевдонимов моделей Claude для `CLAUDE_MODELS` по официальной странице настройки моделей Claude Code плюс результат пробы;
  - как разбирать вывод `agy models`.

  Если смена модели с `resume` / `--conversation` теряет контекст разговора — **остановиться и сказать Master**: тогда смена модели в шапке будет открывать новый тред, это меняет Task 3–5.
- [ ] **Step 4: Commit** `chore: model and effort probe`.

### Task 1: База v3

**Files:**
- Modify: `agent_panel/store.py`, `tests/test_store.py`

**Interfaces:**
- `Chat` + поля `model: str | None`, `effort: str | None`. `Message` + поля `model: str | None`, `effort: str | None`.
- `Store.__init__`: при `user_version == 2` → копия `panel.db.v2.bak` → `ALTER TABLE chats ADD COLUMN model TEXT; … effort TEXT; ALTER TABLE messages ADD COLUMN model TEXT; … effort TEXT;` → `user_version = 3`. Новая база создаётся сразу v3. Ветка v1 → v2 остаётся и продолжается до v3.
- `add_chat(channel_id, title, agent, model=None, effort=None) -> Chat`
- `set_chat_choice(chat_id, model: str | None, effort: str | None) -> None`
- `add_message(..., model=None, effort=None)`; `update_message` принимает `model`, `effort`.

- [ ] **Step 1: Тесты:** `test_migration_v2_to_v3_keeps_data` (v2-база с каналом, тредом и сообщением → всё на месте, новые поля `None`, есть `panel.db.v2.bak`, `user_version == 3`); `test_migration_v1_goes_to_v3`; `test_chat_choice_roundtrip`; `test_message_remembers_choice`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(store): v3 — model and effort per thread and reply`.

### Task 2: Каталог моделей

**Files:**
- Create: `agent_panel/agents/models.py`, `tests/test_models.py`, `tests/fixtures/agy/models.txt` (сырой вывод из Task 0)

**Interfaces:**
```python
EFFORTS = ("low", "medium", "high", "xhigh", "max")
CLAUDE_MODELS: tuple[str, ...]        # из Docs/model-effort-probe.md; пункт Default добавляет UI
@dataclass(frozen=True) class Choice: model: str | None = None; effort: str | None = None   # None = Default
@dataclass(frozen=True) class AgyModel: slug: str; label: str; efforts: tuple[str, ...]      # пусто = любые из EFFORTS
def parse_agy_models(output: str) -> list[AgyModel]
class AgyCatalog:
    def __init__(self, run=subprocess.run, agy_path: Callable[[], str] = find_agy)
    def models(self, refresh: bool = False) -> list[AgyModel]   # `agy models`, таймаут 20 с, кэш в памяти; ошибка → []
def fix_choice(agent: Agent, choice: Choice, agy: list[AgyModel]) -> tuple[Choice, str | None]
    # claude: модель не из CLAUDE_MODELS → не трогать (полное имя допустимо), effort не из EFFORTS → None + причина
    # agy: модель не в списке → Choice(None, None) + "Model {m} is no longer available: using Default."
    #      effort не из efforts модели → Choice(m, None) + "Effort {e} is not available for {m}: using Default."
```

- [ ] **Step 1: Тесты:** `test_parse_agy_models_fixture` (настоящий вывод из Task 0); `test_parse_garbage_returns_empty`; `test_catalog_caches_and_refreshes` (заглушка `run` считает вызовы); `test_catalog_error_returns_empty`; `test_fix_choice_unknown_agy_model` (Review Focus 2); `test_fix_choice_unsupported_effort` (Review Focus 5); `test_fix_choice_claude_full_name_kept`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: model catalog`.

### Task 3: Сессии принимают выбор

**Files:**
- Modify: `agent_panel/agents/base.py`, `agent_panel/agents/claude.py`, `agent_panel/agents/agy.py`, `tests/test_claude_session.py`, `tests/test_agy_session.py`

**Interfaces:**
- `AgentSession.__init__(chat_id, cwd, session_id, choice: Choice = Choice())`; `set_choice(choice: Choice) -> None` — действует со следующего хода; `choice` (свойство) — выбор, с которым **пойдёт** следующий ход; `turn_choice` — выбор хода, который идёт сейчас или шёл последним (для подписи ответа).
- `ClaudeSession._options()`: `model=choice.model`, `effort=choice.effort` передаются, только если не `None`. `set_choice` → флаг «пересоздать клиента»: перед следующим ходом `_drop_client()` и новый клиент с `resume=self.session_id`.
- `AgySession._spawn()`: `cmd = command + FLAGS + conversation + (["--model", m] if m) + (["--effort", e] if e)`. `set_choice` → если процесс жив: после текущего хода (или сразу, если хода нет) процесс закрывается так же, как в `close()`, но без очистки очереди. Следующий ход поднимает новый процесс с `--conversation`. Сессия эмитит `Notice("Antigravity restarts on your next message (about 35 s).")`.

- [ ] **Step 1: Тесты:**
  - `test_claude_default_passes_nothing` (фабрика клиента запоминает опции: нет `model`/`effort`, Review Focus 4);
  - `test_claude_choice_in_options`;
  - `test_claude_switch_recreates_client_with_resume` (второй клиент получает `resume` и новую модель);
  - `test_claude_switch_during_turn_applies_next` (Review Focus 1: `turn_choice` хода 1 — старый, хода 2 — новый);
  - `test_agy_default_has_no_flags`;
  - `test_agy_flags_in_command` (команда — `python` с фейковым скриптом, который пишет свои аргументы в файл);
  - `test_agy_switch_restarts_with_conversation` (Review Focus 3: второй запуск содержит `--conversation <id>` и новый `--model`, есть `Notice`).
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(agents): model and effort per session`.

### Task 4: Тред хранит выбор, ответы подписаны

**Files:**
- Modify: `agent_panel/app.py`, `agent_panel/workspace.py`, `tests/test_workspace.py`, `tests/test_controller.py`

**Interfaces:**
- Ключи Settings: `claude_model`, `claude_effort`, `agy_model`, `agy_effort`; пустая строка = Default.
- `Workspace.post` / `assign` / `New thread`: новый тред создаётся с выбором из Settings (или из диалога New thread, Task 5), выбор **копируется** в тред. Смена значений по умолчанию потом старые треды не меняет.
- `session_factory(chat, store)` передаёт `Choice(chat.model, chat.effort)`, предварительно прогнав через `fix_choice` (для agy — с `AgyCatalog.models()`). Если выбор поправлен — `store.set_chat_choice` + плашка в треде с текстом из `fix_choice`.
- `ChatController.set_choice(choice: Choice) -> None` — `store.set_chat_choice`, `session.set_choice` (если сессия есть), плашка `Model: {m or Default} · Effort: {e or Default} — from your next message.`
- Когда приходит `AgentText` или `TurnDone`, сообщение агента сохраняется с `model`/`effort` из `session.turn_choice`.

- [ ] **Step 1: Тесты:** `test_new_thread_copies_defaults`; `test_changing_defaults_keeps_old_threads`; `test_set_choice_saves_and_notifies`; `test_reply_signed_with_turn_choice` (FakeSession с `turn_choice`); `test_stale_agy_model_fixed_on_open` (каталог-заглушка без сохранённой модели → Default + плашка, Review Focus 2).
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: thread keeps model and effort, replies signed`.

### Task 5: Интерфейс

**Files:**
- Modify: `agent_panel/ui/thread_pane.py`, `agent_panel/ui/dialogs.py`, `agent_panel/ui/chat_view.py`, `agent_panel/checks.py`, `themes/README.md`, `themes/default/style.qss`, `tests/test_thread_pane.py`, `tests/test_dialogs.py`, `tests/test_chat_view.py`, `tests/test_checks.py`

**Interfaces:**
- **ThreadHeader:** `ModelCombo` и `EffortCombo` (`QComboBox`, objectName как в имени).
  - Claude: `Default` + `CLAUDE_MODELS`; `EffortCombo` — `Default` + `EFFORTS`.
  - Antigravity: `Default` + модели из `AgyCatalog` (`label`, данные = `slug`); в `EffortCombo` недоступные для модели пункты выключены. Пустой каталог → в списке только `Default` и подсказка `agy models returned nothing`.
  - Изменение → `controller.set_choice(...)`. Для Antigravity подсказка у списков: `Changing restarts Antigravity on your next message.`
- **NewThreadDialog:** те же два списка под выбором агента, по умолчанию — значения из Settings. Списки перестраиваются при смене агента.
- **SettingsDialog:** группа **Agents** — `Claude Code model`, `Claude Code effort`, `Antigravity model`, `Antigravity effort` (objectName `DefaultClaudeModel`, `DefaultClaudeEffort`, `DefaultAgyModel`, `DefaultAgyEffort`) и кнопка `Refresh Antigravity models` (`RefreshAgyModels`).
- **TokenLabel:** `1.2k tokens · opus · high`. Части, где Default, не показываются. Нет токенов, но есть выбор → `opus · high`.
- **checks.py:** строка `ANTIGRAVITY MODELS` — `n found` или `[FAIL]` с причиной. Запуск не останавливает.

- [ ] **Step 1: Тесты:** `test_header_lists_claude_models_with_default`; `test_header_agy_disables_unsupported_effort`; `test_header_change_calls_controller`; `test_new_thread_dialog_rebuilds_on_agent_change`; `test_settings_saves_agent_defaults`; `test_token_label_with_choice`; `test_token_label_hides_default`; `test_check_reports_agy_models`.
- [ ] **Step 2–4: FAIL → реализовать → PASS** (весь набор зелёный, включая `test_no_hardcoded_style` и `test_security_rules`).
- [ ] **Step 5: [Windows] Проверка Master:**
  1. В **Settings → Agents** поставить для Claude Code `sonnet` / `low`. Новый тред `@claude …` → под ответом `· sonnet · low`.
  2. В шапке этого треда переключить на `opus` / `high`. Следующий ответ подписан `· opus · high`, агент помнит разговор.
  3. Тред Antigravity: в списке — модели из `agy models`; смена → плашка о перезапуске, следующий ответ новой моделью, разговор продолжается.
  4. Старые треды после смены значений по умолчанию остались со своими моделями.
- [ ] **Step 6: Commit** `feat(ui): model and effort controls`.

### Task 6: Документация

- [ ] **Step 1:** README → раздел «Модель и effort»:
  - где выбирать: Settings → Agents, New thread, шапка треда;
  - что значит Default;
  - что смена у Antigravity перезапускает процесс (~35 с), а у Claude Code — нет;
  - подпись под ответом;
  - что effort больше — значит дольше и дороже.
- [ ] **Step 2:** `themes/README.md` — новые objectName. `CLAUDE.md` — этот план выполнен.
- [ ] **Step 3: Commit** `docs: model and effort per thread`.

---

## Порядок

| Веха | Что видит Master | Задачи |
|---|---|---|
| M1 | Факты пробы: смена модели не теряет разговор (иначе — стоп и решение Master) | T0 |
| M2 | База, каталог, сессии (тесты) | T1–T3 |
| M3 | Выбор модели и effort в Settings, New thread, шапке треда; подписи под ответами | T4–T6 |

Не делаем: выбор модели через текст поручения (`@claude:opus`), статистику расходов по моделям, автоматический выбор модели по задаче.
