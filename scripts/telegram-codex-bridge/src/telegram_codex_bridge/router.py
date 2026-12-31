from .approvals import ApprovalResult
from .codex_protocol import (
    AppServerProtocolError,
    CodexAppServer,
    ThreadSummary,
)
from .config import BridgeConfig
from .storage import BridgeStorage


class RouterError(RuntimeError):
    pass


class SessionRouter:
    def __init__(
        self,
        codex: CodexAppServer,
        storage: BridgeStorage,
        config: BridgeConfig,
    ) -> None:
        self.codex = codex
        self._storage = storage
        self._config = config
        self._supervisor_thread_id: str | None = None

    async def ensure_supervisor(self) -> str:
        if self._supervisor_thread_id is not None:
            return self._supervisor_thread_id
        thread_id = self._storage.get_state("supervisor_thread_id")
        if thread_id:
            try:
                await self.codex.resume_thread(
                    thread_id,
                    self._config.allowed_roots[0],
                )
            except AppServerProtocolError:
                self._storage.set_state("supervisor_thread_id", "")
            else:
                self._supervisor_thread_id = thread_id
                return thread_id
        thread = await self.codex.start_thread(self._config.allowed_roots[0])
        self._storage.set_state("supervisor_thread_id", thread.thread_id)
        self._supervisor_thread_id = thread.thread_id
        return thread.thread_id

    async def list_safe_sessions(self) -> list[ThreadSummary]:
        sessions = await self.codex.list_threads()
        return [
            session
            for session in sessions
            if self._config.is_path_allowed(session.cwd)
        ]

    async def attach(self, session_id: str) -> None:
        sessions = {
            session.thread_id: session
            for session in await self.list_safe_sessions()
        }
        session = sessions.get(session_id)
        if session is None:
            raise RouterError("session is outside allowed roots or unknown")
        await self.codex.resume_thread(session.thread_id, session.cwd)
        self._storage.set_state("active_thread_id", session.thread_id)
        self._storage.set_state("active_thread_cwd", str(session.cwd))

    async def detach(self) -> None:
        self._storage.set_state("active_thread_id", "")
        self._storage.set_state("active_thread_cwd", "")

    async def submit(self, text: str) -> str:
        thread_id = await self.active_thread_id()
        return await self.codex.start_turn(thread_id, text, mutating=False)

    async def submit_approved_mutation(
        self,
        text: str,
        approval: ApprovalResult,
    ) -> str:
        if not approval.allowed or approval.action != text:
            raise RouterError("mutation does not match exact approval")
        thread_id = await self.active_thread_id()
        return await self.codex.start_turn(thread_id, text, mutating=True)

    async def active_thread_id(self) -> str:
        active = self._storage.get_state("active_thread_id")
        if active:
            return active
        return await self.ensure_supervisor()

    async def restore_state(self) -> None:
        self._supervisor_thread_id = None
        await self.ensure_supervisor()
        active_id = self._storage.get_state("active_thread_id")
        active_cwd = self._storage.get_state("active_thread_cwd")
        if not active_id or not active_cwd:
            return
        cwd = __import__("pathlib").Path(active_cwd)
        if not self._config.is_path_allowed(cwd):
            raise RouterError("stored active session is outside allowed roots")
        try:
            await self.codex.resume_thread(active_id, cwd)
        except AppServerProtocolError as exc:
            raise RouterError("attached session could not be resumed") from exc
