"""Authenticated gRPC delivery; only an explicit matching commit ACK succeeds."""

import ipaddress
import math
from pathlib import Path
from uuid import UUID

import grpc
from mobachess_rpc.v1 import match_results_pb2 as pb

from .domain import DeliveryBlocked, DeliveryRetryable, FinalMatchResult
from .grpc_mapper import to_submit_request


def _loopback_target(target: str) -> bool:
    # Accept only literal host:port targets; never arbitrary resolver schemes.
    try:
        host, port = target.rsplit(":", 1)
        if not 0 < int(port) < 65536:
            return False
        host = host.removeprefix("[").removesuffix("]")
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class GrpcResultReporter:
    def __init__(
        self,
        target: str,
        token: str,
        *,
        ca_file: Path | None = None,
        insecure_local: bool = False,
        deadline: float = 5,
    ) -> None:
        if not target or not token or any(ord(c) < 33 or ord(c) > 126 for c in token):
            raise ValueError("A target and printable service token are required")
        if not math.isfinite(deadline) or deadline <= 0:
            raise ValueError("A positive finite deadline is required")
        if insecure_local and not _loopback_target(target):
            raise ValueError("Plaintext gRPC requires an explicit loopback target")
        if insecure_local and ca_file is not None:
            raise ValueError("CA certificates require TLS")
        self._target = target
        self._metadata = (("authorization", f"Bearer {token}"),)
        self._credentials = (
            None
            if insecure_local
            else grpc.ssl_channel_credentials(
                root_certificates=ca_file.read_bytes() if ca_file else None
            )
        )
        self._deadline = deadline
        self._channel: grpc.aio.Channel | None = None
        self._closed = False

    async def report(self, result: FinalMatchResult) -> None:
        request = to_submit_request(result)
        if self._closed:
            raise DeliveryBlocked("REPORTER_CLOSED")
        if self._channel is None:
            self._channel = (
                grpc.aio.insecure_channel(self._target)
                if self._credentials is None
                else grpc.aio.secure_channel(self._target, self._credentials)
            )
        # A typed unary callable avoids importing generated untyped server helpers.
        call = self._channel.unary_unary(
            "/cg_backend.v1.MatchResultsService/SubmitResult",
            request_serializer=pb.SubmitResultRequest.SerializeToString,
            response_deserializer=pb.SubmitResultResponse.FromString,
        )
        try:
            response = await call(request, timeout=self._deadline, metadata=self._metadata)
        except grpc.aio.AioRpcError as error:
            code = error.code()
            if code in {
                grpc.StatusCode.UNAVAILABLE,
                grpc.StatusCode.DEADLINE_EXCEEDED,
                grpc.StatusCode.RESOURCE_EXHAUSTED,
                grpc.StatusCode.ABORTED,
                grpc.StatusCode.INTERNAL,
            }:
                raise DeliveryRetryable(code.name) from error
            raise DeliveryBlocked(code.name) from error
        if response.match_id != str(UUID(result.match_id)) or response.status not in (
            pb.SubmitResultResponse.STORED,
            pb.SubmitResultResponse.ALREADY_STORED,
        ):
            raise DeliveryBlocked("INVALID_ACKNOWLEDGEMENT")

    async def close(self) -> None:
        self._closed = True
        if self._channel is not None:
            await self._channel.close()
