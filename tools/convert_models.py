"""One-time conversion of Helsinki-NLP opus-mt models to CTranslate2 (int8).

Run in a separate venv (tools\\.venv-convert) with: ctranslate2 transformers torch sentencepiece.
This is the only place that downloads from the internet. Writes models/manifest.json with sha256.
"""
import hashlib
import json
import sys
from pathlib import Path

import ctranslate2

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
PAIRS = {"opus-mt-ru-en": "Helsinki-NLP/opus-mt-ru-en", "opus-mt-en-ru": "Helsinki-NLP/opus-mt-en-ru"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    MODELS.mkdir(exist_ok=True)
    for name, repo in PAIRS.items():
        print(f"converting {repo} -> models/{name}")
        conv = ctranslate2.converters.TransformersConverter(repo, copy_files=["source.spm", "target.spm"])
        conv.convert(str(MODELS / name), quantization="int8", force=True)
    files = {
        p.relative_to(MODELS).as_posix(): sha256(p)
        for name in PAIRS for p in sorted((MODELS / name).rglob("*")) if p.is_file()
    }
    (MODELS / "manifest.json").write_text(json.dumps({"files": files}, indent=2), encoding="utf-8")
    print(f"manifest: {len(files)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
