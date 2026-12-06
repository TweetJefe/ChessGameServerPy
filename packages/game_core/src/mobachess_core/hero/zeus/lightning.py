"""Independent immutable lightning pools and their ordered pulse journal."""

from collections.abc import Mapping
from dataclasses import dataclass

from mobachess_core.hero.zeus.rules import ZeusRules
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import REMOVED, Piece, Position


@dataclass(frozen=True, order=True)
class LightningCharge:
    caster_id: int
    target_id: int
    count: int
    expires_after_turn: int


@dataclass(frozen=True)
class LightningPulse:
    caster_id: int
    target_id: int
    turn: int
    square: Position
    kind: str


@dataclass(frozen=True)
class LightningState:
    charges: tuple[LightningCharge, ...] = ()
    pulses: tuple[LightningPulse, ...] = ()

    def __post_init__(self) -> None:
        charges = tuple(sorted(self.charges))
        if len({(c.caster_id, c.target_id) for c in charges}) != len(charges):
            raise ValueError("Duplicate lightning charge")
        if any(
            c.caster_id <= 0 or c.target_id <= 0 or c.count < 1 or c.expires_after_turn < 1
            for c in charges
        ):
            raise ValueError("Invalid lightning charge")
        object.__setattr__(self, "charges", charges)
        object.__setattr__(self, "pulses", tuple(self.pulses))

    def count(self, caster_id: int, target_id: int) -> int:
        return next(
            (c.count for c in self.charges if (c.caster_id, c.target_id) == (caster_id, target_id)),
            0,
        )

    def pulse(self, pulse: LightningPulse, rules: ZeusRules) -> "LightningState":
        charges = list(self.charges)
        if pulse.kind == "HIT":
            count = self.count(pulse.caster_id, pulse.target_id) + 1
            charges = [
                c
                for c in charges
                if (c.caster_id, c.target_id) != (pulse.caster_id, pulse.target_id)
            ]
            charges.append(
                LightningCharge(
                    pulse.caster_id, pulse.target_id, count, pulse.turn + 2 * rules.charge_turns
                )
            )
        elif pulse.kind == "RESET":
            charges = [c for c in charges if c.caster_id != pulse.caster_id]
        elif pulse.kind == "DISCHARGE":
            charges = [
                c
                for c in charges
                if (c.caster_id, c.target_id) != (pulse.caster_id, pulse.target_id)
            ]
        else:
            raise ValueError("Unknown lightning pulse")
        return LightningState(tuple(charges), self.pulses + (pulse,))

    def expire(self, turn: int) -> "LightningState":
        return LightningState(
            tuple(c for c in self.charges if c.expires_after_turn > turn), self.pulses
        )

    def clean(self, pieces: Mapping[int, Piece]) -> "LightningState":
        return LightningState(
            tuple(
                c
                for c in self.charges
                if c.target_id in pieces
                and pieces[c.target_id].status not in REMOVED
                and not pieces[c.target_id].potted
            ),
            self.pulses,
        )


LIGHTNING = MechanicKey("lightning", LightningState, LightningState())
