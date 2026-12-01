from agent_panel.translate.protect import mask, unmask
from conftest import FakeTranslator


def test_fake_translator_contract():
    masked, table = mask("исправь `do_not_translate_me()` в a.py")
    out = FakeTranslator().translate(masked, "ru", "en")
    assert out != masked
    assert unmask(out, table).endswith("исправь `do_not_translate_me()` в a.py")


def test_ct2_tokens_with_target_token():
    from agent_panel.translate.engine import ct2_tokens
    assert ct2_tokens(["▁Hi"], ">>rus<<") == [">>rus<<", "▁Hi", "</s>"]


def test_ct2_tokens_without_token():
    from agent_panel.translate.engine import ct2_tokens
    assert ct2_tokens(["▁Hi"], None) == ["▁Hi", "</s>"]
