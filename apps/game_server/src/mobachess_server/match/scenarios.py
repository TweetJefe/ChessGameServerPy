"""Явные локальные составы для проверки игры без сетевого драфта."""

from collections.abc import Callable
from time import monotonic_ns

from mobachess_core.core.game import Game
from mobachess_core.state.models import Body, GameMode, Piece, Position, Side

from ..settings import Settings


def create_game(settings: Settings, clock: Callable[[], int] | None = None) -> Game:
    clock = clock or monotonic_ns
    if settings.game_setup == "draft":
        raise ValueError("Online draft must finish before creating Game")
    if settings.game_setup == "final_five_demo":
        if not settings.local_mode:
            raise ValueError("Hero demo is only available in explicit local mode")
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(
                    3,
                    Side.WHITE,
                    Body.BISHOP,
                    Position(2, 2),
                    hero_id="GINSENG",
                    ultimate_charge=2,
                    starting_color=0,  # Prepared tactical demo, not a fresh match.
                ),
                Piece(4, Side.WHITE, Body.PAWN, Position(1, 3), hero_id="STRIX", ultimate_charge=2),
                Piece(5, Side.WHITE, Body.ROOK, Position(3, 0), hero_id="SHIVA", ultimate_charge=2),
                Piece(
                    6,
                    Side.BLACK,
                    Body.KNIGHT,
                    Position(5, 5),
                    hero_id="CLOWNGANGER",
                    ultimate_charge=1,
                ),
                Piece(
                    7,
                    Side.BLACK,
                    Body.PAWN,
                    Position(5, 6),
                    hero_id="SUN_WUKONG",
                    ultimate_charge=1,
                ),
                Piece(8, Side.BLACK, Body.PAWN, Position(6, 5)),
                Piece(9, Side.WHITE, Body.PAWN, Position(3, 6)),
            ),
            mode=GameMode.MOBA,
            seconds=settings.seconds,
            clock=clock,
        )
    if settings.game_setup == "life_trio_demo":
        if not settings.local_mode:
            raise ValueError("Hero demo is only available in explicit local mode")
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(
                    3, Side.WHITE, Body.KNIGHT, Position(2, 2), hero_id="PHOENIX", ultimate_charge=1
                ),
                Piece(4, Side.WHITE, Body.ROOK, Position(3, 0), hero_id="IZBA", ultimate_charge=2),
                Piece(5, Side.BLACK, Body.PAWN, Position(5, 5), hero_id="LESHY", ultimate_charge=2),
                Piece(6, Side.BLACK, Body.PAWN, Position(5, 4)),
                Piece(7, Side.WHITE, Body.PAWN, Position(5, 6)),
                Piece(8, Side.BLACK, Body.PAWN, Position(4, 3)),
                Piece(9, Side.BLACK, Body.PAWN, Position(4, 4)),
            ),
            mode=GameMode.MOBA,
            seconds=settings.seconds,
            clock=clock,
        )
    if settings.game_setup == "terrain_trio_demo":
        if not settings.local_mode:
            raise ValueError("Hero demo is only available in explicit local mode")
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 7)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(
                    3, Side.WHITE, Body.KNIGHT, Position(3, 3), hero_id="FAUN", ultimate_charge=2
                ),
                Piece(
                    4,
                    Side.WHITE,
                    Body.KNIGHT,
                    Position(1, 1),
                    hero_id="BOLOTNIK",
                    ultimate_charge=2,
                ),
                Piece(
                    5, Side.BLACK, Body.PAWN, Position(6, 5), hero_id="MOLEMINER", ultimate_charge=2
                ),
                Piece(6, Side.WHITE, Body.PAWN, Position(5, 6)),
                Piece(7, Side.WHITE, Body.ROOK, Position(0, 5)),
                Piece(8, Side.BLACK, Body.ROOK, Position(7, 0)),
                Piece(9, Side.BLACK, Body.BISHOP, Position(4, 2)),
            ),
            mode=GameMode.MOBA,
            seconds=settings.seconds,
            clock=clock,
        )
    if settings.game_setup == "next_three_heroes_demo":
        if not settings.local_mode:
            raise ValueError("Hero demo is only available in explicit local mode")
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(3, Side.WHITE, Body.ROOK, Position(4, 2), hero_id="ZEUS", ultimate_charge=2),
                Piece(
                    4,
                    Side.WHITE,
                    Body.PAWN,
                    Position(1, 1),
                    hero_id="CHRONOMLIN",
                    ultimate_charge=1,
                ),
                Piece(
                    5,
                    Side.BLACK,
                    Body.BISHOP,
                    Position(3, 5),
                    hero_id="KIKIMORA",
                    ultimate_charge=2,
                ),
                Piece(6, Side.WHITE, Body.ROOK, Position(4, 1)),
                Piece(7, Side.BLACK, Body.PAWN, Position(6, 1)),
                Piece(8, Side.WHITE, Body.PAWN, Position(1, 3)),
                Piece(9, Side.WHITE, Body.KNIGHT, Position(0, 2)),
                Piece(10, Side.WHITE, Body.PAWN, Position(2, 4)),
            ),
            mode=GameMode.MOBA,
            seconds=settings.seconds,
            clock=clock,
        )
    if settings.game_setup == "three_heroes_demo":
        if not settings.local_mode:
            raise ValueError("Hero demo is only available in explicit local mode")
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(1, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(6, 7)),
                Piece(
                    3,
                    Side.WHITE,
                    Body.BISHOP,
                    Position(2, 2),
                    hero_id="LUMESHARD",
                    ultimate_charge=2,
                ),
                Piece(
                    4,
                    Side.BLACK,
                    Body.PAWN,
                    Position(6, 4),
                    hero_id="BOUNTY_CROW",
                    ultimate_charge=2,
                ),
                Piece(
                    5, Side.BLACK, Body.BISHOP, Position(3, 3), hero_id="ARES", ultimate_charge=1
                ),
                Piece(6, Side.WHITE, Body.ROOK, Position(0, 6)),
                Piece(7, Side.BLACK, Body.PAWN, Position(2, 5)),
                Piece(8, Side.BLACK, Body.PAWN, Position(2, 6)),
            ),
            mode=GameMode.MOBA,
            seconds=settings.seconds,
            clock=clock,
        )
    if settings.game_setup == "ebisu_demo":
        if not settings.local_mode:
            raise ValueError("Ebisu demo is only available in explicit local mode")
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.WHITE, Body.ROOK, Position(3, 3), hero_id="PUDGE", ultimate_charge=2),
                Piece(3, Side.WHITE, Body.BISHOP, Position(3, 2)),
                Piece(4, Side.BLACK, Body.PAWN, Position(3, 5)),
                Piece(5, Side.BLACK, Body.KING, Position(7, 7)),
            ),
            mode=GameMode.MOBA,
            seconds=settings.seconds,
            clock=clock,
        )
    assignments = None
    if settings.game_setup == "ebisu":
        assignments = {Position(0, 0): "PUDGE"}
    elif settings.game_setup == "heroes":
        assignments = {
            Position(0, 0): "PUDGE",
            Position(0, 2): "LUMESHARD",
            Position(6, 1): "BOUNTY_CROW",
            Position(7, 5): "ARES",
            Position(7, 0): "ZEUS",
            Position(1, 1): "CHRONOMLIN",
            Position(7, 2): "KIKIMORA",
            Position(0, 1): "FAUN",
            Position(0, 6): "BOLOTNIK",
            Position(6, 6): "MOLEMINER",
            Position(0, 7): "IZBA",
            Position(7, 1): "PHOENIX",
            Position(6, 0): "LESHY",
            Position(0, 5): "GINSENG",
            Position(7, 6): "CLOWNGANGER",
            Position(1, 2): "SUN_WUKONG",
            Position(1, 3): "STRIX",
            Position(7, 7): "SHIVA",
        }
    return Game(
        mode=GameMode.MOBA, seconds=settings.seconds, clock=clock, hero_assignments=assignments
    )
