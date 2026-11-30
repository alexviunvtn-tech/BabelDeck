import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # tests never open real windows

from agent_panel.translate.engine import Translator


class FakeTranslator(Translator):
    """Stands in for the real models: marks the text with the target language."""

    def translate(self, text: str, src: str, dst: str) -> str:
        return f"[{dst}]{text}"


import gc

import pytest


@pytest.fixture(autouse=True)
def _collect_qt_garbage():
    """Collect each test's Qt garbage right after it, while its threads are stopped.
    shortcut: PySide 6.12 can abort when cyclic GC frees widgets of an earlier test while another test's
    translator thread emits signals; root cause not found, revisit on a PySide upgrade."""
    yield
    gc.collect()
