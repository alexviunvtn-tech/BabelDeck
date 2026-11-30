import hashlib
import json
from pathlib import Path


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
