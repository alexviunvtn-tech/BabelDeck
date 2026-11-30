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
| `splash/logo.svg` | logo in the boot splash (path set by `splash.logo`) |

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

## Icons

`send, stop, preview, claude, agy, channel, chat, add, settings, allow, deny, original, warning`

## objectName list (for `#Name` selectors in style.qss)

| objectName | Element |
|---|---|
| `ChannelList` | left panel with channels and chats |
| `ChannelListTitle` | "CHANNELS" title |
| `ChannelItem`, `ChatItem`, `NewChatItem` | rows in the channel list |
| `ChannelName`, `ChatName`, `NewChatName` | text in those rows |
| `EmptyHint` | hint shown when no chat is open |
| `StatusBadge` | badge; property `status` = `idle` / `working` / `needs_permission` / `new` |
| `NewChannelDialog`, `SettingsDialog` | dialogs |
| `ChatView`, `ChatFeed` | message feed and its inner area |
| `MessageText`, `OriginalText` | message text and the folded English original |
| `UserBubble`, `AgentBubble` | messages |
| `ToolLine`, `NoticeLine`, `ErrorLine` | tool call line, notice, error |
| `TokenLabel` | token count under a reply |
| `ShowOriginalButton` | shows the English original |
| `Composer`, `SendAsIsButton` | input area, send without translation |
| `TranslationFailureBar` | "Translation lost protected text" bar in the composer |
| `ComposerHint` | hint that blocks sending (unknown `@agent`, missing `#N` thread) |
| `PermissionCard`, `AllowOnceButton`, `AllowChatButton`, `DenyButton` | permission request |
| `PermissionTitle`, `PermissionResult` | card title, the decision shown after answering |
| `BootSplash`, `SplashContinueButton` | boot splash |
