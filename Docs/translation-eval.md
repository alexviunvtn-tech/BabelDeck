# Translation eval (opus-mt, CTranslate2 int8, CPU)

## Placeholder formats

| Format | Intact | Note |
|---|---|---|
| `ZXQ{n}QXZ` | 16/16 | best |
| `[[{n}]]` | 4/16 |  |
| `XX{n}XX` | 16/16 |  |

## ru → en (format `ZXQ{n}QXZ`, avg 692 ms)

| Original | Translation | Placeholders intact | Time, ms |
|---|---|---|---|
| Почини `WheelMesh::Deform` в E:\Unreal Projects\Diesel\Wheel.as, колесо проваливается в землю при скорости выше 80. | Fix `WheelMesh::Deform` in E:\Unreal Projects\Diesel\Wheel.as, the wheel falls into the ground at a speed above 80. | yes | 1859 |
| Посмотри, почему в Blender модификатор Subdivision Surface ломает UV на краях модели. | See why in Blender the Subdivision Surface modifications UV at the end of the model. | yes | 550 |
| Добавь в AngelScript класс ADieselVehicle функцию get_engine_rpm, которая возвращает обороты двигателя. | Add to AngelScript the ADieselVehicle function of get_engine_rpm, which returns engine turnover. | yes | 457 |
| Запусти тесты через `pytest tests/test_store.py -v` и покажи, что упало. | Run the tests through `pytest tests/test_store.py -v` and show me what fell. | yes | 269 |
| Объясни, как работает Lumen в UE 5.8 и почему у меня на сцене мерцают тени. | Explain how Lumen works in UE 5.8 and why shadows are glowing on my stage. | yes | 707 |
| - Переименуй файл config.json в settings.json<br>- Обнови импорты в agent_panel/app.py<br>- Не трогай папку models/ | -  Rename config.json in settings.json<br>-  Re-imports in agent_panel/app.py<br>-  Do not touch models/ | yes | 944 |
| Сделай коммит с сообщением про исправление деформации колеса, но не пушь. | Make a comm with a message to correct the wheel deformation, but don't do it. | yes | 274 |
| В dcc-mcp сервер не отвечает после перезапуска Houdini, проверь логи в ./logs/server.log. | In dcc-mcp, the server does not respond after Houdini reset, check ./logs/server.log. logs | yes | 480 |

## en → ru (format `ZXQ{n}QXZ`, avg 1498 ms)

| Original | Translation | Placeholders intact | Time, ms |
|---|---|---|---|
| I found the cause in `WheelMesh::Deform`: the suspension offset is applied twice when the speed exceeds the threshold. I removed the second call in E:\Unreal Projects\Diesel\Wheel.as and the wheel now stays on the ground. | Я нашел причину в `WheelMesh::Deform`: смещение подвески применяется дважды, когда скорость превышает порог. Я снял второй вызов в E:\Unreal Projects\Diesel\Wheel.as, и колесо теперь остается на земле. | yes | 1964 |
| The Subdivision Surface modifier smooths UVs by default. Set **UV Smooth** to `Keep Boundaries` in the modifier panel, or apply the modifier after unwrapping. | Поддиректор поверхностного изменятеля сглаживает УФ по умолчанию. Установите **UV Smooth** на `Keep Boundaries` в панели изменятеля, или примените модификатор после распечатки. | yes | 2781 |
| I added `get_engine_rpm()` to `ADieselVehicle`. It reads the value from the engine component and returns it as a float. Let me know if you want it exposed to Blueprints. | Я добавил `get_engine_rpm()` в `ADieselVehicle`. Он читает значение от элемента двигателя и возвращает его как поплавок. Дайте мне знать, если вы хотите, чтобы он был открыт для голубых отпечатков. | yes | 4383 |
| Two tests failed:<br>- `test_session_id_persisted` — the column name is wrong.<br>- `test_cyrillic_and_spaces_in_path` — the path is stored as bytes instead of text. | Два испытания не прошли:<br>- `test_session_id_persisted` — название колонки неверное.<br>- `test_cyrillic_and_spaces_in_path` — путь хранится как байт, а не как текст. | yes | 1012 |
| Lumen computes global illumination in screen space and with distance fields. The flickering shadows usually come from low **Final Gather Quality** or from meshes that have no distance field. Check `r.Lumen.ScreenProbeGather` settings first. | Лумен вычисляет глобальное освещение в экранном пространстве и в полях дистанции. Фликерные тени, как правило, приходят из низкого ** Final Gather Cafety** или от сетчаток, у которых нет поля дистанции. Сначала проверьте настройки `r.Lumen.ScreenProbeGather`. | yes | 866 |
| Done. I renamed the file, updated the imports and left the models/ folder untouched. Should I run the tests now? | Я переименовал файл, обновил импорт и оставил модели/ папку нетронутыми. Провести тесты сейчас? | yes | 274 |
| I committed the changes with the message "fix: wheel deformation at high speed". Nothing was pushed. | Я сделал изменения с сообщением "Fix: деформация колеса на высокой скорости". | yes | 193 |
| The server crashed because the port in ./logs/server.log is already in use. Restart Houdini after closing the old process, or change the port with the `--port` flag. | Сервер разбился, потому что порт в ./logs/server.log уже используется. Перезапустить Hudini после закрытия старого процесса, или сменить порт флагом `--port`. | yes | 515 |

## Observations (builder)

- Placeholders: `ZXQ{n}QXZ` and `XX{n}XX` survive 16/16, `[[{n}]]` only 4/16. Code, paths and flags came back intact everywhere.
- Speed on CPU: ~0.7 s per Russian message, ~1.5 s per English paragraph (first call includes model load).
- **Dropped sentences.** When a line holds several sentences, opus-mt sometimes drops one: "Nothing was pushed." and "Done." vanished above. Translating sentence by sentence brings them back (checked on the same lines: "Ничего не толкнули.", "Договорились."). → Task 1.2 must split into sentences, not into 400-char chunks.
- **Jargon.** Slang and terms get literal or wrong: "не пушь" → "don't do it", "Blueprints" → "голубых отпечатков", "Subdivision Surface modifier" → "Поддиректор поверхностного изменятеля", "float" → "поплавок". In Russian messages Latin terms are protected, so writing `push`, `Blueprint` in Latin keeps them safe; English replies have no such protection.
- Small junk: a stray word after a path ("server.log. logs"), double space after `- `.

Verdict is Master's: (a) opus-mt is good enough → keep `ZXQ{n}QXZ`, go to Stage 1; (b) not good enough → second engine in-process (NLLB in CTranslate2 or an LLM via llama-cpp), repeat Task 0.4.
