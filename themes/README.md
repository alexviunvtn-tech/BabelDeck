# Themes

A theme is a folder `themes/<name>/`. To make your own, copy `default/`, rename the folder, edit, and pick it in **Settings**. Press **Ctrl+Shift+R** in the main window to reload the theme without restarting.

Anything your theme lacks (a key, an icon, a font) is taken from `default`. A broken `theme.json` or `style.qss` does not stop the panel: it falls back to `default` and shows a warning.

## Files

| File | What it is |
|---|---|
| `theme.json` | colors, fonts, sizes, splash settings (keys below) |
| `style.qss` | Qt stylesheet (like CSS). `{{colors.accent}}` is replaced with the value from `theme.json`; `{{file:icons/x.svg}}` with the full path of that theme file (for `url(...)`) |
| `icons/<name>.svg` | icons by name |
| `fonts/*.ttf`, `fonts/*.otf` | fonts, registered on start; use their family names in `fonts.*` |
| `splash/logo.svg` | logo in the boot splash and the tray icon of notifications (path set by `splash.logo`) |

## theme.json keys

| Key | Meaning |
|---|---|
| `colors.bg` | window background |
| `colors.panel`, `colors.panel_alt`, `colors.button`, `colors.hover` | side panel, raised elements, buttons, hover background |
| `colors.text`, `colors.text_dim`, `colors.text_disabled` | main, secondary and disabled text |
| `colors.accent`, `colors.accent2` | highlights, selection |
| `colors.ok`, `colors.warn`, `colors.error` | statuses, allow / notice / error |
| `colors.border`, `colors.border_strong` | lines and frames; check box frames and hovered fields |
| `colors.user_bubble`, `colors.agent_bubble` | message backgrounds |
| `fonts.ui`, `fonts.mono`, `fonts.size` | UI font family, monospace family, size in pt |
| `radius`, `spacing` | corner radius and gaps, px |
| `splash.enabled`, `splash.duration_ms` | boot splash on/off by default, how long it stays after the checks |
| `splash.grid_color`, `splash.glow_color` | splash grid and glow colors |
| `splash.logo` | path of the splash logo inside the theme |
| `brand.title` | window title (default `BabelDeck`) |
| `brand.splash_text` | big word on the boot splash (default `BABELDECK`) |

## Icons

`send, stop, preview, claude, agy, project, chat, add, add_chat, settings, allow, deny, original, warning, thread, task, activity, search, bookmark, brief, archive, delete, split, done, return, note, attach, image, file`

Tree arrows: `branch_closed`, `branch_open` (used by `style.qss` through `{{file:icons/branch_*.svg}}`; `branch_open` is also the down arrow of combo and spin boxes). `arrow_up`: up arrow of spin boxes. `check`, `check_partial`: the tick and the dash inside a ticked or partly ticked check box.

(`channel` is no longer used.)

## objectName list (for `#Name` selectors in style.qss)

| objectName | Element |
|---|---|
| `Sidebar` | left panel: search, Activity, projects |
| `SearchBox` | search field at the top of the sidebar (Ctrl+K) |
| `ActivityItem`, `ActivityCount` | Activity row and its counter |
| `ProjectsHeader` | "PROJECTS" title |
| `ProjectTree` | the tree of projects and their chats |
| `ProjectItem`, `ProjectName` | project row and its name; property `archived` = `true` / `false` |
| `AddChatButton` | `+` on a project row (always shown): New chat |
| `ChatItem`, `ChatName` | chat row under a project and its `# title`; property `archived` |
| `AddProjectButton` | **Add** under the tree: New project |
| `ShowArchivedToggle` | "Show archived" switch |
| `EmptyHint` | hint shown when no chat is open |
| `CenterStack` | middle column: chat feed, Activity or Search |
| `ThreadArea` | right column with up to two thread panes |
| `ThreadPane`, `ThreadHeader` | an open thread and its header |
| `ThreadTitle` | `#id title` in the thread header |
| `ThreadStatus` | task status in the thread header; property `status` like `ThreadPreview` |
| `DoneButton`, `ReturnButton`, `SplitButton`, `ClosePaneButton` | thread header buttons |
| `ThreadMenuButton` | `…` menu of a thread: Continue in new thread, Open in terminal, Move to chat, Rename, Archive, Delete |
| `InTerminalBadge` | "In terminal" badge in the thread header |
| `BackgroundCounter`, `BackgroundList`, `BackgroundStopButton` | background tasks counter in the thread header, its popup list, and Stop buttons |
| `ModelCombo`, `EffortCombo` | Model and Effort lists in the thread header and in New thread |
| `StatusBadge` | badge; property `status` = `idle` / `working` / `needs_permission` / `new` |
| `NewProjectDialog`, `NewChatDialog`, `NewThreadDialog`, `SettingsDialog` | dialogs |
| `DefaultClaudeModel`, `DefaultClaudeEffort`, `DefaultAgyModel`, `DefaultAgyEffort` | Settings → Agents: model and effort for new threads |
| `RefreshAgyModels` | Settings → Agents: "Refresh Antigravity models" |
| `EngineRuEn`, `EngineEnRu`, `HandoffAfter` | Settings: translation engine selectors and handoff threshold |
| `ChatFeedView` | the open chat: header, feed, composer |
| `ChatHeader`, `ChatTitle`, `ChatPath` | chat header, its `Project / # Chat`, the project folder in small print |
| `ChatBriefButton`, `ProjectBriefButton`, `TasksButton`, `NewThreadButton` | header buttons |
| `ChatFeed` | the chat feed's inner area |
| `FeedOrder`, `FeedNote`, `FeedSummary`, `FeedStatus` | feed items: order to an agent, note, agent's result, task status change |
| `FeedText` | text of a feed item |
| `ThreadPreview` | thread button under an order; property `status` = `todo` / `working` / `needs_review` / `done` |
| `OpenThreadButton` | "Open thread #N" under a result |
| `BriefEditor` | Project brief or Chat brief dialog |
| `BriefText`, `BriefPreview` | brief text (Russian Markdown) and its preview |
| `BriefStatus` | translation state; property `state` = `empty` / `translating` / `translated` / `failed` |
| `TasksPanel` | Tasks dialog of a chat |
| `TasksTable`, `TaskFilter`, `TaskScope` | task table, its status filter, `This chat` / `Whole project` |
| `TasksHint` | hint under the table (e.g. `Thread #999 not found` in a Return comment) |
| `BookmarksBar` | the project's bookmarks under the chat header |
| `BookmarkButton`, `AddBookmarkButton` | a bookmark, the `+` button |
| `BookmarkDialog` | Add bookmark dialog |
| `ActivityView`, `ActivityTitle` | Activity page and its title |
| `ActivityGroup` | "Needs permission" / "Needs review" headings |
| `ActivityRow` | one item; property `kind` = `permission` / `review` |
| `ActivityEmpty` | "Nothing needs you right now." |
| `SearchView`, `SearchTitle` | Search page and its title |
| `SearchResult` | one result (click opens the thread or the project's first chat) |
| `SearchPlace`, `SearchSnippet` | where it was found, the text with the match in bold |
| `SearchEmpty` | "No results for …" |
| `ThreadView`, `ThreadFeed`, `ChatPage` | a thread's message feed, its inner area, and thread page container |
| `HandoffBanner`, `HandoffContinueButton`, `HandoffNotNowButton` | long-thread continuation hint banner and its buttons |
| `TerminalBanner`, `ResumeHereButton` | banner shown while the session is open in a terminal |
| `MessageText`, `OriginalText` | message text and the folded English original |
| `UserBubble`, `AgentBubble` | messages |
| `ToolLine`, `NoticeLine`, `ErrorLine` | tool call line, notice, error |
| `ImportedLabel` | "imported" mark above old history in a thread |
| `TranslateButton` | Translate on an imported message |
| `ImportDialog`, `ImportTree` | Import sessions dialog, its folder → session tree |
| `ImportRescan`, `ImportButton` | Rescan and Import buttons |
| `ImportCollapseAll` | Collapse all / Expand all: fold the sessions of every folder |
| `ImportProjectName` | name of a new project, in a folder row |
| `ImportChatCombo`, `ImportIntoChat` | Chat list of one session, Into chat list for all checked |
| `ImportMayBeOpen`, `ImportAlready` | "may be open now", "already in BabelDeck" marks |
| `ImportWarning`, `ImportStatus`, `ImportProgress` | open-session warning, scan/import status, progress bar |
| `MoveThreadDialog`, `MoveChatCombo`, `MoveNewChatEdit` | Move to chat… dialog, its chat list, the new chat name |
| `TokenLabel` | under a reply: tokens, model, effort (`1.2k tokens · opus · high`) |
| `ShowOriginalButton` | shows the English original |
| `Composer`, `SendAsIsButton`, `BackToRussianButton` | input area, send without translation, return from English preview to Russian |
| `TranslationFailureBar` | "Translation lost protected text" bar in the composer |
| `ComposerHint` | hint that blocks sending (unknown `@agent`, missing `#N` thread) or a file that can't be attached |
| `AttachmentBar` | files waiting above the input field |
| `AttachmentChip` | one attached file (above the input, under a message or feed item); property `kind` = `image` / `file` |
| `AttachmentThumb`, `AttachmentName` | its thumbnail or file icon, its name |
| `RemoveAttachmentButton` | `×` on a chip above the input |
| `PermissionCard`, `AllowOnceButton`, `AllowChatButton`, `DenyButton` | permission request |
| `PermissionTitle`, `PermissionResult` | card title, the decision shown after answering |
| `BootSplash`, `SplashContinueButton` | boot splash |
