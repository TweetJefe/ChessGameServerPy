from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_room_checkpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOBACHESS_ROOM_DIRECTORY", str(tmp_path / "room-checkpoints"))
