import game.core.Game;
import game.core.Player;
import game.heroes.*;
import game.heroes.lumeshard.*;
import game.heroes.faun.*;
import game.heroes.bolotnik.*;
import game.heroes.moleminer.*;
import game.terrain.*;
import game.heroes.izba.*;
import game.heroes.leshy.*;
import game.heroes.phoenix.*;
import game.heroes.supernova.*;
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
public final class JavaLifeTrioFixtureRunner {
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
        if(x instanceof Collection<?> c) return "["+String.join(",",c.stream().map(JavaLifeTrioFixtureRunner::json).toList())+"]";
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
                var targets=game.getAbilityTargets(p.position(),ability).stream().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).map(JavaLifeTrioFixtureRunner::square).toList();
                values.add(obj("actor_id",p.id(),"ability_id",ability.id(),"code",((Enum<?>)result).name(),"targets",targets));
            }
        }
        return values;
    }
    static Object moveQueries() {
        return game.getSnapshot().pieces().values().stream().filter(p->p.position()!=null).sorted(Comparator.comparingLong(PieceState::id)).map(p->{
            var moves=game.getLegalMoves(p.position());var targets=new ArrayList<Position>(moves.getCanMove());targets.addAll(moves.getCanAttack());
            return obj("actor_id",p.id(),"targets",targets.stream().distinct().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).map(JavaLifeTrioFixtureRunner::square).toList());
        }).toList();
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
            "pieces",s.pieces().values().stream().sorted(Comparator.comparingLong(PieceState::id)).map(JavaLifeTrioFixtureRunner::piece).toList(),
            "economy",obj("white_halves",s.economy().whiteHalves(),"black_halves",s.economy().blackHalves(),"marks",s.economy().marks().stream().map(m->obj("source_id",m.sourceId(),"target_id",m.targetId(),"expires_after_turn",m.expiresAfterTurn())).toList(),"history",s.economy().history().stream().map(g->obj("turn",g.turn(),"kind",g.kind(),"side",g.side(),"actor_id",g.actorId(),"victim_id",g.victimId(),"base_halves",g.baseHalves(),"bounty_halves",g.bountyHalves(),"passive_halves",g.passiveHalves())).toList()),
            "clock",obj("white_ns",s.clock().whiteNanos(),"black_ns",s.clock().blackNanos(),"running_side",s.clock().running()?s.clock().activeColor():null),
            "events",s.events().stream().map(JavaLifeTrioFixtureRunner::event).toList(),
            "lightning",obj("charges",s.lightning().charges().entrySet().stream().sorted(Comparator.comparingLong((Map.Entry<LightningState.Key,LightningState.Charge> e)->e.getKey().casterId()).thenComparingLong(e->e.getKey().targetId())).map(e->obj("caster_id",e.getKey().casterId(),"target_id",e.getKey().targetId(),"count",e.getValue().count(),"expires_after_turn",e.getValue().expiresAfterTurn())).toList(),"pulses",s.lightning().pulses().stream().map(p->obj("caster_id",p.casterId(),"target_id",p.targetId(),"turn",p.turn(),"square",square(p.square()),"kind",p.kind())).toList()),
            "faun",obj("clouds",s.faun().clouds().stream().map(c->obj("source_id",c.sourceId(),"center",square(c.center()),"cast_turn",c.castTurn(),"expires_after_turn",c.expiresAfterTurn())).toList(),"invisible",s.faun().invisible().entrySet().stream().sorted(Map.Entry.comparingByKey()).map(e->obj("piece_id",e.getKey(),"cast_turn",e.getValue().castTurn(),"expires_after_turn",e.getValue().expiresAfterTurn())).toList()),
            "terrain",s.terrain().cells().entrySet().stream().sorted(Comparator.comparingInt((Map.Entry<Position,MudCell> e)->e.getKey().getRow()).thenComparingInt(e->e.getKey().getColumn())).map(e->obj("square",square(e.getKey()),"owner_id",e.getValue().ownerId(),"kind",e.getValue().kind(),"expires_after_turn",e.getValue().expiresAfterTurn())).toList(),
            "mines",obj("cells",s.mines().cells().entrySet().stream().sorted(Comparator.comparingInt((Map.Entry<Position,MineState.Mine> e)->e.getKey().getRow()).thenComparingInt(e->e.getKey().getColumn())).map(e->obj("square",square(e.getKey()),"owner_id",e.getValue().ownerId(),"planted_turn",e.getValue().plantedTurn())).toList(),"triggers",s.mines().triggers().stream().map(t->obj("owner_id",t.ownerId(),"victim_id",t.victimId(),"square",square(t.square()),"turn",t.turn())).toList(),"blasts",s.mines().blasts().stream().map(b->obj("owner_id",b.ownerId(),"turn",b.turn(),"landing",square(b.landing()),"corner",square(b.corner()),"size",b.size())).toList()),
            "summons",s.summons().records().values().stream().sorted(Comparator.comparingLong(SummonRecord::id)).map(r->obj("id",r.id(),"source_id",r.sourceId(),"born_turn",r.bornTurn(),"transforms_after_turn",r.transformsAfterTurn(),"born_at",square(r.bornAt()),"cause",r.cause(),"transformed",r.transformed())).toList(),
            "leshy",obj("vines",s.mechanics().get(LeshyMechanic.KEY).vines().stream().map(v->obj("source",v.source(),"cast_turn",v.castTurn(),"until",v.until(),"cells",v.cells().stream().map(JavaLifeTrioFixtureRunner::square).toList())).toList(),"trees",s.mechanics().get(LeshyMechanic.KEY).trees().values().stream().sorted(Comparator.comparingLong(LeshyMechanic.Tree::target)).map(t->obj("source",t.source(),"target",t.target(),"cast_turn",t.castTurn(),"until",t.until(),"square",square(t.square()))).toList()),
            "phoenix",obj("eggs",incubations(s.mechanics().get(PhoenixMechanic.KEY).eggs()),"shells",incubations(s.mechanics().get(PhoenixMechanic.KEY).shells()),"origins",s.mechanics().get(PhoenixMechanic.KEY).origins().entrySet().stream().sorted(Map.Entry.comparingByKey()).map(e->List.of(e.getKey(),e.getValue())).toList()),
            "supernova",obj("seed",s.mechanics().get(SupernovaMechanic.KEY).seed(),"random",s.mechanics().get(SupernovaMechanic.KEY).random()),
            "random_state",s.summons().randomState(),"outcome",obj("winner",s.outcome().winner()==FigureColor.NONE?null:s.outcome().winner(),"reason",s.outcome().reason(),"finished",s.outcome().isFinished()));
    }
    static Object incubations(Map<Long,PhoenixMechanic.Incubation> values) {
        return values.entrySet().stream().sorted(Map.Entry.comparingByKey()).map(e->List.of(e.getKey(),obj("hero",e.getValue().hero(),"body",e.getValue().body(),"until",e.getValue().until()))).toList();
    }
    static void emit(String name,Object action,MoveResult result) {
        var before=json(state()); var q=queries(); var moves=moveQueries(); if(!before.equals(json(state())))throw new AssertionError("Queries mutate state");
        System.out.println(json(obj("scenario",scenario,"name",name,"action",action,"accepted",result==null?null:result.isSuccess(),"code",result==null?null:((Enum<?>)result).name(),"state",state(),"queries",q,"moves",moves)));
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
            if(a.length>3 && !a[3].equals("NONE")) heroes.put(p,HeroType.valueOf(a[3]));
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
        game=Game.fromSnapshot(game.getSnapshot().withMechanics(game.getSnapshot().mechanics().with(SupernovaMechanic.KEY,new SupernovaMechanic.State(7654321L,7654321L))),time::get);
        game.startClock(600);
        emit("initial",obj("op","setup","active",active,"rules_profile",rules.equals(HeroRules.prototype())?"prototype":"custom"),null);
    }
    static void cast(String name,String side,String from,String to,String ability) {
        var actor=game.getPieceState(pos(from));
        var action=obj("op","cast","side",side,"actor_id",actor==null?0:actor.id(),"from",from,"to",to,"ability_id",ability,"time_ns",time.get());
        try { emit(name,action,game.useAbility(side.equals("WHITE")?game.getWhitePlayer():game.getBlackPlayer(),pos(from),to==null?null:pos(to),HeroRegistry.standard().abilityById(ability))); }
        catch(RuntimeException e) { System.out.println(json(obj("scenario",scenario,"name",name,"action",action,"accepted",false,"code","JAVA_EXCEPTION:"+e.getClass().getSimpleName()+":"+e.getMessage(),"state",state(),"queries",queries(),"moves",moveQueries()))); }
    }
    static void castDestination(String from,String ability,String destination) {
        var actor=game.getPieceState(pos(from));
        var action=obj("op","cast","side",game.getSnapshot().active(),"actor_id",actor.id(),"from",from,"to",null,"destination",destination,"ability_id",ability,"time_ns",time.get());
        emit("null_target_extra_destination",action,game.useAbility(game.getCurrentPlayer(),new AbilityRequest(pos(from),HeroRegistry.standard().abilityById(ability),null,pos(destination),false)));
    }
    static void move(String from,String to) { var s=game.getSnapshot(); var p=game.getPieceState(pos(from)); var action=obj("op","move","side",s.active(),"actor_id",p==null?0:p.id(),"to",to,"time_ns",time.get()); try {emit(from+"_"+to,action,game.moveFigure(game.getCurrentPlayer(),pos(from),pos(to)));} catch(RuntimeException e) { System.out.println(json(obj("scenario",scenario,"name",from+"_"+to,"action",action,"accepted",false,"code","JAVA_EXCEPTION:"+e.getClass().getSimpleName(),"state",state(),"queries",queries(),"moves",moveQueries()))); } }
    static void end() { var side=game.getSnapshot().active(); emit("end_turn",obj("op","end_turn","side",side,"time_ns",time.get()),game.endTurn(game.getCurrentPlayer())); }
    static void cast(String from,String to,String ability) {cast(ability.toLowerCase(Locale.ROOT),game.getSnapshot().active().name(),from,to,ability);}
    static void cycle(int count) {
        for(int i=0;i<count;i++) {var white=game.getSnapshot().active()==FigureColor.WHITE; var from=white?(game.getPieceState(pos("a1"))!=null?"a1":"b1"):(game.getPieceState(pos("h8"))!=null?"h8":game.getPieceState(pos("h7"))!=null?"h7":"h6"); move(from,white?(from.equals("a1")?"b1":"a1"):(from.equals("h8")?"h7":from.equals("h7")?"h6":"h7")); end();}
    }
    static void hatch(String name,String... extras) {
        var specs=new ArrayList<>(List.of("K/WHITE/a1","K/BLACK/h8","N/WHITE/d4/PHOENIX/1/0")); specs.addAll(List.of(extras));
        setup(name,"WHITE",specs.toArray(String[]::new)); cast("d4",null,"phoenix.rebirth");if(name.equals("supernova_pull_mine_entry")){cycle(1);cast("f4",null,"PLANT_MINE");move("f4","f3");end();cycle(4);}else cycle(6);
    }
    public static void main(String[] args) {
        setup("izba_priority","WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/d4/IZBA/1/0");cast("wrong_side","BLACK","d4",null,"SUMMON_YAGA");cast("d4","d5","SUMMON_YAGA");cast("d4",null,"SUMMON_YAGA");
        setup("izba_ultimate_maturity","WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/d4/IZBA/2/0");castDestination("d4","SUMMON_YAGA","g6");cast("d4",null,"SUMMON_YAGA");cycle(8);
        setup("izba_black_maturity","BLACK","K/WHITE/a1","K/BLACK/h8","R/BLACK/d4/IZBA/2/0");cast("d4",null,"SUMMON_YAGA");cycle(8);
        setup("izba_death","BLACK","K/WHITE/a1","K/BLACK/h8","R/WHITE/d4/IZBA","R/BLACK/d8");move("d8","d4");end();cycle(7);
        setup("izba_ares_death_chain","WHITE","K/WHITE/a2","K/BLACK/h8","R/WHITE/d4/IZBA","B/BLACK/e4/ARES/1/0","P/WHITE/d5");move("d4","e4");
        for(var victim:List.of("IZBA","ARES","PUDGE")) {
            var specs=new ArrayList<String>();specs.add("K/WHITE/a1");specs.add("K/BLACK/h8");specs.add("R/WHITE/d2/IZBA/2/0");
            for(int row=0;row<2;row++)for(int col=0;col<8;col++)if((row!=0||col!=0)&&(row!=1||col!=3))specs.add((victim.equals("ARES")?"B":"R")+"/WHITE/"+(char)('a'+col)+(row+1)+"/"+victim);
            for(int col=0;col<8;col++)specs.add("P/BLACK/"+(char)('a'+col)+"3");
            setup("izba_replacement_"+victim,"WHITE",specs.toArray(String[]::new));cast("d2",null,"SUMMON_YAGA");
        }
        setup("vine_white_rooted_abilities","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d3/LESHY/1/0","R/BLACK/d5/ZEUS/2/0","P/WHITE/c5");cast("d3",null,"leshy.vine");cycle(1);move("d5","e5");cast("d5","c5","CHAIN_LIGHTNING");cycle(7);
        setup("vine_black_edge","BLACK","K/WHITE/a1","K/BLACK/h8","P/BLACK/d2/LESHY/1/0");cast("d2",null,"leshy.vine");cycle(7);
        setup("vine_no_cells","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d8/LESHY/1/0");cast("d8",null,"leshy.vine");
        setup("vine_king_rollback","WHITE","K/WHITE/a1","K/BLACK/d5","P/WHITE/d3/LESHY/1/0");cast("d3",null,"leshy.vine");
        setup("forest_mixed_expiry","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d4/LESHY/1/0","B/WHITE/c4/LUMESHARD","R/BLACK/e4/PUDGE/2/0","P/WHITE/f4");cast("d4",null,"leshy.forest");cycle(1);cast("e4","f4","HOOK");move("e4","e5");cycle(6);
        setup("forest_no_targets","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d4/LESHY/1/0");cast("d4",null,"leshy.forest");
        setup("forest_king_ignored","WHITE","K/WHITE/c4","K/BLACK/h8","P/WHITE/d4/LESHY/1/0","P/BLACK/e4");cast("d4",null,"leshy.forest");
        setup("forest_source_death","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d4/LESHY/1/0","R/BLACK/d8","P/BLACK/e4");cast("d4",null,"leshy.forest");cycle(1);move("d8","d4");
        for(var victim:List.of("P/NONE","P/BOUNTY_CROW","B/ARES","R/IZBA","P/CHRONOMLIN","N/FAUN")) {
            var v=victim.split("/");setup("phoenix_capture_"+v[1],"WHITE","K/WHITE/a1","K/BLACK/h8","N/WHITE/d4/PHOENIX",v[0]+"/BLACK/f5/"+v[1]);move("d4","f5");
        }
        setup("phoenix_rebirth_priority","WHITE","K/WHITE/a1","K/BLACK/h8","N/WHITE/d4/PHOENIX");cast("d4",null,"phoenix.rebirth");
        hatch("phoenix_hatch_archbishop");move("d4","f5");
        hatch("supernova_pull","P/BLACK/g4","R/BLACK/f6","P/WHITE/f3");cast("d4",null,"supernova.pull");cast("d4","h8","supernova.pull");cast("d4","f4","supernova.pull");
        setup("egg_captured","WHITE","K/WHITE/a1","K/BLACK/h8","N/WHITE/d4/PHOENIX/1/0","R/BLACK/d8");cast("d4",null,"phoenix.rebirth");move("d4","f5");end();cycle(1);move("d8","d4");end();
        setup("egg_hook_immune","WHITE","K/WHITE/a1","K/BLACK/h8","N/WHITE/d4/PHOENIX/1/0","R/BLACK/g4/PUDGE/2/0");cast("d4",null,"phoenix.rebirth");cycle(1);cast("g4","d4","HOOK");
        setup("phoenix_mine_before_return","BLACK","K/WHITE/a1","K/BLACK/h8","N/WHITE/d4/PHOENIX","P/BLACK/f5/MOLEMINER");cast("f5",null,"PLANT_MINE");cycle(1);move("d4","f5");
        setup("vine_hook_crossing","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d3/LESHY","R/BLACK/f5/PUDGE","P/BLACK/c5");cast("d3",null,"leshy.vine");cycle(1);cast("f5","c5","HOOK");
        setup("vine_grapple_crossing","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d3/LESHY","P/BLACK/f5/CHRONOMLIN","P/WHITE/c5");cast("d3",null,"leshy.vine");cycle(1);cast("f5","c5","GRAPPLE");
        setup("forest_laser_allowed","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d4/LESHY/1/0","P/BLACK/e4","B/WHITE/g5/LUMESHARD");cast("d4",null,"leshy.forest");cycle(2);cast("g5","e4","LASER");
        setup("cloud_silences_leshy","WHITE","K/WHITE/a1","K/BLACK/h8","N/WHITE/c4/FAUN","P/BLACK/d4/LESHY/1/0");cast("c4","d4","CLOUD");cycle(1);cast("d4",null,"leshy.forest");
        setup("forest_yarn_allowed","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d4/LESHY/1/0","P/BLACK/e4","B/WHITE/g5/KIKIMORA");cast("d4",null,"leshy.forest");cycle(2);cast("g5","e4","YARN");
        setup("forest_bolotnik_cannot_hide","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d4/LESHY/1/0","N/BLACK/e4/BOLOTNIK/2/0");cast("d4",null,"leshy.forest");cycle(1);cast("e4",null,"AMBUSH");
        setup("phoenix_bounty_mark","BLACK","K/WHITE/a1","K/BLACK/h8","N/WHITE/d4/PHOENIX","P/BLACK/f5/BOUNTY_CROW");cast("f5","d4","BOUNTY");cycle(1);move("d4","f5");
        setup("swallowed_izba_death","BLACK","K/WHITE/a1","K/BLACK/h8","R/WHITE/d4/IZBA","R/WHITE/c4/PUDGE/2/0","R/BLACK/c8");cycle(1);cast("c4","d4","SWALLOW");cycle(1);move("c8","c4");
        rules=HeroRules.prototype().with(IzbaDefinition.INSTANCE,new IzbaRules(1,1)).with(LeshyDefinition.INSTANCE,new LeshyRules(1,1,1,1,1)).with(PhoenixDefinition.INSTANCE,new PhoenixRules(1,1)).with(SupernovaDefinition.INSTANCE,new SupernovaRules(1,0,2,3,2));
        hatch("supernova_shuffle","P/BLACK/e4","R/BLACK/e5","P/WHITE/c5");cast("d4","e4","supernova.shuffle");
        hatch("supernova_pull_mine_entry","P/BLACK/f4/MOLEMINER","R/WHITE/g4");cast("d4","e4","supernova.pull");
        hatch("supernova_shuffle_king","P/BLACK/e4","R/BLACK/e5","P/WHITE/c5");cast("d4","f6","supernova.shuffle");
        setup("custom_izba_maturity","WHITE","K/WHITE/a1","K/BLACK/h8","R/WHITE/d4/IZBA/1/0");cast("d4",null,"SUMMON_YAGA");cycle(4);
        setup("custom_vine_expiry","WHITE","K/WHITE/a1","K/BLACK/h8","P/WHITE/d3/LESHY/1/0");cast("d3",null,"leshy.vine");cycle(4);
        setup("life_timeout","WHITE","K/WHITE/a1","K/BLACK/h8","N/WHITE/d4/PHOENIX/1/0");cast("d4",null,"phoenix.rebirth");time.set(601000000000L);move("a1","b1");end();
    }
}
