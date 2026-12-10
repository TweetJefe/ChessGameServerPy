from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.bolotnik.rules import BolotnikRules
from mobachess_core.hero.bolotnik.terrain import TERRAIN, MudCell, TerrainState
from mobachess_core.hero.bolotnik.volley import BOLOTNIK_VOLLEY
from mobachess_core.hero.bolotnik.volley_reaction import VolleyLanding
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.items.state import ITEMS
from mobachess_core.state.models import Body, GameEvent, PieceStatus, Position


@dataclass(frozen=True, init=False)
class BolotnikHero(ResourceHero):
    rules: BolotnikRules = BolotnikRules()

    def __init__(self, rules: BolotnikRules = BolotnikRules()) -> None:
        super().__init__(
            "BOLOTNIK",
            Body.KNIGHT,
            "MUD",
            rules.mud_cooldown,
            rules.ultimate_captures,
            "AMBUSH",
        )
        object.__setattr__(self, "rules", rules)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        assert actor.position is not None
        board = {p.position: p for p in context.pieces.values() if p.position is not None}
        if request.ability_id == "AMBUSH" and self.rules.random_ambush:
            radius = context.spell_range(actor, self.rules.ultimate_radius)
            occupied = dict(context.mechanics.get(TERRAIN).cells)
            branches = context.mechanics.get(ITEMS).obstacles()
            candidates = tuple(
                Position(row, column)
                for row in range(
                    max(0, actor.position.row - radius), min(7, actor.position.row + radius) + 1
                )
                for column in range(
                    max(0, actor.position.column - radius),
                    min(7, actor.position.column + radius) + 1,
                )
                if Position(row, column) != actor.position
                and Position(row, column) not in branches
                and (
                    Position(row, column) not in board
                    or board[Position(row, column)].body is not Body.KING
                )
                and (
                    Position(row, column) not in occupied
                    or occupied[Position(row, column)].owner_id == actor.id
                )
            )
            if len(candidates) < 3:
                return HeroEffect("NO_ABILITY_TARGETS")
            destinations, state = context.mechanics.get(BOLOTNIK_VOLLEY).choose(candidates)
            return HeroEffect(
                cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
                mechanics=context.mechanics.with_state(BOLOTNIK_VOLLEY, state),
                events=(
                    GameEvent(
                        0,
                        "ABILITY_EFFECT",
                        0,
                        actor.id,
                        from_position=actor.position,
                        to_position=actor.position,
                        ability_id="AMBUSH",
                        effect_type="bolotnik.volley",
                        effect_attributes=(
                            ("origin", f"{actor.position.row},{actor.position.column}"),
                            ("destinations", ";".join(f"{p.row},{p.column}" for p in destinations)),
                            ("volley_sequence", str(state.cast_sequence)),
                        ),
                    ),
                ),
                ordered_steps=tuple(
                    VolleyLanding(
                        actor.id,
                        destination,
                        context.turn_number + 2 * self.rules.mud_turns,
                        index,
                        state.cast_sequence,
                    )
                    for index, destination in enumerate(destinations)
                ),
            )
        if request.ability_id == "MUD":
            assert request.target is not None
            target = board.get(request.target)
            if target and target.body is Body.KING:
                return HeroEffect("KING_IMMUNE")
            if target and target.side is not actor.side:
                return HeroEffect("INVALID_ABILITY_TARGET")
            if max(
                abs(request.target.row - actor.position.row),
                abs(request.target.column - actor.position.column),
            ) > context.spell_range(actor, 4):
                return HeroEffect("ABILITY_OUT_OF_RANGE")
            footprint: tuple[Position, ...] = (request.target,)
            cost = AbilityCost(cooldown=self.rules.mud_cooldown)
        else:
            footprint = tuple(
                Position(actor.position.row, c)
                for c in range(
                    max(0, actor.position.column - 1),
                    min(7, actor.position.column + 1) + 1,
                )
            )
            cost = AbilityCost(ultimate_charge=self.rules.ultimate_captures)
        cells = dict(context.mechanics.get(TERRAIN).cells)
        for square in footprint:
            if square in board and board[square].body is Body.KING:
                return HeroEffect("KING_IMMUNE")
            if square in cells and cells[square].owner_id != actor.id:
                return HeroEffect("TERRAIN_OCCUPIED")
        for square in footprint:
            cells[square] = MudCell(
                actor.id,
                request.ability_id,
                context.turn_number + 2 * self.rules.mud_turns
                if request.ability_id == "MUD"
                else 0,
            )
        updates = (
            (replace(actor, position=None, status=PieceStatus.HIDDEN_BOG),)
            if request.ability_id == "AMBUSH"
            else ()
        )
        immediate = next(
            (
                board[s].id
                for s in footprint
                if s in board and board[s].side is not actor.side and not board[s].potted
            ),
            None,
        )
        return HeroEffect(
            updates=updates,
            cost=cost,
            mechanics=context.mechanics.with_state(
                TERRAIN, TerrainState(tuple(sorted(cells.items())))
            ),
            entries=() if immediate is None else (immediate,),
        )
