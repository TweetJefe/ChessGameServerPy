import game.core.Game;
import game.core.Player;
import game.heroes.*;
import game.heroes.lumeshard.*;
import game.heroes.bountycrow.*;
import game.heroes.ares.*;
import game.heroes.zeus.*;
import game.heroes.chronomlin.*;
import game.heroes.kikimora.*;
import game.summoning.*;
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
public final class JavaNextThreeHeroesFixtureRunner {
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
        if(x instanceof Collection<?> c) return "["+String.join(",",c.stream().map(JavaNextThreeHeroesFixtureRunner::json).toList())+"]";
        return "\""+x.toString().replace("\\","\\\\").replace("\"","\\\"").replace("\n","\\n").replace("\r","\\r")+"\"";
    }
    static Object square(Position p) { return p==null?null:List.of(p.getRow(),p.getColumn()); }
    static Object piece(PieceState p) {
        return obj("id",p.id(),"side",p.color(),"body",p.type().getSimpleName().toUpperCase(Locale.ROOT),
            "position",square(p.position()),"status",p.status(),"hero_id",p.hero()==HeroType.NONE?null:p.hero(),
            "cooldown",p.cooldown(),"ultimate_charge",p.ultimateCharge(),"stored_piece_id",p.storedPieceId(),"blind_turns",p.blindTurns(),"starting_color",p.startingColor(),"stunned_through_turn",p.stunnedThroughTurn(),"potted",p.potted());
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
                var targets=game.getAbilityTargets(p.position(),ability).stream().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).map(JavaNextThreeHeroesFixtureRunner::square).toList();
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
            "pieces",s.pieces().values().stream().sorted(Comparator.comparingLong(PieceState::id)).map(JavaNextThreeHeroesFixtureRunner::piece).toList(),
            "economy",obj("white_halves",s.economy().whiteHalves(),"black_halves",s.economy().blackHalves(),"marks",s.economy().marks().stream().map(m->obj("source_id",m.sourceId(),"target_id",m.targetId(),"expires_after_turn",m.expiresAfterTurn())).toList(),"history",s.economy().history().stream().map(g->obj("turn",g.turn(),"kind",g.kind(),"side",g.side(),"actor_id",g.actorId(),"victim_id",g.victimId(),"base_halves",g.baseHalves(),"bounty_halves",g.bountyHalves(),"passive_halves",g.passiveHalves())).toList()),
            "clock",obj("white_ns",s.clock().whiteNanos(),"black_ns",s.clock().blackNanos(),"running_side",s.clock().running()?s.clock().activeColor():null),
            "events",s.events().stream().map(JavaNextThreeHeroesFixtureRunner::event).toList(),
            "lightning",obj("charges",s.lightning().charges().entrySet().stream().sorted(Comparator.comparingLong((Map.Entry<LightningState.Key,LightningState.Charge> e)->e.getKey().casterId()).thenComparingLong(e->e.getKey().targetId())).map(e->obj("caster_id",e.getKey().casterId(),"target_id",e.getKey().targetId(),"count",e.getValue().count(),"expires_after_turn",e.getValue().expiresAfterTurn())).toList(),"pulses",s.lightning().pulses().stream().map(p->obj("caster_id",p.casterId(),"target_id",p.targetId(),"turn",p.turn(),"square",square(p.square()),"kind",p.kind())).toList()),
            "random_state",s.summons().randomState(),"outcome",obj("winner",s.outcome().winner()==FigureColor.NONE?null:s.outcome().winner(),"reason",s.outcome().reason(),"finished",s.outcome().isFinished()));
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
        game=Game.fromSnapshot(game.getSnapshot().withMechanics(game.getSnapshot().mechanics().with(BuiltInStates.SUMMONS,SummonState.initial(1234567L))),time::get);
        game.startClock(600);
        emit("initial",obj("op","setup","active",active,"rules_profile",rules.equals(HeroRules.prototype())?"prototype":rules.chronomlin().ultimateCaptures()==0?"evolution_free":"custom"),null);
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
    static void move(String from,String to) { var s=game.getSnapshot(); var p=game.getPieceState(pos(from)); var action=obj("op","move","side",s.active(),"actor_id",p==null?0:p.id(),"to",to,"time_ns",time.get()); try {emit(from+"_"+to,action,game.moveFigure(game.getCurrentPlayer(),pos(from),pos(to)));} catch(RuntimeException e) { System.out.println(json(obj("scenario",scenario,"name",from+"_"+to,"action",action,"accepted",false,"code","JAVA_EXCEPTION:"+e.getClass().getSimpleName(),"state",state(),"queries",queries()))); } }
    static void end() { var side=game.getSnapshot().active(); emit("end_turn",obj("op","end_turn","side",side,"time_ns",time.get()),game.endTurn(game.getCurrentPlayer())); }
    static void cast(String from,String to,String ability) {cast(ability.toLowerCase(Locale.ROOT),game.getSnapshot().active().name(),from,to,ability);}
    public static void main(String[] args) {
        setup("zeus_rejections","WHITE","K/WHITE/a1","K/BLACK/h7","R/WHITE/d4/ZEUS/2/0","P/WHITE/e4","N/BLACK/g7","R/BLACK/h8");
        cast("wrong_side","BLACK","d4","g7","CHAIN_LIGHTNING");cast("d4",null,"CHAIN_LIGHTNING");cast("d4","e4","CHAIN_LIGHTNING");cast("d4","h7","CHAIN_LIGHTNING");cast("d4","h8","CHAIN_LIGHTNING");cast("d4",null,"THUNDERSTORM");cast("d4","g7","CHAIN_LIGHTNING");cast("d4","g7","CHAIN_LIGHTNING");
        setup("zeus_threshold","WHITE","K/WHITE/a1","K/BLACK/h7","R/WHITE/d4/ZEUS/1/1","R/BLACK/e4");cast("d4",null,"THUNDERSTORM");cast("d4","e4","CHAIN_LIGHTNING");
        setup("zeus_seeded_ties_storm","WHITE","K/WHITE/a1","K/BLACK/h7","R/WHITE/d4/ZEUS/2/0","P/BLACK/e4","P/BLACK/f3","P/BLACK/f5","R/BLACK/g4");time.set(1000000000L);cast("d4","e4","CHAIN_LIGHTNING");move("a1","b1");end();move("h7","h8");end();cast("d4",null,"THUNDERSTORM");
        setup("zeus_capture_reset","WHITE","K/WHITE/a1","K/BLACK/h7","R/WHITE/d4/ZEUS","P/BLACK/e4","P/BLACK/f4","P/BLACK/g4");cast("d4","e4","CHAIN_LIGHTNING");move("a1","b1");end();move("h7","h8");end();cast("d4","e4","CHAIN_LIGHTNING");move("b1","c1");end();move("h8","h7");end();cast("d4","e4","CHAIN_LIGHTNING");
        setup("zeus_expiry","WHITE","K/WHITE/a1","K/BLACK/h7","R/WHITE/d4/ZEUS/2/0","P/BLACK/e4");cast("d4","e4","CHAIN_LIGHTNING");move("a1","b1");end();move("h7","h8");end();move("b1","c1");end();move("h8","h7");end();move("c1","d1");end();move("h7","h6");end();cast("d4",null,"THUNDERSTORM");
        setup("zeus_ares_reaction","WHITE","K/WHITE/a2","K/BLACK/h7","R/WHITE/d4/ZEUS","B/BLACK/e4/ARES/1/0");cast("d4","e4","CHAIN_LIGHTNING");move("a2","b2");end();move("h7","h8");end();cast("d4","e4","CHAIN_LIGHTNING");move("b2","b3");end();move("h8","h7");end();cast("d4","e4","CHAIN_LIGHTNING");
        setup("grapple_rejections","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/CHRONOMLIN","P/WHITE/d5","P/BLACK/d7","P/BLACK/f7");cast("d4",null,"GRAPPLE");cast("d4","d4","GRAPPLE");cast("d4","d5","GRAPPLE");cast("d4","f7","GRAPPLE");cast("d4","d7","GRAPPLE");cast("d4","h7","GRAPPLE");
        for(var target:List.of("d7","g7","g4","g1","d1","a1","a4","a7")) {
            setup("grapple_direction_"+target,"WHITE","K/WHITE/b1","K/BLACK/h7","P/WHITE/d4/CHRONOMLIN","P/BLACK/"+target);cast("d4",target,"GRAPPLE");
        }
        setup("grapple_friendly_king","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/CHRONOMLIN");cast("d4","a1","GRAPPLE");
        setup("grapple_king_safety","WHITE","K/WHITE/e1","K/BLACK/h7","P/WHITE/e2/CHRONOMLIN","R/BLACK/e8","P/BLACK/b2");cast("e2","b2","GRAPPLE");
        for(var body:List.of("P")) {
            setup("evolve_"+body,"WHITE","K/WHITE/a1","K/BLACK/h7",body+"/WHITE/d4/CHRONOMLIN/1/2");cast("d4",null,"EVOLVE");cast("d4",null,"EVOLVE");
        }
        setup("evolve_threshold_max_order","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/CHRONOMLIN/0/0","P/WHITE/d2/CHRONOMLIN/0/0");cast("d4",null,"EVOLVE");cast("d2",null,"EVOLVE");
        setup("yarn_rejections","WHITE","K/WHITE/a1","K/BLACK/f6","B/WHITE/d4/KIKIMORA/2/0","P/WHITE/e4","P/BLACK/g4","P/BLACK/e5");cast("d4",null,"YARN");cast("d4","d4","YARN");cast("d4","e4","YARN");cast("d4","f6","YARN");cast("d4","g4","YARN");cast("d4","e5","YARN");
        setup("yarn_two_enemies_deadlines","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/KIKIMORA","R/BLACK/e4","R/BLACK/g4");cast("d4","e4","YARN");move("a1","b1");end();move("e4","e3");move("h7","h6");end();move("b1","c1");end();move("g4","g3");move("h6","h7");end();move("c1","d1");end();move("e4","e3");
        setup("yarn_lattice_ally","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/b2/KIKIMORA","P/BLACK/d3","R/WHITE/f4");cast("b2","d3","YARN");move("f4","f5");move("a1","b1");end();move("h7","h6");end();move("f4","f5");
        setup("yarn_single_king_blocks","WHITE","K/WHITE/a1","K/BLACK/f4","B/WHITE/d4/KIKIMORA","R/BLACK/e4","R/BLACK/g4");cast("d4","e4","YARN");
        setup("pot_friendly_restrictions","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/KIKIMORA/2/0","R/WHITE/e4/PUDGE/2/0","P/BLACK/e6");cast("d4","e4","CLAY_POT");move("e4","e5");cast("e4","e6","HOOK");
        setup("pot_enemy_capture","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/KIKIMORA/2/0","B/BLACK/e4/ARES/1/0","R/WHITE/e1");cast("d4","e4","CLAY_POT");move("e1","e4");
        setup("pot_rejections","WHITE","K/WHITE/a1","K/BLACK/d5","B/WHITE/d4/KIKIMORA/2/0","P/BLACK/d6","P/BLACK/e4");cast("d4",null,"CLAY_POT");cast("d4","d4","CLAY_POT");cast("d4","d5","CLAY_POT");cast("d4","d6","CLAY_POT");cast("d4","e4","CLAY_POT");
        setup("swallow_potted","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/KIKIMORA/2/0","P/WHITE/e4","R/WHITE/f4/PUDGE/2/0");cast("d4","e4","CLAY_POT");move("a1","b1");end();move("h7","h6");end();cast("f4","e4","SWALLOW");
        setup("pot_loaded_swallow_release","WHITE","K/WHITE/a2","K/BLACK/h7","B/BLACK/e4/KIKIMORA/2/0","R/WHITE/d4/PUDGE/2/0","P/WHITE/c4");cast("d4","c4","SWALLOW");move("a2","a3");end();cast("e4","d4","CLAY_POT");
        setup("pot_actor_and_target_next_turn","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/KIKIMORA/2/0","R/WHITE/e4/PUDGE/2/0");cast("d4","e4","CLAY_POT");move("a1","b1");end();move("h7","h6");end();cast("e4","d4","SWALLOW");cast("d4","e4","YARN");
        setup("zeus_potted_target_guard","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/KIKIMORA/2/0","R/WHITE/c4/ZEUS/2/0","P/BLACK/e4");cast("d4","e4","CLAY_POT");move("a1","b1");end();move("h7","h6");end();cast("c4","e4","CHAIN_LIGHTNING");cast("c4",null,"THUNDERSTORM");
        setup("zeus_king_check_rollback","WHITE","K/WHITE/e1","K/BLACK/h7","R/WHITE/d4/ZEUS/2/0","R/BLACK/e8","P/BLACK/f4");cast("d4","f4","CHAIN_LIGHTNING");move("e1","f1");
        setup("evolve_blind_identity","BLACK","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/CHRONOMLIN/1/1","B/BLACK/f4/LUMESHARD");cast("f4","d4","LASER");move("h7","h6");end();cast("d4",null,"EVOLVE");
        setup("yarn_black_deadlines","BLACK","K/WHITE/a2","K/BLACK/h7","B/BLACK/d4/KIKIMORA","R/WHITE/e4","P/BLACK/f4");cast("d4","e4","YARN");
        rules=HeroRules.prototype().with(ChronomlinDefinition.INSTANCE,new ChronomlinRules(0,0));
        setup("evolve_all_forms_max","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/CHRONOMLIN");cast("d4",null,"EVOLVE");move("a1","b1");end();move("h7","h6");end();cast("d4",null,"EVOLVE");move("b1","c1");end();move("h6","h7");end();cast("d4",null,"EVOLVE");move("c1","d1");end();move("h7","h6");end();cast("d4",null,"EVOLVE");
        rules=HeroRules.prototype().with(ZeusDefinition.INSTANCE,new ZeusRules(0,1,1)).with(ChronomlinDefinition.INSTANCE,new ChronomlinRules(1,2)).with(KikimoraDefinition.INSTANCE,new KikimoraRules(1,1));
        setup("custom_zeus","WHITE","K/WHITE/a1","K/BLACK/h7","R/WHITE/d4/ZEUS/1/0","P/BLACK/e4");cast("d4","e4","CHAIN_LIGHTNING");move("a1","b1");end();move("h7","h8");end();cast("d4",null,"THUNDERSTORM");
        setup("custom_evolution","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/CHRONOMLIN/1/0");cast("d4",null,"EVOLVE");
        setup("custom_pot","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/KIKIMORA/1/0","P/BLACK/e4");cast("d4","e4","CLAY_POT");
    }
}
