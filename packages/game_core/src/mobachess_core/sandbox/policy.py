"""Persistable training policy; normal games use the disabled default."""

from dataclasses import dataclass

from mobachess_core.mechanic.storage import MechanicKey


@dataclass(frozen=True)
class SandboxPolicy:
    enabled: bool = False


SANDBOX = MechanicKey("sandbox", SandboxPolicy, SandboxPolicy())
