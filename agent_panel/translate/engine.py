import hashlib
import json
from pathlib import Path
from typing import Literal, Protocol

Lang = Literal["ru", "en"]


class Translator(Protocol):
    def translate(self, text: str, src: Lang, dst: Lang) -> str:
        """Translate one segment. No masking here: the pipeline does it."""
        ...


class CT2Translator(Translator):
    """opus-mt via CTranslate2 + sentencepiece, loaded lazily per direction."""

    def __init__(self, models_dir: Path, device: str = "cpu", threads: int = 4):
        self._dir, self._device, self._threads = models_dir, device, threads
        self._loaded: dict[tuple[str, str], tuple] = {}

    def _load(self, src: str, dst: str):
        if (src, dst) not in self._loaded:
            import ctranslate2
            import sentencepiece as spm

            path = self._dir / f"opus-mt-{src}-{dst}"
            model = ctranslate2.Translator(str(path), device=self._device, intra_threads=self._threads)
            sp_src = spm.SentencePieceProcessor(model_file=str(path / "source.spm"))
            sp_dst = spm.SentencePieceProcessor(model_file=str(path / "target.spm"))
            self._loaded[(src, dst)] = (model, sp_src, sp_dst)
        return self._loaded[(src, dst)]

    def translate(self, text: str, src: Lang, dst: Lang) -> str:
        if not text.strip():
            return text
        model, sp_src, sp_dst = self._load(src, dst)
        tokens = sp_src.encode(text, out_type=str) + ["</s>"]  # Marian expects the end token, as HF's tokenizer adds it
        result = model.translate_batch([tokens], beam_size=4, max_decoding_length=512)
        return sp_dst.decode(result[0].hypotheses[0])


class ModelIntegrityError(Exception):
    def __init__(self, path):
        super().__init__(f"model file missing or changed: {path}")
        self.path = path


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_models(models_dir: Path) -> None:
    manifest = models_dir / "manifest.json"
    try:
        files = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        raise ModelIntegrityError(manifest) from None
    for rel, digest in files.items():
        path = models_dir / rel
        if not path.is_file() or _sha256(path) != digest:
            raise ModelIntegrityError(path)
