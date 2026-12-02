"""One shared translation queue for all chats: jobs run strictly one at a time, FIFO."""
import queue

from PySide6.QtCore import QObject, QThread, Signal

from .engine import Translator
from .pipeline import translate_text

_STOP = object()
_SWAP = object()


class _Loop(QThread):
    def __init__(self, worker: "TranslationWorker"):
        super().__init__()
        self._worker = worker

    def run(self) -> None:
        self._worker._run()


class TranslationWorker(QObject):
    done = Signal(str, str)    # job_id, result
    failed = Signal(str, str)  # job_id, error

    def __init__(self, translator: Translator):
        super().__init__()
        self._tr = translator
        self._jobs: queue.Queue = queue.Queue()
        self._thread = _Loop(self)

    def start(self) -> None:
        self._thread.start()

    def submit(self, job_id: str, text: str, src: str, dst: str) -> None:
        self._jobs.put((job_id, text, src, dst))

    def set_translator(self, translator: Translator) -> None:
        """Queued like a job: the running job finishes on the old translator, the next one uses the new."""
        self._jobs.put((_SWAP, translator))

    def shutdown(self, timeout_ms: int = 5000) -> None:
        # Drop queued translations so app exit never stalls for minutes behind pending CPU LLM jobs.
        while True:
            try:
                self._jobs.get_nowait()
            except queue.Empty:
                break
        self._jobs.put(_STOP)
        self._thread.wait(timeout_ms)

    def _run(self) -> None:
        while (job := self._jobs.get()) is not _STOP:
            if job[0] is _SWAP:
                self._tr = job[1]
                continue
            job_id, text, src, dst = job
            try:
                self.done.emit(job_id, translate_text(self._tr, text, src, dst))
            except Exception as e:  # one bad job must not stop the queue for every other chat
                self.failed.emit(job_id, str(e))
