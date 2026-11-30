import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # tests never open real windows

from agent_panel.translate.engine import Translator


class FakeTranslator(Translator):
    """Stands in for the real models: marks the text with the target language."""

    def translate(self, text: str, src: str, dst: str) -> str:
        return f"[{dst}]{text}"
