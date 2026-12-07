"""Pure ordinary chess previews, shared by commands and legal move queries."""

from dataclasses import dataclass, replace

from mobachess_core.state.models import Body, Piece, Position, Side

Board = dict[Position, Piece]
Rights = frozenset[tuple[Side, bool]]
PROMOTIONS = (Body.QUEEN, Body.ROOK, Body.BISHOP, Body.KNIGHT)


def inside(square: Position) -> bool:
    return isinstance(square, Position) and 0 <= square.row < 8 and 0 <= square.column < 8


def home(side: Side) -> int:
    return 0 if side is Side.WHITE else 7


def blocks_path(
    source: Position, target: Position, body: Body, obstacles: frozenset[Position]
) -> bool:
    dr, dc = target.row - source.row, target.column - source.column
    if body in (Body.KNIGHT, Body.ARCHBISHOP) and (abs(dr), abs(dc)) in ((1, 2), (2, 1)):
        r = (dr > 0) - (dr < 0) if abs(dr) == 2 else 0
        c = (dc > 0) - (dc < 0) if abs(dc) == 2 else 0
        return any(Position(source.row + r * n, source.column + c * n) in obstacles for n in (1, 2))
    if dr and dc and abs(dr) != abs(dc):
        return False
    return any(
        Position(
            source.row + ((dr > 0) - (dr < 0)) * n,
            source.column + ((dc > 0) - (dc < 0)) * n,
        )
        in obstacles
        for n in range(1, max(abs(dr), abs(dc)))
    )


def blocks_passage(
    source: Position, target: Position, body: Body, obstacles: frozenset[Position]
) -> bool:
    leap = body in (Body.KNIGHT, Body.ARCHBISHOP) and (
        abs(target.row - source.row),
        abs(target.column - source.column),
    ) in ((1, 2), (2, 1))
    return not leap and blocks_path(source, target, body, obstacles)


def attacked(
    board: Board,
    square: Position,
    by: Side,
    obstacles: frozenset[Position] = frozenset(),
    disabled: frozenset[int] = frozenset(),
    passage: frozenset[Position] = frozenset(),
) -> bool:
    for piece in board.values():
        if (
            piece.id in disabled
            or piece.position is None
            or piece.side is not by
            or piece.blind_turns
            or piece.stunned_through_turn
            or piece.potted
            or piece.boxed_through_turn
        ):
            continue
        if blocks_path(piece.position, square, piece.body, obstacles) or blocks_passage(
            piece.position, square, piece.body, passage
        ):
            continue
        dr = square.row - piece.position.row
        dc = square.column - piece.position.column
        if piece.body is Body.PAWN:
            if dr == (1 if by is Side.WHITE else -1) and abs(dc) == 1:
                return True
        elif piece.body is Body.KNIGHT:
            if (abs(dr), abs(dc)) in ((1, 2), (2, 1)):
                return True
        elif piece.body is Body.ARCHBISHOP:
            if (
                (abs(dr), abs(dc)) in ((1, 2), (2, 1))
                or abs(dr) == abs(dc)
                and dr != 0
                and clear(board, piece.position, square)
            ):
                return True
        elif piece.body is Body.KING:
            if max(abs(dr), abs(dc)) == 1:
                return True
        elif ray_geometry(piece.body, dr, dc) and clear(board, piece.position, square):
            return True
    return False


def in_check(
    board: Board,
    side: Side,
    obstacles: frozenset[Position] = frozenset(),
    disabled: frozenset[int] = frozenset(),
    passage: frozenset[Position] = frozenset(),
) -> bool:
    return any(
        attacked(board, p.position, side.opponent, obstacles, disabled, passage)
        for p in board.values()
        if p.side is side
        and p.body is Body.KING
        and p.position is not None
        and not p.boxed_through_turn
    )


def ray_geometry(body: Body, dr: int, dc: int) -> bool:
    if dr == dc == 0:
        return False
    straight = dr == 0 or dc == 0
    diagonal = abs(dr) == abs(dc)
    return (
        (body is Body.ROOK and straight)
        or (body in (Body.BISHOP, Body.ARCHBISHOP) and diagonal)
        or (body is Body.QUEEN and (straight or diagonal))
    )


def clear(board: Board, source: Position, target: Position) -> bool:
    dr = (target.row > source.row) - (target.row < source.row)
    dc = (target.column > source.column) - (target.column < source.column)
    square = Position(source.row + dr, source.column + dc)
    while square != target:
        if square in board:
            return False
        square = Position(square.row + dr, square.column + dc)
    return True


@dataclass(frozen=True)
class Preview:
    code: str
    board: Board | None = None
    rights: Rights = frozenset()
    ep: Position | None = None
    capture: bool = False


def preview(
    board: Board,
    rights: Rights,
    ep: Position | None,
    side: Side,
    piece: Piece | None,
    target: Position,
    promotion: Body | None,
    check_safety: bool = True,
    obstacles: frozenset[Position] = frozenset(),
    attack_obstacles: frozenset[Position] = frozenset(),
    passage: frozenset[Position] = frozenset(),
    attack_disabled: frozenset[int] = frozenset(),
    attack_passage: frozenset[Position] = frozenset(),
) -> Preview:
    def reject(code: str) -> Preview:
        return Preview(code)

    if not inside(target):
        return reject("OUT_OF_BOUNDS")
    if piece is not None and piece.position == target:
        return reject("SAME_SQUARE")
    if piece is None:
        return reject("EMPTY_SOURCE")
    if piece.side is not side:
        return reject("WRONG_FIGURE_COLOR")
    victim = board.get(target)
    if victim is not None and victim.side is side:
        return reject("OWN_PIECE_AT_TARGET")
    if victim is not None and victim.body is Body.KING:
        return reject("KING_CAPTURE_NOT_ALLOWED")
    source = piece.position
    if source is None:
        return reject("EMPTY_SOURCE")
    dr, dc = target.row - source.row, target.column - source.column
    castle = False
    capture_square = target
    legal = False
    if piece.boxed_through_turn:
        if victim is not None:
            return reject("BOXED")
        legal = max(abs(dr), abs(dc)) == 1
        if piece.body is Body.KING and any(
            p.body is Body.KING
            and p.side is not side
            and p.position is not None
            and max(abs(target.row - p.position.row), abs(target.column - p.position.column)) <= 1
            for p in board.values()
        ):
            return reject("KING_IN_CHECK")
    elif piece.body is Body.PAWN:
        direction = 1 if side is Side.WHITE else -1
        legal = (
            dc == 0
            and victim is None
            and (
                dr == direction
                or (
                    source.row == (1 if side is Side.WHITE else 6)
                    and dr == 2 * direction
                    and Position(source.row + direction, source.column) not in board
                )
            )
        )
        if dr == direction and abs(dc) == 1:
            legal = victim is not None
            if victim is None and target == ep and source.row == (4 if side is Side.WHITE else 3):
                capture_square = Position(source.row, target.column)
                taken = board.get(capture_square)
                legal = (
                    taken is not None and taken.body is Body.PAWN and taken.side is side.opponent
                )
    elif piece.body is Body.KNIGHT:
        legal = (abs(dr), abs(dc)) in ((1, 2), (2, 1))
    elif piece.body is Body.ARCHBISHOP:
        legal = (
            (abs(dr), abs(dc)) in ((1, 2), (2, 1))
            or ray_geometry(piece.body, dr, dc)
            and clear(board, source, target)
        )
    elif piece.body is Body.KING:
        legal = max(abs(dr), abs(dc)) == 1
        castle = source == Position(home(side), 4) and dr == 0 and target.column in (2, 6)
        if castle:
            king_side = target.column == 6
            rook = board.get(Position(home(side), 7 if king_side else 0))
            legal = (
                (side, king_side) in rights
                and rook is not None
                and rook.side is side
                and rook.body is Body.ROOK
                and not rook.boxed_through_turn
                and all(
                    Position(home(side), c) not in board
                    for c in (range(5, 7) if king_side else range(1, 4))
                )
            )
    else:
        legal = ray_geometry(piece.body, dr, dc) and clear(board, source, target)
    if not legal:
        return reject("ILLEGAL_MOVEMENT")
    if blocks_passage(source, target, piece.body, passage):
        return reject("ABILITY_BLOCKED")
    if blocks_path(source, target, piece.body, obstacles):
        return reject("MUD_BLOCKED")
    if piece.body is Body.KING and target in obstacles:
        return reject("KING_IMMUNE")
    if castle and blocks_path(
        Position(home(side), 7 if dc > 0 else 0),
        Position(home(side), 5 if dc > 0 else 3),
        Body.ROOK,
        obstacles,
    ):
        return reject("MUD_BLOCKED")
    promotes = piece.body is Body.PAWN and target.row == (7 if side is Side.WHITE else 0)
    if promotes and promotion is None:
        return reject("PROMOTION_REQUIRED")
    if promotion is not None and (not promotes or promotion not in PROMOTIONS):
        return reject("INVALID_PROMOTION")
    if castle:
        if in_check(board, side, attack_obstacles, attack_disabled, attack_passage):
            return reject("KING_IN_CHECK")
        transit = Position(source.row, source.column + (1 if dc > 0 else -1))
        through = dict(board)
        del through[source]
        through[transit] = replace(piece, position=transit)
        if in_check(through, side, attack_obstacles, attack_disabled, attack_passage):
            return reject("KING_IN_CHECK")
    next_board = dict(board)
    del next_board[source]
    captured = next_board.pop(capture_square, None)
    next_board[target] = replace(piece, position=target, body=promotion or piece.body)
    if castle:
        rook_source = Position(home(side), 7 if dc > 0 else 0)
        rook_target = Position(home(side), 5 if dc > 0 else 3)
        next_board[rook_target] = replace(next_board.pop(rook_source), position=rook_target)
    if check_safety and in_check(
        next_board, side, attack_obstacles, attack_disabled, attack_passage
    ):
        return reject("KING_IN_CHECK")
    next_rights = set(rights)
    for changed in (piece, captured):
        if changed is None or changed.position is None:
            continue
        if changed.body is Body.KING:
            next_rights.discard((changed.side, True))
            next_rights.discard((changed.side, False))
        if changed.body is Body.ROOK and changed.position.row == home(changed.side):
            if changed.position.column in (0, 7):
                next_rights.discard((changed.side, changed.position.column == 7))
    next_ep = (
        Position((source.row + target.row) // 2, source.column)
        if (piece.body is Body.PAWN and abs(dr) == 2)
        else None
    )
    return Preview("SUCCESS", next_board, frozenset(next_rights), next_ep, captured is not None)


def can_mate(board: Board, side: Side) -> bool:
    own = [p for p in board.values() if p.side is side and p.body is not Body.KING]
    others = [p for p in board.values() if p.side is side.opponent and p.body is not Body.KING]
    if any(p.body in (Body.PAWN, Body.ROOK, Body.QUEEN) for p in own):
        return True
    knights = sum(p.body is Body.KNIGHT for p in own)
    bishops = sum(p.body is Body.BISHOP for p in own)
    if knights:
        return knights > 1 or bishops > 0 or any(p.body is not Body.QUEEN for p in others)
    if bishops:
        colors = {
            (p.position.row + p.position.column) % 2
            for p in own + others
            if p.body is Body.BISHOP and p.position is not None
        }
        return len(colors) == 2 or any(p.body in (Body.PAWN, Body.KNIGHT) for p in own + others)
    return False
