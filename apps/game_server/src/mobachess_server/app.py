import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from anyio import BrokenResourceError, ClosedResourceError
from fastapi import FastAPI, WebSocketDisconnect
from fastapi.responses import JSONResponse

from mobachess_server.result_delivery.ports import DurableResultStore, ResultReporter
from mobachess_server.result_delivery.worker import DeliveryWorker

from .connection.admission import LocalTicketVerifier, TicketVerifier
from .connection.router import create_connection_router
from .recovery.store import LocalRoomStateStore
from .result_delivery.local_store import LocalResultStore
from .room.runtime import Runtime
from .settings import Settings

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    verifier: TicketVerifier | None = None,
    store: DurableResultStore | None = None,
    clock: Callable[[], int] | None = None,
    reporter: ResultReporter | None = None,
    sandbox_verifier: TicketVerifier | None = None,
) -> FastAPI:
    settings = settings or Settings()
    if verifier is None:
        if not settings.local_mode:
            raise ValueError("Production TicketVerifier must be injected explicitly")
        if settings.backend_target and not settings.local_player_ids:
            raise ValueError("Configure local_player_ids with backend UUIDs for local integration")
        verifier = LocalTicketVerifier(settings.local_player_ids)
    result_store = store or LocalResultStore(settings.result_directory)
    delivery_enabled = reporter is not None or settings.backend_target is not None
    if delivery_enabled and not isinstance(result_store, LocalResultStore):
        raise ValueError("Backend delivery requires the durable LocalResultStore")
    runtime = Runtime(settings, result_store, clock, delivery_enabled=delivery_enabled)

    ticker_task: asyncio.Task[None] | None = None
    delivery_task: asyncio.Task[None] | None = None
    worker: DeliveryWorker | None = None
    sandbox: Runtime | None = None

    async def ticker() -> None:
        try:
            while True:
                await asyncio.sleep(settings.tick_seconds)
                await runtime.tick()
        except Exception:
            logger.exception("Game server ticker stopped unexpectedly")
            raise

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        nonlocal ticker_task, delivery_task, worker
        owned_reporter = None
        restored = False
        outbox_acquired = False
        rooms_acquired = False
        try:
            if isinstance(runtime.room_store, LocalRoomStateStore):
                runtime.room_store.acquire()
                rooms_acquired = True
            if delivery_enabled and isinstance(result_store, LocalResultStore):
                # Non-blocking ownership lock; no cancellable thread may acquire
                # this after lifespan cleanup has already run.
                result_store.acquire()
                outbox_acquired = True
            await runtime.restore()
            restored = True
            active_reporter = reporter
            if delivery_enabled and active_reporter is None:
                from .result_delivery.grpc_reporter import GrpcResultReporter

                assert settings.backend_target is not None and settings.backend_token is not None
                owned_reporter = GrpcResultReporter(
                    settings.backend_target,
                    settings.backend_token.get_secret_value(),
                    ca_file=settings.backend_ca_file,
                    insecure_local=settings.backend_insecure_local,
                    deadline=settings.backend_deadline,
                )
                active_reporter = owned_reporter
            if active_reporter is not None:
                assert isinstance(result_store, LocalResultStore)
                worker = DeliveryWorker(
                    result_store,
                    active_reporter,
                    on_status=runtime.delivery_status,
                    retry_initial=settings.backend_retry_initial,
                    retry_max=settings.backend_retry_max,
                    poll_seconds=settings.backend_poll_seconds,
                )
                delivery_task = asyncio.create_task(worker.run(), name="result-delivery")
            ticker_task = asyncio.create_task(ticker(), name="game-ticker")
            yield
        finally:
            try:
                if ticker_task is not None:
                    ticker_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await ticker_task
                if restored:
                    await runtime.tick()
            finally:
                try:
                    try:
                        if delivery_task is not None:
                            delivery_task.cancel()
                            with contextlib.suppress(asyncio.CancelledError):
                                await delivery_task
                    finally:
                        if owned_reporter is not None:
                            await owned_reporter.close()
                finally:
                    active_connections = tuple(runtime.connections.values())
                    if sandbox is not None:
                        active_connections += tuple(sandbox.connections.values())
                    for connection in active_connections:
                        with contextlib.suppress(
                            RuntimeError,
                            WebSocketDisconnect,
                            ClosedResourceError,
                            BrokenResourceError,
                        ):
                            await connection.websocket.close(code=1001, reason="Server shutdown")
                    if outbox_acquired and isinstance(result_store, LocalResultStore):
                        result_store.close()
                    if rooms_acquired and isinstance(runtime.room_store, LocalRoomStateStore):
                        runtime.room_store.close()

    app = FastAPI(title="MobaChess game server", lifespan=lifespan)
    app.state.runtime = runtime

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/health/ready")
    async def ready() -> JSONResponse:
        operational = runtime.storage_healthy and ticker_task is not None and not ticker_task.done()
        if delivery_enabled:
            operational = operational and (
                worker is not None
                and worker.healthy
                and delivery_task is not None
                and not delivery_task.done()
            )
        return JSONResponse({"ready": operational}, status_code=200 if operational else 503)

    app.include_router(create_connection_router(runtime, settings, verifier))
    if settings.local_mode or sandbox_verifier is not None:
        from .sandbox.runtime import SandboxRuntime

        sandbox = SandboxRuntime(settings, result_store, clock)
        app.state.sandbox_runtime = sandbox
        sandbox_admission = sandbox_verifier if sandbox_verifier is not None else verifier
        app.include_router(
            create_connection_router(sandbox, settings, sandbox_admission, "/ws/sandbox")
        )
    return app
