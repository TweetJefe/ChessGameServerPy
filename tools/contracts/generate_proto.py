"""Generate RPC modules without editing generated output.

Run with grpcio-tools==1.86.0. --check-source checks the upstream bytes only.
"""

import argparse
import hashlib
import importlib.metadata
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Backend source-of-truth .proto")
    parser.add_argument("--check-source", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    proto_root = root / "contracts/proto"
    relative = "mobachess_rpc/v1/match_results.proto"
    source = proto_root / relative
    if args.check_source and args.source is None:
        parser.error("--check-source requires --source")
    if args.source is not None and source.read_bytes() != args.source.read_bytes():
        parser.error("Vendored contract differs from backend source")
    print("Contract SHA256:", hashlib.sha256(source.read_bytes()).hexdigest())
    if args.check_source:
        return
    if importlib.metadata.version("grpcio-tools") != "1.86.0":
        parser.error("Generation requires grpcio-tools==1.86.0")
    import grpc_tools
    from grpc_tools import protoc

    output = root / "packages/rpc_contracts/src"
    status = protoc.main(
        [
            "grpc_tools.protoc",
            f"-I{proto_root}",
            f"-I{Path(grpc_tools.__file__).parent / '_proto'}",
            f"--python_out={output}",
            f"--pyi_out={output}",
            f"--grpc_python_out={output}",
            str(source),
        ]
    )
    if status:
        raise SystemExit(status)


if __name__ == "__main__":
    main()
