"""Проверка необязательных маркеров и коллизий имён модулей и пакетов."""

from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    initializers = [
        path
        for directory in ("packages", "apps", "tests", "tools")
        for path in (root / directory).rglob("__init__.py")
    ]
    nonempty = [path for path in initializers if path.stat().st_size != 0]
    if nonempty:
        names = "\n".join(str(path.relative_to(root)) for path in nonempty)
        raise SystemExit(f"Nonempty package initializers:\n{names}")
    source_files = [
        path
        for source in (
            root / "packages/game_core/src",
            root / "apps/game_server/src",
            root / "packages/rpc_contracts/src",
        )
        for path in source.rglob("*.py")
    ]
    collisions = [
        path
        for path in source_files
        if path.name != "__init__.py" and path.with_suffix("").is_dir()
    ]
    if collisions:
        names = "\n".join(str(path.relative_to(root)) for path in collisions)
        raise SystemExit(f"Module/package collisions:\n{names}")
    print(
        f"Package layout OK: {len(initializers)} optional package markers; "
        "no module/package collisions."
    )


if __name__ == "__main__":
    main()
