"""Windows notifications (tray balloons) when a thread needs Master: a permission, a review, a failure."""
from typing import Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QSystemTrayIcon

from agent_panel.store import Store

from .theme import Theme


class Notifier(QObject):
    open_requested = Signal(int)  # thread_id of the last shown notification, when Master clicks it

    def __init__(self, theme: Theme, store: Store, is_visible: Callable[[int], bool]):
        """is_visible(thread_id): Master sees that thread right now (its pane is open and the window is active)."""
        super().__init__()
        self._store, self._is_visible = store, is_visible
        self._last: int | None = None
        logo = theme.path(theme.value("splash.logo"))
        self.tray = QSystemTrayIcon(QIcon(str(logo)) if logo else QIcon(), self)
        self.tray.setToolTip(theme.value("brand.title"))
        self.tray.messageClicked.connect(self._clicked)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def show(self, title: str, body: str, thread_id: int) -> None:
        if self._store.get_setting("notifications", "1") == "0":
            return
        if not QSystemTrayIcon.isSystemTrayAvailable() or self._is_visible(thread_id):
            return
        self._last = thread_id
        self.tray.showMessage(title, body, QSystemTrayIcon.Information, 8000)

    def close(self) -> None:
        """Hide the tray icon before exit so Windows does not leave a ghost icon in the notification area."""
        self.tray.hide()

    def _clicked(self) -> None:
        if self._last is not None:
            self.open_requested.emit(self._last)
