# BabelDeck v3 — Project → Chat → Thread и вложения: план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Три уровня вместо двух:
- **Project** — папка проекта, бриф проекта, закладки;
- **Chat** — тема внутри проекта, как канал в Slack: «Design doc», «Roadmap», «Phase 1…». У чата своя лента, свой бриф, свои задачи;
- **Thread** — сессия одного агента внутри чата.

Плюс перетаскивание файлов и картинок в чаты и треды.

**Architecture:** Схема БД v4. Таблица `channels` становится `projects`, нынешняя `chats` (треды) — `threads`, появляется новая `chats` (темы). В коде те же переименования: `Channel → Project`, `Chat → Thread`, новый `Chat`. Названия в коде совпадают с интерфейсом, «chat» нигде больше не значит «тред». Бриф становится двухуровневым: первое сообщение треда получает бриф проекта и бриф своего чата. Вложения копируются в папку проекта, агент получает пути.

**Tech Stack:** без изменений, новых зависимостей нет.

**Spec — решения Master в чате 2026-12-01:**
1. Вместо **Channels** в сайдбаре — **Projects**. Новый проект создаётся кнопкой **Add** под списком проектов.
2. Структура **Project → Chat → Thread**. В одном чате несколько тредов. Чат — тема внутри проекта, как канал в Slack. Пример: чат «Design doc», чат «Roadmap», дальше чаты по фазам роадмапа; в чате фазы — треды «реализация», «аудит», «правки».
3. **Бриф чата нужен**, как и бриф проекта. Новый тред получает оба.
4. Картинки и файлы можно **перетаскивать** в чаты и треды (вариант, предложенный Claude и принятый Master):
   - файл вне папки проекта копируется в `<проект>\.babeldeck\attachments\`;
   - агенту уходит путь, а не содержимое;
   - в ленте — значок файла или миниатюра картинки.

**Решения строителя при планировании** (Master может поправить):
- Закладки остаются у **проекта**. Задачи — у **чата**; в **Tasks** переключатель `This chat / Whole project`.
- Ссылки `#N` работают по всему проекту: тред аудита может сослаться на тред из Roadmap.
- Новый проект сразу получает первый чат. Его имя задаётся в том же диалоге, по умолчанию `General`.
- Миграция v3 → v4 **сохраняет всё**: каждый старый канал становится проектом с одним чатом `General`, куда переезжают все его треды, лента и задачи. Перед миграцией делается копия `panel.db.v3.bak`.
- Вставка картинки из буфера (`Ctrl+V`) работает как перетаскивание: сохраняется PNG в `attachments`.
- Пульт не меняет `.gitignore` проекта. При первом вложении в проекте в тред выводится плашка `Attachments are copied to .babeldeck\attachments in the project folder.`
- Папки не прикрепляются, только файлы. Предел — 200 МБ на файл.

## Global Constraints

- Все Global Constraints прошлых планов действуют: без сокетов, без `shell=True`, без правки `settings.json` агентов, без цветов и иконок в коде UI, интерфейс на английском, модель/effort и движки перевода работают как сейчас.
- Пульт пишет в папку проекта **только** в `.babeldeck\attachments\` и только копии вложений. Ничего не удаляет из папки проекта, в том числе при удалении проекта, чата или треда.
- Имена копий: `YYYYMMDD-HHMMSS_<имя>`, при совпадении — суффикс `-2`, `-3`… Существующий файл никогда не перезаписывается. Символы, запрещённые в Windows (`<>:"/\|?*`), заменяются на `_`. Итоговый путь обязан лежать внутри папки проекта (проверка через `Path.resolve()`).
- Файлы вложений никогда не запускаются. Открываются только по клику Master через `QDesktopServices.openUrl(QUrl.fromLocalFile(...))`.
- Формат промпта (точный текст, его видят агенты):
```
Project brief:
<бриф проекта>

Chat brief (<название чата>):
<бриф чата>

Context from thread #12 (Claude Code):
<итог>

Task:
<поручение>

Attached files:
- `.babeldeck/attachments/20261201-110512_wheel.png`
- `Source/Vehicle/WheelMesh.as`
```
  Пустые разделы не выводятся. Пути — относительно папки проекта, с прямыми слешами, в обратных кавычках; маска перевода их не трогает. Разделы брифов — только в первом сообщении треда, `Attached files` — в любом сообщении с вложениями.
- `.venv\Scripts\python -m pytest -q` зелёный после каждой задачи.

## Review Focus

1. **Миграция v3 → v4 с реальными данными.** Все треды, сообщения (с моделью и effort), задачи, лента, брифы и закладки на месте под проектом и чатом `General`. Id тредов не меняются, иначе сломаются `#N` и сессии агентов. Тест в Task A1.
2. **Оба брифа ещё переводятся, а Master уже дал поручение.** Первое сообщение ждёт оба перевода (как сейчас ждёт один, не дольше 30 с). Пустой бриф чата не задерживает. Тест в Task B2.
3. **Два вложения с одинаковым именем, файл с кириллицей и пробелами в имени.** Оба скопированы под разными именами, агент получает корректные пути. Тест в Task D1.
4. **Брошена папка, файл больше 200 МБ или недоступный файл.** Подсказка в поле ввода, файл не прикреплён, отправка остального не ломается. Тест в Task D2.
5. **Удаление чата, пока его треды работают.** Сессии закрываются до удаления данных, поздние события молча игнорируются, файлы вложений остаются на диске. Тест в Task B2.

---

## Карта изменений

```
agent_panel/store.py          v4: projects, chats, threads, attachments; миграция; API с новыми именами  (A1)
agent_panel/attachments.py    NEW: копирование, имена, проверка пути, блок «Attached files»           (D1)
agent_panel/orders.py         build_prompt с брифом чата; check_refs по проекту                       (B1)
agent_panel/workspace.py      post(chat_id…), брифы двух уровней, delete_chat/delete_project           (B2)
agent_panel/app.py            ChatController → ThreadController (тред); переименования                (A2)
agent_panel/ui/sidebar.py     PROJECTS: дерево проект → чаты, Add, «+» чат, меню                       (C1)
agent_panel/ui/channel_view.py → chat_view_feed.py: ChatFeedView (лента чата)                          (C2)
agent_panel/ui/brief_editor.py  бриф проекта или чата                                                  (C2)
agent_panel/ui/tasks_panel.py   This chat / Whole project                                             (C3)
agent_panel/ui/composer.py      drop + Ctrl+V картинки, значки вложений                               (D2)
agent_panel/ui/chat_view.py     значки и миниатюры вложений в сообщениях треда                         (D2)
agent_panel/ui/dialogs.py       NewProjectDialog (имя, папка, первый чат), NewChatDialog                (C1)
themes/default/                  иконки project, chat, attach, image, file; стили новых objectName     (C1–D2)
```

> Файл `chat_view.py` (лента сообщений **треда**) сохраняет имя, но класс `ChatView` переименовывается в `ThreadView`. Лента **чата** (бывшая `ChannelView`) живёт в новом `chat_feed_view.py` как `ChatFeedView`.

---

## Этап A — Данные и переименование

### Task A1: Схема v4 и миграция

**Files:**
- Modify: `agent_panel/store.py`, `tests/test_store.py`

**Interfaces:**
- Схема v4:
```sql
projects   (id, name, path, archived, brief_ru, brief_en, brief_en_of)
chats      (id, project_id → projects, title, archived, brief_ru DEFAULT '', brief_en, brief_en_of,
            created_at DEFAULT now)
threads    (id, chat_id → chats, title, agent, agent_session_id, archived, model, effort)
messages   (id, thread_id → threads, role, text_ru, text_en, tokens_in, tokens_out, created_at, model, effort)
tasks      (id, chat_id → chats, thread_id, title, agent, status, note, updated_at)
feed       (id, chat_id → chats, kind, thread_id, text_ru, text_en, created_at)
bookmarks  (id, project_id → projects, title, target)
attachments(id, project_id, path_rel TEXT NOT NULL, name TEXT NOT NULL, kind TEXT CHECK(kind IN ('image','file')),
            message_id NULL, feed_id NULL, created_at DEFAULT now)
settings   (без изменений)
```
- Миграция v3 → v4 в одной транзакции, после `shutil.copy2(db, panel.db.v3.bak)`:
  1. создать новые таблицы с суффиксом `_v4`;
  2. скопировать данные `INSERT … SELECT`: проекты из `channels` с теми же id; для каждого проекта один чат `General`; треды из старых `chats` **с теми же id**, `chat_id` = чат General своего проекта; `messages.chat_id → thread_id`; `tasks.channel_id → chat_id` (General), `tasks.chat_id → thread_id`; `feed` так же; закладки → `project_id`;
  3. удалить старые таблицы, переименовать `_v4` в рабочие имена;
  4. `user_version = 4`.

  Ветки v1 и v2 продолжаются до v4.
- Dataclass-ы: `Project` (поля прежнего `Channel`), `Chat(id, project_id, title, archived, brief_ru, brief_en, brief_en_of)`, `Thread` (поля прежнего `Chat`, `channel_id → chat_id`), `Message.thread_id`, `Task(chat_id, thread_id, …)`, `FeedItem(chat_id, thread_id, …)`, `Bookmark.project_id`, `Attachment(id, project_id, path_rel, name, kind, message_id, feed_id)`, `SearchHit(kind, project_id, chat_id, thread_id, item_id, snippet)`.
- API — прежние методы с новыми именами, плюс новые:
```python
add_project(name, path) / project / projects / rename_project / set_project_archived / delete_project
add_chat(project_id, title) -> Chat / chat / chats(project_id, include_archived=False) / rename_chat /
set_chat_archived / delete_chat          # delete_* удаляют строки пульта, не файлы
set_project_brief / set_project_brief_en / set_chat_brief / set_chat_brief_en   # тот же смысл brief_en_of
add_thread(chat_id, title, agent, model=None, effort=None) / thread / threads(chat_id, …) / rename_thread /
set_thread_archived / delete_thread / set_thread_choice / set_session_id(thread_id, …) / reply_count(thread_id)
project_of_thread(thread_id) -> Project ; project_of_chat(chat_id) -> Project
add_task(chat_id, title, agent=None, thread_id=None, status="todo") ; tasks(chat_id=None, project_id=None, status=None)
task_for_thread(thread_id)
add_feed(chat_id, kind, thread_id=None, …) ; feed(chat_id)
add_bookmark(project_id, …) ; bookmarks(project_id)
add_attachment(project_id, path_rel, name, kind, message_id=None, feed_id=None) -> Attachment
attachments_for_message(message_id) ; attachments_for_feed(feed_id) ; has_attachments(project_id) -> bool
search(query) — + бриф чата; hit несёт project_id, chat_id, thread_id
```

- [x] **Step 1: Тесты:**
  - `test_migration_v3_to_v4_keeps_everything` (Review Focus 1: v3-база с двумя каналами, тредами с моделью и effort, сообщениями, задачами, лентой, брифом, закладкой → всё на месте, у каждого проекта ровно один чат `General`, id тредов те же, `panel.db.v3.bak` есть, `user_version == 4`);
  - `test_migration_v1_and_v2_reach_v4`;
  - `test_chat_crud_and_archive`;
  - `test_delete_chat_removes_its_threads_tasks_feed_only`;
  - `test_delete_project_removes_chats`;
  - `test_tasks_by_chat_and_project`;
  - `test_chat_brief_stale_after_edit`;
  - `test_attachments_link_to_message_and_feed`;
  - `test_search_finds_chat_brief_with_ids`.
- [x] **Step 2–4: FAIL → реализовать → PASS** (только `test_store.py`; остальной код чинится в A2).
- [x] **Step 5: Commit** `feat(store): v4 — projects, chats, threads, attachments`.

### Task A2: Переименование по всему коду

Без изменения поведения: каждый бывший канал работает как проект с одним чатом.

**Files:**
- Modify: все модули и тесты, где встречаются `Channel`, `channel_id`, `Chat` в смысле треда, `chat_id` в смысле треда (`app.py`, `workspace.py`, `orders.py`, `ui/*.py`, `checks.py`, `tests/*`).

**Interfaces:**
- `ChatController → ThreadController` (`thread: Thread`, `chat: Chat`, `project: Project`).
- `ChannelView` (лента) временно получает `chat_id` вместо `channel_id`; переезд в `ChatFeedView` — в C2.
- Сигналы и слоты, где `chat_id` значил тред, переименовываются в `thread_id`. Тексты интерфейса пока прежние, кроме слова **Thread**.
- `themes/README.md`: objectName не меняются в этой задаче.

- [x] **Step 1:** `rg -n "channel|Channel|chat_id|Chat\b" agent_panel tests` — список мест; переименовать.
- [x] **Step 2: PASS** — весь набор тестов зелёный. Новых тестов нет: задача — чистое переименование, его проверяет существующий набор.
- [ ] **Step 3: [Windows]** Пульт запускается, старые данные видны: каждый проект с тредами, как раньше.
- [x] **Step 4: Commit** `refactor: Channel → Project, Chat → Thread`.

---

## Этап B — Логика

### Task B1: Промпт с брифом чата и ссылки по проекту

**Files:**
- Modify: `agent_panel/orders.py`, `tests/test_orders.py`

**Interfaces:**
```python
def build_prompt(body_en: str, project_brief: str | None, chat_brief: tuple[str, str] | None,
                 refs: list[tuple[int, str, str]], files: list[str] = ()) -> str
    # chat_brief: (название чата, текст); files: относительные пути с прямыми слешами — формат из Global Constraints
def check_refs(order: Order, store: Store, project_id: int) -> None   # тред должен быть в этом проекте
```

- [x] **Step 1: Тесты:** `test_prompt_all_sections_exact_text` (точный текст из Global Constraints); `test_prompt_only_files` (только `Task:` и `Attached files:`); `test_prompt_plain_body_unchanged`; `test_ref_to_other_chat_same_project_ok`; `test_ref_to_other_project_rejected`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: chat brief and project-wide refs in prompts`.

### Task B2: Workspace — чаты, два брифа, удаление

**Files:**
- Modify: `agent_panel/workspace.py`, `agent_panel/app.py`, `tests/test_workspace.py`

**Interfaces:**
```python
Workspace.add_project(name, path, first_chat="General") -> tuple[Project, Chat]
Workspace.add_chat(project_id, title) -> Chat
Workspace.post(chat_id, text_en, text_ru, choice=None, files: list[Attachment] = ()) -> None
Workspace.save_brief(owner: Literal["project","chat"], owner_id: int, brief_ru: str) -> None
Workspace.brief_for_prompt(owner, owner_id) -> tuple[str | None, bool]       # как сейчас, для любого уровня
Workspace.brief_state(owner, owner_id) -> Literal["empty","translated","translating","failed"]
Workspace.delete_chat(chat_id) / delete_project(project_id) / archive_chat(chat_id, bool)
ActivityItem: + project_id, chat_id (thread_id вместо chat_id)
brief_changed = Signal(str, int)   # owner, owner_id
```
- `ThreadController` перед первым сообщением ждёт **оба** брифа: проекта и своего чата. Пустой бриф готов сразу. Тайм-аут общий, 30 с; после него неготовые уходят по-русски с прежней плашкой.
- Удаление и архивация чата закрывают сессии его тредов **до** изменения данных, как это делает `delete_channel` сейчас.

- [x] **Step 1: Тесты:**
  - `test_add_project_creates_first_chat`;
  - `test_post_creates_thread_in_chat`;
  - `test_first_prompt_has_both_briefs`;
  - `test_waits_for_both_briefs` (Review Focus 2);
  - `test_empty_chat_brief_does_not_wait`;
  - `test_delete_chat_while_working` (Review Focus 5: сессия получила `close()`, позднее событие не роняет, файлы вложений на диске остались);
  - `test_activity_items_carry_project_and_chat`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(workspace): chats with their own brief`.

---

## Этап C — Интерфейс

Все новые элементы — с `objectName` из списков ниже, они попадают в `themes/README.md`. Иконки `project`, `chat`, `add_chat`, `attach`, `image`, `file` кладутся в `themes/default/icons/`.

### Task C1: Сайдбар Projects

**Files:**
- Modify: `agent_panel/ui/sidebar.py`, `agent_panel/ui/dialogs.py`, `agent_panel/ui/main_window.py`, `tests/test_sidebar.py`, `tests/test_dialogs.py`

**Interfaces:**
- Заголовок **PROJECTS** (`ProjectsHeader`). Список — `QTreeWidget` (`ProjectTree`): проект (`ProjectItem`, раскрывается) → его чаты (`ChatItem`) с бейджем худшего статуса своих тредов. У проекта бейдж — худший из его чатов, у чата — худший из его тредов.
- Под списком кнопка **Add** (`AddProjectButton`) → `NewProjectDialog`: `Name`, `Folder` (`Browse…`), `First chat` (по умолчанию `General`). Пункт **File → New project** делает то же.
- У строки проекта при наведении — кнопка `+` (`AddChatButton`, подсказка `New chat`) → `NewChatDialog` (`Title`).
- Контекстное меню проекта: `New chat`, `Project brief…`, `Rename…`, `Archive`/`Unarchive`, `Delete…`. Меню чата: `Chat brief…`, `Rename…`, `Archive`/`Unarchive`, `Delete…`. Тексты подтверждения удаления — как сейчас, с добавкой `Files in .babeldeck\attachments are kept.`
- Сигналы: `chat_selected(int)`, `project_action(int, str)`, `chat_action(int, str)`, `add_project_requested()`, `add_chat_requested(int project_id)`; прежние `activity_selected`, `search_submitted`.
- Раскрытые проекты и последний открытый чат запоминаются в настройках (`sidebar_expanded`, `last_chat`).

- [x] **Step 1: Тесты:**
  - `test_tree_projects_and_chats`;
  - `test_badges_roll_up_thread_to_chat_to_project`;
  - `test_add_button_opens_new_project`;
  - `test_plus_requests_new_chat`;
  - `test_menus_emit_actions`;
  - `test_new_project_dialog_default_first_chat`;
  - `test_archived_hidden_until_toggle`;
  - `test_restores_expanded_and_last_chat`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): projects tree with chats`.

### Task C2: Лента чата и два брифа

**Files:**
- Create: `agent_panel/ui/chat_feed_view.py` (из `channel_view.py`), `tests/test_chat_feed_view.py`
- Delete: `agent_panel/ui/channel_view.py`, `tests/test_channel_view.py` (проверки переезжают)
- Modify: `agent_panel/ui/brief_editor.py`, `agent_panel/ui/chat_view.py` (`ChatView → ThreadView`), `tests/test_brief_editor.py`

**Interfaces:**
- `ChatFeedView(chat_id, store, workspace, theme)` (objectName `ChatFeedView`).
- Шапка `ChatHeader`: `Project / # Chat` (`ChatTitle`), путь проекта мелко. Кнопки: `Chat brief` (`ChatBriefButton`), `Project brief` (`ProjectBriefButton`), `Tasks (n)` (`TasksButton`), `New thread` (`NewThreadButton`). Ниже полоса закладок **проекта**.
- Лента, composer, @упоминания, автодополнение — как сейчас. Автодополнение `#` предлагает треды всего проекта, сначала текущего чата: `#21 Phase 1 · реализация`.
- `BriefEditor(owner: Literal["project","chat"], owner_id, …)`: заголовок `Project brief — <name>` или `Chat brief — <project> / <chat>`. Подсказка для брифа чата: `What this chat is about: goals, scope, done criteria… Every new thread in this chat starts with it, after the project brief.`

- [x] **Step 1: Тесты:** `test_header_shows_project_and_chat`; `test_two_brief_buttons_open_right_owner`; `test_completer_threads_whole_project_current_chat_first`; перенесённые тесты ленты из `test_channel_view.py`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): chat feed with chat brief`.

### Task C3: Задачи чата и проекта

**Files:**
- Modify: `agent_panel/ui/tasks_panel.py`, `tests/test_tasks_panel.py`

**Interfaces:** `TasksPanel(chat_id, …)`: переключатель `This chat` / `Whole project` (`TaskScope`); в режиме проекта появляется столбец `Chat`. `Add task` всегда добавляет в текущий чат.

- [x] **Step 1: Тесты:** `test_scope_this_chat`; `test_scope_whole_project_has_chat_column`; `test_add_goes_to_current_chat`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat(ui): tasks per chat with project scope`.

---

## Этап D — Вложения

### Task D1: Копирование и пути

**Files:**
- Create: `agent_panel/attachments.py`, `tests/test_attachments.py`

**Interfaces:**
```python
MAX_BYTES = 200 * 1024 * 1024
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
class AttachError(ValueError): ...          # текст — готовая английская подсказка
def prepare(project_root: Path, src: Path, now: datetime) -> tuple[str, str, str]
    # → (path_rel с прямыми слешами, исходное имя, kind)
    # внутри проекта → путь как есть, без копии; вне → копия в .babeldeck/attachments/YYYYMMDD-HHMMSS_<имя>
    # папка → AttachError("Folders can't be attached: drop the files.")
    # > MAX_BYTES → AttachError("<name> is larger than 200 MB.")
    # нет доступа → AttachError("Can't read <name>.")
def save_clipboard_image(project_root: Path, image: QImage, now: datetime) -> tuple[str, str, str]   # PNG
def safe_name(name: str) -> str
```
- Итоговый путь проверяется: `resolve()` лежит внутри `project_root.resolve()`, иначе `AttachError`.

- [x] **Step 1: Тесты:**
  - `test_inside_project_not_copied`;
  - `test_outside_copied_with_timestamp`;
  - `test_same_name_twice_gets_suffix` (Review Focus 3);
  - `test_cyrillic_and_spaces_kept` (Review Focus 3);
  - `test_forbidden_chars_replaced`;
  - `test_folder_rejected` и `test_too_big_rejected` (Review Focus 4);
  - `test_never_overwrites`;
  - `test_clipboard_png_saved`.
- [x] **Step 2–4: FAIL → реализовать → PASS. Step 5: Commit** `feat: attachments copied into the project`.

### Task D2: Перетаскивание в чаты и треды

**Files:**
- Modify: `agent_panel/ui/composer.py`, `agent_panel/ui/chat_view.py` (`ThreadView`), `agent_panel/ui/chat_feed_view.py`, `agent_panel/app.py` (`ThreadController`), `agent_panel/workspace.py`, `tests/test_composer.py`, `tests/test_thread_view.py`, `tests/test_workspace.py`

**Interfaces:**
- `Composer(…, project_root: Callable[[], Path])`:
  - принимает `dragEnter`/`drop` с `mimeData().urls()` (локальные файлы) и `Ctrl+V` с картинкой;
  - каждое вложение проходит через `attachments.prepare` / `save_clipboard_image` **сразу при броске**; `AttachError` → текст в `ComposerHint`, остальное прикрепляется;
  - над полем полоса `AttachmentBar` со значками `AttachmentChip` (миниатюра 48 px для картинок, значок `file` для прочих, `×` убирает из сообщения — уже скопированный файл остаётся на диске);
  - `send_requested` получает третий аргумент `files: list[tuple[str, str, str]]`;
  - отправка разрешена с пустым текстом, если есть вложения: тогда поручение — `(see attached files)`.
- `ThreadController.send` и `Workspace.post` пишут строки `attachments` (связь с сообщением треда или записью ленты) и передают пути в `build_prompt(files=…)`. Первое вложение в проекте → плашка про `.babeldeck\attachments`.
- Отображение: в `ThreadView` и в ленте чата под текстом сообщения — значки вложений (`AttachmentChip`, миниатюры картинок до 160 px), клик → `QDesktopServices.openUrl(QUrl.fromLocalFile(project_root / path_rel))`.
- Перевод не трогает пути (`protect.mask` уже прячет их; добавить тест).

- [x] **Step 1: Тесты:**
  - `test_drop_files_adds_chips`;
  - `test_drop_folder_shows_hint` (Review Focus 4);
  - `test_remove_chip_keeps_file_on_disk`;
  - `test_paste_image_creates_png_chip`;
  - `test_send_with_only_files`;
  - `test_prompt_gets_attached_files_block` (через `FakeSession.sent`);
  - `test_order_with_files_in_chat_feed_goes_to_new_thread`;
  - `test_note_with_files_stays_in_feed`;
  - `test_chips_rendered_in_thread_and_feed`;
  - `test_first_attachment_notice_once_per_project`;
  - `test_paths_survive_translation`.
- [x] **Step 2–4: FAIL → реализовать → PASS** (весь набор зелёный, включая `test_no_hardcoded_style` и `test_security_rules`).
- [x] **Step 5: Commit** `feat(ui): drag and drop files and images`.

---

## Этап E — Сборка и проверка

### Task E1: Связывание, проверка Master, документация

**Files:**
- Modify: `agent_panel/ui/main_window.py`, `agent_panel/app.py`, `README.md`, `themes/README.md`, `CLAUDE.md`, `tests/test_app_wiring.py`

- [x] **Step 1: Тест** `test_full_flow_project_chat_threads`:
  1. Add проект «DieselDrive» с чатом «Design doc», затем `+` чат «Phase 1»;
  2. бриф проекта и бриф Phase 1;
  3. в Phase 1 `@claude …` с картинкой → в промпте оба брифа и `Attached files`;
  4. `@agy …` со ссылкой на тред из Design doc;
  5. оба треда в review → `Done`;
  6. Activity показывает `DieselDrive / Phase 1`.
- [x] **Step 2: PASS.**
- [ ] **Step 3: [Windows] Проверка Master:**
  1. после запуска старые данные на месте: каждый проект с чатом **General**, где все прежние треды, `panel.db.v3.bak` рядом с базой;
  2. **Add** создаёт проект с первым чатом; `+` у проекта добавляет чаты «Roadmap», «Phase 1»;
  3. бриф проекта и бриф чата Phase 1 → новый тред: **Show original** у первого сообщения показывает оба брифа;
  4. перетащить скриншот из Проводника и файл из другой папки в поле ввода треда → значки, отправка, агент открывает файлы, копии лежат в `.babeldeck\attachments`;
  5. `Ctrl+V` скриншота работает так же;
  6. бросить папку → подсказка, ничего не прикрепилось;
  7. удалить чат → треды пропали из пульта, файлы вложений и папка проекта на месте.
- [x] **Step 4:** README:
  - структура Project → Chat → Thread;
  - бриф проекта и бриф чата, что попадает в первое сообщение треда;
  - вложения: куда копируются, что `.babeldeck/` стоит добавить в `.gitignore` самому, пределы;
  - миграция v3 → v4.

  `themes/README.md` — новые objectName и иконки. `CLAUDE.md` — этот план выполнен.
- [x] **Step 5: Commit** `feat: BabelDeck v3 — projects, chats, threads, attachments`.

---

## Порядок

| Веха | Что видит Master | Задачи |
|---|---|---|
| V1 | Данные v4, всё старое на месте (тесты + запуск) | A1–A2 |
| V2 | Чаты с брифами, ссылки по проекту (тесты) | B1–B2 |
| V3 | Сайдбар Projects, ленты чатов, задачи чата | C1–C3 |
| V4 | Перетаскивание и вставка файлов и картинок | D1–D2 |
| V5 | Проверка на реальном пульте, документация | E1 |

Не делаем: перетаскивание тредов между чатами, вложение папок, просмотрщик файлов внутри пульта, изменение `.gitignore` проекта, синхронизацию чатов с Claude Desktop или Antigravity IDE.
