"""Main window: sidebar on the left, the open thread on the right."""
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QSplitter, QStackedWidget, QWidget

from agent_panel.paths import THEMES_DIR
from agent_panel.store import Store

from .dialogs import NewChannelDialog, SettingsDialog
from .sidebar import Sidebar
from .theme import Theme, apply_theme, load_theme


class MainWindow(QMainWindow):
    def __init__(self, store: Store, theme: Theme, themes_dir=THEMES_DIR):
        super().__init__()
        self.setWindowTitle("Agent Panel")
        self.store = store
        self.theme = theme
        self._themes_dir = themes_dir
        self._chat_widgets: dict[int, QWidget] = {}

        self.sidebar = Sidebar(theme)
        self.stack = QStackedWidget()
        empty = QLabel("Select a chat or create a channel.")
        empty.setObjectName("EmptyHint")
        self.stack.addWidget(empty)
        splitter = QSplitter()
        splitter.addWidget(self.sidebar)
        splitter.addWidget(self.stack)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([260, 840])
        self.setCentralWidget(splitter)
        self.resize(1100, 720)

        file_menu = self.menuBar().addMenu("File")
        new_channel = QAction("New channel", self)
        new_channel.triggered.connect(self.new_channel)
        settings = QAction("Settings", self)
        settings.triggered.connect(self.open_settings)
        file_menu.addAction(new_channel)
        file_menu.addAction(settings)
        QShortcut(QKeySequence("Ctrl+Shift+R"), self, activated=self.reload_theme)

        self.sidebar.new_channel_requested.connect(self.new_channel)
        self.sidebar.reload(store)
        self.show_warnings(theme.warnings)

    # ------------------------------------------------------------ chats

    def set_chat_widget(self, chat_id: int, widget: QWidget) -> None:
        self._chat_widgets[chat_id] = widget
        self.stack.addWidget(widget)

    def show_chat(self, chat_id: int) -> None:
        if chat_id in self._chat_widgets:
            self.stack.setCurrentWidget(self._chat_widgets[chat_id])

    def new_channel(self) -> None:
        dialog = NewChannelDialog(self.theme, self)
        if dialog.exec():
            channel = self.store.add_channel(*dialog.values())
            self.sidebar.reload(self.store)
            self.sidebar.select_channel(channel.id)

    # ------------------------------------------------------------ settings and theme

    def open_settings(self) -> None:
        old = self.store.get_setting("theme", "default")
        if SettingsDialog(self.store, self._themes_dir, self).exec() and self.store.get_setting("theme", old) != old:
            self.reload_theme()

    def reload_theme(self) -> None:
        self.theme = load_theme(self.store.get_setting("theme", "default"), self._themes_dir)
        apply_theme(QApplication.instance(), self.theme)
        self.show_warnings(self.theme.warnings or ["Theme reloaded."])

    def show_warnings(self, warnings: list[str]) -> None:
        if warnings:
            self.statusBar().showMessage(" · ".join(warnings), 15000)
