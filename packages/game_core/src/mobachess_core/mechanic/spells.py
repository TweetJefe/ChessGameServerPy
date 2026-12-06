"""Successful spell memory and consumable copies, independent of caster resources."""

from dataclasses import dataclass

from mobachess_core.mechanic.storage import MechanicKey


@dataclass(frozen=True)
class BorrowedAbility:
    ability_id: str
    source_id: int
    copied_turn: int

    def __post_init__(self) -> None:
        if not self.ability_id or self.source_id < 1 or self.copied_turn < 1:
            raise ValueError("Invalid borrowed ability")

    def ready(self, turn: int) -> bool:
        return turn >= self.copied_turn + 2


@dataclass(frozen=True)
class SpellState:
    last_used: tuple[tuple[int, str], ...] = ()
    borrowed: tuple[tuple[int, BorrowedAbility], ...] = ()

    def __post_init__(self) -> None:
        for field in ("last_used", "borrowed"):
            entries = tuple((i, value) for i, value in getattr(self, field))
            if len(entries) != len(dict(entries)) or any(i < 1 for i, _ in entries):
                raise ValueError("Invalid spell identities")
            object.__setattr__(self, field, entries)

    def cast(
        self,
        actor: int,
        ability: str,
        borrowed: bool,
        turn: int,
        source: int | None = None,
        copied: str | None = None,
    ) -> "SpellState":
        last, copies = dict(self.last_used), dict(self.borrowed)
        if borrowed:
            stored = copies.pop(actor, None)
            if stored is None or stored.ability_id != ability or not stored.ready(turn):
                raise ValueError("Borrowed cast without ready copy")
        if ability == "COPY_SPELL":
            if source is None or last.get(source) != copied:
                raise ValueError("Copy differs from latest spell")
            if copied is None:
                copies.pop(actor, None)
            else:
                copies[actor] = BorrowedAbility(copied, source, turn)
        last[actor] = ability
        return SpellState(tuple(sorted(last.items())), tuple(sorted(copies.items())))


SPELLS = MechanicKey("spells", SpellState, SpellState())
