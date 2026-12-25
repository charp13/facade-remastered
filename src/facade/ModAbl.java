package facade;

import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.Hashtable;
import java.util.LinkedList;
import java.util.Set;

import abl.runtime.AblNamedPropertySupport;
import abl.runtime.BehavingEntity;
import abl.runtime.GoalStep;

import facade.nativeinterface.NativeAnimationInterface;
import facade.util.Point3D;

/**
 * Posts goals into Grace's and Trip's own ABL behaviour trees, so the mod can use any behaviour the game registered
 * (walk to a point, look at something, gestures, doors, drinks, throwing the player out) through the game's own staging
 * and animation code instead of fighting it with raw natives.
 *
 * Hook: src/setup/patches.json redirects the one static call in Grace/Trip.decisionCycleSMCall() to this class, which
 * calls the original and then drains the queue. ABL trees may only be changed by their own decision-cycle thread, so
 * everything here that touches a tree runs in pump().
 *
 * Arguments: a GoalStep evaluates its arguments through a reflective Method(int stepId, Object[] frame, BehavingEntity).
 * goalArgs() is that method for our steps and returns the array stored for the step id.
 */
public final class ModAbl {
  /** Our step ids start far above the game's own (a few 10000 per character). */
  private static final int FIRST_ID = 900000;

  /** A posted goal. States are set by the character's thread. */
  public static final class Goal {
    public static final int QUEUED = 0, RUNNING = 1, DONE = 2, FAILED = 3;
    public final int charId;
    public final String signature;
    final Object[] args;
    final short priority;
    final boolean staging;
    public final String tag;
    final int id;
    GoalStep step;
    volatile int state;
    volatile boolean cancel;
    volatile String error;
    public final long posted = System.currentTimeMillis();
    volatile long started, ended;
    long maxMs;

    Goal(int id, int charId, String signature, Object[] args, short priority, boolean staging, String tag) {
      this.id = id;
      this.charId = charId;
      this.signature = signature;
      this.args = args;
      this.priority = priority;
      this.staging = staging;
      this.tag = tag;
    }

    public int state() {
      return state;
    }

    public boolean active() {
      return state == QUEUED || state == RUNNING;
    }

    public String error() {
      return error;
    }

    public String toString() {
      return ModGame.charName(charId) + "." + signature + " " + (state == QUEUED ? "queued" : state == RUNNING ? "running"
          : state == DONE ? "done" : "failed: " + error);
    }
  }

  private ModAbl() {}

  private static final LinkedList[] QUEUES = { new LinkedList(), new LinkedList() };
  private static final ArrayList[] LIVE = { new ArrayList(), new ArrayList() }; // touched only by the owner thread
  private static final Hashtable ARGS = new Hashtable();
  private static final Hashtable KNOWN = new Hashtable(); // "0:signature" -> Boolean
  private static final long[] pumps = new long[2];
  private static int nextId = FIRST_ID;
  private static volatile boolean reflected;
  private static volatile String reflectError;
  private static Constructor goalCtor;
  private static Method argsMethod, addChild, succeedStep, getChildren, getSignature;
  private static Field fAbt;
  private static long lastWarn;

  // ------------------------------------------------------------------------------------- the patched decision-cycle calls

  public static void graceDecisionCycleSMCall() {
    NativeAnimationInterface.graceDecisionCycleSMCall();
    pump(0);
  }

  public static void tripDecisionCycleSMCall() {
    NativeAnimationInterface.tripDecisionCycleSMCall();
    pump(1);
  }

  private static void pump(int ch) {
    pumps[ch]++;
    try {
      ArrayList live = LIVE[ch];
      LinkedList q = QUEUES[ch];
      if (live.size() == 0 && q.isEmpty()) return;
      BehavingEntity e = ModGame.entity(ch);
      if (e == null) return;
      reflect();
      if (reflectError != null) return;
      Object root = fAbt.get(e);
      if (root == null) return;
      if (live.size() > 0) sweep(root, live);
      Object job = null;
      synchronized (q) {
        if (!q.isEmpty()) job = q.removeFirst();
      }
      if (job instanceof Goal) start(root, (Goal) job, live);
      else if (job instanceof Runnable) ((Runnable) job).run();
    } catch (Throwable t) {
      warn("ABL pump for " + ModGame.charName(ch) + ": " + unwrap(t));
    }
  }

  /** Finishes goals that left the tree, cancels those asked to stop or over their time. */
  private static void sweep(Object root, ArrayList live) throws Exception {
    Object[] children = (Object[]) getChildren.invoke(root, null);
    long now = System.currentTimeMillis();
    for (int i = live.size() - 1; i >= 0; i--) {
      Goal g = (Goal) live.get(i);
      boolean present = false;
      for (int k = 0; k < children.length && !present; k++) present = children[k] == g.step;
      if (!present) {
        live.remove(i);
        ARGS.remove(new Integer(g.id));
        g.ended = now;
        g.state = Goal.DONE;
        g.step = null;
        continue;
      }
      if (g.cancel || (g.maxMs > 0 && now - g.started > g.maxMs)) {
        g.cancel = false;
        g.maxMs = 0;
        try {
          succeedStep.invoke(g.step, null); // removes the step and its whole subtree
        } catch (Throwable t) {
          warn("cancel " + g.signature + ": " + unwrap(t));
        }
        return; // the tree changed: look again on the next cycle
      }
    }
  }

  private static void start(Object root, Goal g, ArrayList live) {
    if (g.cancel) {
      g.state = Goal.DONE;
      return;
    }
    try {
      ARGS.put(new Integer(g.id), g.args);
      AblNamedPropertySupport props = null;
      if (g.staging) {
        props = new AblNamedPropertySupport();
        props.setProperty("isStagingGoal", new Boolean(true));
      }
      g.step = (GoalStep) goalCtor.newInstance(new Object[] {
        new Integer(g.id), root,
        new Boolean(false), new Boolean(false), new Boolean(false), // persistent, when succeeds, when fails
        new Boolean(true),  // ignoreFailure: a failing goal just disappears
        new Boolean(true),  // effectOnly: never counts towards the root's success
        new Boolean(false), // teamEffectOnly
        new Short(g.priority), new Short((short) 0),
        new Boolean(false), null, // isAtomic / post memory
        argsMethod, null, null, props, g.signature, null, new Short((short) 0) });
      addChild.invoke(root, new Object[] { g.step });
      g.started = System.currentTimeMillis();
      g.state = Goal.RUNNING;
      live.add(g);
    } catch (Throwable t) {
      ARGS.remove(new Integer(g.id));
      g.error = unwrap(t).toString();
      g.state = Goal.FAILED;
      warn("post " + g.signature + ": " + g.error);
    }
  }

  /** Argument "execute" method of our GoalSteps (called by the ABL runtime). */
  public static Object[] goalArgs(int stepId, Object[] frame, BehavingEntity e) {
    Object[] a = (Object[]) ARGS.get(new Integer(stepId));
    return a == null ? new Object[0] : a;
  }

  private static synchronized void reflect() {
    if (reflected) return;
    reflected = true;
    try {
      Class be = Class.forName("abl.runtime.BehavingEntity");
      Class beh = Class.forName("abl.runtime.Behavior");
      Class msb = Class.forName("abl.runtime.MultiStepBehavior");
      Class step = Class.forName("abl.runtime.Step");
      Class goal = Class.forName("abl.runtime.GoalStep");
      Class method = Class.forName("java.lang.reflect.Method");
      Class str = Class.forName("java.lang.String");
      Class props = Class.forName("abl.runtime.AblNamedPropertySupport");
      Class strs = Class.forName("[Ljava.lang.String;");
      Class objs = Class.forName("[Ljava.lang.Object;");
      goalCtor = goal.getConstructor(new Class[] { Integer.TYPE, beh, Boolean.TYPE, Boolean.TYPE, Boolean.TYPE, Boolean.TYPE,
        Boolean.TYPE, Boolean.TYPE, Short.TYPE, Short.TYPE, Boolean.TYPE, str, method, method, method, props, str, strs, Short.TYPE });
      argsMethod = Class.forName("facade.ModAbl").getMethod("goalArgs", new Class[] { Integer.TYPE, objs, be });
      addChild = msb.getDeclaredMethod("addChild", new Class[] { step });
      addChild.setAccessible(true);
      getChildren = msb.getDeclaredMethod("getChildren", new Class[0]);
      getChildren.setAccessible(true);
      succeedStep = goal.getDeclaredMethod("succeedStep", new Class[0]);
      succeedStep.setAccessible(true);
      getSignature = goal.getDeclaredMethod("getSignature", new Class[0]);
      getSignature.setAccessible(true);
      fAbt = be.getDeclaredField("ABT");
      fAbt.setAccessible(true);
    } catch (Throwable t) {
      reflectError = String.valueOf(t);
      warn("ABL bridge unavailable: " + t);
    }
  }

  // ------------------------------------------------------------------------------------- API (any thread)

  /** True once both characters' patched decision cycles have been seen running. */
  public static boolean ready() {
    return pumps[0] > 0 && pumps[1] > 0 && reflectError == null;
  }

  public static long pumps(int ch) {
    return pumps[ch];
  }

  /**
   * Posts a goal. The signature must be exactly as registered, e.g. "StagingFace(int, int)"; args are Integer, Float,
   * Boolean, String or Point3D objects in order. maxMs > 0 cancels the goal after that time. Returns null if refused.
   */
  public static Goal post(int ch, String signature, Object[] args, int priority, boolean staging, long maxMs, String tag) {
    if (!ModGame.validActor(ch) || signature == null || pumps[ch] == 0) return null;
    if (!registered(ch, signature)) {
      warn(ModGame.charName(ch) + " has no behaviour " + signature);
      return null;
    }
    int id;
    synchronized (ARGS) {
      id = nextId++;
    }
    Goal g = new Goal(id, ch, signature, args == null ? new Object[0] : args, (short) priority, staging, tag);
    g.maxMs = maxMs;
    LinkedList q = QUEUES[ch];
    synchronized (q) {
      if (q.size() > 100) return null;
      q.addLast(g);
    }
    return g;
  }

  public static void cancel(Goal g) {
    if (g != null && g.active()) g.cancel = true;
  }

  /** Runs r on the character's own decision-cycle thread. */
  public static boolean onThread(int ch, Runnable r) {
    if (!ModGame.validActor(ch) || pumps[ch] == 0) return false;
    LinkedList q = QUEUES[ch];
    synchronized (q) {
      if (q.size() > 100) return false;
      q.addLast(r);
    }
    return true;
  }

  /**
   * Asks something on the character's own thread (nothing the character does changes meanwhile) and waits for the answer: null or
   * a text. A character who does not answer within three seconds stands still. Never from Grace's or Trip's thread.
   */
  static String ask(int ch, final ModEngine.Query q) {
    final Object[] box = new Object[2]; // {answer, "done" or "late"}
    boolean ok = onThread(ch, new Runnable() {
      public void run() {
        synchronized (box) {
          if (box[1] != null) return;
          try {
            box[0] = q.query();
          } catch (Throwable t) {
            box[0] = "Failed: " + t;
          }
          box[1] = "done";
          box.notifyAll();
        }
      }
    });
    if (!ok) return "Not now: " + ModGame.charName(ch) + " is not ready yet";
    synchronized (box) {
      long end = System.currentTimeMillis() + 3000;
      try {
        for (long left = 3000; box[1] == null && left > 0; left = end - System.currentTimeMillis()) box.wait(left);
      } catch (InterruptedException ignored) {
      }
      if (box[1] == null) {
        box[1] = "late";
        return "Not now: " + ModGame.charName(ch) + " does not answer";
      }
      return (String) box[0];
    }
  }

  /** Whether the character registered a (non-joint) behaviour with exactly this signature. */
  static boolean registered(int ch, String signature) {
    String key = ch + ":" + signature;
    Object k = KNOWN.get(key);
    if (k != null) return ((Boolean) k).booleanValue();
    boolean ok = true;
    try {
      BehavingEntity e = ModGame.entity(ch);
      Method m = Class.forName("abl.runtime.BehavingEntity").getDeclaredMethod("getRegisteredIndividualBehaviors", new Class[0]);
      m.setAccessible(true);
      Set s = (Set) m.invoke(e, null);
      ok = s.contains(signature);
    } catch (Throwable t) {
      warn("registered(" + signature + "): " + unwrap(t)); // unknown: let ABL decide (a failing goal just disappears)
    }
    KNOWN.put(key, new Boolean(ok));
    return ok;
  }

  /** Signatures of the character's current root goals (for debugging); runs on the character's thread and logs. */
  static void dumpRoot(final int ch) {
    onThread(ch, new Runnable() {
      public void run() {
        try {
          Object root = fAbt.get(ModGame.entity(ch));
          Object[] c = (Object[]) getChildren.invoke(root, null);
          StringBuffer sb = new StringBuffer();
          for (int i = 0; i < c.length; i++) {
            if (i > 0) sb.append(" | ");
            sb.append(c[i] instanceof GoalStep ? String.valueOf(getSignature.invoke(c[i], null)) : c[i].getClass().getName());
          }
          ModLog.info("abl", ModGame.charName(ch) + " root goals (" + c.length + "): " + sb);
        } catch (Throwable t) {
          warn("dumpRoot: " + unwrap(t));
        }
      }
    });
  }

  /** Parses debug arguments: i5 f1.5 bT s:text p1,2,3 (Point3D). */
  static Object parseArg(String s) {
    char c = s.charAt(0);
    String v = s.substring(1);
    switch (c) {
      case 'i': return new Integer(Integer.parseInt(v));
      case 'f': return new Float(Float.parseFloat(v));
      case 'b': return new Boolean(v.startsWith("T") || v.startsWith("t") || v.startsWith("1"));
      case 's': return v;
      case 'p': {
        java.util.StringTokenizer st = new java.util.StringTokenizer(v, ",");
        return new Point3D(Float.parseFloat(st.nextToken()), Float.parseFloat(st.nextToken()), Float.parseFloat(st.nextToken()));
      }
      default: throw new IllegalArgumentException("argument " + s);
    }
  }

  static Throwable unwrap(Throwable t) {
    while (t instanceof InvocationTargetException && ((InvocationTargetException) t).getTargetException() != null) {
      t = ((InvocationTargetException) t).getTargetException();
    }
    return t;
  }

  private static void warn(String s) {
    long now = System.currentTimeMillis();
    synchronized (ARGS) {
      if (now - lastWarn < 200) return;
      lastWarn = now;
    }
    try {
      ModLog.warn("abl", s);
    } catch (Throwable ignored) {
    }
  }
}
