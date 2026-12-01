import pytest

from agent_panel.translate import llm
from agent_panel.translate.llm import LlamaTranslator, build_llm_messages, clean_llm_output
from agent_panel.translate.pipeline import translate_text
from agent_panel.translate.protect import PlaceholderError


class StubLlama:
    """Stands in for llama_cpp.Llama: remembers its arguments, answers with `reply(user_text)`."""
    made = []

    def __init__(self, model_path, **kwargs):
        self.model_path, self.kwargs, self.calls = model_path, kwargs, []
        StubLlama.made.append(self)

    def create_chat_completion(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        content = messages[0]["content"]
        text = content[0]["text"] if isinstance(content, list) else content.rsplit("\n\n", 1)[-1]
        return {"choices": [{"message": {"content": self.reply(text)}}]}

    def reply(self, text):
        return f"RU {text}"


@pytest.fixture
def stub(monkeypatch):
    StubLlama.made = []
    monkeypatch.setattr(llm, "_llama_class", lambda runtime: StubLlama)
    return StubLlama


def test_messages_contain_text_and_languages():
    m = build_llm_messages("hymt2", "Hello ZXQ0QXZ", "en", "ru")
    assert m[0]["role"] == "user" and m[0]["content"].endswith("\n\nHello ZXQ0QXZ")
    assert "into Russian" in m[0]["content"] and "Keep every token like ZXQ0QXZ" in m[0]["content"]
    g = build_llm_messages("translategemma", "Привет", "ru", "en")
    assert g == [{"role": "user", "content": [{"type": "text", "source_lang_code": "ru",
                                              "target_lang_code": "en", "text": "Привет"}]}]


def test_clean_strips_preamble_and_quotes():
    assert clean_llm_output('Here is the translation: "Колесо на земле."', "The wheel is on the ground.") == \
        "Колесо на земле."
    assert clean_llm_output("Перевод:\n\n«Готово.»", "Done.") == "Готово."
    assert clean_llm_output("translation: Fixed.", "Исправлено.") == "Fixed."


def test_clean_drops_trailing_explanation():
    raw = "Я починил колесо.\n\nNote: \"wheel\" was translated as «колесо»."
    assert clean_llm_output(raw, "I fixed the wheel.") == "Я починил колесо."


def test_clean_keeps_legit_quotes():
    assert clean_llm_output('"Да", — сказал он.', '"Yes," he said.') == '"Да", — сказал он.'
    assert clean_llm_output('Нажми "OK" и "Apply"', 'Press "OK" and "Apply"') == 'Нажми "OK" и "Apply"'
    assert clean_llm_output("«Готово»", '"Done"') == "«Готово»"


def test_translate_uses_cleaned_output(stub, tmp_path):
    stub.reply = lambda self, text: f"Here is the translation:\n\nRU {text}\n\nHope this helps."
    tr = LlamaTranslator(tmp_path / "m.gguf", "hymt2")
    assert tr.translate("Hello.", "en", "ru") == "RU Hello."
    _, kwargs = stub.made[0].calls[0]
    assert kwargs["temperature"] == 0


def test_lost_placeholder_raises_in_pipeline(stub, tmp_path):
    stub.reply = lambda self, text: "Открой файл."  # ZXQ0QXZ eaten
    tr = LlamaTranslator(tmp_path / "m.gguf", "translategemma")
    with pytest.raises(PlaceholderError):
        translate_text(tr, "Open `a.py`.", "en", "ru")


def test_gpu_layers_zero(stub, tmp_path):
    tr = LlamaTranslator(tmp_path / "m.gguf", "hymt2", threads=3)
    assert not stub.made  # lazy: nothing loaded before the first translation
    tr.translate("Hi.", "en", "ru")
    tr.translate("Bye.", "en", "ru")
    assert len(stub.made) == 1
    assert stub.made[0].kwargs["n_gpu_layers"] == 0 and stub.made[0].kwargs["n_threads"] == 3


def test_whole_line_in_one_call(stub, tmp_path):
    tr = LlamaTranslator(tmp_path / "m.gguf", "hymt2")
    translate_text(tr, "Done. I renamed the file. Nothing was pushed.", "en", "ru")
    assert len(stub.made[0].calls) == 1


def test_llama_runtime_allows_second_openmp(monkeypatch, tmp_path):
    # ctranslate2 brings libiomp5md.dll, llama.cpp brings libomp.dll: without this the second one aborts the app
    import sys
    import types
    monkeypatch.delenv("KMP_DUPLICATE_LIB_OK", raising=False)
    monkeypatch.setitem(sys.modules, "llama_cpp", types.SimpleNamespace(Llama=StubLlama))
    assert llm._llama_class(tmp_path) is StubLlama
    import os
    assert os.environ["KMP_DUPLICATE_LIB_OK"] == "TRUE"
