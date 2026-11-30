# Agent Panel

Локальный пульт в стиле Slack для Claude Code и Antigravity CLI (`agy`). Ты пишешь по-русски, пульт переводит на английский локальной моделью и отправляет агенту. Ответ агента переводится обратно на русский. Код, пути, команды и флаги не переводятся.

## Установка

Нужны Windows 10/11, Python 3.12 (через `uv`), залогиненные `claude` и `agy`.

```powershell
cd E:\Slack
uv venv -p 3.12 .venv
uv pip install -p .venv\Scripts\python.exe -e .[dev]
```

## Модели перевода (один раз)

Модели `opus-mt-ru-en` и `opus-mt-en-ru` скачиваются с Hugging Face и конвертируются в CTranslate2 в отдельном окружении. Только здесь нужен интернет.

```powershell
uv venv -p 3.12 tools\.venv-convert
uv pip install -p tools\.venv-convert\Scripts\python.exe torch --index-url https://download.pytorch.org/whl/cpu
uv pip install -p tools\.venv-convert\Scripts\python.exe ctranslate2 transformers sentencepiece
tools\.venv-convert\Scripts\python tools\convert_models.py
```

Хэши файлов пишутся в `models\manifest.json` и проверяются при каждом запуске.

## Запуск

```powershell
.venv\Scripts\python -m agent_panel
```

Ярлык на рабочий стол (запуск без окна консоли): `.venv\Scripts\python tools\make_shortcut.py` — появится **Agent Panel**. Без консоли ошибки пишутся в `%APPDATA%\AgentPanel\panel.log`.

- **File > New channel** — папка проекта и агент (`Claude Code` или `Antigravity`).
- **Preview** в строке ввода — показать английский перевод перед отправкой (второй **Send** отправляет).
- **Send as is** — отправить без перевода.
- **Show original** под ответом — английский оригинал.
- **Stop** — прервать ход агента.
- **Settings** — тема, заставка, превью и **Load my Claude settings**: выключи, чтобы Claude в пульте не грузил твои глобальные плагины, хуки и CLAUDE.md (примерно −30% входных токенов на ход; разрешённых команд из `~/.claude` тоже не будет, карточек станет больше). Действует на чаты, открытые после изменения.
- Данные: `%APPDATA%\AgentPanel\panel.db`.

Тесты: `.venv\Scripts\python -m pytest`.

## Своя тема

Скопируй `themes\default` в `themes\<имя>`, поменяй цвета в `theme.json`, стили в `style.qss`, иконки в `icons\`. Выбери тему в **Settings**. **Ctrl+Shift+R** перезагружает тему без перезапуска. Список ключей и имён элементов — в [themes/README.md](themes/README.md).

## Безопасность

Что пульт делает:
- запускает те же `claude` и `agy`, что и ты в терминале, как дочерние процессы; аргументы передаются списком, текст — через stdin;
- в Claude Code каждое рискованное действие спрашивает у тебя карточкой (**Allow once** / **Allow in this chat** / **Deny**); «Allow in this chat» живёт только в памяти до закрытия пульта;
- в `agy` разрешений по запросу нет: что не разрешено его правилами, получает отказ, и пульт показывает этот отказ в чате.

Чего пульт не делает (проверяется тестом `tests/test_security_rules.py`):
- не открывает сетевых портов и сам не ходит в интернет;
- не меняет настройки агентов, не включает режимы обхода разрешений, не хранит ключи и пароли.

**Важно:** Claude Code запускается без `--bare` (иначе не работает вход по подписке). Поэтому в каждой сессии подгружаются хуки, плагины и `.mcp.json` проекта, а также твой глобальный CLAUDE.md. Добавляй в каналы только свои проекты.
