"""Main window in three columns: sidebar | chat feed (or Activity, Search) | up to two thread panes side by side."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QInputDialog, QLabel, QMainWindow, QSplitter, QStackedWidget,
                               QWidget)

from agent_panel.paths import THEMES_DIR
from agent_panel.store import Store
from agent_panel.workspace import Workspace

from .activity_view import ActivityView
from .brief_editor import BriefEditor
from .chat_feed_view import ChatFeedView
from .dialogs import NewChatDialog, NewProjectDialog, SettingsDialog, confirm_delete
from .import_dialog import ImportDialog
from .search_view import SearchView
from .sidebar import Sidebar
from .tasks_panel import TasksPanel
from .theme import Theme, apply_theme, load_theme
from .thread_pane import ThreadPane

MAX_PANES = 2


class MainWindow(QMainWindow):
    translation_engines_changed = Signal()  # Settings → Translation: app.py rebuilds the translator

    def __init__(self, store: Store, theme: Theme, workspace: Workspace, themes_dir=THEMES_DIR):
        super().__init__()
        self.setWindowTitle(theme.value("brand.title"))
        self.store = store
        self.theme = theme
        self.workspace = workspace
        self._themes_dir = themes_dir
        self._feed_views: dict[int, ChatFeedView] = {}  # chat_id -> its feed
        self._panes: list[ThreadPane] = []  # oldest first
        self._split_next = False
        self._dialogs: dict[tuple[str, int], QWidget] = {}  # ('brief:project' | 'brief:chat' | 'tasks', id)

        self.sidebar = Sidebar(theme)
        self.center = QStackedWidget()
        self.center.setObjectName("CenterStack")
        self.empty_hint = QLabel("Select a chat or add a project.")
        self.empty_hint.setObjectName("EmptyHint")
        self.center.addWidget(self.empty_hint)
        self.activity_view = ActivityView(store, workspace, theme)
        self.activity_view.thread_requested.connect(self.open_thread)
        self.center.addWidget(self.activity_view)
        self.search_view = SearchView(store, theme)
        self.search_view.thread_requested.connect(self.open_thread)
        self.search_view.project_requested.connect(self.sidebar.select_project)
        self.search_view.chat_requested.connect(self.sidebar.select_chat)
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
        new_project = QAction("New project", self)
        new_project.triggered.connect(self.new_project)
        settings = QAction("Settings", self)
        settings.triggered.connect(self.open_settings)
        import_sessions = QAction("Import sessions…", self)
        import_sessions.triggered.connect(lambda: self.open_import(None))
        file_menu.addAction(new_project)
        file_menu.addAction(import_sessions)
        file_menu.addAction(settings)
        QShortcut(QKeySequence("Ctrl+Shift+R"), self, activated=self.reload_theme)

        self.sidebar.add_project_requested.connect(self.new_project)
        self.sidebar.add_chat_requested.connect(self.new_chat)
        self.sidebar.chat_selected.connect(self.show_chat)
        self.sidebar.activity_selected.connect(lambda: self._show_center(self.activity_view))
        workspace.activity_changed.connect(self._update_activity_count)
        self.sidebar.search_submitted.connect(self.search)
        self.sidebar.project_action.connect(self.project_action)
        self.sidebar.chat_action.connect(self.chat_action)
        workspace.thread_opened.connect(self.open_thread)
        workspace.thread_status.connect(self.sidebar.set_thread_status)
        workspace.import_finished.connect(self._on_imported)
        workspace.chat_added.connect(lambda _id: self.sidebar.reload(self.store))
        self.sidebar.reload(store)
        if self.sidebar.current_chat() is not None:  # the last chat of the previous session
            self.show_chat(self.sidebar.current_chat())
        self.show_warnings(theme.warnings)

    # ------------------------------------------------------------ projects and chats

    def _show_center(self, widget: QWidget) -> None:
        prev = self.center.currentWidget()
        if isinstance(prev, ChatFeedView) and prev is not widget:
            prev.set_active(False)
        self.center.setCurrentWidget(widget)
        if isinstance(widget, ChatFeedView):
            widget.set_active(True)

    def search(self, query: str) -> None:
        self.search_view.run(query)
        self._show_center(self.search_view)

    def _update_activity_count(self) -> None:
        self.sidebar.set_activity_count(self.activity_view.count())

    def show_chat(self, chat_id: int) -> None:
        if chat_id not in self._feed_views:
            view = ChatFeedView(chat_id, self.store, self.workspace, self.theme)
            view.thread_requested.connect(self.open_thread)
            view.brief_requested.connect(self.open_brief)
            view.tasks_requested.connect(self.open_tasks)
            view.hint.connect(lambda text: self.show_warnings([text]))
            self._feed_views[chat_id] = view
            self.center.addWidget(view)
        self._show_center(self._feed_views[chat_id])

    def feed_view(self, chat_id: int) -> ChatFeedView | None:
        return self._feed_views.get(chat_id)

    def open_brief(self, owner: str, owner_id: int) -> None:
        self._open_dialog((f"brief:{owner}", owner_id),
                          lambda: BriefEditor(owner, owner_id, self.store, self.workspace, self.theme, self))

    def open_tasks(self, chat_id: int) -> None:
        def make():
            panel = TasksPanel(chat_id, self.store, self.workspace, self.theme, self)
            panel.thread_requested.connect(self.open_thread)
            return panel
        self._open_dialog(("tasks", chat_id), make)

    def open_import(self, project_id: int | None) -> None:
        """File → Import sessions… (all folders) or the project menu (that project's folder only)."""
        self._open_dialog(("import", project_id or 0),
                          lambda: ImportDialog(self.store, self.workspace, self.theme, project_id, self))

    def _on_imported(self, imported: int, _problems: list) -> None:
        self.sidebar.reload(self.store)
        self.workspace.activity_changed.emit()
        first = next((t for t in self.workspace.last_imported if self.store.thread_exists(t)), None)
        if imported and first is not None:
            self.open_thread(first)

    def _open_dialog(self, key: tuple[str, int], make) -> None:
        dialog = self._dialogs.get(key)
        if dialog is None or not dialog.isVisible():
            dialog = self._dialogs[key] = make()
            dialog.setAttribute(Qt.WA_DeleteOnClose)
            dialog.finished.connect(lambda _result: self._dialogs.pop(key, None))  # deleted after closing
            dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def new_project(self) -> None:
        dialog = NewProjectDialog(self.theme, self)
        if dialog.exec():
            _project, chat = self.workspace.add_project(*dialog.values())
            self.sidebar.reload(self.store)
            self.sidebar.select_chat(chat.id)

    def new_chat(self, project_id: int) -> None:
        dialog = NewChatDialog(self.theme, self)
        if dialog.exec():
            chat = self.workspace.add_chat(project_id, dialog.value())  # chat_added already reloads sidebar
            self.sidebar.select_chat(chat.id)

    # ------------------------------------------------------------ thread panes

    def pane_ids(self) -> list[int]:
        return [p.thread_id for p in self._panes]

    def pane(self, thread_id: int) -> ThreadPane | None:
        return next((p for p in self._panes if p.thread_id == thread_id), None)

    def open_thread(self, thread_id: int, split: bool = False) -> None:
        """Without split the newest pane is replaced; with split a second pane opens (a third replaces the oldest)."""
        if self.pane(thread_id) is None:
            split = split or self._split_next
            self._split_next = False
            if self._panes and (not split or len(self._panes) >= MAX_PANES):
                self._remove(self._panes[0] if split else self._panes[-1])
            pane = ThreadPane(self.workspace.controller(thread_id), self.store, self.workspace, self.theme)
            pane.split_requested.connect(self._arm_split)
            pane.close_requested.connect(self.close_pane)
            pane.thread_action.connect(self.thread_action)
            self._panes.append(pane)
            self.thread_area.addWidget(pane)
            self.thread_area.show()
        self._activate()

    def close_pane(self, thread_id: int) -> None:
        pane = self.pane(thread_id)
        if pane is not None:
            self._remove(pane)

    def _arm_split(self, _thread_id: int) -> None:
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

    # ------------------------------------------------------------ rename, archive, delete

    def ask_text(self, title: str, label: str, value: str) -> str | None:
        text, ok = QInputDialog.getText(self, title, label, text=value)
        return text.strip() if ok and text.strip() else None

    def project_action(self, project_id: int, action: str) -> None:
        project = self.store.project(project_id)
        if action == "import":
            self.open_import(project_id)
            return
        if action == "brief":
            self.open_brief("project", project_id)
            return
        if action == "rename":
            name = self.ask_text("Rename project", "Name:", project.name)
            if name:
                self.store.rename_project(project_id, name)
                self._refresh_feeds()
        elif action == "archive":
            self._put_away_project(project_id)
            self.store.set_project_archived(project_id, True)
        elif action == "unarchive":
            self.store.set_project_archived(project_id, False)
        elif action == "delete":
            if not confirm_delete(self, f"project {project.name}"):
                return
            self._put_away_project(project_id)
            self.workspace.delete_project(project_id)  # sessions close first, then the data goes
        self.sidebar.reload(self.store)
        self.workspace.activity_changed.emit()

    def _put_away_project(self, project_id: int) -> None:
        """Closes the project's panes, threads, feeds and dialogs (archive and delete)."""
        for chat in self.store.chats(project_id, include_archived=True):
            self._put_away_chat(chat.id)
        if ("brief:project", project_id) in self._dialogs:
            self._dialogs.pop(("brief:project", project_id)).close()

    def chat_action(self, chat_id: int, action: str) -> None:
        chat = self.store.chat(chat_id)
        if action == "brief":
            self.open_brief("chat", chat_id)
            return
        if action == "rename":
            title = self.ask_text("Rename chat", "Title:", chat.title)
            if title:
                self.store.rename_chat(chat_id, title)
                self._refresh_feeds()
        elif action == "archive":
            self._put_away_chat(chat_id)
            self.workspace.archive_chat(chat_id, True)  # sessions close first
        elif action == "unarchive":
            self.workspace.archive_chat(chat_id, False)
        elif action == "delete":
            if not confirm_delete(self, f"chat # {chat.title}"):
                return
            self._put_away_chat(chat_id)
            self.workspace.delete_chat(chat_id)  # sessions close first, then the data goes
        self.sidebar.reload(self.store)

    def _refresh_feeds(self) -> None:
        for view in self._feed_views.values():
            view.refresh()

    def _put_away_chat(self, chat_id: int) -> None:
        for thread in self.store.threads(chat_id, include_archived=True):
            self.close_pane(thread.id)
            self.workspace.close_thread(thread.id)
            self.sidebar.forget_thread(thread.id)
        for key in (("tasks", chat_id), ("brief:chat", chat_id)):
            if key in self._dialogs:
                self._dialogs.pop(key).close()
        view = self._feed_views.pop(chat_id, None)
        if view is not None:
            view.release()
            if self.center.currentWidget() is view:
                self.center.setCurrentWidget(self.empty_hint)
            self.center.removeWidget(view)
            view.deleteLater()

    def thread_action(self, thread_id: int, action: str) -> None:
        thread = self.store.thread(thread_id)
        if action == "rename":
            title = self.ask_text("Rename thread", "Title:", thread.title)
            if title:
                self.store.rename_thread(thread_id, title)
        elif action == "archive":
            self.close_pane(thread_id)
            self.workspace.close_thread(thread_id)
            self.sidebar.forget_thread(thread_id)
            self.store.set_thread_archived(thread_id, True)
        elif action == "delete":
            if not confirm_delete(self, f"thread #{thread_id} {thread.title}"):
                return
            self.close_pane(thread_id)
            self.sidebar.forget_thread(thread_id)
            self.workspace.delete_thread(thread_id)  # its session closes before the data goes
        self.workspace.activity_changed.emit()

    # ------------------------------------------------------------ notifications

    def attach_notifier(self, notifier) -> None:
        self.notifier = notifier
        self.workspace.notify.connect(notifier.show)
        notifier.open_requested.connect(self.reveal_thread)

    def is_thread_visible(self, thread_id: int) -> bool:
        return self.isActiveWindow() and self.pane(thread_id) is not None

    def reveal_thread(self, thread_id: int) -> None:
        if not self.store.thread_exists(thread_id):
            return
        self.open_thread(thread_id)
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    # ------------------------------------------------------------ settings and theme

    def open_settings(self) -> None:
        old = self.store.get_setting("theme", "default")
        dialog = SettingsDialog(self.store, self._themes_dir, self)
        dialog.translation_engines_changed.connect(self.translation_engines_changed)
        if dialog.exec() and self.store.get_setting("theme", old) != old:
            self.reload_theme()

    def reload_theme(self) -> None:
        self.theme = load_theme(self.store.get_setting("theme", "default"), self._themes_dir)
        app = QApplication.instance()
        apply_theme(app, self.theme)
        self.setWindowTitle(self.theme.value("brand.title"))
        logo = self.theme.path(self.theme.value("splash.logo"))
        if logo:
            icon = QIcon(str(logo))
            app.setWindowIcon(icon)
            if hasattr(self, "notifier") and self.notifier is not None:
                self.notifier.tray.setIcon(icon)
                self.notifier.tray.setToolTip(self.theme.value("brand.title"))
        self.workspace._theme = self.theme
        self.sidebar.set_theme(self.theme)
        self.activity_view._theme = self.theme
        self.activity_view.refresh()
        self.search_view._theme = self.theme
        for view in self._feed_views.values():
            view._theme = self.theme
            view.bookmarks._theme = self.theme
            view.bookmarks.reload()
            view.refresh()
        self.show_warnings(self.theme.warnings or ["Theme reloaded."])

    def show_warnings(self, warnings: list[str]) -> None:
        if warnings:
            self.statusBar().showMessage(" · ".join(warnings), 15000)
