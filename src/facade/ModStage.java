package facade;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.LinkedList;
import java.util.List;

import wm.WorkingMemory;

import facade.characters.wmedef.BodyResourceWME;
import facade.nativeinterface.NativeAnimationInterface;
import facade.primact.PushMultipleAnimationScripts;
import facade.util.Point3D;
import facade.util.Staging;

/**
 * Plays what the AI story engine decides (notes/remaster_spec.md section 3): voice lines through the game's own sound
 * engine and lip sync, and stage directions through the game's own behaviours (ModAbl, notes/abl_goals.md).
 *
 * All state lives on one thread ("FacadeMod-stage", 20 ms tick). Public methods only post to it.
 */
public final class ModStage {
  static final int G = ModGame.GRACE, T = ModGame.TRIP, P = ModGame.PLAYER;
  private static final int PRIO = 70;
  /** Push to audible sound. */
  private static final int START_LATENCY = 90;
  private static final int TAIL = 150; // scripts that end by themselves just after the sound are left alone

  /** Receives results on the stage thread. */
  interface Listener {
    void cue(int cue, String state);

    /** The line begins: position between the ears (-1 left, 1 right), distance, heard through the closed front door. */
    void start(int cue, float pan, float dist, boolean shut);

    void acted(int act, boolean ok);
  }

  private static final class Voice {
    int cue, ch, script, dur, mood, strength, gap;
    String look, doing, text;
    long startAt;
    boolean scriptDone;
    PushMultipleAnimationScripts act;
  }

  private static final class Timer {
    final long at;
    final int ch;
    final Runnable run;

    Timer(long at, int ch, Runnable run) {
      this.at = at;
      this.ch = ch;
      this.run = run;
    }
  }

  private ModStage() {}

  private static final LinkedList JOBS = new LinkedList();
  private static final LinkedList QUEUE = new LinkedList(); // Voice
  private static final ArrayList TIMERS = new ArrayList();
  private static final HashMap ACTS = new HashMap(); // Integer act -> Object[]{Goal, Long until}
  private static Thread thread;
  private static volatile boolean running;
  private static volatile Listener listener;

  private static volatile Voice current;
  private static boolean hold;
  private static long lastEnd;
  private static int lastSpeaker = -1;
  private static final long[] lastSpoke = new long[2];
  private static final ModAbl.Goal[] legs = new ModAbl.Goal[2];
  private static final long[] legsAt = new long[2];
  private static final long[] awayUntil = new long[2];      // looks or turns away on purpose
  private static final boolean[] offstage = new boolean[2]; // kitchen or gone: no automatic approach
  private static final boolean[] keepArms = new boolean[2];
  private static final long[] stayUntil = new long[2];      // went somewhere on purpose: no drifting back yet
  // Trip's drink run (notes/abl_goals.md 7.3): 0 none, 1 setting up, 2 waiting for a free body, 3 posted, 4 running
  private static int drinks, drinksTry, bodyFreeSeen;
  private static int guestKind = 5001;  // what the guest drinks: another one is the same again
  private static int wanted;            // the drink picked in the mod menu: he makes that one from then on
  private static boolean barStuck;     // the game's own drink run got stuck once tonight: from then on he only fetches the guest's glass
  private static long decidedAt;
  private static ModAbl.Goal holdsOut;  // the offer of a glass that he has fetched
  private static long drinksAt, drinksNext, servedSince;
  private static long barSince;         // another round: when he arrived behind the bar
  private static boolean carried, guestTook; // the game's own run: he had glasses in his hands; the guest took theirs
  private static boolean firstRound;    // the game's own run has worked once; after that the glasses stand about anywhere
  private static boolean graceFetches;
  private static final ArrayList drinkSetup = new ArrayList();
  private static final ModAbl.Goal[] arms = new ModAbl.Goal[2];
  private static boolean autoStaging;
  private static long nextAuto;
  private static final boolean[] thinking = new boolean[2];
  private static int doorway = -1;       // who stands in the open door
  private static long doorOpenedAt;
  private static boolean doorOpen;       // opened for the guest and not closed by us since
  private static int doorBy = -1;        // on the way to open it: no other steps or gestures until it is open
  private static long doorAskedAt;
  private static boolean doorForced;
  private static ModAbl.Goal fetching;   // Grace picks up her own glass: legs and left arm are hers until it is done
  private static boolean offered;        // the guest has been told about the glass of this round
  private static volatile boolean ended; // ModEnding owns their bodies: nothing here moves them any more

  static void start(Listener l) {
    listener = l;
    synchronized (JOBS) {
      if (running) return;
      running = true;
    }
    thread = new Thread("FacadeMod-stage") {
      public void run() {
        loop();
      }
    };
    thread.setDaemon(true);
    thread.setPriority(Thread.NORM_PRIORITY + 1);
    thread.start();
  }

  static void post(Runnable r) {
    synchronized (JOBS) {
      JOBS.addLast(r);
      JOBS.notifyAll();
    }
  }

  private static void loop() {
    long lastErr = 0;
    while (true) {
      try {
        Runnable r = null;
        synchronized (JOBS) {
          if (JOBS.isEmpty()) JOBS.wait(20);
          if (!JOBS.isEmpty()) r = (Runnable) JOBS.removeFirst();
        }
        if (r != null) r.run();
        tick(System.currentTimeMillis());
      } catch (Throwable t) {
        long now = System.currentTimeMillis();
        if (now - lastErr > 2000) {
          lastErr = now;
          ModLog.warn("stage", "stage loop: " + t);
        }
      }
    }
  }

  // ================================================================================================ voices

  static void voice(final int cue, final int ch, final int script, final int dur, final int mood, final int strength,
      final String look, final String doing, final int gap, final String text) {
    post(new Runnable() {
      public void run() {
        if (!ModGame.validActor(ch) || script < 0 || ended) {
          tell(cue, ended ? "cut" : "fail");
          return;
        }
        if (saysTheName(ch, script) || SLOTS != null && !SLOTS[ch].contains(new Integer(script))) { // it could be one of the recorded scripts of 2005
          ModLog.warn("stage", "line " + cue + ": script " + script + " is not a voice slot of " + ModGame.charName(ch) + ", not played");
          tell(cue, "fail");
          return;
        }
        Voice v = new Voice();
        v.cue = cue;
        v.ch = ch;
        v.script = script;
        v.dur = Math.max(100, dur);
        v.mood = mood;
        v.strength = strength;
        v.look = look;
        v.doing = doing;
        v.gap = gap;
        v.text = text;
        QUEUE.addLast(v);
      }
    });
  }

  /** The real length of a line whose sound was still being made when it was queued. Unknown or finished lines are ignored. */
  static void length(final int cue, final int ms) {
    post(new Runnable() {
      public void run() {
        Voice v = find(cue);
        if (v == null) return;
        int old = v.dur;
        v.dur = Math.max(100, ms);
        if (ModDebug.enabled()) ModLog.info("stage", "line " + cue + (v == current ? " (playing)" : " (queued)") + ": " + old + " -> " + v.dur + " ms");
        if (v == current) ModSubtitles.until(v.ch, v.text, v.startAt + v.dur + 700);
      }
    });
  }

  private static Voice find(int cue) {
    if (current != null && current.cue == cue) return current;
    for (Iterator it = QUEUE.iterator(); it.hasNext();) {
      Voice v = (Voice) it.next();
      if (v.cue == cue) return v;
    }
    return null;
  }

  /** Length of a queued or playing line, -1 when there is none (stage thread or tests). */
  static int lengthOf(int cue) {
    Voice v = find(cue);
    return v == null ? -1 : v.dur;
  }

  static void hold(final boolean on) {
    post(new Runnable() {
      public void run() {
        hold = on;
      }
    });
  }

  /** Stops the line being spoken and drops everything queued. */
  static void cut() {
    post(new Runnable() {
      public void run() {
        Voice c = current;
        current = null;
        if (c != null) {
          silence(c);
          lastEnd = System.currentTimeMillis();
          tell(c.cue, "cut");
          ModSubtitles.clear();
        }
        while (!QUEUE.isEmpty()) tell(((Voice) QUEUE.removeFirst()).cue, "cut");
        hold = false;
      }
    });
  }

  /**
   * Stops the sound of a line. abortAnimationScripts raises a blocking native assertion dialog when the script has
   * already completed (which can be before its sound ends), so the check and the call run on the character's own
   * thread, the one that also processes completions. A finished script is cut by pushing the silent slot.
   */
  private static void silence(final Voice v) {
    ModAbl.onThread(v.ch, new Runnable() {
      public void run() {
        if (v.act.getCompletionStatus() == 0) NativeAnimationInterface.abortAnimationScripts(v.ch, 7);
        else if (SILENT[v.ch] >= 0) {
          NativeAnimationInterface.pushMultipleAnimationScripts(v.ch, SILENT[v.ch], -1, -1, -1, 7, new PushMultipleAnimationScripts());
        }
      }
    });
  }

  /** The voice slots (index = character): the scripts without a recording, the only ones that are pushed here. null = list not readable. */
  private static final HashSet[] SLOTS = slots();

  private static HashSet[] slots() {
    HashSet[] out = { new HashSet(), new HashSet() };
    try {
      java.io.BufferedReader r = new java.io.BufferedReader(new java.io.FileReader(new java.io.File(ModDebug.modDir(), "llm/data/slots.json")));
      StringBuffer sb = new StringBuffer();
      for (int c = r.read(); c >= 0; c = r.read()) sb.append((char) c);
      r.close();
      java.util.regex.Matcher m = java.util.regex.Pattern.compile("\"(grace|trip)\"\\s*:\\s*\\[|\"script\"\\s*:\\s*(\\d+)").matcher(sb.toString());
      int ch = -1;
      while (m.find()) {
        if (m.group(1) != null) ch = m.group(1).equals("grace") ? G : T;
        else if (ch >= 0 && !saysTheName(ch, Integer.parseInt(m.group(2)))) out[ch].add(new Integer(m.group(2)));
      }
    } catch (Throwable t) {
      ModLog.warn("stage", "no list of voice slots (see Status in the launcher): " + t);
    }
    return out[G].isEmpty() || out[T].isEmpty() ? null : out;
  }

  /** In the place of these scripts the engine plays the recording of 2005 in which the guest's name is said, whoever pushes them (notes/native_api.md 2.1). */
  static boolean saysTheName(int ch, int script) {
    return ch == G ? script >= 198 && script <= 205 : script >= 303 && script <= 310;
  }

  private static final int[] SILENT = silentScripts();

  private static int[] silentScripts() {
    int[] out = { -1, -1 };
    try {
      java.io.BufferedReader r = new java.io.BufferedReader(new java.io.FileReader(new java.io.File(ModDebug.modDir(), "slots-silence.txt")));
      java.util.StringTokenizer st = new java.util.StringTokenizer(r.readLine());
      out[0] = Integer.parseInt(st.nextToken());
      out[1] = Integer.parseInt(st.nextToken());
      r.close();
      for (int c = 0; c < 2; c++) if (saysTheName(c, out[c])) out[c] = -1; // a finished script needs none: its mouth is closed, and the slots make no sound
    } catch (Throwable t) {
      ModLog.warn("stage", "no silent slots (see Status in the launcher): " + t);
    }
    return out;
  }

  private static void tell(int cue, String st) {
    Listener l = listener;
    if (l != null) l.cue(cue, st);
  }

  private static Voice tail; // its line is over, its mouth may still be moving
  private static long tailAt;

  private static void begin(final Voice v, long now) {
    current = v;
    if (tail != null && tail.ch == v.ch) tail = null; // the new script replaces the old one
    v.startAt = now;
    int other = 1 - v.ch;
    thinking[v.ch] = false;
    if (v.mood >= 0 && v.mood <= 5) mood(v.ch, v.mood, clamp(v.strength, 0, 3), v.dur / 1000f + 8f);
    int target = look(v.ch, v.look);
    if (target >= 0 && target != v.ch && !movesLegs(v.doing)) turnTo(v.ch, target, 55f);
    if (now > awayUntil[other] && !offstage[other]) gaze(other, 0, v.ch); // the other one listens
    if (v.doing != null && !v.doing.equals("-")) act(v.ch, v.doing, null);
    v.act = new PushMultipleAnimationScripts();
    ModAbl.onThread(v.ch, new Runnable() {
      public void run() {
        NativeAnimationInterface.pushMultipleAnimationScripts(v.ch, v.script, -1, -1, -1, 7, v.act);
      }
    });
    ModSubtitles.line(v.ch, v.text, v.dur + 700);
    lastSpeaker = v.ch;
    lastSpoke[v.ch] = now;
    Listener l = listener; // the helper plays the voice now, from where the character stands
    if (l != null) {
      Point3D pl = pos(P), me = pos(v.ch);
      double rel = Math.toRadians(yawTo(pl, me) - ModNative.rotation(P).y);
      l.start(v.cue, offstage[v.ch] ? 0f : (float) Math.sin(rel), dist(pl, me), ModScene.guestOutside() && doorShut());
    }
    ModLog.info("scene", ModGame.charName(v.ch).toUpperCase() + ": " + v.text);
  }

  private static void tick(long now) {
    for (int i = 0; i < TIMERS.size(); i++) {
      Timer t = (Timer) TIMERS.get(i);
      if (now >= t.at) {
        TIMERS.remove(i--);
        t.run.run();
      }
    }
    if (current != null && !current.scriptDone && current.act != null && current.act.getCompletionStatus() != 0) {
      current.scriptDone = true;
      if (ModDebug.enabled()) ModLog.info("stage", "script " + current.script + " completed after " + (now - current.startAt) + " ms (sound " + current.dur + ")");
    }
    if (current != null && now >= current.startAt + START_LATENCY + current.dur) {
      Voice v = current;
      current = null;
      lastEnd = now;
      lastSpoke[v.ch] = now;
      if (!v.scriptDone) {
        tail = v;
        tailAt = now + TAIL;
      }
      tell(v.cue, "done");
    }
    if (tail != null && now >= tailAt) { // the mouth script is longer than the sound
      Voice v = tail;
      tail = null;
      if (v.act.getCompletionStatus() == 0) {
        if (ModDebug.enabled()) ModLog.info("stage", "script " + v.script + " stopped (sound " + v.dur + ")");
        silence(v);
      }
    }
    if (current == null && !hold && !QUEUE.isEmpty()) {
      Voice v = (Voice) QUEUE.getFirst();
      if (now >= lastEnd + Math.max(0, v.gap)) {
        QUEUE.removeFirst();
        begin(v, now);
      }
    }
    if (!ACTS.isEmpty()) {
      for (Iterator it = ACTS.keySet().iterator(); it.hasNext();) {
        Integer id = (Integer) it.next();
        Object[] a = (Object[]) ACTS.get(id);
        ModAbl.Goal g = (ModAbl.Goal) a[0];
        if (g.active() && now < ((Long) a[1]).longValue()) continue;
        it.remove();
        Listener l = listener;
        if (l != null) l.acted(id.intValue(), g.state() == ModAbl.Goal.DONE);
      }
    }
    if (drinks != 0) drinksTick(now);
    if (doorBy >= 0 || doorOpen) doorTick(now);
    if (autoStaging && now >= nextAuto) {
      nextAuto = now + 700;
      auto(now);
    }
  }

  // ================================================================================================ goals

  private static int clamp(int v, int lo, int hi) {
    return v < lo ? lo : (v > hi ? hi : v);
  }

  private static Integer I(int v) {
    return new Integer(v);
  }

  private static ModAbl.Goal goal(int ch, String sig, Object[] args, boolean staging, long maxMs) {
    return ModAbl.post(ch, sig, args, 0, staging, maxMs, "stage");
  }

  /** Anxious and hurt at strength 1 would also cross the arms or let the eyes wander: take the face-only variants. */
  static void mood(int ch, int type, int strength, float sec) {
    int alt = strength != 1 ? -1 : type == 3 ? 2 : type == 4 ? 1 : -1;
    goal(ch, "SetMood(int, int, int, int, float)", new Object[] { I(type), I(strength), I(alt), I(0), new Float(Math.max(3f, sec)) }, false, 3000);
  }

  static void gaze(int ch, int type, int target) {
    goal(ch, "DoGaze(int, int, int)", new Object[] { I(PRIO), I(drinksBusy(ch) ? 7 : type), I(target) }, false, 3000);
  }

  private static boolean drinksBusy(int ch) {
    return ch == T && drinks != 0;
  }

  /** His hands and legs are needed for something that must not be interrupted. */
  private static boolean busy(int ch) {
    return ended || drinksBusy(ch) || doorBy == ch || ch == G && fetching != null && fetching.active();
  }

  private static ModAbl.Goal legGoal(int ch, String sig, Object[] args, long maxMs) {
    if (busy(ch)) return null;
    ModAbl.cancel(legs[ch]); // a walk that loses the legs would take them back later ("any angle" fallback)
    ModAbl.Goal g = goal(ch, sig, args, true, maxMs);
    legs[ch] = g;
    legsAt[ch] = System.currentTimeMillis();
    return g;
  }

  private static boolean walking(int ch) {
    return legs[ch] != null && legs[ch].active();
  }

  static ModAbl.Goal walkTo(int ch, float x, float z, float yaw, int type) {
    return legGoal(ch, "StagingWalkToPoint(int, Point3D, float, int)", new Object[] { I(PRIO), new Point3D(x, -5f, z), new Float(yaw), I(type) }, 25000);
  }

  private static ModAbl.Goal walkFacing(int ch, Point3D p, int sprite, int type) {
    return legGoal(ch, "StagingWalkToPoint(int, Point3D, int, int)", new Object[] { I(PRIO), new Point3D(p.x, -5f, p.z), I(sprite), I(type) }, 25000);
  }

  private static ModAbl.Goal converse(int ch, float dist, int walk) {
    return legGoal(ch, "StagingConverse(int, int, int, float, int)", new Object[] { I(PRIO), I(P), I(0), new Float(dist), I(walk) }, 20000);
  }

  private static ModAbl.Goal faceSprite(int ch, int target) {
    return legGoal(ch, "StagingFace(int, int)", new Object[] { I(PRIO), I(target) }, 5000);
  }

  /** Arm script on one part (0 left, 1 right, 2 both). */
  private static void arm(int ch, int part, int script) {
    if (busy(ch)) return;
    arms[ch] = goal(ch, "DoGesture(int, int, int, boolean)", new Object[] { I(PRIO), I(part), I(script), new Boolean(true) }, false, 4000);
  }

  private static void later(int ch, long ms, Runnable r) {
    TIMERS.add(new Timer(System.currentTimeMillis() + ms, ch, r));
  }

  private static void armLater(final int ch, final int part, final int script, long ms) {
    later(ch, ms, new Runnable() {
      public void run() {
        arm(ch, part, script);
      }
    });
  }

  /** Arms return to rest after the current line (or after ms when silent). */
  private static void restArms(final int ch, long ms) {
    keepArms[ch] = false;
    final Voice line = current != null && current.ch == ch ? current : null;
    long wait = line != null ? Math.max(ms, line.dur) : ms;
    later(ch, wait, new Runnable() {
      public void run() {
        long left = line != null && line == current ? line.startAt + line.dur - System.currentTimeMillis() : 0;
        if (left > 100) { // the line turned out longer
          later(ch, left, this);
          return;
        }
        if (!keepArms[ch] && !busy(ch)) goal(ch, "DoLowerArms()", null, false, 4000);
      }
    });
  }

  /** Sprite 47 turns from 30 degrees (shut) to about -65 (open). */
  static boolean doorShut() {
    return ModNative.rotation(ModWorld.FRONT_DOOR).y > 12f;
  }

  /** The guest wants the door open: Trip walks over and opens it (Grace, if he is busy). */
  static void openFrontDoor() {
    post(new Runnable() {
      public void run() {
        openDoor(drinksBusy(T) || offstage[T] ? G : T);
      }
    });
  }

  /**
   * Opening the door waits for free arms (priority 40, below every gesture), so whoever opens it does nothing else until
   * it is open. doorTick() lets the engine open it when that takes too long: a guest is never left standing there.
   */
  private static ModAbl.Goal openDoor(int ch) {
    if (doorBy >= 0 || ended) return null; // on the way
    if (!doorShut()) {
      doorOpen = true;
      return null;
    }
    dropArmTimers(ch);
    keepArms[ch] = false;
    ModAbl.cancel(arms[ch]);
    ModAbl.cancel(legs[ch]);
    ModAbl.Goal g = offstage[ch] ? null : legGoal(ch, "StagingOpenDoor(int, int, int)", new Object[] { I(PRIO), I(47), I(0) }, 20000);
    doorBy = ch;
    doorAskedAt = System.currentTimeMillis();
    doorForced = false;
    ModLog.info("stage", "front door: " + ModGame.charName(ch) + (g == null ? " is busy" : " goes to open it"));
    return g;
  }

  /** The guest pushed the open door shut from inside: leave it like that. */
  static void doorShutByGuest() {
    post(new Runnable() {
      public void run() {
        doorOpen = false;
      }
    });
  }

  private static void doorTick(long now) {
    if (doorBy >= 0) {
      if (!doorShut()) {
        ModLog.info("stage", "front door: open after " + (now - doorAskedAt) + " ms" + (doorForced ? " (by the engine)" : ""));
        doorway = doorBy; // he clears the doorway a moment later, so the guest can come in
        doorBy = -1;
        doorOpen = true;
        doorOpenedAt = now;
      } else if (!doorForced && now - doorAskedAt > (legs[doorBy] != null && legs[doorBy].active() ? 5000 : 1200)) {
        doorForced = true;
        ModEngine.beforeNativeWrite();
        NativeAnimationInterface.setAnimEngineInfo(12, doorBy);
      } else if (now - doorAskedAt > 9000) {
        ModLog.warn("stage", "front door: did not open");
        doorBy = -1;
      }
    } else if (doorOpen && now - doorOpenedAt > 1500 && doorShut()) {
      doorOpen = false;
      ModLog.info("stage", "front door: fell shut");
      if (ModScene.guestOutside()) openDoor(drinksBusy(T) || offstage[T] ? G : T);
    }
  }

  /** Puts both arms at rest now, whatever pose they are in (Grace 98, Trip 64: notes/abl_goals.md 7.3). */
  private static void restBothArms(int ch) {
    if (drinksBusy(ch)) return;
    keepArms[ch] = false;
    arm(ch, 0, ch == G ? 98 : 64);
    armLater(ch, 1, ch == G ? 98 : 64, 80);
  }

  private static void dropArmTimers(int ch) {
    for (int i = TIMERS.size() - 1; i >= 0; i--) {
      if (((Timer) TIMERS.get(i)).ch == ch) TIMERS.remove(i);
    }
  }

  // ------------------------------------------------------------------------------------------------ geometry

  static Point3D pos(int id) {
    return ModNative.position(id);
  }

  static float dist(Point3D a, Point3D b) {
    float dx = a.x - b.x, dz = a.z - b.z;
    return (float) Math.sqrt(dx * dx + dz * dz);
  }

  static float yawTo(Point3D from, Point3D to) {
    return Staging.getXZAngleBetweenPoints(from.x, from.z, to.x, to.z);
  }

  static float angleDiff(float a, float b) {
    float d = (a - b) % 360f;
    if (d > 180f) d -= 360f;
    if (d < -180f) d += 360f;
    return Math.abs(d);
  }

  /** A new point at distance d from p in direction yaw (Staging.pointAtAngleAndDist may reuse its argument). */
  private static Point3D at(Point3D p, float yaw, float d) {
    double r = Math.toRadians(yaw - 90.0);
    return new Point3D((float) (p.x + d * Math.cos(r)), p.y, (float) (p.z + d * Math.sin(r)));
  }

  private static void turnTo(int ch, int target, float tolerance) {
    if (walking(ch) || busy(ch)) return;
    if (angleDiff(ModNative.rotation(ch).y, yawTo(pos(ch), pos(target))) > tolerance) faceSprite(ch, target);
  }

  /** Applies a look word; returns the sprite looked at, or -1. */
  private static int look(int ch, String w) {
    if (w == null || w.equals("-")) return -1;
    int target = w.equals("grace") ? G : w.equals("trip") ? T : w.equals("player") ? P : -1;
    if (target == ch) target = 1 - ch;
    if (target >= 0) {
      awayUntil[ch] = 0;
      gaze(ch, 0, target);
      return target;
    }
    awayUntil[ch] = System.currentTimeMillis() + 5000;
    if (w.equals("away")) gaze(ch, 2, P);
    else if (w.equals("down")) gaze(ch, 0, ch);
    return -1;
  }

  // ================================================================================================ stage directions

  static void doAct(final int id, final int ch, final String verb, final String arg) {
    post(new Runnable() {
      public void run() {
        ModAbl.Goal g = null;
        boolean known = true;
        try {
          g = act(ch, verb, arg);
        } catch (Throwable t) {
          known = false;
          ModLog.warn("stage", verb + ": " + ModAbl.unwrap(t));
        }
        if (id == -1 && g == null && walks(verb)) ModLog.warn("stage", ModGame.charName(ch) + " cannot do that right now: busy, or no room"); // the stage remote in the mod menu
        if (id <= 0) return;
        if (g != null) ACTS.put(new Integer(id), new Object[] { g, new Long(System.currentTimeMillis() + 26000) });
        else if (listener != null) listener.acted(id, known && !(walks(verb) && !verb.equals("open_door"))); // no goal: the walk was refused
      }
    });
  }

  private static ModAbl.Goal act(final int ch, String v, String arg) {
    if (ended) return null;
    if (ch == -1) {
      world(v, arg);
      return null;
    }
    if (!ModGame.validActor(ch)) return null;
    final int mate = 1 - ch;
    boolean g = ch == G;
    ModLog.info("stage", ModGame.charName(ch) + " " + v + (arg == null ? "" : " " + arg));
    // ---- legs
    if (walks(v) && !v.endsWith("_kitchen")) offstage[ch] = false;
    if (v.startsWith("go_")) stayUntil[ch] = System.currentTimeMillis() + 25000;
    else if (v.equals("approach_player") || v.equals("come_back")) stayUntil[ch] = 0;
    if (v.equals("approach_player") || v.equals("come_back")) {
      return converse(ch, v.equals("come_back") ? 60f : 50f, 0);
    }
    if (v.equals("approach_spouse")) {
      Point3D a = pos(ch), b = pos(mate);
      if (dist(a, b) < 60f) return faceSprite(ch, mate);
      return walkFacing(ch, at(b, yawTo(b, a), 48f), mate, 0);
    }
    if (v.equals("step_back")) {
      return backAway(ch, dist(pos(ch), pos(P)) + 45f);
    }
    if (v.equals("turn_away")) {
      awayUntil[ch] = System.currentTimeMillis() + 9000;
      gaze(ch, 0, -1);
      return legGoal(ch, "StagingFace(int, int, float)", new Object[] { I(PRIO), I(P), new Float(180f) }, 6000);
    }
    if (v.equals("face_player") || v.equals("face_spouse")) {
      int t = v.equals("face_player") ? P : mate;
      awayUntil[ch] = 0;
      gaze(ch, 0, t);
      return faceSprite(ch, t);
    }
    if (v.equals("go_bar")) return g ? walkTo(ch, -105f, -120f, 270f, 0) : walkTo(ch, -183f, -145f, 90f, 0);
    if (v.equals("go_window")) return nearObject(ch, 46, 95f);
    if (v.equals("go_couch")) return g ? walkTo(ch, 8f, -160f, 200f, 0) : walkTo(ch, -70f, -190f, 202f, 0);
    if (v.equals("go_italy_picture")) return walkTo(ch, -180f, g ? -19f : -40f, 312f, 0);
    if (v.equals("go_wedding_picture")) return nearObject(ch, 38, 80f);
    if (v.equals("go_paintings")) return nearObject(ch, 34, 80f);
    if (v.equals("go_phone")) return nearObject(ch, 10, 60f);
    if (v.equals("go_door")) return walkTo(ch, -93f, g ? 0f : 30f, 218f, 1);
    if (v.equals("go_kitchen") || v.equals("storm_kitchen")) {
      offstage[ch] = true;
      return walkTo(ch, g ? -40f : -10f, 271f, -666f, v.startsWith("storm") ? 3 : 0);
    }
    if (v.equals("look_at")) {
      int o = ModWorld.findObject(arg == null ? "" : arg);
      if (o < 0) return null;
      awayUntil[ch] = System.currentTimeMillis() + 4000;
      gaze(ch, 0, o);
      return null;
    }
    if (v.equals("open_door")) {
      return openDoor(ch);
    }
    if (v.equals("close_door")) doorOpen = false;
    if (v.equals("close_door")) return legGoal(ch, "StagingCloseDoor(int, int, int)", new Object[] { I(PRIO), I(47), I(0) }, 20000);
    // ---- drinks
    if (v.equals("make_drinks")) {
      makeDrinks();
      return null;
    }
    if (v.equals("refill")) {
      refill();
      return null;
    }
    if (v.equals("sip")) {
      goal(ch, "Amb_Sipdrink_SipDrinkOverTime_TakeTheSip(int)", new Object[] { I(P) }, false, 8000);
      later(ch, 3500, new Runnable() {
        public void run() {
          goal(ch, "DoGesture(int, int, int, boolean)", new Object[] { I(PRIO), I(ch == G ? 0 : 1), I(ch == G ? 55 : 185), new Boolean(false) }, false, 4000);
        }
      });
      return null;
    }
    // ---- emotion
    if (v.equals("cry")) {
      mood(ch, 4, 3, 25f);
      gaze(ch, 0, ch);
      return null;
    }
    if (v.equals("think")) return little(ch, 0, 1);
    if (v.equals("react")) return little(ch, 1, 1);
    if (v.equals("kneel") || v.equals("stand_up")) {
      if (g) return null;
      return goal(ch, v.equals("kneel") ? "bRomPrpT2GPA_Body_BodyStuff_kneel()" : "bRomPrpT2GPA_Body_BodyStuff_getUp()", null, false, 8000);
    }
    // ---- arms
    dropArmTimers(ch);
    if (v.equals("arms_down")) {
      keepArms[ch] = false;
      return drinksBusy(ch) ? null : goal(ch, "DoLowerArms()", null, false, 4000);
    }
    if (v.equals("cross_arms")) {
      keepArms[ch] = true;
      arm(ch, 2, g ? 80 : 81);
    } else if (v.equals("hands_on_hips")) {
      keepArms[ch] = true;
      arm(ch, 0, g ? 83 : 66);
      armLater(ch, 1, g ? 89 : 103, 60);
    } else if (v.equals("open_arms")) {
      arm(ch, 0, g ? 129 : 211);
      armLater(ch, 1, g ? 134 : 216, 60);
      restArms(ch, 1800);
    } else if (v.equals("shrug")) {
      arm(ch, 0, g ? 119 : 201);
      armLater(ch, 1, g ? 124 : 206, 60);
      restArms(ch, 1300);
    } else if (v.equals("point")) {
      arm(ch, 0, g ? 86 : 84);
      if (!g) armLater(ch, 0, 93, 450);
      restArms(ch, 1700);
    } else if (v.equals("dismiss")) {
      arm(ch, g ? 1 : 0, g ? 134 : 84);
      if (!g) armLater(ch, 0, 100, 450);
      restArms(ch, 1500);
    } else if (v.equals("suggest")) {
      arm(ch, 0, g ? 86 : 254);
      if (!g) armLater(ch, 0, 255, 500);
      restArms(ch, 2000);
    } else if (v.equals("plead")) {
      arm(ch, 0, g ? 129 : 72);
      armLater(ch, 1, g ? 134 : 78, 60);
      restArms(ch, 2500);
    } else if (v.equals("clear_throat")) {
      arm(ch, g ? 1 : 0, g ? 95 : 87);
      restArms(ch, 900);
    } else {
      ModLog.info("stage", "unknown stage direction: " + v);
    }
    return null;
  }

  private static ModAbl.Goal little(int ch, int type, int strength) {
    return goal(ch, "PerformLittleAction(int, int, int, int)", new Object[] { I(10), I(type), I(-1), I(strength) }, false, 7000);
  }

  private static boolean walks(String v) {
    return v.startsWith("go_") || v.equals("storm_kitchen") || v.equals("approach_player") || v.equals("come_back")
        || v.equals("approach_spouse") || v.equals("step_back") || v.equals("open_door") || v.equals("close_door");
  }

  /** Stage directions that walk or turn: the line must not turn the speaker first. */
  private static boolean movesLegs(String v) {
    return v != null && (walks(v) || v.equals("turn_away") || v.equals("face_player") || v.equals("face_spouse") || v.equals("kneel")
        || v.equals("make_drinks") || v.equals("refill"));
  }

  /**
   * One step back from the guest to this distance, sideways when a wall is behind. A place that only exists after moving
   * it a long way (it could end up on top of the guest) is not used: then nobody moves.
   */
  private static ModAbl.Goal backAway(int ch, float d) {
    Point3D pl = pos(P), me = pos(ch), mate = pos(1 - ch);
    float yaw = yawTo(pl, me);
    float[] offs = { 0f, 35f, -35f, 70f, -70f, 100f, -100f };
    for (int i = 0; i < offs.length; i++) {
      Point3D p = spot(pl, yaw + offs[i], d);
      if (p == null || dist(p, pl) < 45f || !offstage[1 - ch] && dist(p, mate) < 40f) continue;
      return walkFacing(ch, p, P, 2);
    }
    return null;
  }

  /** Keeps a point inside the living room or the hall between it, the front door and the kitchen. */
  static Point3D inside(Point3D p) {
    if (p.z > 20f && p.x > -140f && p.x < 90f) { // the hall
      p.z = Math.min(66f, p.z);
      return p;
    }
    p.x = Math.max(-185f, Math.min(110f, p.x));
    p.z = Math.max(-400f, Math.min(20f, p.z));
    return p;
  }

  private static ModAbl.Goal nearObject(int ch, int obj, float d) {
    Point3D o = pos(obj);
    Point3D p = at(o, yawTo(o, new Point3D(0f, 0f, -193f)), d + (ch == T ? 25f : 0f));
    if (ch == T) p.x += 30f;
    return walkFacing(ch, inside(p), obj, 0);
  }

  private static void world(String v, String arg) {
    ModEngine.beforeNativeWrite();
    if (v.equals("phone_ring")) NativeAnimationInterface.setAnimEngineInfo(17, 0);
    else if (v.equals("phone_stop")) NativeAnimationInterface.setAnimEngineInfo(17, ModWorld.phoneOff());
    else if (v.equals("glass_break")) NativeAnimationInterface.setAnimEngineInfo(20, -1);
    else if (v.equals("music") && arg != null) {
      if (arg.trim().equals("off")) NativeAnimationInterface.music(1, 0);
      else NativeAnimationInterface.music(0, clamp(Integer.parseInt(arg.trim()), 0, 12));
    }
  }

  /** The mod menu asks Trip for a drink of this kind: the same run as when the story sends him. */
  static void order(final int kind) {
    post(new Runnable() {
      public void run() {
        if (ended) return;
        if (drinks != 0 || doorBy == T) {
          ModLog.warn("stage", drinks != 0 ? "Trip is making drinks already" : "Trip is at the door; ask him again in a moment");
          return;
        }
        wanted = guestKind = kind;
        makeDrinks();
      }
    });
  }

  /** Trip mixes and serves with the game's own goal. It only starts when nothing holds his body above priority 60. */
  private static void makeDrinks() {
    if (drinks != 0) return; // on the way
    // somebody has a glass already, or all of them have been put down again (20 is under the floor before the first round): only the guest's is missing or empty
    if (barStuck || firstRound && pos(20).y >= 0f || ModNative.holderOf(20) != -1 || ModNative.holderOf(22) != -1) {
      refill();
      return;
    }
    if (doorBy == T) {
      ModScene.noDrinks("he is at the door");
      return;
    }
    drinksTry = 0;
    beginDrinks();
  }

  /**
   * Another round. The guest holds a glass: to the bar, some time there, back, and the glass is full again (5, 6). The guest holds none (never taken,
   * or put down somewhere): he fetches it from the bar and holds it out like the first one (7 to 9).
   */
  private static void refill() {
    if (drinks != 0) return;
    if (doorBy == T) {
      ModScene.noDrinks("he is at the door");
      return;
    }
    boolean has = ModNative.holderOf(20) == P;
    ModLog.info("stage", has ? "drinks: another round" : "drinks: another round, he fetches a glass");
    drinksAt = System.currentTimeMillis();
    drinksNext = 0;
    barSince = 0;
    dropArmTimers(T);
    stayUntil[T] = drinksAt + 40000;
    drinks = has ? 5 : 7;
    drinksTry = 0;
    toTheBar();
  }

  private static void toTheBar() {
    int d = drinks;
    drinks = 0; // legGoal does not move somebody who makes drinks
    legs[T] = walkTo(T, -183f, -145f, 90f, 0);
    drinks = d;
  }

  /**
   * Another round: he has stood behind the bar long enough to have poured something. He may come from the kitchen, and the guest may stand in his
   * way: after 20 seconds he pours wherever he has got to.
   */
  private static boolean poured(long now) {
    if (barSince == 0) {
      if (dist(pos(T), new Point3D(-183f, 0f, -145f)) > 40f && now - drinksAt < 20000) {
        if (!walking(T) && now - legsAt[T] > 2000) toTheBar();
        return false;
      }
      barSince = now;
    }
    return now - barSince > 5000;
  }

  private static void beginDrinks() {
    drinks = 1;
    offered = false;
    drinksAt = System.currentTimeMillis();
    drinksNext = 0;
    bodyFreeSeen = 0;
    servedSince = 0;
    carried = guestTook = false;
    graceFetches = false;
    dropArmTimers(T);
    ModAbl.cancel(legs[T]);
    ModAbl.cancel(arms[T]);
    int[] trips = { 5017, 5015, 5003 }, guests = { 5001, 5015, 5016, 5014 };
    int[] d = { wanted > 0 ? wanted : guests[(int) (Math.random() * guests.length)], trips[(int) (Math.random() * trips.length)], 5000 };
    String[] who = { "Player", "Trip", "Grace" };
    guestKind = d[0];
    drinkSetup.clear();
    for (int i = 0; i < 3; i++) {
      drinkSetup.add(goal(T, "SetFixDrink_" + who[i] + "Drink(int)", new Object[] { I(d[i]) }, false, 5000));
      drinkSetup.add(goal(T, "CreateNew" + who[i] + "Drink(int)", new Object[] { I(d[i]) }, false, 5000));
    }
    drinksDecided();
  }

  /** "What will you have?" is answered: until the game knows that, he waits behind the bar for ever (FixDrinkAtBar_make_loopUntilDrinksDecided). */
  private static void drinksDecided() {
    decidedAt = System.currentTimeMillis();
    drinkSetup.add(goal(T, "SucceedGoal(String)", new Object[] { "AmbInit_Fixdrinkopt()" }, false, 5000));
    drinkSetup.add(goal(T, "SucceedGoal(String)", new Object[] { "Amb_Fixdrinkopt()" }, false, 5000));
  }

  /** Legs, both arms and torso can be taken at priority 60. */
  private static boolean bodyFree() {
    List l = ModGame.wmes("TripMemory", "BodyResourceWME");
    for (int i = 0; i < l.size(); i++) {
      BodyResourceWME r = (BodyResourceWME) l.get(i);
      int id = r.getResourceID();
      if ((id == 0 || id == 1 || id == 2 || id == 4) && r.getOwner() != null && r.getResourcePriority() > 60) return false;
    }
    return l.size() > 0;
  }

  private static boolean drinkGoalAlive() {
    List l = WorkingMemory.lookupReflectionWMEBySignature("TripMemory", "GoalStepWME", "LongTermBehavior_FixDrink()");
    return l != null && l.size() > 0;
  }

  private static void endDrinks(String why) {
    ModLog.info("stage", "drinks: " + why);
    drinks = 0;
    if (!why.equals("done")) {
      stayUntil[T] = 0; // nothing keeps him behind the bar
      ModScene.noDrinks(why);
    } else {
      firstRound = true;
      if (!guestTook && ModNative.holderOf(20) == -1) ModScene.onTheBar();
    }
    // his right hand keeps his own glass: only the left arm goes back to rest
    goal(T, "DoGesture(int, int, int, boolean)", new Object[] { I(PRIO), I(0), I(64), new Boolean(false) }, false, 4000);
  }

  private static void drinksTick(long now) {
    if (now < drinksNext) return;
    drinksNext = now + 150;
    if (drinks == 1) {
      for (int i = 0; i < drinkSetup.size(); i++) {
        ModAbl.Goal g = (ModAbl.Goal) drinkSetup.get(i);
        if (g != null && g.active()) return;
      }
      drinks = 2;
    } else if (drinks == 2) {
      bodyFreeSeen = bodyFree() ? bodyFreeSeen + 1 : 0;
      if (bodyFreeSeen >= 2) {
        if (ModGame.tension() == 2f) { // he would wait behind the bar for ever
          endDrinks("not at tension 2");
          return;
        }
        ModAbl.post(T, "bFAskDrink_GoFixDrinkAtBarIfNotAlready()", null, 25, false, 5000, "drinks");
        drinks = 3;
        drinksNext = now + 600;
      } else if (now - drinksAt > 8000) {
        endDrinks("his body never became free");
      }
    } else if (drinks == 3) {
      if (drinkGoalAlive()) {
        drinks = 4;
        graceFetches = true;
        ModLog.info("stage", "drinks: on his way to the bar");
      } else if (drinksTry++ < 1) {
        beginDrinks();
      } else {
        endDrinks("could not start");
      }
    } else if (drinks == 5) {
      if (!poured(now)) return;
      stayUntil[T] = 0;
      drinks = 0;
      legs[T] = converse(T, 50f, 0);
      drinks = 6;
      drinksAt = now;
    } else if (drinks == 6) {
      if (dist(pos(T), pos(P)) > 70f && now - drinksAt < 15500) return;
      if (ModNative.holderOf(20) != P) { // put down in the meantime
        drinks = 7;
        drinksAt = now;
        barSince = 0;
        toTheBar();
        return;
      }
      ModNative.animEngineInfo(7, guestKind);
      drinks = 0;
      ModLog.info("stage", "drinks: the glass is full again");
      ModScene.refilled();
    } else if (drinks == 7) { // behind the bar: the glass goes into his left hand, as in the game's own round
      if (ModNative.holderOf(20) == P) {
        drinks = 5;
        return;
      }
      if (!poured(now)) return;
      if (ModNative.holderOf(20) == T) {
        ModNative.animEngineInfo(7, guestKind);
        stayUntil[T] = 0;
        drinks = 0;
        legs[T] = converse(T, 45f, 0);
        drinks = 8;
        drinksAt = now;
      } else if (drinksTry++ < 4) {
        ModNative.animEngineInfo(7, guestKind);
        ModWorld.unparkGlass(20);
        ModWorld.pickupAnim(T, 20);
        drinksNext = now + 2500;
      } else {
        endDrinks("he could not take the glass");
      }
    } else if (drinks == 8) {
      if (dist(pos(T), pos(P)) > 60f && now - drinksAt < 9000) return;
      ModAbl.cancel(legs[T]);
      holdsOut = goal(T, "StagingObjectOffer(int, int, int)", new Object[] { I(PRIO), I(2), I(0) }, true, 30000); // walks up to 30 and holds it out for 10 s
      ModLog.info("stage", "drinks: holds the glass out to the guest");
      ModScene.offer();
      drinks = 9;
      drinksNext = now + 600;
    } else if (drinks == 9) {
      boolean taken = ModNative.holderOf(20) == P;
      if (!taken && holdsOut != null && holdsOut.active()) return;
      if (!taken && ModNative.holderOf(20) == T && drinksTry++ < 5 && dist(pos(T), pos(P)) > 60f) { // the guest walked away: once more
        drinks = 8;
        drinksAt = now;
        return;
      }
      if (!taken) goal(T, "StagingObjectDrop(int, int, int, int, int)", new Object[] { I(60), I(0), I(7), I(0), I(0) }, true, 20000); // back on the bar, where the guest can take it
      ModLog.info("stage", taken ? "drinks: the guest takes it" : "drinks: not taken, he puts it on the bar");
      drinks = 0;
      if (taken) {
        goal(T, "DoGesture(int, int, int, boolean)", new Object[] { I(PRIO), I(0), I(64), new Boolean(false) }, false, 4000);
        ModScene.refilled();
      } else {
        ModScene.onTheBar();
      }
    } else if (drinks == 4) {
      if (ModNative.holderOf(20) == P) guestTook = true;
      if (ModNative.holderOf(20) == T || ModNative.holderOf(21) == T) carried = true;
      if (!drinkGoalAlive()) {
        endDrinks(carried || guestTook ? "done" : "his run ended without a drink");
        return;
      }
      if (ModNative.holderOf(20) == T) {
        if (!offered && dist(pos(T), pos(P)) < 62f) { // his recorded offer is silent: the story engine gives him a line
          offered = true;
          ModLog.info("stage", "drinks: holds the glass out to the guest");
          ModScene.offer();
        }
        if (servedSince == 0) servedSince = now;
        else if (now - servedSince > 28000) { // the guest keeps moving: he puts the glass down instead
          servedSince = now + 60000;
          goal(T, "SucceedGoal(String)", new Object[] { "LongTermBehavior_FixDrink_BringDrinkToPlayer()" }, false, 5000);
        }
      }
      boolean carries = ModNative.holderOf(20) == T || ModNative.holderOf(21) == T;
      if (!carries && now - drinksAt > 20000 && now - decidedAt > 6000) { // on a very busy computer the answer gets lost: say it again
        ModLog.info("stage", "drinks: still at the bar, the order once more");
        drinkSetup.clear();
        drinksDecided();
      }
      if (now - drinksAt > (carries ? 130000 : 45000)) {
        barStuck = true;
        goal(T, "FailGoal(String)", new Object[] { "LongTermBehavior_FixDrink()" }, false, 5000);
        endDrinks("took too long");
      }
    }
    if (graceFetches && drinks == 4 && !walking(G) && !offstage[G] && (current == null || current.ch != G) && ModNative.holderOf(22) == -1) {
      Point3D glass = pos(22);
      if (glass.y > 40f && dist(glass, new Point3D(-150f, 0f, -105f)) < 90f) {
        graceFetches = false;
        ModAbl.cancel(legs[G]);
        ModAbl.cancel(arms[G]);
        dropArmTimers(G);
        keepArms[G] = false;
        fetching = legs[G] = goal(G, "StagingObjectPickup(int, int, int, int)", new Object[] { I(PRIO), I(22), I(0), I(0) }, true, 20000);
        legsAt[G] = now;
        stayUntil[G] = now + 6000;
      }
    }
  }

  // ================================================================================================ life between lines

  static void setAuto(final boolean on) {
    post(new Runnable() {
      public void run() {
        autoStaging = on;
      }
    });
  }

  static void think(final int who, final boolean on) {
    post(new Runnable() {
      public void run() {
        if (ended) return;
        for (int c = 0; c < 2; c++) {
          if (who >= 0 && who != c) continue;
          if (on && !thinking[c] && !offstage[c] && (current == null || current.ch != c)) {
            gaze(c, 0, P);
            if (c == who || Math.random() < 0.35) little(c, 0, 0);
          }
          thinking[c] = on;
        }
      }
    });
  }

  static void lookAtPlayer() {
    post(new Runnable() {
      public void run() {
        for (int c = 0; c < 2; c++) {
          if (!offstage[c]) gaze(c, 0, P);
        }
      }
    });
  }

  private static boolean inKitchen(int c) {
    Point3D p = pos(c);
    return ModScene.zoneOf(p.x, p.z).equals("kitchen");
  }

  /** After a rehearsal (debug): the normal life between the lines goes on. */
  static void goOn() {
    post(new Runnable() {
      public void run() {
        ended = false;
        barStuck = false;
        autoStaging = true;
        offstage[G] = offstage[T] = false;
      }
    });
  }

  /** A line is being spoken or waits to be spoken. */
  static boolean speaking() {
    return current != null || !QUEUE.isEmpty();
  }

  /**
   * The evening is over: everything that moves them by itself stops, and their legs and arms are free. Returns when that
   * has happened (stage thread), at the latest after a second. From then on only ModEnding moves them.
   */
  static void ending() {
    final boolean[] done = new boolean[1];
    post(new Runnable() {
      public void run() {
        try {
          ended = true;
          autoStaging = false;
          TIMERS.clear();
          while (!QUEUE.isEmpty()) tell(((Voice) QUEUE.removeFirst()).cue, "cut");
          if (drinks != 0) goal(T, "FailGoal(String)", new Object[] { "LongTermBehavior_FixDrink()" }, false, 5000);
          drinks = 0;
          graceFetches = false;
          doorBy = doorway = -1;
          doorOpen = false;
          for (int c = 0; c < 2; c++) {
            ModAbl.cancel(legs[c]);
            ModAbl.cancel(arms[c]);
            keepArms[c] = false;
          }
          world("phone_stop", null);
        } finally {
          synchronized (done) {
            done[0] = true;
            done.notifyAll();
          }
        }
      }
    });
    synchronized (done) {
      try {
        if (!done[0]) done.wait(1000);
      } catch (InterruptedException ignored) {
      }
    }
  }

  private static final Point3D guestAt = new Point3D(0f, 0f, 0f);
  private static float guestYaw;
  private static long guestStill, composedAt;

  private static boolean free(int c, long now) {
    return !offstage[c] && !walking(c) && !busy(c) && now > awayUntil[c] && now > stayUntil[c] && now - legsAt[c] > 2500;
  }

  /** Where someone stands at this angle and distance from the guest, or null when a wall is in the way. */
  private static Point3D spot(Point3D pl, float yaw, float d) {
    Point3D p = at(pl, yaw, d);
    float x = p.x, z = p.z;
    p = inside(p);
    return Math.abs(p.x - x) + Math.abs(p.z - z) > 12f ? null : p;
  }

  /**
   * What the guest sees. Neither may hide the other, and once the guest stands or sits still, whoever spoke last comes
   * into view: nobody should talk to an empty room. True = somebody was sent.
   */
  private static boolean compose(long now, Point3D pl) {
    float yaw = ModNative.rotation(P).y;
    if (dist(pl, guestAt) > 6f || angleDiff(yaw, guestYaw) > 6f) {
      guestAt.x = pl.x;
      guestAt.z = pl.z;
      guestYaw = yaw;
      guestStill = now;
    }
    if (now - guestStill < 2000 || now - composedAt < 5000 || offstage[G] && offstage[T]) return false;
    float[] dir = { yawTo(pl, pos(G)), yawTo(pl, pos(T)) };
    float[] d = { dist(pl, pos(G)), dist(pl, pos(T)) };
    if (!offstage[G] && !offstage[T] && !walking(G) && !walking(T) && angleDiff(dir[G], dir[T]) < 15f && Math.max(d[G], d[T]) < 340f) {
      int near = d[G] <= d[T] ? G : T;
      int who = current != null && current.ch == near || !free(near, now) ? 1 - near : near; // the speaker stays
      if (free(who, now) && (current == null || current.ch != who)) return stepInto(now, pl, who, dir[1 - who], yaw, Math.max(75f, Math.min(130f, d[who])));
    }
    int s = lastSpeaker < 0 ? G : lastSpeaker;
    boolean seen = !offstage[G] && angleDiff(yaw, dir[G]) < 34f || !offstage[T] && angleDiff(yaw, dir[T]) < 34f;
    if (seen || now - guestStill < (current != null ? 2000 : 4000)) return false;
    if (!free(s, now)) s = 1 - s;
    return free(s, now) && stepInto(now, pl, s, offstage[1 - s] ? Float.NaN : dir[1 - s], yaw, 95f);
  }

  /** Sends someone to a free place in the guest's view, at least 24 degrees from the direction to keep clear. */
  private static boolean stepInto(long now, Point3D pl, int who, float clear, float yaw, float d) {
    float[] offs = { 13f, -13f, 25f, -25f, 32f, -32f };
    Point3D best = null;
    float cost = 1e9f;
    for (int i = 0; i < offs.length; i++) {
      if (clear == clear && angleDiff(yaw + offs[i], clear) < 24f) continue;
      Point3D p = spot(pl, yaw + offs[i], d);
      if (p == null) continue;
      float c = dist(p, pos(who)) + Math.abs(offs[i]);
      if (c < cost) {
        cost = c;
        best = p;
      }
    }
    composedAt = now;
    if (best == null) return false;
    ModLog.info("stage", ModGame.charName(who) + " steps into view");
    walkFacing(who, best, P, 0);
    return true;
  }

  /** Where they receive a guest who comes through the front door. */
  static final Point3D HALL_TRIP = new Point3D(-141f, 0f, 10f), HALL_GRACE = new Point3D(-80f, 0f, -8f);

  private static void auto(long now) {
    Point3D pl = pos(P);
    String zone = ModScene.zoneOf(pl.x, pl.z);
    if (doorway >= 0 && !walking(doorway) && now - doorOpenedAt > 1800) {
      restBothArms(doorway); // the door gesture leaves his arm stretched out
      // one on each side of the way in, so that the guest sees both and can walk between them
      walkFacing(doorway, doorway == T ? new Point3D(HALL_TRIP.x, 0f, HALL_TRIP.z) : new Point3D(HALL_GRACE.x, 0f, HALL_GRACE.z), P, 0);
      doorway = -1;
      return;
    }
    if (doorOpen && doorway < 0 && now - doorOpenedAt > 5000 && !zone.equals("outside") && pl.x > -120f) {
      doorOpen = false;
      ModEngine.beforeNativeWrite();
      NativeAnimationInterface.setAnimEngineInfo(13, T); // the door falls shut behind the guest
    }
    for (int c = 0; c < 2; c++) {
      if (offstage[c] && !walking(c) && now - legsAt[c] > 2500 && !inKitchen(c)) offstage[c] = false; // came out of the kitchen
      if (awayUntil[c] > 0 && now > awayUntil[c]) { // the look away is over: back to the guest, or to whoever speaks
        awayUntil[c] = 0;
        if (!offstage[c]) gaze(c, 0, current != null && current.ch != c ? current.ch : P);
      }
    }
    if (zone.equals("outside")) return;
    if (compose(now, pl)) return;
    for (int c = 0; c < 2; c++) {
      if (offstage[c] || walking(c) || busy(c) || now - legsAt[c] < 3500) continue;
      Point3D me = pos(c);
      float d = dist(me, pl);
      if (d < 32f && now > awayUntil[c]) { // nose to nose: step back
        if (backAway(c, 62f) != null) return;
        legsAt[c] = now; // no room: do not try again at once
      }
      boolean mine = lastSpeaker == c || lastSpeaker == -1;
      if (d > 210f && now > awayUntil[c] && now > stayUntil[c] && (mine || now - legsAt[1 - c] > 2500) && !zone.equals("kitchen")) {
        converse(c, 65f, 0); // drift back towards the guest
        return;
      }
      if (current != null && current.ch == c) continue;
      int t = current != null ? current.ch : (lastSpeaker == 1 - c && now - lastSpoke[1 - c] < 2500 ? 1 - c : P);
      if (now > awayUntil[c] && now - lastSpoke[c] > 1500
          && angleDiff(ModNative.rotation(c).y, yawTo(me, pos(t))) > 75f) {
        faceSprite(c, t);
      }
      if (keepArms[c] && now - lastSpoke[c] > 14000) {
        keepArms[c] = false;
        goal(c, "DoLowerArms()", null, false, 4000);
      }
    }
  }
}
