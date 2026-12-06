import game.core.Game;
import game.core.Player;
import game.heroes.HeroType;
import game.heroes.pudge.*;
import game.moves.MoveResult;
import game.state.*;
import game.history.GameEvent;
import model.*;
import model.figures.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicLong;

/** Executable oracle adapter; baseline sources remain untouched. */
public final class JavaEbisuFixtureRunner {
    static final AtomicLong time = new AtomicLong();
    static final Field factory = new Field(8);
    static Game game;
    static String scenario;
    static Position pos(String cell) { return new Position(cell.charAt(1)-'1', cell.charAt(0)-'a'); }
    static Map<String,Object> obj(Object... pairs) {
        var result = new LinkedHashMap<String,Object>();
        for(int i=0;i<pairs.length;i+=2) result.put((String)pairs[i],pairs[i+1]);
        return result;
    }
    static String json(Object x) {
        if(x==null) return "null";
        if(x instanceof Number || x instanceof Boolean) return x.toString();
        if(x instanceof Map<?,?> m) return "{"+String.join(",",m.entrySet().stream().map(e->json(e.getKey().toString())+":"+json(e.getValue())).toList())+"}";
        if(x instanceof Collection<?> c) return "["+String.join(",",c.stream().map(JavaEbisuFixtureRunner::json).toList())+"]";
        return "\""+x.toString().replace("\\","\\\\").replace("\"","\\\"").replace("\n","\\n").replace("\r","\\r")+"\"";
    }
    static Object square(Position p) { return p==null?null:List.of(p.getRow(),p.getColumn()); }
    static Object piece(PieceState p) {
        return obj("id",p.id(),"side",p.color(),"body",p.type().getSimpleName().toUpperCase(Locale.ROOT),
            "position",square(p.position()),"status",p.status(),"hero_id",p.hero()==HeroType.NONE?null:p.hero(),
            "cooldown",p.cooldown(),"ultimate_charge",p.ultimateCharge(),"stored_piece_id",p.storedPieceId());
    }
    static Object event(GameEvent e) {
        return obj("sequence",e.sequence(),"turn",e.turn(),"kind",e.legacyKind(),"side",e.color(),
            "actor_id",e.actorId(),"target_id",e.targetId(),"from",square(e.from()),"to",square(e.to()),"ability_id",e.abilityId());
    }
    static Object queries() {
        var values=new ArrayList<Object>();
        for(var p:game.getSnapshot().pieces().values().stream().filter(p->p.position()!=null && p.hero()==HeroType.PUDGE).sorted(Comparator.comparingLong(PieceState::id)).toList()) {
            for(var ability:PudgeAbility.values()) {
                var result=game.getAbilityAvailability(p.position(),ability);
                var targets=game.getAbilityTargets(p.position(),ability).stream().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).map(JavaEbisuFixtureRunner::square).toList();
                values.add(obj("actor_id",p.id(),"ability_id",ability.id(),"code",((Enum<?>)result).name(),"targets",targets));
            }
        }
        return values;
    }
    static Object rights(CastlingRights rights) {
        var result=new ArrayList<Object>();
        for(var color:List.of(FigureColor.BLACK,FigureColor.WHITE)) for(var kingSide:List.of(false,true))
            if(rights.allows(color,kingSide)) result.add(List.of(color,kingSide));
        return result;
    }
    static Object state() {
        var s=game.getSnapshot();
        return obj("version",s.version(),"active",s.active(),"turn_number",s.turn().number(),"move_used",s.turn().moveUsed(),"ability_used",s.turn().abilityUsed(),
            "castling_rights",rights(s.castlingRights()),"en_passant_target",square(s.enPassantTarget()),
            "pieces",s.pieces().values().stream().sorted(Comparator.comparingLong(PieceState::id)).map(JavaEbisuFixtureRunner::piece).toList(),
            "economy",obj("white_halves",s.economy().whiteHalves(),"black_halves",s.economy().blackHalves()),
            "clock",obj("white_ns",s.clock().whiteNanos(),"black_ns",s.clock().blackNanos(),"running_side",s.clock().running()?s.clock().activeColor():null),
            "events",s.events().stream().map(JavaEbisuFixtureRunner::event).toList(),
            "outcome",obj("winner",s.outcome().winner()==FigureColor.NONE?null:s.outcome().winner(),"reason",s.outcome().reason(),"finished",s.outcome().isFinished()));
    }
    static void emit(String name,Object action,MoveResult result) {
        System.out.println(json(obj("scenario",scenario,"name",name,"action",action,"accepted",result==null?null:result.isSuccess(),"code",result==null?null:((Enum<?>)result).name(),"state",state(),"queries",queries())));
    }
    // Spec format: body/color/position/hero/charge/cooldown; state adjustments use public immutable snapshots.
    static void setup(String name,String active,String... specs) {
        setupPosition(name,active,CastlingRights.none(),null,specs);
    }
    static void setupPosition(String name,String active,CastlingRights rights,Position ep,String... specs) {
        scenario=name; time.set(0);
        var board=new HashMap<Position,Figure>(); var heroes=new HashMap<Position,HeroType>();
        for(int r=0;r<8;r++) for(int c=0;c<8;c++) { var p=new Position(r,c); board.put(p,factory.createFigure(Empty.class,p,FigureColor.NONE)); }
        var overrides=new HashMap<Position,int[]>();
        for(var spec:specs) {
            var a=spec.split("/");
            Class<? extends Figure> body=switch(a[0]) {case "K"->King.class;case "R"->Rook.class;case "N"->Knight.class;case "B"->Bishop.class;case "Q"->Queen.class;default->Pawn.class;};
            var p=pos(a[2]); var color=FigureColor.valueOf(a[1]); board.put(p,factory.createFigure(body,p,color));
            if(a.length>3 && a[3].equals("PUDGE")) heroes.put(p,HeroType.PUDGE);
            if(a.length>4) overrides.put(p,new int[]{Integer.parseInt(a[4]),a.length>5?Integer.parseInt(a[5]):0});
        }
        game=Game.fromMobaPosition(new GamePosition(board,FigureColor.valueOf(active),rights,ep,0),heroes,PudgeRules.prototype(),time::get);
        if(!overrides.isEmpty()) {
            var s=game.getSnapshot(); var pieces=new HashMap<>(s.pieces());
            for(var p:s.pieces().values()) if(overrides.containsKey(p.position())) { var a=overrides.get(p.position()); pieces.put(p.id(),p.withAbilityState(a[1],a[0],null)); }
            var saved=new GameSnapshot(s.version(),s.mode(),s.field(),pieces,s.turn(),s.active(),s.castlingRights(),s.enPassantTarget(),s.halfmoveClock(),s.repetitions(),s.clock(),s.outcome(),s.moves(),s.events(),s.whitePoints(),s.blackPoints(),s.whiteCaptures(),s.blackCaptures(),s.drawOffer(),s.heroRules(),s.draft(),s.mechanics());
            game=Game.fromSnapshot(saved,time::get);
        }
        game.startClock(600);
        emit("initial",obj("op","setup","active",active),null);
    }
    static void cast(String name,String side,String from,String to,String ability) {
        var actor=game.getPieceState(pos(from));
        var action=obj("op","cast","side",side,"actor_id",actor==null?0:actor.id(),"from",from,"to",to,"ability_id",ability,"time_ns",time.get());
        emit(name,action,game.useAbility(side.equals("WHITE")?game.getWhitePlayer():game.getBlackPlayer(),pos(from),pos(to),PudgeAbility.valueOf(ability)));
    }
    static void move(String from,String to) { var s=game.getSnapshot(); var p=game.getPieceState(pos(from)); emit(from+"_"+to,obj("op","move","side",s.active(),"actor_id",p.id(),"to",to,"time_ns",time.get()),game.moveFigure(game.getCurrentPlayer(),pos(from),pos(to))); }
    static void end() { var side=game.getSnapshot().active(); emit("end_turn",obj("op","end_turn","side",side,"time_ns",time.get()),game.endTurn(game.getCurrentPlayer())); }
    static void cast(String from,String to,String ability) {cast(ability.toLowerCase(Locale.ROOT),game.getSnapshot().active().name(),from,to,ability);}
    public static void main(String[] args) {
        for(var target:List.of("d7","g7","g4","g1","d1","a1","a4","a7")) {
            setup("hook_"+target,"WHITE","K/WHITE/b1","K/BLACK/h8","R/WHITE/d4/PUDGE","N/BLACK/"+target);
            time.set(1_000_000_000L); cast("d4",target,"HOOK"); cast("repeat","WHITE","d4",target,"HOOK");
        }
        setup("adjacent_hook", "WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/e2/PUDGE","N/BLACK/e3");
        cast("e2","e3","HOOK");
        setup("allied_hook", "WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/e2/PUDGE","N/WHITE/e5");
        cast("e2","e5","HOOK");
        setup("diagonal_swallow", "WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/e2/PUDGE/2/0","N/WHITE/f3");
        cast("e2","f3","SWALLOW");
        setup("rejection_order","WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/e2/PUDGE","N/BLACK/e5","P/WHITE/e3","P/BLACK/f4","N/BLACK/e6");
        cast("wrong_side","BLACK","e2","a1","SWALLOW"); cast("not_ready_before_king","WHITE","e2","a1","SWALLOW");
        cast("own_actor","WHITE","e2","e2","HOOK"); cast("king_before_range","WHITE","e2","h8","HOOK"); cast("blocked","WHITE","e2","e5","HOOK"); cast("range","WHITE","e2","e6","HOOK");cast("not_ray","WHITE","e2","f4","HOOK");cast("empty_target","WHITE","e2","d4","HOOK");cast("empty_actor","WHITE","d4","e5","HOOK");cast("not_hero","WHITE","e3","e5","HOOK");cast("enemy_actor","WHITE","e5","e3","HOOK");
        setup("swallow_cost_cd_independent","WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/e2/PUDGE/2/2","N/WHITE/d2","P/BLACK/e3");
        cast("enemy","WHITE","e2","e3","SWALLOW");cast("e2","d2","SWALLOW");move("e2","f2");end();move("h8","h7");end();cast("already_stored","WHITE","f2","e3","SWALLOW");
        setup("capture_charge_cap","WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/e2/PUDGE/1/0","P/BLACK/e3","P/BLACK/e4","N/WHITE/d4");
        move("e2","e3");end();move("h8","h7");end();move("e3","e4");cast("e4","d4","SWALLOW");
        setup("release_retaliation","WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/e2/PUDGE/2/0","N/WHITE/d2","R/BLACK/f8");
        cast("e2","d2","SWALLOW");move("e2","f2");end();move("f8","f2");
        setup("retaliation_chain","WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/e2/PUDGE/2/0","N/WHITE/d2","R/BLACK/f8/PUDGE/2/0","N/BLACK/g8");
        cast("e2","d2","SWALLOW");move("e2","f2");end();cast("f8","g8","SWALLOW");move("f8","f2");
        setup("king_capture_rollback","WHITE","K/WHITE/a1","K/BLACK/g3","R/WHITE/e2/PUDGE/2/0","P/WHITE/d2");
        cast("e2","d2","SWALLOW");move("e2","f2");end();move("g3","f2");
        setup("retaliation_king_safety_rollback","WHITE","K/WHITE/a1","K/BLACK/f7","R/WHITE/e2/PUDGE/2/0","R/WHITE/d2","N/BLACK/h3");
        cast("e2","d2","SWALLOW");move("e2","f2");end();move("h3","f2");
        setup("cooldown_owner_begin","WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/e2/PUDGE","N/BLACK/e5");
        cast("e2","e5","HOOK");move("e2","f2");end();move("h8","h7");end();cast("f2","e3","HOOK");move("f2","f3");end();move("h7","h8");end();cast("f3","e3","HOOK");
        setup("swallowed_cooldown_owner_begin","WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/e2/PUDGE/2/0","R/WHITE/d2/PUDGE/0/2");
        cast("e2","d2","SWALLOW");move("e2","f2");end();move("h8","h7");end();
        setup("no_move_after_ability","BLACK","K/WHITE/a1","K/BLACK/e8","R/WHITE/a2/PUDGE","R/BLACK/a5/PUDGE/2/0","R/BLACK/b5","Q/BLACK/c2");
        cast("a5","b5","SWALLOW");move("e8","f8");end();cast("a2","a5","HOOK");
        setupPosition("loaded_castling","WHITE",new CastlingRights(false,true,false,false),null,
            "K/WHITE/e1","K/BLACK/e8","R/WHITE/a1/PUDGE/2/0","P/WHITE/a2");
        cast("a1","a2","SWALLOW");move("e1","c1");
        setupPosition("hook_opponent_rook_rights","WHITE",new CastlingRights(false,false,false,true),null,
            "K/WHITE/e1","K/BLACK/e8","R/WHITE/a5/PUDGE","R/BLACK/a8");
        cast("a5","a8","HOOK");
        setup("hook_vulnerable_pawn_ep","BLACK","K/WHITE/a1","K/BLACK/h8","R/WHITE/b5/PUDGE","P/WHITE/e5","P/BLACK/d7");
        move("d7","d5");end();cast("b5","d5","HOOK");
        setup("swallow_vulnerable_pawn_ep","BLACK","K/WHITE/a1","K/BLACK/h8","R/BLACK/c5/PUDGE/2/0","P/WHITE/e5","P/BLACK/d7");
        move("d7","d5");cast("c5","d5","SWALLOW");
        setup("swallow_king_shield_rollback","WHITE","K/WHITE/e1","K/BLACK/h8","R/WHITE/d2/PUDGE/2/0","N/WHITE/e2","R/BLACK/e8");
        cast("d2","e2","SWALLOW");
    }
}
