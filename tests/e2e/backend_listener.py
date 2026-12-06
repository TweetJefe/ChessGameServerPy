"""Isolated real CGPythonBackend listener for result-delivery acceptance tests."""

import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(os.environ["CG_BACKEND_SOURCE"]) / "src"))

import grpc  # noqa: E402
from cg_backend.matches.grpc import MatchResultsServicer  # noqa: E402
from cg_backend.matches.recording import MatchResultRecorder  # noqa: E402
from cg_backend.v1 import match_results_pb2_grpc as rpc  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402


async def main() -> None:
    fault, acknowledgement_path = sys.argv[1:]
    schema = os.environ["CG_DELIVERY_TEST_SCHEMA"]
    assert re.fullmatch(r"test_delivery_[a-f0-9]{32}", schema)
    engine = create_async_engine(
        os.environ["TEST_DATABASE_URL"],
        isolation_level="READ COMMITTED",
        connect_args={"server_settings": {"search_path": schema}},
    )
    recorder = MatchResultRecorder(async_sessionmaker(engine, expire_on_commit=False))

    class FaultInjectingHandler(MatchResultsServicer):
        def __init__(self) -> None:
            super().__init__(recorder, "integration-only-service-token-00000000")
            self.fault = fault
            self.acknowledgements: list[int] = []

        async def SubmitResult(self, request: Any, context: Any) -> Any:
            if self.fault == "unavailable":
                self.fault = ""
                await context.abort(grpc.StatusCode.UNAVAILABLE, "Injected outage")
            response = await super().SubmitResult(request, context)
            self.acknowledgements.append(response.status)
            Path(acknowledgement_path).write_text(json.dumps(self.acknowledgements))
            if self.fault == "lost_reply":
                self.fault = ""
                await context.abort(grpc.StatusCode.UNAVAILABLE, "Reply lost after commit")
            return response

    server = grpc.aio.server()
    rpc.add_MatchResultsServiceServicer_to_server(FaultInjectingHandler(), server)
    port = server.add_insecure_port("127.0.0.1:0")
    assert port
    await server.start()
    print(f"127.0.0.1:{port}", flush=True)
    try:
        await asyncio.to_thread(sys.stdin.readline)
    finally:
        await server.stop(0)
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
