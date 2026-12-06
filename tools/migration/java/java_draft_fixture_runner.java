import game.draft.MatchDraft;
import game.heroes.*;
import model.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicLong;
import java.util.stream.Collectors;

/** External oracle for the real mixed MatchDraft; no baseline sources modified. */
public final class JavaDraftFixtureRunner {
    static AtomicLong time = new AtomicLong();
    static MatchDraft draft;
    static String scenario;
    static final long NS=1_000_000_000L;
    static Map<String,Object> obj(Object... pairs) {
        var result=new LinkedHashMap<String,Object>();
        for(int i=0;i<pairs.length;i+=2) result.put((String)pairs[i],pairs[i+1]);
        return result;
    }
    static String json(Object x) {
        if(x==null) return "null";
        if(x instanceof Number || x instanceof Boolean) return x.toString();
        if(x instanceof Map<?,?> m) return m.entrySet().stream().map(e->json(e.getKey().toString())+":"+json(e.getValue())).collect(Collectors.joining(",","{","}"));
        if(x instanceof Collection<?> c) return c.stream().map(JavaDraftFixtureRunner::json).collect(Collectors.joining(",","[","]"));
        return "\""+x.toString().replace("\\","\\\\").replace("\"","\\\"").replace("\n","\\n")+"\"";
    }
    static List<Object> placements(Map<Position,HeroType> map) {
        return map.entrySet().stream().sorted(Comparator.comparingInt((Map.Entry<Position,HeroType> e)->e.getKey().getRow()).thenComparingInt(e->e.getKey().getColumn()))
            .map(e->(Object)obj("row",e.getKey().getRow(),"column",e.getKey().getColumn(),"hero",e.getValue())).toList();
    }
    static Map<String,Object> state() {
        var s=draft.getSnapshot();
        var actions=s.actions().stream().map(a->obj("index",a.index(),"side",a.side(),"kind",a.kind(),"hero",a.hero(),"automatic",a.automatic(),"elapsed_ns",a.elapsedNanos())).toList();
        var targets=new LinkedHashMap<String,Object>();
        for(var side:List.of(FigureColor.WHITE,FigureColor.BLACK)) {
            var heroes=new LinkedHashMap<String,Object>();
            for(var hero:s.catalog().heroes()) heroes.put(hero.name(),draft.placementTargets(side,hero).stream().map(p->List.of(p.getRow(),p.getColumn())).toList());
            targets.put(side.name(),heroes);
        }
        return obj("phase",s.phase(),"step",s.step(),"expected",s.expected()==null?null:obj("side",s.expected().side(),"kind",s.expected().kind()),
            "bans",s.bans(),"rosters",s.rosters(),"reserve_ns",s.reserveNanos(),"action_ns",s.actionNanos(),"preparation_ns",s.preparationNanos(),
            "assignments",placements(s.assignments()),"actions",actions,"catalog",s.catalog().heroes(),"available",draft.availableHeroes(),"placement_targets",targets);
    }
    static void emit(String label,Map<String,Object> command,Object result,Object completed) {
        System.out.println(json(obj("scenario",scenario,"name",label,"time_ns",time.get(),"command",command,"code",result,"state",state(),"completed",completed)));
    }
    static void reset(String name) { scenario=name; time.set(0); draft=new MatchDraft(HeroRules.defaults(),time::get); emit("initial",obj("op","reset"),null,null); }
    static void tick(String label,long ns) { time.set(ns); draft.tick(); emit(label,obj("op","tick"),null,null); }
    static void act(String label,String op,FigureColor side,HeroType hero) {
        var result=op.equals("ban")?draft.ban(side,hero):draft.pick(side,hero);
        emit(label,obj("op",op,"side",side,"hero",hero),result,null);
    }
    static void choose(String label,HeroType hero) { var e=draft.getSnapshot().expected(); act(label,e.kind()==MatchDraft.Kind.BAN?"ban":"pick",e.side(),hero); }
    static void place(String label,FigureColor side,HeroType hero,Position p) { emit(label,obj("op","place","side",side,"hero",hero,"row",p.getRow(),"column",p.getColumn()),draft.place(side,hero,p),null); }
    static void clear(String label,FigureColor side,HeroType hero) { emit(label,obj("op","clear","side",side,"hero",hero),draft.clearPlacement(side,hero),null); }
    static void completed(String label) {
        Object result=null; String code="SUCCESS";
        try {
            var s=draft.completedDraft();
            var rosters=new LinkedHashMap<String,Object>();
            for(var side:List.of(FigureColor.WHITE,FigureColor.BLACK)) rosters.put(side.name(),s.picksFor(side).stream().map(p->p.hero()).toList());
            result=obj("bans",s.bans().stream().map(Enum::name).sorted().toList(),"rosters",rosters,"assignments",placements(s.assignments()));
        } catch(IllegalStateException ex) { code="NOT_COMPLETE"; }
        emit(label,obj("op","completed"),code,result);
    }
    public static void main(String[] args) {
        reset("mixed_manual_preparation");
        act("wrong_side","ban",FigureColor.BLACK,HeroType.PUDGE);
        act("wrong_kind","pick",FigureColor.WHITE,HeroType.PUDGE);
        act("unavailable","ban",FigureColor.WHITE,HeroType.BABA_YAGA);
        while(draft.getSnapshot().phase()==MatchDraft.Phase.SELECTION) {
            int step=draft.getSnapshot().step(); time.addAndGet((step==0?30:step==4?25:1)*NS);
            choose("manual_"+step,draft.availableHeroes().getFirst());
        }
        var s=draft.getSnapshot(); var hero=s.rosters().get(FigureColor.WHITE).getFirst(); var cells=draft.placementTargets(FigureColor.WHITE,hero);
        place("invalid_square",FigureColor.WHITE,hero,new Position(3,3));
        place("not_selected",FigureColor.BLACK,hero,cells.getFirst());
        place("place",FigureColor.WHITE,hero,cells.getFirst());
        clear("clear",FigureColor.WHITE,hero);
        place("reposition",FigureColor.WHITE,hero,cells.getLast());
        long prep=time.get(); tick("before_prep_boundary",prep+15*NS-1); completed("not_complete");
        tick("exact_prep_boundary",prep+15*NS); completed("completed_export");
        clear("clear_after_complete",FigureColor.WHITE,hero);
        tick("complete_stable",prep+100*NS);

        reset("boundaries_expired_consecutive");
        choose("ban_shiva",HeroType.SHIVA); choose("ban_zeus",HeroType.ZEUS); choose("pick_faun",HeroType.FAUN);
        tick("before_basic_boundary",20*NS-1); tick("basic_boundary",20*NS);
        tick("before_expiry",80*NS-1);
        time.set(80*NS); act("expired_pick","pick",FigureColor.WHITE,HeroType.BOUNTY_CROW);
        tick("before_consecutive_expiry",100*NS-1); tick("exact_consecutive_expiry",100*NS);
        tick("catchup_remaining",1000*NS); completed("completed_export");

        reset("delayed_tick_full_catchup");
        tick("full_catchup",1000*NS); completed("completed_export"); tick("idempotent_tick",1000*NS); tick("later_stable",1100*NS);

        reset("role_feasibility");
        for(var h:List.of(HeroType.SHIVA,HeroType.ZEUS,HeroType.BOUNTY_CROW,HeroType.MOLEMINER,HeroType.LUMESHARD,HeroType.GINSENG)) choose("prefix_"+draft.getSnapshot().step(),h);
        act("protected_rook","ban",FigureColor.BLACK,HeroType.PUDGE);
    }
}
