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
