package facade;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.lang.reflect.Field;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Date;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.Iterator;
import java.util.LinkedList;
import java.util.List;
import java.util.Set;
import java.util.StringTokenizer;

import wm.WorkingMemory;

import dramaman.runtime.Beat;
import dramaman.runtime.DramaManager;
import dramaman.runtime.StoryStatusWME;

import facade.characters.wmedef.BeatStatusWME;
import facade.characters.wmedef.DAWME;
import facade.characters.wmedef.PlayerRecentlyTypedTextWME;
import facade.nativeinterface.NativeAnimationInterface;

/**
 * AI orchestrator (notes/llm_integration.md). Owns the sidecar (ModLlmBridge), the three features (Understanding,
 * Answers, Director), floor control, answer playback, the jsonl log and the statistics.
 *
 * Threads: all AI state is changed on one private thread ("FacadeMod-ai", the loop). Game threads only call the
 * tiny entry points onRawText / claimHalt / shouldHold / onTemplateDas, which record or copy and post to the loop.
 * Bridge callbacks arrive on the bridge reader thread and are posted to the loop too. Native calls (mouth, event log,
 * dialog lines, moods, facing) go through ModEngine (worker thread, write throttle). Committing DAWMEs and the floor
 * WME (synchronized game objects, no natives) happen on the loop. Nothing here blocks the NLU thread, the EDT or an
 * ABL thread, and every entry point catches Throwable.
 *
 * Off by default (ai.enabled=false): then the hooks are pure pass-throughs and no process is started.
 */
public final class ModAi {
  public static final String[] PROVIDERS = { "claude", "ollama", "none" };
  public static final String[] MODELS = { "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5" };
  public static final String[] EFFORTS = { "low", "medium", "high" };
  public static final String[] ROLES = { "nlu", "answer", "director" };
  public static final String[] UNDERSTANDING_MODES = { "off", "shadow", "assist" };
  public static final String[] ANSWER_MODES = { "off", "recorded", "generated" };
  public static final String[] DIRECTOR_MODES = { "off", "on" };

  public static final String DEFAULT_MODEL = "claude-opus-5-5";
  public static final String DEFAULT_OLLAMA_URL = "http://localhost:11434";
  public static final String DEFAULT_GRACE_VOICE = "Microsoft Zira Desktop";
  public static final String DEFAULT_TRIP_VOICE = "Microsoft David Desktop";
  public static final String VOICE_TEST_TEXT = "Say a short hello to the player.";
  /** Raw text older than this is not claimed (UttSweep / timeout HALTs pass through). */
  public static final long RAW_FRESH_MS = 2000;
  public static final int KEEP_UTTERANCES = 20;
  /** Mouth frames are decimated to at least this step (<= 15 Hz). */
  public static final int MOUTH_STEP_MS = 67;

  private ModAi() {}

  // =====================================================================================
  // settings
  // =====================================================================================

  private static volatile boolean enabled;
  private static volatile int understanding = 1;
  private static volatile int answers;
  private static volatile boolean director;
  private static volatile boolean started;

  private static int indexOf(String[] a, String v, int def) {
    if (v != null) {
      for (int i = 0; i < a.length; i++) {
        if (a[i].equalsIgnoreCase(v.trim())) return i;
      }
    }
    return def;
  }

  /** Reloads the cached feature switches from ModSettings. */
  static void reloadSettings() {
    enabled = ModSettings.getBool(ModSettings.AI_ENABLED, false);
    understanding = indexOf(UNDERSTANDING_MODES, ModSettings.get(ModSettings.AI_UNDERSTANDING, "shadow"), 1);
    answers = indexOf(ANSWER_MODES, ModSettings.get(ModSettings.AI_ANSWERS, "off"), 0);
    director = indexOf(DIRECTOR_MODES, ModSettings.get(ModSettings.AI_DIRECTOR, "off"), 0) == 1;
    if (ModScene.remaster()) { // the story engine does all of it; the hybrid features stay off
      understanding = 0;
      answers = 0;
      director = false;
    }
  }

  public static boolean isEnabled() {
    return enabled;
  }

  public static String understandingMode() {
    return UNDERSTANDING_MODES[understanding];
  }

  public static String answersMode() {
    return ANSWER_MODES[answers];
  }

  public static String directorMode() {
    return director ? "on" : "off";
  }

  public static String provider() {
    return PROVIDERS[indexOf(PROVIDERS, ModSettings.get(ModSettings.AI_PROVIDER, "claude"), 0)];
  }

  public static String model(String role) {
    String v = ModSettings.get(ModSettings.AI_MODEL_PREFIX + role, DEFAULT_MODEL).trim();
    return v.length() == 0 ? DEFAULT_MODEL : v;
  }

  public static String effort(String role) {
    String def = "director".equals(role) ? "medium" : "low";
    return EFFORTS[indexOf(EFFORTS, ModSettings.get(ModSettings.AI_EFFORT_PREFIX + role, def), indexOf(EFFORTS, def, 0))];
  }

  public static int deadline(String role) {
    boolean here = "ollama".equals(provider()); // a model on this PC: after 1500 ms one line in four was still not read (notes/llm_sidecar.md)
    if ("nlu".equals(role)) return clamp(ModSettings.getInt(ModSettings.AI_DEADLINE_NLU, here ? 2500 : 1500), 300, 10000);
    if ("answer".equals(role)) return clamp(ModSettings.getInt(ModSettings.AI_DEADLINE_ANSWER, here ? 8000 : 6000), 1000, 30000);
    return clamp(ModSettings.getInt(ModSettings.AI_DEADLINE_DIRECTOR, 20000), 2000, 120000);
  }

  static int clamp(int v, int lo, int hi) {
    return v < lo ? lo : (v > hi ? hi : v);
  }

  public static String ollamaUrl() {
    return ModSettings.get(ModSettings.AI_OLLAMA_URL, DEFAULT_OLLAMA_URL).trim();
  }

  public static String ollamaModel() {
    return ModSettings.get(ModSettings.AI_OLLAMA_MODEL, "").trim();
  }

  public static String voice(int ch) {
    String neural = ModSettings.get(ch == ModGame.GRACE ? "ai.voice.grace" : "ai.voice.trip", "").trim();
    if (neural.length() > 0) return neural;
    return ch == ModGame.GRACE ? ModSettings.get(ModSettings.AI_TTS_GRACE, DEFAULT_GRACE_VOICE)
        : ModSettings.get(ModSettings.AI_TTS_TRIP, DEFAULT_TRIP_VOICE);
  }

  public static int ttsRate() {
    return clamp(ModSettings.getInt(ModSettings.AI_TTS_RATE, 0), -10, 10);
  }

  public static int ttsVolume() {
    return clamp(ModSettings.getInt(ModSettings.AI_TTS_VOLUME, 100), 0, 100);
  }

  public static String mouthShapesSpec() {
    return ModSettings.get(ModSettings.AI_MOUTH_SHAPES, ModAiRules.DEFAULT_MOUTH_SHAPES);
  }

  private static String orElse(String key, String def) {
    String v = ModSettings.get(key, "").trim();
    return v.length() == 0 ? def : v;
  }

  /** The CONFIG message body built from the settings. */
  public static String configJson() {
    ModLlmBridge.Json j = new ModLlmBridge.Json().obj();
    j.kv("provider", provider());
    j.key("models").obj();
    for (int i = 0; i < ROLES.length; i++) j.kv(ROLES[i], model(ROLES[i]));
    j.end();
    j.key("effort").obj();
    for (int i = 0; i < ROLES.length; i++) j.kv(ROLES[i], effort(ROLES[i]));
    j.end();
    j.key("ollama").obj().kv("url", ollamaUrl()).kv("model", ollamaModel()).end();
    j.key("tts").obj().kv("engine", ModSettings.get("ai.voice.engine", "auto")).kv("grace", voice(ModGame.GRACE)).kv("trip", voice(ModGame.TRIP))
        .kv("rate", ttsRate()).kv("volume", ttsVolume()).kv("online", "elevenlabs".equals(ModSettings.get("ai.voices", "local")) ? "elevenlabs" : "")
        .kv("elevenGrace", ModSettings.get("ai.eleven.grace", "")).kv("elevenTrip", ModSettings.get("ai.eleven.trip", ""));
    // "<voice model>:<voice>" of each; empty = the helper works it out from the older fields (notes/choices.md)
    j.key("cast").obj().kv("grace", ModSettings.get("ai.speaker.grace", "").trim()).kv("trip", ModSettings.get("ai.speaker.trip", "").trim()).end().end();
    // remaster mode: who writes (claude = the user's Claude Code; deepseek = official API with the user's key; auto = local model)
    j.key("scene").obj().kv("backend", ModSettings.get("ai.brain", "auto")).kv("cloudModel", ModSettings.get("ai.brain.model", "deepseek-flash"))
        .kv("claudeModel", ModSettings.get("ai.claude.model", "claude-opus-5-6")).kv("drama", orElse("ai.drama", "same"))
        .kv("standIn", orElse("ai.standin", "ask")).kv("script", ModSettings.get("ai.script", "").trim()).end();
    // every ai.opt.<name> as it stands in the settings; the helper knows what it means (notes/settings.md)
    j.key("options").obj();
    java.util.List keys = ModSettings.keys();
    java.util.Collections.sort(keys);
    for (int i = 0; i < keys.size(); i++) {
      String k = (String) keys.get(i);
      if (k.startsWith("ai.opt.") && k.length() > 7) j.kv(k.substring(7), ModSettings.get(k, "").trim());
    }
    j.end();
    j.key("deadlines").obj();
    for (int i = 0; i < ROLES.length; i++) j.kv(ROLES[i], deadline(ROLES[i]));
    j.end();
    return j.end().toString();
  }

  // ---- setters used by the UI (EDT-safe)

  public static void setEnabled(final boolean on) {
    ModSettings.setBool(ModSettings.AI_ENABLED, on);
    enabled = on;
    LOOP.post(new Runnable() {
      public void run() {
        if (on) {
          ModLog.info("ai", "AI enabled (understanding " + understandingMode() + ", answers " + answersMode() + ", director "
              + directorMode() + ")");
          installGate();
          startHelper();
        } else {
          ModLog.info("ai", "AI disabled");
          shutdownFeatures("AI disabled");
          stopHelper(false);
        }
      }
    });
  }

  public static void setUnderstanding(String mode) {
    int i = indexOf(UNDERSTANDING_MODES, mode, understanding);
    ModSettings.set(ModSettings.AI_UNDERSTANDING, UNDERSTANDING_MODES[i]);
    understanding = i;
  }

  public static void setAnswers(String mode) {
    int i = indexOf(ANSWER_MODES, mode, answers);
    ModSettings.set(ModSettings.AI_ANSWERS, ANSWER_MODES[i]);
    answers = i;
  }

  public static void setDirector(boolean on) {
    ModSettings.set(ModSettings.AI_DIRECTOR, on ? "on" : "off");
    director = on;
    if (!on) {
      LOOP.post(new Runnable() {
        public void run() {
          restoreWeights("director off");
        }
      });
    }
  }

  /** Call after changing provider/model/effort/ollama/tts/deadline settings: re-sends CONFIG. */
  public static void configChanged() {
    LOOP.post(new Runnable() {
      public void run() {
        ModLlmBridge b = bridge;
        if (b != null && b.isReady()) {
          b.control("CONFIG", configJson());
          b.control("STATUS", "{}");
        }
      }
    });
  }

  /** Asks the helper for a fresh STATUS line. */
  public static void requestStatus() {
    LOOP.post(new Runnable() {
      public void run() {
        ModLlmBridge b = bridge;
        if (b != null && b.isAlive()) b.control("STATUS", "{}");
      }
    });
  }

  // =====================================================================================
  // lifecycle
  // =====================================================================================

  /** Called by ModBackend.start(). Never throws. */
  public static synchronized void start() {
    if (started) return;
    started = true;
    try {
      reloadSettings();
      ModScene.prepare(); // a Remastered evening waits for the helper from here on
      if (enabled) {
        LOOP.post(new Runnable() {
          public void run() {
            ModLog.info("ai", "AI integration is ON (experimental): understanding " + understandingMode() + ", answers "
                + answersMode() + ", director " + directorMode() + ", provider " + provider());
            installGate();
            startHelper();
          }
        });
      }
    } catch (Throwable t) {
      ModLog.warn("ai", "AI start failed: " + t);
    }
  }

  private static volatile ModLlmBridge bridge;
  private static volatile String helperState = "off";
  private static volatile String lastControl = "";
  private static volatile long helperStartedAt;
  private static int restarts;

  /** Runs r on the AI loop (keeps messages to the helper in order). */
  static void post(Runnable r) {
    LOOP.post(r);
  }

  /** "off", "not installed", "starting", "ready", "exited", "stopping", "error: ...". */
  public static String helperState() {
    return helperState;
  }

  public static ModLlmBridge bridge() {
    return bridge;
  }

  public static boolean helperReady() {
    ModLlmBridge b = bridge;
    return b != null && b.isReady();
  }

  public static boolean helperInstalled() {
    return ModLlmBridge.installed();
  }

  /** key=value info from READY and the latest STATUS (STATUS wins). */
  public static HashMap helperInfo() {
    HashMap m = new HashMap();
    ModLlmBridge b = bridge;
    if (b != null) {
      m.putAll(b.readyInfo());
      m.putAll(b.statusInfo());
    }
    return m;
  }

  /** Loop thread. */
  private static void startHelper() {
    if (!enabled) return;
    ModLlmBridge old = bridge;
    if (old != null && old.isAlive()) return;
    if (!ModLlmBridge.installed()) {
      helperState = "not installed";
      ModLog.warn("ai", "AI helper not installed (see Status in the launcher)");
      ModScene.helperLost("it is not installed");
      return;
    }
    helperState = "starting";
    helperStartedAt = System.currentTimeMillis();
    final ModLlmBridge[] self = new ModLlmBridge[1];
    ModLlmBridge b = ModLlmBridge.start(new ModLlmBridge.Listener() {
      public void control(final String type, final String args) {
        LOOP.post(new Runnable() {
          public void run() {
            onControl(self[0], type, args);
          }
        });
      }
    });
    self[0] = b;
    if (b == null) {
      helperState = "error: " + ModLlmBridge.lastStartError();
      ModLog.warn("ai", ModLlmBridge.lastStartError());
      ModScene.helperLost("its program does not start");
      return;
    }
    bridge = b;
    ModLog.info("ai", "AI helper starting (" + ModLlmBridge.helperDir() + ")");
  }

  private static void onControl(ModLlmBridge b, String type, String args) {
    if (b == null || b != bridge) return; // an old helper
    lastControl = type + " " + ModLlmBridge.clip(args, 160);
    if (type.equals("READY")) {
      helperState = "ready";
      ModLog.info("ai", "AI helper ready after " + b.readyDelay() + " ms: " + args);
      b.control("CONFIG", configJson());
      b.control("STATUS", "{}");
      ModScene.helperReady();
    } else if (type.equals("EXIT")) {
      helperState = b.isClosing() ? "off" : "exited" + (b.exitCode() == Integer.MIN_VALUE ? "" : " (code " + b.exitCode() + ")");
      bridge = null;
      shutdownFeatures("helper exited");
      if (b.isClosing()) return;
      ModScene.helperGone();
      if (restarts >= 3) {
        ModLog.warn("ai", "AI helper exited; use 'Restart AI helper' on the AI page");
        ModScene.helperLost("it stopped several times");
      } else {
        restarts++;
        ModLog.warn("ai", "AI helper exited; starting it again");
        LOOP.later(1500, new Runnable() {
          public void run() {
            startHelper();
          }
        });
      }
    } else if (type.equals("ERR")) {
      ModLog.warn("ai", "AI helper: ERR " + args);
    }
  }

  /** Loop thread. Closes the helper on a separate thread (the close waits for the process). */
  private static void stopHelper(final boolean restart) {
    final ModLlmBridge b = bridge;
    bridge = null;
    if (b == null) {
      helperState = enabled ? helperState : "off";
      if (restart) startHelper();
      return;
    }
    helperState = "stopping";
    Thread t = new Thread("FacadeMod-ai-stop") {
      public void run() {
        boolean clean = false;
        try {
          clean = b.close(3000);
        } catch (Throwable ignored) {
        }
        final boolean c = clean;
        LOOP.post(new Runnable() {
          public void run() {
            ModLog.info("ai", "AI helper stopped" + (c ? "" : " (killed)"));
            if (bridge == null) helperState = "off";
            if (restart && enabled) startHelper();
          }
        });
      }
    };
    t.setDaemon(true);
    t.start();
  }

  /** "Restart AI helper" (EDT-safe). */
  public static void restartHelper() {
    LOOP.post(new Runnable() {
      public void run() {
        if (!enabled) {
          helperState = "off";
          return;
        }
        ModLog.info("ai", "Restarting the AI helper");
        ModScene.helperGone(); // what it had queued is never spoken: the new one does not know these lines
        shutdownFeatures("helper restart");
        stopHelper(true);
      }
    });
  }

  /** Releases everything the AI holds: held utterances get their template DAs, playback stops, weights restored. */
  private static void shutdownFeatures(String why) {
    for (int i = 0; i < RECENT.size(); i++) {
      Utterance u = (Utterance) RECENT.get(i);
      if (!u.finalized) supersede(u, why);
    }
    restoreWeights(why);
    releaseAllFloor();
  }

  private static void installGate() {
    try {
      if (!ModDaGate.isInstalled() && ModNluMain.NLU != null) ModDaGate.install(ModNluMain.NLU);
    } catch (Throwable t) {
      ModLog.warn("ai", "DA gate: " + t);
    }
  }

  // =====================================================================================
  // the loop (single AI thread)
  // =====================================================================================

  private static final Loop LOOP = new Loop();

  private static final class Loop implements Runnable {
    private final LinkedList queue = new LinkedList();
    private final ArrayList timers = new ArrayList(); // Object[]{Long due, Runnable}
    private Thread thread;
    private long nextTick;
    private long lastError;

    synchronized boolean post(Runnable r) {
      ensure();
      if (queue.size() > 2000) return false;
      queue.addLast(r);
      notifyAll();
      return true;
    }

    synchronized void later(long ms, Runnable r) {
      ensure();
      timers.add(new Object[] { new Long(System.currentTimeMillis() + Math.max(0, ms)), r });
      notifyAll();
    }

    private void ensure() {
      if (thread == null || !thread.isAlive()) {
        thread = new Thread(this, "FacadeMod-ai");
        thread.setDaemon(true);
        thread.setPriority(Thread.NORM_PRIORITY);
        thread.start();
      }
    }

    public void run() {
      while (true) {
        Runnable job = null;
        synchronized (this) {
          if (Thread.currentThread() != thread) return;
          long now = System.currentTimeMillis();
          long next = nextTick;
          for (int i = 0; i < timers.size(); i++) {
            Object[] t = (Object[]) timers.get(i);
            long due = ((Long) t[0]).longValue();
            if (due <= now) {
              job = (Runnable) t[1];
              timers.remove(i);
              break;
            }
            if (due < next) next = due;
          }
          if (job == null && !queue.isEmpty()) job = (Runnable) queue.removeFirst();
          if (job == null && now >= nextTick) {
            nextTick = now + 250;
            job = TICK;
          }
          if (job == null) {
            try {
              wait(Math.max(1, Math.min(250, next - now)));
            } catch (InterruptedException ignored) {
            }
            continue;
          }
        }
        try {
          job.run();
        } catch (Throwable t) {
          long now = System.currentTimeMillis();
          if (now - lastError > 5000) {
            lastError = now;
            try {
              ModLog.warn("ai", "AI loop recovered from " + t);
            } catch (Throwable ignored) {
            }
          }
        }
      }
    }
  }

  private static final Runnable TICK = new Runnable() {
    public void run() {
      tick();
    }
  };

  private static long lastFloorRefresh, lastDirectorTick;

  private static void tick() {
    long now = System.currentTimeMillis();
    if (floorHeld && now - lastFloorRefresh >= 1000) {
      lastFloorRefresh = now;
      setFloor(true);
    }
    for (int i = 0; i < RECENT.size(); i++) {
      Utterance u = (Utterance) RECENT.get(i);
      if (!u.finalized && u.watchdogAt > 0 && now > u.watchdogAt) {
        u.watchdogAt = 0;
        ModLog.warn("ai", "AI watchdog: utterance \"" + ModLlmBridge.clip(u.text, 40) + "\" took too long ("
            + u.state() + ")");
        supersede(u, "watchdog");
      }
    }
    if (now - lastDirectorTick >= 1000) {
      lastDirectorTick = now;
      directorTick();
    }
  }

  // =====================================================================================
  // raw text and the DA gate (game threads: fast, never throw)
  // =====================================================================================

  private static final Object RAW = new Object();
  private static String rawText;
  private static long rawAt;
  private static boolean rawInjected;
  private static boolean rawClaimed = true;

  /**
   * Called by ModTextHook (NLU thread) when a real player line arrives, before the template
   * NLU runs. Records it; never blocks or throws.
   */
  public static void onRawText(String t, boolean injected) {
    try {
      if (!enabled || t == null) return;
      final String s = t.trim();
      final long now = System.currentTimeMillis();
      synchronized (RAW) {
        rawText = s;
        rawAt = now;
        rawInjected = injected;
        rawClaimed = false;
      }
      LOOP.post(new Runnable() {
        public void run() {
          addPlayerLine(now, s);
          for (int i = 0; i < RECENT.size(); i++) {
            Utterance u = (Utterance) RECENT.get(i);
            if (!u.finalized && !u.dry && !u.test) supersede(u, "player spoke again");
          }
        }
      });
    } catch (Throwable ignored) {
    }
  }

  static final int CLAIM_LOG = 0, CLAIM_SHADOW = 1, CLAIM_ASSIST = 2, CLAIM_DRY = 3;

  /** What the gate captured for one HALT. */
  static final class Claim {
    final int kind;
    final String text;
    final long arrived;
    final boolean injected;
    final DryRunListener listener;
    final String note;

    Claim(int kind, String text, long arrived, boolean injected, DryRunListener l, String note) {
      this.kind = kind;
      this.text = text;
      this.arrived = arrived;
      this.injected = injected;
      this.listener = l;
      this.note = note;
    }
  }

  /** Gate (on HALT): null = pass through untouched; else the utterance this HALT belongs to. */
  static Object claimHalt() {
    if (dryActive) {
      dryClaimed = true;
      return new Claim(CLAIM_DRY, dryText, System.currentTimeMillis(), true, dryListener, "");
    }
    if (!enabled || understanding == 0) return null;
    String text;
    long at;
    boolean inj;
    synchronized (RAW) {
      if (rawClaimed || rawText == null || System.currentTimeMillis() - rawAt > RAW_FRESH_MS) return null;
      rawClaimed = true;
      text = rawText;
      at = rawAt;
      inj = rawInjected;
    }
    if (!helperReady()) return new Claim(CLAIM_LOG, text, at, inj, null, "AI helper " + helperState);
    return new Claim(understanding == 2 ? CLAIM_ASSIST : CLAIM_SHADOW, text, at, inj, null, "");
  }

  /** Gate: whether the claimed DAs are withheld from the game until the AI decides. */
  static boolean shouldHold(Object claim, List copy) {
    Claim c = (Claim) claim;
    if (c.kind == CLAIM_DRY || c.kind == CLAIM_ASSIST) return true;
    if (c.kind == CLAIM_SHADOW) return answers != 0 && ModAiRules.onlyNotUnderstood(toInts(copy));
    return false;
  }

  /** Gate: hands over the captured DAs (posted to the loop; commits directly if the loop is unavailable). */
  static void onTemplateDas(Object claim, final List copy, final boolean held) {
    final Claim c = (Claim) claim;
    boolean posted = LOOP.post(new Runnable() {
      public void run() {
        process(c, copy, held);
      }
    });
    if (!posted && held && c.kind != CLAIM_DRY) commitDirect(copy, "AI loop unavailable");
  }

  static boolean dryRunActive() {
    return dryActive;
  }

  /** Commits DAWMEs to TripMemory as the original FactListener would (gate error / loop unavailable). */
  static void commitDirect(List wmes, String why) {
    try {
      if (wmes != null && wmes.size() > 0) {
        WorkingMemory tm = WorkingMemory.lookupRegisteredMemory("TripMemory");
        if (tm != null) tm.addWMEs(new ArrayList(wmes));
      }
      ModLog.warn("ai", "Committed the game's own DAs directly (" + why + ")");
    } catch (Throwable ignored) {
    }
  }

  static int[][] toInts(List wmes) {
    if (wmes == null) return new int[0][];
    ArrayList out = new ArrayList();
    for (int i = 0; i < wmes.size(); i++) {
      Object o = wmes.get(i);
      if (o instanceof DAWME) {
        DAWME d = (DAWME) o;
        out.add(new int[] { d.getId(), d.getCharID(), d.getParam1(), d.getParam2(), d.getParam3() });
      }
    }
    return (int[][]) out.toArray(new int[out.size()][]);
  }

  // =====================================================================================
  // utterances
  // =====================================================================================

  /** Receives the result of a dry run (on the AI thread; marshal to the EDT yourself). */
  public interface DryRunListener {
    void dryRunDone(DryRunResult r);
  }

  /** Immutable dry-run outcome. */
  public static final class DryRunResult {
    public final String text;
    /** null when the game's template NLU could not run (game not running). */
    public final int[][] template;
    /** null when no model result. */
    public final int[][] model;
    public final boolean offscript;
    public final String conf, addressee, gist;
    /** "ok", "fallback", "none" or "" when the model was not asked. */
    public final String status;
    public final String reason;
    public final long ms;
    public final String modelName;
    /** What assist mode would commit. */
    public final String assistWould;
    public final String note;

    DryRunResult(Utterance u, String note) {
      this.text = u.text;
      this.template = u.templateKnown ? u.template : null;
      this.model = "ok".equals(u.nluStatus) || u.modelDas.size() > 0 ? u.model() : null;
      this.offscript = u.offscript;
      this.conf = u.conf;
      this.addressee = u.addressee;
      this.gist = u.gist;
      this.status = u.nluStatus;
      this.reason = u.nluReason;
      this.ms = u.nluMs;
      this.modelName = u.modelName;
      this.assistWould = describe(u.preview);
      this.note = note == null ? "" : note;
    }
  }

  /** Readable summary of a decision ("the model's acts: Praise to Grace", "an answer instead of acts", ...). */
  static String describe(ModAiRules.Decision d) {
    if (d == null) return "";
    if (d.answer) return "an answer from Grace or Trip (no acts committed)";
    String what = ModAiRules.format(d.chosen);
    if (ModAiRules.SRC_MODEL.equals(d.source)) return "the model's acts: " + what;
    if (ModAiRules.SRC_MODEL_KEPT.equals(d.source)) return "the model's acts plus the game's Inappropriate/Goodbye: " + what;
    return "the game's acts (" + d.reason + "): " + what;
  }

  /** One player line through the AI. Mutated only on the AI loop. */
  static final class Utterance {
    final int seq;
    final long arrived;
    final String text;
    final String mode; // shadow, assist, log, dry-run, voice-test
    final boolean injected;
    final boolean dry, test;
    DryRunListener listener;
    List templateWmes = new ArrayList();
    int[][] template = new int[0][];
    boolean templateKnown = true;
    boolean held;
    int beatId = -1;
    String beatName = "";
    // understanding
    int nluId;
    final ArrayList modelDas = new ArrayList();
    boolean nlux, offscript;
    String conf = "", addressee = "none", gist = "";
    String nluStatus = "", nluReason = "", modelName = "";
    long nluMs = -1;
    ModAiRules.Decision preview;
    boolean resolved;
    String used = "pending";
    String fallback = "";
    // answers
    String answerMode = "";
    int answerId;
    boolean answerKeepOpen;
    String answerState = "";
    int answerChar = -1, answerScript = -1, answerMood = -1, answerStrength = -1;
    long answerDur;
    String answerText = "";
    int[] levels;
    int frameMs;
    boolean playSent, playing, played;
    long answerMs = -1;
    String answerResult = "";
    int testChar = -1;
    long watchdogAt;
    int waited; // for the end of a line of the game, 200 ms each
    boolean finalized;

    Utterance(int seq, long arrived, String text, String mode, boolean injected) {
      this.seq = seq;
      this.arrived = arrived;
      this.text = text == null ? "" : text;
      this.mode = mode;
      this.injected = injected;
      this.dry = "dry-run".equals(mode);
      this.test = "voice-test".equals(mode);
    }

    String state() {
      if (finalized) return "done";
      if (answerState.length() > 0) return "answer " + answerState;
      if (!resolved) return "waiting for the model";
      return used;
    }

    int[][] model() {
      return (int[][]) modelDas.toArray(new int[modelDas.size()][]);
    }
  }

  /** Immutable table row for the UI. */
  public static final class Row {
    public final int seq;
    public final long time;
    public final String text, mode, template, model, used, ms, answer, state;

    Row(Utterance u) {
      seq = u.seq;
      time = u.arrived;
      text = u.text;
      mode = u.mode;
      template = u.templateKnown ? ModAiRules.format(u.template) : "(game NLU not running)";
      model = u.nluStatus.length() == 0 && u.modelDas.size() == 0 ? (u.nluId != 0 ? "..." : "-")
          : ModAiRules.format(u.model()) + (u.nlux && u.offscript ? " [offscript]" : "")
          + ("ok".equals(u.nluStatus) || u.nluStatus.length() == 0 ? "" : " [" + u.nluStatus + " " + u.nluReason + "]");
      used = u.used + (u.fallback.length() > 0 ? " (" + u.fallback + ")" : "");
      ms = u.nluMs < 0 ? "" : String.valueOf(u.nluMs);
      answer = u.answerText.length() > 0 ? ModGame.charName(u.answerChar) + ": " + u.answerText
          + (u.answerResult.length() > 0 ? " [" + u.answerResult + "]" : "")
          : (u.answerResult.length() > 0 ? "[" + u.answerResult + "]" : (u.answerState.length() > 0 ? u.answerState : ""));
      state = u.state();
    }
  }

  private static final ArrayList RECENT = new ArrayList(); // newest first (loop only)
  private static volatile Row[] rows = new Row[0];
  private static int seq;
  private static final LinkedList PLAYER_LINES = new LinkedList(); // Object[]{Long, String} (loop only)

  /** Newest first, at most 20. EDT-safe. */
  public static Row[] rows() {
    return rows;
  }

  private static void publish() {
    Row[] r = new Row[RECENT.size()];
    for (int i = 0; i < r.length; i++) r[i] = new Row((Utterance) RECENT.get(i));
    rows = r;
  }

  private static void addPlayerLine(long t, String s) {
    PLAYER_LINES.addLast(new Object[] { new Long(t), s });
    while (PLAYER_LINES.size() > 10) PLAYER_LINES.removeFirst();
  }

  private static Utterance newUtterance(long arrived, String text, String mode, boolean injected) {
    Utterance u = new Utterance(++seq, arrived, text, mode, injected);
    if (!u.dry) {
      RECENT.add(0, u);
      while (RECENT.size() > KEEP_UTTERANCES) {
        Utterance old = (Utterance) RECENT.remove(RECENT.size() - 1);
        if (!old.finalized) supersede(old, "dropped");
      }
    }
    ModSnapshot s = ModSnapshot.latest();
    u.beatId = s.activeBeatId;
    u.beatName = s.activeBeatName == null ? "" : s.activeBeatName;
    return u;
  }

  /** Loop: a claimed HALT. */
  private static void process(Claim c, List copy, boolean held) {
    String mode = c.kind == CLAIM_DRY ? "dry-run" : (c.kind == CLAIM_ASSIST ? "assist" : (c.kind == CLAIM_SHADOW ? "shadow" : "log"));
    Utterance u = newUtterance(c.arrived, c.text, mode, c.injected);
    u.listener = c.listener;
    u.templateWmes = copy == null ? new ArrayList() : copy;
    u.template = toInts(u.templateWmes);
    u.held = held && !u.dry;
    if (!u.dry) countUtterance();
    if (c.kind == CLAIM_LOG) {
      u.resolved = true;
      u.used = "template";
      u.fallback = c.note;
      finish(u);
      if (understanding == 2) read(false, "error");
      return;
    }
    if (u.dry && (!enabled || !helperReady())) {
      u.resolved = true;
      u.used = "-";
      finishDry(u, !enabled ? "AI is off: only the game's own understanding is shown (nothing was sent)."
          : "AI helper " + helperState + ": only the game's own understanding is shown.");
      return;
    }
    if (u.held) hold(u);
    sendNlu(u);
    publish();
  }

  private static void sendNlu(final Utterance u) {
    ModLlmBridge b = bridge;
    if (b == null || !b.isReady()) {
      nluEnded(u, null);
      return;
    }
    int dl = deadline("nlu");
    String json = nluJson(u, dl);
    u.watchdogAt = u.dry ? 0 : System.currentTimeMillis() + dl + 3000;
    countRequest();
    ModLlmBridge.Request r = b.request("NLU", json, dl, new ModLlmBridge.Handler() {
      public void message(final ModLlmBridge.Request req, final String type, final String args) {
        LOOP.post(new Runnable() {
          public void run() {
            onNluMessage(u, req, type, args);
          }
        });
      }
    }, false);
    u.nluId = r.id;
  }

  private static void onNluMessage(Utterance u, ModLlmBridge.Request r, String type, String args) {
    if (u.resolved && !u.dry) return;
    if (type.equals("DA")) {
      int[] d = ModAiRules.parseDa(args);
      if (d != null && u.modelDas.size() < 6) u.modelDas.add(d);
    } else if (type.equals("NLUX")) {
      u.nlux = true;
      StringTokenizer st = new StringTokenizer(args, " ");
      StringBuffer gist = new StringBuffer();
      while (st.hasMoreTokens()) {
        String t = st.nextToken();
        if (gist.length() == 0 && t.startsWith("offscript=")) u.offscript = t.endsWith("=1");
        else if (gist.length() == 0 && t.startsWith("conf=")) u.conf = t.substring(5);
        else if (gist.length() == 0 && t.startsWith("addressee=")) u.addressee = t.substring(10);
        else {
          if (gist.length() > 0) gist.append(' ');
          gist.append(t);
        }
      }
      u.gist = gist.toString();
    } else if (type.equals("END")) {
      nluEnded(u, r);
    }
  }

  /** Loop: the NLU request ended (r == null: never sent). */
  private static void nluEnded(Utterance u, ModLlmBridge.Request r) {
    if (u.resolved && !u.dry) return;
    boolean ok = r != null && "ok".equals(r.endStatus());
    u.nluStatus = r == null ? "fallback" : r.endStatus();
    u.nluReason = r == null ? "helper not ready" : r.endReason();
    u.modelName = r == null ? "" : r.endModel();
    u.nluMs = r == null ? -1 : r.elapsedMs();
    if (r != null) recordNlu(ok, u.nluMs);
    if ("assist".equals(u.mode)) read(ok, u.nluReason);
    boolean answersOn = answers != 0;
    u.preview = ModAiRules.arbitrate(u.template, ok ? u.model() : null, ok, u.nluReason, u.offscript, answersOn);
    if (u.dry) {
      u.resolved = true;
      u.used = "-";
      finishDry(u, "");
      return;
    }
    u.resolved = true;
    ModAiRules.Decision d = "assist".equals(u.mode) ? u.preview : ModAiRules.shadow(u.template, answersOn);
    if (d.answer && u.held && (ok || !told)) { // a model that does not even read in time would only keep them waiting longer
      u.used = "answer";
      startAnswer(u);
      publish();
      return;
    }
    if ("assist".equals(u.mode)) {
      commit(u, d);
      u.used = d.source;
      u.fallback = d.reason;
    } else {
      u.used = "template";
      u.fallback = "shadow";
      if (u.held) commitTemplate(u);
    }
    release(u);
    finish(u);
  }

  private static int alone;     // typed lines in a row that the game had to understand by itself
  private static boolean told;

  /** Loop (Enhanced): the model has read a typed line, or not. After three in a row the player is told; once, until it works again. */
  private static void read(boolean ok, String why) {
    if (ok) {
      alone = 0;
      told = false;
      return;
    }
    if (why.equals("refusal") || ++alone < 3 || told) return;
    told = true;
    boolean slow = why.equals("timeout") || why.equals("deadline");
    ModLog.warn("ai", alone + " lines without the model (" + why + ", helper " + helperState + "); the player is told");
    ModSubtitles.notice((slow ? "The model is too slow tonight" : "The AI does not answer") + ". Until it does, Grace and Trip understand you as they did in 2005.", 10000);
  }

  /** Commits the decision's DAs (template objects when the template won, new DAWMEs for model DAs). */
  private static void commit(Utterance u, ModAiRules.Decision d) {
    if (!u.held) return;
    if (!d.usedModel()) {
      commitTemplate(u);
      return;
    }
    ArrayList out = new ArrayList();
    long now = System.currentTimeMillis();
    for (int i = 0; i < d.chosen.length; i++) {
      int[] x = d.chosen[i];
      out.add(new DAWME(x[0], x[1], x[2], x[3], x[4], now));
    }
    for (int i = 0; i < u.templateWmes.size(); i++) {
      Object o = u.templateWmes.get(i);
      if (!(o instanceof DAWME)) out.add(o); // anything else the template produced is kept
    }
    addToTrip(out, u.arrived);
    u.held = false;
  }

  private static void commitTemplate(Utterance u) {
    if (!u.held) return;
    addToTrip(u.templateWmes, u.arrived);
    u.held = false;
  }

  private static void addToTrip(List wmes, long arrived) {
    try {
      StoryStatusWME ss = ModGame.storyStatus();
      if (ss != null) ss.setNLPProcessingStarted(arrived);
    } catch (Throwable ignored) {
    }
    try {
      if (wmes != null && wmes.size() > 0) {
        WorkingMemory tm = WorkingMemory.lookupRegisteredMemory("TripMemory");
        if (tm != null) tm.addWMEs(new ArrayList(wmes));
      }
    } catch (Throwable t) {
      ModLog.warn("ai", "Committing DAs failed: " + t);
    }
  }

  /** Loop: ends an unfinished utterance early. Held DAs go to the game unless an answer already started playing. */
  private static void supersede(Utterance u, String why) {
    if (u.finalized) return;
    ModLlmBridge b = bridge;
    if (!u.resolved) {
      if (b != null && u.nluId != 0) b.cancel(u.nluId);
      u.resolved = true;
      u.used = "template";
      u.fallback = why;
      if (u.nluStatus.length() == 0) {
        u.nluStatus = "fallback";
        u.nluReason = "cancelled";
      }
      recordFallback();
      commitTemplate(u);
    } else if (u.answerId != 0) {
      if (b != null) b.cancel(u.answerId);
      if (u.playing || u.playSent) {
        stopMouth();
        if (u.playing) ModSubtitles.clear();
        u.answerResult = "interrupted (" + why + ")";
      } else {
        u.answerResult = "not played (" + why + ")";
        if (!u.test) commitTemplate(u);
      }
    }
    release(u);
    finish(u);
  }

  private static void finish(Utterance u) {
    if (u.finalized) return;
    u.finalized = true;
    u.watchdogAt = 0;
    release(u);
    if (!u.dry && !u.test) writeJsonl(u);
    publish();
  }

  private static void finishDry(Utterance u, String note) {
    u.finalized = true;
    DryRunListener l = u.listener;
    if (l != null) {
      try {
        l.dryRunDone(new DryRunResult(u, note));
      } catch (Throwable t) {
        ModLog.warn("ai", "dry-run listener threw " + t);
      }
    }
  }

  // =====================================================================================
  // request JSON
  // =====================================================================================

  private static void beatJson(ModLlmBridge.Json j, Utterance u) {
    ModSnapshot s = ModSnapshot.latest();
    j.key("beat").obj();
    j.kv("id", s.activeBeatId);
    j.kv("name", s.activeBeatName == null ? "" : s.activeBeatName);
    j.kv("title", s.activeBeatName == null ? "" : ModBeatText.title(s.activeBeatName));
    String st = s.beatStatus >= 0 && s.beatStatus < ModGame.BEAT_STATUS_NAMES.length ? ModGame.BEAT_STATUS_NAMES[s.beatStatus] : "unknown";
    j.kv("status", st);
    boolean gist = false;
    try {
      BeatStatusWME w = ModGame.beatStatusWME();
      gist = w != null && w.getGistPointReached();
    } catch (Throwable ignored) {
    }
    j.kv("gist", gist);
    j.end();
    j.key("affinity");
    if (s.affinity == Integer.MIN_VALUE) j.raw("null");
    else j.val(s.affinity);
    j.kv("tension", (double) s.tension);
  }

  private static void recentJson(ModLlmBridge.Json j) {
    ArrayList items = new ArrayList(); // Object[]{Long time, String who, Integer script or String text}
    long[][] tap = ModDialogTap.recent();
    for (int i = 0; i < tap.length; i++) {
      items.add(new Object[] { new Long(tap[i][0]), tap[i][1] == 0 ? "grace" : "trip", new Integer((int) tap[i][2]) });
    }
    for (Iterator it = PLAYER_LINES.iterator(); it.hasNext();) {
      Object[] p = (Object[]) it.next();
      items.add(new Object[] { p[0], "player", p[1] });
    }
    Object[] arr = items.toArray();
    Arrays.sort(arr, new java.util.Comparator() {
      public int compare(Object a, Object b) {
        long x = ((Long) ((Object[]) a)[0]).longValue(), y = ((Long) ((Object[]) b)[0]).longValue();
        return x < y ? -1 : (x == y ? 0 : 1);
      }
    });
    j.key("recent").arr();
    for (int i = Math.max(0, arr.length - 8); i < arr.length; i++) {
      Object[] o = (Object[]) arr[i];
      j.obj().kv("who", (String) o[1]);
      if (o[2] instanceof Integer) j.kv("script", ((Integer) o[2]).intValue());
      else j.kv("text", (String) o[2]);
      j.end();
    }
    j.endArr();
  }

  private static void dasJson(ModLlmBridge.Json j, String key, int[][] das) {
    j.key(key).arr();
    for (int i = 0; das != null && i < das.length; i++) {
      int[] d = das[i];
      j.obj().kv("type", d[0]).kv("char", d[1]).kv("p1", d[2]).kv("p2", d[3]).kv("p3", d[4]).end();
    }
    j.endArr();
  }

  private static String nluJson(Utterance u, int deadlineMs) {
    ModLlmBridge.Json j = new ModLlmBridge.Json().obj();
    j.kv("text", u.text);
    beatJson(j, u);
    j.key("contexts").arr();
    List ctx = activeContexts();
    for (int i = 0; i < ctx.size(); i++) j.str(String.valueOf(ctx.get(i)));
    j.endArr();
    recentJson(j);
    dasJson(j, "template_das", u.template);
    j.kv("deadline_ms", deadlineMs);
    return j.end().toString();
  }

  /** Copy of NLUMain.activeContexts (static, guarded by the NLUMain class monitor). */
  static List activeContexts() {
    try {
      Class c = ModGame.loadClass("TemplateCompiler.NLUMain");
      Field f = c == null ? null : ModGame.declaredField(c, "activeContexts");
      if (f == null) return new ArrayList();
      synchronized (c) {
        Object o = f.get(null);
        return o instanceof Set ? new ArrayList((Set) o) : new ArrayList();
      }
    } catch (Throwable t) {
      return new ArrayList();
    }
  }

  // =====================================================================================
  // floor control (H10)
  // =====================================================================================

  private static final ArrayList FLOOR = new ArrayList();
  private static volatile boolean floorHeld;

  public static boolean floorHeld() {
    return floorHeld;
  }

  private static void hold(Object who) {
    if (!FLOOR.contains(who)) FLOOR.add(who);
    if (!floorHeld) {
      floorHeld = true;
      lastFloorRefresh = System.currentTimeMillis();
      setFloor(true);
    }
  }

  private static void release(Object who) {
    FLOOR.remove(who);
    if (FLOOR.isEmpty() && floorHeld) {
      floorHeld = false;
      setFloor(false);
    }
  }

  private static void releaseAllFloor() {
    FLOOR.clear();
    if (floorHeld) {
      floorHeld = false;
      setFloor(false);
    }
  }

  private static void setFloor(boolean b) {
    try {
      List l = ModGame.wmes("PlayerMemory", "PlayerRecentlyTypedTextWME");
      if (l.size() == 0) return;
      PlayerRecentlyTypedTextWME w = (PlayerRecentlyTypedTextWME) l.get(0);
      w.setB(b);
      if (b) w.setTimestamp(System.currentTimeMillis());
    } catch (Throwable ignored) {
    }
  }

  // =====================================================================================
  // answers (seams 3 + 4)
  // =====================================================================================

  private static void startAnswer(final Utterance u) {
    ModLlmBridge b = bridge;
    if (b == null || !b.isReady()) {
      answerFallback(u, "helper not ready");
      return;
    }
    u.answerMode = u.test ? "generated" : answersMode();
    u.answerState = "asking";
    boolean generated = "generated".equals(u.answerMode);
    int dl = deadline("answer");
    ModLlmBridge.Json j = new ModLlmBridge.Json().obj();
    j.kv("mode", u.answerMode);
    j.kv("text", u.text);
    j.kv("gist", u.gist);
    String responder = u.test ? (u.testChar == ModGame.GRACE ? "grace" : "trip")
        : ("grace".equals(u.addressee) || "trip".equals(u.addressee) ? u.addressee : "either");
    j.kv("responder", responder);
    beatJson(j, u);
    recentJson(j);
    j.key("recentScripts").arr();
    long[][] tap = ModDialogTap.recent();
    for (int i = Math.max(0, tap.length - 10); i < tap.length; i++) j.val(tap[i][2]);
    j.endArr();
    if (directorNote.length() > 0) j.kv("note", directorNote);
    j.kv("deadline_ms", dl);
    j.end();
    u.watchdogAt = System.currentTimeMillis() + dl + 4000;
    u.answerKeepOpen = generated;
    countRequest();
    ModLlmBridge.Request r = b.request("ANSWER", j.toString(), dl, new ModLlmBridge.Handler() {
      public void message(final ModLlmBridge.Request req, final String type, final String args) {
        LOOP.post(new Runnable() {
          public void run() {
            onAnswerMessage(u, req, type, args);
          }
        });
      }
    }, generated);
    u.answerId = r.id;
    publish();
  }

  private static int tokInt(StringTokenizer st, int def) {
    if (!st.hasMoreTokens()) return def;
    try {
      return Integer.parseInt(st.nextToken());
    } catch (NumberFormatException e) {
      return def;
    }
  }

  private static String restOf(StringTokenizer st) {
    StringBuffer sb = new StringBuffer();
    while (st.hasMoreTokens()) {
      if (sb.length() > 0) sb.append(' ');
      sb.append(st.nextToken());
    }
    return sb.toString();
  }

  private static void onAnswerMessage(Utterance u, ModLlmBridge.Request r, String type, String args) {
    if (u.finalized) return;
    StringTokenizer st = new StringTokenizer(args, " ");
    if (type.equals("LINE")) {
      u.answerChar = tokInt(st, -1);
      u.answerScript = tokInt(st, -1);
      u.answerDur = tokInt(st, 2500);
      if (u.answerDur <= 0) u.answerDur = 2500;
      u.answerMood = tokInt(st, -1);
      u.answerStrength = tokInt(st, -1);
      u.answerText = restOf(st);
      u.answerMs = r.elapsedSoFar();
      playRecorded(u);
    } else if (type.equals("SAY")) {
      u.answerChar = tokInt(st, -1);
      u.answerMood = tokInt(st, -1);
      u.answerStrength = tokInt(st, -1);
      u.answerDur = tokInt(st, 2500);
      if (u.answerDur <= 0) u.answerDur = 2500;
      u.answerText = restOf(st);
      u.answerMs = r.elapsedSoFar();
      u.answerState = "synthesised";
      if (u.test) lastVoiceTest = ModGame.charName(u.answerChar) + ": \"" + u.answerText + "\"";
      publish();
    } else if (type.equals("MOUTH")) {
      u.frameMs = tokInt(st, 40);
      u.levels = ModAiRules.parseLevels(st.hasMoreTokens() ? st.nextToken() : "");
      readyToPlay(u, r);
    } else if (type.equals("PLAYING")) {
      long dur = tokInt(st, (int) u.answerDur);
      u.playing = true;
      u.answerState = "speaking";
      r.extendDeadline(dur + 5000);
      u.watchdogAt = System.currentTimeMillis() + dur + 8000;
      if (u.levels != null && u.levels.length > 0) startMouth(u.answerChar, u.levels, u.frameMs);
      ModSubtitles.line(u.answerChar, u.answerText, (int) dur + 700); // "subtitles only" has no other way to be understood
      eventLog(u);
      publish();
    } else if (type.equals("DONE")) {
      if (u.playSent || u.playing) endGenerated(u, u.playing ? "played" : "no audio");
    } else if (type.equals("END")) {
      String status = r.endStatus();
      if ("ok".equals(status)) {
        if ("generated".equals(u.answerMode)) {
          if (u.answerText.length() == 0) answerFallback(u, "no SAY");
          else if (!u.playSent) readyToPlay(u, r);
        } else if (u.answerScript < 0) {
          answerFallback(u, "no line");
        }
      } else if (!u.playing && !u.played) {
        answerFallback(u, status + (r.endReason().length() > 0 ? " " + r.endReason() : ""));
      } else if (u.playing) {
        endGenerated(u, "ended: " + status + " " + r.endReason());
      }
    }
  }

  /** Recorded answer: mood, the engine's own line (voice + lip sync), floor released after dur + 400 ms. */
  private static void playRecorded(final Utterance u) {
    if (u.played || u.finalized) return;
    if (!ModGame.validActor(u.answerChar) || u.answerScript < 0) {
      answerFallback(u, "bad LINE");
      return;
    }
    if (!ModSnapshot.latest().isLive()) {
      answerFallback(u, "scene not live");
      return;
    }
    if (facade.primact.ModPushDialog.speaking(u.answerChar)) { // never over a line of the game: it would wait for ever for its end
      if (u.waited++ < 40) {
        u.watchdogAt = System.currentTimeMillis() + 3000;
        LOOP.later(200, new Runnable() {
          public void run() {
            playRecorded(u);
          }
        });
      } else {
        answerFallback(u, "still speaking");
      }
      return;
    }
    u.played = true;
    u.answerState = "speaking";
    if (u.answerMood >= 0 && u.answerMood <= 5 && u.answerStrength >= 0 && u.answerStrength <= 3) {
      ModMood.setOnce(u.answerChar, u.answerMood, u.answerStrength, (float) Math.max(3, u.answerDur / 1000 + 2));
    }
    ModActions.sayLine(u.answerChar, u.answerScript);
    eventLog(u);
    countPlayed();
    u.watchdogAt = 0;
    LOOP.later(u.answerDur + 400, new Runnable() {
      public void run() {
        u.answerResult = "played (recorded line " + u.answerScript + ")";
        u.answerState = "";
        finish(u);
      }
    });
    publish();
  }

  /** Generated answer: synthesis done; set mood, face the player, wait for a speaking character, then PLAY. */
  private static void readyToPlay(final Utterance u, final ModLlmBridge.Request r) {
    if (u.playSent || u.finalized) return;
    if (u.answerText.length() == 0 || !ModGame.validActor(u.answerChar)) {
      answerFallback(u, "no SAY");
      return;
    }
    if (u.test && !ModSnapshot.latest().isLive()) {
      ModLlmBridge b = bridge;
      if (b != null) b.cancel(u.answerId);
      u.answerResult = "text only (scene not live)";
      u.answerState = "";
      lastVoiceTest = ModGame.charName(u.answerChar) + ": \"" + u.answerText + "\" (text only: the scene is not live)";
      finish(u);
      return;
    }
    if (!ModSnapshot.latest().isLive()) {
      ModLlmBridge b = bridge;
      if (b != null) b.cancel(u.answerId);
      answerFallback(u, "scene not live");
      return;
    }
    u.playSent = true;
    u.answerState = "starting";
    hold(u);
    if (u.answerMood >= 0 && u.answerMood <= 5 && u.answerStrength >= 0 && u.answerStrength <= 3) {
      ModMood.setOnce(u.answerChar, u.answerMood, u.answerStrength, (float) Math.max(3, u.answerDur / 1000 + 2));
    }
    ModWorld.face(u.answerChar, ModGame.PLAYER);
    long wait = Math.min(3000, Math.max(0, ModDialogTap.speakingUntil() - System.currentTimeMillis()));
    r.extendDeadline(8000 + u.answerDur + 4000);
    u.watchdogAt = System.currentTimeMillis() + wait + 8000 + u.answerDur + 6000;
    LOOP.later(wait, new Runnable() {
      public void run() {
        if (u.finalized) return;
        ModLlmBridge b = bridge;
        if (b == null || !b.send("PLAY " + u.answerId + " {}")) answerFallback(u, "helper gone before PLAY");
      }
    });
    publish();
  }

  private static void endGenerated(Utterance u, String result) {
    if (u.finalized) return;
    stopMouth();
    if (u.playing) {
      u.played = true;
      countPlayed();
    }
    u.answerResult = result;
    u.answerState = "";
    ModLlmBridge b = bridge;
    if (b != null) b.finish(u.answerId);
    final Utterance uu = u;
    LOOP.later(300, new Runnable() {
      public void run() {
        finish(uu);
      }
    });
    publish();
  }

  /** The answer failed before anything played: the game's normal reaction (template DAs) instead. */
  private static void answerFallback(Utterance u, String why) {
    if (u.finalized) return;
    recordFallback();
    u.answerResult = "fallback: " + why;
    u.answerState = "";
    if (u.test) {
      lastVoiceTest = "Voice test failed: " + why;
    } else {
      commitTemplate(u);
      u.used = "template";
      u.fallback = "answer " + why;
    }
    ModLlmBridge b = bridge;
    if (b != null && u.answerId != 0) b.finish(u.answerId);
    finish(u);
  }

  private static void eventLog(final Utterance u) {
    final String line = ModGame.charName(u.answerChar).toUpperCase() + " (AI): " + u.answerText;
    ModLog.info("ai", line);
    ModEngine.submitQuiet("AI event log", new ModTask() {
      public String run() {
        if (ModGame.isLive()) ModNative.eventLog(line);
        return null;
      }
    });
  }

  // ---- voice test

  private static volatile String lastVoiceTest = "";

  /** Result line of the last voice test (text, or why it failed). */
  public static String lastVoiceTest() {
    return lastVoiceTest;
  }

  /** "Test Grace voice" / "Test Trip voice" (EDT-safe): a generated ANSWER; played only in a live scene. */
  public static void testVoice(final int ch) {
    lastVoiceTest = "Asking " + ModGame.charName(ch) + "...";
    LOOP.post(new Runnable() {
      public void run() {
        if (!enabled || !helperReady()) {
          lastVoiceTest = "The AI helper is not running (" + helperState + ")";
          return;
        }
        Utterance u = newUtterance(System.currentTimeMillis(), VOICE_TEST_TEXT, "voice-test", true);
        u.testChar = ch;
        u.resolved = true;
        u.used = "voice test";
        u.templateKnown = false;
        startAnswer(u);
      }
    });
  }

  // =====================================================================================
  // mouth (ModEngine worker)
  // =====================================================================================

  private static final Object MOUTH = new Object();
  private static int mouthChar = -1;
  private static long mouthT0;
  private static int mouthStep;
  private static int[] mouthLevels;
  private static int[] mouthShapes;
  private static int mouthLast = -1;
  private static volatile long mouthWrites;

  /** Plays MOUTH levels from now on: one periodic worker job, writes only on change (<= 15 Hz). */
  static void startMouth(final int ch, int[] levels, int frameMs) {
    int[] dec = ModAiRules.decimate(levels, frameMs, MOUTH_STEP_MS);
    int[] lv = new int[dec.length - 1];
    System.arraycopy(dec, 1, lv, 0, lv.length);
    synchronized (MOUTH) {
      mouthChar = ch;
      mouthT0 = System.currentTimeMillis();
      mouthStep = dec[0];
      mouthLevels = lv;
      mouthShapes = ModAiRules.mouthShapes(mouthShapesSpec());
      mouthLast = -1;
    }
    ModEngine.addPeriodic("ai-mouth", 33, new ModTask() {
      public String run() {
        mouthTick();
        return null;
      }
    });
  }

  private static void mouthTick() {
    int ch, shape;
    boolean last;
    synchronized (MOUTH) {
      if (mouthLevels == null) {
        ModEngine.removePeriodic("ai-mouth");
        return;
      }
      int idx = (int) ((System.currentTimeMillis() - mouthT0) / Math.max(1, mouthStep));
      last = idx >= mouthLevels.length;
      shape = last ? 0 : mouthShapes[Math.min(9, mouthLevels[idx])];
      if (shape == mouthLast && !last) return;
      mouthLast = shape;
      ch = mouthChar;
      if (last) mouthLevels = null;
    }
    if (last) ModEngine.removePeriodic("ai-mouth");
    if (!ModGame.validActor(ch) || !ModGame.isLive()) return;
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.setMouthShape(ch, shape);
    mouthWrites++;
  }

  /** Stops the mouth job and closes the mouth (worker). */
  static void stopMouth() {
    final int ch;
    synchronized (MOUTH) {
      ch = mouthChar;
      mouthLevels = null;
      mouthChar = -1;
    }
    ModEngine.submitQuiet("AI mouth reset", new ModTask() {
      public String run() {
        ModEngine.removePeriodic("ai-mouth");
        if (ModGame.validActor(ch) && ModGame.isLive()) {
          ModEngine.beforeNativeWrite();
          NativeAnimationInterface.setMouthShape(ch, 0);
        }
        return null;
      }
    });
  }

  // =====================================================================================
  // dry run (UI test box, ModDebug "ai TEXT")
  // =====================================================================================

  private static volatile boolean dryActive;
  private static volatile String dryText;
  private static volatile DryRunListener dryListener;
  private static volatile boolean dryClaimed;

  /**
   * Runs the game's template NLU on text without committing anything (the gate captures and discards the DAs), and,
   * when the AI is on and the helper is ready, asks the model too. EDT-safe; the listener runs on the AI thread.
   * Returns null if started, else a refusal text.
   */
  public static String dryRun(final String text, final DryRunListener l) {
    String err = ModNlu.validate(text);
    if (err != null) return err;
    final String t = text.trim();
    ModTask task = new ModTask() {
      public String run() {
        runDry(t, l);
        return null;
      }
    };
    if (ModEngine.isWorkerThread()) {
      runDry(t, l);
      return null;
    }
    if (ModEngine.submitQuiet("AI dry run", task) < 0) return "Mod engine not running";
    return null;
  }

  /** Worker. */
  private static void runDry(final String t, DryRunListener l) {
    String note = null;
    if (ModNluMain.NLU != null && !ModDaGate.isInstalled()) ModDaGate.install(ModNluMain.NLU);
    if (ModNluMain.NLU != null && ModDaGate.isInstalled() && ModGame.computePhase() != ModGame.PHASE_LOADING) {
      dryText = t;
      dryListener = l;
      dryClaimed = false;
      dryActive = true;
      try {
        note = ModNlu.runTemplateDryRun(t);
      } catch (Throwable e) {
        note = "Template NLU failed: " + e;
      } finally {
        dryActive = false;
        dryListener = null;
      }
      if (dryClaimed) return;
    } else {
      note = ModNluMain.NLU == null ? "The game's NLU is not running (offline): only the model was asked."
          : (!ModDaGate.isInstalled() ? "DA gate " + ModDaGate.state() : "Scene still loading");
    }
    final String n = note;
    final DryRunListener ll = l;
    LOOP.post(new Runnable() {
      public void run() {
        Utterance u = newUtterance(System.currentTimeMillis(), t, "dry-run", true);
        u.listener = ll;
        u.templateKnown = false;
        if (!enabled || !helperReady()) {
          finishDry(u, (n == null ? "" : n + " ") + (!enabled ? "AI is off: nothing was sent." : "AI helper " + helperState + "."));
          return;
        }
        u.nluReason = n == null ? "" : n;
        sendNlu(u);
      }
    });
  }

  // =====================================================================================
  // director (seam 5)
  // =====================================================================================

  private static int dirLastBeat = -1;
  private static final ArrayList DIR_HISTORY = new ArrayList(); // Object[]{Integer id, String name}
  private static int dirReqId;
  private static volatile String directorNote = "";
  private static volatile String[] dirNotes = new String[0];
  private static volatile String[][] dirWeights = new String[0][];
  private static volatile boolean weightsActive;
  private static volatile String directorState = "off";
  // worker only
  private static final IdentityHashMap ORIG_WEIGHTS = new IdentityHashMap();
  private static HashMap dirBeats = new HashMap(); // Integer id -> ArrayList of Beat
  private static Field fStaticWeight;

  /** Director notes, newest first ("time  beat: note"). */
  public static String[] directorNotes() {
    return dirNotes;
  }

  /** Current weight changes: {id, name, original, factor, now}. */
  public static String[][] directorWeights() {
    return dirWeights;
  }

  public static String directorState() {
    return directorState;
  }

  private static void directorTick() {
    ModSnapshot s = ModSnapshot.latest();
    if (s.dmReady && s.activeBeatId >= 0 && s.activeBeatId != dirLastBeat) {
      dirLastBeat = s.activeBeatId;
      DIR_HISTORY.add(new Object[] { new Integer(s.activeBeatId), s.activeBeatName == null ? "" : s.activeBeatName });
      if (weightsActive) restoreWeights("next beat");
      if (dirReqId != 0 && bridge != null) bridge.cancel(dirReqId);
      dirReqId = 0;
      if (enabled && director && helperReady() && s.isLive()) requestWeights(s.activeBeatId);
    }
    if (!enabled || !director) {
      directorState = director ? "AI off" : "off";
      if (weightsActive) restoreWeights("director off");
    } else if (!helperReady()) {
      directorState = "waiting for the helper";
    } else if (dirReqId == 0 && directorState.startsWith("waiting")) {
      directorState = "waiting for the next beat";
    }
  }

  private static void requestWeights(final int beatId) {
    directorState = "collecting beats";
    ModEngine.query("AI director", new ModEngine.Query() {
      public Object query() throws Throwable {
        return collectCandidates(beatId);
      }
    }, new ModEngine.Callback() {
      public void done(final Object value, Throwable error) {
        LOOP.post(new Runnable() {
          public void run() {
            if (value instanceof List) sendBeat(beatId, (List) value);
            else directorState = "no candidates";
          }
        });
      }
    });
  }

  /** Worker: unused beats except crisis/endings (31..40) and the active one, grouped by id. */
  private static List collectCandidates(int activeId) {
    HashMap byId = new HashMap();
    ArrayList out = new ArrayList(); // Object[]{Integer id, String name}
    List beats = ModStory.unusedBeats();
    for (int i = 0; i < beats.size(); i++) {
      Beat b = (Beat) beats.get(i);
      int id = b.getBeatID();
      if (id == activeId || (id >= 31 && id <= 40)) continue;
      Integer key = new Integer(id);
      ArrayList l = (ArrayList) byId.get(key);
      if (l == null) {
        l = new ArrayList();
        byId.put(key, l);
        String n = null;
        try {
          n = b.getBeatName();
        } catch (Throwable ignored) {
        }
        out.add(new Object[] { key, n == null ? ModGame.beatIdName(id) : n });
      }
      l.add(b);
    }
    dirBeats = byId;
    return out;
  }

  private static void sendBeat(final int beatId, List cands) {
    ModLlmBridge b = bridge;
    if (b == null || !b.isReady() || !director || !enabled) return;
    if (cands.size() == 0) {
      directorState = "no candidate beats";
      return;
    }
    ModSnapshot s = ModSnapshot.latest();
    int dl = deadline("director");
    ModLlmBridge.Json j = new ModLlmBridge.Json().obj();
    j.key("history").arr();
    for (int i = 0; i < DIR_HISTORY.size(); i++) {
      Object[] h = (Object[]) DIR_HISTORY.get(i);
      j.obj().kv("id", ((Integer) h[0]).intValue()).kv("name", (String) h[1]).kv("title", ModBeatText.title((String) h[1])).end();
    }
    j.endArr();
    j.key("candidates").arr();
    final HashMap names = new HashMap();
    for (int i = 0; i < cands.size(); i++) {
      Object[] c = (Object[]) cands.get(i);
      String n = (String) c[1];
      names.put(c[0], n);
      j.obj().kv("id", ((Integer) c[0]).intValue()).kv("name", n).kv("title", ModBeatText.title(n))
          .kv("about", ModBeatText.describe(n)).end();
    }
    j.endArr();
    j.key("affinity");
    if (s.affinity == Integer.MIN_VALUE) j.raw("null");
    else j.val(s.affinity);
    j.kv("tension", (double) s.tension);
    j.key("playerLines").arr();
    for (Iterator it = PLAYER_LINES.iterator(); it.hasNext();) j.str((String) ((Object[]) it.next())[1]);
    j.endArr();
    j.kv("deadline_ms", dl);
    j.end();
    final ArrayList weights = new ArrayList(); // Object[]{Integer id, Float w}
    final String[] note = new String[1];
    countRequest();
    directorState = "asking the model";
    ModLlmBridge.Request r = b.request("BEAT", j.toString(), dl, new ModLlmBridge.Handler() {
      public void message(final ModLlmBridge.Request req, final String type, final String args) {
        LOOP.post(new Runnable() {
          public void run() {
            if (req.id != dirReqId) return;
            if (type.equals("WEIGHT")) {
              StringTokenizer st = new StringTokenizer(args, " ");
              try {
                Integer id = new Integer(Integer.parseInt(st.nextToken()));
                float w = Float.parseFloat(st.nextToken());
                if (names.containsKey(id) && !Float.isNaN(w)) {
                  weights.add(new Object[] { id, new Float(Math.max(0.1f, Math.min(5f, w))) });
                }
              } catch (Throwable ignored) {
              }
            } else if (type.equals("NOTE")) {
              note[0] = args;
            } else if (type.equals("END")) {
              dirReqId = 0;
              if (note[0] != null) addNote(beatId, note[0]);
              if ("ok".equals(req.endStatus())) {
                recordNlu(true, -1);
                directorState = weights.size() + " weight(s) for the next choice";
                applyWeights(beatId, weights, names);
              } else {
                recordFallback();
                directorState = "fallback: " + req.endReason();
              }
            }
          }
        });
      }
    }, false);
    dirReqId = r.id;
  }

  private static void addNote(int beatId, String note) {
    directorNote = note;
    String line = new SimpleDateFormat("HH:mm:ss").format(new Date()) + "  " + ModBeatText.title(ModGame.beatIdName(beatId))
        + ": " + note;
    String[] old = dirNotes;
    String[] n = new String[Math.min(6, old.length + 1)];
    n[0] = line;
    System.arraycopy(old, 0, n, 1, n.length - 1);
    dirNotes = n;
    ModLog.info("ai", "Director: " + note);
  }

  private static Field staticWeight() {
    if (fStaticWeight == null) fStaticWeight = ModGame.declaredField(ModGame.loadClass("dramaman.runtime.Beat"), "staticWeight");
    return fStaticWeight;
  }

  private static void applyWeights(final int beatId, final List weights, final HashMap names) {
    if (weights.size() == 0) return;
    ModEngine.submitQuiet("AI director weights", new ModTask() {
      public String run() throws Throwable {
        DramaManager d = ModGame.dm();
        Field f = staticWeight();
        if (d == null || f == null) return null;
        Beat active = ModGame.activeBeat();
        if (active == null || active.getBeatID() != beatId) return null; // stale: the beat changed meanwhile
        ArrayList rowsOut = new ArrayList();
        synchronized (d) {
          for (int i = 0; i < weights.size(); i++) {
            Object[] w = (Object[]) weights.get(i);
            ArrayList bs = (ArrayList) dirBeats.get(w[0]);
            if (bs == null) continue;
            float factor = ((Float) w[1]).floatValue();
            float orig = 0, now = 0;
            for (int k = 0; k < bs.size(); k++) {
              Beat b = (Beat) bs.get(k);
              if (!ORIG_WEIGHTS.containsKey(b)) ORIG_WEIGHTS.put(b, new Float(f.getFloat(b)));
              orig = ((Float) ORIG_WEIGHTS.get(b)).floatValue();
              now = orig * factor;
              f.setFloat(b, now);
            }
            rowsOut.add(new String[] { String.valueOf(w[0]), String.valueOf(names.get(w[0])), ModGame.fmt(orig),
              "x" + ModGame.fmt(factor), ModGame.fmt(now) });
          }
        }
        weightsActive = ORIG_WEIGHTS.size() > 0;
        dirWeights = (String[][]) rowsOut.toArray(new String[rowsOut.size()][]);
        ModLog.info("ai", "Director biased " + rowsOut.size() + " beat weight(s) for the next beat choice");
        return null;
      }
    });
  }

  /** Restores every changed Beat.staticWeight (worker). */
  private static void restoreWeights(final String why) {
    if (!weightsActive) return;
    weightsActive = false;
    ModEngine.submitQuiet("AI director restore", new ModTask() {
      public String run() throws Throwable {
        DramaManager d = ModGame.dm();
        Field f = staticWeight();
        if (f == null) return null;
        int n = 0;
        Object lock = d == null ? (Object) ORIG_WEIGHTS : (Object) d;
        synchronized (lock) {
          Iterator it = ORIG_WEIGHTS.keySet().iterator();
          while (it.hasNext()) {
            Object b = it.next();
            f.setFloat(b, ((Float) ORIG_WEIGHTS.get(b)).floatValue());
            n++;
          }
        }
        ORIG_WEIGHTS.clear();
        dirWeights = new String[0][];
        if (n > 0) ModLog.info("ai", "Director restored " + n + " beat weight(s) (" + why + ")");
        return null;
      }
    });
  }

  // =====================================================================================
  // statistics
  // =====================================================================================

  private static final Object STATS = new Object();
  private static long nRequests, nFallbacks, nPlayed, nUtterances;
  private static final long[] LAT = new long[200];
  private static int latN, latIdx;

  private static void countUtterance() {
    synchronized (STATS) {
      nUtterances++;
    }
  }

  private static void countRequest() {
    synchronized (STATS) {
      nRequests++;
    }
  }

  private static void recordNlu(boolean ok, long ms) {
    synchronized (STATS) {
      if (!ok) nFallbacks++;
      if (ok && ms >= 0) {
        LAT[latIdx] = ms;
        latIdx = (latIdx + 1) % LAT.length;
        if (latN < LAT.length) latN++;
      }
    }
  }

  private static void recordFallback() {
    synchronized (STATS) {
      nFallbacks++;
    }
  }

  private static void countPlayed() {
    synchronized (STATS) {
      nPlayed++;
    }
  }

  /** {utterances, requests, fallbacks, answers played, p50 ms, p95 ms} (-1 = no data). */
  public static long[] stats() {
    synchronized (STATS) {
      return new long[] { nUtterances, nRequests, nFallbacks, nPlayed, ModAiRules.percentile(LAT, latN, 50),
        ModAiRules.percentile(LAT, latN, 95) };
    }
  }

  public static long mouthWrites() {
    return mouthWrites;
  }

  public static String lastControl() {
    return lastControl;
  }

  // =====================================================================================
  // jsonl log (logs/facade-ai-<time>.jsonl in the mod root)
  // =====================================================================================

  private static OutputStream jsonl;
  private static File jsonlFile;
  private static boolean jsonlFailed;

  /** The current AI log file (null before the first record). */
  public static File logFile() {
    return jsonlFile;
  }

  private static void writeJsonl(Utterance u) {
    if (jsonlFailed) return;
    try {
      if (jsonl == null) {
        String sep = File.separator;
        File dir = new File(System.getProperty("user.dir"), ".." + sep + ".." + sep + ".." + sep + "logs").getCanonicalFile();
        if (!dir.isDirectory() && !dir.mkdirs()) {
          jsonlFailed = true;
          return;
        }
        prune(dir);
        jsonlFile = new File(dir, "facade-ai-" + new SimpleDateFormat("yyyyMMdd-HHmmss").format(new Date()) + ".jsonl");
        jsonl = new FileOutputStream(jsonlFile, true);
      }
      ModLlmBridge.Json j = new ModLlmBridge.Json().obj();
      j.kv("time", new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS").format(new Date(u.arrived)));
      j.kv("seq", u.seq);
      j.kv("mode", u.mode);
      j.kv("text", u.text);
      j.kv("injected", u.injected);
      j.key("beat").obj().kv("id", u.beatId).kv("name", u.beatName).end();
      dasJsonNamed(j, "template", u.template);
      if (u.nluId != 0 || u.nluStatus.length() > 0) dasJsonNamed(j, "model", u.model());
      else j.key("model").raw("null");
      if (u.nlux) {
        j.key("nlux").obj().kv("offscript", u.offscript).kv("conf", u.conf).kv("addressee", u.addressee).kv("gist", u.gist).end();
      }
      j.kv("chosen", u.used);
      j.kv("fallback", u.fallback);
      j.kv("nluStatus", u.nluStatus + (u.nluReason.length() > 0 ? " " + u.nluReason : ""));
      j.kv("latencyMs", u.nluMs);
      j.kv("modelName", u.modelName);
      if (u.preview != null) j.kv("assistWould", describe(u.preview));
      if (u.answerMode.length() > 0) {
        j.key("answer").obj().kv("mode", u.answerMode).kv("char", u.answerChar).kv("text", u.answerText)
            .kv("script", u.answerScript).kv("played", u.played).kv("result", u.answerResult).kv("ms", u.answerMs).end();
      }
      j.end();
      jsonl.write((j.toString() + "\n").getBytes("UTF-8"));
      jsonl.flush();
    } catch (Throwable t) {
      jsonlFailed = true;
      ModLog.warn("ai", "AI log disabled: " + t);
    }
  }

  private static void dasJsonNamed(ModLlmBridge.Json j, String key, int[][] das) {
    j.key(key).arr();
    for (int i = 0; das != null && i < das.length; i++) {
      int[] d = das[i];
      j.obj().kv("type", d[0]).kv("char", d[1]).kv("p1", d[2]).kv("p2", d[3]).kv("p3", d[4]).kv("name", ModAiRules.daName(d)).end();
    }
    j.endArr();
  }

  private static void prune(File dir) {
    try {
      String[] names = dir.list();
      if (names == null) return;
      ArrayList l = new ArrayList();
      for (int i = 0; i < names.length; i++) {
        if (names[i].startsWith("facade-ai-") && names[i].endsWith(".jsonl")) l.add(names[i]);
      }
      if (l.size() < 10) return;
      String[] s = (String[]) l.toArray(new String[l.size()]);
      Arrays.sort(s);
      for (int i = 0; i <= s.length - 10; i++) new File(dir, s[i]).delete();
    } catch (Throwable ignored) {
    }
  }

  // =====================================================================================
  // offline demo data (UI smoke test only)
  // =====================================================================================

  /** Fills the tables with plausible data so the AI page can be rendered without the game (tests). */
  static void installDemo() {
    final Object done = new Object();
    final boolean[] flag = new boolean[1];
    LOOP.post(new Runnable() {
      public void run() {
        long now = System.currentTimeMillis();
        String[][] lines = {
          { "you two should see a therapist", "assist" },
          { "do you guys have kids?", "assist" },
          { "I love the paintings", "shadow" },
          { "where did you go in italy", "assist" }
        };
        int[][][] tpl = {
          { { 25, -1, 113, -1, -1 } }, { { 43, -1, -1, -1, -1 } }, { { 11, -1, -1, -1, -1 }, { 10, -1, 88, -1, -1 } },
          { { 10, -1, 91, 145, -1 } } };
        int[][][] mdl = {
          { { 25, -1, 113, -1, -1 } }, { { 43, -1, -1, -1, -1 } }, { { 11, -1, -1, -1, -1 }, { 10, -1, 88, -1, -1 } },
          { { 10, 1, 91, 145, -1 } } };
        for (int i = 0; i < lines.length; i++) {
          Utterance u = newUtterance(now - (lines.length - i) * 41000L, lines[i][0], lines[i][1], false);
          u.template = tpl[i];
          for (int k = 0; k < mdl[i].length; k++) u.modelDas.add(mdl[i][k]);
          u.nluStatus = "ok";
          u.nluMs = 640 + i * 170;
          u.modelName = MODELS[0];
          u.nlux = true;
          u.offscript = i == 1;
          u.resolved = true;
          u.used = i == 1 ? "answer" : ("shadow".equals(u.mode) ? "template" : "model");
          u.fallback = "shadow".equals(u.mode) ? "shadow" : "";
          if (i == 1) {
            u.answerMode = "generated";
            u.answerChar = ModGame.GRACE;
            u.answerText = "Kids? Oh... we've talked about it. Trip, you want another drink?";
            u.answerResult = "played";
            u.played = true;
          }
          u.finalized = true;
        }
        dirNotes = new String[] { new SimpleDateFormat("HH:mm:ss").format(new Date(now - 30000))
            + "  The decorating argument: The player keeps siding with Grace; let the marriage cracks show sooner." };
        dirWeights = new String[][] { { "21", "RockyMarriage_GPA_T2", "1", "x2.5", "2.5" }, { "19", "Facade_GPA_T2", "1", "x0.6", "0.6" } };
        directorState = "2 weight(s) for the next choice";
        synchronized (STATS) {
          nUtterances = 4;
          nRequests = 6;
          nFallbacks = 1;
          nPlayed = 1;
          long[] l = { 640, 810, 980, 1150, 702, 1390 };
          for (int i = 0; i < l.length; i++) recordLatency(l[i]);
        }
        publish();
        synchronized (done) {
          flag[0] = true;
          done.notifyAll();
        }
      }
    });
    synchronized (done) {
      long until = System.currentTimeMillis() + 3000;
      while (!flag[0] && System.currentTimeMillis() < until) {
        try {
          done.wait(100);
        } catch (InterruptedException e) {
          return;
        }
      }
    }
  }

  /** A plausible dry-run result for the offline UI smoke test. */
  static DryRunResult demoDryResult() {
    Utterance u = new Utterance(0, System.currentTimeMillis(), "do you guys have kids?", "dry-run", true);
    u.template = new int[][] { { 43, -1, -1, -1, -1 } };
    u.modelDas.add(new int[] { 43, -1, -1, -1, -1 });
    u.nlux = true;
    u.offscript = true;
    u.conf = "0.86";
    u.addressee = "none";
    u.gist = "asks whether Grace and Trip have children";
    u.nluStatus = "ok";
    u.nluMs = 812;
    u.modelName = MODELS[0];
    u.preview = ModAiRules.arbitrate(u.template, u.model(), true, "", true, true);
    return new DryRunResult(u, "");
  }

  private static void recordLatency(long ms) {
    LAT[latIdx] = ms;
    latIdx = (latIdx + 1) % LAT.length;
    if (latN < LAT.length) latN++;
  }
}
