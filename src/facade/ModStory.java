package facade;

import java.lang.reflect.Field;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashSet;
import java.util.IdentityHashMap;
import java.util.Iterator;
import java.util.List;

import dramaman.runtime.Beat;
import dramaman.runtime.DramaManager;
import dramaman.runtime.StoryMemory;
import dramaman.runtime.StoryStatusWME;
import dramaman.runtime.StoryValueWME;

import facade.characters.wmedef.BeatStatusWME;
import facade.util.TherapyGameState;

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

  public static final int SKIP_DRAMA_MANAGER = 0;
  public static final int SKIP_BEAT_STATUS = 1;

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
    if (ModGame.activeBeat() == null) return "No active beat right now (between beats or story over)";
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

  private static final ArrayList REMOVED = new ArrayList();

  /** Puts the beats removed by dropBeats back (the AI story could not start). Returns how many. */
  static int restoreBeats() {
    DramaManager d = ModGame.dm();
    if (d == null) return 0;
    try {
      Field f = ModGame.declaredField(d.getClass(), "beatCollection");
      synchronized (d) {
        ((HashSet) f.get(d)).addAll(REMOVED);
        int n = REMOVED.size();
        REMOVED.clear();
        return n;
      }
    } catch (Throwable t) {
      ModLog.warn("story", "Could not restore the beats: " + t);
      return 0;
    }
  }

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
            REMOVED.add(all[i]);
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

  /** Succeeds the current beat (DramaManager way; chooses the next beat on the worker thread). Moderate. */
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
    try {
      Beat b = ModGame.activeBeat();
      ModGame.dm().succeedCurrentBeat();
      return "Succeeded beat " + b.getBeatID() + " " + b.getBeatName() + "; now " + describeActive();
    } catch (Throwable t) {
      return "Succeed failed: " + t;
    }
  }

  /** Fails (aborts) the current beat with eBeatAbortReason 0..5 (DramaManager way). Moderate. */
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
    try {
      Beat b = ModGame.activeBeat();
      ModGame.dm().failCurrentBeat(reason);
      return "Aborted beat " + b.getBeatID() + " " + b.getBeatName() + " (" + ModGame.abortReasonName(reason) + "); now " + describeActive();
    } catch (Throwable t) {
      return "Fail failed: " + t;
    }
  }

  /**
   * "Safer" skip: marks BeatStatusWME completed (status 5) so Trip's own beat handler succeeds the beat on
   * its ABL thread. With abort = true: sets abortReason and status 6 (trigger unverified). Experimental.
   */
  public static String skipBeatViaStatus(final boolean abort, final int reason) {
    if (abort && (reason < 0 || reason > 5)) return "Abort reason must be 0..5";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(abort ? "Abort beat (status)" : "Complete beat (status)", new ModTask() {
        public String run() {
          return skipBeatViaStatus(abort, reason);
        }
      });
    }
    String e = needActiveBeat();
    if (e != null) return e;
    try {
      BeatStatusWME s = ModGame.beatStatusWME();
      if (s == null) return "No BeatStatusWME in BeatMemory";
      if (abort) {
        s.setAbortReason(reason);
        s.setStatus(6);
        return "BeatStatusWME set to aborted (" + ModGame.abortReasonName(reason) + "); Trip should fail the beat (unverified)";
      }
      s.setStatus(5);
      return "BeatStatusWME set to completed; Trip should succeed the beat shortly (unverified)";
    } catch (Throwable t) {
      return "Status skip failed: " + t;
    }
  }

  /** Skip using either SKIP_DRAMA_MANAGER (succeed) or SKIP_BEAT_STATUS (status 5). */
  public static String skipBeat(int method) {
    return method == SKIP_BEAT_STATUS ? skipBeatViaStatus(false, 0) : succeedBeat();
  }

  /** Ends the story (terminateStory: succeeds the active beat without choosing another). Risky. */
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
    try {
      ModGame.dm().terminateStory();
      return "Story terminated";
    } catch (Throwable t) {
      return "End story failed: " + t;
    }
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

    forcing = true;
    final Throwable[] err = new Throwable[1];
    Thread helper = new Thread("FacadeMod-forceBeat") {
      public void run() {
        try {
          dm.failCurrentBeat(0);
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
    if (now == target) return "Forced beat " + target.getBeatID() + " " + target.getBeatName();
    return "Force attempted; active beat is now " + describeActive();
  }

  private static String describeActive() {
    Beat b = ModGame.activeBeat();
    return b == null ? "no active beat" : b.getBeatID() + " " + b.getBeatName();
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
    return storyValueNow("TensionStoryValueWME", value);
  }

  /**
   * Jumps to an act (2 = tier 2, 3 = crisis): sets tension, makes affinity +-1 if neutral, then ends the current
   * beat (method SKIP_DRAMA_MANAGER aborts it via failCurrentBeat(0); SKIP_BEAT_STATUS marks it complete).
   */
  public static String jumpToAct(final int act, final int method) {
    if (act != 2 && act != 3) return "Act must be 2 or 3";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Jump to act " + act, new ModTask() {
        public String run() {
          return jumpToAct(act, method);
        }
      });
    }
    String e = needActiveBeat();
    if (e != null) return e;
    int beatId = -1;
    try {
      beatId = ModGame.activeBeat().getBeatID();
    } catch (Throwable ignored) {
    }
    // 31+ = crisis, therapy game, revelations, endings: aborting them breaks the ending logic
    if (beatId >= 31) return "Refused: already in Act III (beat " + beatId + " " + ModBeatText.title(ModGame.beatIdName(beatId))
        + "); jumping now would abort it";
    float t = Float.NaN;
    try {
      t = ModSnapshot.latest().tension;
    } catch (Throwable ignored) {
    }
    if (!Float.isNaN(t) && t >= act) return "Refused: tension is already " + t + " (act " + (t >= 3 ? 3 : (t >= 2 ? 2 : 1)) + ")";
    StringBuffer sb = new StringBuffer();
    sb.append(storyValueNow("TensionStoryValueWME", (float) act));
    try {
      StoryStatusWME s = ModGame.storyStatus();
      if (s != null && s.getAffinity() == 0) {
        int side = Math.random() < 0.5 ? -1 : 1;
        s.setAffinity(side);
        sb.append("; affinity -> ").append(ModGame.affinityName(side));
      }
    } catch (Throwable ignored) {
    }
    sb.append("; ");
    sb.append(method == SKIP_BEAT_STATUS ? skipBeatViaStatus(false, 0) : failBeat(0));
    return sb.toString();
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
