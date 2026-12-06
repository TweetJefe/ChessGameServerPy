import asyncio
import json
from pathlib import Path
from threading import Event
from typing import Any

from fastapi.testclient import TestClient
from mobachess_server.app import create_app
from mobachess_server.result_delivery.domain import FinalMatchResult
from support.settings import settings
from support.ws import authenticate, command, join, until


class GatedReporter:
    def __init__(self) -> None:
        self.entered = Event()
        self.release = asyncio.Event()
        self.runtime: Any = None
        self.calls: list[FinalMatchResult] = []

    async def report(self, result: FinalMatchResult) -> None:
        # Another task may briefly hold the lock while delivery begins. A network
        # coroutine that itself owns the lock cannot acquire it here.
        await asyncio.wait_for(self.runtime.lock.acquire(), timeout=1)
        self.runtime.lock.release()
        self.calls.append(result)
        self.entered.set()
        await self.release.wait()


def test_delivery_allows_resume_then_durably_confirms(tmp_path: Path) -> None:
    config = settings(tmp_path)
    config.backend_poll_seconds = 0.01
    reporter = GatedReporter()
    app = create_app(config, clock=lambda: 0, reporter=reporter)
    reporter.runtime = app.state.runtime
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as alice,
        client.websocket_connect("/ws") as bob,
    ):
        match_id, version = join(alice, bob)
        alice.send_json(command("Resign", match_id=match_id, expected_version=version))
        assert until(alice, "CommandResult")["payload"]["accepted"]
        final = until(alice, "Snapshot")
        assert final["payload"]["backend_confirmed"] is False
        assert reporter.entered.wait(5), "Delivery worker never called the reporter"
        document = config.result_directory / f"{match_id}.json"
        assert json.loads(document.read_text())["delivery_status"] == "SENDING"
        with client.websocket_connect("/ws") as replacement:
            authenticate(replacement, "alice-local")
            replacement.send_json(command("ResumeMatch", match_id=match_id))
            assert until(replacement, "CommandResult")["payload"]["accepted"]
            pending = until(replacement, "Snapshot")["payload"]
            assert pending["result_storage"] == "LOCAL_ONLY"
            assert pending["delivery_state"] == "SENDING"
            assert pending["backend_confirmed"] is False
            assert client.portal is not None
            client.portal.call(reporter.release.set)
            notification = until(replacement, "StorageStatus")["payload"]
            while not notification["backend_confirmed"]:
                notification = until(replacement, "StorageStatus")["payload"]
            assert notification["storage"] == "BACKEND_CONFIRMED"
            assert notification["delivery_state"] == "CONFIRMED"
            # The notification is evidence of a completed local outbox commit.
            persisted = json.loads(document.read_text())
            assert persisted["backend_confirmed"] is True
            assert persisted["delivery_status"] == "CONFIRMED"
            replacement.send_json(command("ResumeMatch", match_id=match_id))
            until(replacement, "CommandResult")
            confirmed = until(replacement, "Snapshot")["payload"]
            assert confirmed["result_storage"] == "BACKEND_CONFIRMED"
            assert confirmed["delivery_state"] == "CONFIRMED"
            assert confirmed["backend_confirmed"] is True
    restarted_reporter = GatedReporter()
    restarted = create_app(config, clock=lambda: 0, reporter=restarted_reporter)
    restarted_reporter.runtime = restarted.state.runtime
    with TestClient(restarted) as client, client.websocket_connect("/ws") as alice:
        authenticate(alice, "alice-local")
        alice.send_json(command("ResumeMatch", match_id=match_id))
        until(alice, "CommandResult")
        restored = until(alice, "Snapshot")["payload"]
        assert restored["backend_confirmed"] is True
        assert restored["delivery_state"] == "CONFIRMED"
        assert not restarted_reporter.calls


def test_default_local_mode_does_not_claim_backend_confirmation(tmp_path: Path) -> None:
    config = settings(tmp_path)
    app = create_app(config, clock=lambda: 0)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as alice,
        client.websocket_connect("/ws") as bob,
    ):
        match_id, version = join(alice, bob)
        alice.send_json(command("Resign", match_id=match_id, expected_version=version))
        until(alice, "CommandResult")
        final = until(alice, "Snapshot")["payload"]
        assert final["result_storage"] == "LOCAL_ONLY"
        assert final["backend_confirmed"] is False
        assert (
            json.loads((config.result_directory / f"{match_id}.json").read_text())[
                "backend_confirmed"
            ]
            is False
        )
