from mobachess_core.state.models import Position, Side
from mobachess_server.match.scenarios import create_game
from mobachess_server.settings import Settings


def illusion_game():
    game = create_game(Settings(local_mode=True, game_setup="final_five_demo"), clock=lambda: 0)
    white, black = Side.WHITE, Side.BLACK

    def cast(side, piece, ability, target=None, destination=None, borrowed=False):
        assert game.cast(side, piece, ability, target, destination, borrowed).accepted

    def move(side, piece, row, column):
        assert game.move(side, piece, Position(row, column)).accepted

    def end(side):
        assert game.end_turn(side).accepted

    cast(white, 3, "DISPLACE", Position(1, 3), Position(2, 3))
    move(white, 1, 1, 0)
    end(white)
    cast(black, 7, "sunwukong.shapeshift")
    move(black, 2, 7, 6)
    end(black)
    cast(white, 3, "COPY_SPELL", Position(5, 6))
    move(white, 4, 3, 3)
    end(white)
    cast(black, 6, "BOX", Position(6, 5))
    move(black, 2, 6, 7)
    end(black)
    cast(white, 3, "sunwukong.shapeshift", borrowed=True)
    move(white, 1, 0, 0)
    end(white)
    cast(black, 6, "ILLUSION", Position(7, 6), Position(3, 6))
    return game
