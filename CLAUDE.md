# BabelDeck (E:\Slack)

Локальный пульт в стиле Slack для Claude Code и Antigravity CLI с переводом ru↔en.

- Дизайн: `Docs/2026-11-30-agent-panel-design.md`
- Первый роадмап `Docs/2026-11-30-agent-panel-roadmap.md` выполнен (кроме Task 4.2 — в конце, по решению Master).
- План BabelDeck v2 `Docs/2026-11-30-babeldeck-team-plan.md` выполнен.
- План движков перевода `Docs/2026-12-01-translation-engines-plan.md` выполнен и проверен Master. По умолчанию оба направления — TranslateGemma 4B; LLM грузится через официальные DLL llama.cpp из `models\llama-cpp-b12651` (`Docs/llm-probe-notes.md`).
- План `Docs/2026-12-01-thread-model-effort-plan.md` (модель и effort для каждого треда) выполнен; факты пробы — `Docs/model-effort-probe.md`. Осталась проверка Master в программе (Task 5, Step 5).
- План `Docs/2026-12-01-projects-chats-plan.md` (BabelDeck v3: Project → Chat → Thread, бриф чата, перетаскивание файлов и картинок, база v4) выполнен. Осталась проверка Master в программе (Task A2 Step 3 и Task E1 Step 3).
- План `Docs/2026-12-01-thread-tools-plan.md` (инструменты треда, база v5): выполнены 4 из 5 задач — Continue in new thread, `/`-команды, фоновые задачи, Open in terminal. **Task 3 (Edit сообщения + сохранение `sdk_uuid`)** отложена на потом (колонки `messages.hidden` и `messages.sdk_uuid` уже есть в схеме).
- План `Docs/2026-12-01-import-sessions-plan.md` (импорт сессий Claude Code, Move to chat…, база v6) выполнен и влит в `main` вместе с полным аудитом проекта; Antigravity не импортируется (ворота пробы, `Docs/import-probe.md`). Осталась проверка Master в программе (Task 6, Step 1).
- Шаги с пометкой [Windows] требуют участия Master (реальные CLI, модели, оценка на глаз) — подготовь всё, скажи, что запустить, и дождись результата.
- Global Constraints плана обязательны для каждой задачи (без сокетов, без shell=True, без правки settings.json агентов, без цветов в коде UI).
- С Master общаться по-русски, коротко и простыми словами. Названия элементов интерфейса — на английском, как в программе.
