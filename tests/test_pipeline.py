import pytest

from agent_panel.translate.pipeline import needs_translation, translate_text
from agent_panel.translate.protect import PlaceholderError
from conftest import FakeTranslator


class RecordingTranslator(FakeTranslator):
    def __init__(self):
        self.calls = []

    def translate(self, text, src, dst):
        self.calls.append(text)
        return super().translate(text, src, dst)


def test_english_message_skips_translation():
    assert not needs_translation("fix the bug in a.py", "ru")


def test_russian_message_needs_translation():
    assert needs_translation("почини `a.py`", "ru")


def test_english_reply_needs_translation():
    assert needs_translation("I fixed `a.py`.", "en")


def test_code_only_reply_needs_no_translation():
    assert not needs_translation("```\nx = 1\n```", "en")


def test_long_text_fully_translated():
    text = ("Это предложение номер один. " * 80).strip()
    out = translate_text(FakeTranslator(), text, "ru", "en")
    assert out.count("Это предложение") == 80  # nothing cut off


def test_one_sentence_per_call():
    # opus-mt drops sentences when given several at once (Docs/translation-eval.md)
    tr = RecordingTranslator()
    translate_text(tr, "Done. I renamed the file. Nothing was pushed.", "en", "ru")
    assert tr.calls == ["Done.", "I renamed the file.", "Nothing was pushed."]


def test_overlong_sentence_split_without_loss():
    tr = RecordingTranslator()
    text = " ".join(["слово"] * 200)  # ~1200 chars, no sentence end
    out = translate_text(tr, text, "ru", "en")
    assert all(len(c) <= 400 for c in tr.calls)
    assert out.count("слово") == 200


def test_line_structure_preserved():
    out = translate_text(FakeTranslator(), "# Заголовок\n- пункт\n\nабзац", "ru", "en")
    lines = out.splitlines()
    assert lines[0].startswith("# ") and lines[1].startswith("- ") and lines[2] == ""


def test_code_untouched():
    src = "поправь ```\nint x = 1;\n``` срочно"
    assert "```\nint x = 1;\n```" in translate_text(FakeTranslator(), src, "ru", "en")


def test_lines_without_words_not_sent():
    tr = RecordingTranslator()
    translate_text(tr, "Run this:\n```\nls\n```\n\nDone.", "en", "ru")
    assert tr.calls == ["Run this:", "Done."]


def test_lost_placeholder_raises():
    class Lossy(FakeTranslator):
        def translate(self, text, src, dst):
            return "потеряно"

    with pytest.raises(PlaceholderError):
        translate_text(Lossy(), "открой `a.py`", "ru", "en")


class LineTranslator(RecordingTranslator):
    granularity = "line"


def test_line_granularity_keeps_sentences_together():
    tr = LineTranslator()
    translate_text(tr, "Done. I renamed the file. Nothing was pushed.", "en", "ru")
    assert tr.calls == ["Done. I renamed the file. Nothing was pushed."]


def test_sentence_granularity_unchanged():
    tr = RecordingTranslator()
    tr.granularity = lambda src, dst: "sentence"
    translate_text(tr, "Done. I renamed the file. Nothing was pushed.", "en", "ru")
    assert len(tr.calls) == 3


def test_line_granularity_splits_over_1500():
    tr = LineTranslator()
    text = " ".join(f"Sentence number {i} is here." for i in range(150))  # ~4000 chars, one line
    out = translate_text(tr, text, "en", "ru")
    assert len(tr.calls) >= 3 and all(len(c) <= 1500 for c in tr.calls)
    assert all(f"Sentence number {i} is here." in out for i in range(150))


def test_code_only_line_skips_engine():
    tr = LineTranslator()
    translate_text(tr, "Run this:\n`ls -la`\n" + r"E:\Work\b.py" + "\n\nDone.", "en", "ru")
    assert tr.calls == ["Run this:", "Done."]
