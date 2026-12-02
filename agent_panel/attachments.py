"""Files and images Master drops into a chat or thread. A file inside the project folder is passed by its path;
one from elsewhere is copied into <project>/.babeldeck/attachments. The agent gets paths, never contents.
The panel writes nothing else into the project, never overwrites a file and never runs one."""
import re
from datetime import datetime
from pathlib import Path

from PySide6.QtGui import QImage

MAX_BYTES = 200 * 1024 * 1024
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
ATTACH_DIR = Path(".babeldeck") / "attachments"
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')  # not allowed in Windows file names


class AttachError(ValueError):
    """The message is a ready English hint for the composer."""


def safe_name(name: str) -> str:
    return _FORBIDDEN.sub("_", name).rstrip(". ") or "file"


def _kind(name: str) -> str:
    return "image" if Path(name).suffix.lower() in IMAGE_EXT else "file"


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _new_file(project_root: Path, name: str, now: datetime):
    """Opens a new file for writing under ATTACH_DIR: YYYYMMDD-HHMMSS_<name>, then -2, -3… Never an existing one."""
    if not project_root.is_dir():  # moved or deleted: never create the project folder
        raise AttachError(f"The project folder is missing: {project_root}")
    root = project_root.resolve()
    folder = project_root / ATTACH_DIR
    if not folder.resolve().is_relative_to(root):  # e.g. .babeldeck is a link that leads out of the project
        raise AttachError("The attachments folder is outside the project.")
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise AttachError("Can't write to the project folder.") from None
    stem, suffix = Path(safe_name(name)).stem, Path(safe_name(name)).suffix
    base = f"{now:%Y%m%d-%H%M%S}_{stem}"
    for n in range(1, 10_000):
        path = folder / f"{base}{'' if n == 1 else f'-{n}'}{suffix}"
        try:
            return path, open(path, "xb")  # "x": fails instead of overwriting
        except FileExistsError:
            continue
        except OSError:
            raise AttachError("Can't write to the project folder.") from None
    raise AttachError(f"Too many files named {name}.")


def prepare(project_root: Path, src: Path, now: datetime) -> tuple[str, str, str]:
    """(path relative to the project with forward slashes, original name, "image" | "file")."""
    name = src.name
    if src.is_dir():
        raise AttachError("Folders can't be attached: drop the files.")
    try:
        size = src.stat().st_size
    except OSError:
        raise AttachError(f"Can't read {name}.") from None
    if size > MAX_BYTES:
        raise AttachError(f"{name} is larger than 200 MB.")
    root, real = project_root.resolve(), src.resolve()
    if real.is_relative_to(root):
        return _rel(root, real), name, _kind(name)
    path: Path | None = None
    try:
        with open(src, "rb") as source:
            path, target = _new_file(project_root, name, now)
            copied = 0
            try:
                with target:
                    while chunk := source.read(1 << 20):
                        copied += len(chunk)
                        if copied > MAX_BYTES:
                            raise AttachError(f"{name} is larger than 200 MB.")
                        try:
                            target.write(chunk)
                        except OSError:
                            raise AttachError("Can't write to the project folder.") from None
            except BaseException:
                path.unlink(missing_ok=True)
                raise
    except AttachError:
        raise
    except OSError:
        if path is not None:
            path.unlink(missing_ok=True)
        raise AttachError(f"Can't read {name}.") from None
    return _rel(root, path.resolve()), name, _kind(name)


def save_clipboard_image(project_root: Path, image: QImage, now: datetime) -> tuple[str, str, str]:
    """A pasted image (Ctrl+V) is saved as PNG, like a dropped file from outside the project."""
    name = "clipboard.png"
    path, target = _new_file(project_root, name, now)
    target.close()  # the name is ours now; Qt writes the PNG into it
    if not image.save(str(path), "PNG"):
        path.unlink(missing_ok=True)
        raise AttachError("Can't save the pasted image.")
    return _rel(project_root.resolve(), path.resolve()), name, "image"
