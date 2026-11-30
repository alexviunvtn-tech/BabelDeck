import sys

from agent_panel.console import attach_hidden_console, redirect_output


class FakeKernel32:
    def __init__(self, has_console):
        self.window = 77 if has_console else 0
        self.allocated = False

    def GetConsoleWindow(self):
        return self.window

    def AllocConsole(self):
        self.allocated = True
        self.window = 99
        return 1


class FakeUser32:
    def __init__(self):
        self.calls = []

    def ShowWindow(self, hwnd, cmd):
        self.calls.append((hwnd, cmd))
        return 1


def test_console_left_alone_when_present():
    k, u = FakeKernel32(has_console=True), FakeUser32()
    assert attach_hidden_console(k, u) is False
    assert not k.allocated and u.calls == []


def test_hidden_console_created_when_missing():
    # pythonw has no console: agents must share a hidden one, so CTRL_BREAK (Stop) reaches them
    k, u = FakeKernel32(has_console=False), FakeUser32()
    assert attach_hidden_console(k, u) is True
    assert k.allocated and u.calls == [(99, 0)]  # SW_HIDE


def test_output_goes_to_log_without_console(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    redirect_output(tmp_path / "panel.log")
    print("hello", file=sys.stderr)
    sys.stderr.flush()
    assert "hello" in (tmp_path / "panel.log").read_text(encoding="utf-8")


def test_output_untouched_with_console(tmp_path):
    before = sys.stderr
    redirect_output(tmp_path / "panel.log")
    assert sys.stderr is before and not (tmp_path / "panel.log").exists()
