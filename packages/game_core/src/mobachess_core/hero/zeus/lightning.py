"""Independent immutable lightning pools and their ordered pulse journal."""

from collections.abc import Mapping
from dataclasses import dataclass, replace

from mobachess_core.hero.zeus.rules import ZeusRules
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import REMOVED, Piece, Position


@dataclass(frozen=True, order=True)
class LightningCharge:
    caster_id: int
    target_id: int
    count: int
    expires_after_turn: int


@dataclass(frozen=True, order=True)
class PermanentLightningCharge:
    caster_id: int
    target_id: int
    count: int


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
    permanent: tuple[PermanentLightningCharge, ...] = ()
    temporary: tuple[LightningCharge, ...] = ()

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
        permanent = tuple(sorted(self.permanent))
        if len({(c.caster_id, c.target_id) for c in permanent}) != len(permanent):
            raise ValueError("Duplicate permanent lightning charge")
        if any(c.caster_id <= 0 or c.target_id <= 0 or c.count < 1 for c in permanent):
            raise ValueError("Invalid permanent lightning charge")
        temporary = tuple(sorted(self.temporary))
        if any(
            c.caster_id <= 0 or c.target_id <= 0 or c.count < 1 or c.expires_after_turn < 1
            for c in temporary
        ):
            raise ValueError("Invalid temporary lightning grant")
        object.__setattr__(self, "permanent", permanent)
        object.__setattr__(self, "temporary", temporary)

    def _all(self) -> tuple[LightningCharge | PermanentLightningCharge, ...]:
        return (*self.charges, *self.permanent, *self.temporary)

    def count(self, caster_id: int, target_id: int) -> int:
        return sum(
            c.count for c in self._all() if (c.caster_id, c.target_id) == (caster_id, target_id)
        )

    def aggregate_charges(self) -> tuple[LightningCharge, ...]:
        pairs = sorted({(c.caster_id, c.target_id) for c in self._all()})
        return tuple(
            LightningCharge(
                caster,
                target,
                self.count(caster, target),
                min(
                    (
                        c.expires_after_turn
                        for c in (*self.charges, *self.temporary)
                        if (c.caster_id, c.target_id) == (caster, target)
                    ),
                    default=0,
                ),
            )
            for caster, target in pairs
        )

    def remove_target(self, target_id: int, caster_id: int | None = None) -> "LightningState":
        def keep(c: LightningCharge | PermanentLightningCharge) -> bool:
            return c.target_id != target_id or caster_id is not None and c.caster_id != caster_id

        return replace(
            self,
            charges=tuple(c for c in self.charges if keep(c)),
            permanent=tuple(c for c in self.permanent if keep(c)),
            temporary=tuple(c for c in self.temporary if keep(c)),
        )

    def grant_temporary(self, pulse: LightningPulse, rules: ZeusRules) -> "LightningState":
        """One independent +2 grant; later casts never extend an earlier expiry."""
        return replace(
            self,
            temporary=(
                *self.temporary,
                LightningCharge(
                    pulse.caster_id,
                    pulse.target_id,
                    2,
                    pulse.turn + 2 * rules.charge_turns,
                ),
            ),
            pulses=(*self.pulses, pulse),
        )

    def pulse(self, pulse: LightningPulse, rules: ZeusRules) -> "LightningState":
        if rules.permanent_charges:
            if pulse.kind == "HIT":
                permanent = list(self.permanent)
                count = (
                    sum(
                        c.count
                        for c in permanent
                        if (c.caster_id, c.target_id) == (pulse.caster_id, pulse.target_id)
                    )
                    + 1
                )
                permanent = [
                    c
                    for c in permanent
                    if (c.caster_id, c.target_id) != (pulse.caster_id, pulse.target_id)
                ]
                permanent.append(PermanentLightningCharge(pulse.caster_id, pulse.target_id, count))
                return replace(self, permanent=tuple(permanent), pulses=(*self.pulses, pulse))
            if pulse.kind == "DISCHARGE":
                return replace(
                    self.remove_target(pulse.target_id, pulse.caster_id),
                    pulses=(*self.pulses, pulse),
                )
            if pulse.kind == "RESET":
                return replace(
                    self,
                    charges=tuple(c for c in self.charges if c.caster_id != pulse.caster_id),
                    permanent=tuple(c for c in self.permanent if c.caster_id != pulse.caster_id),
                    temporary=tuple(c for c in self.temporary if c.caster_id != pulse.caster_id),
                    pulses=(*self.pulses, pulse),
                )
            raise ValueError("Unknown lightning pulse")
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
        return replace(self, charges=tuple(charges), pulses=self.pulses + (pulse,))

    def expire(self, turn: int) -> "LightningState":
        return replace(
            self,
            charges=tuple(c for c in self.charges if c.expires_after_turn > turn),
            temporary=tuple(c for c in self.temporary if c.expires_after_turn > turn),
        )

    def clean(self, pieces: Mapping[int, Piece]) -> "LightningState":
        def keep(c: LightningCharge | PermanentLightningCharge) -> bool:
            return (
                c.target_id in pieces
                and pieces[c.target_id].status not in REMOVED
                and not pieces[c.target_id].potted
            )

        return replace(
            self,
            charges=tuple(c for c in self.charges if keep(c)),
            permanent=tuple(c for c in self.permanent if keep(c)),
            temporary=tuple(c for c in self.temporary if keep(c)),
        )


LIGHTNING = MechanicKey("lightning", LightningState, LightningState())
