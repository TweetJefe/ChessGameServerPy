import game.core.Game;
import game.core.Player;
import game.heroes.pudge.PudgeRules;
import game.heroes.HeroRules;
import game.moves.MoveResult;
import game.state.*;
import model.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicLong;
import java.util.stream.Collectors;

/** External, headless oracle adapter. Never compiled into the frozen baseline. */
public final class JavaFixtureRunner {
    static AtomicLong time = new AtomicLong();
    static Game game;
    static Position pos(String square) { return new Position(square.charAt(1)-'1', square.charAt(0)-'a'); }
    static String quote(Object value) { return "\"" + value + "\""; }
    static void emit(String name, String operation, String side, String from, String to, MoveResult result) {
        GameSnapshot s = game.getSnapshot();
        String pieces = s.pieces().values().stream().filter(p -> p.position()!=null)
            .sorted(Comparator.comparingLong(PieceState::id)).map(p ->
                "{\"id\":"+p.id()+",\"side\":"+quote(p.color())+",\"body\":"+quote(p.type().getSimpleName().toUpperCase(Locale.ROOT))+
                ",\"row\":"+p.position().getRow()+",\"column\":"+p.position().getColumn()+"}").collect(Collectors.joining(","));
        String action = "{\"op\":"+quote(operation)+",\"side\":"+quote(side)+",\"from\":"+quote(from)+",\"to\":"+quote(to)+",\"time_ns\":"+time.get()+"}";
        String code = result==null ? "null" : quote(((Enum<?>)result).name());
        System.out.println("{\"name\":"+quote(name)+",\"action\":"+action+",\"accepted\":"+(result==null?"null":result.isSuccess())+",\"code\":"+code+
            ",\"state\":{\"version\":"+s.version()+",\"active\":"+quote(s.active())+",\"turn_number\":"+s.turn().number()+",\"move_used\":"+s.turn().moveUsed()+
            ",\"pieces\":["+pieces+"],\"clock\":{\"white_ns\":"+s.clock().whiteNanos()+",\"black_ns\":"+s.clock().blackNanos()+",\"running_side\":"+(s.clock().running()?quote(s.clock().activeColor()):"null")+"},\"outcome\":{\"winner\":"+(s.outcome().winner()==FigureColor.NONE?"null":quote(s.outcome().winner()))+",\"reason\":"+quote(s.outcome().reason())+",\"finished\":"+s.outcome().isFinished()+"}}}");
    }
    static Player player(String side) { return side.equals("WHITE")? game.getWhitePlayer():game.getBlackPlayer(); }
    static void move(String name,String side,String from,String to) { emit(name,"move",side,from,to,game.moveFigure(player(side),pos(from),pos(to))); }
    static void end(String name,String side) { emit(name,"end_turn",side,"","",game.endTurn(player(side))); }
    public static void main(String[] args) throws Exception {
        // The public position factory rebuilds IDs twice; invoke the same normal setup once.
        var constructor = Game.class.getDeclaredConstructor(int.class, GameMode.class, java.util.function.LongSupplier.class, HeroRules.class);
        constructor.setAccessible(true);
        game = constructor.newInstance(8, GameMode.MOBA, (java.util.function.LongSupplier)time::get, HeroRules.withPudge(new PudgeRules(0,0,true,false)));
        game.startClock(600);
        emit("initial","snapshot","","","",null);
        end("move_required","WHITE");
        time.set(1_000_000_000L); move("white_a2_a3","WHITE","a2","a3");
        move("repeated_move","WHITE","a3","a4");
        time.set(3_000_000_000L); end("white_end","WHITE");
        move("wrong_side","WHITE","b2","b3");
        move("invalid_move","BLACK","a7","b5");
        time.set(5_000_000_000L); move("black_a7_a6","BLACK","a7","a6");
        time.set(6_000_000_000L); end("black_end","BLACK");
        time.set(603_000_000_000L); emit("timeout","tick","","","",null);
        move("game_over","WHITE","b2","b3");
    }
}

