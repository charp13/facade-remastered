package facade;

import facade.characters.wmedef.MoodWME;
import facade.characters.wmedef.UserTestWME;

import wm.WorkingMemory;

/**
 * Character mood control (Grace = 0, Trip = 1). Implements the priority-based mood lock from
 * game_internals section 1.5: while locked, the MoodWME is re-asserted every ~300 ms on the worker with
 * priority = Integer.MAX_VALUE, so every game SetMood (priority 0) is rejected and MoodDecay decays to our
 * own type. Release restores priority 0 with a short decay back to the pre-lock type.
 *
 * All action methods are EDT-safe: they validate, enqueue themselves on ModEngine and return
 * "Queued: ..." (the real result goes to the log/ModEngine listeners). Called on the worker, they run
 * immediately and return the real result. Lock state getters are EDT-safe.
 */
public final class ModMood {
  public static final int TYPE_NEUTRAL = 0, TYPE_HAPPY = 1, TYPE_ANGRY = 2, TYPE_ANXIOUS = 3, TYPE_REJECTED = 4, TYPE_IMPATIENT = 5;
  public static final int STRENGTH_BARELY = 0, STRENGTH_LOW = 1, STRENGTH_MEDIUM = 2, STRENGTH_HIGH = 3;

  /** Mood types 0..5 (BeatConstants.eMood_*). */
  public static final String[] TYPE_NAMES = ModGame.MOOD_TYPE_NAMES;
  /** Strengths 0..3 (eMoodStrength_*). */
  public static final String[] STRENGTH_NAMES = ModGame.MOOD_STRENGTH_NAMES;

  /** FullExpressions.eFEMood_* 0..14 (transient facial mood expressions). */
  public static final String[] FACE_MOOD_NAMES = {
    "Neutral", "Angry (barely)", "Angry (low)", "Angry (medium)", "Angry (high)", "Rejected (low)",
    "Rejected (medium)", "Crying", "Anxious (barely)", "Anxious (low)", "Anxious (medium)", "Happy (low)",
    "Happy (medium)", "Bored", "Turned on"
  };

  /** FullExpressions.eFEBase_* 0..8 (base facial expressions). */
  public static final String[] BASE_EXPRESSION_NAMES = {
    "Pleasant", "Smile", "Impatient", "Hopeful", "Skeptical", "Serious", "Frown", "Surprised", "Shocked"
  };

  private static final String LOCK_JOB = "mood-lock";
  private static final Object LOCK = new Object();
  private static final boolean[] locked = new boolean[2];
  private static final int[] lockType = { -1, -1 };
  private static final int[] lockStrength = { -1, -1 };
  private static final int[] preLockType = { 0, 0 };
  private static boolean started;

  private ModMood() {}

  /** Registers the periodic lock re-apply job (ModBackend.start calls this). */
  public static synchronized void start() {
    if (started) return;
    started = true;
    ModEngine.addPeriodic(LOCK_JOB, ModSettings.moodLockInterval(), new ModTask() {
      public String run() throws Throwable {
        reapplyLocks();
        return null;
      }
    });
  }

  // ---------------------------------------------------------------- state (EDT-safe)

  public static boolean isLocked(int charId) {
    synchronized (LOCK) {
      return ModGame.validActor(charId) && locked[charId];
    }
  }

  public static int lockedType(int charId) {
    synchronized (LOCK) {
      return ModGame.validActor(charId) && locked[charId] ? lockType[charId] : -1;
    }
  }

  public static int lockedStrength(int charId) {
    synchronized (LOCK) {
      return ModGame.validActor(charId) && locked[charId] ? lockStrength[charId] : -1;
    }
  }

  public static String faceMoodName(int e) {
    return e >= 0 && e < FACE_MOOD_NAMES.length ? FACE_MOOD_NAMES[e] : "?";
  }

  public static String baseExpressionName(int e) {
    return e >= 0 && e < BASE_EXPRESSION_NAMES.length ? BASE_EXPRESSION_NAMES[e] : "?";
  }

  /**
   * Best-match eFEMood_* face for a mood type/strength (approximation of PerformMood's choice).
   */
  public static int faceForMood(int type, int strength) {
    switch (type) {
      case TYPE_HAPPY: return strength >= 2 ? 12 : 11;
      case TYPE_ANGRY: return strength <= 0 ? 1 : (strength == 1 ? 2 : (strength == 2 ? 3 : 4));
      case TYPE_ANXIOUS: return strength <= 0 ? 8 : (strength == 1 ? 9 : 10);
      case TYPE_REJECTED: return strength <= 1 ? 5 : (strength == 2 ? 6 : 7);
      case TYPE_IMPATIENT: return 13;
      default: return 0;
    }
  }

  static String validate(int charId, int type, int strength) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (type < 0 || type > 5) return "Mood type must be 0..5";
    if (strength < 0 || strength > 3) return "Mood strength must be 0..3";
    return null;
  }

  // ---------------------------------------------------------------- lock

  /**
   * Locks a character's mood (safe). Re-applied every ~300 ms until release(). If kick is true, also
   * plays the matching facial mood expression once (moderate: it borrows ABL's expression slot).
   */
  public static String lock(final int charId, final int type, final int strength, final boolean kick) {
    String err = validate(charId, type, strength);
    if (err != null) return err;
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Lock mood " + ModGame.charName(charId), new ModTask() {
        public String run() {
          return lock(charId, type, strength, kick);
        }
      });
    }
    try {
      MoodWME m = ModGame.moodWME(charId);
      if (m == null) return ModGame.charName(charId) + " has no MoodWME yet (scene still loading)";
      synchronized (LOCK) {
        if (!locked[charId]) preLockType[charId] = safeType(m);
        locked[charId] = true;
        lockType[charId] = type;
        lockStrength[charId] = strength;
      }
      applyLock(m, type, strength);
      String r = ModGame.charName(charId) + " mood locked: " + ModGame.moodTypeName(type) + " / "
          + ModGame.moodStrengthName(strength);
      if (kick) r = r + "; " + kickNow(charId, faceForMood(type, strength));
      return r;
    } catch (Throwable t) {
      return "Mood lock failed: " + t;
    }
  }

  public static String lock(int charId, int type, int strength) {
    return lock(charId, type, strength, false);
  }

  /** Releases the lock: priority 0 and a 0.5 s decay back to the pre-lock mood type. */
  public static String release(final int charId) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Release mood " + ModGame.charName(charId), new ModTask() {
        public String run() {
          return release(charId);
        }
      });
    }
    int fallback;
    boolean was;
    synchronized (LOCK) {
      was = locked[charId];
      locked[charId] = false;
      fallback = preLockType[charId];
      lockType[charId] = -1;
      lockStrength[charId] = -1;
    }
    try {
      MoodWME m = ModGame.moodWME(charId);
      if (m == null) return ModGame.charName(charId) + ": no MoodWME";
      if (!was) {
        // Not locked by us (e.g. releaseAll with only one character locked): leave the game's current mood and
        // decay timer alone. Only clear a leftover lock priority so the game's next SetMood applies again.
        boolean stale;
        synchronized (m) {
          stale = m.getPriority() == Integer.MAX_VALUE; // our lock value; the game's own priorities are kept
          if (stale) m.setPriority(0);
        }
        return ModGame.charName(charId) + " mood was not locked" + (stale ? "; leftover priority reset to 0" : "");
      }
      synchronized (m) {
        m.setPriority(0);
        m.setDecayToType(fallback < 0 || fallback > 5 ? 0 : fallback);
        m.setDecay(0.5f);
      }
      return ModGame.charName(charId) + " mood released (decays to " + ModGame.moodTypeName(fallback) + ")";
    } catch (Throwable t) {
      return "Mood release failed: " + t;
    }
  }

  public static String releaseAll() {
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Release both moods", new ModTask() {
        public String run() {
          return releaseAll();
        }
      });
    }
    String a = release(ModGame.GRACE);
    String b = release(ModGame.TRIP);
    return a + " | " + b;
  }

  private static int safeType(MoodWME m) {
    try {
      return m.getType();
    } catch (Throwable t) {
      return 0;
    }
  }

  private static void applyLock(MoodWME m, int type, int strength) {
    synchronized (m) {
      m.setPriority(Integer.MAX_VALUE); // first: every game SetMood (priority 0) is now rejected
      m.setDecayToType(type);           // if a decay fires anyway, it decays to our type
      m.setDecay(86400f);               // decayAtMillis = now + 24 h (never setDecay(0))
      m.setBurstDecay(0f);
      if (m.getType() != type) m.setType(type);
      if (m.getStrength() != strength) m.setStrength(strength);
      if (m.getAlt() != -1) m.setAlt(-1);
    }
  }

  /** Worker only: periodic re-assert of all locks. */
  static void reapplyLocks() {
    for (int c = 0; c < 2; c++) {
      int t, s;
      synchronized (LOCK) {
        if (!locked[c]) continue;
        t = lockType[c];
        s = lockStrength[c];
      }
      MoodWME m = ModGame.moodWME(c);
      if (m != null) applyLock(m, t, s);
    }
  }

  // ---------------------------------------------------------------- one-shot

  /**
   * One-shot mood (safe): priority 0, decays back to the previous type after decaySeconds (>= 1).
   * The game may override it with its next SetMood (every dialog line/beat step).
   */
  public static String setOnce(final int charId, final int type, final int strength, final float decaySeconds) {
    String err = validate(charId, type, strength);
    if (err != null) return err;
    if (!ModGame.finite(decaySeconds) || decaySeconds < 1f || decaySeconds > 3600f) return "Decay must be 1..3600 s";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Set mood " + ModGame.charName(charId), new ModTask() {
        public String run() {
          return setOnce(charId, type, strength, decaySeconds);
        }
      });
    }
    if (isLocked(charId)) return ModGame.charName(charId) + " is locked; change the lock or release it first";
    try {
      MoodWME m = ModGame.moodWME(charId);
      if (m == null) return ModGame.charName(charId) + " has no MoodWME yet (scene still loading)";
      int prev;
      synchronized (m) {
        prev = m.getType();
        m.setPriority(0);
        m.setDecayToType(prev);
        m.setDecay(decaySeconds);
        m.setBurstDecay(0f);
        m.setType(type);
        m.setStrength(strength);
        m.setAlt(-1);
      }
      return ModGame.charName(charId) + " mood set to " + ModGame.moodTypeName(type) + " / "
          + ModGame.moodStrengthName(strength) + " for ~" + ModGame.fmt(decaySeconds) + " s (game may override)";
    } catch (Throwable t) {
      return "Set mood failed: " + t;
    }
  }

  /**
   * Asks the character's own ABL code to run SetMood (UserTestWME hook p1=1; safe, game-driven,
   * standard 15 s decay). Ignored while locked (priority guard).
   */
  public static String setViaGame(final int charId, final int type, final int strength) {
    String err = validate(charId, type, strength);
    if (err != null) return err;
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Game SetMood " + ModGame.charName(charId), new ModTask() {
        public String run() {
          return setViaGame(charId, type, strength);
        }
      });
    }
    try {
      WorkingMemory wm = ModGame.charMemory(charId);
      if (wm == null) return "No memory for " + ModGame.charName(charId);
      wm.addWME(new UserTestWME(1, type, strength, 0));
      return "Asked " + ModGame.charName(charId) + " to SetMood " + ModGame.moodTypeName(type) + " / "
          + ModGame.moodStrengthName(strength) + (isLocked(charId) ? " (no effect while locked)" : "");
    } catch (Throwable t) {
      return "Game SetMood failed: " + t;
    }
  }

  // ---------------------------------------------------------------- expressions

  /**
   * Plays a facial mood expression (eFEMood_* 0..14) once. Moderate/experimental: it replaces the
   * expression ABL is performing until the next mood re-dispatch.
   */
  public static String kickExpression(final int charId, final int faceMood) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (faceMood < 0 || faceMood > 14) return "Facial mood must be 0..14";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Mood face " + ModGame.charName(charId), new ModTask() {
        public String run() {
          return kickExpression(charId, faceMood);
        }
      });
    }
    return kickNow(charId, faceMood);
  }

  private static String kickNow(int charId, int faceMood) {
    String live = ModGame.requireLive();
    if (live != null) return "expression skipped: " + live;
    try {
      ModEngine.beforeNativeWrite();
      Object[] args = new Object[] { new Integer(faceMood), new Integer(-1), new Integer(-1) };
      if (charId == ModGame.GRACE) new facade.primact.DoGraceFullExpressionMoodAnimation().execute(args);
      else new facade.primact.DoTripFullExpressionMoodAnimation().execute(args);
      return "face " + faceMoodName(faceMood) + " played";
    } catch (Throwable t) {
      return "expression failed: " + t;
    }
  }
}
