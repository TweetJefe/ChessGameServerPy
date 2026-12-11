from collections import Counter
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from mobachess_core.draft.state import Phase
from mobachess_server.draft.local_store import LocalDraftTranscriptStore
from support.draft import act, draft_join, latest, select_all
from support.settings import setup
from support.ws import authenticate, command, until

NS = 1_000_000_000


def test_complete_draft_preparation_resume_and_real_game(tmp_path: Path) -> None:
    now = [0]
    app = setup(tmp_path, now)
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, av, bv = draft_join(a, b)
        assert app.state.runtime.rooms[match].game is None
        assert av["state_version"] == 1
        assert len(av["payload"]["catalog"]) == 18
        assert bv["payload"]["available_heroes"] == []
        order = av["payload"]["order"]
        assert bv["payload"]["order"] == order
        assert [step["side"][0] + step["kind"][0] for step in order] == (
            "WB BB BP WP BB WB WP BP BP WP WB BB WP BP BP WP".split()
        )
        _, wrong = act(a, match, 1, "DraftPick", {"hero_id": "PUDGE"})
        assert wrong["payload"]["code"] == "WRONG_PHASE"
        latest(a, 1)
        latest(b, 1)
        _, wrong = act(b, match, 1, "DraftBan", {"hero_id": "PUDGE"})
        assert wrong["payload"]["code"] == "WRONG_SIDE"
        latest(a, 1)
        latest(b, 1)
        early_request, early = act(
            a, match, 1, "MovePiece", {"piece_id": 9, "destination": {"row": 2, "column": 0}}
        )
        assert early["payload"]["code"] == "MATCH_NOT_STARTED"
        request, receipt = act(a, match, 1, "DraftBan", {"hero_id": "PUDGE"})
        assert receipt["payload"]["accepted"]
        av, bv = latest(a, 2), latest(b, 2)
        a.send_json(request)
        assert until(a, "CommandResult", request["request_id"]) == receipt
        latest(a, 2)
        latest(b, 2)
        conflict = {**request, "payload": {"hero_id": "IZBA"}}
        a.send_json(conflict)
        assert (
            until(a, "CommandResult", request["request_id"])["payload"]["code"]
            == "REQUEST_ID_CONFLICT"
        )
        latest(a, 2)
        latest(b, 2)
        _, stale = act(b, match, 1, "DraftBan", {"hero_id": "IZBA"})
        assert stale["payload"]["code"] == "STALE_VERSION"
        latest(a, 2)
        latest(b, 2)
        av, bv, final_pick, final_receipt = select_all(a, b, match, av, bv)
        assert av["payload"]["clocks"]["preparation_ms"] == 60000
        assert [
            {"side": action["side"], "kind": action["kind"]} for action in av["payload"]["actions"]
        ] == order
        assert Counter(x["side"] + x["kind"] for x in av["payload"]["actions"]) == {
            "WHITEBAN": 3,
            "BLACKBAN": 3,
            "WHITEPICK": 5,
            "BLACKPICK": 5,
        }
        pawns = [
            h["id"]
            for h in av["payload"]["catalog"]
            if h["role"] == "PAWN" and h["id"] in av["payload"]["rosters"]["WHITE"]
        ]
        version = av["state_version"]
        for hero, square in (
            (pawns[0], {"row": 1, "column": 0}),
            (pawns[0], {"row": 1, "column": 1}),
        ):
            _, placed = act(a, match, version, "PlaceHero", {"hero_id": hero, "square": square})
            assert placed["payload"]["accepted"]
            version = placed["state_version"]
            av, bv = latest(a, version), latest(b, version)
            assert len(av["payload"]["assignments"]) == 1
            assert av["payload"]["assignments"][0]["side"] == "WHITE"
            assert bv["payload"]["assignments"] == []
        _, occupied = act(
            a, match, version, "PlaceHero", {"hero_id": pawns[1], "square": {"row": 1, "column": 1}}
        )
        assert occupied["payload"]["code"] == "SQUARE_OCCUPIED"
        av, bv = latest(a, version), latest(b, version)
        _, foreign = act(b, match, version, "ClearHeroPlacement", {"hero_id": pawns[0]})
        assert foreign["payload"]["code"] == "NOT_SELECTED"
        latest(a, version)
        latest(b, version)
        with test.websocket_connect("/ws") as resumed:
            authenticate(resumed, "alice-local")
            resumed.send_json(command("ResumeMatch", match_id=match))
            assert until(resumed, "CommandResult")["payload"]["accepted"]
            restored = until(resumed, "DraftSnapshot")
            assert restored["payload"]["assignments"] == av["payload"]["assignments"]
            assert restored["state_version"] == version
            latest(b, version)
            now[0] = 60 * NS
            assert test.portal is not None
            test.portal.call(app.state.runtime.tick)
            start = until(resumed, "MatchStarted")
            assert start["match_id"] == match
            state = until(resumed, "Snapshot")
            until(b, "MatchStarted")
            other = until(b, "Snapshot")
            assert state["state_version"] == other["state_version"] == 1
            pieces = state["payload"]["pieces"]
            assert len(pieces) == 32 and sum(p["hero_id"] is not None for p in pieces) == 10
            assert state["payload"]["clock"] == other["payload"]["clock"]
            initial = app.state.runtime.rooms[match].game.snapshot()
            assert initial.clock.white_ns == initial.clock.black_ns == 1200 * NS
            assert next(p for p in pieces if p["hero_id"] == pawns[0])["position"] == {
                "row": 1,
                "column": 1,
            }
            assert len(state["payload"]["draft"]["assignments"]) == 10
            archive = LocalDraftTranscriptStore(tmp_path / "drafts").load(match)
            assert (
                archive is not None
                and archive.phase is Phase.COMPLETE
                and len(archive.actions) == 16
            )
            resumed.send_json(final_pick)
            assert until(resumed, "CommandResult", final_pick["request_id"]) == final_receipt
            until(resumed, "Snapshot")
            until(b, "Snapshot")
            _, finished = act(b, match, 1, "DraftPick", {"hero_id": "PUDGE"})
            assert finished["payload"]["code"] == "DRAFT_FINISHED"
            until(resumed, "Snapshot")
            until(b, "Snapshot")
            resumed.send_json(early_request)
            assert until(resumed, "CommandResult", early_request["request_id"]) == early
            until(resumed, "Snapshot")
            until(b, "Snapshot")
            assert app.state.runtime.rooms[match].game.snapshot().version == 1
            _, moved = act(
                resumed,
                match,
                1,
                "MovePiece",
                {"piece_id": 9, "destination": {"row": 2, "column": 0}},
            )
            assert moved["payload"]["accepted"]
            until(resumed, "Snapshot")
            until(b, "Snapshot")
            _, ended = act(resumed, match, moved["state_version"], "EndTurn", {})
            assert ended["payload"]["accepted"]
            assert until(resumed, "Snapshot")["payload"]["active_side"] == "BLACK"


def test_reserve_timeout_feasibility_and_unattended_completion(tmp_path: Path) -> None:
    now = [0]
    app = setup(tmp_path, now)
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, av, bv = draft_join(a, b)
        now[0] = 25 * NS
        a.send_json(command("ResumeMatch", match_id=match))
        until(a, "CommandResult")
        av, bv = latest(a, 1), latest(b, 1)
        assert av["payload"]["clocks"] == {
            "action_ms": 0,
            "reserve_ms": {"WHITE": 55000, "BLACK": 60000},
            "preparation_ms": 0,
        }
        request, receipt = act(a, match, 1, "DraftBan", {"hero_id": "BOLOTNIK"})
        assert receipt["payload"]["accepted"]
        av, bv = latest(a, 2), latest(b, 2)
        _, receipt = act(b, match, 2, "DraftBan", {"hero_id": "FAUN"})
        assert receipt["payload"]["accepted"]
        av, bv = latest(a, 3), latest(b, 3)
        # Both remaining knights must stay available for the missing two quotas.
        assert {"CLOWNGANGER", "PHOENIX"} <= set(bv["payload"]["available_heroes"])
        now[0] += 80 * NS
        assert test.portal is not None
        test.portal.call(app.state.runtime.tick)
        av, bv = latest(a, 4), latest(b, 4)
        assert av["payload"]["actions"][-1]["automatic"]
        assert av["payload"]["clocks"]["reserve_ms"]["BLACK"] == 0
        assert av["payload"]["clocks"]["reserve_ms"]["WHITE"] == 55000
        now[0] += 1000 * NS
        test.portal.call(app.state.runtime.tick)
        until(a, "MatchStarted")
        until(b, "MatchStarted")
        state = until(a, "Snapshot")
        assert state["state_version"] == 1
        assert len(state["payload"]["draft"]["assignments"]) == 10
        archive = LocalDraftTranscriptStore(tmp_path / "drafts").load(match)
        assert archive is not None and len(archive.actions) == 16
        assert sum(not action.automatic for action in archive.actions) == 2
        # Duplicate first action stays its exact receipt after all auto transitions.
        a.send_json(request)
        assert until(a, "CommandResult", request["request_id"])["payload"]["applied_version"] == 2


def test_last_required_knights_cannot_be_banned(tmp_path: Path) -> None:
    now = [0]
    app = setup(tmp_path, now)
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, av, bv = draft_join(a, b)
        # Bans leave precisely two knights, which neither player has selected.
        # Pick other roles until the next ban, then try removing one of those two.
        sequence = ["BOLOTNIK", "FAUN", "BOUNTY_CROW", "MOLEMINER"]
        for hero in sequence:
            expected = av["payload"]["expected"]
            socket = a if expected["side"] == "WHITE" else b
            _, receipt = act(
                socket,
                match,
                av["state_version"],
                "DraftBan" if expected["kind"] == "BAN" else "DraftPick",
                {"hero_id": hero},
            )
            assert receipt["payload"]["accepted"]
            av, bv = latest(a, receipt["state_version"]), latest(b, receipt["state_version"])
        assert not {"CLOWNGANGER", "PHOENIX"} & set(bv["payload"]["available_heroes"])
        _, rejected = act(b, match, av["state_version"], "DraftBan", {"hero_id": "PHOENIX"})
        assert rejected["payload"]["code"] == "ROSTER_WOULD_BE_IMPOSSIBLE"


def test_draft_storage_failure_blocks_transition_and_recovers(tmp_path: Path) -> None:
    class SwitchStore(LocalDraftTranscriptStore):
        broken = False

        def save(self, transcript: Any) -> None:
            if self.broken:
                raise OSError("disk unavailable")
            super().save(transcript)

    now = [0]
    app = setup(tmp_path, now)
    store = SwitchStore(tmp_path / "drafts")
    app.state.runtime.draft_store = store
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, av, bv = draft_join(a, b)
        store.broken = True
        request, receipt = act(a, match, 1, "DraftBan", {"hero_id": "PUDGE"})
        assert receipt["payload"]["code"] == "LOCAL_STORAGE_UNAVAILABLE"
        assert app.state.runtime.rooms[match].draft.snapshot().step == 0
        assert test.get("/health/ready").status_code == 503
        assert test.portal is not None
        test.portal.call(app.state.runtime.tick)
        assert test.get("/health/ready").status_code == 503
        assert app.state.runtime.rooms[match].draft.snapshot().step == 0
        store.broken = False
        a.send_json(request)
        receipt = until(a, "CommandResult", request["request_id"])
        assert receipt["payload"]["accepted"]
        av, bv = latest(a, 2), latest(b, 2)
        assert test.get("/health/ready").status_code == 200
        av, bv, _, _ = select_all(a, b, match, av, bv)
        store.broken = True
        now[0] = 60 * NS
        assert test.portal is not None
        test.portal.call(app.state.runtime.tick)
        assert app.state.runtime.rooms[match].game is None
        assert app.state.runtime.rooms[match].draft.snapshot().phase is Phase.PREPARATION
        store.broken = False
        test.portal.call(app.state.runtime.tick)
        until(a, "MatchStarted")
        assert until(a, "Snapshot")["state_version"] == 1
        assert test.get("/health/ready").status_code == 200


def test_preparation_deadline_between_validation_and_placement(tmp_path: Path) -> None:
    now = [0]
    app = setup(tmp_path, now)
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, av, bv = draft_join(a, b)
        av, bv, _, _ = select_all(a, b, match, av, bv)
        service = app.state.runtime.rooms[match].draft
        hero = av["payload"]["rosters"]["WHITE"][0]
        target = av["payload"]["placement_targets"][hero][-1]
        original_place = service.place

        async def late_place(*args: Any) -> Any:
            now[0] = 60 * NS
            return await original_place(*args)

        service.place = late_place
        _, receipt = act(
            a, match, av["state_version"], "PlaceHero", {"hero_id": hero, "square": target}
        )
        assert not receipt["payload"]["accepted"]
        assert receipt["payload"]["code"] == "WRONG_PHASE"
        until(a, "MatchStarted")
        state = until(a, "Snapshot")
        assert state["state_version"] == 1
        assert (
            next(p for p in state["payload"]["pieces"] if p["hero_id"] == hero)["position"]
            != target
        )
