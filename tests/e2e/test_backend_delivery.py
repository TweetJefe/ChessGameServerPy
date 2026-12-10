"""Real handler, PostgreSQL migrations, gRPC transport and durable outbox.

Set TEST_DATABASE_URL and install CGPythonBackend (or set CG_BACKEND_SOURCE to
its checkout). Each case creates and drops only its own randomly named schema.
"""

import asyncio
import importlib
import json
import os
import re
import sys
import time
from collections.abc import AsyncIterator
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from mobachess_server.result_delivery.domain import FinalMatchResult, ResultDraft
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.result_delivery.worker import DeliveryWorker

PLAYER_A = UUID("11111111-1111-4111-8111-111111111111")
PLAYER_B = UUID("22222222-2222-4222-8222-222222222222")
TOKEN = "integration-only-service-token-00000000"


@pytest.fixture
async def real_backend(tmp_path: Path, failure: str) -> AsyncIterator[Any]:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL for actual PostgreSQL/backend delivery tests")
    if not url.startswith("postgresql+asyncpg://"):
        pytest.fail("TEST_DATABASE_URL must use postgresql+asyncpg://")
    source = os.environ.get("CG_BACKEND_SOURCE")
    if source:
        backend_root = Path(source).resolve()
        sys.path.insert(0, str(backend_root / "src"))
    try:
        package = importlib.import_module("cg_backend")
    except ImportError:
        pytest.skip("Install CGPythonBackend or set CG_BACKEND_SOURCE to its checkout")
    if not source:
        backend_root = Path(package.__file__).resolve().parents[2]
    if not (backend_root / "alembic.ini").is_file():
        pytest.skip("Set CG_BACKEND_SOURCE to a checkout containing real Alembic migrations")
    pytest.importorskip("grpc")
    sa = pytest.importorskip("sqlalchemy")
    async_sa = pytest.importorskip("sqlalchemy.ext.asyncio")
    alembic_command = pytest.importorskip("alembic.command")
    alembic_config = pytest.importorskip("alembic.config")
    from cg_backend.history.queries import MatchHistory
    from cg_backend.players.models import Player
    from cg_backend.statistics.queries import PlayerStatistics

    schema = f"test_delivery_{uuid4().hex}"
    assert re.fullmatch(r"test_delivery_[a-f0-9]{32}", schema)
    admin = async_sa.create_async_engine(url, isolation_level="READ COMMITTED")
    engine = async_sa.create_async_engine(
        url,
        isolation_level="READ COMMITTED",
        connect_args={"server_settings": {"search_path": schema}},
    )
    created = False
    process: asyncio.subprocess.Process | None = None
    try:
        async with admin.begin() as connection:
            await connection.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
        created = True

        def migrate(connection: Any) -> None:
            config = alembic_config.Config(str(backend_root / "alembic.ini"))
            config.attributes["connection"] = connection
            alembic_command.upgrade(config, "head")

        async with engine.begin() as connection:
            await connection.run_sync(migrate)
        sessions = async_sa.async_sessionmaker(engine, expire_on_commit=False)
        async with sessions() as session, session.begin():
            await session.execute(
                sa.insert(Player),
                [{"player_id": player} for player in (PLAYER_A, PLAYER_B)],
            )

        # Production uses separate processes. Keeping backend-generated protobuf
        # descriptors separate also avoids descriptor-pool collisions in tests.
        acknowledgements = tmp_path / "backend-acknowledgements.json"
        child_env = dict(os.environ)
        child_env["CG_BACKEND_SOURCE"] = str(backend_root)
        child_env["CG_DELIVERY_TEST_SCHEMA"] = schema
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(Path(__file__).with_name("backend_listener.py")),
            failure,
            str(acknowledgements),
            env=child_env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        assert process.stdout is not None
        endpoint = await asyncio.wait_for(process.stdout.readline(), timeout=15)
        if not endpoint:
            assert process.stderr is not None
            pytest.fail((await process.stderr.read()).decode(errors="replace"))
        yield SimpleNamespace(
            history=MatchHistory(sessions),
            statistics=PlayerStatistics(sessions),
            target=endpoint.decode().strip(),
            acknowledgements=acknowledgements,
        )
    finally:
        if process is not None:
            if process.returncode is None and process.stdin is not None:
                process.stdin.write(b"stop\n")
                await process.stdin.drain()
            await asyncio.wait_for(process.communicate(), timeout=10)
        await engine.dispose()
        if created:
            async with admin.begin() as connection:
                await connection.execute(sa.text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()
        if source:
            sys.path.remove(str(backend_root / "src"))


def final_result() -> FinalMatchResult:
    return FinalMatchResult(
        str(uuid4()),
        str(PLAYER_A),
        str(PLAYER_B),
        "WHITE",
        "RESIGNATION",
        "2026-12-01T10:05:00+00:00",
        started_at="2026-12-01T10:00:00+00:00",
        clock_initial_ms=600000,
        rules_version="match-draft-v1",
        catalog_version="java-86d2dba",
        balance_version="integration-1",
        draft=ResultDraft("UNAVAILABLE", "Ordinary fixture has no draft"),
    )


@pytest.mark.parametrize("failure", ["lost_reply", "restart_sending", "conflict", "unavailable"])
async def test_real_backend_delivery_is_idempotent_and_recovers(
    tmp_path: Path, real_backend: Any, failure: str
) -> None:
    from mobachess_rpc.v1 import match_results_pb2 as pb
    from mobachess_server.result_delivery.grpc_reporter import GrpcResultReporter

    result = final_result()
    store = LocalResultStore(tmp_path / "outbox")
    store.save(result)
    reporter = GrpcResultReporter(real_backend.target, TOKEN, insecure_local=True, deadline=2)
    worker = DeliveryWorker(store, reporter, retry_initial=0.01, retry_max=0.01)
    try:
        if failure == "restart_sending":
            store.begin(result.match_id)
            await reporter.report(result)
            assert store.status(result.match_id) == "SENDING"
            # A fresh store/worker sees the on-disk SENDING state after a process crash.
            store = LocalResultStore(store.directory)
            worker = DeliveryWorker(store, reporter)
        elif failure == "conflict":
            await reporter.report(replace(result, reason="TIMEOUT"))
        await worker.run_once()
        if failure in {"lost_reply", "unavailable"}:
            assert store.status(result.match_id) == "PENDING"
            committed = await real_backend.history.details(PLAYER_A, UUID(result.match_id))
            assert (committed is not None) == (failure == "lost_reply")
            await asyncio.sleep(0.03)
            await worker.run_once()
        expected = "BLOCKED" if failure == "conflict" else "CONFIRMED"
        assert store.status(result.match_id) == expected
        persisted = await real_backend.history.details(PLAYER_A, UUID(result.match_id))
        assert persisted["reason"] == ("TIMEOUT" if failure == "conflict" else "RESIGNATION")
        assert (await real_backend.statistics.stats(PLAYER_A))["matches"] == 1
        assert (await real_backend.statistics.stats(PLAYER_A))["wins"] == 1
        assert (await real_backend.statistics.stats(PLAYER_B))["losses"] == 1
        if failure in {"lost_reply", "restart_sending"}:
            assert json.loads(real_backend.acknowledgements.read_text()) == [
                pb.SubmitResultResponse.STORED,
                pb.SubmitResultResponse.ALREADY_STORED,
            ]
        # A second pass and an outbox restart cannot resend terminal rows.
        attempts = store.attempts(result.match_id)
        await DeliveryWorker(LocalResultStore(store.directory), reporter).run_once()
        assert store.attempts(result.match_id) == attempts
        assert (await real_backend.statistics.stats(PLAYER_A))["matches"] == 1
    finally:
        await reporter.close()


@pytest.mark.parametrize("failure", ["none"])
async def test_wss_full_draft_result_is_committed_by_real_backend(
    tmp_path: Path, real_backend: Any, failure: str
) -> None:
    from fastapi.testclient import TestClient
    from mobachess_server.app import create_app
    from mobachess_server.settings import Settings
    from support.draft import select_all
    from support.ws import command, until

    def play() -> tuple[str, FinalMatchResult]:
        now = [0]
        config = Settings(
            local_mode=True,
            game_setup="draft",
            seconds=321,
            backend_target=real_backend.target,
            backend_token=TOKEN,
            backend_insecure_local=True,
            local_player_ids={"alice": PLAYER_A, "bob": PLAYER_B},
            balance_version="integration-1",
            backend_poll_seconds=0.01,
            max_messages_per_second=1000,
            result_directory=tmp_path / "wss-results",
            draft_directory=tmp_path / "wss-drafts",
            room_directory=tmp_path / "wss-rooms",
        )
        app = create_app(config, clock=lambda: now[0])
        with (
            TestClient(app) as client,
            client.websocket_connect("/ws") as alice,
            client.websocket_connect("/ws") as bob,
        ):
            for socket, alias, player in ((alice, "alice", PLAYER_A), (bob, "bob", PLAYER_B)):
                socket.send_json(command("Authenticate", {"ticket": f"{alias}-local"}))
                assert until(socket, "Authenticated")["payload"]["player_id"] == str(player)
                socket.send_json(command("QueueJoin", {"mode": "MOBA"}))
                assert until(socket, "CommandResult")["payload"]["accepted"]
            match_id = until(alice, "MatchFound")["match_id"]
            assert until(bob, "MatchFound")["match_id"] == match_id
            av, bv = until(alice, "DraftSnapshot"), until(bob, "DraftSnapshot")
            av, bv, _, _ = select_all(alice, bob, match_id, av, bv)
            assert av["payload"]["phase"] == bv["payload"]["phase"] == "PREPARATION"
            before_start = datetime.now(UTC)
            now[0] += av["payload"]["clocks"]["preparation_ms"] * 1_000_000
            assert client.portal is not None
            client.portal.call(app.state.runtime.tick)
            assert until(alice, "MatchStarted")["match_id"] == match_id
            assert until(bob, "MatchStarted")["match_id"] == match_id
            until(alice, "Snapshot")
            started = until(bob, "Snapshot")
            request = command(
                "Resign", match_id=match_id, expected_version=started["state_version"]
            )
            bob.send_json(request)
            assert until(bob, "CommandResult", request["request_id"])["payload"]["accepted"]
            finished = until(bob, "Snapshot")
            assert finished["payload"]["outcome"]["winner"] == "WHITE"
            path = config.result_directory / f"{match_id}.json"
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                document = json.loads(path.read_text())
                if document["delivery_status"] in {"CONFIRMED", "BLOCKED"}:
                    break
                time.sleep(0.01)
            assert document["delivery_status"] == "CONFIRMED", document
            notification = until(bob, "StorageStatus")["payload"]
            assert notification["backend_confirmed"] is True
            assert notification["storage"] == "BACKEND_CONFIRMED"
            result = app.state.runtime.rooms[match_id].final_result
            assert result is not None
            assert before_start <= datetime.fromisoformat(result.started_at) <= datetime.now(UTC)
            assert datetime.fromisoformat(result.started_at) <= datetime.fromisoformat(
                result.finished_at
            )
            return match_id, result

    match_id, result = await asyncio.to_thread(play)
    stored = await real_backend.history.details(PLAYER_A, UUID(match_id))
    assert stored["winner"] == "WHITE"
    assert stored["reason"] == "RESIGNATION"
    assert stored["started_at"] == datetime.fromisoformat(result.started_at).isoformat().replace(
        "+00:00", "Z"
    )
    assert stored["finished_at"] == datetime.fromisoformat(result.finished_at).isoformat().replace(
        "+00:00", "Z"
    )
    assert stored["clock"] == {"initial_ms": 321000, "increment_ms": 0}
    assert stored["balance_version"] == "integration-1"
    assert stored["rules_version"] == "match-draft-v2"
    assert stored["catalog_version"] == "java-86d2dba"
    assert stored["draft"]["status"] == "COMPLETE"
    assert len(stored["draft"]["actions"]) == 16
    assert sum(len(lineup["heroes"]) for lineup in stored["draft"]["lineups"]) == 10
    assert result.draft is not None
    assert stored["draft"]["actions"] == list(asdict(result.draft)["actions"])
    assert {
        (lineup["side"], hero["hero_id"], hero["x"], hero["y"])
        for lineup in stored["draft"]["lineups"]
        for hero in lineup["heroes"]
    } == {
        (lineup.side, hero.hero_id, hero.x, hero.y)
        for lineup in result.draft.lineups
        for hero in lineup.heroes
    }
    assert {(player["side"], player["player_id"]) for player in stored["players"]} == {
        ("WHITE", str(PLAYER_A)),
        ("BLACK", str(PLAYER_B)),
    }
    assert (await real_backend.statistics.stats(PLAYER_A))["wins"] == 1
    assert (await real_backend.statistics.stats(PLAYER_B))["losses"] == 1
