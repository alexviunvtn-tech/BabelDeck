"""Claude Code through claude-agent-sdk. One asyncio loop thread per chat; permissions go to the panel."""
import asyncio
import threading
import uuid
from pathlib import Path

import claude_agent_sdk as sdk

from .base import AgentSession, Decision
from .models import Choice
from .events import (AgentFailed, AgentText, BackgroundDone, BackgroundProgress, BackgroundStarted, CommandsAvailable,
                     Notice, PermissionAsked, SessionStarted, ToolUse, TurnDone, commands_from_server_info,
                     permission_key, permission_summary, tool_summary)

SYSTEM_APPEND = (
    "Always respond in English. The user reads your replies through a local translator, so write every reply "
    "in English even if other instructions (CLAUDE.md, memory, skills) say to use another language. "
    "Ask questions in plain text."
)
DISALLOWED = ["AskUserQuestion", "ExitPlanMode"]
TASK_KINDS = {"local_bash": "command", "local_agent": "subagent"}
TASK_DONE = {"completed": "completed", "failed": "failed", "stopped": "stopped", "killed": "stopped"}


def claude_message_to_events(thread_id: int, msg) -> list:
    # background tasks first: their messages are SystemMessage subclasses
    if isinstance(msg, sdk.TaskStartedMessage):
        kind = TASK_KINDS.get(msg.task_type or "", msg.task_type or "task")
        return [BackgroundStarted(thread_id, msg.task_id, kind, msg.description)]
    if isinstance(msg, sdk.TaskProgressMessage):
        return [BackgroundProgress(thread_id, msg.task_id, msg.description, msg.last_tool_name)]
    if isinstance(msg, sdk.TaskNotificationMessage):
        return [BackgroundDone(thread_id, msg.task_id, TASK_DONE.get(msg.status, msg.status), msg.summary or "")]
    if isinstance(msg, sdk.TaskUpdatedMessage):  # a stopped task may report only here (SDK docs)
        status = msg.status or (msg.patch or {}).get("status")
        return [BackgroundDone(thread_id, msg.task_id, TASK_DONE[status], "")] if status in TASK_DONE else []
    if isinstance(msg, sdk.SystemMessage):
        sid = msg.data.get("session_id") if msg.subtype == "init" else None
        return [SessionStarted(thread_id, sid)] if sid else []
    if isinstance(msg, sdk.AssistantMessage):
        out = []
        for block in msg.content:
            if isinstance(block, sdk.TextBlock) and block.text.strip():
                out.append(AgentText(thread_id, block.text))
            elif isinstance(block, sdk.ToolUseBlock):
                out.append(ToolUse(thread_id, block.name, tool_summary(block.input or {})))
        return out
    if isinstance(msg, sdk.ResultMessage):
        out = []
        if msg.is_error:
            out.append(AgentFailed(thread_id, "; ".join(msg.errors or []) or msg.result or msg.subtype))
        u = msg.usage or {}
        tokens_in = (sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens",
                                                  "cache_read_input_tokens")) if u else None)
        out.append(TurnDone(thread_id, tokens_in, u.get("output_tokens"), msg.total_cost_usd,
                            failed=bool(msg.is_error)))
        return out
    return []


class ClaudeSession(AgentSession):
    def __init__(self, thread_id: int, cwd: Path, session_id: str | None, cli_path: str | None = None,
                 user_settings: bool = True, choice: Choice = Choice()):
        super().__init__(thread_id, cwd, session_id, choice)
        self._new_client = False  # the choice changed: the next turn starts a new client that resumes
        self._cli_path = cli_path
        self._user_settings = user_settings
        self._client_factory = lambda options: sdk.ClaudeSDKClient(options=options)
        self._client = None
        self._allowed_in_chat: set[tuple[str, str]] = set()  # memory only, never written to Claude settings
        self._pending: dict[str, asyncio.Future] = {}
        self._turns = 0  # sent but not finished
        self._count_lock = threading.Lock()
        self._stopping = False
        self._closed = False
        self._ev_loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._turn_lock: asyncio.Lock | None = None
        self._idle_reader: asyncio.Task | None = None  # reads between turns: background tasks report then

    # ------------------------------------------------------------ public, called from the Qt thread

    def send(self, text_en: str) -> None:
        if self._closed:
            return
        with self._count_lock:
            self._turns += 1
            self._busy = True
        asyncio.run_coroutine_threadsafe(self._turn(text_en), self._loop())

    def set_choice(self, choice: Choice) -> None:
        with self._count_lock:
            if choice != self._choice:
                self._choice, self._new_client = choice, True

    def answer_permission(self, request_id: str, decision: Decision) -> None:
        if self._closed or self._ev_loop is None:
            return
        self._ev_loop.call_soon_threadsafe(self._resolve, request_id, decision)

    def stop_background(self, task_id: str) -> None:
        if self._closed or self._ev_loop is None:
            return
        asyncio.run_coroutine_threadsafe(self._stop_task(task_id), self._ev_loop)

    def stop_turn(self) -> None:
        if not self._closed and self._busy and self._ev_loop is not None:
            asyncio.run_coroutine_threadsafe(self._interrupt(), self._ev_loop)

    def close(self) -> None:
        self._closed = True
        loop, self._ev_loop = self._ev_loop, None
        thread, self._thread = self._thread, None
        if loop is None:
            return
        try:
            asyncio.run_coroutine_threadsafe(self._shutdown(), loop).result(timeout=10)
        except Exception:
            pass  # closing anyway
        loop.call_soon_threadsafe(loop.stop)
        if thread is not None:
            thread.join(timeout=5)
        if thread is None or not thread.is_alive():
            try:
                loop.close()
            except Exception:
                pass

    # ------------------------------------------------------------ loop thread

    def _loop(self) -> asyncio.AbstractEventLoop:
        if self._ev_loop is None:
            self._ev_loop = asyncio.new_event_loop()
            self._thread = threading.Thread(target=self._ev_loop.run_forever, daemon=True,
                                            name=f"claude-thread-{self.thread_id}")
            self._thread.start()
        return self._ev_loop

    def _options(self, choice: Choice) -> sdk.ClaudeAgentOptions:
        picked = {k: v for k, v in (("model", choice.model), ("effort", choice.effort)) if v is not None}
        return sdk.ClaudeAgentOptions(**picked,  # Default: not passed at all, Claude Code picks
            cwd=str(self.cwd), resume=self.session_id, cli_path=self._cli_path,
            system_prompt={"type": "preset", "preset": "claude_code", "append": SYSTEM_APPEND},
            disallowed_tools=list(DISALLOWED), can_use_tool=self._can_use_tool,
            # Off: skip ~/.claude (global CLAUDE.md, plugins, hooks) — about 30% fewer input tokens per turn.
            setting_sources=None if self._user_settings else ["project", "local"],
        )  # permission_mode stays unset: every risky action goes to Master

    async def _turn(self, text: str) -> None:
        if self._turn_lock is None:
            self._turn_lock = asyncio.Lock()  # FIFO: queued messages run in send order
        async with self._turn_lock:
            await self._stop_idle_reader()
            self._stopping = False
            finished = False
            with self._count_lock:
                choice, new_client, self._new_client = self._choice, self._new_client, False
            self.turn_choice = choice
            try:
                if new_client:
                    await self._drop_client()  # the next client resumes the same session on the new model
                if self._client is None:
                    client = self._client_factory(self._options(choice))
                    await client.connect()
                    self._client = client
                    await self._emit_commands(client)
                if self._stopping:
                    self._finish_turn()
                    finished = True
                    self.event.emit(Notice(self.thread_id, "Stopped."))
                    self.event.emit(TurnDone(self.thread_id, None, None, None, stopped=True))
                    return
                await self._client.query(text)
                async for msg in self._client.receive_response():
                    for e in claude_message_to_events(self.thread_id, msg):
                        if isinstance(e, SessionStarted):
                            self.session_id = e.session_id
                        if isinstance(e, AgentText):
                            e = AgentText(e.thread_id, e.text_en, choice)
                        if isinstance(e, AgentFailed) and self._stopping:
                            e = Notice(self.thread_id, "Stopped.")
                        if isinstance(e, TurnDone):  # state first, so `busy` is already right when TurnDone arrives
                            if self._stopping:
                                e = TurnDone(e.thread_id, e.tokens_in, e.tokens_out, e.cost_usd,
                                             failed=False, stopped=True)
                            self._finish_turn()
                            finished = True
                        self.event.emit(e)
            except Exception as e:  # CLI missing, not logged in, process died: show it, keep the panel alive
                await self._drop_client()
                self._finish_turn()  # state first, so `busy` is already right when the failure arrives
                finished = True
                if self._stopping:
                    self.event.emit(Notice(self.thread_id, "Stopped."))
                    self.event.emit(TurnDone(self.thread_id, None, None, None, stopped=True))
                else:
                    self.event.emit(AgentFailed(self.thread_id, f"{type(e).__name__}: {e}"))
            finally:
                if not finished:
                    self._finish_turn()
                if self._client is not None:
                    self._idle_reader = asyncio.ensure_future(self._read_idle(self._client))

    async def _read_idle(self, client) -> None:
        """Between turns: background tasks finish, the agent may answer them on its own. Cancelled when a turn
        starts; unread messages stay in the client for that turn."""
        try:
            async for msg in client.receive_messages():
                for e in claude_message_to_events(self.thread_id, msg):
                    if isinstance(e, SessionStarted):
                        self.session_id = e.session_id
                    if isinstance(e, AgentText):
                        e = AgentText(e.thread_id, e.text_en, self.turn_choice)
                    self.event.emit(e)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass  # the client broke or ended: the next turn reconnects or reports it

    async def _stop_idle_reader(self) -> None:
        reader, self._idle_reader = self._idle_reader, None
        if reader is not None and not reader.done():
            reader.cancel()
            try:
                await reader
            except asyncio.CancelledError:
                pass

    async def _stop_task(self, task_id: str) -> None:
        try:
            if self._client is None:
                raise RuntimeError("no session")
            await self._client.stop_task(task_id)
        except Exception as e:
            self.event.emit(Notice(self.thread_id, f"Stop failed: {e}"))

    async def _emit_commands(self, client) -> None:
        try:
            info = await client.get_server_info()
        except Exception:
            return  # the list is a convenience: a turn never fails because of it
        if info:
            self.event.emit(CommandsAvailable(self.thread_id, commands_from_server_info(info)))

    def _finish_turn(self) -> None:
        with self._count_lock:
            self._turns -= 1
            self._busy = self._turns > 0

    async def _can_use_tool(self, tool_name: str, tool_input: dict, context):
        # "Allow in this chat" covers this exact tool invocation (all arguments), never arbitrary other arguments.
        key = permission_key(tool_name, tool_input)
        if key in self._allowed_in_chat:
            return sdk.PermissionResultAllow(updated_input=tool_input)
        request_id = getattr(context, "tool_use_id", None) or uuid.uuid4().hex
        fut = asyncio.get_running_loop().create_future()
        self._pending[request_id] = fut
        # The card shows the full invocation: Master must see everything he allows.
        self.event.emit(PermissionAsked(self.thread_id, request_id, tool_name, permission_summary(tool_input)))
        try:
            decision = await fut
        finally:
            self._pending.pop(request_id, None)
        if decision == "chat":
            self._allowed_in_chat.add(key)
        if decision in ("once", "chat"):
            return sdk.PermissionResultAllow(updated_input=tool_input)
        return sdk.PermissionResultDeny(message="The user denied this action.")

    def _resolve(self, request_id: str, decision: Decision) -> None:
        fut = self._pending.get(request_id)
        if fut is not None and not fut.done():
            fut.set_result(decision)

    def _deny_pending(self) -> None:
        for rid in list(self._pending):
            self._resolve(rid, "deny")

    async def _interrupt(self) -> None:
        self._stopping = True
        self._deny_pending()
        if self._client is not None:
            try:
                await self._client.interrupt()
            except Exception as e:
                self.event.emit(Notice(self.thread_id, f"Stop failed: {e}"))

    async def _drop_client(self) -> None:
        await self._stop_idle_reader()
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass  # already broken

    async def _shutdown(self) -> None:
        self._deny_pending()
        await self._drop_client()
