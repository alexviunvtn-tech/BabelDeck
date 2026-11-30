"""Main window in three columns: sidebar | channel (or Activity, Search) | up to two thread panes side by side."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QSplitter, QStackedWidget, QWidget

from agent_panel.paths import THEMES_DIR
from agent_panel.store import Store
from agent_panel.workspace import Workspace

from .activity_view import ActivityView
from .brief_editor import BriefEditor
from .channel_view import ChannelView
from .dialogs import NewChannelDialog, SettingsDialog
from .search_view import SearchView
from .sidebar import Sidebar
from .tasks_panel import TasksPanel
from .theme import Theme, apply_theme, load_theme
from .thread_pane import ThreadPane

MAX_PANES = 2


class MainWindow(QMainWindow):
    def __init__(self, store: Store, theme: Theme, workspace: Workspace, themes_dir=THEMES_DIR):
        super().__init__()
        self.setWindowTitle(theme.value("brand.title"))
        self.store = store
        self.theme = theme
        self.workspace = workspace
        self._themes_dir = themes_dir
        self._channel_views: dict[int, ChannelView] = {}
        self._panes: list[ThreadPane] = []  # oldest first
        self._split_next = False
        self._dialogs: dict[tuple[str, int], QWidget] = {}  # (kind, channel_id) -> open non-modal dialog

        self.sidebar = Sidebar(theme)
        self.center = QStackedWidget()
        self.center.setObjectName("CenterStack")
        self.empty_hint = QLabel("Select a channel or create one.")
        self.empty_hint.setObjectName("EmptyHint")
        self.center.addWidget(self.empty_hint)
        self.activity_view = ActivityView(store, workspace, theme)
        self.activity_view.thread_requested.connect(self.open_thread)
        self.center.addWidget(self.activity_view)
        self.search_view = SearchView(store, theme)
        self.search_view.thread_requested.connect(self.open_thread)
        self.search_view.channel_requested.connect(self.sidebar.select_channel)
        self.center.addWidget(self.search_view)
        self.thread_area = QSplitter()
        self.thread_area.setObjectName("ThreadArea")
        self.thread_area.hide()
        splitter = QSplitter()
        splitter.addWidget(self.sidebar)
        splitter.addWidget(self.center)
        splitter.addWidget(self.thread_area)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 1)
        splitter.setSizes([240, 560, 600])
        self.setCentralWidget(splitter)
        self.resize(1400, 820)

        file_menu = self.menuBar().addMenu("File")
        new_channel = QAction("New channel", self)
        new_channel.triggered.connect(self.new_channel)
        settings = QAction("Settings", self)
        settings.triggered.connect(self.open_settings)
        file_menu.addAction(new_channel)
        file_menu.addAction(settings)
        QShortcut(QKeySequence("Ctrl+Shift+R"), self, activated=self.reload_theme)

        self.sidebar.new_channel_requested.connect(self.new_channel)
        self.sidebar.channel_selected.connect(self.show_channel)
        self.sidebar.activity_selected.connect(lambda: self.center.setCurrentWidget(self.activity_view))
        workspace.activity_changed.connect(self._update_activity_count)
        self.sidebar.search_submitted.connect(self.search)
        workspace.thread_opened.connect(self.open_thread)
        workspace.thread_status.connect(self.sidebar.set_thread_status)
        self.sidebar.reload(store)
        self.show_warnings(theme.warnings)

    # ------------------------------------------------------------ channels

    def search(self, query: str) -> None:
        self.search_view.run(query)
        self.center.setCurrentWidget(self.search_view)

    def _update_activity_count(self) -> None:
        self.sidebar.set_activity_count(self.activity_view.count())

    def show_channel(self, channel_id: int) -> None:
        if channel_id not in self._channel_views:
            view = ChannelView(channel_id, self.store, self.workspace, self.theme)
            view.thread_requested.connect(self.open_thread)
            view.brief_requested.connect(self.open_brief)
            view.tasks_requested.connect(self.open_tasks)
            view.hint.connect(lambda text: self.show_warnings([text]))
            self._channel_views[channel_id] = view
            self.center.addWidget(view)
        self.center.setCurrentWidget(self._channel_views[channel_id])

    def channel_view(self, channel_id: int) -> ChannelView | None:
        return self._channel_views.get(channel_id)

    def open_brief(self, channel_id: int) -> None:
        self._open_dialog(("brief", channel_id),
                          lambda: BriefEditor(channel_id, self.store, self.workspace, self.theme, self))

    def open_tasks(self, channel_id: int) -> None:
        def make():
            panel = TasksPanel(channel_id, self.store, self.workspace, self.theme, self)
            panel.thread_requested.connect(self.open_thread)
            return panel
        self._open_dialog(("tasks", channel_id), make)

    def _open_dialog(self, key: tuple[str, int], make) -> None:
        dialog = self._dialogs.get(key)
        if dialog is None or not dialog.isVisible():
            dialog = self._dialogs[key] = make()
            dialog.setAttribute(Qt.WA_DeleteOnClose)
            dialog.finished.connect(lambda _result: self._dialogs.pop(key, None))  # deleted after closing
            dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def new_channel(self) -> None:
        dialog = NewChannelDialog(self.theme, self)
        if dialog.exec():
            channel = self.store.add_channel(*dialog.values())
            self.sidebar.reload(self.store)
            self.sidebar.select_channel(channel.id)

    # ------------------------------------------------------------ thread panes

    def pane_ids(self) -> list[int]:
        return [p.chat_id for p in self._panes]

    def pane(self, chat_id: int) -> ThreadPane | None:
        return next((p for p in self._panes if p.chat_id == chat_id), None)

    def open_thread(self, chat_id: int, split: bool = False) -> None:
        """Without split the newest pane is replaced; with split a second pane opens (a third replaces the oldest)."""
        if self.pane(chat_id) is None:
            split = split or self._split_next
            self._split_next = False
            if self._panes and (not split or len(self._panes) >= MAX_PANES):
                self._remove(self._panes[0] if split else self._panes[-1])
            pane = ThreadPane(self.workspace.controller(chat_id), self.store, self.workspace, self.theme)
            pane.split_requested.connect(self._arm_split)
            pane.close_requested.connect(self.close_pane)
            self._panes.append(pane)
            self.thread_area.addWidget(pane)
            self.thread_area.show()
        self._activate()

    def close_pane(self, chat_id: int) -> None:
        pane = self.pane(chat_id)
        if pane is not None:
            self._remove(pane)

    def _arm_split(self, _chat_id: int) -> None:
        self._split_next = True

    def _remove(self, pane: ThreadPane) -> None:
        self._panes.remove(pane)
        pane.controller.set_active(False)
        pane.release()
        pane.hide()
        pane.setParent(None)
        pane.deleteLater()
        self.thread_area.setVisible(bool(self._panes))

    def _activate(self) -> None:
        for pane in self._panes:
            pane.controller.set_active(True)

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
