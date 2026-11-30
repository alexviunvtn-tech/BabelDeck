"""Start without a console window (pythonw, desktop shortcut) and still stop agents with CTRL_BREAK."""
import sys
from pathlib import Path

SW_HIDE = 0


def attach_hidden_console(kernel32=None, user32=None) -> bool:
    """Give the panel a hidden console when it has none. Agents started from it share this console:
    no black windows pop up, and CTRL_BREAK (Stop for agy) can reach them. Returns True if one was made."""
    if kernel32 is None:
        if sys.platform != "win32":
            return False
        import ctypes
        kernel32, user32 = ctypes.windll.kernel32, ctypes.windll.user32
    if kernel32.GetConsoleWindow():
        return False  # started from a terminal: keep it as is
    kernel32.AllocConsole()
    user32.ShowWindow(kernel32.GetConsoleWindow(), SW_HIDE)
    return True


def redirect_output(log_path: Path) -> None:
    """pythonw has no stdout/stderr: send errors to a log file instead of losing them."""
    if sys.stderr is not None:
        return
    log = open(log_path, "a", encoding="utf-8", buffering=1)  # stays open for the whole run
    sys.stdout = sys.stderr = log
