import game.core.Game;
import game.visibility.VisibilityRules;
import game.visibility.Concealment;
import game.heroes.clownganger.*;
import game.heroes.sunwukong.*;
import game.heroes.shiva.*;
import game.heroes.ginseng.*;
import game.history.PositionHistoryMechanic;
import game.turns.TurnFlowMechanic;
import game.creation.*;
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
public final class JavaFinalFiveFixtureRunner {
    static final Map<String,Integer> probeExceptions=new TreeMap<>();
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
        if(x instanceof Collection<?> c) return "["+String.join(",",c.stream().map(JavaFinalFiveFixtureRunner::json).toList())+"]";
        return "\""+x.toString().replace("\\","\\\\").replace("\"","\\\"").replace("\n","\\n").replace("\r","\\r")+"\"";
    }
    static Object square(Position p) { return p==null?null:List.of(p.getRow(),p.getColumn()); }
    static Object piece(PieceState p) {
        return obj("id",p.id(),"side",p.color(),"body",p.type().getSimpleName().toUpperCase(Locale.ROOT),
            "position",square(p.position()),"status",p.status(),"hero_id",p.hero()==HeroType.NONE?null:p.hero(),
            "cooldown",p.cooldown(),"ultimate_charge",p.ultimateCharge(),"stored_piece_id",p.storedPieceId(),"blind_turns",p.blindTurns(),"starting_color",p.startingColor(),"stunned_through_turn",p.stunnedThroughTurn(),"potted",p.potted(),"boxed_through_turn",p.boxedThroughTurn());
    }
    static Object event(GameEvent e) {
        return obj("sequence",e.sequence(),"turn",e.turn(),"kind",e.kind(),"side",e.color(),
            "actor_id",e.actorId(),"target_id",e.targetId(),"from",square(e.from()),"to",square(e.to()),"ability_id",e.abilityId(),"effect_type",e.effect()==null?null:e.effect().id(),"effect_attributes",e.effect()==null?null:new TreeMap<>(e.effect().attributes()),"borrowed",e.borrowed(),"copied_ability",e.copiedAbility()==null?null:e.copiedAbility().id());
    }
    static Object queries() {
        var values=new ArrayList<Object>();
        for(var p:game.getSnapshot().pieces().values().stream().filter(p->p.position()!=null && p.hero()!=HeroType.NONE).sorted(Comparator.comparingLong(PieceState::id)).toList()) {
            var abilities=new ArrayList<Abilities>(HeroRegistry.standard().get(p.hero()).abilities());
            var stored=game.getSnapshot().spells().borrowed().get(p.id());
            if(stored!=null)abilities.add(stored.ability());
            for(int index=0;index<abilities.size();index++) {
                var ability=abilities.get(index);boolean borrowed=index>=HeroRegistry.standard().get(p.hero()).abilities().size();
                var result=game.getAbilityAvailability(p.position(),ability,borrowed);
                var targets=game.getAbilityTargets(p.position(),ability,borrowed).stream().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).toList();
                var destinations=new ArrayList<Object>();
                if(ability.targeting().requiresDestination())for(var target:targets)destinations.add(obj("target",square(target),"destinations",game.getAbilityDestinations(p.position(),ability,target,borrowed).stream().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).map(JavaFinalFiveFixtureRunner::square).toList()));
                values.add(obj("actor_id",p.id(),"ability_id",ability.id(),"borrowed",borrowed,"code",((Enum<?>)result).name(),"targets",targets.stream().map(JavaFinalFiveFixtureRunner::square).toList(),"destinations",destinations));
            }
        }
        return values;
    }
    static Object moveQueries() {
        return game.getSnapshot().pieces().values().stream().filter(p->p.position()!=null).sorted(Comparator.comparingLong(PieceState::id)).map(p->{
            var moves=game.getLegalMoves(p.position());var targets=new ArrayList<Position>(moves.getCanMove());targets.addAll(moves.getCanAttack());
            return obj("actor_id",p.id(),"targets",targets.stream().distinct().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).map(JavaFinalFiveFixtureRunner::square).toList());
        }).toList();
    }
    static Object rights(CastlingRights rights) {
        var result=new ArrayList<Object>();
        for(var color:List.of(FigureColor.BLACK,FigureColor.WHITE)) for(var kingSide:List.of(false,true))
            if(rights.allows(color,kingSide)) result.add(List.of(color,kingSide));
        return result;
    }
    static Object revealed(){
        var result=new ArrayList<Object>();var context=VisibilityRules.context(game.getSnapshot());
        for(var viewer:List.of(FigureColor.WHITE,FigureColor.BLACK))for(var kind:Concealment.values()){
            var squares=new ArrayList<Object>();for(int row=0;row<8;row++)for(int col=0;col<8;col++)if(VisibilityRules.reveals(context,viewer,new Position(row,col),kind))squares.add(List.of(row,col));
            result.add(obj("viewer",viewer,"kind",kind,"squares",squares));
        }
        return result;
    }
    static Object state() {
        var s=game.getSnapshot();
        return obj("version",s.version(),"active",s.active(),"turn_number",s.turn().number(),"move_used",s.turn().moveUsed(),"ability_used",s.turn().abilityUsed(),
            "castling_rights",rights(s.castlingRights()),"en_passant_target",square(s.enPassantTarget()),
            "pieces",s.pieces().values().stream().sorted(Comparator.comparingLong(PieceState::id)).map(JavaFinalFiveFixtureRunner::piece).toList(),
            "economy",obj("white_halves",s.economy().whiteHalves(),"black_halves",s.economy().blackHalves(),"marks",s.economy().marks().stream().map(m->obj("source_id",m.sourceId(),"target_id",m.targetId(),"expires_after_turn",m.expiresAfterTurn())).toList(),"history",s.economy().history().stream().map(g->obj("turn",g.turn(),"kind",g.kind(),"side",g.side(),"actor_id",g.actorId(),"victim_id",g.victimId(),"base_halves",g.baseHalves(),"bounty_halves",g.bountyHalves(),"passive_halves",g.passiveHalves())).toList()),
            "clock",obj("white_ns",s.clock().whiteNanos(),"black_ns",s.clock().blackNanos(),"running_side",s.clock().running()?s.clock().activeColor():null),
            "events",s.events().stream().map(JavaFinalFiveFixtureRunner::event).toList(),
            "lightning",obj("charges",s.lightning().charges().entrySet().stream().sorted(Comparator.comparingLong((Map.Entry<LightningState.Key,LightningState.Charge> e)->e.getKey().casterId()).thenComparingLong(e->e.getKey().targetId())).map(e->obj("caster_id",e.getKey().casterId(),"target_id",e.getKey().targetId(),"count",e.getValue().count(),"expires_after_turn",e.getValue().expiresAfterTurn())).toList(),"pulses",s.lightning().pulses().stream().map(p->obj("caster_id",p.casterId(),"target_id",p.targetId(),"turn",p.turn(),"square",square(p.square()),"kind",p.kind())).toList()),
            "faun",obj("clouds",s.faun().clouds().stream().map(c->obj("source_id",c.sourceId(),"center",square(c.center()),"cast_turn",c.castTurn(),"expires_after_turn",c.expiresAfterTurn())).toList(),"invisible",s.faun().invisible().entrySet().stream().sorted(Map.Entry.comparingByKey()).map(e->obj("piece_id",e.getKey(),"cast_turn",e.getValue().castTurn(),"expires_after_turn",e.getValue().expiresAfterTurn())).toList()),
            "terrain",s.terrain().cells().entrySet().stream().sorted(Comparator.comparingInt((Map.Entry<Position,MudCell> e)->e.getKey().getRow()).thenComparingInt(e->e.getKey().getColumn())).map(e->obj("square",square(e.getKey()),"owner_id",e.getValue().ownerId(),"kind",e.getValue().kind(),"expires_after_turn",e.getValue().expiresAfterTurn())).toList(),
            "mines",obj("cells",s.mines().cells().entrySet().stream().sorted(Comparator.comparingInt((Map.Entry<Position,MineState.Mine> e)->e.getKey().getRow()).thenComparingInt(e->e.getKey().getColumn())).map(e->obj("square",square(e.getKey()),"owner_id",e.getValue().ownerId(),"planted_turn",e.getValue().plantedTurn())).toList(),"triggers",s.mines().triggers().stream().map(t->obj("owner_id",t.ownerId(),"victim_id",t.victimId(),"square",square(t.square()),"turn",t.turn())).toList(),"blasts",s.mines().blasts().stream().map(b->obj("owner_id",b.ownerId(),"turn",b.turn(),"landing",square(b.landing()),"corner",square(b.corner()),"size",b.size())).toList()),
            "summons",s.summons().records().values().stream().sorted(Comparator.comparingLong(SummonRecord::id)).map(r->obj("id",r.id(),"source_id",r.sourceId(),"born_turn",r.bornTurn(),"transforms_after_turn",r.transformsAfterTurn(),"born_at",square(r.bornAt()),"cause",r.cause(),"transformed",r.transformed())).toList(),
            "leshy",obj("vines",s.mechanics().get(LeshyMechanic.KEY).vines().stream().map(v->obj("source",v.source(),"cast_turn",v.castTurn(),"until",v.until(),"cells",v.cells().stream().map(JavaFinalFiveFixtureRunner::square).toList())).toList(),"trees",s.mechanics().get(LeshyMechanic.KEY).trees().values().stream().sorted(Comparator.comparingLong(LeshyMechanic.Tree::target)).map(t->obj("source",t.source(),"target",t.target(),"cast_turn",t.castTurn(),"until",t.until(),"square",square(t.square()))).toList()),
            "phoenix",obj("eggs",incubations(s.mechanics().get(PhoenixMechanic.KEY).eggs()),"shells",incubations(s.mechanics().get(PhoenixMechanic.KEY).shells()),"origins",s.mechanics().get(PhoenixMechanic.KEY).origins().entrySet().stream().sorted(Map.Entry.comparingByKey()).map(e->List.of(e.getKey(),e.getValue())).toList()),
            "supernova",obj("seed",s.mechanics().get(SupernovaMechanic.KEY).seed(),"random",s.mechanics().get(SupernovaMechanic.KEY).random()),
            "revealed_squares",revealed(),"final_five",obj("spells",plain(s.spells()),"clown",plain(s.clown()),"wukong",plain(s.mechanics().get(SunWukongMechanic.KEY)),"shiva",plain(s.mechanics().get(ShivaMechanic.KEY)),"creation",plain(s.mechanics().get(CreationMechanic.KEY)),"position_history",plain(s.mechanics().get(PositionHistoryMechanic.KEY)),"turn_flow",plain(s.mechanics().get(TurnFlowMechanic.KEY))),"random_state",s.summons().randomState(),"outcome",obj("winner",s.outcome().winner()==FigureColor.NONE?null:s.outcome().winner(),"reason",s.outcome().reason(),"finished",s.outcome().isFinished()));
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
            for(var p:s.pieces().values()) if(overrides.containsKey(p.position())) { var a=overrides.get(p.position()); var charged=p;for(int charge=0;charge<20;charge++)charged=HeroRegistry.standard().get(p.hero()).afterCapture(charged);pieces.put(p.id(),p.withAbilityState(a[1],Math.min(a[0],charged.ultimateCharge()),null)); }
            var saved=new GameSnapshot(s.version(),s.mode(),s.field(),pieces,s.turn(),s.active(),s.castlingRights(),s.enPassantTarget(),s.halfmoveClock(),s.repetitions(),s.clock(),s.outcome(),s.moves(),s.events(),s.whitePoints(),s.blackPoints(),s.whiteCaptures(),s.blackCaptures(),s.drawOffer(),s.heroRules(),s.draft(),s.mechanics());
            game=Game.fromSnapshot(saved,time::get);
        }
        game=Game.fromSnapshot(game.getSnapshot().withMechanics(game.getSnapshot().mechanics().with(BuiltInStates.SUMMONS,SummonState.initial(1234567L))),time::get);
        game=Game.fromSnapshot(game.getSnapshot().withMechanics(game.getSnapshot().mechanics().with(SupernovaMechanic.KEY,new SupernovaMechanic.State(7654321L,7654321L))),time::get);
        game=Game.fromSnapshot(game.getSnapshot().withMechanics(game.getSnapshot().mechanics().with(SunWukongMechanic.KEY,new WukongState(314159L,314159L,Map.of(),Map.of())).with(ShivaMechanic.KEY,new ShivaMechanic.State(271828L,271828L,Map.of()))),time::get);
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
        for(int i=0;i<count;i++) {
            var king=game.getSnapshot().pieces().values().stream().filter(p->p.color()==game.getSnapshot().active()&&p.type()==King.class&&p.position()!=null).findFirst().orElseThrow();
            var moves=game.getLegalMoves(king.position());var targets=new ArrayList<Position>(moves.getCanMove());targets.addAll(moves.getCanAttack());
            targets.sort(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn));
            if(!targets.isEmpty())move(cell(king.position()),cell(targets.getFirst()));
            end();
        }
    }
    static void hatch(String name,String... extras) {
        var specs=new ArrayList<>(List.of("K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/PHOENIX/1/0")); specs.addAll(List.of(extras));
        setup(name,"WHITE",specs.toArray(String[]::new)); cast("d4",null,"phoenix.rebirth");if(name.equals("supernova_pull_mine_entry")){cycle(1);cast("f4",null,"PLANT_MINE");move("f4","f3");end();cycle(4);}else cycle(6);
    }
    static Object plain(Object value) {
        if(value==null) return null;
        if(value instanceof Position p)return square(p);
        if(value instanceof Abilities a)return a.id();
        if(value instanceof Enum<?> e)return e.name();
        if(value instanceof Map<?,?> m)return m.entrySet().stream().sorted(Comparator.comparingLong(e->((Number)e.getKey()).longValue())).map(e->Arrays.asList(e.getKey(),plain(e.getValue()))).toList();
        if(value instanceof Set<?> set)return set.stream().sorted(Comparator.comparingLong(e->((Number)e).longValue())).map(JavaFinalFiveFixtureRunner::plain).toList();
        if(value instanceof Collection<?> c)return c.stream().map(JavaFinalFiveFixtureRunner::plain).toList();
        if(value.getClass().isRecord()) {
            var result=new LinkedHashMap<String,Object>();
            for(var component:value.getClass().getRecordComponents())try {
                String name=component.getName().replaceAll("([a-z])([A-Z])","$1_$2").toLowerCase(Locale.ROOT);
                result.put(name,plain(component.getAccessor().invoke(value)));
            }catch(ReflectiveOperationException e){throw new RuntimeException(e);}
            return result;
        }
        return value;
    }
    static void request(String from,String to,String dest,String ability,boolean borrowed) {
        var actor=game.getPieceState(pos(from));
        var action=obj("op","cast","side",game.getSnapshot().active(),"actor_id",actor.id(),"from",from,"to",to,"destination",dest,"ability_id",ability,"borrowed",borrowed,"time_ns",time.get());
        try{emit(ability,action,game.useAbility(game.getCurrentPlayer(),new AbilityRequest(pos(from),HeroRegistry.standard().abilityById(ability),to==null?null:pos(to),dest==null?null:pos(dest),borrowed)));}
        catch(RuntimeException e){System.out.println(json(obj("scenario",scenario,"name",ability,"action",action,"accepted",false,"code","JAVA_EXCEPTION:"+e.getClass().getSimpleName()+":"+e.getMessage(),"state",state(),"queries",queries(),"moves",moveQueries())));}
    }
    static String cell(Position p){return p==null?null:""+(char)('a'+p.getColumn())+(p.getRow()+1);}
    static boolean survivesTurnEnd(Game probe){
        var king=probe.getSnapshot().pieces().values().stream().filter(p->p.color()==probe.getSnapshot().active()&&p.type()==King.class&&p.position()!=null).findFirst().orElseThrow();
        var targets=probe.getLegalMoves(king.position()).getCanMove().stream().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).toList();
        if(!targets.isEmpty())probe.moveFigure(probe.getCurrentPlayer(),king.position(),targets.getFirst());
        probe.endTurn(probe.getCurrentPlayer());return !probe.getSnapshot().outcome().isFinished();
    }
    static boolean chooseCast(String from,String ability,boolean borrowed) {
        var saved=game.getSnapshot();var actor=game.getPieceState(pos(from));
        var owner=HeroRegistry.standard().ownerOf(HeroRegistry.standard().abilityById(ability));
        var context=VisibilityRules.context(saved);
        var candidates=owner.requests(context,actor,HeroRegistry.standard().abilityById(ability),borrowed).stream().sorted(Comparator.comparing((AbilityRequest r)->cell(r.target()),Comparator.nullsFirst(Comparator.naturalOrder())).thenComparing(r->cell(r.destination()),Comparator.nullsFirst(Comparator.naturalOrder()))).toList();
        for(var req:candidates)try{
            var probe=Game.fromSnapshot(saved,time::get);
            if(probe.useAbility(probe.getCurrentPlayer(),req).isSuccess() && !probe.getSnapshot().outcome().isFinished() && (!ability.equals("supernova.shuffle") || borrowed || survivesTurnEnd(probe))) {request(from,cell(req.target()),cell(req.destination()),ability,borrowed);return true;}
        }catch(RuntimeException failure){probeExceptions.merge(scenario+":"+ability+":"+failure.getClass().getSimpleName()+":"+failure.getMessage(),1,Integer::sum);}
        request(from,null,null,ability,borrowed);return false;
    }
    public static void main(String[] args) {
        for(var hero:List.of("GINSENG","CLOWNGANGER","SUN_WUKONG","STRIX","SHIVA")) {
            var abilities=HeroRegistry.standard().get(HeroType.valueOf(hero)).abilities();
            for(var a:abilities){
                setup("priority_"+a.id(),"WHITE","K/WHITE/a1","K/BLACK/h7",(hero.equals("GINSENG")?"B":hero.equals("SHIVA")?"R":hero.equals("CLOWNGANGER")?"N":"P")+"/WHITE/d4/"+hero+"/0/0","P/BLACK/e4");
                cast("wrong_side","BLACK","d4","e4",a.id());cast("d4",null,a.id());cast("d4","h8",a.id());cast("d4","e4",a.id());
            }
        }
        setup("displace","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/GINSENG","P/BLACK/e4");
        request("d4","e4",null,"DISPLACE",false);request("d4","h8","h7","DISPLACE",false);request("d4","e4","g4","DISPLACE",false);request("d4","e4","e5","DISPLACE",false);cycle(8);
        setup("self_displace","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/GINSENG");request("d4","d4","e4","DISPLACE",false);
        setup("box_expiry","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/CLOWNGANGER","P/BLACK/e4");cast("d4","d4","BOX");cycle(6);
        setup("illusion_creation","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/CLOWNGANGER/1/0");request("d4","f5","f3","ILLUSION",false);cycle(7);
        setup("wukong_revert","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/SUN_WUKONG");cast("d4",null,"sunwukong.shapeshift");cycle(6);
        setup("wukong_clone","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/SUN_WUKONG/1/0","P/WHITE/e4");cast("d4","e4","sunwukong.clone");cycle(2);cast("d4",null,"sunwukong.shapeshift");cycle(4);
        setup("time_skip","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/STRIX/2/0");cast("d4",null,"strix.timeSkip");end();move("a1","b1");end();cast("d4",null,"strix.timeSkip");cycle(3);
        setup("rewind","WHITE","K/WHITE/a1","K/BLACK/h7","P/WHITE/d4/STRIX","R/WHITE/e4");move("e4","e5");end();cycle(1);move("e5","f5");end();cycle(1);cast("d4","f5","strix.rewind");cycle(4);
        setup("lotus_expiry","WHITE","K/WHITE/a1","K/BLACK/h7","R/WHITE/d4/SHIVA");cast("d4","e4","shiva.lotus");cycle(10);
        setup("shiva_revival","BLACK","K/WHITE/a1","K/BLACK/h7","R/WHITE/d4/SHIVA/2/0","R/WHITE/c4","P/BLACK/d5","R/BLACK/f8","P/WHITE/f4/BOUNTY_CROW","B/BLACK/g6/GINSENG/2/0");move("d5","c4");end();move("d4","c4");end();move("f8","f4");end();cast("c4",null,"shiva.rebirth");cycle(1);request("g6","c4",null,"COPY_SPELL",false);cycle(2);chooseCast("g6","shiva.rebirth",true);cycle(3);
        for(var hero:HeroType.values()) {
            if(List.of(HeroType.NONE,HeroType.ILLUSION,HeroType.BABA_YAGA,HeroType.SUPERNOVA).contains(hero))continue;
            var source=HeroRegistry.standard().get(hero);
            String body=source.supports(Pawn.class)?"P":source.supports(Knight.class)?"N":source.supports(Bishop.class)?"B":"R";
            for(var ability:source.abilities()) {
                setup("borrow_"+hero+"_"+ability.id(),"BLACK","K/WHITE/a1","K/BLACK/h7","B/WHITE/g2/GINSENG/5/0",body+"/BLACK/d4/"+hero+"/5/0","P/WHITE/c3","P/WHITE/c4","P/BLACK/e4","N/WHITE/c5","N/BLACK/e5","R/WHITE/c6");
                long sourceId=game.getPieceState(pos("d4")).id();
                if(!chooseCast("d4",ability.id(),false))continue;
                for(int wait=0;wait<3&&game.getSnapshot().active()!=FigureColor.WHITE;wait++)cycle(1);
                var nativeSource=game.getSnapshot().pieces().get(sourceId);
                if(nativeSource.position()==null||game.getPieceState(pos("g2"))==null)continue;
                for(int retry=0;retry<4;retry++){
                    nativeSource=game.getSnapshot().pieces().get(sourceId);if(nativeSource.position()==null)break;
                    request("g2",cell(nativeSource.position()),null,"COPY_SPELL",false);
                    if(game.getSnapshot().spells().borrowed().containsKey(game.getPieceState(pos("g2")).id()))break;
                    cycle(2);
                }
                request("g2",null,null,ability.id(),true);cycle(2);
                chooseCast("g2",ability.id(),true);cycle(4);
            }
        }
        for(var ability:List.of("supernova.pull","supernova.shuffle")){
            setup("borrow_derived_"+ability,"BLACK","K/WHITE/a1","K/BLACK/h7","B/WHITE/g2/GINSENG/2/0","N/BLACK/d4/PHOENIX/1/0","P/WHITE/c3","P/WHITE/e4","P/BLACK/c4","P/WHITE/e6");
            long nativeId=game.getPieceState(pos("d4")).id();long copierId=game.getPieceState(pos("g2")).id();
            cast("d4",null,"phoenix.rebirth");cycle(6);
            if(ability.equals("supernova.shuffle")){move("d4","e6");end();cycle(1);}
            chooseCast(cell(game.getSnapshot().pieces().get(nativeId).position()),ability,false);cycle(1);
            var king=game.getSnapshot().pieces().values().stream().filter(p->p.color()==FigureColor.WHITE&&p.type()==King.class&&p.position()!=null).findFirst().orElseThrow();
            var escape=game.getLegalMoves(king.position()).getCanMove().stream().sorted(Comparator.comparingInt(Position::getRow).thenComparingInt(Position::getColumn)).findFirst();if(escape.isPresent())move(cell(king.position()),cell(escape.get()));
            request(cell(game.getSnapshot().pieces().get(copierId).position()),cell(game.getSnapshot().pieces().get(nativeId).position()),null,"COPY_SPELL",false);cycle(2);chooseCast(cell(game.getSnapshot().pieces().get(copierId).position()),ability,true);cycle(4);
        }
        setup("copy_illusion_decoy","BLACK","K/WHITE/a1","K/BLACK/h7","B/WHITE/g2/GINSENG/2/0","N/BLACK/d4/CLOWNGANGER/1/0","P/WHITE/c3");
        cast("d4","e4","ILLUSION");cycle(1);request("g2","e4",null,"COPY_SPELL",false);cycle(4);
        setup("illusion_group_moves","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/CLOWNGANGER/1/0");cast("d4","e4","ILLUSION");move("d4","f5");move("e4","f6");move("f5","g7");end();cycle(5);
        setup("illusion_hit","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/CLOWNGANGER/1/0","R/BLACK/e8");cast("d4","e4","ILLUSION");cycle(1);move("e8","e4");end();cycle(7);
        setup("illusion_source_death","WHITE","K/WHITE/a1","K/BLACK/h7","N/WHITE/d4/CLOWNGANGER/1/0","R/BLACK/d8");cast("d4","e4","ILLUSION");cycle(1);move("d8","d4");end();cycle(4);
        setup("final_five_timeout","WHITE","K/WHITE/a1","K/BLACK/h7","B/WHITE/d4/GINSENG/2/0");time.set(601000000000L);move("a1","b1");end();
        setup("lotus_detection","BLACK","K/WHITE/a1","K/BLACK/h7","R/WHITE/d4/SHIVA","N/BLACK/f5/FAUN/2/0","P/BLACK/e5/MOLEMINER","N/BLACK/c5/CLOWNGANGER/1/0");
        cast("e5",null,"PLANT_MINE");move("e5","e4");end();cycle(1);cast("c5","d5","ILLUSION");cycle(2);cast("f5",null,"INVISIBILITY");cycle(1);cast("d4","f4","shiva.lotus");cycle(7);
        if(!probeExceptions.isEmpty())System.err.println("JAVA_PROBE_EXCEPTIONS="+json(probeExceptions));
    }
}
