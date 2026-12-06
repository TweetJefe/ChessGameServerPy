from collections.abc import AsyncIterator
from dataclasses import replace
from uuid import uuid4

import grpc
import pytest
import pytest_asyncio
from mobachess_rpc.v1 import match_results_pb2 as pb
from mobachess_server.result_delivery.domain import (
    DeliveryBlocked,
    DeliveryRetryable,
    FinalMatchResult,
    ResultDraft,
    ResultDraftAction,
    ResultLineup,
    ResultPlacement,
)
from mobachess_server.result_delivery.grpc_mapper import to_submit_request
from mobachess_server.result_delivery.grpc_reporter import GrpcResultReporter


def result() -> FinalMatchResult:
    return FinalMatchResult(
        match_id=str(uuid4()),
        white_player=str(uuid4()),
        black_player=str(uuid4()),
        winner="WHITE",
        reason="RESIGNATION",
        started_at="2026-12-01T10:00:00Z",
        finished_at="2026-12-01T10:05:00Z",
        clock_initial_ms=300000,
        rules_version="match-draft-v1",
        catalog_version="java-86d2dba",
        balance_version="balance-1",
        draft=ResultDraft("UNAVAILABLE", "local fixture"),
    )


class Listener:
    def __init__(self) -> None:
        self.requests: list[pb.SubmitResultRequest] = []
        self.code: grpc.StatusCode | None = None
        self.status = pb.SubmitResultResponse.STORED
        self.override_id: str | None = None

    async def submit(
        self, request: pb.SubmitResultRequest, context: grpc.aio.ServicerContext
    ) -> pb.SubmitResultResponse:
        if list(context.invocation_metadata()).count(("authorization", "Bearer service-test")) != 1:
            await context.abort(grpc.StatusCode.UNAUTHENTICATED, "Service authentication required")
        self.requests.append(request)
        if self.code is not None:
            await context.abort(self.code, "fixture failure")
        return pb.SubmitResultResponse(
            match_id=self.override_id if self.override_id is not None else request.result.match_id,
            status=self.status,
        )


@pytest_asyncio.fixture
async def listener() -> AsyncIterator[tuple[Listener, str]]:
    service = Listener()
    server = grpc.aio.server()
    handler = grpc.method_handlers_generic_handler(
        "cg_backend.v1.MatchResultsService",
        {
            "SubmitResult": grpc.unary_unary_rpc_method_handler(
                service.submit,
                request_deserializer=pb.SubmitResultRequest.FromString,
                response_serializer=pb.SubmitResultResponse.SerializeToString,
            ),
        },
    )
    server.add_generic_rpc_handlers((handler,))
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    try:
        yield service, f"127.0.0.1:{port}"
    finally:
        await server.stop(0)


async def test_commit_and_duplicate_acknowledged(listener: tuple[Listener, str]) -> None:
    service, target = listener
    reporter = GrpcResultReporter(target, "service-test", insecure_local=True)
    facts = result()
    try:
        await reporter.report(facts)
        service.status = pb.SubmitResultResponse.ALREADY_STORED
        await reporter.report(facts)
        assert service.requests[0] == service.requests[1]
        wire = service.requests[0].result
        assert wire.winner == pb.Participant.WHITE
        assert [(p.player_id, p.outcome) for p in wire.players] == [
            (facts.white_player, pb.Participant.WIN),
            (facts.black_player, pb.Participant.LOSS),
        ]
        assert wire.clock.increment_ms == 0
        assert wire.draft.unavailable_reason == "local fixture"
    finally:
        await reporter.close()


@pytest.mark.parametrize(
    "code",
    [
        grpc.StatusCode.UNAVAILABLE,
        grpc.StatusCode.DEADLINE_EXCEEDED,
        grpc.StatusCode.RESOURCE_EXHAUSTED,
        grpc.StatusCode.ABORTED,
        grpc.StatusCode.INTERNAL,
    ],
)
async def test_transient_failure(listener: tuple[Listener, str], code: grpc.StatusCode) -> None:
    service, target = listener
    service.code = code
    reporter = GrpcResultReporter(target, "service-test", insecure_local=True)
    try:
        with pytest.raises(DeliveryRetryable) as caught:
            await reporter.report(result())
        assert caught.value.code == code.name
    finally:
        await reporter.close()


@pytest.mark.parametrize(
    "code",
    [
        grpc.StatusCode.INVALID_ARGUMENT,
        grpc.StatusCode.UNAUTHENTICATED,
        grpc.StatusCode.PERMISSION_DENIED,
        grpc.StatusCode.ALREADY_EXISTS,
    ],
)
async def test_permanent_failure(listener: tuple[Listener, str], code: grpc.StatusCode) -> None:
    service, target = listener
    service.code = code
    reporter = GrpcResultReporter(target, "service-test", insecure_local=True)
    try:
        with pytest.raises(DeliveryBlocked) as caught:
            await reporter.report(result())
        assert caught.value.code == code.name
    finally:
        await reporter.close()


@pytest.mark.parametrize("status,match_id", [(0, None), (99, None), (1, "wrong-match")])
async def test_bad_ack(listener: tuple[Listener, str], status: int, match_id: str | None) -> None:
    service, target = listener
    service.status, service.override_id = status, match_id
    reporter = GrpcResultReporter(target, "service-test", insecure_local=True)
    try:
        with pytest.raises(DeliveryBlocked, match="INVALID_ACKNOWLEDGEMENT"):
            await reporter.report(result())
    finally:
        await reporter.close()


async def test_wrong_service_token(listener: tuple[Listener, str]) -> None:
    service, target = listener
    reporter = GrpcResultReporter(target, "wrong", insecure_local=True)
    try:
        with pytest.raises(DeliveryBlocked, match="UNAUTHENTICATED"):
            await reporter.report(result())
        assert not service.requests
    finally:
        await reporter.close()


@pytest.mark.parametrize(
    "changes",
    [
        {"white_player": "dev-player"},
        {"started_at": None},
        {"rules_version": None},
        {"catalog_version": None},
        {"balance_version": None},
        {"clock_initial_ms": None},
        {"draft": None},
        {"reason": "UNKNOWN"},
        {"winner": "SIDE_UNSPECIFIED"},
        {"winner": None},
        {"started_at": "2026-12-01T10:00:00.000000001Z"},
        {"clock_increment_ms": -1},
    ],
)
def test_invalid_local_facts(changes: dict[str, object]) -> None:
    with pytest.raises(DeliveryBlocked, match="INVALID_LOCAL_RESULT"):
        to_submit_request(replace(result(), **changes))


def test_draw_has_absent_winner() -> None:
    wire = to_submit_request(replace(result(), winner=None, reason="STALEMATE")).result
    assert not wire.HasField("winner")
    assert all(p.outcome == pb.Participant.DRAW for p in wire.players)


def test_complete_draft_preserves_order_and_default_values() -> None:
    actions = tuple(
        ResultDraftAction(i, "WHITE" if i % 2 == 0 else "BLACK", "PICK", f"HERO-{i}", False, 0)
        for i in range(16)
    )
    # Wire mapping preserves facts; game legality is validated by the backend domain.
    lineups = tuple(
        ResultLineup(side, tuple(ResultPlacement(f"HERO-{i}", i, y) for i in range(5)))
        for side, y in (("BLACK", 7), ("WHITE", 0))
    )
    wire = to_submit_request(
        replace(result(), draft=ResultDraft("COMPLETE", actions=actions, lineups=lineups))
    ).result
    assert [a.index for a in wire.draft.actions] == list(range(16))
    assert [a.hero_id for a in wire.draft.actions] == [a.hero_id for a in actions]
    assert all(not a.automatic and a.elapsed_ns == 0 for a in wire.draft.actions)
    assert [lineup.side for lineup in wire.draft.lineups] == [
        pb.Participant.BLACK,
        pb.Participant.WHITE,
    ]
    assert wire.draft.lineups[1].heroes[0].x == wire.draft.lineups[1].heroes[0].y == 0
    assert not wire.draft.HasField("unavailable_reason")


@pytest.mark.parametrize(
    "target",
    ["example.com:443", "0.0.0.0:5000", "dns:///localhost:1234", "127.0.0.1:0", "[::]:1234"],
)
def test_plaintext_restricted_to_loopback(target: str) -> None:
    with pytest.raises(ValueError, match="loopback"):
        GrpcResultReporter(target, "service-test", insecure_local=True)


@pytest.mark.parametrize("target", ["127.0.0.1:5000", "[::1]:5000", "localhost:5000"])
async def test_loopback_explicit_opt_in(target: str) -> None:
    reporter = GrpcResultReporter(target, "service-test", insecure_local=True)
    await reporter.close()


async def test_tls_by_default(listener: tuple[Listener, str]) -> None:
    service, target = listener
    reporter = GrpcResultReporter(target, "service-test", deadline=0.25)
    try:
        with pytest.raises(DeliveryRetryable):
            await reporter.report(result())
        assert not service.requests
    finally:
        await reporter.close()
