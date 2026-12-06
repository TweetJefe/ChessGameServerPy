import game.core.Game;
import game.core.Player;
import game.heroes.*;
import game.heroes.lumeshard.*;
import game.heroes.bountycrow.*;
import game.heroes.ares.*;
import game.economy.*;
import game.mechanics.*;
import game.heroes.pudge.*;
import game.moves.MoveResult;
import game.state.*;
import game.history.GameEvent;
import model.*;
import model.figures.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicLong;

/** Executable oracle adapter; baseline sources remain untouched. */
public final class JavaThreeHeroesFixtureRunner {
    static final AtomicLong time = new AtomicLong();
    static final Field factory = new Field(8);
    static Game game;
    static String scenario;
    static HeroRules rules=HeroRules.prototype();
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
        if(x instanceof Collection<?> c) return "["+String.join(",",c.stream().map(JavaThreeHeroesFixtureRunner::json).toList())+"]";
        return "\""+x.toString().replace("\\","\\\\").replace("\"","\\\"").replace("\n","\\n").replace("\r","\\r")+"\"";
    }
    static Object square(Position p) { return p==null?null:List.of(p.getRow(),p.getColumn()); }
    static Object piece(PieceState p) {
        return obj("id",p.id(),"side",p.color(),"body",p.type().getSimpleName().toUpperCase(Locale.ROOT),
            "position",square(p.position()),"status",p.status(),"hero_id",p.hero()==HeroType.NONE?null:p.hero(),
            "cooldown",p.cooldown(),"ultimate_charge",p.ultimateCharge(),"stored_piece_id",p.storedPieceId(),"blind_turns",p.blindTurns(),"starting_color",p.startingColor(),"stunned_through_turn",p.stunnedThroughTurn());
    }
    static Object event(GameEvent e) {
        return obj("sequence",e.sequence(),"turn",e.turn(),"kind",e.kind(),"side",e.color(),
            "actor_id",e.actorId(),"target_id",e.targetId(),"from",square(e.from()),"to",square(e.to()),"ability_id",e.abilityId(),"effect_type",e.effect()==null?null:e.effect().id(),"effect_attributes",e.effect()==null?null:new TreeMap<>(e.effect().attributes()));
    }
    static Object queries() {
        var values=new ArrayList<Object>();
        for(var p:game.getSnapshot().pieces().values().stream().filter(p->p.position()!=null && p.hero()!=HeroType.NONE).sorted(Comparator.comparingLong(PieceState::id)).toList()) {
            for(var ability:HeroRegistry.standard().get(p.hero()).abilities()) {
                var result=game.getAbilityAvailability(p.position(),ability);
                var targets=game.getAbilityTargets(p.position(),ability).stream().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).map(JavaThreeHeroesFixtureRunner::square).toList();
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
            "pieces",s.pieces().values().stream().sorted(Comparator.comparingLong(PieceState::id)).map(JavaThreeHeroesFixtureRunner::piece).toList(),
            "economy",obj("white_halves",s.economy().whiteHalves(),"black_halves",s.economy().blackHalves(),"marks",s.economy().marks().stream().map(m->obj("source_id",m.sourceId(),"target_id",m.targetId(),"expires_after_turn",m.expiresAfterTurn())).toList(),"history",s.economy().history().stream().map(g->obj("turn",g.turn(),"kind",g.kind(),"side",g.side(),"actor_id",g.actorId(),"victim_id",g.victimId(),"base_halves",g.baseHalves(),"bounty_halves",g.bountyHalves(),"passive_halves",g.passiveHalves())).toList()),
            "clock",obj("white_ns",s.clock().whiteNanos(),"black_ns",s.clock().blackNanos(),"running_side",s.clock().running()?s.clock().activeColor():null),
            "events",s.events().stream().map(JavaThreeHeroesFixtureRunner::event).toList(),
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
            if(a.length>3) heroes.put(p,HeroType.valueOf(a[3]));
            if(a.length>4) overrides.put(p,new int[]{Integer.parseInt(a[4]),a.length>5?Integer.parseInt(a[5]):0});
        }
        game=Game.fromMobaPosition(new GamePosition(board,FigureColor.valueOf(active),rights,ep,0),heroes,rules,time::get);
        if(!overrides.isEmpty()) {
            var s=game.getSnapshot(); var pieces=new HashMap<>(s.pieces());
            for(var p:s.pieces().values()) if(overrides.containsKey(p.position())) { var a=overrides.get(p.position()); pieces.put(p.id(),p.withAbilityState(a[1],a[0],null)); }
            var saved=new GameSnapshot(s.version(),s.mode(),s.field(),pieces,s.turn(),s.active(),s.castlingRights(),s.enPassantTarget(),s.halfmoveClock(),s.repetitions(),s.clock(),s.outcome(),s.moves(),s.events(),s.whitePoints(),s.blackPoints(),s.whiteCaptures(),s.blackCaptures(),s.drawOffer(),s.heroRules(),s.draft(),s.mechanics());
            game=Game.fromSnapshot(saved,time::get);
        }
        game.startClock(600);
        emit("initial",obj("op","setup","active",active,"rules_profile",rules.equals(HeroRules.prototype())?"prototype":"custom"),null);
    }
    static void cast(String name,String side,String from,String to,String ability) {
        var actor=game.getPieceState(pos(from));
        var action=obj("op","cast","side",side,"actor_id",actor==null?0:actor.id(),"from",from,"to",to,"ability_id",ability,"time_ns",time.get());
        emit(name,action,game.useAbility(side.equals("WHITE")?game.getWhitePlayer():game.getBlackPlayer(),pos(from),to==null?null:pos(to),HeroRegistry.standard().abilityById(ability)));
    }
    static void castDestination(String from,String ability,String destination) {
        var actor=game.getPieceState(pos(from));
        var action=obj("op","cast","side",game.getSnapshot().active(),"actor_id",actor.id(),"from",from,"to",null,"destination",destination,"ability_id",ability,"time_ns",time.get());
        emit("null_target_extra_destination",action,game.useAbility(game.getCurrentPlayer(),new AbilityRequest(pos(from),HeroRegistry.standard().abilityById(ability),null,pos(destination),false)));
    }
    static void move(String from,String to) { var s=game.getSnapshot(); var p=game.getPieceState(pos(from)); emit(from+"_"+to,obj("op","move","side",s.active(),"actor_id",p.id(),"to",to,"time_ns",time.get()),game.moveFigure(game.getCurrentPlayer(),pos(from),pos(to))); }
    static void end() { var side=game.getSnapshot().active(); emit("end_turn",obj("op","end_turn","side",side,"time_ns",time.get()),game.endTurn(game.getCurrentPlayer())); }
    static void cast(String from,String to,String ability) {cast(ability.toLowerCase(Locale.ROOT),game.getSnapshot().active().name(),from,to,ability);}
    public static void main(String[] args) {
        setup("laser_blind_move_capture_expiry","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/LUMESHARD","R/BLACK/f4","P/WHITE/f2");
        time.set(1000000000L);cast("d4","f4","LASER");end();move("a1","b1");end();move("f4","f2");move("f4","f3");end();move("b1","a1");end();move("f3","f2");
        setup("laser_rejections","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/LUMESHARD","P/WHITE/e4","R/BLACK/h4","P/BLACK/g7");
        cast("wrong_side","BLACK","d4","g7","LASER");cast("d4","e4","LASER");cast("d4","h7","LASER");cast("d4","h4","LASER");cast("d4","e5","LASER");cast("d4","g7","LASER");cast("d4","h4","LASER");
        setup("blind_attack_king_safety","WHITE","K/WHITE/e1","K/BLACK/h7","B/WHITE/d2/LUMESHARD","R/BLACK/e4");cast("d2","e4","LASER");move("e1","e2");end();move("e4","e2");move("e4","e3");end();
        setup("teleport_start_color","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/LUMESHARD/2/2","P/WHITE/b2");cast("d4","b2","TELEPORT");cast("d4","d5","TELEPORT");cast("d4","f6","TELEPORT");end();move("f6","g5");end();move("h7","h8");end();cast("g5","h6","TELEPORT");
        setup("teleport_exposes_king","WHITE","K/WHITE/e1","K/BLACK/h7","B/WHITE/e2/LUMESHARD/2/0","R/BLACK/e8");cast("e2","a2","TELEPORT");
        setup("teleport_original_color_after_push","WHITE","K/WHITE/a2","K/BLACK/h7","B/WHITE/b5/ARES","B/BLACK/d5/LUMESHARD/2/0");cast("b5","d5","SPEAR");move("a2","a3");end();cast("e5","c3","TELEPORT");cast("e5","c4","TELEPORT");
        setup("crow_rejections","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/b2/BOUNTY_CROW","P/WHITE/c2","P/BLACK/g7");cast("b2","c2","BOUNTY");cast("b2","h7","BOUNTY");cast("b2","d4","BOUNTY");cast("b2","g7","BOUNTY");
        setup("crow_global_payout","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/b2/BOUNTY_CROW","R/WHITE/g2","N/BLACK/g7");cast("b2","g7","BOUNTY");move("g2","g7");
        setup("crow_passive_and_steal","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/b2/BOUNTY_CROW/2/0","P/BLACK/c3");cast("b2",null,"STEAL");move("b2","c3");
        setup("crow_partial_steal","BLACK","K/WHITE/a1","K/BLACK/h7","P/WHITE/b2/BOUNTY_CROW/2/0","P/BLACK/a7/BOUNTY_CROW","P/WHITE/b6");move("a7","b6");end();cast("b2",null,"STEAL");
        setup("crow_full_steal","BLACK","K/WHITE/a1","K/BLACK/h7","P/WHITE/b2/BOUNTY_CROW/2/0","R/BLACK/a7","R/WHITE/a6");move("a7","a6");end();cast("b2",null,"STEAL");
        setup("crow_steal_threshold_first","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/b2/BOUNTY_CROW/1/0");cast("b2",null,"STEAL");
        setup("crow_mark_overwrite_expire","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/b2/BOUNTY_CROW","P/WHITE/c2/BOUNTY_CROW","N/BLACK/g7");cast("b2","g7","BOUNTY");move("a1","a2");end();move("h7","h8");end();cast("c2","g7","BOUNTY");move("a2","a1");end();move("h8","h7");end();move("a1","a2");end();move("h7","h8");end();
        for(var direction:List.of("d5","e5","e4","e3","d3","c3","c4","c5")) {
            setup("spear_direction_"+direction,"WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/ARES","N/BLACK/"+direction);cast("d4",direction,"SPEAR");
        }
        setup("spear_empty_and_invalid","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/ARES");cast("d4","d4","SPEAR");cast("d4","e6","SPEAR");cast("d4","d8","SPEAR");cast("d4","d5","SPEAR");
        setup("spear_friendly_block","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/ARES","P/WHITE/d5","N/BLACK/d6");cast("d4","d5","SPEAR");
        setup("spear_collision_stun_expiry","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/ARES","R/BLACK/d5","R/BLACK/d7");cast("d4","d5","SPEAR");move("a1","b1");end();move("d6","e6");move("d7","e7");move("h7","h6");end();move("b1","a1");end();move("d6","e6");
        setup("spear_friendly_collision","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/ARES","N/BLACK/d5","P/WHITE/d7");cast("d4","d5","SPEAR");
        setup("ares_revenge","BLACK","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/ARES/1/0","R/BLACK/d8");move("d8","d4");
        setup("ares_revenge_chain","BLACK","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/ARES/1/0","B/BLACK/h8/ARES/1/0");move("h8","d4");
        setup("ares_king_rollback","BLACK","K/WHITE/a1","K/BLACK/e5","B/WHITE/d4/ARES/1/0");move("e5","d4");
        setup("ares_loaded_ebisu","BLACK","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/ARES/1/0","R/BLACK/d8/PUDGE/2/0","N/BLACK/e8");cast("d8","e8","SWALLOW");move("d8","d4");
        setupPosition("teleport_rook_rights","WHITE",new CastlingRights(true,false,false,false),null,"K/WHITE/e1","K/BLACK/h7","B/WHITE/a1/LUMESHARD/2/0","R/WHITE/h1","P/BLACK/h6");cast("a1","c3","TELEPORT");
        setup("spear_vulnerable_pawn_ep","BLACK","K/WHITE/a1","K/BLACK/h7","B/WHITE/b5/ARES","P/WHITE/e5","P/BLACK/d7");move("d7","d5");end();cast("b5","d5","SPEAR");
        setup("shared_four_hero_demo","WHITE","K/WHITE/a2","K/BLACK/h7","B/WHITE/c3/LUMESHARD/2/0","P/BLACK/e7/BOUNTY_CROW/2/0","B/BLACK/d4/ARES/1/0","R/WHITE/g1","P/BLACK/f3","P/BLACK/g3");
        cast("c3","f3","LASER");move("g1","g3");end();cast("d4","c3","SPEAR");move("d4","g7");end();cast("b2","c5","TELEPORT");move("c5","b6");end();cast("e7","g3","BOUNTY");move("e7","e6");end();move("a2","a3");end();cast("e6",null,"STEAL");move("e6","e5");end();move("g3","g7");end();move("h7","h8");end();
        setup("captured_blind_cleared","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/LUMESHARD","R/WHITE/f1","R/BLACK/f4");cast("d4","f4","LASER");move("f1","f4");
        setup("captured_stun_cleared","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/ARES","R/WHITE/f6","R/BLACK/d5","R/BLACK/d7");cast("d4","d5","SPEAR");move("f6","d6");
        setup("promoted_crow_ares_revenge","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/b7/BOUNTY_CROW","B/BLACK/a8/ARES/1/0");move("b7","a8");
        for(var spec:List.of("R/PUDGE/HOOK","B/LUMESHARD/LASER","P/BOUNTY_CROW/BOUNTY","B/ARES/SPEAR")) {
            var a=spec.split("/");
            int charge=a[1].equals("ARES")?1:2;
            setup("null_target_"+a[1].toLowerCase(Locale.ROOT),"WHITE","K/WHITE/a1","K/BLACK/h7",a[0]+"/WHITE/e2/"+a[1]+"/"+charge+"/0",a[0]+"/WHITE/d2/"+a[1]+"/"+charge+"/1");
            cast("e2",null,a[2]);castDestination("e2",a[2],"f3");cast("d2",null,a[2]);castDestination("d2",a[2],"f3");
            if(a[1].equals("LUMESHARD")) cast("e2",null,"TELEPORT");
        }
        rules=HeroRules.prototype().with(LumeshardDefinition.INSTANCE,new LumeshardRules(1,2,1)).with(BountyCrowDefinition.INSTANCE,new BountyCrowRules(1,1,1)).with(AresDefinition.INSTANCE,new AresRules(1,2));
        setup("custom_laser","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/LUMESHARD/1/0","R/BLACK/f4");cast("d4","f4","LASER");move("a1","b1");end();move("f4","f5");end();
        setup("custom_crow","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/b2/BOUNTY_CROW/1/0","N/BLACK/g7");cast("b2",null,"STEAL");
        setup("custom_ares","BLACK","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/ARES/1/0","R/BLACK/d8");move("d8","d4");
    }
}
