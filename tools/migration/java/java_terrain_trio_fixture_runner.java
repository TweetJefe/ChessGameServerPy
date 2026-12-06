import game.core.Game;
import game.core.Player;
import game.heroes.*;
import game.heroes.lumeshard.*;
import game.heroes.faun.*;
import game.heroes.bolotnik.*;
import game.heroes.moleminer.*;
import game.terrain.*;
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
public final class JavaTerrainTrioFixtureRunner {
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
        if(x instanceof Collection<?> c) return "["+String.join(",",c.stream().map(JavaTerrainTrioFixtureRunner::json).toList())+"]";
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
                var targets=game.getAbilityTargets(p.position(),ability).stream().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).map(JavaTerrainTrioFixtureRunner::square).toList();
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
            "pieces",s.pieces().values().stream().sorted(Comparator.comparingLong(PieceState::id)).map(JavaTerrainTrioFixtureRunner::piece).toList(),
            "economy",obj("white_halves",s.economy().whiteHalves(),"black_halves",s.economy().blackHalves(),"marks",s.economy().marks().stream().map(m->obj("source_id",m.sourceId(),"target_id",m.targetId(),"expires_after_turn",m.expiresAfterTurn())).toList(),"history",s.economy().history().stream().map(g->obj("turn",g.turn(),"kind",g.kind(),"side",g.side(),"actor_id",g.actorId(),"victim_id",g.victimId(),"base_halves",g.baseHalves(),"bounty_halves",g.bountyHalves(),"passive_halves",g.passiveHalves())).toList()),
            "clock",obj("white_ns",s.clock().whiteNanos(),"black_ns",s.clock().blackNanos(),"running_side",s.clock().running()?s.clock().activeColor():null),
            "events",s.events().stream().map(JavaTerrainTrioFixtureRunner::event).toList(),
            "lightning",obj("charges",s.lightning().charges().entrySet().stream().sorted(Comparator.comparingLong((Map.Entry<LightningState.Key,LightningState.Charge> e)->e.getKey().casterId()).thenComparingLong(e->e.getKey().targetId())).map(e->obj("caster_id",e.getKey().casterId(),"target_id",e.getKey().targetId(),"count",e.getValue().count(),"expires_after_turn",e.getValue().expiresAfterTurn())).toList(),"pulses",s.lightning().pulses().stream().map(p->obj("caster_id",p.casterId(),"target_id",p.targetId(),"turn",p.turn(),"square",square(p.square()),"kind",p.kind())).toList()),
            "faun",obj("clouds",s.faun().clouds().stream().map(c->obj("source_id",c.sourceId(),"center",square(c.center()),"cast_turn",c.castTurn(),"expires_after_turn",c.expiresAfterTurn())).toList(),"invisible",s.faun().invisible().entrySet().stream().sorted(Map.Entry.comparingByKey()).map(e->obj("piece_id",e.getKey(),"cast_turn",e.getValue().castTurn(),"expires_after_turn",e.getValue().expiresAfterTurn())).toList()),
            "terrain",s.terrain().cells().entrySet().stream().sorted(Comparator.comparingInt((Map.Entry<Position,MudCell> e)->e.getKey().getRow()).thenComparingInt(e->e.getKey().getColumn())).map(e->obj("square",square(e.getKey()),"owner_id",e.getValue().ownerId(),"kind",e.getValue().kind(),"expires_after_turn",e.getValue().expiresAfterTurn())).toList(),
            "mines",obj("cells",s.mines().cells().entrySet().stream().sorted(Comparator.comparingInt((Map.Entry<Position,MineState.Mine> e)->e.getKey().getRow()).thenComparingInt(e->e.getKey().getColumn())).map(e->obj("square",square(e.getKey()),"owner_id",e.getValue().ownerId(),"planted_turn",e.getValue().plantedTurn())).toList(),"triggers",s.mines().triggers().stream().map(t->obj("owner_id",t.ownerId(),"victim_id",t.victimId(),"square",square(t.square()),"turn",t.turn())).toList(),"blasts",s.mines().blasts().stream().map(b->obj("owner_id",b.ownerId(),"turn",b.turn(),"landing",square(b.landing()),"corner",square(b.corner()),"size",b.size())).toList()),
            "random_state",s.summons().randomState(),"outcome",obj("winner",s.outcome().winner()==FigureColor.NONE?null:s.outcome().winner(),"reason",s.outcome().reason(),"finished",s.outcome().isFinished()));
    }
    static void emit(String name,Object action,MoveResult result) {
        var before=json(state()); var q=queries(); if(!before.equals(json(state())))throw new AssertionError("Queries mutate state");
        System.out.println(json(obj("scenario",scenario,"name",name,"action",action,"accepted",result==null?null:result.isSuccess(),"code",result==null?null:((Enum<?>)result).name(),"state",state(),"queries",q)));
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
        setup("cloud_rejections","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/FAUN/2/0","P/BLACK/e4");
        cast("wrong_side","BLACK","d4","d4","CLOUD");cast("d4",null,"CLOUD");cast("d4","f5","CLOUD");cast("d4","g4","CLOUD");cast("d4","f4","CLOUD");cast("d4",null,"INVISIBILITY");
        setup("cloud_silence_expiry","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/FAUN/2/0","R/BLACK/e4/ZEUS/2/0","P/WHITE/c4");
        cast("d4","e4","CLOUD");move("a1","b1");end();cast("e4","c4","CHAIN_LIGHTNING");move("h7","h6");end();cast("d4",null,"INVISIBILITY");move("b1","a1");end();move("h6","h7");end();move("a1","b1");end();cast("e4","c4","CHAIN_LIGHTNING");
        setup("invisible_move_capture","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/FAUN/2/0","P/BLACK/g5");
        cast("d4",null,"INVISIBILITY");move("d4","f5");end();move("h7","h8");end();move("f5","g7");end();move("h8","h7");end();
        setup("invisible_reveal_capture","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/FAUN/2/0","P/BLACK/f5");cast("d4",null,"INVISIBILITY");move("d4","f5");
        setup("invisible_reveal_cast","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/FAUN/2/0");cast("d4",null,"INVISIBILITY");move("a1","b1");end();move("h7","h6");end();cast("d4","f4","CLOUD");
        setup("invisibility_threshold_cooldown","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/FAUN/1/1");cast("d4",null,"INVISIBILITY");cast("d4",null,"CLOUD");
        setup("mud_rejections","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/BOLOTNIK/2/0","P/BLACK/e4","P/WHITE/c4");cast("d4",null,"MUD");cast("d4","h7","MUD");cast("d4","e4","MUD");cast("d4","c4","MUD");cast("d4",null,"AMBUSH");
        setup("mud_range","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/b2/BOLOTNIK");cast("b2","g2","MUD");cast("b2","f6","MUD");
        setup("mud_entry_expiry","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/BOLOTNIK","R/BLACK/e8");cast("d4","e4","MUD");move("a1","b1");end();move("e8","e4");end();move("b1","a1");end();move("h7","h6");end();move("a1","b1");end();
        setup("ambush_leftmost","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/BOLOTNIK/2/0","R/BLACK/c4","R/BLACK/e4");cast("d4",null,"AMBUSH");
        setup("ambush_hidden_entry","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/BOLOTNIK/2/0","R/BLACK/c8");cast("d4",null,"AMBUSH");move("a1","b1");end();move("c8","c4");
        setup("ambush_ares_reaction","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/BOLOTNIK/2/0","B/BLACK/c4/ARES/1/0");cast("d4",null,"AMBUSH");
        setup("ambush_king_rollback","WHITE","K/WHITE/a1","K/BLACK/e4","N/WHITE/d4/BOLOTNIK/2/0");cast("d4",null,"AMBUSH");
        setup("mine_entry","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/MOLEMINER/2/0","R/BLACK/h4");cast("d4",null,"PLANT_MINE");move("d4","d5");end();move("h4","d4");
        setup("mine_king_rollback","WHITE","K/WHITE/a1","K/BLACK/e4","P/WHITE/d4/MOLEMINER");cast("d4",null,"PLANT_MINE");move("d4","d5");end();move("e4","d4");
        setup("mine_ares_reaction","WHITE","K/WHITE/a2","K/BLACK/h7","P/WHITE/d4/MOLEMINER","B/BLACK/g7/ARES/1/0");cast("d4",null,"PLANT_MINE");move("d4","d5");end();move("g7","d4");
        setup("detonate_rejections","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/MOLEMINER/2/0","P/WHITE/e4","P/BLACK/f4");cast("d4",null,"DETONATE");cast("d4","f5","DETONATE");cast("d4","h4","DETONATE");cast("d4","e4","DETONATE");cast("d4","f4","DETONATE");cast("d4","f6","DETONATE");
        for(var landing:List.of("d4","a1","g7","d7","a4")) {
            setup("blast_seeded_"+landing,"WHITE","K/WHITE/a2","K/BLACK/h8","P/WHITE/d4/MOLEMINER/2/0","P/WHITE/c3","P/BLACK/c4","P/BLACK/d3","P/BLACK/e4","P/BLACK/f6");cast("d4",landing,"DETONATE");
        }
        setup("blast_ares_depth_first","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d4/MOLEMINER/2/0","B/BLACK/d5/ARES/1/0","P/BLACK/e5","P/WHITE/c5");cast("d4","e4","DETONATE");
        setup("mud_expiry_without_entry","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/BOLOTNIK");cast("d4","e4","MUD");move("a1","b1");end();move("h7","h6");end();move("b1","a1");end();move("h6","h7");end();move("a1","b1");end();
        setup("mine_persists_after_owner_death","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/MOLEMINER/2/0","R/BLACK/h4");cast("d4",null,"PLANT_MINE");move("d4","d5");end();move("h7","h6");end();cast("d5","d6","DETONATE");move("a1","b1");end();move("h4","d4");
        setup("mine_replant_occupied","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/MOLEMINER");cast("d4",null,"PLANT_MINE");move("a1","b1");end();move("h7","h6");end();move("b1","a1");end();move("h6","h7");end();move("a1","b1");end();move("h7","h6");end();cast("d4",null,"PLANT_MINE");
        setup("mud_restricts_pudge_hook","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/b2/BOLOTNIK","R/BLACK/e6/PUDGE/2/0","P/BLACK/e3");cast("b2","e4","MUD");move("a1","b1");end();cast("e6","e3","HOOK");
        setup("mud_restricts_chronomlin","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/b2/BOLOTNIK","P/BLACK/f4/CHRONOMLIN","P/WHITE/c4");cast("b2","e4","MUD");move("a1","b1");end();cast("f4","c4","GRAPPLE");
        setup("mud_restricts_detonate","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/b2/BOLOTNIK","P/BLACK/d4/MOLEMINER/2/0");cast("b2","e4","MUD");move("a1","b1");end();cast("d4","e4","DETONATE");
        setup("blast_ares_landing_reaction","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d4/MOLEMINER/2/0","B/BLACK/e4/ARES/1/0");cast("d4","e4","DETONATE");
        for(var spec:List.of("B/LUMESHARD/LASER","R/PUDGE/HOOK","P/CHRONOMLIN/GRAPPLE","B/KIKIMORA/YARN","R/ZEUS/CHAIN_LIGHTNING")) {
            var a=spec.split("/");
            setup("cloud_silences_"+a[1],"WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/FAUN/2/0",a[0]+"/BLACK/e4/"+a[1],"P/WHITE/c4");cast("d4","e4","CLOUD");move("a1","b1");end();cast("e4","c4",a[2]);
            setup("invisible_target_"+a[1],"WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/FAUN/2/0",a[0]+"/BLACK/f4/"+a[1]);cast("d4",null,"INVISIBILITY");move("a1","b1");end();cast("f4","d4",a[2]);
        }
        setup("cloud_survives_caster_death","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/FAUN","R/BLACK/d8");cast("d4","f4","CLOUD");move("a1","b1");end();move("d8","d4");
        setup("blast_pudge_releases_ares","BLACK","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/MOLEMINER/2/0","R/BLACK/f4/PUDGE/2/0","B/BLACK/e4/ARES/1/0");cast("f4","e4","SWALLOW");move("h7","h6");end();cast("d4","f4","DETONATE");
        setup("mud_blocks_zeus_rook_move","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/b2/BOLOTNIK","R/BLACK/h4/ZEUS");cast("b2","e4","MUD");move("a1","b1");end();move("h4","c4");
        setup("mud_blocks_lumeshard_bishop_move","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/b2/BOLOTNIK","B/BLACK/g6/LUMESHARD");cast("b2","e4","MUD");move("a1","b1");end();move("g6","c2");
        setup("mud_blocks_chronomlin_pawn_double","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/b2/BOLOTNIK","P/BLACK/d7/CHRONOMLIN");cast("b2","d6","MUD");move("a1","b1");end();move("d7","d5");
        setup("mud_blocks_faun_knight_leg","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/b2/BOLOTNIK","N/BLACK/d4/FAUN");cast("b2","e4","MUD");move("a1","b1");end();move("d4","f5");
        setup("swallowed_bolotnik_emerges_detaches","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/BOLOTNIK","R/WHITE/c4/PUDGE/2/0","R/BLACK/e8");cast("d4","e4","MUD");move("a1","b1");end();move("h7","h6");end();cast("c4","d4","SWALLOW");move("b1","a1");end();move("e8","e4");
        setup("terrain_release_mine_ares_depth_first","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/BOLOTNIK","P/WHITE/e4/MOLEMINER","R/BLACK/f4/PUDGE/2/0","B/BLACK/g4/ARES/1/0");cast("d4","e4","MUD");move("a1","b1");end();move("h7","h6");end();cast("e4",null,"PLANT_MINE");move("e4","e5");end();cast("f4","g4","SWALLOW");move("f4","e4");
        setup("terrain_timeout_terminal","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/FAUN","N/WHITE/b2/BOLOTNIK","P/WHITE/e4/MOLEMINER");cast("d4","f4","CLOUD");time.set(601000000000L);move("a1","b1");end();
        rules=HeroRules.prototype().with(FaunDefinition.INSTANCE,new FaunRules(1,1,1,1)).with(BolotnikDefinition.INSTANCE,new BolotnikRules(1,1,1)).with(MoleminerDefinition.INSTANCE,new MoleminerRules(1,1));
        setup("custom_black_cloud_expiry","BLACK","K/WHITE/a1","K/BLACK/h7","N/BLACK/d4/FAUN/1/0");cast("d4","f4","CLOUD");move("h7","h6");end();move("a1","b1");end();move("h6","h7");end();
        setup("custom_black_invisibility_expiry","BLACK","K/WHITE/a1","K/BLACK/h7","N/BLACK/d4/FAUN/1/0");cast("d4",null,"INVISIBILITY");move("h7","h6");end();move("a1","b1");end();move("h6","h7");end();
        setup("custom_black_mud_expiry","BLACK","K/WHITE/a1","K/BLACK/h7","N/BLACK/d4/BOLOTNIK/1/0");cast("d4","f4","MUD");move("h7","h6");end();move("a1","b1");end();move("h6","h7");end();
        setup("custom_black_mine_cooldown","BLACK","K/WHITE/a1","K/BLACK/h7","P/BLACK/d4/MOLEMINER/1/0");cast("d4",null,"PLANT_MINE");move("d4","d3");end();move("a1","b1");end();cast("d3",null,"PLANT_MINE");
        rules=HeroRules.prototype();
        setup("blast_king_rollback","WHITE","K/WHITE/a1","K/BLACK/e4","P/WHITE/d4/MOLEMINER/2/0");cast("d4","e4","DETONATE");
    }
}
