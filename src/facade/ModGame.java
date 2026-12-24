package facade;

import java.lang.reflect.Field;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;

import wm.WorkingMemory;

import abl.runtime.BehavingEntity;

import dramaman.runtime.Beat;
import dramaman.runtime.DramaManager;
import dramaman.runtime.StoryMemory;
import dramaman.runtime.StoryStatusWME;

import facade.characters.wmedef.BeatStatusWME;
import facade.characters.wmedef.MoodWME;

/**
 * Shared, pure-Java game access helpers (no native calls), constants, names and formatting.
 * Reads here are cheap and lock only briefly on WorkingMemory/WME monitors; prefer calling them from
 * the ModEngine worker. UI code should read ModSnapshot instead.
 */
public final class ModGame {
  public static final int GRACE = 0;
  public static final int TRIP = 1;
  public static final int PLAYER = 2;
  public static final int OBJECT_COUNT = 49;
  public static final int MAX_OBJECT_ID = 48;

  // risk levels used by every catalog
  public static final int RISK_SAFE = 0;
  public static final int RISK_MODERATE = 1;
  public static final int RISK_RISKY = 2;
  public static final String[] RISK_NAMES = { "safe", "moderate", "risky" };

  // scene phases (see game_internals section 4)
  public static final int PHASE_LOADING = 0;
  public static final int PHASE_INTRO = 1;
  public static final int PHASE_LIVE = 2;
  public static final int PHASE_STORY_OVER = 3;
  public static final String[] PHASE_NAMES = { "LOADING", "INTRO", "LIVE", "STORY_OVER" };

  public static final String[] CHARACTER_NAMES = { "Grace", "Trip", "Player" };

  public static final String[] MOOD_TYPE_NAMES = { "Neutral", "Happy", "Angry", "Anxious", "Rejected", "Impatient" };
  public static final String[] MOOD_STRENGTH_NAMES = { "Barely", "Low", "Medium", "High" };

  public static final String[] THERAPY_MOOD_NAMES = {
    "Grace angry", "Grace sad", "Grace furious", "Grace upset",
    "Trip angry", "Trip sad", "Trip furious", "Trip upset"
  };

  public static final String[] BEAT_STATUS_NAMES = {
    "not running", "running", "meta-commentary mix-in point", "last mix-in point",
    "next decision point", "completed", "aborted"
  };

  public static final String[] ABORT_REASON_NAMES = {
    "unspecified", "affinity change towards Grace", "affinity change towards Trip",
    "pushed too far (T1)", "left one-on-one with affinity character", "long-term behavior recoverable"
  };

  private ModGame() {}

  // ---------------------------------------------------------------- names

  public static String charName(int id) {
    if (id >= 0 && id < CHARACTER_NAMES.length) return CHARACTER_NAMES[id];
    if (id == -1) return "nobody";
    return "char#" + id;
  }

  public static String moodTypeName(int t) {
    if (t >= 0 && t < MOOD_TYPE_NAMES.length) return MOOD_TYPE_NAMES[t];
    return "Unknown (" + t + ")";
  }

  public static String moodStrengthName(int s) {
    if (s >= 0 && s < MOOD_STRENGTH_NAMES.length) return MOOD_STRENGTH_NAMES[s];
    return "Unknown (" + s + ")";
  }

  public static String therapyMoodName(int m) {
    if (m == -1) return "none";
    if (m >= 0 && m < THERAPY_MOOD_NAMES.length) return THERAPY_MOOD_NAMES[m];
    return "unknown (" + m + ")";
  }

  public static String storyTopicName(int t) {
    switch (t) {
      case 58: return "none";
      case 59: return "Artist/Advertising";
      case 60: return "Facade (appearances)";
      case 61: return "Rocky marriage";
      default: return "unknown (" + t + ")";
    }
  }

  public static String charFocusName(int f) {
    switch (f) {
      case -1: return "none";
      case 0: return "Grace";
      case 1: return "Trip";
      case 2: return "Relationship";
      default: return "unknown (" + f + ")";
    }
  }

  public static String affinityName(int a) {
    switch (a) {
      case -2: return "Grace (strong)";
      case -1: return "Grace";
      case 0: return "Neutral";
      case 1: return "Trip";
      case 2: return "Trip (strong)";
      case Integer.MAX_VALUE: return "No affinity";
      default: return "unknown (" + a + ")";
    }
  }

  public static String tensionName(float t) {
    if (Float.isNaN(t)) return "-";
    int i = Math.round(t);
    if (i <= 1) return "Act I (tier 1)";
    if (i == 2) return "Tier 2";
    return "Crisis / Part II";
  }

  public static String beatStatusName(int s) {
    if (s >= 0 && s < BEAT_STATUS_NAMES.length) return BEAT_STATUS_NAMES[s];
    return s == -1 ? "-" : "unknown (" + s + ")";
  }

  public static String abortReasonName(int r) {
    if (r >= 0 && r < ABORT_REASON_NAMES.length) return ABORT_REASON_NAMES[r];
    return "unknown (" + r + ")";
  }

  public static String riskName(int r) {
    return r >= 0 && r < RISK_NAMES.length ? RISK_NAMES[r] : "?";
  }

  public static String phaseName(int p) {
    return p >= 0 && p < PHASE_NAMES.length ? PHASE_NAMES[p] : "?";
  }

  /** "eBeatID_xyz" style fallback name for a beat id. */
  public static String beatIdName(int id) {
    if (id < 0) return "none";
    try {
      String s = facade.util.PrintUtilities.beatID_EnumToString(id);
      if (s != null && s.startsWith("eBeatID_")) s = s.substring(8);
      if (s != null && s.length() > 0) return s;
    } catch (Throwable ignored) {
    }
    return "Beat#" + id;
  }

  /** "camelCase_words" -> "Camel case words". */
  public static String humanize(String s) {
    if (s == null) return "";
    StringBuffer sb = new StringBuffer(s.length() + 8);
    char prev = ' ';
    for (int i = 0; i < s.length(); i++) {
      char c = s.charAt(i);
      if (c == '_') {
        if (sb.length() > 0 && sb.charAt(sb.length() - 1) != ' ') sb.append(' ');
        prev = ' ';
        continue;
      }
      if (Character.isUpperCase(c) && Character.isLowerCase(prev)) sb.append(' ');
      else if (Character.isDigit(c) && Character.isLetter(prev)) sb.append(' ');
      sb.append(sb.length() == 0 ? Character.toUpperCase(c) : Character.toLowerCase(c));
      prev = c;
    }
    return sb.toString().trim();
  }

  // ---------------------------------------------------------------- formatting

  public static String fmt(float v) {
    if (Float.isNaN(v)) return "NaN";
    if (Float.isInfinite(v)) return v > 0 ? "inf" : "-inf";
    int scaled = Math.round(v * 100.0f);
    boolean neg = scaled < 0;
    if (neg) scaled = -scaled;
    StringBuffer sb = new StringBuffer(12);
    if (neg) sb.append('-');
    sb.append(scaled / 100).append('.');
    int frac = scaled % 100;
    if (frac < 10) sb.append('0');
    sb.append(frac);
    return sb.toString();
  }

  public static String fmtXYZ(float x, float y, float z) {
    return "(" + fmt(x) + ", " + fmt(y) + ", " + fmt(z) + ")";
  }

  public static boolean finite(float v) {
    return !Float.isNaN(v) && !Float.isInfinite(v);
  }

  public static boolean validObject(int id) {
    return id >= 0 && id <= MAX_OBJECT_ID;
  }

  public static boolean validActor(int id) {
    return id == GRACE || id == TRIP;
  }

  // ---------------------------------------------------------------- game access

  public static DramaManager dm() {
    try {
      return DramaManager.getDramaManager();
    } catch (Throwable t) {
      return null;
    }
  }

  public static StoryMemory storyMemory() {
    try {
      return DramaManager.getStoryMemory();
    } catch (Throwable t) {
      return null;
    }
  }

  public static Beat activeBeat() {
    DramaManager d = dm();
    try {
      return d == null ? null : d.getActiveBeat();
    } catch (Throwable t) {
      return null;
    }
  }

  public static StoryStatusWME storyStatus() {
    try {
      StoryMemory sm = storyMemory();
      return sm == null ? null : sm.getStoryStatusWME();
    } catch (Throwable t) {
      return null;
    }
  }

  public static float tension() {
    try {
      StoryMemory sm = storyMemory();
      return sm == null ? Float.NaN : sm.getStoryValue("TensionStoryValueWME");
    } catch (Throwable t) {
      return Float.NaN;
    }
  }

  /** Registered memory by name ("GraceMemory", "TripMemory", "PlayerMemory", "StoryMemory", "BeatMemory"). */
  public static WorkingMemory memory(String name) {
    if (name == null) return null;
    try {
      WorkingMemory m = WorkingMemory.lookupRegisteredMemory(name);
      if (m != null) return m;
    } catch (Throwable ignored) {
    }
    try {
      BehavingEntity e = BehavingEntity.getBehavingEntity(name);
      if (e != null) return e.getWorkingMemory();
    } catch (Throwable ignored) {
    }
    if (!name.endsWith("Memory")) return memory(name + "Memory");
    return null;
  }

  /** The working memory of Grace (0), Trip (1) or the Player (2). */
  public static WorkingMemory charMemory(int charId) {
    if (charId < 0 || charId > 2) return null;
    return memory(CHARACTER_NAMES[charId] + "Memory");
  }

  public static BehavingEntity entity(int charId) {
    if (charId < 0 || charId > 2) return null;
    try {
      return BehavingEntity.getBehavingEntity(CHARACTER_NAMES[charId]);
    } catch (Throwable t) {
      return null;
    }
  }

  public static List wmes(String memoryName, String wmeClass) {
    WorkingMemory m = memory(memoryName);
    if (m == null) return new ArrayList();
    try {
      List l = m.lookupWME(wmeClass);
      return l == null ? new ArrayList() : l;
    } catch (Throwable t) {
      return new ArrayList();
    }
  }

  /** The single MoodWME of Grace/Trip, or null before InitMoodManager ran. */
  public static MoodWME moodWME(int charId) {
    if (!validActor(charId)) return null;
    WorkingMemory m = charMemory(charId);
    if (m == null) return null;
    try {
      List l = m.lookupWME("MoodWME");
      if (l == null || l.size() == 0) return null;
      return (MoodWME) l.get(0);
    } catch (Throwable t) {
      return null;
    }
  }

  public static BeatStatusWME beatStatusWME() {
    List l = wmes("BeatMemory", "BeatStatusWME");
    if (l.size() == 0) return null;
    Object o = l.get(0);
    return o instanceof BeatStatusWME ? (BeatStatusWME) o : null;
  }

  // ---------------------------------------------------------------- phase gate

  private static volatile boolean everLive;
  private static volatile boolean sawEnding;

  /**
   * Pure-Java scene phase (no native calls): LOADING (no drama manager / no beat yet),
   * INTRO (beat 0, player behind the door), LIVE (beat >= 1 or any beat completed),
   * STORY_OVER (an ending beat 36..40 completed, or no active beat after an ending started).
   */
  public static int computePhase() {
    DramaManager d = dm();
    if (d == null) return everLive ? PHASE_LIVE : PHASE_LOADING;
    Beat active = null;
    try {
      active = d.getActiveBeat();
    } catch (Throwable ignored) {
    }
    int activeId = active == null ? -1 : active.getBeatID();
    if (activeId >= 36 && activeId <= 40) sawEnding = true;

    boolean anyCompleted = false;
    boolean endingCompleted = false;
    try {
      List done = DramaManager.lookupWME("BeatCompletedWME");
      if (done != null) {
        anyCompleted = done.size() > 0;
        for (int i = 0; i < done.size(); i++) {
          Object o = done.get(i);
          if (o instanceof dramaman.runtime.BeatEventWME) {
            int id = ((dramaman.runtime.BeatEventWME) o).getBeatID();
            if (id >= 36 && id <= 40) endingCompleted = true;
          }
        }
      }
    } catch (Throwable ignored) {
    }
    if (endingCompleted || (sawEnding && active == null)) return PHASE_STORY_OVER;
    if (activeId >= 1 || anyCompleted) {
      everLive = true;
      return PHASE_LIVE;
    }
    if (everLive) return PHASE_LIVE;
    if (activeId == 0) return PHASE_INTRO;
    return PHASE_LOADING;
  }

  /** Remaster mode: the scene is live although no authored beat ever completed. */
  static void markLive() {
    everLive = true;
  }

  /** True once the apartment scene is live (native sensor calls are allowed). */
  public static boolean isLive() {
    int p = computePhase();
    return p == PHASE_LIVE || p == PHASE_STORY_OVER;
  }

  /** null if live, else a short refusal text for actions that need the live scene. */
  public static String requireLive() {
    int p = computePhase();
    if (p == PHASE_LIVE || p == PHASE_STORY_OVER) return null;
    return "Scene not live yet (" + phaseName(p) + "); wait until you are inside the apartment";
  }

  // ---------------------------------------------------------------- reflection helpers

  public static Class loadClass(String name) {
    try {
      return Class.forName(name);
    } catch (Throwable t) {
      return null;
    }
  }

  public static Field declaredField(Class c, String name) {
    while (c != null) {
      try {
        Field f = c.getDeclaredField(name);
        f.setAccessible(true);
        return f;
      } catch (Throwable t) {
        c = c.getSuperclass();
      }
    }
    return null;
  }

  /** Value of a public static int constant, or def. */
  public static int intConstant(String className, String fieldName, int def) {
    Class c = loadClass(className);
    if (c == null) return def;
    try {
      return c.getField(fieldName).getInt(null);
    } catch (Throwable t) {
      return def;
    }
  }

  /** Reads an int instance field of the Grace/Trip BehavingEntity (e.g. "g_drinkArm"), or def. */
  public static int entityIntField(int charId, String fieldName, int def) {
    BehavingEntity e = entity(charId);
    if (e == null) return def;
    Field f = declaredField(e.getClass(), fieldName);
    if (f == null) return def;
    try {
      return f.getInt(e);
    } catch (Throwable t) {
      return def;
    }
  }

  /**
   * All public static final int constants of a class/interface whose name starts with prefix,
   * as {name-without-prefix, value} pairs sorted by value (ties keep declaration order).
   * Pure reflection; EDT-safe.
   */
  public static List intConstants(String className, String prefix) {
    ArrayList out = new ArrayList();
    Class c = loadClass(className);
    if (c == null) return out;
    try {
      Field[] fs = c.getFields();
      for (int i = 0; i < fs.length; i++) {
        Field f = fs[i];
        int mods = f.getModifiers();
        if (!Modifier.isStatic(mods) || f.getType() != Integer.TYPE) continue;
        String n = f.getName();
        if (!n.startsWith(prefix)) continue;
        out.add(new Object[] { n.substring(prefix.length()), new Integer(f.getInt(null)) });
      }
    } catch (Throwable ignored) {
    }
    Collections.sort(out, new Comparator() {
      public int compare(Object a, Object b) {
        int va = ((Integer) ((Object[]) a)[1]).intValue();
        int vb = ((Integer) ((Object[]) b)[1]).intValue();
        return va < vb ? -1 : (va == vb ? 0 : 1);
      }
    });
    return out;
  }
}
