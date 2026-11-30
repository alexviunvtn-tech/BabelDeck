import hashlib
import json

import pytest

from agent_panel.translate.engine import ModelIntegrityError, verify_models


def make_models(root):
    f = root / "a" / "model.bin"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"weights")
    manifest = {"files": {"a/model.bin": hashlib.sha256(b"weights").hexdigest()}}
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_verify_ok(tmp_path):
    make_models(tmp_path)
    verify_models(tmp_path)  # no raise


def test_verify_tampered(tmp_path):
    make_models(tmp_path)
    (tmp_path / "a" / "model.bin").write_bytes(b"x")
    with pytest.raises(ModelIntegrityError):
        verify_models(tmp_path)


def test_verify_missing_manifest(tmp_path):
    with pytest.raises(ModelIntegrityError):
        verify_models(tmp_path)


def test_verify_missing_file(tmp_path):
    make_models(tmp_path)
    (tmp_path / "a" / "model.bin").unlink()
    with pytest.raises(ModelIntegrityError):
        verify_models(tmp_path)
