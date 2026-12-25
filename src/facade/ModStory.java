package facade;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.Iterator;
import java.util.List;

import dramaman.runtime.Beat;
import dramaman.runtime.BeatAbortWME;
import dramaman.runtime.BeatCompletedWME;
import dramaman.runtime.DramaManager;
import dramaman.runtime.StoryEffect;
import dramaman.runtime.StoryMemory;
import dramaman.runtime.StoryStatusWME;
import dramaman.runtime.StoryValueWME;

import facade.characters.wmedef.BeatStatusWME;
import facade.util.Point3D;
import facade.util.TherapyGameState;

import wm.WME;
import wm.WorkingMemory;

/**
 * Drama manager / story control (game_internals sections 2.3-2.5 and 3.2-3.6).
 *
 * Every action method is EDT-safe: it validates, enqueues itself on ModEngine and returns "Queued: ...".
 * On the worker it runs immediately. The beat list is available EDT-safe via ModSnapshot.latest().beats.
 */
public final class ModStory {

  /** One Beat object (several Beat objects can share an id, e.g. 17/18/21/22: not de-duplicated). */
  public static final class BeatInfo {
    public final int id;
    public final String name;
    /** "ACTIVE", "CONFLICT" (satisfied, top priority at last choice, still unused), "POOL" (unused), "USED". */
    public final String status;
    public final float staticPriority;
    public final float staticWeight;
    public final float probability;
    /** Allowed by the guarded forceBeat (conflict-set beats and 31..35, still in the pool). */
    public final boolean forceable;
    public final String forceNote;

    BeatInfo(Beat b, String status, boolean forceable, String forceNote) {
      this.id = b.getBeatID();
      String n = null;
      try {
        n = b.getBeatName();
      } catch (Throwable ignored) {
      }
      this.name = n == null || n.length() == 0 ? ModGame.beatIdName(id) : n;
      this.status = status;
      float p = 0, w = 0, pr = 0;
      try {
        p = b.getStaticPriority();
        w = b.getStaticWeight();
        pr = b.getProbability();
      } catch (Throwable ignored) {
      }
      this.staticPriority = p;
      this.staticWeight = w;
      this.probability = pr;
      this.forceable = forceable;
      this.forceNote = forceNote == null ? "" : forceNote;
    }

    /** Plain-value constructor (offline tests / demo data; the poller uses the Beat constructor). */
    BeatInfo(int id, String name, String status, float staticPriority, float staticWeight, float probability,
             boolean forceable, String forceNote) {
      this.id = id;
      this.name = name == null || name.length() == 0 ? ModGame.beatIdName(id) : name;
      this.status = status;
      this.staticPriority = staticPriority;
      this.staticWeight = staticWeight;
      this.probability = probability;
      this.forceable = forceable;
      this.forceNote = forceNote == null ? "" : forceNote;
    }

    public String toString() {
      return id + " " + name + " [" + status + "]";
    }
  }

  public static final int ENDING_GTR = 0;
  public static final int ENDING_NO_REVELATIONS = 1;
  public static final int ENDING_SELF_ONLY = 2;
  public static final int ENDING_RELATIONSHIP_ONLY = 3;
  public static final int ENDING_SELF_AND_RELATIONSHIP = 4;
  public static final String[] ENDING_NAMES = {
    "Best ending (Grace + Trip + relationship revelations, beat 40)",
    "No revelations (beat 36)",
    "Self revelation only (beat 37, unverified)",
    "Relationship revelation only (beat 38, unverified)",
    "Self + relationship, not GTR (beat 39, unverified)"
  };

  /** Remembers every Beat object ever seen so used beats can be listed. Worker only. */
  private static final IdentityHashMap SEEN = new IdentityHashMap();
  private static Field fBeatCollection;
  private static Field fConflictSet;
  private static Field fManualMode;
  private static Field fStoryComplete;
  private static boolean reflectInit;
  private static volatile boolean forcing;

  private ModStory() {}

  private static synchronized void initReflection() {
    if (reflectInit) return;
    reflectInit = true;
    Class c = ModGame.loadClass("dramaman.runtime.DramaManager");
    fBeatCollection = ModGame.declaredField(c, "beatCollection");
    fConflictSet = ModGame.declaredField(c, "conflictSet");
    fManualMode = ModGame.declaredField(c, "manualTestMode");
    fStoryComplete = ModGame.declaredField(c, "storyComplete");
  }

  private static String needDm() {
    if (ModGame.dm() == null) return "Drama manager not running yet";
    return null;
  }

  private static String needActiveBeat() {
    String e = needDm();
    if (e != null) return e;
    if (ModGame.activeBeat() == null) return "Not now: " + standstill();
    if (forcing) return "A forced beat change is in progress";
    return null;
  }

  // ---------------------------------------------------------------- beat list

  /** Called by the poller after each snapshot (worker). */
  static void onSnapshot(ModSnapshot s) {
    // nothing heavy here; beat tracking happens in collectBeats
  }

  /** Worker only (used by the slow poller). Full list: active, conflict, pool, used. */
  static BeatInfo[] collectBeats() {
    if (ModScene.tonight()) return new BeatInfo[0]; // its scenes were taken away: they would all be shown as played
    initReflection();
    DramaManager d = ModGame.dm();
    if (d == null) return new BeatInfo[0];
    ArrayList out = new ArrayList();
    IdentityHashMap listed = new IdentityHashMap();
    Beat active = d.getActiveBeat();
    if (active != null) {
      SEEN.put(active, Boolean.TRUE);
      out.add(new BeatInfo(active, "ACTIVE", false, "already running"));
      listed.put(active, Boolean.TRUE);
    }
    HashSet pool = poolCopy(d);
    List conflict = conflictCopy(d);
    IdentityHashMap inPool = new IdentityHashMap();
    Iterator it = pool.iterator();
    while (it.hasNext()) {
      Object o = it.next();
      inPool.put(o, Boolean.TRUE);
      SEEN.put(o, Boolean.TRUE);
    }
    for (int i = 0; i < conflict.size(); i++) {
      Object o = conflict.get(i);
      if (!(o instanceof Beat) || listed.containsKey(o)) continue;
      SEEN.put(o, Boolean.TRUE);
      boolean stillUnused = inPool.containsKey(o);
      out.add(new BeatInfo((Beat) o, stillUnused ? "CONFLICT" : "USED", stillUnused,
          stillUnused ? "in the last conflict set" : "already used"));
      listed.put(o, Boolean.TRUE);
    }
    it = pool.iterator();
    while (it.hasNext()) {
      Object o = it.next();
      if (!(o instanceof Beat) || listed.containsKey(o)) continue;
      Beat b = (Beat) o;
      int id = b.getBeatID();
      boolean f = id >= 31 && id <= 35;
      out.add(new BeatInfo(b, "POOL", f, f ? "trivial precondition (31-35)" : "precondition not known to be satisfied"));
      listed.put(o, Boolean.TRUE);
    }
    it = SEEN.keySet().iterator();
    while (it.hasNext()) {
      Object o = it.next();
      if (listed.containsKey(o)) continue;
      out.add(new BeatInfo((Beat) o, "USED", false, "already used"));
    }
    Collections.sort(out, new Comparator() {
      public int compare(Object a, Object b) {
        BeatInfo x = (BeatInfo) a, y = (BeatInfo) b;
        int rx = rank(x.status), ry = rank(y.status);
        if (rx != ry) return rx < ry ? -1 : 1;
        if (x.id != y.id) return x.id < y.id ? -1 : 1;
        return x.name.compareTo(y.name);
      }

      private int rank(String s) {
        if ("ACTIVE".equals(s)) return 0;
        if ("CONFLICT".equals(s)) return 1;
        if ("POOL".equals(s)) return 2;
        return 3;
      }
    });
    return (BeatInfo[]) out.toArray(new BeatInfo[out.size()]);
  }

  private static HashSet poolCopy(DramaManager d) {
    try {
      Object o = fBeatCollection == null ? null : fBeatCollection.get(d);
      if (o instanceof HashSet) {
        synchronized (d) { // chooseBeat is synchronized on the drama manager and mutates the set
          return new HashSet((HashSet) o);
        }
      }
    } catch (Throwable ignored) {
    }
    return new HashSet();
  }

  private static List conflictCopy(DramaManager d) {
    try {
      Object o = fConflictSet == null ? null : fConflictSet.get(d);
      if (o instanceof List) {
        synchronized (d) {
          return new ArrayList((List) o);
        }
      }
    } catch (Throwable ignored) {
    }
    return new ArrayList();
  }

  /** Worker only (AI director): the Beat objects still in the drama manager's pool (unused), in no order. */
  static List unusedBeats() {
    initReflection();
    DramaManager d = ModGame.dm();
    ArrayList out = new ArrayList();
    if (d == null) return out;
    Iterator it = poolCopy(d).iterator();
    while (it.hasNext()) {
      Object o = it.next();
      if (o instanceof Beat) out.add(o);
    }
    return out;
  }

  // ---------------------------------------------------------------- AI story mode: stop the authored story

  /** Removes every unused beat with id >= firstId, so the drama manager runs out of story after the current beat. */
  static String dropBeats(int firstId) {
    DramaManager d = ModGame.dm();
    if (d == null) return "No drama manager";
    try {
      Field f = ModGame.declaredField(d.getClass(), "beatCollection");
      int n = 0;
      synchronized (d) {
        HashSet pool = (HashSet) f.get(d);
        Object[] all = pool.toArray();
        for (int i = 0; i < all.length; i++) {
          if (all[i] instanceof Beat && ((Beat) all[i]).getBeatID() >= firstId && pool.remove(all[i])) {
            n++;
          }
        }
      }
      return "Removed " + n + " authored beats";
    } catch (Throwable t) {
      return "Could not remove beats: " + t;
    }
  }

  /** Deactivates every reaction context, so Trip proposes no scripted reactions. */
  static String clearReactionContexts() {
    try {
      Object trip = ModGame.entity(ModGame.TRIP);
      Field f = ModGame.declaredField(trip.getClass(), "g_reactionDecider");
      nlu.reaction.ReactionDecider r = (nlu.reaction.ReactionDecider) f.get(trip);
      if (r == null) return "No reaction decider";
      r.deactivateAllContexts();
      return "Reaction contexts cleared";
    } catch (Throwable t) {
      return "Could not clear the reaction contexts: " + t;
    }
  }

  // ---------------------------------------------------------------- beat control

  /**
   * Ends the running scene the way the game does it itself: AbortTheBeat on Trip's own thread corrects a neutral affinity (past
   * tension 1 the next scene would end the game with "affinity is neutral past tension 1"), tells the drama manager, which chooses
   * the next scene, and sets the beat status to 6, which makes both drop what they are doing. Calling the drama manager alone does
   * not end anything: the scene plays on to its end and then counts for the next one, which is never seen; the status alone only
   * makes the same scene start again. played = it counts as played through; tension NaN = as it is. When no scene could follow,
   * it is not ended (mayEnd).
   */
  private static String endScene(final boolean played, final int reason, final float tension, final String what) {
    final Beat b = ModGame.activeBeat();
    if (b == null) return "Not now: " + standstill();
    String no = ModAbl.ask(ModGame.TRIP, new ModEngine.Query() {
      public Object query() { // AbortTheBeat asserts (and would end the game) without an active beat
        if (ModGame.activeBeat() != b) return "Not now: another scene has just begun";
        String e = ending();
        if (e != null) return e;
        if (b.getBeatID() == 1 && ModStage.doorShut()) { // only this scene opens it: afterwards the evening would go on without the guest
          Point3D p = ModNative.position(ModGame.PLAYER);
          if (ModScene.zoneOf(p.x, p.z).equals("outside")) return "Not now: Trip is just coming to open the door";
        }
        e = mayEnd(b, played, reason, tension);
        if (e == null && ModAbl.post(ModGame.TRIP, "AbortTheBeat(int)", new Object[] { new Integer(reason) }, 90, false, 10000, "menu") == null) {
          e = "Not now: Trip takes no orders";
        }
        return e;
      }
    });
    if (no != null) return no;
    ModEngine.schedule("Next scene", new ModTask() {
      public String run() {
        Beat now = ModGame.activeBeat();
        if (now == b) return "Failed: the scene did not end; try again in a moment";
        return now == null ? "Failed: " + standstill() : "Now: " + describeActive();
      }
    }, 2000);
    return what + " " + b.getBeatID() + " " + ModBeatText.title(b.getBeatName());
  }

  /**
   * The running scene is being ended already: by the game (after "leave", an insult and so on Trip plans it and waits until the
   * reaction has been played), or by the last click. A second end would hit the scene that comes next. Trip's thread; null = no.
   */
  static String ending() {
    BeatStatusWME s = ModGame.beatStatusWME();
    if (s != null && s.getStatus() == 6) return "Not now: the last scene is still being cleared away";
    String[] goals = { "handlerDA_abortBeatIfRequested()", "AbortTheBeat(int)", "AbortTheBeat_Body(int)", "GoToCrisisP1()", "handlerSucceedBeatWhenComplete_Body()" };
    for (int i = 0; i < goals.length; i++) {
      List l = WorkingMemory.lookupReflectionWMEBySignature("TripMemory", "GoalStepWME", goals[i]);
      if (l != null && l.size() > 0) return "Not now: Trip is already bringing this scene to its end; the next one follows by itself";
    }
    return null;
  }

  /**
   * Whether this scene may end so that the evening goes on, and prepares it: null = yes. Dropped as asked if another scene could
   * follow. If not, it counts as played, with the tension it leads to: the four opening scenes are a fixed chain (each needs the
   * number of scenes played before it), and the endings need the revelations. The transitions between the acts always count as
   * played: they are there for the step to the next act, and without it the scenes would run out a little later. If nothing could
   * follow even then, the answer says so and everything is as before.
   */
  static String mayEnd(Beat b, boolean played, int reason, float tension) {
    BeatStatusWME bs = ModGame.beatStatusWME();
    StoryStatusWME s = ModGame.storyStatus();
    StoryMemory m = ModGame.storyMemory();
    if (s == null || m == null) return "Not now: the story has not begun yet";
    int id = b.getBeatID();
    if (id >= 36) return "Not now: this is the last scene, the evening ends with it";
    float t0 = ModGame.tension(), want = Float.isNaN(tension) ? t0 : tension;
    int side = s.getAffinity(), why = bs == null ? -1 : bs.getAbortReason();
    boolean gist = bs != null && bs.getGistPointReached(); // what AbortTheBeat asks to know whether a scene counts as played
    if (bs != null) bs.setAbortReason(reason);
    for (int way = played || id == 7 || id == 8 || id == 30 ? 1 : 0; way < 2; way++) {
      float t = way == 1 ? Math.max(want, leadsTo(b, want)) : want;
      if (t != t0) m.setStoryValue("TensionStoryValueWME", t);
      takeSide();
      if (follows(b, gist || way == 1, reason)) {
        if (way == 1 && bs != null) bs.setGistPointReached(true);
        if (way == 1 && !played) ModLog.info("story", "Scene " + id + " counts as played: the next one waits for it");
        return null;
      }
      if (t != t0) m.setStoryValue("TensionStoryValueWME", t0);
      s.setAffinity(side);
    }
    if (bs != null) bs.setAbortReason(why);
    return "Not now: nothing could follow \"" + ModBeatText.title(b.getBeatName()) + "\" at tension " + ModGame.fmt(want) + ", the evening would stand still"
        + (want < 3f && id > 3 ? ". Act III (page Story) goes on" : "");
  }

  /** The tension a scene leads to when it is played through (its own story effect), at least t. */
  private static float leadsTo(Beat b, float t) {
    StoryEffect[] e = b.getEffects();
    for (int i = 0; e != null && i < e.length; i++) {
      if ("tension".equals(e[i].getValueName()) && e[i].getIsAbsolute()) t = Math.max(t, e[i].getValueChange());
    }
    return t;
  }

  /**
   * Whether a scene could follow b (null = none is running). Asks the unused scenes themselves, as the drama manager does when it
   * chooses (init and precondition of each: they only read the story memory); for that moment the memory holds what the end of b
   * will leave there.
   */
  static boolean follows(Beat b, boolean played, int reason) {
    DramaManager d = ModGame.dm();
    StoryMemory m = ModGame.storyMemory();
    if (d == null || m == null) return false;
    initReflection();
    StoryStatusWME s = m.getStoryStatusWME();
    int count = s.getBeatCount();
    WME left = b == null ? null : played ? (WME) new BeatCompletedWME(b) : new BeatAbortWME(b, reason);
    synchronized (d) {
      try {
        Class c = ModGame.loadClass("dramaman.runtime.Beat");
        Method init = c.getDeclaredMethod("init", new Class[0]), may = c.getDeclaredMethod("precondition", new Class[0]);
        init.setAccessible(true);
        may.setAccessible(true);
        if (left != null) m.addWME(left);
        if (left != null && played) s.setBeatCount(count + 1);
        Iterator it = poolCopy(d).iterator();
        while (it.hasNext()) {
          Object o = it.next();
          init.invoke(o, null);
          if (Boolean.TRUE.equals(may.invoke(o, null))) return true;
        }
      } catch (Throwable t) {
        ModLog.warn("story", "Could not ask the next scenes: " + ModAbl.unwrap(t));
      } finally {
        if (left != null) m.deleteWME(left);
        if (s.getBeatCount() != count) s.setBeatCount(count);
      }
    }
    return false;
  }

  /** Why no scene is running, in plain words; null while one is. Any thread. */
  static String standstill() {
    DramaManager d = ModGame.dm();
    if (d == null) return "Drama manager not running yet";
    if (ModGame.activeBeat() != null) return null;
    StoryStatusWME s = ModGame.storyStatus();
    int last = s == null ? -1 : s.getPreviousBeat();
    initReflection();
    if (last >= 36 || poolCopy(d).isEmpty()) return "the story is over";
    if (last < 0) return "the story has not begun yet";
    String t = "the story stands still, no scene can follow \"" + ModBeatText.title(ModGame.beatIdName(last)) + "\". ";
    Iterator it = poolCopy(d).iterator();
    while (it.hasNext()) if (((Beat) it.next()).getBeatID() == 31) return t + "Act II or Act III (page Story) sets it going again"; // the crisis
    return t + "The crisis is over already: \"Save stageplay and exit\" (page Stageplays) ends the game";
  }

  /** What the menu says about the running scene: what happens in it, or why there is none. */
  static String about(ModSnapshot s) {
    if (s.activeBeatId >= 0) return ModBeatText.describe(s.activeBeatName);
    String t = s.isLive() && s.dmReady && !ModScene.tonight() ? standstill() : null;
    return t == null ? "" : Character.toUpperCase(t.charAt(0)) + t.substring(1) + ".";
  }

  /** No scene is running although some are left: lets the drama manager choose again at this tension, as at the start of the game. */
  private static String goOn(final float tension) {
    String no = ModAbl.ask(ModGame.TRIP, new ModEngine.Query() {
      public Object query() {
        if (ModGame.activeBeat() != null) return "Not now: a scene is running again";
        StoryStatusWME s = ModGame.storyStatus();
        float t0 = ModGame.tension();
        int side = s.getAffinity();
        storyValueNow("TensionStoryValueWME", tension);
        takeSide();
        if (!follows(null, false, 0)) {
          storyValueNow("TensionStoryValueWME", t0);
          s.setAffinity(side);
          return "Not now: no scene is left for that act";
        }
        ModGame.dm().startManaging(); // chooses and starts one; Trip waits for that (TheBeatRoot)
        return null;
      }
    });
    return no != null ? no : "The story goes on: " + describeActive();
  }

  /** Succeeds the current beat: it counts as played, and the next one begins. Moderate. */
  public static String succeedBeat() {
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Succeed beat", new ModTask() {
        public String run() {
          return succeedBeat();
        }
      });
    }
    String e = needActiveBeat();
    if (e != null) return e;
    return endScene(true, 5, Float.NaN, "Played through:"); // 5: Trip goes on making drinks if he is at it
  }

  /** Aborts the current beat with eBeatAbortReason 0..5; the next one begins. Moderate. */
  public static String failBeat(final int reason) {
    if (reason < 0 || reason > 5) return "Abort reason must be 0..5";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Fail beat", new ModTask() {
        public String run() {
          return failBeat(reason);
        }
      });
    }
    String e = needActiveBeat();
    if (e != null) return e;
    return endScene(false, reason, Float.NaN, "Skipped (" + ModGame.abortReasonName(reason) + "):");
  }

  /** Ends the story: no scene is left to choose, and the running one, if any, is dropped. Both stay where they are, without a word. Risky. */
  public static String endStory() {
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("End story", new ModTask() {
        public String run() {
          return endStory();
        }
      });
    }
    String e = needDm();
    if (e != null) return e;
    if (forcing) return "A forced beat change is in progress";
    dropBeats(0);
    if (ModGame.activeBeat() != null) {
      e = ModAbl.ask(ModGame.TRIP, new ModEngine.Query() {
        public Object query() {
          if (ModGame.activeBeat() == null || ending() != null) return null; // no scene is left to follow it
          return ModAbl.post(ModGame.TRIP, "AbortTheBeat(int)", new Object[] { new Integer(0) }, 90, false, 10000, "menu") == null ? "Failed: Trip takes no orders" : null;
        }
      });
      if (e != null) return e + "; the story ends with this scene";
    }
    return "The story is over; both stay where they are. \"Save stageplay and exit\" (page Stageplays) ends the game";
  }

  /**
   * RISKY guarded force-beat (game_internals 3.3). Only beats currently in the pool that are in the last
   * conflict set, or ids 31..35, are accepted. Runs failCurrentBeat(0) on a helper thread with manualTestMode
   * on, releases the choose thread for at most timeoutMs (1000..10000), then ALWAYS restores manualTestMode=false.
   */
  public static String forceBeat(final String beatName, final int timeoutMs) {
    if (beatName == null || beatName.trim().length() == 0) return "Beat name is empty";
    final int to = timeoutMs < 1000 ? 1000 : (timeoutMs > 10000 ? 10000 : timeoutMs);
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Force beat " + beatName, new ModTask() {
        public String run() {
          return forceBeat(beatName, to);
        }
      });
    }
    String e = needActiveBeat();
    if (e != null) return e;
    initReflection();
    if (fManualMode == null || fBeatCollection == null) return "Drama manager internals not accessible";
    final DramaManager dm = ModGame.dm();
    Beat target = null;
    String why = null;
    HashSet pool = poolCopy(dm);
    List conflict = conflictCopy(dm);
    Iterator it = pool.iterator();
    while (it.hasNext()) {
      Object o = it.next();
      if (!(o instanceof Beat)) continue;
      Beat b = (Beat) o;
      if (!beatName.trim().equalsIgnoreCase(b.getBeatName())) continue;
      boolean inConflict = false;
      for (int i = 0; i < conflict.size(); i++) if (conflict.get(i) == b) inConflict = true;
      int id = b.getBeatID();
      if (inConflict || (id >= 31 && id <= 35)) {
        target = b;
        break;
      }
      why = "beat " + id + " " + b.getBeatName() + " is not in the conflict set and not 31-35";
    }
    if (target == null) return "Refused: " + (why != null ? why : "no unused beat named '" + beatName + "'");
    if (target.getBeatID() == 31 && !(ModGame.tension() >= 2.5f)) { // also refuses an unknown (NaN) tension
      return "Refused: CrisisP1 needs tension 3 (set tension first)";
    }
    takeSide();
    final Beat before = ModGame.activeBeat();
    final boolean played = !follows(before, false, 0); // without any scene that could follow, the drama manager would not even get to this one
    if (played && !follows(before, true, 0)) return "Refused: no scene can follow the running one yet";

    forcing = true;
    final Throwable[] err = new Throwable[1];
    Thread helper = new Thread("FacadeMod-forceBeat") {
      public void run() {
        try {
          if (played) dm.succeedCurrentBeat();
          else dm.failCurrentBeat(0);
        } catch (Throwable t) {
          err[0] = t;
        }
      }
    };
    helper.setDaemon(true);
    long end = System.currentTimeMillis() + to;
    try {
      dm.setManuallySelectedBeat(target);
      fManualMode.setBoolean(dm, true);
      helper.start();
      while (helper.isAlive() && System.currentTimeMillis() < end) {
        dm.releaseChooseThread();
        try {
          Thread.sleep(20);
        } catch (InterruptedException ignored) {
        }
      }
    } catch (Throwable t) {
      err[0] = t;
    } finally {
      try {
        fManualMode.setBoolean(dm, false);
      } catch (Throwable t) {
        ModLog.error("story", "COULD NOT RESTORE manualTestMode: " + t);
      }
      // wake any other thread that might have entered chooseBeat while manual mode was on
      for (int i = 0; i < 5; i++) {
        try {
          dm.releaseChooseThread();
          Thread.sleep(10);
        } catch (Throwable ignored) {
        }
      }
      forcing = false;
    }
    if (helper.isAlive()) return "Force beat timed out after " + to + " ms; manual mode restored, story may be stalled";
    if (err[0] != null) return "Force beat error: " + err[0];
    Beat now = ModGame.activeBeat();
    if (now == target) {
      BeatStatusWME s = ModGame.beatStatusWME(); // the drama manager has changed over; now the old scene has to stop (see endScene)
      if (s != null) {
        s.setAbortReason(0);
        s.setStatus(6);
      }
      return "Forced beat " + target.getBeatID() + " " + target.getBeatName();
    }
    return now == null ? "Failed: " + standstill() : "Force attempted; active beat is now " + describeActive();
  }

  private static String describeActive() {
    Beat b = ModGame.activeBeat();
    return b == null ? "no active beat" : b.getBeatID() + " " + b.getBeatName();
  }

  /** Past tension 1 the game does not allow a neutral affinity (Java would stop at the next scene): picks a side by chance, as Trip does. */
  private static String takeSide() {
    try {
      StoryStatusWME s = ModGame.storyStatus();
      if (s == null || s.getAffinity() != 0 || !(ModGame.tension() > 1f)) return "";
      int side = Math.random() < 0.5 ? -1 : 1;
      s.setAffinity(side);
      return "; affinity -> " + ModGame.affinityName(side);
    } catch (Throwable t) {
      return "";
    }
  }

  // ---------------------------------------------------------------- story values

  /**
   * Sets affinity (-2..2; -1 Grace, 0 neutral, 1 Trip). Moderate. Past tension 1, neutral is "corrected"
   * by Trip to a random side; the game itself clamps to +-1.
   */
  public static String setAffinity(final int affinity) {
    if (affinity < -2 || affinity > 2) return "Affinity must be -2..2";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Set affinity " + ModGame.affinityName(affinity), new ModTask() {
        public String run() {
          return setAffinity(affinity);
        }
      });
    }
    try {
      StoryStatusWME s = ModGame.storyStatus();
      if (s == null) return "No StoryStatusWME yet";
      s.setAffinity(affinity);
      String r = "Affinity = " + ModGame.affinityName(affinity);
      if (affinity == 0 && ModGame.tension() > 1.5f) r += " (warning: past tension 1 Trip re-randomises neutral)";
      return r;
    } catch (Throwable t) {
      return "Set affinity failed: " + t;
    }
  }

  /** Sets tension 1..3 (TensionStoryValueWME). Moderate: Trip's code also writes it. */
  public static String setTension(final float value) {
    if (!ModGame.finite(value) || value < 1f || value > 3f) return "Tension must be 1..3";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Set tension " + ModGame.fmt(value), new ModTask() {
        public String run() {
          return setTension(value);
        }
      });
    }
    String e = value > 1f ? greeting() : null; // the crisis would mix with the opening scenes, and the evening run out of scenes later
    return e != null ? e : storyValueNow("TensionStoryValueWME", value);
  }

  /** The four opening scenes are a fixed chain: no act but the first before they have been played. null = they have. */
  private static String greeting() {
    Beat b = ModGame.activeBeat();
    if (b == null || b.getBeatID() > 3) return null;
    return "Not now: the greeting comes first (now: " + ModBeatText.title(b.getBeatName()) + "). \"Skip beat\" takes you on, one scene at a time";
  }

  /**
   * Jumps to an act (2 = tier 2, 3 = crisis): sets tension, makes affinity +-1 if neutral, then ends the current beat.
   */
  public static String jumpToAct(final int act) {
    if (act != 2 && act != 3) return "Act must be 2 or 3";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Jump to act " + act, new ModTask() {
        public String run() {
          return jumpToAct(act);
        }
      });
    }
    String e = needDm();
    if (e != null) return e;
    Beat b = ModGame.activeBeat();
    if (b == null && standstill().indexOf("stands still") >= 0) return goOn(act);
    e = needActiveBeat();
    if (e != null) return e;
    int beatId = b.getBeatID();
    e = greeting();
    if (e != null) return e;
    // 31+ = crisis, therapy game, revelations, endings: aborting them breaks the ending logic
    if (beatId >= 31) return "Refused: already in Act III (beat " + beatId + " " + ModBeatText.title(ModGame.beatIdName(beatId))
        + "); jumping now would abort it";
    float t = Float.NaN;
    try {
      t = ModSnapshot.latest().tension;
    } catch (Throwable ignored) {
    }
    if (!Float.isNaN(t) && t >= act) return "Refused: tension is already " + t + " (act " + (t >= 3 ? 3 : (t >= 2 ? 2 : 1)) + ")";
    return endScene(false, 0, act, "Act " + (act == 2 ? "II" : "III") + ", dropped:");
  }

  /** Sets any StoryMemory story value by WME class name (e.g. "TensionStoryValueWME"). */
  public static String setStoryValue(final String wmeClassName, final float value) {
    if (wmeClassName == null || wmeClassName.trim().length() == 0) return "Story value name is empty";
    if (!ModGame.finite(value)) return "Value must be finite";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Set " + wmeClassName, new ModTask() {
        public String run() {
          return setStoryValue(wmeClassName, value);
        }
      });
    }
    return storyValueNow(wmeClassName.trim(), value);
  }

  private static String storyValueNow(String name, float value) {
    try {
      StoryMemory m = ModGame.storyMemory();
      if (m == null) return "No story memory";
      m.setStoryValue(name, value);
      return name + " = " + ModGame.fmt(value);
    } catch (Throwable t) {
      return "Set " + name + " failed: " + t;
    }
  }

  /**
   * All decoded story values (game_internals 2.4) as {name, value text} String[2] pairs:
   * every StoryValueWME in StoryMemory (the game has exactly one, TensionStoryValueWME, shown with its act name),
   * followed by the StoryStatusWME fields (beat count, current/previous beat, affinity, topic-beat pacing,
   * last NLU start, and the two dead fields storySegment / dramaManagerEnabled, marked "no effect").
   * Empty while StoryMemory does not exist yet. Prefer the worker (ModEngine.query); it only takes brief
   * WorkingMemory/WME monitors.
   */
  public static List storyValues() {
    ArrayList out = new ArrayList();
    try {
      String[] classes = { "TensionStoryValueWME" }; // the only StoryValueWME subclass in the game
      for (int c = 0; c < classes.length; c++) {
        List l = ModGame.wmes("StoryMemory", classes[c]);
        for (int i = 0; i < l.size(); i++) {
          Object o = l.get(i);
          if (!(o instanceof StoryValueWME)) continue;
          float v = ((StoryValueWME) o).getValue();
          String text = ModGame.fmt(v);
          if ("TensionStoryValueWME".equals(classes[c])) text = text + " (" + ModGame.tensionName(v) + ")";
          out.add(new String[] { classes[c], text });
        }
      }
    } catch (Throwable ignored) {
    }
    try {
      StoryStatusWME s = ModGame.storyStatus();
      if (s != null) {
        int cur = s.getCurrentBeat(), prev = s.getPreviousBeat(), aff = s.getAffinity();
        out.add(new String[] { "StoryStatusWME.beatCount", String.valueOf(s.getBeatCount()) });
        out.add(new String[] { "StoryStatusWME.currentBeat", cur + " (" + ModGame.beatIdName(cur) + ")" });
        out.add(new String[] { "StoryStatusWME.previousBeat", prev + " (" + ModGame.beatIdName(prev) + ")" });
        out.add(new String[] { "StoryStatusWME.affinity", aff + " (" + ModGame.affinityName(aff) + ")" });
        out.add(new String[] { "StoryStatusWME.beatCountOfLastGreetingBeat", String.valueOf(s.getBeatCountOfLastGreetingBeat()) });
        out.add(new String[] { "StoryStatusWME.storyTopicBeatCount", String.valueOf(s.getStoryTopicBeatCount()) });
        long nlp = s.getNLPProcessingStarted();
        out.add(new String[] { "StoryStatusWME.NLPProcessingStarted",
            nlp <= 0 ? String.valueOf(nlp) : nlp + " (" + ((System.currentTimeMillis() - nlp) / 1000) + " s ago)" });
        out.add(new String[] { "StoryStatusWME.storySegment", s.getStorySegment() + " (no effect)" });
        out.add(new String[] { "StoryStatusWME.dramaManagerEnabled", s.getDramaManagerEnabled() + " (no effect)" });
      }
    } catch (Throwable ignored) {
    }
    return out;
  }

  // ---------------------------------------------------------------- therapy game / endings

  /**
   * Ending preset via the therapy calculus (safe-ish; best during TherapyGame beat 33). finishNow also sets
   * maxNumMixinsTimeout = numMixinsPlayed so the therapy game ends at its next check.
   */
  public static String presetEnding(final int ending, final boolean finishNow) {
    if (ending < ENDING_GTR || ending > ENDING_SELF_AND_RELATIONSHIP) return "Ending must be 0..4";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Ending preset", new ModTask() {
        public String run() {
          return presetEnding(ending, finishNow);
        }
      });
    }
    try {
      int thr = TherapyGameState.calculusScoreThreshold;
      if (thr < 1) thr = 1;
      int ctr = TherapyGameState.numMixinsPlayed;
      boolean g = ending == ENDING_GTR || ending == ENDING_SELF_ONLY || ending == ENDING_SELF_AND_RELATIONSHIP;
      boolean t = ending == ENDING_GTR;
      boolean r = ending == ENDING_GTR || ending == ENDING_RELATIONSHIP_ONLY || ending == ENDING_SELF_AND_RELATIONSHIP;
      TherapyGameState.calculusScore_F_G = 0;
      TherapyGameState.calculusScore_F_T = 0;
      TherapyGameState.calculusScore_F_R = 0;
      TherapyGameState.calculusScore_RM_G = 0;
      TherapyGameState.calculusScore_RM_T = 0;
      TherapyGameState.calculusScore_RM_R = 0;
      TherapyGameState.calculusScore_AA_G = g ? thr : 0;
      TherapyGameState.calculusScore_AA_T = t ? thr : 0;
      TherapyGameState.calculusScore_AA_R = r ? thr : 0;
      TherapyGameState.calculusScoreWhenCtr_AA_G = g ? ctr : -1;
      TherapyGameState.calculusScoreWhenCtr_AA_T = t ? ctr : -1;
      TherapyGameState.calculusScoreWhenCtr_AA_R = r ? ctr : -1;
      if (finishNow) TherapyGameState.maxNumMixinsTimeout = ending == ENDING_NO_REVELATIONS ? 0 : ctr;
      String warn = "";
      int active = ModSnapshot.latest().activeBeatId;
      if (active >= 0 && active < 33) warn = " (warning: applied before the therapy game; its init may overwrite scores)";
      if (active > 34) warn = " (warning: revelations were already built; may have no effect)";
      return "Ending preset: " + ENDING_NAMES[ending] + (finishNow ? ", therapy game ends at next check" : "") + warn;
    } catch (Throwable t2) {
      return "Ending preset failed: " + t2;
    }
  }

  /** TherapyGameState.state.AddToScore(topic 59..61, focus 0..2, delta). Safe. */
  public static String therapyScore(final int topic, final int focus, final int delta) {
    if (topic < 59 || topic > 61) return "Topic must be 59 (AA), 60 (F) or 61 (RM)";
    if (focus < 0 || focus > 2) return "Focus must be 0 (Grace), 1 (Trip) or 2 (relationship)";
    if (delta < -10 || delta > 10 || delta == 0) return "Delta must be -10..10 and non-zero";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Therapy score", new ModTask() {
        public String run() {
          return therapyScore(topic, focus, delta);
        }
      });
    }
    try {
      if (TherapyGameState.state == null) return "TherapyGameState not initialised";
      TherapyGameState.state.AddToScore(topic, focus, delta);
      return "Therapy score " + ModGame.storyTopicName(topic) + " / " + ModGame.charFocusName(focus)
          + (delta > 0 ? " +" : " ") + delta;
    } catch (Throwable t) {
      return "Therapy score failed: " + t;
    }
  }

  /** Sets currentStoryTopic (58..61). Safe; sticks until the next mix-in. */
  public static String setTherapyTopic(final int topic) {
    if (topic < 58 || topic > 61) return "Topic must be 58..61";
    return staticInt("currentStoryTopic", topic, "Therapy topic = " + ModGame.storyTopicName(topic));
  }

  /** Sets currentCharFocus (-1..2). Safe; sticks until the next mix-in. */
  public static String setTherapyFocus(final int focus) {
    if (focus < -1 || focus > 2) return "Focus must be -1..2";
    return staticInt("currentCharFocus", focus, "Therapy focus = " + ModGame.charFocusName(focus));
  }

  /** Sets the therapy narrative mood currentMood (-1..7). Safe; sticks until the next mix-in. */
  public static String setTherapyMood(final int mood) {
    if (mood < -1 || mood > 7) return "Therapy mood must be -1..7";
    return staticInt("currentMood", mood, "Therapy mood = " + ModGame.therapyMoodName(mood));
  }

  private static String staticInt(final String field, final int value, final String msg) {
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Set " + field, new ModTask() {
        public String run() {
          return staticInt(field, value, msg);
        }
      });
    }
    try {
      Class c = ModGame.loadClass("facade.util.TherapyGameState");
      c.getField(field).setInt(null, value);
      return msg;
    } catch (Throwable t) {
      return "Set " + field + " failed: " + t;
    }
  }

  /** Whether DramaManager.storyComplete is set (worker or EDT). */
  public static boolean storyComplete() {
    initReflection();
    try {
      DramaManager d = ModGame.dm();
      return d != null && fStoryComplete != null && fStoryComplete.getBoolean(d);
    } catch (Throwable t) {
      return false;
    }
  }
}
