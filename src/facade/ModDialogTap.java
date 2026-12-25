package facade;

/**
 * Dialog tap (notes/llm_integration.md 2.3, hook H9). The mod's replacement PushTripDialogAnimation /
 * PushGraceDialogAnimation primitives call record() after pushing a line, on Grace's or Trip's ABL thread (or the mod
 * worker for ModActions.sayLine). Keeps the last 30 (time, charId, scriptId) entries and a "someone is speaking until"
 * estimate (2.5 s per line; the engine does not tell Java when a line ends).
 *
 * record() never throws and only takes a short lock.
 *
 * The same place keeps the recordings of 2005 silent in a Remastered evening. The engine plays a character's recording only
 * when a dialogue script is pushed, and in the whole game only those two primitives do that (the characters' other animations
 * contain no sound), so what is held back here cannot be heard, whichever behaviour wanted it.
 */
public final class ModDialogTap {
  public static final int CAPACITY = 30;
  public static final long LINE_MS = 2500;

  private static final Object LOCK = new Object();
  private static final long[] TIMES = new long[CAPACITY];
  private static final int[] CHARS = new int[CAPACITY];
  private static final int[] SCRIPTS = new int[CAPACITY];
  private static int head;
  private static int count;
  private static long total;
  private static volatile long speakingUntil;
  private static volatile int lastSpeaker = -1;

  private static volatile Boolean allowed; // only the developer's command "block" sets it
  private static volatile long blockedCount;

  private ModDialogTap() {}

  /**
   * No recording of 2005 may be heard: true for every Remastered evening, from the start of the game to its end. Nothing in
   * the course of the evening (a late or lost AI helper, a voice that fails, the ending) lifts it. False in Enhanced and
   * Classic, which are made of these recordings.
   */
  public static boolean isBlocked() {
    Boolean a = allowed;
    return a != null ? !a.booleanValue() : ModScene.tonight();
  }

  /** The developer's command "block" (ModDebug). */
  static void setBlocked(boolean on) {
    allowed = on ? Boolean.FALSE : Boolean.TRUE;
  }

  public static long blockedCount() {
    return blockedCount;
  }

  /** Called by the dialog primitives before anything else; true = do not play this line. Never throws. */
  public static boolean block(int charId, Object[] scripts) {
    if (!isBlocked()) return false;
    blockedCount++;
    try {
      StringBuffer sb = new StringBuffer("suppressed recorded line ").append(ModGame.charName(charId));
      for (int i = 0; i < scripts.length; i++) {
        if (((Integer) scripts[i]).intValue() >= 0) sb.append(i == 0 ? " " : " + ").append(scripts[i]);
      }
      ModLog.info("tap", sb.append(" (").append(origin()).append(')').toString());
    } catch (Throwable ignored) {
    }
    return true;
  }

  /** Who wanted the line: the mod itself, or the 2005 scene that is running, and how far the evening is. */
  private static String origin() {
    StackTraceElement[] st = new Throwable().getStackTrace();
    for (int i = 0; i < st.length; i++) {
      String c = st[i].getClassName();
      if (c.startsWith("facade.Mod") && !c.equals("facade.ModDialogTap") && !c.startsWith("facade.ModAbl")) {
        return c.substring(7) + "." + st[i].getMethodName();
      }
    }
    dramaman.runtime.Beat b = ModGame.activeBeat();
    return (b == null ? "the game, no scene" : "the game, scene " + b.getBeatName()) + "; evening: " + ModScene.stateText();
  }

  /** Called by the dialog primitives with their original argument array {s1, s2, s3, s4}. */
  public static void record(int charId, Object[] scripts) {
    try {
      if (scripts == null || scripts.length == 0 || !(scripts[0] instanceof Integer)) return;
      int s1 = ((Integer) scripts[0]).intValue();
      if (s1 < 0) return;
      long now = System.currentTimeMillis();
      synchronized (LOCK) {
        TIMES[head] = now;
        CHARS[head] = charId;
        SCRIPTS[head] = s1;
        head = (head + 1) % CAPACITY;
        if (count < CAPACITY) count++;
        total++;
      }
      long until = now + LINE_MS;
      if (until > speakingUntil) speakingUntil = until;
      lastSpeaker = charId;
    } catch (Throwable ignored) {
    }
  }

  /** Oldest-first copy: {timeMs, charId, scriptId} per entry. */
  public static long[][] recent() {
    synchronized (LOCK) {
      long[][] out = new long[count][];
      int start = (head - count + CAPACITY) % CAPACITY;
      for (int i = 0; i < count; i++) {
        int k = (start + i) % CAPACITY;
        out[i] = new long[] { TIMES[k], CHARS[k], SCRIPTS[k] };
      }
      return out;
    }
  }

  /** Estimated end of the line currently being spoken (0 if none yet). */
  public static long speakingUntil() {
    return speakingUntil;
  }

  public static boolean someoneSpeaking() {
    return System.currentTimeMillis() < speakingUntil;
  }

  public static int lastSpeaker() {
    return lastSpeaker;
  }

  /** Lines recorded since the game started. */
  public static long total() {
    synchronized (LOCK) {
      return total;
    }
  }
}
