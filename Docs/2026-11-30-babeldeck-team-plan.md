# BabelDeck v2 — «команда как в Slack»: план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Превратить пульт в рабочее пространство, где Master ведёт проекты, как команда в Slack. Канал — это проект. Агенты — сотрудники: получают поручения через @упоминание и работают каждый в своём треде. У проекта есть бриф, задачи, закладки. Есть Activity, поиск, уведомления, split view и бренд BabelDeck.

**Architecture:** Поверх готового ядра (сессии агентов, перевод, темы, заставка). Схема БД v2: агент переезжает с канала на тред, добавляются задачи, лента, бриф и закладки. Новый координатор `Workspace` владеет контроллерами тредов и правилами задач. Интерфейс в три колонки: сайдбар | лента канала | панель треда, до двух панелей рядом.

**Tech Stack:** без изменений: Python 3.12, PySide6, claude-agent-sdk, ctranslate2, sentencepiece, sqlite3, pytest, pytest-qt. Новых зависимостей нет.

**Spec:** раздел «Дизайн v2» ниже — решения Master из обсуждения 2026-11-30. Остальное — `Docs/2026-11-30-agent-panel-design.md`.

---

## Дизайн v2 (решения Master)

1. **Канал = проект (папка), без агента.** Новый канал спрашивает только имя и папку. Старые каналы удаляются при миграции, автоматического слияния нет.
2. **Тред = сессия одного агента.** Агент закреплён за тредом навсегда. Внутреннее имя остаётся `Chat`/`chats`, в интерфейсе — **Thread**.
3. **@claude / @agy в начале сообщения в ленте канала** открывает новый тред с этим агентом. Ответ внутри треда продолжает ту же сессию.
4. **Команда — только Master и агенты** (вариант А). Всё локально, без сети.
5. **Знания сотрудника (вариант 2).** Первое сообщение каждого нового треда начинается с брифа проекта. Плюс ручная ссылка на другой тред: `#12` подтягивает итог треда 12.
6. **Задачи:** `todo → working → needs_review → done`. Агент закончил ход → `needs_review`. `Done` или **Return** с комментарием ставит **только Master**.
7. **Activity:** всё, что ждёт Master, по всем проектам.
8. **Уведомления Windows**, когда нужен Master.
9. **Поиск** по всем проектам.
10. **Закладки** в шапке канала.
11. **Split view:** два треда рядом.
12. **Бренд BabelDeck** вместо Agent Panel.
13. **Архивация и удаление** каналов и тредов.
- Не делаем: голосовые huddles, Workflow Builder, живых людей.

**Решения строителя, принятые при планировании** (Master может поправить):
- Сообщение в канале **без** @упоминания — это **заметка** в ленте. Агентам она не отправляется.
- «Итог треда» — последний ответ агента в треде. В ленту идут первые 300 символов русского перевода. Для ссылки `#N` агенту уходят первые 2000 символов английского оригинала.
- Бриф пишется по-русски в пульте. Английский перевод делается один раз и кэшируется: пересчёт, только если русский текст изменился. Если перевода нет (модели недоступны), уходит русский текст и в треде появляется плашка.
- Задача создаётся автоматически при @поручении: заголовок — первые 80 символов поручения. Одна задача на тред.
- Ошибка агента переводит задачу в `needs_review`, текст ошибки уходит в `note`.
- Удаление канала или треда стирает только данные пульта. Папку проекта и сессии агентов на диске не трогает никогда.
- Перед миграцией v1→v2 база копируется в `panel.db.v1.bak`.
- Имя Python-пакета `agent_panel` не меняется. Бренд меняется только в интерфейсе, теме и README.

## Global Constraints

- Все Global Constraints из `Docs/2026-11-30-agent-panel-roadmap.md` действуют: ни одного сетевого сокета в коде пульта; без `shell=True`; не писать в `settings.json` агентов; без `bypassPermissions`/`--dangerously-skip-permissions`; без цветов, шрифтов и путей к иконкам в `agent_panel/ui/*.py`; интерфейс на английском.
- Новых зависимостей нет. Уведомления — `QSystemTrayIcon`, открытие закладок — `QDesktopServices.openUrl`. Разрешены только схемы `http`, `https`, `file`.
- Все новые элементы интерфейса получают `objectName` и попадают в `themes/README.md`. Новые иконки (`thread, task, activity, search, bookmark, brief, archive, delete, split, done, return, note`) кладутся в `themes/default/icons/`.
- Каждый новый текст, который видит агент (бриф, итог по ссылке), идёт на английском, если перевод есть.
- Тесты: `.venv\Scripts\python -m pytest -q` зелёные после каждой задачи. Старые тесты, сломанные сменой схемы, переписываются под v2, а не удаляются.

## Review Focus

1. **Бриф поменяли, пока треды работают.** Работающие треды не трогаются, новые получают новый бриф. Если перевод нового брифа ещё не готов, отправка ждёт его, а не уходит со старым. Тест в Task B3.
2. **Удаление канала или треда, пока агент работает.** Сначала сессия закрывается, затем удаляются данные. Поздние события удалённого треда молча игнорируются, без падения. Тест в Task D1.
3. **@ не в начале сообщения или неизвестное имя** (`почта a@claude.ai`, `@codex`). Новый тред открывает только `@claude` или `@agy` первым словом. Неизвестное имя первым словом → подсказка, ничего не отправляется. Тест в Task B1.
4. **Ссылка на несуществующий, удалённый или чужой тред** (`#999`). Отправка блокируется с подсказкой `Thread #999 not found`, чтобы Master не думал, что контекст ушёл. Тест в Task B1.
5. **Поиск с разным регистром кириллицы и спецсимволами** (`Колесо` / `колесо`, `100%`, `snake_case`) находит буквально. Тест в Task A3.

---

## Карта изменений

```
agent_panel/
  store.py              v2: схема, миграция, задачи, лента, бриф, закладки, поиск   (A1–A3)
  orders.py             NEW: разбор @агент и #N, сборка первого промпта             (B1)
  workspace.py          NEW: координатор тредов, задач, Activity, уведомлений        (B2, B3, D1)
  app.py                ChatController: агент из треда, хуки задач; main() → Workspace (B2, D1)
  ui/
    sidebar.py          NEW (вместо channel_list.py): Activity, Search, каналы, меню   (C1)
    channel_view.py     NEW: шапка (Brief, Tasks, закладки) + лента + composer канала  (C2)
    thread_pane.py      NEW: обёртка ChatView+Composer треда, кнопки Split/Close        (C3)
    brief_editor.py     NEW                                                            (C4)
    tasks_panel.py      NEW                                                            (C5)
    bookmarks.py        NEW: полоса закладок + диалог                                  (C6)
    activity_view.py    NEW                                                            (C7)
    search_view.py      NEW                                                            (C8)
    composer.py         + validate, + автодополнение @ и #                             (C2)
    dialogs.py          NewChannelDialog без агента; NewThreadDialog; Settings + Notifications (C1)
    main_window.py      три колонки, split, Ctrl+K, бренд                              (C3, C9)
    splash.py           текст бренда из темы                                           (C9)
themes/default/         theme.json brand.*, новые иконки, style.qss для новых objectName (C1–C9)
themes/README.md        новые ключи и objectName
README.md               v2: как вести проект                                           (D2)
```

---

## Этап A — Данные

### Task A1: Схема v2 и миграция

**Files:**
- Modify: `agent_panel/store.py`, `tests/test_store.py`

**Interfaces:**
- Produces:
```python
@dataclass class Channel: id: int; name: str; path: Path; archived: bool; brief_ru: str; brief_en: str | None; brief_en_of: str | None
@dataclass class Chat:    id: int; channel_id: int; title: str; agent: Agent; agent_session_id: str | None; archived: bool
class Store:
    def __init__(self, db_path: Path)    # v1 → копия panel.db.v1.bak, DROP channels/chats/messages, создать v2; settings сохраняются; user_version = 2
    def add_channel(self, name: str, path: Path) -> Channel
    def channel(self, channel_id: int) -> Channel
    def channels(self, include_archived: bool = False) -> list[Channel]
    def rename_channel(self, channel_id: int, name: str) -> None
    def set_channel_archived(self, channel_id: int, archived: bool) -> None
    def delete_channel(self, channel_id: int) -> None   # удаляет всё, что принадлежит каналу (A2: задачи, лента, закладки)
    def add_chat(self, channel_id: int, title: str, agent: Agent) -> Chat
    def chat(self, chat_id: int) -> Chat
    def chats(self, channel_id: int, include_archived: bool = False) -> list[Chat]
    def rename_chat(self, chat_id: int, title: str) -> None
    def set_chat_archived(self, chat_id: int, archived: bool) -> None
    def delete_chat(self, chat_id: int) -> None        # + его сообщения (+ A2: задача, записи ленты)
    def reply_count(self, chat_id: int) -> int         # сообщения role="agent"
```
- Остальные методы (`messages`, `add_message`, `update_message`, `message`, `set_session_id`, `get/set_setting`) без изменений.

- [x] **Step 1: Тесты**
  - `test_migration_from_v1_drops_channels_keeps_settings` — v1-база с каналом и настройкой `theme=neon` → после `Store()` каналов нет, `get_setting("theme")=="neon"`, рядом есть `panel.db.v1.bak`, `PRAGMA user_version == 2`;
  - `test_fresh_db_is_v2`;
  - `test_agent_lives_on_chat` — в одном канале треды `claude` и `agy`, `chat(id).agent` верный;
  - `test_archived_hidden_by_default` — каналы и треды;
  - `test_delete_channel_removes_its_chats_and_messages` — чужой канал не задет;
  - `test_reply_count`.
- [x] **Step 2: FAIL. Step 3: реализовать** (миграция внутри одной транзакции; копия файла через `shutil.copy2` до неё). **Step 4: PASS.**
- [x] **Step 5:** Поправить вызовы `add_channel(name, path, agent)` и `Channel.agent` во всём коде и тестах, чтобы пакет импортировался. Сборка UI переделывается в этапе C, временно допустимы `xfail` только в `test_channel_list.py` и `test_controller.py` с пометкой `reason="v2: rewritten in C1/B2"`.
- [x] **Step 6: Commit** `feat(store): schema v2 — agent per thread, archive, delete`.

### Task A2: Задачи, лента, бриф, закладки

**Files:**
- Modify: `agent_panel/store.py`, `tests/test_store.py`

**Interfaces:**
- Produces:
```python
TaskStatus = Literal["todo", "working", "needs_review", "done"]
FeedKind = Literal["order", "note", "summary", "status"]
@dataclass class Task:     id: int; channel_id: int; chat_id: int | None; title: str; agent: Agent | None; status: TaskStatus; note: str | None; updated_at: str
@dataclass class FeedItem: id: int; channel_id: int; kind: FeedKind; chat_id: int | None; text_ru: str | None; text_en: str | None; created_at: str
@dataclass class Bookmark: id: int; channel_id: int; title: str; target: str
    def add_task(self, channel_id, title, agent=None, chat_id=None, status="todo") -> Task
    def task(self, task_id) -> Task
    def task_for_chat(self, chat_id) -> Task | None
    def tasks(self, channel_id: int | None = None, status: TaskStatus | None = None) -> list[Task]   # без архивных каналов
    def update_task(self, task_id, **fields) -> None    # title, agent, chat_id, status, note; updated_at = now
    def delete_task(self, task_id) -> None
    def add_feed(self, channel_id, kind, chat_id=None, text_ru=None, text_en=None) -> FeedItem
    def update_feed(self, item_id, **fields) -> None     # text_ru, text_en
    def feed(self, channel_id) -> list[FeedItem]
    def set_brief(self, channel_id, brief_ru: str) -> None            # brief_en остаётся, brief_en_of показывает, от какого текста он
    def set_brief_en(self, channel_id, brief_en: str, source_ru: str) -> None
    def add_bookmark(self, channel_id, title, target) -> Bookmark
    def bookmarks(self, channel_id) -> list[Bookmark]
    def delete_bookmark(self, bookmark_id) -> None
```
`delete_channel` / `delete_chat` дополняются удалением связанных задач, ленты и закладок.

- [x] **Step 1: Тесты:** `test_task_lifecycle_fields` (update_task меняет `status`, `note` и `updated_at`); `test_task_for_chat`; `test_tasks_filter_by_status_across_channels`; `test_update_task_rejects_unknown_field`; `test_feed_order_and_update`; `test_brief_translation_is_stale_after_edit` (после `set_brief` у канала `brief_en_of != brief_ru`); `test_delete_chat_removes_task_and_feed`; `test_bookmarks_crud`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(store): tasks, feed, brief, bookmarks`.

### Task A3: Поиск

**Files:**
- Modify: `agent_panel/store.py`, `tests/test_store.py`

**Interfaces:**
- Produces: `@dataclass SearchHit(kind: Literal["message","feed","task","brief"], channel_id: int, chat_id: int | None, item_id: int, snippet: str)`; `Store.search(query: str, limit: int = 50) -> list[SearchHit]` — сначала новые. Сравнение через зарегистрированную SQLite-функцию `cf(text) = text.casefold()` и `instr(cf(col), cf(?)) > 0` (не `LIKE`, чтобы `%` и `_` искались буквально). Ищется в `text_ru` и `text_en` сообщений и ленты, `title` задач, `brief_ru` каналов. Архивные каналы исключаются. `snippet` — до 120 символов вокруг совпадения.

- [x] **Step 1: Тесты:** `test_search_cyrillic_case_insensitive` (`Колесо` находит `колесо`); `test_search_special_chars_literal` (`100%` не находит `1000`, `snake_case` находит только себя); `test_search_both_languages`; `test_search_skips_archived_channels`; `test_snippet_contains_match`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(store): search`.

---

## Этап B — Логика команды

### Task B1: Разбор поручений и сборка промпта

**Files:**
- Create: `agent_panel/orders.py`, `tests/test_orders.py`

**Interfaces:**
- Produces:
```python
AGENT_ALIASES = {"claude": "claude", "agy": "agy", "antigravity": "agy"}
@dataclass(frozen=True) class Order: agent: Agent | None; refs: tuple[int, ...]; body: str
class OrderError(ValueError): ...                   # текст ошибки — готовая английская подсказка для UI
def parse_order(text: str) -> Order
    # @имя считается только первым словом; неизвестное @имя первым словом → OrderError("Unknown agent @codex. Use @claude or @agy.")
    # #N — целое после '#' на границе слова, вне блоков кода; из body ссылки не удаляются
def check_refs(order: Order, store: Store, channel_id: int) -> None
    # нет треда / тред в другом канале / удалён → OrderError(f"Thread #{n} not found")
def thread_summary_en(store: Store, chat_id: int, limit: int = 2000) -> str   # последний ответ агента, en, обрезка по limit
def build_prompt(body_en: str, brief: str | None, refs: list[tuple[int, str, str]]) -> str
    # refs: (chat_id, agent_label, summary_en)
```
- Формат `build_prompt` (точный текст — его видят агенты):
```
Project brief:
<brief>

Context from thread #12 (Claude Code):
<summary>

Task:
<body>
```
Пустые разделы не выводятся. Без брифа и ссылок возвращается `body_en` как есть.

- [x] **Step 1: Тесты:**
  - `test_mention_first_word` (`@claude почини` → agent `claude`, body `почини`);
  - `test_antigravity_alias`;
  - `test_mention_not_first_is_note` (`письмо a@claude.ai` → agent `None`);
  - `test_unknown_agent_raises`;
  - `test_refs_found_outside_code` (`#12` да, `` `#12` `` и `` ```#12``` `` нет, `C#` нет);
  - `test_check_refs_missing_and_foreign_channel` (Review Focus 4);
  - `test_build_prompt_sections` (точный текст) и `test_build_prompt_plain_body`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: order parsing and prompt assembly`.

### Task B2: Workspace и контроллер треда

**Files:**
- Create: `agent_panel/workspace.py`, `tests/test_workspace.py`
- Modify: `agent_panel/app.py` (`ChatController`, `session_factory`), `tests/test_controller.py` (снять `xfail`, перевести на v2)

**Interfaces:**
- Consumes: Store v2 (A1–A2), `orders.*` (B1), `TranslationWorker`, `AgentSession`.
- `ChatController` (существующий) меняется:
  - сессия создаётся через `session_factory(chat, store)`, агент берётся из `chat.agent`;
  - новое: `send_order(body_en: str, body_ru: str, refs: tuple[int, ...]) -> None` — если у треда ещё нет сессии (первое сообщение), промпт собирается через `build_prompt` с брифом (B3) и итогами по ссылкам; иначе — только ссылки. В ленту треда пишется `body_ru`/`body_en` без брифа;
  - composer треда идёт через тот же разбор: `@другой_агент` → подсказка `This thread belongs to Claude Code. Mention @agy in the channel to start a new thread.`, `#N` → ссылки;
  - новые сигналы: `turn_finished(int chat_id, int | None last_agent_message_id)`, `turn_failed(int chat_id, str message)`, `permission_waiting(int chat_id, bool waiting)`, `message_translated(int message_id, str text_ru)` (чтобы `Workspace` дописал русский текст в запись `summary`);
  - новый параметр конструктора `brief: Callable[[], tuple[str | None, bool]]` — его даёт `Workspace.brief_for_prompt` (B3); до B3 — `lambda: (channel.brief_ru or None, True)`.
- Produces:
```python
class Workspace(QObject):
    activity_changed = Signal()
    thread_opened = Signal(int)                         # chat_id, для UI
    notify = Signal(str, str, int)                      # title, body, chat_id → трей (C9)
    def __init__(self, store, worker, theme, session_factory=session_factory): ...
    def controller(self, chat_id: int) -> ChatController          # создать при первом обращении
    def post(self, channel_id: int, text_en: str, text_ru: str) -> None
        # parse_order(text_ru) → note: add_feed("note"); order: check_refs → add_chat(title=text_ru[:60]) →
        # add_task(status="working", agent, chat_id) → add_feed("order", chat_id) → controller(chat).send_order(...)
    def mark_done(self, task_id: int) -> None           # status done + add_feed("status", "✓ Done: <title>")
    def return_task(self, task_id: int, comment_en: str, comment_ru: str) -> None
        # status working, note=None, comment отправляется в тред как обычное сообщение, add_feed("status", "↩ Returned: <title>")
    def assign(self, task_id: int, agent: Agent) -> int # задача todo → новый тред с title как поручением; вернуть chat_id
    def activity(self) -> list[ActivityItem]            # ActivityItem(kind: "permission"|"review", channel_id, chat_id, title, since)
    def close_thread(self, chat_id: int) -> None        # закрыть сессию, отписаться от событий
    def delete_thread(self, chat_id: int) -> None       # close_thread → store.delete_chat
    def delete_channel(self, channel_id: int) -> None   # close_thread по всем тредам → store.delete_channel
    def shutdown(self) -> None
```
- Правила задач (в `Workspace`, по сигналам контроллеров): `turn_finished` → задача `needs_review`, если не `done`, плюс `add_feed("summary", chat_id, text_ru/en = первые 300 символов последнего ответа)` (русский текст дописывается, когда переводчик вернёт перевод); `turn_failed` → `needs_review`, `note=message`; новое сообщение Master в треде → `working`; `permission_waiting` → обновить Activity. Каждое изменение → `activity_changed`, а для `needs_review`, разрешения и ошибки → `notify`.

- [ ] **Step 1: Тесты** (`FakeSession` из `test_controller.py` вынести в `tests/fakes.py`):
  - `test_post_without_mention_is_note` — ни тредов, ни задач;
  - `test_post_with_mention_creates_thread_task_feed` — тред `agy`, задача `working`, запись `order`, сессии ушёл промпт;
  - `test_first_prompt_has_brief_and_refs` — в `FakeSession.sent[0]` есть `Project brief:` и `Context from thread #`; во втором сообщении брифа нет;
  - `test_turn_done_moves_task_to_review_and_posts_summary`;
  - `test_failure_moves_task_to_review_with_note`;
  - `test_only_master_marks_done` — после `TurnDone` статус никогда не `done`; `mark_done` → `done`;
  - `test_return_sends_comment_and_sets_working`;
  - `test_assign_todo_opens_thread`;
  - `test_activity_lists_permission_and_review` — тред ждёт разрешения + задача в review в другом канале → 2 элемента;
  - `test_other_agent_mention_inside_thread_blocked`.
- [ ] **Step 2: FAIL. Step 3: реализовать. Step 4: PASS** (весь набор, включая переписанный `test_controller.py`).
- [ ] **Step 5: Commit** `feat: workspace — threads, tasks, activity`.

### Task B3: Перевод брифа с кэшем

**Files:**
- Modify: `agent_panel/workspace.py`, `tests/test_workspace.py`

**Interfaces:**
- Produces: `Workspace.save_brief(channel_id: int, brief_ru: str) -> None` — `store.set_brief`, затем задача переводчику `brief:{channel_id}:{n}`; по `done` → `store.set_brief_en(channel_id, result, source_ru)` (только если `source_ru` всё ещё текущий бриф). `Workspace.brief_for_prompt(channel_id) -> tuple[str | None, bool ready]`: актуальный `brief_en` → `(brief_en, True)`; перевод в пути → `(None, False)`; модели недоступны или перевод упал → `(brief_ru, True)` и в тред одна плашка `Brief sent in Russian: translation unavailable.`. Пустой бриф → `(None, True)`.
- Если `ready=False` при первом сообщении треда, `send_order` ждёт сигнала готовности брифа (не дольше 30 с, потом русский текст + плашка). Тред показывает `Waiting for brief translation…`.

- [ ] **Step 1: Тесты:** `test_brief_translated_once` (два новых треда, один вызов переводчика); `test_brief_edit_retranslates`; `test_order_waits_for_fresh_brief` (Review Focus 1: правка брифа и сразу @поручение → в промпте новый английский бриф, не старый); `test_brief_falls_back_to_russian_with_notice`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: brief translation cache`.

---

## Этап C — Интерфейс

Все виджеты получают `objectName`, иконки и цвета берут только из темы, тесты идут под pytest-qt в offscreen-режиме. В каждой задаче новые имена дописываются в `themes/README.md`, стили — в `themes/default/style.qss`, иконки — в `themes/default/icons/`.

### Task C1: Сайдбар, каналы, архив и удаление

**Files:**
- Create: `agent_panel/ui/sidebar.py`, `tests/test_sidebar.py`
- Delete: `agent_panel/ui/channel_list.py`, `tests/test_channel_list.py` (их проверки переносятся в `test_sidebar.py`)
- Modify: `agent_panel/ui/dialogs.py`, `tests/test_dialogs.py` (новый файл, если нет)

**Interfaces:**
- Produces:
  - `Sidebar(QWidget)` (objectName `Sidebar`): сверху `SearchBox` (`QLineEdit`, objectName `SearchBox`, `Ctrl+K`), строка `Activity` со счётчиком (objectName `ActivityItem`, `ActivityCount`), заголовок `CHANNELS`, строки каналов (`ChannelItem`) с худшим статусом тредов (порядок срочности прежний), переключатель `Show archived` (`ShowArchivedToggle`), кнопка `New channel`.
  - Сигналы: `channel_selected(int)`, `activity_selected()`, `search_submitted(str)`, `new_channel_requested()`, `channel_action(int channel_id, str action)`, где `action ∈ {"rename","archive","unarchive","delete"}` — из контекстного меню (правый клик).
  - `reload(store)`, `set_thread_status(chat_id, channel_id, status)`, `set_activity_count(n)`.
  - `NewChannelDialog` — только имя и папка, `values() -> tuple[str, Path]`.
  - `NewThreadDialog(theme)` — агент (`Claude Code` / `Antigravity`) и первое сообщение. Нужен для кнопки `New thread` в шапке канала (C2) как альтернатива @.
  - `confirm_delete(parent, what: str) -> bool` — `QMessageBox` с текстом `Delete {what}? Messages and tasks in BabelDeck are removed. Project files and agent sessions on disk are not touched.`
  - `SettingsDialog` + флажок `Show notifications` (ключ `notifications`, по умолчанию `"1"`).

- [ ] **Step 1: Тесты:** `test_channels_render_without_agent`; `test_channel_badge_worst_status`; `test_archived_hidden_until_toggle`; `test_context_menu_emits_action` (вызывать обработчик меню напрямую, без exec); `test_new_channel_dialog_has_no_agent`; `test_activity_count_shown`; `test_ctrl_k_focuses_search`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): sidebar with archive, delete, activity, search box`.

### Task C2: Канал — шапка, лента, composer с автодополнением

**Files:**
- Create: `agent_panel/ui/channel_view.py`, `tests/test_channel_view.py`
- Modify: `agent_panel/ui/composer.py`, `tests/test_composer.py`

**Interfaces:**
- Consumes: `Workspace` (B2), `FeedItem`, `Task`, `orders.parse_order`.
- `Composer` меняется:
  - `__init__(store, theme, validate: Callable[[str], str | None] | None = None, completions: Callable[[], list[str]] | None = None)`;
  - `validate(text)` вызывается в `send()` до перевода; вернул строку → она показывается в `failure_bar` (objectName `ComposerHint`), ничего не отправляется;
  - `completions()` отдаёт варианты для `QCompleter` по `@` (агенты) и `#` (`#12 Fix wheel`). Вставляется только токен (`@claude`, `#12`).
- Produces: `ChannelView(QWidget)` (objectName `ChannelView`):
  - шапка `ChannelHeader`: имя, путь (tooltip), кнопки `Brief` (`BriefButton`), `Tasks (n)` (`TasksButton`), `New thread` (`NewThreadButton`), полоса закладок (C6 вставляет виджет в слот `header.bookmarks_slot`);
  - лента `ChannelFeed`: элементы `FeedOrder` (текст поручения + `ThreadPreview`: иконка агента, статус, `n replies`, клик → сигнал `thread_requested(chat_id)`), `FeedNote`, `FeedSummary` (итог агента со ссылкой на тред), `FeedStatus`;
  - composer канала: `Composer(validate=lambda t: …parse_order/check_refs…, completions=…)`; `send_requested(text_en, text_ru)` → `workspace.post(channel_id, text_en, text_ru)`. Агент и ссылки `post` берёт **только из русского оригинала** (переводчик может исказить `#12`). Если там было @упоминание, из `text_en` удаляется первое слово (`@claude` или `claude`), остаток — `body_en`;
  - `refresh()` перечитывает ленту и счётчики. Вызывается по `workspace.activity_changed` и по сигналам контроллеров.

- [ ] **Step 1: Тесты:**
  - `test_feed_renders_kinds`;
  - `test_thread_preview_shows_status_and_replies`;
  - `test_click_preview_requests_thread`;
  - `test_unknown_agent_blocked_with_hint` (Review Focus 3, через `ChannelView`);
  - `test_missing_ref_blocked_with_hint`;
  - `test_post_parses_russian_original` (`text_en` с искажённым `№12` и `claude` без `@` → тред `claude`, ссылка 12, в `body_en` нет слова `claude` в начале);
  - `test_completer_offers_agents_and_threads`;
  - `test_tasks_button_counts_open_tasks` (не `done`).
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): channel view with feed and mentions`.

### Task C3: Панель треда и split view

**Files:**
- Create: `agent_panel/ui/thread_pane.py`, `tests/test_thread_pane.py`
- Modify: `agent_panel/ui/main_window.py`, `tests/test_main_window.py` (новый файл, если нет)

**Interfaces:**
- Produces:
  - `ThreadPane(QWidget)` (objectName `ThreadPane`): шапка `ThreadHeader` (иконка агента, `#id title`, статус задачи, кнопки `Done` (`DoneButton`), `Return` (`ReturnButton`, спрашивает комментарий и отправляет через `workspace.return_task`), `Split` (`SplitButton`), `Close` (`ClosePaneButton`)), ниже `controller.widget` (ChatView + Composer). `Done` и `Return` активны только при статусе `needs_review`.
  - `MainWindow` — три колонки: `Sidebar` | центральный стек (`ChannelView` / `ActivityView` / `SearchView`) | правая зона `ThreadArea` (`QSplitter`, 0–2 панели). Методы: `open_thread(chat_id, split: bool = False)` — без `split` заменяет правую панель, со `split` добавляет вторую (третья заменяет самую старую); `close_pane(chat_id)`. Заголовок окна — `theme.value("brand.title")`.

- [ ] **Step 1: Тесты:** `test_open_thread_replaces_pane`; `test_split_shows_two_panes`; `test_third_split_replaces_oldest`; `test_done_return_enabled_only_in_review`; `test_return_asks_comment_and_calls_workspace` (диалог подменяется заглушкой); `test_window_title_from_theme`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): thread pane and split view`.

### Task C4: Редактор брифа

**Files:**
- Create: `agent_panel/ui/brief_editor.py`, `tests/test_brief_editor.py`

**Interfaces:**
- Produces: `BriefEditor(QDialog)` (objectName `BriefEditor`): слева `QPlainTextEdit` (`BriefText`, русский Markdown), справа превью `QLabel` Markdown (`BriefPreview`), строка состояния перевода (`BriefStatus`: `Translated` / `Translating…` / `Not translated: sent in Russian`), кнопки `Save` / `Cancel`. `Save` → `workspace.save_brief(channel_id, text)`. Подсказка-плейсхолдер: `Goals, rules, key paths… Every new thread starts with this brief.`

- [ ] **Step 1: Тесты:** `test_save_calls_workspace`; `test_preview_follows_text`; `test_status_reflects_translation_state`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): brief editor`.

### Task C5: Панель задач

**Files:**
- Create: `agent_panel/ui/tasks_panel.py`, `tests/test_tasks_panel.py`

**Interfaces:**
- Produces: `TasksPanel(QDialog)` (objectName `TasksPanel`, немодальный): таблица `TasksTable` (статус-значок, заголовок, исполнитель, обновлено), фильтр по статусу (`TaskFilter`), кнопки `Add task` (todo без исполнителя), `Assign…` (выбор агента → `workspace.assign`), `Open thread`, `Done`, `Return…`, `Delete`. Кнопки активны по статусу выбранной строки. Двойной клик → `thread_requested(chat_id)`.

- [ ] **Step 1: Тесты:** `test_lists_channel_tasks_with_status`; `test_add_task_creates_todo`; `test_assign_opens_thread`; `test_buttons_follow_status` (`Done` только у `needs_review`, `Assign…` только у `todo`); `test_filter_by_status`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): tasks panel`.

### Task C6: Закладки

**Files:**
- Create: `agent_panel/ui/bookmarks.py`, `tests/test_bookmarks.py`

**Interfaces:**
- Produces: `BookmarksBar(QWidget)` (objectName `BookmarksBar`): кнопки-закладки (`BookmarkButton`), клик → `open_target(target)`, `+` → `BookmarkDialog` (название, путь или URL, `Browse…` для файла или папки), правый клик → `Remove`. `open_target(target: str) -> bool`: путь → `QUrl.fromLocalFile`; URL — только `http`, `https`, `file`, иначе `False` и подсказка `Only web links and files can be bookmarked.`; `QDesktopServices.openUrl`.

- [ ] **Step 1: Тесты:** `test_add_and_render_bookmark`; `test_open_rejects_other_schemes` (`javascript:`, `ftp:`, `cmd:`); `test_open_local_path_uses_file_url` (подменить `QDesktopServices.openUrl` через monkeypatch); `test_remove_bookmark`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): channel bookmarks`.

### Task C7: Activity

**Files:**
- Create: `agent_panel/ui/activity_view.py`, `tests/test_activity_view.py`

**Interfaces:**
- Consumes: `Workspace.activity()`, `activity_changed`.
- Produces: `ActivityView(QWidget)` (objectName `ActivityView`): список `ActivityRow` по группам `Needs permission`, `Needs review` (в каждой строке канал, тред, заголовок задачи, время), клик → `thread_requested(chat_id)`. Пустое состояние `ActivityEmpty`: `Nothing needs you right now.` Счётчик в сайдбаре = число строк.

- [ ] **Step 1: Тесты:** `test_rows_grouped`; `test_click_requests_thread`; `test_updates_on_activity_changed`; `test_empty_state`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): activity view`.

### Task C8: Поиск

**Files:**
- Create: `agent_panel/ui/search_view.py`, `tests/test_search_view.py`

**Interfaces:**
- Consumes: `Store.search` (A3).
- Produces: `SearchView(QWidget)` (objectName `SearchView`): `run(query)`, результаты `SearchResult` (значок вида, канал, тред, сниппет с подсветкой совпадения), клик → `thread_requested(chat_id)` или `channel_requested(channel_id)` (для брифа и заметок без треда). Пустой результат → `No results for “…”`. Поиск запускается по Enter в `SearchBox`, без поиска на каждую букву.

- [ ] **Step 1: Тесты:** `test_results_rendered`; `test_click_message_opens_thread`; `test_click_brief_opens_channel`; `test_no_results_message`.
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): search view`.

### Task C9: Уведомления и бренд BabelDeck

**Files:**
- Create: `agent_panel/ui/notifier.py`, `tests/test_notifier.py`
- Modify: `agent_panel/ui/splash.py`, `themes/default/theme.json`, `themes/default/splash/logo.svg`, `themes/default/style.qss` (комментарий), `tests/test_splash.py`

**Interfaces:**
- Produces:
  - `Notifier(QObject)`: `__init__(theme, store, is_visible: Callable[[int], bool])`, создаёт `QSystemTrayIcon` с иконкой `splash.logo`; `show(title, body, chat_id)` — ничего не делает, если настройка `notifications == "0"`, трей недоступен (`isSystemTrayAvailable()`) или тред сейчас виден Master (`is_visible(chat_id)` и окно активно). Клик по уведомлению (`messageClicked`) → сигнал `open_requested(chat_id)` для последнего показанного.
  - `theme.json`: `brand.title = "BabelDeck"`, `brand.splash_text = "BABELDECK"`. `BootSplash` рисует `brand.splash_text`. Логотип — шестиугольник с буквой B. Значения из темы: свою тему можно назвать как угодно.
  - Тексты уведомлений: `Permission needed — #<id> <title>`, `Ready for review — #<id> <title>`, `Agent failed — #<id> <title>`.

- [ ] **Step 1: Тесты:** `test_suppressed_when_thread_visible`; `test_suppressed_when_setting_off`; `test_click_emits_open_for_last`; `test_splash_uses_brand_text` (подменённый `brand.splash_text` попадает в отрисовку — по аналогии с существующим тестом цвета); `test_theme_brand_fallback` (у своей темы нет `brand.*` → значения default).
- [ ] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: tray notifications and BabelDeck branding`.

---

## Этап D — Сборка и проверка

### Task D1: Связывание в main()

**Files:**
- Modify: `agent_panel/app.py` (`main`), `agent_panel/ui/main_window.py`, `tests/test_app_wiring.py` (новый)

**Interfaces:**
- `main()`: тема → заставка → `Store` (миграция) → `TranslationWorker` → `Workspace` → `MainWindow(store, theme, workspace)` → `Notifier`. Связи:
  - `Sidebar.channel_selected` → `ChannelView`;
  - `activity_selected` → `ActivityView`;
  - `search_submitted` → `SearchView.run`;
  - все `thread_requested` → `MainWindow.open_thread`;
  - `workspace.notify` → `Notifier.show`;
  - `Notifier.open_requested` → `open_thread` + поднять окно;
  - `channel_action` → rename (`QInputDialog`), archive/unarchive, delete (`confirm_delete` → `workspace.delete_channel`);
  - то же меню у треда в `ThreadHeader` (rename / archive / delete);
  - при закрытии пульта → `workspace.shutdown()`.
- Поздние события от удалённого треда: `Workspace` отключает сигналы контроллера в `close_thread`. Если что-то всё же пришло для `chat_id`, которого нет в базе, событие игнорируется.

- [ ] **Step 1: Тесты (offscreen, `FakeSession`):**
  - `test_full_flow_mention_to_done` — канал → `@claude …` → тред открыт, `TurnDone` → задача в review, Activity 1 → `Done` → Activity 0, в ленте `summary` и `status`;
  - `test_delete_thread_while_working` (Review Focus 2) — сессия получила `close()`, событие после удаления не роняет пульт, тред исчез из базы;
  - `test_delete_channel_closes_all_its_sessions`;
  - `test_notification_click_opens_thread`.
- [ ] **Step 2–4: FAIL → реализовать → PASS** (весь набор зелёный).
- [ ] **Step 5: [Windows] Проверка Master** на реальном пульте:
  1. при запуске старые каналы исчезли, настройки на месте, лежит `panel.db.v1.bak`;
  2. новый канал на проект, бриф по-русски → `Save` → `Translated`;
  3. в ленте `@claude …` и `@agy …` — два треда работают параллельно, split view показывает оба;
  4. в одном треде запрос разрешения → уведомление Windows, клик открывает тред, Activity показывает строку;
  5. оба треда в `needs_review` → `Done` одному, `Return` с комментарием другому;
  6. `#N` в новом поручении — агент упоминает контекст того треда;
  7. поиск находит слово из ответа агента;
  8. закладка на папку проекта открывает Проводник;
  9. заставка и заголовок окна — BabelDeck;
  10. архив и удаление треда и канала работают, папка проекта цела.
- [ ] **Step 6: Commit** `feat: wire BabelDeck v2`.

### Task D2: Документация

**Files:**
- Modify: `README.md`, `themes/README.md`, `CLAUDE.md`

- [ ] **Step 1:** README: заголовок BabelDeck; раздел «Как вести проект»: канал = папка, Brief, `@claude` / `@agy`, `#N`, Tasks и правило «Done ставит только Master», Activity, поиск (`Ctrl+K`), закладки, split view, архив и удаление (что удаляется, а что нет), уведомления; заметка о миграции v1→v2 и файле `panel.db.v1.bak`.
- [ ] **Step 2:** `themes/README.md` — все новые `objectName`, иконки и ключи `brand.*`. Тест `test_no_hardcoded_style` и `tests/test_security_rules.py` зелёные.
- [ ] **Step 3:** `CLAUDE.md` — текущий план: этот файл.
- [ ] **Step 4: Commit** `docs: BabelDeck v2`.

---

## Порядок

| Веха | Что видит Master | Задачи |
|---|---|---|
| V1 | Данные v2: треды с агентами, задачи, поиск (тесты) | A1–A3 |
| V2 | Логика команды: поручения, бриф, задачи, Activity (тесты) | B1–B3 |
| V3 | Новый интерфейс целиком | C1–C9 |
| V4 | Проверка на реальном пульте, документация | D1–D2 |

Отложено: Task 4.2 из первого роадмапа (замер экономии токенов) — по решению Master в конце; голосовые huddles, workflows, живые люди.
