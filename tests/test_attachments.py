import os
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from agent_panel import attachments
from agent_panel.attachments import AttachError, prepare, safe_name, save_clipboard_image

NOW = datetime(2026, 12, 1, 11, 5, 12)


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "Проект Game"
    r.mkdir()
    return r


@pytest.fixture
def outside(tmp_path):
    o = tmp_path / "Downloads"
    o.mkdir()
    return o


def test_inside_project_not_copied(root):
    src = root / "Source" / "Vehicle" / "WheelMesh.as"
    src.parent.mkdir(parents=True)
    src.write_text("mesh")
    assert prepare(root, src, NOW) == ("Source/Vehicle/WheelMesh.as", "WheelMesh.as", "file")
    assert not (root / ".babeldeck").exists()


def test_outside_copied_with_timestamp(root, outside):
    src = outside / "wheel.PNG"
    src.write_bytes(b"\x89PNG data")
    rel, name, kind = prepare(root, src, NOW)
    assert (rel, name, kind) == (".babeldeck/attachments/20261201-110512_wheel.PNG", "wheel.PNG", "image")
    assert (root / rel).read_bytes() == b"\x89PNG data" and src.exists()


def test_same_name_twice_gets_suffix(root, outside):
    (outside / "a").mkdir()
    (outside / "b").mkdir()
    (outside / "a" / "shot.png").write_bytes(b"first")
    (outside / "b" / "shot.png").write_bytes(b"second")
    first = prepare(root, outside / "a" / "shot.png", NOW)[0]
    second = prepare(root, outside / "b" / "shot.png", NOW)[0]
    third = prepare(root, outside / "a" / "shot.png", NOW)[0]
    assert (first, second, third) == (".babeldeck/attachments/20261201-110512_shot.png",
                                      ".babeldeck/attachments/20261201-110512_shot-2.png",
                                      ".babeldeck/attachments/20261201-110512_shot-3.png")
    assert (root / first).read_bytes() == b"first" and (root / second).read_bytes() == b"second"


def test_cyrillic_and_spaces_kept(root, outside):
    src = outside / "Скриншот колеса 1.png"
    src.write_bytes(b"img")
    rel, name, kind = prepare(root, src, NOW)
    assert (rel, name, kind) == (".babeldeck/attachments/20261201-110512_Скриншот колеса 1.png",
                                 "Скриншот колеса 1.png", "image")
    assert (root / rel).read_bytes() == b"img"
    inside = root / "Док ументы" / "план.md"
    inside.parent.mkdir()
    inside.write_text("x", encoding="utf-8")
    assert prepare(root, inside, NOW)[0] == "Док ументы/план.md"


def test_forbidden_chars_replaced():
    assert safe_name('a<b>c:d"e/f\\g|h?i*j.txt') == "a_b_c_d_e_f_g_h_i_j.txt"
    assert safe_name("tab\there.txt") == "tab_here.txt"  # control characters are not allowed either
    assert safe_name("name. ") == "name"  # Windows drops trailing dots and spaces
    assert safe_name("Скриншот 1.png") == "Скриншот 1.png"


def test_folder_rejected(root, outside):
    with pytest.raises(AttachError, match=r"^Folders can't be attached: drop the files\.$"):
        prepare(root, outside, NOW)
    with pytest.raises(AttachError, match=r"^Folders can't be attached: drop the files\.$"):
        prepare(root, root, NOW)


def test_too_big_rejected(root, outside, monkeypatch):
    monkeypatch.setattr(attachments, "MAX_BYTES", 10)
    src = outside / "big.bin"
    src.write_bytes(b"x" * 11)
    with pytest.raises(AttachError, match=r"^big\.bin is larger than 200 MB\.$"):
        prepare(root, src, NOW)
    assert not (root / ".babeldeck").exists()
    assert attachments.MAX_BYTES == 10 and 200 * 1024 * 1024 == 209715200


def test_unreadable_rejected(root, outside):
    with pytest.raises(AttachError, match=r"^Can't read gone\.png\.$"):
        prepare(root, outside / "gone.png", NOW)


def test_never_overwrites(root, outside):
    target = root / ".babeldeck" / "attachments" / "20261201-110512_log.txt"
    target.parent.mkdir(parents=True)
    target.write_text("old")
    src = outside / "log.txt"
    src.write_text("new")
    assert prepare(root, src, NOW)[0] == ".babeldeck/attachments/20261201-110512_log-2.txt"
    assert target.read_text() == "old"


def test_copy_must_stay_inside_project(root, outside):
    link = root / ".babeldeck"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except OSError:  # symlinks need extra rights on Windows; a junction does not
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
    src = outside / "x.png"
    src.write_bytes(b"x")
    with pytest.raises(AttachError):
        prepare(root, src, NOW)
    assert not (outside / "attachments").exists()  # nothing is created outside the project, not even a folder


def test_clipboard_png_saved(root, qapp):
    image = QImage(4, 3, QImage.Format_RGB32)
    image.fill(QColor(10, 20, 30))
    rel, name, kind = save_clipboard_image(root, image, NOW)
    assert (rel, name, kind) == (".babeldeck/attachments/20261201-110512_clipboard.png", "clipboard.png", "image")
    back = QImage(str(root / rel))
    assert (back.width(), back.height()) == (4, 3)
    assert save_clipboard_image(root, image, NOW)[0] == ".babeldeck/attachments/20261201-110512_clipboard-2.png"


def test_missing_project_folder_not_created(tmp_path, outside):
    src = outside / "a.txt"
    src.write_text("a")
    gone = tmp_path / "moved away"
    with pytest.raises(AttachError, match=r"^The project folder is missing: "):
        prepare(gone, src, NOW)
    assert not gone.exists()


def test_unwritable_project_gives_hint(root, qapp, monkeypatch):
    def refuse(*a, **kw):
        raise PermissionError("read-only")
    monkeypatch.setattr(attachments.Path, "mkdir", refuse)
    with pytest.raises(AttachError, match=r"^Can't write to the project folder\.$"):
        save_clipboard_image(root, QImage(2, 2, QImage.Format_RGB32), NOW)
