# Модель и effort: результаты пробы (2026-12-01)

Скрипт: `tools/probe_models.py agy|claude`. Сырые выводы — `.probe/model-probe/` (в git не попадают).
Antigravity CLI 1.5.20, claude-agent-sdk 0.2.189.

## Claude Code

| Проба | Итог |
|---|---|
| `model="sonnet", effort="low"` | init `claude-sonnet-5-5`, ответ `ok` |
| новый клиент, `resume=<id>`, `model="opus", effort="high"` | init `claude-opus-5-5`, ответ **`kiwi`** — разговор сохранён |
| `model="haiku"` | `claude-haiku-5-5` |
| полное имя `claude-opus-5-5`, `effort="xhigh"` | работает |
| `model="no-such-model-xyz"` | процесс **не падает**: ход заканчивается ошибкой `There's an issue with the selected model …` |

Фактическая модель видна в `SystemMessage(init).data["model"]` и в `AssistantMessage.model`.

**`CLAUDE_MODELS = ("fable", "opus", "sonnet", "haiku")`** — псевдонимы со страницы
https://code.claude.com/docs/en/model-config. Не берём: `default` (это не модель, у нас — пункт **Default**),
`best` (= `opus`), `sonnet[1m]`/`opus[1m]` (на текущих моделях без эффекта), `opusplan` (нужен plan mode,
а он у пульта отключён). Полные имена (`claude-opus-5-5`) SDK тоже принимает.

Effort: `low, medium, high, xhigh, max` — на Fable, Opus/Sonnet/Haiku 5.5, Opus/Sonnet 5, Opus 4.8, 4.7.
На Opus/Sonnet 4.6 нет `xhigh` (SDK откатывает на `high`).

## Antigravity

`agy models` — по строке на модель: `slug<TAB>label` (фикстура `tests/fixtures/agy/models.txt`).
**Effort встроен в slug:** `gemini-4-neon-high` = семейство `gemini-4-neon` + effort `high`.
Модели без суффикса (`gemini-pro-orchestrator…`) effort не поддерживают.

| Аргументы | Итог |
|---|---|
| `--model gemini-4-neon-low` → потом `--conversation <id> --model gemini-4-carbon-high` | ответ **`kiwi`** — разговор сохранён |
| `--model gemini-4-neon` (семейство, без effort) | работает |
| `--model gemini-4-neon --effort high` | работает |
| `--model gemini-4-neon-low --effort low` (совпадает) | работает |
| `--model gemini-4-neon-high --effort low` / `max` | exit 1: `conflicts with --effort=low` |
| `--model gemini-4-carbon --effort xhigh` | exit 1: `gemini-4-carbon has no "xhigh" effort (available: low, medium, high)` |
| `--model gemini-pro-orchestrator --effort high` | exit 1: `--effort is not supported for model …` |
| `--effort high` / `low` / `xhigh` без `--model` | работает |
| `--effort max` без `--model` | exit 1: `gemini-4-neon has no "max" effort` — своя модель по умолчанию у agy сейчас `gemini-4-neon`, в `agy models` она не помечена |
| `--model no-such-model-xyz` | exit 1 за ~4–9 с, в stderr список моделей |

Время: первая строка вывода через ~3 с, ход с запуском процесса ~40 с.

## Как разбирать `agy models`

1. Строка = `slug<TAB>label`; пустые и прочие строки пропускаем.
2. Если slug оканчивается на `-low|-medium|-high|-xhigh|-max` — это семейство `slug` без суффикса, effort = суффикс.
   Метка семейства — label без хвоста ` (High)` и т. п.
3. Одно семейство = одна модель в списке пульта: `AgyModel(slug=семейство, label, efforts=найденные суффиксы)`.
4. Slug без суффикса — модель как есть, `efforts=()` = **effort не поддерживается** (только Default).
5. При модели **Default** разрешены только effort, которые есть хоть у одной модели из списка (сейчас `low…xhigh`, без `max`).
6. Пульт передаёт `--model <семейство>` и `--effort <e>` только если выбраны (Default — флаг не передаётся).

## Вывод для плана

Смена модели не теряет разговор ни у Claude Code (`resume`), ни у Antigravity (`--conversation`).
Task 3–5 идут по плану. Поправка к Task 2: у Antigravity пустой `efforts` значит «effort не поддерживается»,
а не «любой».
