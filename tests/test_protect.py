import pytest

from agent_panel.translate.protect import PlaceholderError, mask, unmask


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


def test_duplicated_placeholder_raises():
    masked, table = mask("файл `a.py`")
    with pytest.raises(PlaceholderError):
        unmask(masked + next(iter(table)), table)


@pytest.mark.parametrize("src, hidden", [
    ("поправь WheelMesh в коде", "WheelMesh"),
    ("вызови wheel_mesh_deform сейчас", "wheel_mesh_deform"),
    ("модуль agent_panel.translate.engine сломан", "agent_panel.translate.engine"),
    ("открой файл Wheel.as", "Wheel.as"),
    ("флаг -p и --verbose", "--verbose"),
    ("путь ./a/b и /usr/bin/env", "/usr/bin/env"),
    ("в Blender модель кривая", "Blender"),
    ("E:\\Slack\\x.py упал", "x.py"),
])
def test_protected_tokens_hidden(src, hidden):
    masked, table = mask(src)
    assert hidden not in masked
    assert unmask(masked, table) == src


def test_markdown_prefix_hidden():
    masked, table = mask("# Заголовок\n- пункт")
    assert not masked.startswith("#")
    assert unmask(masked, table) == "# Заголовок\n- пункт"


def test_plain_russian_untouched():
    assert mask("просто русский текст") == ("просто русский текст", {})


@pytest.mark.parametrize("src", ["open E:/Slack/app.py now", "открой E:/Slack/app.py сейчас"])
def test_forward_slash_drive_path_masked_whole(src):
    masked, table = mask(src)
    assert "E:" not in masked and "E:/Slack/app.py" in table.values()
    assert unmask(masked, table) == src


@pytest.mark.parametrize("src", ["The marker ZXQ0QXZ appears in `a.py`.",
                                 "keep ZXQ5QXZ and ZXQ0QXZ, then `x` `y` `z` `w` `v`"])
def test_placeholder_looking_text_survives(src):
    masked, table = mask(src)
    assert unmask(masked, table) == src


def test_mask_slash_command_keeps_args_translatable():
    masked, table = mask("/review проверь подвеску")
    assert list(table.values()) == ["/review"] and masked.endswith(" проверь подвеску")
    masked, table = mask("@claude /plugin:do-it_2 сделай")
    assert "@claude /plugin:do-it_2" in table.values() and "сделай" in masked
    masked, table = mask("первая строка\n/compact")
    assert "/compact" in table.values()


def test_slash_in_middle_not_masked():
    _, table = mask("путь a/b и /review потом")
    assert not any(v.startswith("/") for v in table.values())
    _, table = mask("/usr/bin лежит тут")  # a path, not a command
    assert "/usr" not in table.values()
