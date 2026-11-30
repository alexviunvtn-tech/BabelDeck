# Agent probe notes (Task 0.5)

Recorded 2026-11-30 with `tools/probe_agents.py` in `E:\Slack\.probe`. Fixtures: `tests/fixtures/agy/`, `tests/fixtures/claude/` (`*.jsonl` = raw events, `*.meta.json` = command, exit code, timing, `*.stderr.txt` = agy stderr).

## Antigravity CLI (`agy` 1.5.20)

**Where it lives.** `%USERPROFILE%\.gemini\bin\agy.exe`. Not on `PATH` — the panel must look there when `shutil.which("agy")` finds nothing.

**Command line.** `-p` takes a value. With `-p` followed by another flag, agy treats that flag as the prompt and exits with code 2. For stdin prompts use an empty value:
`agy -p= --input-format stream-json --output-format stream-json [--conversation <id>]`

**Input line (stdin, one per turn):**
```json
{"event": "user", "message": {"role": "user", "content": "text"}}
```
`content` as a list of `{"type":"text"}` blocks is also accepted. Wrong shapes end the run with a `result` whose `status` is `ERROR` (e.g. `stream input message is missing the "event" field`).

**Output events (NDJSON, field `event`):**
- `init` — `conversation_id` at top level, plus `init.cwd`, `init.tools`, `init.permission_mode` (`request-review`). Comes first, before any text → save the id here.
- `step_update` — `step_update.{conversation_id, step_index, state (ACTIVE|DONE|ERROR), step_type}`.
  - `step_type: "agent_response"` — text arrives in pieces in `text_delta` (several ACTIVE events, then DONE with the last piece). The DONE event carries `usage` for that step.
  - `step_type: "tool"` — `tool_name`, `tool_info.parameters` (e.g. `run_command` with `CommandLine`, `write_file` with `Path`). Denied tools end in `state: "ERROR"` with `tool_info.error.type = "TOOL_ERROR"`.
  - `user_input`, `system_message` — no content for the panel.
- `result` — `result.{conversation_id, status (SUCCESS|ERROR), response (full text), num_turns, usage, finished_reason, error, denied_actions}`.

**Tokens.** `usage = {input_tokens, output_tokens, thinking_tokens, cache_read_tokens, total_tokens}`. **`result.usage` is cumulative for the whole conversation**, even across processes (after resume it is old turn + new turn). Per-turn tokens = sum of `usage` over the `agent_response` DONE steps of this turn.

**Soft-deny.** Exit code 0, `status: SUCCESS`, empty `response`. Seen in three places: the tool step goes `ERROR`; `result.denied_actions` lists the action (`command`, `write_file`); stderr gets one line:
`jetski: no output produced — a tool required the "write_file" permission that headless mode cannot prompt for, so it was auto-denied. Add an allow-rule under permissions.allow in settings.json …`
Even a read-only `Get-ChildItem` via `run_command` was denied with the current rules. `result.denied_actions` is the cleanest source for a `Notice`.

**Stopping a turn.**
| Method | Result |
|---|---|
| close stdin | does **not** stop the turn — it runs to the end, then the process exits 0 |
| `CTRL_BREAK_EVENT` (process started with `CREATE_NEW_PROCESS_GROUP`) | `result` with `status: ERROR`, `finished_reason: "interrupted"`, stderr `error: interrupted`, exit 1 |
| kill | no `result`, exit 1 |

After both CTRL_BREAK and kill, `--conversation <id>` resumes the same conversation normally. → `stop_turn` = CTRL_BREAK; the next `send` starts a new process with `--conversation`.

**Resume.** `--conversation <id>` works: asked "what word did you reply with?" it answered `pong`.

**Visible in the Antigravity IDE window?** Not checked: the probe conversation ids are not in `~/.gemini/antigravity*/conversations` as files. Master can look in the IDE history for a "pong" chat.

## Claude Code (`claude` 2.1.332, `claude-agent-sdk` 0.2.189)

**Login.** Works by subscription without an API key: `init` reports `apiKeySource: "none"`.

**Options.** There is no `append_system_prompt` field. Use `system_prompt={"type": "preset", "preset": "claude_code", "append": "..."}`. `can_use_tool`, `disallowed_tools`, `resume`, `cwd`, `cli_path` exist under those names.

**Message order (simple reply):** several `HookEventMessage` (Master's global hooks, e.g. `SessionStart:startup`, run because there is no `--bare`) → `SystemMessage(subtype="init", data.session_id)` → `SystemMessage(subtype="thinking_tokens")` → `AssistantMessage` with `ThinkingBlock`, then `AssistantMessage` with `TextBlock` → `RateLimitEvent` → `ResultMessage`. The session id is known at `init`, well before the end of the turn.

**ResultMessage.** `subtype` (`success` | `error_during_execution`), `is_error`, `session_id`, `total_cost_usd`, `num_turns`, `result` (text), `usage.{input_tokens, cache_creation_input_tokens, cache_read_input_tokens, output_tokens, output_tokens_details.thinking_tokens}`. Real input is `input_tokens + cache_creation_input_tokens + cache_read_input_tokens`.

**Permission request.** `can_use_tool(tool_name, input, context)` is called for `Write` with `input = {file_path, content}`; `context` has `tool_use_id`, `display_name`, `description` (`probe_written.txt`) and `suggestions` (e.g. setMode acceptEdits). On deny the agent gets a `UserMessage` with the tool error and replies with text. Read-only shell commands (`PowerShell` `Get-ChildItem`) ran **without** `can_use_tool` — Claude Code's own rules allowed them.

**Interrupt.** `client.interrupt()` → `ResultMessage(subtype="error_during_execution", is_error=True)`, no exception. (The probe interrupted before the model started, so no partial text was recorded.)

**Resume.** `resume=<session_id>` keeps the same session id and remembers context.

**not_logged_in.** Not reproduced (would need logging out of both agents).

## Differences from the spec 5.1 (fixed in spec and plan)

1. `agy -p` needs `-p=` (empty value) when prompts come through stdin.
2. agy stdin line shape is `{"event":"user","message":{...}}`.
3. agy `result.usage` is cumulative — take per-turn tokens from steps.
4. agy soft-deny is also in `result.denied_actions`, not only stderr.
5. agy turn stop = CTRL_BREAK; closing stdin does not stop.
6. SDK: `system_prompt` preset with `append` instead of `append_system_prompt`.
