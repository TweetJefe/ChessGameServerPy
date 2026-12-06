from pathlib import Path
from typing import Any

from mobachess_server.app import create_app
from mobachess_server.settings import Settings


def setup(tmp_path: Path, now: list[int]) -> Any:
    return create_app(
        Settings(
            local_mode=True,
            tick_seconds=1,
            max_messages_per_second=1000,
            draft_directory=tmp_path / "drafts",
            result_directory=tmp_path / "results",
        ),
        clock=lambda: now[0],
    )


def settings(tmp: Path, setup: str = "ordinary") -> Settings:
    return Settings(
        local_mode=True,
        game_setup=setup,
        tick_seconds=1,
        max_messages_per_second=1000,
        result_directory=tmp / "results",
        draft_directory=tmp / "drafts",
        room_directory=tmp / "rooms",
    )  # type: ignore[arg-type]
