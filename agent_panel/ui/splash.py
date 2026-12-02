"""High-tech boot splash: grid, scan line, HUD rings, glowing title and a log of real startup checks."""
import logging
import math
import random
import time
from typing import Iterator

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QLinearGradient, QPainter, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QPushButton, QWidget

from agent_panel.checks import CheckResult

from .theme import Theme

log = logging.getLogger("agent_panel.checks")
_CHARS_PER_SEC = 140
_RUNNING: set = set()  # keeps check threads alive after a skipped splash is gone


class _Runner(QThread):
    result = Signal(object)

    def __init__(self, checks: Iterator[CheckResult]):
        super().__init__()
        self._checks = checks
        self.finished.connect(lambda: _RUNNING.discard(self))

    def run(self) -> None:
        for r in self._checks:
            self.result.emit(r)


class _Line:
    def __init__(self, r: CheckResult, start: float):
        self.result = r
        self.head = f"> {r.name} {'.' * max(3, 24 - len(r.name))} "
        self.tag = "[ OK ]" if r.ok else "[FAIL]"
        self.detail = f"  {r.detail}"
        self.start = start
        self.end = start + len(self.text) / _CHARS_PER_SEC

    @property
    def text(self) -> str:
        return self.head + self.tag + self.detail


class BootSplash(QWidget):
    finished = Signal(bool)  # all checks OK

    def __init__(self, theme: Theme):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Window)
        self.setObjectName("BootSplash")
        self.setFixedSize(900, 520)
        self.setFocusPolicy(Qt.StrongFocus)
        self._theme = theme
        self._c = {k: theme.color(k) for k in ("bg", "text", "text_dim", "accent", "accent2", "ok", "error")}
        self._grid = QColor(theme.value("splash.grid_color"))
        self._glow = QColor(theme.value("splash.glow_color"))
        logo = theme.path(theme.value("splash.logo"))
        self._logo = QSvgRenderer(str(logo)) if logo else None
        self._mono = QFont(theme.value("fonts.mono"), 10)
        self._title_font = QFont(theme.value("fonts.mono"), 26, QFont.Bold)
        self._title_font.setLetterSpacing(QFont.AbsoluteSpacing, 8)
        self._brand = theme.value("brand.splash_text")

        self._t = 0.0
        self._last = time.monotonic()
        self._lines: list[_Line] = []
        self._all_received = False
        self._closing_scheduled = False
        self._done = False
        self._runner: _Runner | None = None

        self.continue_button = QPushButton("Continue", self)
        self.continue_button.setObjectName("SplashContinueButton")
        self.continue_button.clicked.connect(lambda: self._finish(False))
        self.continue_button.adjustSize()
        self.continue_button.move(self.width() - self.continue_button.width() - 40, self.height() - 60)
        self.continue_button.hide()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)  # ~60 FPS
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self.move(screen.availableGeometry().center() - self.rect().center())

    # ------------------------------------------------------------ public

    def start(self, checks: Iterator[CheckResult]) -> None:
        runner = _Runner(checks)
        runner.result.connect(self._on_result)
        runner.finished.connect(self._on_all_received)
        self._runner = runner
        _RUNNING.add(runner)
        runner.start()

    def stop(self, timeout_ms: int = 2000) -> None:
        """Called on app exit so a still-running check thread does not abort QThread teardown."""
        self._timer.stop()
        if self._runner is not None and self._runner.isRunning():
            self._runner.wait(timeout_ms)

    def log_text(self) -> str:
        return "\n".join(line.text for line in self._lines)

    def advance(self, seconds: float) -> None:
        """Move the animation clock (the timer does this in real time)."""
        self._t += seconds
        self.update()

    # ------------------------------------------------------------ checks

    def _on_result(self, r: CheckResult) -> None:
        (log.info if r.ok else log.warning)("%s %s: %s", "OK" if r.ok else "FAIL", r.name, r.detail)
        start = max(self._t, self._lines[-1].end if self._lines else self._t)
        self._lines.append(_Line(r, start))

    def _on_all_received(self) -> None:
        self._all_received = True

    def _all_ok(self) -> bool:
        return all(line.result.ok for line in self._lines)

    def _finish(self, all_ok: bool) -> None:
        if self._done:
            return
        self._done = True
        self._timer.stop()
        self.hide()
        self.finished.emit(all_ok)

    # ------------------------------------------------------------ events

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self._finish(self._all_ok())
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        self._finish(self._all_ok())

    def _tick(self) -> None:
        now = time.monotonic()
        self._t += min(now - self._last, 0.1)
        self._last = now
        typed = all(self._t >= line.end for line in self._lines)
        if self._all_received and typed and not self._closing_scheduled and not self._done:
            self._closing_scheduled = True
            if self._all_ok():
                QTimer.singleShot(int(self._theme.value("splash.duration_ms")), lambda: self._finish(True))
            else:
                self.continue_button.show()
        self.update()

    # ------------------------------------------------------------ drawing

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h, t = self.width(), self.height(), self._t
        p.fillRect(self.rect(), self._c["bg"])
        self._draw_grid(p, w, h, t)
        self._draw_scan(p, w, h, t)
        center = QPointF(w / 2, h * 0.32)
        self._draw_rings(p, center, t)
        if self._logo is not None:
            self._logo.render(p, QRectF(center.x() - 38, center.y() - 38, 76, 76))
        self._draw_title(p, w, center.y() + 140, t)
        self._draw_log(p, h, t)
        p.end()

    def _draw_grid(self, p: QPainter, w: int, h: int, t: float) -> None:
        horizon = h * 0.66
        grid = QColor(self._grid)
        grid.setAlpha(150)
        p.setPen(QPen(grid, 1))
        phase = (t * 0.35) % 1.0
        for i in range(14):
            z = (i + phase) / 14
            y = horizon + (h - horizon) * z ** 2.2
            p.drawLine(QPointF(0, y), QPointF(w, y))
        for k in range(-14, 15):
            p.drawLine(QPointF(w / 2 + k * 10, horizon), QPointF(w / 2 + k * 95, h))
        glow = QColor(self._glow)
        glow.setAlpha(110)
        p.setPen(QPen(glow, 2))
        p.drawLine(QPointF(0, horizon), QPointF(w, horizon))

    def _draw_scan(self, p: QPainter, w: int, h: int, t: float) -> None:
        y = (t % 3.2) / 3.2 * h
        band = QLinearGradient(0, y - 50, 0, y)
        clear, glow = QColor(self._glow), QColor(self._glow)
        clear.setAlpha(0)
        glow.setAlpha(55)
        band.setColorAt(0, clear)
        band.setColorAt(1, glow)
        p.fillRect(QRectF(0, y - 50, w, 50), band)
        glow.setAlpha(170)
        p.setPen(QPen(glow, 1.5))
        p.drawLine(QPointF(0, y), QPointF(w, y))

    def _draw_rings(self, p: QPainter, c: QPointF, t: float) -> None:
        accent = QColor(self._c["accent2"])
        accent.setAlpha(200)
        dim = QColor(self._glow)
        dim.setAlpha(120)
        for radius, speed, segments, width, color in ((62, 45, 3, 4, self._glow), (84, -28, 5, 2, accent),
                                                     (106, 16, 9, 1.5, dim)):
            p.setPen(QPen(color, width, Qt.SolidLine, Qt.FlatCap))
            rect = QRectF(c.x() - radius, c.y() - radius, radius * 2, radius * 2)
            step = 360 / segments
            for s in range(segments):
                p.drawArc(rect, int((t * speed + s * step) * 16), int(step * 0.68 * 16))

    def _draw_title(self, p: QPainter, w: int, y: float, t: float) -> None:
        p.setFont(self._title_font)
        flicker = 0.75 + 0.25 * math.sin(t * 7.3) * (0.4 if random.random() > 0.04 else 1.6)
        rect = QRectF(0, y - 30, w, 60)
        glow = QColor(self._glow)
        glow.setAlpha(int(max(0, min(255, 70 * flicker))))
        p.setPen(glow)
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
            p.drawText(rect.translated(dx, dy), Qt.AlignCenter, self._brand)
        text = QColor(self._c["text"])
        text.setAlpha(int(max(120, min(255, 255 * flicker))))
        p.setPen(text)
        p.drawText(rect, Qt.AlignCenter, self._brand)

    def _draw_log(self, p: QPainter, h: int, t: float) -> None:
        p.setFont(self._mono)
        fm = QFontMetrics(self._mono)
        x0, line_h = 48, fm.height() + 4
        y = h - 40 - line_h * max(len(self._lines) - 1, 0)
        if self._lines:  # dark plate so the log stays readable over the grid
            plate_w = self.width() - x0 - 36
            plate = QColor(self._c["bg"])
            plate.setAlpha(200)
            p.fillRect(QRectF(x0 - 12, y - fm.ascent() - 8, plate_w, line_h * len(self._lines) + 12), plate)
        max_x = self.width() - 48
        for line in self._lines:
            if t < line.start:
                break
            shown = int((t - line.start) * _CHARS_PER_SEC)
            x = x0
            for part, color in ((line.head, self._c["text"]),
                                (line.tag, self._c["ok"] if line.result.ok else self._c["error"]),
                                (line.detail, self._c["text_dim"])):
                piece = part[:max(0, shown)]
                shown -= len(part)
                if piece:
                    avail = int(max_x - x)
                    if avail <= 0:
                        break
                    clipped = fm.elidedText(piece, Qt.ElideRight, avail)
                    p.setPen(color)
                    p.drawText(QPointF(x, y), clipped)
                    x += fm.horizontalAdvance(clipped)
            y += line_h
