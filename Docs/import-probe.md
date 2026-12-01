# Import probe — facts (2026-12-01)

Probe: `tools/probe_import.py`. Raw output in `.probe/import/` (git-ignored).

## Claude Code

- (a) The SDK session in `E:\Slack\.probe` is stored at `~/.claude/projects/E--Slack--probe/<sessionId>.jsonl`. The folder name is the cwd with `:`, `\` and `.` replaced by `-`. `CLAUDE_CONFIG_DIR` was not set; if it is set, it replaces `~/.claude`.
- (b) Line types: `user`, `assistant`, `attachment`, `ai-title` (`aiTitle`), `last-prompt`, `queue-operation`, `session-owner`, `atis-latch`, `api-request*`, `cost-state`, `tools-used`.
  - Only `user` and `assistant` lines are messages. They carry `cwd`, `timestamp`, `isSidechain`, `message.role/content`.
  - `content` is either a string or a list of blocks: `text`, `tool_use`, `tool_result`, `thinking`.
  - Each assistant block is written on its own line.
  - The title comes from the last `ai-title` line. There were no `summary` lines and no `isMeta` lines in this session.
- (c) The Claude Desktop **Code** tab writes to the same `~/.claude/projects`, with `entrypoint: "claude-desktop"` (483 sessions on this machine). Nothing is in `%APPDATA%\Claude` or `%LOCALAPPDATA%\Claude`.
- (d) Not checked: no Code-tab session on `.probe` was made. The Code tab uses the same store and the same format, so `resume` is expected to work. Master checks this in Task 6.
- Fixture: `tests/fixtures/import/claude/three_turns.jsonl`, trimmed to the message lines and a few harmless service lines (no account ids, no prompts).

## Antigravity

- (e) Each conversation is a SQLite database: `~/.gemini/<root>/conversations/<id>.db`. Steps are protobuf blobs. The roots are `antigravity` (the IDE, 120 conversations), `antigravity-cli` (`agy`, 20) and `antigravity-ide` (empty).
- (f) Each root also has `conversation_summaries.db`:
  - `conversation_summaries` holds `title`, `workspace_uris` (`["file:///E:/Slack/.probe"]`) and `last_modified_time`.
  - `conversations_fts` holds the text: `user_body` and `agent_body`, plus byte offsets per step.
- (g) History is readable from `conversations_fts`, and the same text is in `brain/<id>/.system_generated/logs/transcript.jsonl`.
- (h) **Fails.** `agy --conversation <IDE id>` → `not_found: trajectory not found`. `agy conversations list` shows only the 20 `antigravity-cli` conversations. `agy` has no option to open the IDE store.

**Gate:** (h) fails, so IDE conversations cannot be continued from BabelDeck. **Master's decision (2026-12-01): Antigravity is dropped from import.** Only Claude Code sessions are imported, and the Import sessions dialog has no source checkboxes.
