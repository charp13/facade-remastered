package facade;

import java.awt.Robot;
import java.awt.Toolkit;
import java.awt.datatransfer.StringSelection;
import java.awt.event.KeyEvent;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;

import TemplateCompiler.NLUMain;

/**
 * Player text injection (native_api section 5). Primary path: the line is handed to the game where it asks for typed text
 * (ModTextHook), so no clipboard or focus is needed and the game's own code does the rest.
 * Fallback: the old clipboard + Robot Ctrl+V paste into the focused game window.
 *
 * "q" / "qabl" (which make the game call Runtime.exit) and ":" debug codes are always refused.
 * Injected text is not shown in the game's text box and is not written to the stageplay by the engine.
 */
public final class ModNlu {

  /** Old UI quick phrases. */
  public static final String[] QUICK_PHRASES = {
    "Hello!", "How are you two?", "What's wrong?", "I'm sorry",
    "Tell me the truth", "Let's get a drink", "You two seem tense", "Goodbye"
  };

  /** Canonical phrases that map to well-known discourse acts (game_internals 3.9). */
  public static final String[][] DISCOURSE_PHRASES = {
    { "I love you Grace", "flirt with Grace" },
    { "Trip, you're a liar", "criticise / oppose Trip" },
    { "Grace is right", "ally with Grace (affinity -> Grace)" },
    { "Trip is right", "ally with Trip (affinity -> Trip)" },
    { "I agree", "agree" },
    { "No", "disagree / no" },
    { "Yes", "agree / yes" },
    { "You should get divorced", "provocative: divorce" },
    { "Could I have some white wine?", "drink request" },
    { "Your apartment is beautiful", "praise decorating" },
    { "Tell me about your marriage", "ask about marriage" },
    { "Goodbye", "leave" }
  };

  public static final int MAX_LENGTH = 200;

  private static final Object ROBOT_LOCK = new Object();
  private static Robot robot;
  private static volatile boolean pasteInFlight;

  private ModNlu() {}

  /** True when direct injection is available (the replacement NLU thread built its NLUMain). */
  public static boolean isReady() {
    return ModNluMain.NLU != null;
  }

  /** "direct" when injection works, "clipboard" when only the paste fallback is available. */
  public static String mode() {
    if (ModNluMain.NLU != null) return "direct";
    if (ModNluMain.IN_USE) return "starting";
    return "clipboard";
  }

  /** null if acceptable, else the refusal reason. */
  public static String validate(String text) {
    if (text == null) return "No text";
    String t = text.trim();
    if (t.length() == 0) return "Text is empty";
    if (t.length() > MAX_LENGTH) return "Text is longer than " + MAX_LENGTH + " characters";
    if (t.equalsIgnoreCase("q") || t.equalsIgnoreCase("qabl")) return "Refused: '" + t + "' makes the game exit";
    if (t.startsWith(":")) return "Refused: ':' debug codes are handled by ModActions/ModMood hooks";
    for (int i = 0; i < t.length(); i++) {
      char c = t.charAt(i);
      if (c < 32 || c > 126) return "Only printable ASCII text is supported";
    }
    return null;
  }

  /**
   * Says one line as if the player had typed it and pressed Enter: it waits in line, and ModTextHook gives it to the game the
   * next time the game asks for typed text (every 300 ms). Everything after that is done by the game itself. EDT-safe.
   * logToEventLog: also write "PLAYER: text" to the event log; default from setting nlu.logInjectedToEventLog.
   */
  public static String inject(final String text) {
    return inject(text, ModSettings.getBool(ModSettings.NLU_LOG_INJECTED, false));
  }

  public static String inject(final String text, final boolean logToEventLog) {
    String err = validate(text);
    if (err != null) return err;
    final String t = text.trim();
    if (!ModEngine.isWorkerThread()) {
      if (!isReady()) return "Direct injection unavailable (" + mode() + "); use pasteViaClipboard";
      return ModEngine.enqueue("Say \"" + t + "\"", new ModTask() {
        public String run() {
          return inject(t, logToEventLog);
        }
      });
    }
    if (ModNluMain.NLU == null || ModTextHook.calls() == 0) return "NLU not ready";
    if (ModGame.computePhase() == ModGame.PHASE_LOADING) return "Scene not live yet; the drama manager is still loading";
    if (ModScene.tonight() && !ModScene.playing()) return "Not said: nobody listens (tonight's evening: " + ModScene.stateText() + ")";
    synchronized (WAITING) {
      if (WAITING.size() >= 8) return "Too many lines are waiting";
      WAITING.add(t);
    }
    if (logToEventLog) {
      try {
        ModNative.eventLog("PLAYER: " + t);
      } catch (Throwable ignored) {
      }
    }
    return "Player says \"" + t + "\"";
  }

  private static final List WAITING = new ArrayList();

  /** ModTextHook (NLU thread): the next line that waits to be said, or null. */
  static String next() {
    synchronized (WAITING) {
      return WAITING.size() == 0 ? null : (String) WAITING.remove(0);
    }
  }

  /**
   * Worker only (ModAi dry run): runs the template NLU on text under the NLU monitor WITHOUT the side effects of a real
   * utterance (no PLAYER console lines, no NLPProcessingStarted, no typing-flag change, no TimeOut sweep). ModDaGate
   * must be in dry-run mode so the DAs are captured and discarded. Returns null or an error text.
   * Note: Jess rules may still update the anaphora referents (who "he"/"she" refers to) like any typed line would.
   */
  static String runTemplateDryRun(String t) throws Exception {
    NLUMain n = ModNluMain.NLU;
    if (n == null) return "NLU not ready";
    Class c = ModGame.loadClass("TemplateCompiler.NLUMain"); // not n.getClass(): the live object is a ModNluMain
    Field fE = ModGame.declaredField(c, "nluEngine");
    Field fC = ModGame.declaredField(c, "activeContexts");
    if (fE == null || fC == null) return "NLUMain internals not accessible";
    synchronized (n) {
      jess.Rete r = (jess.Rete) fE.get(n);
      List ctx;
      synchronized (c) {
        ctx = new ArrayList((Set) fC.get(null));
      }
      try {
        r.reset();
        TemplateCompiler.Preprocessor.Process(t, r);
        for (int i = 0; i < ctx.size(); i++) r.executeCommand("(assert (activeContext " + ctx.get(i) + "))");
        r.run();
        r.halt();
      } catch (jess.JessException e) {
        return "NLU error: " + e;
      }
    }
    return null;
  }

  private static void reportJess(jess.JessException e) {
    try {
      Class h = ModGame.loadClass("TemplateCompiler.JessExceptionHelper");
      Method m = h.getDeclaredMethod("processJessException", new Class[] { ModGame.loadClass("jess.JessException") });
      m.setAccessible(true);
      m.invoke(null, new Object[] { e });
    } catch (Throwable t) {
      System.out.println("ModNlu: " + e);
    }
  }

  /**
   * Fallback: copies text to the clipboard and, after delayMs (200..10000), presses Ctrl+V (+ Enter) with
   * java.awt.Robot into whatever window has focus (the user must click the game window). Not a game call:
   * runs on its own short-lived thread. EDT-safe.
   */
  public static String pasteViaClipboard(final String text, final int delayMs, final boolean pressEnter) {
    String err = validate(text);
    if (err != null) return err;
    if (delayMs < 200 || delayMs > 10000) return "Delay must be 200..10000 ms";
    if (pasteInFlight) return "A paste is already armed; focus the game window";
    final String t = text.trim();
    try {
      Toolkit.getDefaultToolkit().getSystemClipboard().setContents(new StringSelection(t), null);
    } catch (Throwable e) {
      return "Clipboard unavailable: " + e;
    }
    pasteInFlight = true;
    Thread th = new Thread("FacadeMod-paste") {
      public void run() {
        try {
          Thread.sleep(delayMs);
          synchronized (ROBOT_LOCK) {
            if (robot == null) robot = new Robot();
          }
          robot.keyPress(KeyEvent.VK_CONTROL);
          robot.keyPress(KeyEvent.VK_V);
          robot.keyRelease(KeyEvent.VK_V);
          robot.keyRelease(KeyEvent.VK_CONTROL);
          if (pressEnter) {
            robot.keyPress(KeyEvent.VK_ENTER);
            robot.keyRelease(KeyEvent.VK_ENTER);
          }
          ModLog.info("nlu", "Pasted \"" + t + "\" into the focused window");
        } catch (Throwable e) {
          ModLog.error("nlu", "Paste failed: " + e);
        } finally {
          pasteInFlight = false;
        }
      }
    };
    th.setDaemon(true);
    th.start();
    return "Paste armed (" + delayMs + " ms): click the Facade window now";
  }

  /**
   * Direct injection when available, else the clipboard fallback (1 s delay, Enter). For the fallback the overlay
   * is hidden first and the game window gets the focus (ModUi.releaseFocusToGame), because the Robot paste goes
   * to whatever window is focused. Any thread.
   */
  public static String say(String text) {
    if (isReady()) return inject(text);
    String err = validate(text);
    if (err != null) return err;
    if (pasteInFlight) return "A paste is already armed; focus the game window";
    try {
      ModUi.releaseFocusToGame();
    } catch (Throwable t) {
      // no UI (tests / UI failed to load): the paste still goes to the focused window
    }
    return pasteViaClipboard(text, 1000, true);
  }
}
