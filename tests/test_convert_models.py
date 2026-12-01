import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "tools"))
from convert_models import merge_manifest  # noqa: E402


def test_manifest_merge_keeps_other_engines():
    old = {"files": {"opus-mt-ru-en/model.bin": "a", "opus-mt-tc-big-zle-en/model.bin": "old"}}
    new = {"opus-mt-tc-big-zle-en/model.bin": "new", "opus-mt-tc-big-en-zle/model.bin": "b"}
    assert merge_manifest(old, new) == {"files": {
        "opus-mt-ru-en/model.bin": "a",
        "opus-mt-tc-big-zle-en/model.bin": "new",
        "opus-mt-tc-big-en-zle/model.bin": "b",
    }}


def test_manifest_merge_drops_stale_files_of_same_engine():
    old = {"files": {"opus-mt-ru-en/model.bin": "a", "opus-mt-ru-en/old.json": "x"}}
    assert merge_manifest(old, {"opus-mt-ru-en/model.bin": "a2"}, prefixes=["opus-mt-ru-en/"]) == {
        "files": {"opus-mt-ru-en/model.bin": "a2"}}


def test_manifest_merge_from_nothing():
    assert merge_manifest(None, {"x.gguf": "h"}) == {"files": {"x.gguf": "h"}}
