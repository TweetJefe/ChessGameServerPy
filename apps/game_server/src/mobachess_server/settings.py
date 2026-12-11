from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MOBACHESS_")
    local_mode: bool = False
    game_setup: Literal[
        "draft",
        "ordinary",
        "ebisu",
        "ebisu_demo",
        "heroes",
        "three_heroes_demo",
        "next_three_heroes_demo",
        "terrain_trio_demo",
        "life_trio_demo",
        "final_five_demo",
    ] = "draft"
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)
    seconds: int = Field(default=1200, ge=1, le=86400)
    tick_seconds: float = Field(default=0.2, ge=0.01, le=1)
    auth_timeout: float = Field(default=5, ge=0.1, le=30)
    max_message_bytes: int = Field(default=16384, ge=256, le=1048576)
    outgoing_queue_size: int = Field(default=64, ge=4, le=1024)
    command_cache_size: int = Field(default=4096, ge=8, le=65536)
    max_messages_per_second: int = Field(default=30, ge=1, le=1000)
    result_directory: Path = Path(".local/results")
    draft_directory: Path = Path(".local/drafts")
    room_directory: Path = Path(".local/rooms")
    tls_certificate: Path | None = None
    tls_key: Path | None = None
    # Backend delivery is opt-in. The local game remains independently usable.
    backend_target: str | None = Field(default=None, min_length=1)
    backend_token: SecretStr | None = Field(default=None, repr=False)
    backend_ca_file: Path | None = None
    backend_insecure_local: bool = False
    backend_deadline: float = Field(default=5, gt=0, le=60)
    backend_retry_initial: float = Field(default=1, ge=0.01, le=60)
    backend_retry_max: float = Field(default=60, ge=0.01, le=3600)
    backend_poll_seconds: float = Field(default=0.25, ge=0.01, le=10)
    balance_version: str | None = Field(default=None, min_length=1, max_length=128)
    local_player_ids: dict[str, UUID] = Field(default_factory=dict)

    @model_validator(mode="after")
    def backend_configuration(self) -> "Settings":
        if self.backend_retry_max < self.backend_retry_initial:
            raise ValueError("backend_retry_max must be at least backend_retry_initial")
        if self.local_player_ids and (
            set(self.local_player_ids) != {"alice", "bob"}
            or len(set(self.local_player_ids.values())) != 2
        ):
            raise ValueError("local_player_ids must map alice and bob to different backend UUIDs")
        if self.backend_target:
            token = self.backend_token.get_secret_value() if self.backend_token else ""
            if len(token) < 32 or any(not 33 <= ord(char) <= 126 for char in token):
                raise ValueError(
                    "Backend service token must contain at least 32 visible ASCII chars"
                )
            if self.game_setup != "draft":
                raise ValueError("Backend delivery supports the full draft setup; demos stay local")
            if self.balance_version is None or any(c.isspace() for c in self.balance_version):
                raise ValueError("Set the immutable balance_version before enabling delivery")
        return self
