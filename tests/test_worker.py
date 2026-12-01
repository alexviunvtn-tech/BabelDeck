import threading
import time

import pytest

from agent_panel.translate.worker import TranslationWorker
from conftest import FakeTranslator


@pytest.fixture
def make_worker(qtbot):
    workers = []

    def make(tr):
        w = TranslationWorker(tr)
        w.start()
        workers.append(w)
        return w

    yield make
    for w in workers:
        w.shutdown()


def test_done_signal(qtbot, make_worker):
    w = make_worker(FakeTranslator())
    with qtbot.waitSignal(w.done, timeout=3000) as sig:
        w.submit("a", "привет", "ru", "en")
    assert sig.args == ["a", "[en]привет"]


def test_fifo_order(qtbot, make_worker):
    class Slow(FakeTranslator):
        def __init__(self):
            self.active = 0
            self.max_active = 0
            self.lock = threading.Lock()

        def translate(self, text, src, dst):
            with self.lock:
                self.active += 1
                self.max_active = max(self.max_active, self.active)
            time.sleep(0.05)
            with self.lock:
                self.active -= 1
            return super().translate(text, src, dst)

    tr = Slow()
    w = make_worker(tr)
    got = []
    w.done.connect(lambda job, _: got.append(job))
    for job in ("in:1:1", "out:2:1", "in:1:2"):
        w.submit(job, "текст", "ru", "en")
    qtbot.waitUntil(lambda: len(got) == 3, timeout=3000)
    assert got == ["in:1:1", "out:2:1", "in:1:2"]
    assert tr.max_active == 1  # strictly one at a time


def test_placeholder_error_goes_to_failed(qtbot, make_worker):
    class Lossy(FakeTranslator):
        def translate(self, text, src, dst):
            return "без меток"

    w = make_worker(Lossy())
    with qtbot.waitSignal(w.failed, timeout=3000) as sig:
        w.submit("x", "открой `a.py`", "ru", "en")
    assert sig.args[0] == "x" and "placeholder" in sig.args[1]


def test_any_translator_error_goes_to_failed_and_queue_goes_on(qtbot, make_worker):
    class Broken(FakeTranslator):
        def translate(self, text, src, dst):
            if "бум" in text:
                raise RuntimeError("model crashed")
            return super().translate(text, src, dst)

    w = make_worker(Broken())
    with qtbot.waitSignal(w.failed, timeout=3000):
        w.submit("bad", "бум", "ru", "en")
    with qtbot.waitSignal(w.done, timeout=3000) as sig:
        w.submit("good", "привет", "ru", "en")
    assert sig.args[0] == "good"


def test_switch_between_jobs(qtbot, make_worker):
    started = threading.Event()

    class SlowA(FakeTranslator):
        def translate(self, text, src, dst):
            started.set()
            time.sleep(0.2)
            return "A:" + text

    class B(FakeTranslator):
        def translate(self, text, src, dst):
            return "B:" + text

    w = make_worker(SlowA())
    got = []
    w.done.connect(lambda job, out: got.append((job, out)))
    w.submit("1", "один", "ru", "en")
    assert started.wait(2)
    w.set_translator(B())  # while job 1 is running
    w.submit("2", "два", "ru", "en")
    qtbot.waitUntil(lambda: len(got) == 2, timeout=3000)
    assert got == [("1", "A:один"), ("2", "B:два")]
