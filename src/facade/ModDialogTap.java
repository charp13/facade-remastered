package facade;

/**
 * Dialog tap (notes/llm_integration.md 2.3, hook H9). The mod's replacement PushTripDialogAnimation /
 * PushGraceDialogAnimation primitives call record() after pushing a line, on Grace's or Trip's ABL thread (or the mod
 * worker for ModActions.sayLine). Keeps the last 30 (time, charId, scriptId) entries and a "someone is speaking until"
 * estimate (2.5 s per line; the engine does not tell Java when a line ends).
 *
 * record() never throws and only takes a short lock.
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

  private static volatile boolean blocked;
  private static volatile long blockedCount;

  private ModDialogTap() {}

  /** AI story mode: suppress every recorded line the game's own behaviours try to play. */
  public static void setBlocked(boolean on) {
    blocked = on;
  }

  public static boolean isBlocked() {
    return blocked;
  }

  public static long blockedCount() {
    return blockedCount;
  }

  /** Called by the dialog primitives before anything else; true = do not play this line. Never throws. */
  public static boolean block(int charId, Object[] scripts) {
    if (!blocked) return false;
    blockedCount++;
    try {
      ModLog.info("tap", "suppressed recorded line " + ModGame.charName(charId) + " " + scripts[0]);
    } catch (Throwable ignored) {
    }
    return true;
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
