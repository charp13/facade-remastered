package facade;

import java.util.ArrayList;

import dramaman.runtime.Beat;
import dramaman.runtime.DramaManager;
import dramaman.runtime.StoryStatusWME;

import facade.characters.wmedef.BeatStatusWME;
import facade.characters.wmedef.MoodWME;
import facade.util.TherapyGameState;

/**
 * Immutable view of the game, refreshed by the ModEngine worker. The UI only ever calls
 * ModSnapshot.latest() (never null; EDT-safe, non-blocking) and reads fields.
 *
 * Arrays are defensive copies owned by the snapshot: treat them as read-only.
 * Fast part (default every 500 ms): phase, story, therapy, moods, positions/rotations/held objects.
 * Slow part (default every 2000 ms): object states, beat list, parameter values.
 * No native sensor call is made until the phase is LIVE (game_internals section 4).
 */
public final class ModSnapshot {

  /** Per-character mood view (MoodWME + lock state). */
  public static final class MoodInfo {
    public final int charId;
    /** false until InitMoodManager created the MoodWME. */
    public final boolean present;
    public final int type;
    public final int strength;
    public final int alt;
    public final int priority;
    /** Decay duration last set (seconds). */
    public final float decay;
    /** Seconds until MoodDecay fires; 0 if none or already due. */
    public final float decayRemaining;
    public final int decayToType;
    public final float burstDecay;
    public final int aboutChar;
    public final boolean locked;
    public final int lockType;
    public final int lockStrength;

    MoodInfo(int charId, MoodWME m, boolean locked, int lockType, int lockStrength) {
      this.charId = charId;
      this.locked = locked;
      this.lockType = lockType;
      this.lockStrength = lockStrength;
      if (m == null) {
        present = false;
        type = strength = alt = priority = decayToType = aboutChar = -1;
        decay = decayRemaining = burstDecay = 0f;
        return;
      }
      int t, s, a, p, dt, c1;
      float d, bd;
      long at;
      synchronized (m) {
        t = m.getType();
        s = m.getStrength();
        a = m.getAlt();
        p = m.getPriority();
        d = m.getDecay();
        dt = m.getDecayToType();
        bd = m.getBurstDecay();
        c1 = m.getCharID1();
        at = m.getDecayAtMillis();
      }
      present = true;
      type = t;
      strength = s;
      alt = a;
      priority = p;
      decay = d;
      decayToType = dt;
      burstDecay = bd;
      aboutChar = c1;
      float rem = d > 0 ? (at - System.currentTimeMillis()) / 1000f : 0f;
      decayRemaining = rem < 0 ? 0f : rem;
    }

    public String typeName() {
      return present ? ModGame.moodTypeName(type) : "-";
    }

    public String strengthName() {
      return present ? ModGame.moodStrengthName(strength) : "-";
    }

    public String summary() {
      if (!present) return "not active";
      StringBuffer sb = new StringBuffer();
      sb.append(typeName()).append(" / ").append(strengthName());
      if (locked) sb.append(" [LOCKED]");
      else if (decayRemaining > 0) sb.append(" (decays to ").append(ModGame.moodTypeName(decayToType))
          .append(" in ").append(ModGame.fmt(decayRemaining)).append("s)");
      return sb.toString();
    }
  }

  /** Mutable builder used by the poller. */
  static final class Builder {
    long seq;
    long time;
    int phase;
    boolean dmReady;
    int activeBeatId = -1;
    String activeBeatName = "none";
    int beatCount = -1;
    int previousBeatId = -1;
    int beatStatus = -1;
    int beatAbortReason = -1;
    int[] conflictIds = new int[0];
    String[] conflictNames = new String[0];
    int affinity = Integer.MIN_VALUE;
    float tension = Float.NaN;
    int therapyMixins, therapyMaxMixins, therapyMinMixins, therapyThreshold;
    int therapyMood = -1, therapyTopic = 58, therapyFocus = -1;
    int[] therapyScores = new int[9];
    MoodInfo[] moods = new MoodInfo[2];
    boolean worldValid;
    long worldTime;
    String worldError;
    float[] px = new float[ModGame.OBJECT_COUNT], py = new float[ModGame.OBJECT_COUNT], pz = new float[ModGame.OBJECT_COUNT];
    float[] rx = new float[ModGame.OBJECT_COUNT], ry = new float[ModGame.OBJECT_COUNT], rz = new float[ModGame.OBJECT_COUNT];
    int[] heldBy = new int[ModGame.OBJECT_COUNT], heldGrip = new int[ModGame.OBJECT_COUNT], heldCategory = new int[ModGame.OBJECT_COUNT];
    boolean statesValid;
    long statesTime;
    int[] objectState = new int[ModGame.OBJECT_COUNT];
    ModStory.BeatInfo[] beats = new ModStory.BeatInfo[0];
    String[] paramValues = new String[0];
    long slowTime;
    boolean nluReady;
    String nluMode = "";
    int engineQueue;
    String engineCurrent;

    Builder() {
      for (int i = 0; i < ModGame.OBJECT_COUNT; i++) {
        heldBy[i] = heldGrip[i] = heldCategory[i] = objectState[i] = -1;
      }
      moods[0] = new MoodInfo(0, null, false, -1, -1);
      moods[1] = new MoodInfo(1, null, false, -1, -1);
    }
  }

  // ---------------------------------------------------------------- fields

  public final long seq;
  /** When this snapshot was built (System.currentTimeMillis). */
  public final long time;
  /** ModGame.PHASE_* */
  public final int phase;
  public final String phaseName;
  /** DramaManager exists. */
  public final boolean dmReady;

  public final int activeBeatId;
  public final String activeBeatName;
  public final int beatCount;
  public final int previousBeatId;
  /** BeatStatusWME.status (0..6) or -1; see ModGame.BEAT_STATUS_NAMES. */
  public final int beatStatus;
  public final String beatStatusName;
  public final int beatAbortReason;
  /** Conflict set (top-priority satisfied beats of the last choice). */
  public final int[] conflictIds;
  public final String[] conflictNames;

  /** eAffinity_*: -2..2, or Integer.MIN_VALUE if unknown. */
  public final int affinity;
  public final String affinityLabel;
  public final float tension;
  public final String tensionLabel;

  // therapy game summary (TherapyGameState statics)
  public final int therapyMixinsPlayed;
  public final int therapyMaxMixins;
  public final int therapyMinMixins;
  public final int therapyThreshold;
  public final int therapyMood;
  public final String therapyMoodName;
  public final int therapyTopic;
  public final String therapyTopicName;
  public final int therapyFocus;
  public final String therapyFocusName;
  /** 9 calculus scores in order AA_G, AA_T, AA_R, F_G, F_T, F_R, RM_G, RM_T, RM_R. */
  public final int[] therapyScores;
  /** Per-focus sums {G, T, R} (each compared with therapyThreshold for revelations). */
  public final int[] therapyFocusSums;
  /** DoWeHaveGTRRevelations() equivalent. */
  public final boolean therapyGTRReady;

  /** Index 0 = Grace, 1 = Trip. */
  public final MoodInfo[] moods;

  /** Positions/rotations/held are valid (scene live and the read succeeded). */
  public final boolean worldValid;
  public final long worldTime;
  public final String worldError;
  public final float[] posX, posY, posZ;
  /** Rotations in degrees; yaw = rotY. */
  public final float[] rotX, rotY, rotZ;
  /** Character id holding each object (0 Grace, 1 Trip, 2 Player) or -1. */
  public final int[] heldBy;
  /** Attach point (50 gripL, 66 gripR) or -1. */
  public final int[] heldGrip;
  /** -1 nothing special, 0 door, 1 drink. */
  public final int[] heldCategory;

  public final boolean statesValid;
  public final long statesTime;
  /** getAllObjectStates value per object, -1 = not reported. Drinks: probably fill level 0 full..4 empty. */
  public final int[] objectState;

  public final float playerX, playerY, playerZ, playerYaw;

  /** Full beat list (slow refresh); see ModStory.BeatInfo. */
  public final ModStory.BeatInfo[] beats;
  /** Current value text for each ModParams.all() entry, same order (slow refresh). */
  public final String[] paramValues;
  public final long slowTime;

  public final boolean nluReady;
  public final String nluMode;
  public final int engineQueue;
  public final String engineCurrent;

  ModSnapshot(Builder b) {
    seq = b.seq;
    time = b.time;
    phase = b.phase;
    phaseName = ModGame.phaseName(b.phase);
    dmReady = b.dmReady;
    activeBeatId = b.activeBeatId;
    activeBeatName = b.activeBeatName;
    beatCount = b.beatCount;
    previousBeatId = b.previousBeatId;
    beatStatus = b.beatStatus;
    beatStatusName = ModGame.beatStatusName(b.beatStatus);
    beatAbortReason = b.beatAbortReason;
    conflictIds = (int[]) b.conflictIds.clone();
    conflictNames = (String[]) b.conflictNames.clone();
    affinity = b.affinity;
    affinityLabel = b.affinity == Integer.MIN_VALUE ? "-" : ModGame.affinityName(b.affinity);
    tension = b.tension;
    tensionLabel = Float.isNaN(b.tension) ? "-" : ModGame.fmt(b.tension) + " (" + ModGame.tensionName(b.tension) + ")";
    therapyMixinsPlayed = b.therapyMixins;
    therapyMaxMixins = b.therapyMaxMixins;
    therapyMinMixins = b.therapyMinMixins;
    therapyThreshold = b.therapyThreshold;
    therapyMood = b.therapyMood;
    therapyMoodName = ModGame.therapyMoodName(b.therapyMood);
    therapyTopic = b.therapyTopic;
    therapyTopicName = ModGame.storyTopicName(b.therapyTopic);
    therapyFocus = b.therapyFocus;
    therapyFocusName = ModGame.charFocusName(b.therapyFocus);
    therapyScores = (int[]) b.therapyScores.clone();
    int[] s = therapyScores;
    therapyFocusSums = new int[] { s[0] + s[3] + s[6], s[1] + s[4] + s[7], s[2] + s[5] + s[8] };
    therapyGTRReady = therapyFocusSums[0] >= b.therapyThreshold && therapyFocusSums[1] >= b.therapyThreshold
        && therapyFocusSums[2] >= b.therapyThreshold;
    moods = new MoodInfo[] { b.moods[0], b.moods[1] };
    worldValid = b.worldValid;
    worldTime = b.worldTime;
    worldError = b.worldError;
    posX = (float[]) b.px.clone();
    posY = (float[]) b.py.clone();
    posZ = (float[]) b.pz.clone();
    rotX = (float[]) b.rx.clone();
    rotY = (float[]) b.ry.clone();
    rotZ = (float[]) b.rz.clone();
    heldBy = (int[]) b.heldBy.clone();
    heldGrip = (int[]) b.heldGrip.clone();
    heldCategory = (int[]) b.heldCategory.clone();
    statesValid = b.statesValid;
    statesTime = b.statesTime;
    objectState = (int[]) b.objectState.clone();
    playerX = posX[ModGame.PLAYER];
    playerY = posY[ModGame.PLAYER];
    playerZ = posZ[ModGame.PLAYER];
    playerYaw = rotY[ModGame.PLAYER];
    beats = b.beats;
    paramValues = b.paramValues;
    slowTime = b.slowTime;
    nluReady = b.nluReady;
    nluMode = b.nluMode;
    engineQueue = b.engineQueue;
    engineCurrent = b.engineCurrent;
  }

  public boolean isLive() {
    return phase == ModGame.PHASE_LIVE || phase == ModGame.PHASE_STORY_OVER;
  }

  public MoodInfo mood(int charId) {
    return charId == 0 || charId == 1 ? moods[charId] : null;
  }

  /** Character holding objId, or -1. */
  public int holderOf(int objId) {
    return ModGame.validObject(objId) ? heldBy[objId] : -1;
  }

  /** Objects held by a character (ids). */
  public int[] heldByChar(int charId) {
    int n = 0;
    for (int i = 0; i < heldBy.length; i++) if (heldBy[i] == charId) n++;
    int[] out = new int[n];
    n = 0;
    for (int i = 0; i < heldBy.length; i++) if (heldBy[i] == charId) out[n++] = i;
    return out;
  }

  /** Compact one-line status for a HUD. */
  public String statusLine() {
    StringBuffer sb = new StringBuffer(160);
    sb.append(phaseName).append(" | Beat ");
    if (activeBeatId >= 0) sb.append(activeBeatId).append(' ').append(activeBeatName);
    else sb.append("none");
    sb.append(" | #").append(beatCount);
    sb.append(" | Aff ").append(affinityLabel);
    sb.append(" | Tension ").append(Float.isNaN(tension) ? "-" : ModGame.fmt(tension));
    sb.append(" | G ").append(moods[0].summary());
    sb.append(" | T ").append(moods[1].summary());
    return sb.toString();
  }

  // =====================================================================================
  // Poller (runs on the ModEngine worker)
  // =====================================================================================

  /** Notified on the worker thread after each new snapshot. Must be fast; marshal to the EDT. */
  public interface Listener {
    void snapshotUpdated(ModSnapshot s);
  }

  private static final String FAST_JOB = "snapshot";
  private static final String SLOW_JOB = "snapshot-slow";
  private static volatile ModSnapshot latest = new ModSnapshot(new Builder());
  private static final Builder B = new Builder(); // worker-only
  private static final ArrayList LISTENERS = new ArrayList();
  private static long seqCounter;
  private static boolean pollingStarted;

  /** Latest snapshot; never null. EDT-safe. */
  public static ModSnapshot latest() {
    return latest;
  }

  public static void addListener(Listener l) {
    synchronized (LISTENERS) {
      if (l != null && !LISTENERS.contains(l)) LISTENERS.add(l);
    }
  }

  public static void removeListener(Listener l) {
    synchronized (LISTENERS) {
      LISTENERS.remove(l);
    }
  }

  /** Registers the periodic jobs (called by ModBackend.start). */
  public static synchronized void startPolling() {
    if (pollingStarted) return;
    pollingStarted = true;
    ModEngine.addPeriodic(FAST_JOB, ModSettings.pollInterval(), new ModTask() {
      public String run() throws Throwable {
        refreshFast();
        return null;
      }
    });
    ModEngine.addPeriodic(SLOW_JOB, ModSettings.slowPollInterval(), new ModTask() {
      public String run() throws Throwable {
        refreshSlow();
        return null;
      }
    });
  }

  /** Changes the poll intervals at runtime and persists them. EDT-safe. */
  public static String setIntervals(int fastMs, int slowMs) {
    if (fastMs < 100 || fastMs > 10000) return "Fast interval must be 100..10000 ms";
    if (slowMs < 500 || slowMs > 60000) return "Slow interval must be 500..60000 ms";
    ModSettings.setInt(ModSettings.POLL_INTERVAL, fastMs);
    ModSettings.setInt(ModSettings.POLL_SLOW_INTERVAL, slowMs);
    ModEngine.setPeriodicInterval(FAST_JOB, fastMs);
    ModEngine.setPeriodicInterval(SLOW_JOB, slowMs);
    return "Poll intervals: " + fastMs + " ms / " + slowMs + " ms";
  }

  /** Requests an immediate full refresh (queued). EDT-safe. */
  public static void refreshNow() {
    ModEngine.submitQuiet("snapshot-now", new ModTask() {
      public String run() throws Throwable {
        refreshSlow();
        return null;
      }
    });
  }

  /** Worker only. Full refresh (fast + slow parts). */
  static void refreshSlow() {
    Builder b = B;
    try {
      if (ModGame.isLive()) {
        ModNative.objectStates(b.objectState);
        b.statesValid = true;
        b.statesTime = System.currentTimeMillis();
      }
    } catch (Throwable t) {
      b.statesValid = false;
    }
    try {
      b.beats = ModStory.collectBeats();
    } catch (Throwable t) {
      // keep old list
    }
    try {
      b.paramValues = ModParams.readAllValues();
    } catch (Throwable t) {
      // keep old values
    }
    b.slowTime = System.currentTimeMillis();
    refreshFast();
  }

  /** Worker only. */
  static void refreshFast() {
    Builder b = B;
    b.time = System.currentTimeMillis();
    b.seq = ++seqCounter;
    b.phase = ModGame.computePhase();

    DramaManager d = ModGame.dm();
    b.dmReady = d != null;
    Beat a = ModGame.activeBeat();
    b.activeBeatId = a == null ? -1 : a.getBeatID();
    b.activeBeatName = a == null ? "none" : safeBeatName(a);
    try {
      int[] ids = d == null ? null : d.getConflictSetAsBeatIDs();
      if (ids == null) ids = new int[0];
      b.conflictIds = ids;
      String[] names = new String[ids.length];
      for (int i = 0; i < ids.length; i++) names[i] = ModGame.beatIdName(ids[i]);
      b.conflictNames = names;
    } catch (Throwable t) {
      b.conflictIds = new int[0];
      b.conflictNames = new String[0];
    }
    StoryStatusWME ss = ModGame.storyStatus();
    if (ss != null) {
      try {
        b.beatCount = ss.getBeatCount();
        b.previousBeatId = ss.getPreviousBeat();
        b.affinity = ss.getAffinity();
      } catch (Throwable ignored) {
      }
    } else { // report "unknown" rather than the values of an earlier snapshot
      b.beatCount = -1;
      b.previousBeatId = -1;
      b.affinity = Integer.MIN_VALUE;
    }
    b.tension = ModGame.tension();
    BeatStatusWME bs = ModGame.beatStatusWME();
    if (bs != null) {
      try {
        b.beatStatus = bs.getStatus();
        b.beatAbortReason = bs.getAbortReason();
      } catch (Throwable ignored) {
      }
    } else {
      b.beatStatus = -1;
      b.beatAbortReason = -1;
    }
    try {
      b.therapyMixins = TherapyGameState.numMixinsPlayed;
      b.therapyMaxMixins = TherapyGameState.maxNumMixinsTimeout;
      b.therapyMinMixins = TherapyGameState.minNumMixinsTimeout;
      b.therapyThreshold = TherapyGameState.calculusScoreThreshold;
      b.therapyMood = TherapyGameState.currentMood;
      b.therapyTopic = TherapyGameState.currentStoryTopic;
      b.therapyFocus = TherapyGameState.currentCharFocus;
      int[] s = b.therapyScores;
      s[0] = TherapyGameState.calculusScore_AA_G;
      s[1] = TherapyGameState.calculusScore_AA_T;
      s[2] = TherapyGameState.calculusScore_AA_R;
      s[3] = TherapyGameState.calculusScore_F_G;
      s[4] = TherapyGameState.calculusScore_F_T;
      s[5] = TherapyGameState.calculusScore_F_R;
      s[6] = TherapyGameState.calculusScore_RM_G;
      s[7] = TherapyGameState.calculusScore_RM_T;
      s[8] = TherapyGameState.calculusScore_RM_R;
    } catch (Throwable ignored) {
    }
    for (int c = 0; c < 2; c++) {
      try {
        b.moods[c] = new MoodInfo(c, ModGame.moodWME(c), ModMood.isLocked(c), ModMood.lockedType(c), ModMood.lockedStrength(c));
      } catch (Throwable t) {
        b.moods[c] = new MoodInfo(c, null, false, -1, -1);
      }
    }
    if (b.phase == ModGame.PHASE_LIVE || b.phase == ModGame.PHASE_STORY_OVER) {
      try {
        ModNative.allTransforms(b.px, b.py, b.pz, b.rx, b.ry, b.rz);
        ModNative.heldObjects(b.heldBy, b.heldGrip, b.heldCategory);
        b.worldValid = true;
        b.worldError = null;
        b.worldTime = b.time;
      } catch (Throwable t) {
        b.worldValid = false;
        b.worldError = t.toString();
      }
    } else {
      b.worldValid = false;
      b.worldError = "scene not live (" + ModGame.phaseName(b.phase) + ")";
    }
    b.nluReady = ModNlu.isReady();
    b.nluMode = ModNlu.mode();
    b.engineQueue = ModEngine.queueLength();
    b.engineCurrent = ModEngine.currentTaskLabel();

    ModSnapshot snap = new ModSnapshot(b);
    latest = snap;
    ModStory.onSnapshot(snap);
    Object[] ls;
    synchronized (LISTENERS) {
      ls = LISTENERS.toArray();
    }
    for (int i = 0; i < ls.length; i++) {
      try {
        ((Listener) ls[i]).snapshotUpdated(snap);
      } catch (Throwable ignored) {
      }
    }
  }

  private static String safeBeatName(Beat a) {
    try {
      String n = a.getBeatName();
      if (n != null && n.length() > 0) return n;
    } catch (Throwable ignored) {
    }
    return ModGame.beatIdName(a.getBeatID());
  }
}
