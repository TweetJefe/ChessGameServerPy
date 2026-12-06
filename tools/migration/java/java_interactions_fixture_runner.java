import game.core.Game;
import game.heroes.AbilityRequest;
import game.heroes.HeroRegistry;
import game.moves.MoveResult;
import model.FigureColor;
import model.Position;
import model.figures.King;
import java.io.OutputStream;
import java.io.PrintStream;
import java.util.*;

/** Адресные реальные команды; полный immutable state после каждого действия, без query matrix. */
public final class JavaInteractionsFixtureRunner {
    static void emit(String name,Object action,MoveResult result) {
        System.out.println(JavaFinalFiveFixtureRunner.json(JavaFinalFiveFixtureRunner.obj("scenario",JavaFinalFiveFixtureRunner.scenario,"name",name,"action",action,
            "accepted",result==null?null:result.isSuccess(),"code",result==null?null:((Enum<?>)result).name(),
            "state",JavaFinalFiveFixtureRunner.state(),"queries",List.of(),"moves",List.of())));
    }
    static void setup(String name,String active,String... extras) {
        var specs=new ArrayList<>(List.of("K/WHITE/a2","K/BLACK/h7"));
        specs.addAll(List.of(extras));
        var output=System.out;
        try {System.setOut(new PrintStream(OutputStream.nullOutputStream()));JavaFinalFiveFixtureRunner.setup(name,active,specs.toArray(String[]::new));}
        finally {System.setOut(output);}
        emit("initial",JavaFinalFiveFixtureRunner.obj("op","setup","active",active,"rules_profile","prototype"),null);
    }
    static void result(String name,Object action,MoveResult result,boolean success) {
        emit(name,action,result);
        if(result.isSuccess()!=success)throw new AssertionError(JavaFinalFiveFixtureRunner.scenario+"/"+name+": "+result);
    }
    static void cast(String from,String to,String ability) {cast(from,to,ability,false,true);}
    static void cast(String from,String to,String ability,boolean borrowed,boolean success) {
        var actor=JavaFinalFiveFixtureRunner.game.getPieceState(JavaFinalFiveFixtureRunner.pos(from));
        var action=JavaFinalFiveFixtureRunner.obj("op","cast","side",JavaFinalFiveFixtureRunner.game.getSnapshot().active(),"actor_id",actor.id(),
            "from",from,"to",to,"destination",null,"ability_id",ability,"borrowed",borrowed,"time_ns",JavaFinalFiveFixtureRunner.time.get());
        var request=new AbilityRequest(JavaFinalFiveFixtureRunner.pos(from),HeroRegistry.standard().abilityById(ability),to==null?null:JavaFinalFiveFixtureRunner.pos(to),null,borrowed);
        result(ability,action,JavaFinalFiveFixtureRunner.game.useAbility(JavaFinalFiveFixtureRunner.game.getCurrentPlayer(),request),success);
    }
    static void move(String from,String to) {move(from,to,true);}
    static void move(String from,String to,boolean success) {
        var actor=JavaFinalFiveFixtureRunner.game.getPieceState(JavaFinalFiveFixtureRunner.pos(from));
        var action=JavaFinalFiveFixtureRunner.obj("op","move","side",JavaFinalFiveFixtureRunner.game.getSnapshot().active(),"actor_id",actor.id(),"to",to,"time_ns",JavaFinalFiveFixtureRunner.time.get());
        result(from+"_"+to,action,JavaFinalFiveFixtureRunner.game.moveFigure(JavaFinalFiveFixtureRunner.game.getCurrentPlayer(),JavaFinalFiveFixtureRunner.pos(from),JavaFinalFiveFixtureRunner.pos(to)),success);
    }
    static void finish() {
        var s=JavaFinalFiveFixtureRunner.game.getSnapshot();
        if(!s.turn().moveUsed()) {
            var king=s.pieces().values().stream().filter(p->p.color()==s.active()&&p.type()==King.class&&p.position()!=null).findFirst().orElseThrow();
            var target=JavaFinalFiveFixtureRunner.game.getLegalMoves(king.position()).getCanMove().stream().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).findFirst().orElseThrow();
            move(JavaFinalFiveFixtureRunner.cell(king.position()),JavaFinalFiveFixtureRunner.cell(target));
        }
        var action=JavaFinalFiveFixtureRunner.obj("op","end_turn","side",JavaFinalFiveFixtureRunner.game.getSnapshot().active(),"time_ns",JavaFinalFiveFixtureRunner.time.get());
        result("end_turn",action,JavaFinalFiveFixtureRunner.game.endTurn(JavaFinalFiveFixtureRunner.game.getCurrentPlayer()),true);
    }
    static void cycle(int turns) {for(int i=0;i<turns;i++)finish();}
    static void copied(String source,String ability) {cast("g2",source,"COPY_SPELL");cycle(2);}
    public static void main(String[] args) {
        setup("borrow_swallow_release","BLACK","R/BLACK/d4/PUDGE/2/0","P/BLACK/d5","B/WHITE/g2/GINSENG/2/0","P/WHITE/f2","R/BLACK/g8");
        cast("d4","d5","SWALLOW");finish();copied("d4","SWALLOW");cast("g2","f2","SWALLOW",true,true);finish();move("g8","g2");finish();

        setup("borrow_pot_blocks_capture","BLACK","B/BLACK/d4/KIKIMORA/2/0","P/WHITE/e4","B/WHITE/g2/GINSENG/2/0","B/BLACK/f2/ARES","R/WHITE/f1");
        cast("d4","e4","CLAY_POT");finish();copied("d4","CLAY_POT");cast("g2","f2","CLAY_POT",true,true);move("f1","f2",false);finish();

        setup("borrow_forest_caster_death","BLACK","P/BLACK/d5/LESHY/2/0","P/BLACK/c5","B/WHITE/g2/GINSENG/2/0","P/WHITE/f2","P/WHITE/h2","R/BLACK/g8");
        cast("d5",null,"leshy.forest");finish();copied("d5","leshy.forest");cast("g2",null,"leshy.forest",true,true);finish();move("g8","g2");finish();cycle(2);

        setup("grapple_hostile_mine","BLACK","P/BLACK/c4/MOLEMINER","P/WHITE/c6/CHRONOMLIN");
        cast("c4",null,"PLANT_MINE");move("c4","c3");finish();cast("c6","c3","GRAPPLE");finish();

        setup("illusion_mine_entry","BLACK","P/BLACK/f6/MOLEMINER","N/WHITE/d4/CLOWNGANGER/1/0");
        cast("f6",null,"PLANT_MINE");move("f6","f5");finish();cast("d4","e4","ILLUSION");move("e4","f6");finish();

        setup("illusion_hostile_mud","WHITE","N/WHITE/d4/CLOWNGANGER/1/0","N/BLACK/b7/BOLOTNIK");
        cast("d4","e4","ILLUSION");finish();cast("b7","f6","MUD");finish();move("e4","f6");finish();

        setup("illusion_hostile_ambush","WHITE","N/WHITE/d4/CLOWNGANGER/1/0","N/BLACK/f5/BOLOTNIK/2/0");
        cast("d4","e4","ILLUSION");finish();cast("f5",null,"AMBUSH");finish();move("e4","g5");finish();

        setup("illusion_zeus_fake_hit","WHITE","N/WHITE/d4/CLOWNGANGER/1/0","R/BLACK/g4/ZEUS/2/0");
        cast("d4","e4","ILLUSION");finish();cast("g4","e4","CHAIN_LIGHTNING");finish();cycle(1);cast("g4",null,"THUNDERSTORM");finish();cycle(4);

        setup("charged_illusion_natural_expiry","WHITE","N/WHITE/d4/CLOWNGANGER/1/0","R/BLACK/g4/ZEUS");
        cast("d4","e4","ILLUSION");finish();cast("g4","e4","CHAIN_LIGHTNING");finish();cycle(3);

        setup("charged_illusion_source_death","WHITE","N/WHITE/d4/CLOWNGANGER/1/0","R/BLACK/g4/ZEUS","R/BLACK/d8");
        cast("d4","e4","ILLUSION");finish();cast("g4","e4","CHAIN_LIGHTNING");move("d8","d4");finish();

        setup("illusion_source_death","WHITE","N/WHITE/d4/CLOWNGANGER/1/0","R/BLACK/d8");
        cast("d4","e4","ILLUSION");finish();move("d8","d4");finish();

        for(boolean late:List.of(false,true)) {
            setup(late?"borrow_phoenix_source_changed":"borrow_phoenix_hatch","BLACK","N/BLACK/d4/PHOENIX/1/0","B/WHITE/g2/GINSENG/2/0");
            cast("d4",null,"phoenix.rebirth");finish();copied("d4","phoenix.rebirth");
            if(late)cycle(4);
            cast("g2",null,"phoenix.rebirth",true,true);cycle(6);
        }

        setup("shiva_corpses_unique_between_casters","BLACK","P/BLACK/d5","R/WHITE/c4","R/WHITE/d4/SHIVA/2/0","B/BLACK/g6/GINSENG/2/0");
        move("d5","c4");finish();move("d4","c4");cast("c4",null,"shiva.rebirth");finish();
        cast("g6","c4","COPY_SPELL");cycle(2);cast("g6",null,"shiva.rebirth",true,true);

        setup("lotus_mine_and_invisibility","BLACK","P/BLACK/e5/MOLEMINER","N/BLACK/f5/FAUN/2/0","R/WHITE/d4/SHIVA");
        cast("e5",null,"PLANT_MINE");move("e5","e4");finish();cycle(1);cast("f5",null,"INVISIBILITY");finish();cast("d4","f4","shiva.lotus");cycle(4);

        setup("skip_queued_wukong_expiry","BLACK","P/BLACK/d4/SUN_WUKONG","P/WHITE/g2/STRIX/2/0");
        cast("d4",null,"sunwukong.shapeshift");finish();cast("g2",null,"strix.timeSkip");finish();
    }
}
