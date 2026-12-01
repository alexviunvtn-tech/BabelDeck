# Themes

A theme is a folder `themes/<name>/`. To make your own, copy `default/`, rename the folder, edit, and pick it in **Settings**. Press **Ctrl+Shift+R** in the main window to reload the theme without restarting.

Anything your theme lacks (a key, an icon, a font) is taken from `default`. A broken `theme.json` or `style.qss` does not stop the panel: it falls back to `default` and shows a warning.

## Files

| File | What it is |
|---|---|
| `theme.json` | colors, fonts, sizes, splash settings (keys below) |
| `style.qss` | Qt stylesheet (like CSS). `{{colors.accent}}` is replaced with the value from `theme.json` |
| `icons/<name>.svg` | icons by name |
| `fonts/*.ttf`, `fonts/*.otf` | fonts, registered on start; use their family names in `fonts.*` |
| `splash/logo.svg` | logo in the boot splash and the tray icon of notifications (path set by `splash.logo`) |

## theme.json keys

| Key | Meaning |
|---|---|
| `colors.bg` | window background |
| `colors.panel`, `colors.panel_alt` | side panel, raised elements |
| `colors.text`, `colors.text_dim` | main and secondary text |
| `colors.accent`, `colors.accent2` | highlights, selection |
| `colors.ok`, `colors.warn`, `colors.error` | statuses, allow / notice / error |
| `colors.border` | lines and frames |
| `colors.user_bubble`, `colors.agent_bubble` | message backgrounds |
| `fonts.ui`, `fonts.mono`, `fonts.size` | UI font family, monospace family, size in pt |
| `radius`, `spacing` | corner radius and gaps, px |
| `splash.enabled`, `splash.duration_ms` | boot splash on/off by default, how long it stays after the checks |
| `splash.grid_color`, `splash.glow_color` | splash grid and glow colors |
| `splash.logo` | path of the splash logo inside the theme |
| `brand.title` | window title (default `BabelDeck`) |
| `brand.splash_text` | big word on the boot splash (default `BABELDECK`) |

## Icons

`send, stop, preview, claude, agy, channel, chat, add, settings, allow, deny, original, warning, thread, task, activity, search, bookmark, brief, archive, delete, split, done, return, note`

## objectName list (for `#Name` selectors in style.qss)

| objectName | Element |
|---|---|
| `Sidebar` | left panel: search, Activity, channels |
| `SearchBox` | search field at the top of the sidebar (Ctrl+K) |
| `ActivityItem`, `ActivityCount` | Activity row and its counter |
| `ChannelListTitle` | "CHANNELS" title |
| `ChannelItem` | channel row; property `archived` = `true` / `false` |
| `ChannelName` | channel name in that row |
| `ShowArchivedToggle` | "Show archived" switch |
| `EmptyHint` | hint shown when no channel is open |
| `CenterStack` | middle column: channel, Activity or Search |
| `ThreadArea` | right column with up to two thread panes |
| `ThreadPane`, `ThreadHeader` | an open thread and its header |
| `ThreadTitle` | `#id title` in the thread header |
| `ThreadStatus` | task status in the thread header; property `status` like `ThreadPreview` |
| `DoneButton`, `ReturnButton`, `SplitButton`, `ClosePaneButton` | thread header buttons |
| `ThreadMenuButton` | `…` menu of a thread: Rename, Archive, Delete |
| `ModelCombo`, `EffortCombo` | Model and Effort lists in the thread header and in New thread |
| `StatusBadge` | badge; property `status` = `idle` / `working` / `needs_permission` / `new` |
| `NewChannelDialog`, `NewThreadDialog`, `SettingsDialog` | dialogs |
| `DefaultClaudeModel`, `DefaultClaudeEffort`, `DefaultAgyModel`, `DefaultAgyEffort` | Settings → Agents: model and effort for new threads |
| `RefreshAgyModels` | Settings → Agents: "Refresh Antigravity models" |
| `ChannelView` | the open channel: header, feed, composer |
| `ChannelHeader`, `ChannelTitle` | channel header and its `# name` (tooltip: project folder) |
| `BriefButton`, `TasksButton`, `NewThreadButton` | header buttons |
| `ChannelFeed` | the channel feed's inner area |
| `FeedOrder`, `FeedNote`, `FeedSummary`, `FeedStatus` | feed items: order to an agent, note, agent's result, task status change |
| `FeedText` | text of a feed item |
| `ThreadPreview` | thread button under an order; property `status` = `todo` / `working` / `needs_review` / `done` |
| `OpenThreadButton` | "Open thread #N" under a result |
| `BriefEditor` | Brief dialog |
| `BriefText`, `BriefPreview` | brief text (Russian Markdown) and its preview |
| `BriefStatus` | translation state; property `state` = `empty` / `translating` / `translated` / `failed` |
| `TasksPanel` | Tasks dialog of a channel |
| `TasksTable`, `TaskFilter` | task table and its status filter |
| `TasksHint` | hint under the table (e.g. `Thread #999 not found` in a Return comment) |
| `BookmarksBar` | bookmarks under the channel header |
| `BookmarkButton`, `AddBookmarkButton` | a bookmark, the `+` button |
| `BookmarkDialog` | Add bookmark dialog |
| `ActivityView`, `ActivityTitle` | Activity page and its title |
| `ActivityGroup` | "Needs permission" / "Needs review" headings |
| `ActivityRow` | one item; property `kind` = `permission` / `review` |
| `ActivityEmpty` | "Nothing needs you right now." |
| `SearchView`, `SearchTitle` | Search page and its title |
| `SearchResult` | one result (click opens the thread or channel) |
| `SearchPlace`, `SearchSnippet` | where it was found, the text with the match in bold |
| `SearchEmpty` | "No results for …" |
| `ChatView`, `ChatFeed` | message feed and its inner area |
| `MessageText`, `OriginalText` | message text and the folded English original |
| `UserBubble`, `AgentBubble` | messages |
| `ToolLine`, `NoticeLine`, `ErrorLine` | tool call line, notice, error |
| `TokenLabel` | under a reply: tokens, model, effort (`1.2k tokens · opus · high`) |
| `ShowOriginalButton` | shows the English original |
| `Composer`, `SendAsIsButton` | input area, send without translation |
| `TranslationFailureBar` | "Translation lost protected text" bar in the composer |
| `ComposerHint` | hint that blocks sending (unknown `@agent`, missing `#N` thread) |
| `PermissionCard`, `AllowOnceButton`, `AllowChatButton`, `DenyButton` | permission request |
| `PermissionTitle`, `PermissionResult` | card title, the decision shown after answering |
| `BootSplash`, `SplashContinueButton` | boot splash |
