package facade;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.List;
import java.util.Properties;
import java.util.StringTokenizer;

/**
 * Tiny persistent settings store: util/mod/facademod.properties (located as
 * user.dir/../../mod/facademod.properties, override with -Dfacade.modSettings=path).
 * All methods are EDT-safe. Setters save asynchronously (debounced ~1 s on a private daemon thread).
 */
public final class ModSettings {
  // well-known keys
  public static final String OVERLAY_OPACITY = "overlay.opacity";       // int 40..255, default 235
  public static final String OVERLAY_HOTKEY = "overlay.hotkey";         // helper --key value, default INSERT
  public static final String OVERLAY_ENABLED = "overlay.enabled";       // boolean, default true
  public static final String POLL_INTERVAL = "poll.intervalMs";         // int, default 500
  public static final String POLL_SLOW_INTERVAL = "poll.slowIntervalMs"; // int, default 2000
  public static final String MOOD_LOCK_INTERVAL = "mood.lockIntervalMs"; // int, default 300
  public static final String LAST_TAB = "ui.lastTab";                   // string
  public static final String WINDOW_BOUNDS = "ui.bounds";               // "x,y,w,h"
  public static final String NLU_LOG_INJECTED = "nlu.logInjectedToEventLog"; // boolean, default false
  public static final String FAVORITES_PREFIX = "favorites.";           // favorites.<category> = a|b|c

  // AI integration (notes/llm_integration.md section 7; defaults in ModAi)
  public static final String AI_ENABLED = "ai.enabled";                 // boolean, default false
  public static final String AI_PROVIDER = "ai.provider";               // claude | ollama | none
  public static final String AI_UNDERSTANDING = "ai.understanding";     // off | shadow | assist (default shadow)
  public static final String AI_ANSWERS = "ai.answers";                 // off | recorded | generated (default off)
  public static final String AI_DIRECTOR = "ai.director";               // off | on (default off)
  public static final String AI_MODEL_PREFIX = "ai.model.";             // ai.model.nlu|answer|director
  public static final String AI_EFFORT_PREFIX = "ai.effort.";           // ai.effort.nlu|answer|director
  public static final String AI_OLLAMA_URL = "ai.ollama.url";
  public static final String AI_OLLAMA_MODEL = "ai.ollama.model";
  public static final String AI_TTS_GRACE = "ai.tts.grace";
  public static final String AI_TTS_TRIP = "ai.tts.trip";
  public static final String AI_TTS_RATE = "ai.tts.rate";               // int -10..10
  public static final String AI_TTS_VOLUME = "ai.tts.volume";           // int 0..100
  public static final String AI_DEADLINE_NLU = "ai.deadline.nlu";       // ms, default 1500 (a model on this PC: 2500)
  public static final String AI_DEADLINE_ANSWER = "ai.deadline.answer"; // ms, default 6000 (a model on this PC: 8000)
  public static final String AI_DEADLINE_DIRECTOR = "ai.deadline.director"; // ms, default 20000
  public static final String AI_MOUTH_SHAPES = "ai.mouthShapes";        // 10 ints, level 0..9 -> shape

  private static final Properties PROPS = new Properties();
  private static final Object LOCK = new Object();
  private static boolean loaded;
  private static boolean dirty;
  private static Thread saver;

  private ModSettings() {}

  public static File file() {
    String prop = System.getProperty("facade.modSettings");
    if (prop != null && prop.length() > 0) return new File(prop);
    String sep = File.separator;
    File f = new File(System.getProperty("user.dir"), ".." + sep + ".." + sep + "mod" + sep + "facademod.properties");
    try {
      return f.getCanonicalFile();
    } catch (Throwable t) {
      return f;
    }
  }

  /** Loads the file (idempotent; called by ModBackend.start). */
  public static void load() {
    synchronized (LOCK) {
      if (loaded) return;
      loaded = true;
      File f = file();
      if (!f.isFile()) return;
      FileInputStream in = null;
      try {
        in = new FileInputStream(f);
        PROPS.load(in);
      } catch (Throwable t) {
        ModLog.warn("settings", "Could not read " + f + ": " + t);
      } finally {
        try {
          if (in != null) in.close();
        } catch (Throwable ignored) {
        }
      }
    }
  }

  /** Writes the file now. Returns a result text. */
  public static String saveNow() {
    Properties copy;
    synchronized (LOCK) {
      copy = (Properties) PROPS.clone();
      dirty = false;
    }
    File f = file();
    FileOutputStream out = null;
    try {
      File dir = f.getParentFile();
      if (dir != null && !dir.exists()) dir.mkdirs();
      // first beside it: on a full disk this fails, and the settings that are there stay as they are
      File trial = new File(f.getPath() + ".tmp");
      out = new FileOutputStream(trial);
      copy.store(out, "Facade mod settings");
      out.close();
      out = null;
      trial.delete();
      out = new FileOutputStream(f);
      copy.store(out, "Facade mod settings");
      return "Settings saved to " + f;
    } catch (Throwable t) {
      return "Settings save failed: " + t;
    } finally {
      try {
        if (out != null) out.close();
      } catch (Throwable ignored) {
      }
    }
  }

  private static void scheduleSave() {
    synchronized (LOCK) {
      dirty = true;
      if (saver != null) return; // the running saver re-checks dirty before it exits
      saver = new Thread("FacadeMod-settings") {
        public void run() {
          // Loop until nothing is dirty; the exit decision and saver = null happen under LOCK, so a set() that
          // races with a save is never lost (it either sees saver != null and is picked up by the next
          // iteration, or sees saver == null and starts a new saver).
          while (true) {
            try {
              Thread.sleep(1000);
            } catch (InterruptedException ignored) {
            }
            synchronized (LOCK) {
              if (!dirty) {
                saver = null;
                return;
              }
            }
            String r = saveNow();
            if (r.startsWith("Settings save failed")) ModLog.warn("settings", r);
          }
        }
      };
      saver.setDaemon(true);
      saver.start();
    }
  }

  // ---------------------------------------------------------------- typed access

  public static String get(String key, String def) {
    load();
    synchronized (LOCK) {
      String v = PROPS.getProperty(key);
      return v == null ? def : v;
    }
  }

  public static void set(String key, String value) {
    load();
    synchronized (LOCK) {
      if (value == null) PROPS.remove(key);
      else PROPS.setProperty(key, value);
    }
    scheduleSave();
  }

  public static int getInt(String key, int def) {
    try {
      return Integer.parseInt(get(key, "" + def).trim());
    } catch (Throwable t) {
      return def;
    }
  }

  public static void setInt(String key, int v) {
    set(key, "" + v);
  }

  public static boolean getBool(String key, boolean def) {
    String v = get(key, null);
    if (v == null) return def;
    v = v.trim();
    return "true".equalsIgnoreCase(v) || "1".equals(v) || "yes".equalsIgnoreCase(v);
  }

  public static void setBool(String key, boolean v) {
    set(key, v ? "true" : "false");
  }

  /**
   * The mod menu chooses how the next evening runs. "Replay" in the game's end menu starts it without the launcher, so everything
   * the launcher writes for a mode is written here as well (src/launcher/LauncherSettings.cs, ToKeys).
   */
  static void nextMode(String mode) {
    String was = get("ai.mode", "").trim();
    set("ai.mode", mode);
    setBool(AI_ENABLED, !mode.equals("classic"));
    if (!mode.equals("enhanced") || was.equals(mode)) return; // what somebody has switched in the menu during an Enhanced evening stays
    if (get(AI_PROVIDER, "").trim().length() == 0) set(AI_PROVIDER, "ollama");
    set(AI_UNDERSTANDING, "assist");
    set(AI_ANSWERS, "generated");
    set(AI_DIRECTOR, "on");
  }

  /** {x, y, w, h} or null. */
  public static int[] getBounds() {
    String v = get(WINDOW_BOUNDS, null);
    if (v == null) return null;
    StringTokenizer st = new StringTokenizer(v, ", ");
    if (st.countTokens() != 4) return null;
    int[] out = new int[4];
    try {
      for (int i = 0; i < 4; i++) out[i] = Integer.parseInt(st.nextToken());
      return out;
    } catch (Throwable t) {
      return null;
    }
  }

  public static void setBounds(int x, int y, int w, int h) {
    set(WINDOW_BOUNDS, x + "," + y + "," + w + "," + h);
  }

  // convenience getters with clamping
  public static int overlayOpacity() {
    int v = getInt(OVERLAY_OPACITY, 235);
    return v < 40 ? 40 : (v > 255 ? 255 : v);
  }

  /** Keys for the mod menu: they type nothing and the game does not use them (F11 switches the picture, Home the subtitles). */
  public static final String[] HOTKEYS = { "INSERT", "HOME", "END", "PAGEUP", "PAGEDOWN", "DELETE", "PAUSE", "TILDE" };
  private static final String[] HOTKEY_NAMES = { "Insert", "Home", "End", "Page Up", "Page Down", "Delete", "Pause", "the ` key left of 1" };

  /** One of HOTKEYS, or what an older settings file has (F9, 0x2D, ...). Anything else is Insert. */
  public static String overlayHotkey() {
    String k = get(OVERLAY_HOTKEY, "INSERT").trim().toUpperCase();
    for (int i = 0; i < HOTKEYS.length; i++) if (HOTKEYS[i].equals(k)) return k;
    return k.matches("F([1-9]|1[02])|SCROLL|0X[0-9A-F]{1,2}|[0-9]{1,3}") ? k : "INSERT";
  }

  /** The key's name for people. */
  public static String overlayHotkeyName() {
    String k = overlayHotkey();
    for (int i = 0; i < HOTKEYS.length; i++) if (HOTKEYS[i].equals(k)) return HOTKEY_NAMES[i];
    return k;
  }

  public static int pollInterval() {
    int v = getInt(POLL_INTERVAL, 500);
    return v < 100 ? 100 : (v > 10000 ? 10000 : v);
  }

  public static int slowPollInterval() {
    int v = getInt(POLL_SLOW_INTERVAL, 2000);
    return v < 500 ? 500 : (v > 60000 ? 60000 : v);
  }

  public static int moodLockInterval() {
    int v = getInt(MOOD_LOCK_INTERVAL, 300);
    return v < 100 ? 100 : (v > 2000 ? 2000 : v);
  }

  // ---------------------------------------------------------------- favorites

  /** Favorites of a category (e.g. "dialogGrace", "teleport", "gesture"), in insertion order. */
  public static List favorites(String category) {
    ArrayList out = new ArrayList();
    String v = get(FAVORITES_PREFIX + category, "");
    StringTokenizer st = new StringTokenizer(v, "|");
    while (st.hasMoreTokens()) {
      String s = st.nextToken().trim();
      if (s.length() > 0 && !out.contains(s)) out.add(s);
    }
    return out;
  }

  public static boolean isFavorite(String category, String item) {
    return favorites(category).contains(item);
  }

  /** Adds or removes item ('|' is stripped). Returns the new state (true = favorite). */
  public static boolean toggleFavorite(String category, String item) {
    if (item == null) return false;
    item = item.replace('|', '/').trim();
    List l = favorites(category);
    boolean now;
    if (l.contains(item)) {
      l.remove(item);
      now = false;
    } else {
      l.add(item);
      now = true;
    }
    StringBuffer sb = new StringBuffer();
    for (int i = 0; i < l.size(); i++) {
      if (i > 0) sb.append('|');
      sb.append(l.get(i));
    }
    set(FAVORITES_PREFIX + category, sb.toString());
    return now;
  }

  /** All keys currently set (for diagnostics). */
  public static List keys() {
    load();
    ArrayList out = new ArrayList();
    synchronized (LOCK) {
      Enumeration e = PROPS.propertyNames();
      while (e.hasMoreElements()) out.add(e.nextElement());
    }
    return out;
  }
}
