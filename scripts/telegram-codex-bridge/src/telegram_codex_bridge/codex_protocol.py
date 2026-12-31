import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Any


DEFAULT_CODEX_COMMAND = (
    "/Applications/ChatGPT.app/Contents/Resources/codex",
    "app-server",
    "--stdio",
)


class AppServerExited(RuntimeError):
    pass


class PolicyMismatch(RuntimeError):
    pass


class AppServerProtocolError(RuntimeError):
    pass


@dataclass(frozen=True)
class ServerCapabilities:
    has_openai_key: bool


@dataclass(frozen=True)
class ThreadInfo:
    thread_id: str
    cwd: Path


@dataclass(frozen=True)
class ThreadSummary:
    thread_id: str
    title: str
    status: str
    cwd: Path
    updated_at: str | None


@dataclass(frozen=True)
class CodexEvent:
    request_id: int | str | None
    method: str
    params: dict


class CodexAppServer:
    def __init__(
        self,
        *,
        command: tuple[str, ...] = DEFAULT_CODEX_COMMAND,
        allowed_roots: tuple[Path, ...],
    ) -> None:
        self._command = command
        self._allowed_roots = tuple(
            root.resolve(strict=False) for root in allowed_roots
        )
        self._process: asyncio.subprocess.Process | None = None
        self._pending: dict[int, asyncio.Future[dict]] = {}
        self._events: asyncio.Queue[CodexEvent | None] = asyncio.Queue()
        self._request_id = 0
        self._write_lock = asyncio.Lock()
        self._reader_task: asyncio.Task[None] | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._thread_cwds: dict[str, Path] = {}

    async def start(self) -> None:
        if self._process is not None and self._process.returncode is None:
            return
        environment = os.environ.copy()
        environment.pop("OPENAI_API_KEY", None)
        self._process = await asyncio.create_subprocess_exec(
            *self._command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=environment,
        )
        self._reader_task = asyncio.create_task(self._read_stdout())
        self._stderr_task = asyncio.create_task(self._drain_stderr())

    async def close(self) -> None:
        process = self._process
        if process is None:
            return
        if process.returncode is None:
            if process.stdin is not None:
                process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), timeout=2)
            except TimeoutError:
                process.terminate()
                await process.wait()
        for task in (self._reader_task, self._stderr_task):
            if task is not None and not task.done():
                task.cancel()
        await asyncio.gather(
            *(
                task
                for task in (self._reader_task, self._stderr_task)
                if task is not None
            ),
            return_exceptions=True,
        )
        self._fail_pending(AppServerExited("Codex app-server stopped"))
        self._process = None

    async def initialize(self) -> ServerCapabilities:
        result = await self.request(
            "initialize",
            {
                "clientInfo": {
                    "name": "telegram-codex-bridge",
                    "version": "0.1.0",
                },
                "capabilities": {},
            },
        )
        await self.notify("initialized")
        return ServerCapabilities(
            has_openai_key=bool(result.get("hasOpenaiKey", False))
        )

    async def notify(self, method: str) -> None:
        process = self._require_process()
        if process.stdin is None:
            raise AppServerExited("Codex app-server stdin unavailable")
        message = json.dumps(
            {"method": method},
            separators=(",", ":"),
        ).encode() + b"\n"
        try:
            async with self._write_lock:
                process.stdin.write(message)
                await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as exc:
            raise AppServerExited("Codex app-server disconnected") from exc

    async def request(self, method: str, params: dict) -> dict:
        process = self._require_process()
        if process.stdin is None:
            raise AppServerExited("Codex app-server stdin unavailable")
        self._request_id += 1
        request_id = self._request_id
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        message = json.dumps(
            {"id": request_id, "method": method, "params": params},
            separators=(",", ":"),
        ).encode() + b"\n"
        try:
            async with self._write_lock:
                process.stdin.write(message)
                await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as exc:
            self._pending.pop(request_id, None)
            raise AppServerExited("Codex app-server disconnected") from exc
        return await future

    async def notifications(self) -> AsyncIterator[CodexEvent]:
        while True:
            event = await self._events.get()
            if event is None:
                return
            yield event

    async def start_thread(self, cwd: Path) -> ThreadInfo:
        canonical = self._canonical_allowed(cwd)
        result = await self.request(
            "thread/start",
            {
                "cwd": str(canonical),
                "sandbox": "read-only",
                "approvalPolicy": "on-request",
            },
        )
        self._verify_effective(
            result,
            cwd=canonical,
            policy={"type": "readOnly", "networkAccess": False},
            roots=(canonical,),
        )
        thread_id = result["thread"]["id"]
        self._thread_cwds[thread_id] = canonical
        return ThreadInfo(thread_id, canonical)

    async def resume_thread(self, thread_id: str, cwd: Path) -> ThreadInfo:
        canonical = self._canonical_allowed(cwd)
        result = await self.request(
            "thread/resume",
            {
                "threadId": thread_id,
                "cwd": str(canonical),
                "sandbox": "read-only",
                "approvalPolicy": "on-request",
            },
        )
        self._verify_effective(
            result,
            cwd=canonical,
            policy={"type": "readOnly", "networkAccess": False},
            roots=(canonical,),
        )
        resumed_id = result["thread"]["id"]
        self._thread_cwds[resumed_id] = canonical
        return ThreadInfo(resumed_id, canonical)

    async def start_turn(
        self,
        thread_id: str,
        text: str,
        *,
        mutating: bool = False,
    ) -> str:
        cwd = self._thread_cwds.get(thread_id)
        if cwd is None:
            raise PolicyMismatch("thread cwd is not verified")
        if mutating:
            policy: dict[str, Any] = {
                "type": "workspaceWrite",
                "writableRoots": [str(root) for root in self._allowed_roots],
                "networkAccess": False,
            }
            settings = await self.request(
                "thread/settings/update",
                {
                    "threadId": thread_id,
                    "cwd": str(cwd),
                    "approvalPolicy": "on-request",
                    "sandboxPolicy": policy,
                },
            )
            self._verify_effective(
                settings,
                cwd=cwd,
                policy=policy,
                roots=self._allowed_roots,
            )
        else:
            policy = {"type": "readOnly", "networkAccess": False}

        result = await self.request(
            "turn/start",
            {
                "threadId": thread_id,
                "input": [{"type": "text", "text": text}],
                "cwd": str(cwd),
                "approvalPolicy": "on-request",
                "sandboxPolicy": policy,
            },
        )
        return result["turn"]["id"]

    async def interrupt_turn(self, thread_id: str, turn_id: str) -> None:
        await self.request(
            "turn/interrupt",
            {"threadId": thread_id, "turnId": turn_id},
        )

    async def list_threads(self) -> list[ThreadSummary]:
        result = await self.request(
            "thread/list",
            {"cwd": [str(root) for root in self._allowed_roots]},
        )
        return [
            ThreadSummary(
                thread_id=item["id"],
                title=item.get("name") or item.get("title") or "",
                status=item.get("status", "unknown"),
                cwd=Path(item["cwd"]).resolve(strict=False),
                updated_at=item.get("updatedAt"),
            )
            for item in result.get("data", [])
        ]

    async def respond(self, request_id: int | str, result: dict) -> None:
        process = self._require_process()
        if process.stdin is None:
            raise AppServerExited("Codex app-server stdin unavailable")
        message = json.dumps(
            {"id": request_id, "result": result},
            separators=(",", ":"),
        ).encode() + b"\n"
        async with self._write_lock:
            process.stdin.write(message)
            await process.stdin.drain()

    async def _read_stdout(self) -> None:
        process = self._require_process()
        assert process.stdout is not None
        while line := await process.stdout.readline():
            try:
                message = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            request_id = message.get("id")
            if request_id in self._pending and "method" not in message:
                future = self._pending.pop(request_id)
                if "error" in message:
                    code = message["error"].get("code", "unknown")
                    future.set_exception(
                        AppServerProtocolError(
                            f"Codex app-server request failed with code {code}"
                        )
                    )
                else:
                    future.set_result(message.get("result", {}))
                continue
            method = message.get("method")
            params = message.get("params")
            if isinstance(method, str) and isinstance(params, dict):
                await self._events.put(CodexEvent(request_id, method, params))
        self._fail_pending(AppServerExited("Codex app-server exited"))
        await self._events.put(None)

    async def _drain_stderr(self) -> None:
        process = self._require_process()
        assert process.stderr is not None
        while await process.stderr.readline():
            pass

    def _require_process(self) -> asyncio.subprocess.Process:
        if self._process is None:
            raise AppServerExited("Codex app-server is not running")
        return self._process

    def _canonical_allowed(self, cwd: Path) -> Path:
        canonical = cwd.resolve(strict=False)
        if not any(
            canonical == root or canonical.is_relative_to(root)
            for root in self._allowed_roots
        ):
            raise PolicyMismatch("cwd is outside allowed roots")
        return canonical

    @staticmethod
    def _verify_effective(
        result: dict,
        *,
        cwd: Path,
        policy: dict,
        roots: tuple[Path, ...],
    ) -> None:
        if Path(result.get("cwd", "")).resolve(strict=False) != cwd:
            raise PolicyMismatch("effective cwd mismatch")
        if result.get("approvalPolicy") != "on-request":
            raise PolicyMismatch("effective approval policy mismatch")
        sandbox = result.get("sandbox", {})
        if sandbox.get("type") != policy["type"]:
            raise PolicyMismatch("effective sandbox policy mismatch")
        effective_roots = tuple(
            Path(value).resolve(strict=False)
            for value in result.get("runtimeWorkspaceRoots", [])
        )
        if effective_roots != roots:
            raise PolicyMismatch("effective workspace roots mismatch")
        if sandbox.get("type") == "dangerFullAccess":
            raise PolicyMismatch("dangerFullAccess is forbidden")

    def _fail_pending(self, error: Exception) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(error)
        self._pending.clear()
