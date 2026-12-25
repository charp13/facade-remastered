package facade;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.ArrayList;

import facade.characters.wmedef.DAWME;
import facade.primact.PushGraceDialogAnimation;
import facade.primact.PushMultipleAnimationScripts;
import facade.primact.PushTripDialogAnimation;

/**
 * One evening of each mode without the game: what belongs to one of them must not reach the others. The settings are those of a player who has played
 * Remastered before, with "Music and sounds" turned down. Run by util/test/run_bridge_test.ps1, one JVM per mode:
 *   ModesTest remaster | enhanced | classic        (the helper is util/test/fake_sidecar.py)
 */
public class ModesTest {
  static int checks, failures;

  static void check(boolean ok, String what) {
    checks++;
    if (!ok) failures++;
    System.out.println((ok ? "[bridge] ok   " : "[bridge] FAIL ") + what);
  }

  /** true = this line of 2005 would have reached the engine (which is not here: a link error). */
  static boolean heard(int ch, int script) {
    PushMultipleAnimationScripts p = ch == 0 ? (PushMultipleAnimationScripts) new PushGraceDialogAnimation() : new PushTripDialogAnimation();
    try {
      p.execute(new Object[] { new Integer(ch), new Integer(script), new Integer(-1), new Integer(-1), new Integer(-1), new Integer(7) });
    } catch (LinkageError e) {
      return true;
    }
    if (p.getCompletionStatus() != 1) check(false, "a line that is held back counts as spoken");
    return false;
  }

  static boolean thread(String name) {
    ThreadGroup g = Thread.currentThread().getThreadGroup();
    while (g.getParent() != null) g = g.getParent();
    Thread[] t = new Thread[g.activeCount() * 2 + 10];
    int n = g.enumerate(t, true);
    for (int i = 0; i < n; i++) if (t[i].getName().equals(name)) return true;
    return false;
  }

  /** What stands on the picture, as the overlay helper would get it. */
  static String shown() throws Exception {
    Field f = Class.forName("facade.ModSubtitles").getDeclaredField("last");
    f.setAccessible(true);
    return String.valueOf(f.get(null));
  }

  /** The way of a typed line from the text hook to the decision; the game itself has understood nothing. */
  static ModAi.Row type(String text, boolean fromMenu) throws Exception {
    ArrayList das = new ArrayList();
    das.add(new DAWME(43, -1, -1, -1, -1, System.currentTimeMillis()));
    int before = ModAi.rows().length;
    if (ModScene.onText(text)) return null;
    ModAi.onRawText(text, fromMenu);
    Object claim = ModAi.claimHalt();
    if (claim == null) return null;
    ModAi.onTemplateDas(claim, das, ModAi.shouldHold(claim, das));
    for (int i = 0; i < 150; i++) {
      Thread.sleep(40);
      ModAi.Row[] r = ModAi.rows();
      if (r.length > before && r[0].text.equals(text) && r[0].state.equals("done")) return r[0];
    }
    return ModAi.rows()[0];
  }

  static boolean helper(boolean ready, long ms) throws Exception {
    for (long end = System.currentTimeMillis() + ms; System.currentTimeMillis() < end && ModAi.helperReady() != ready;) Thread.sleep(50);
    return ModAi.helperReady() == ready;
  }

  public static void main(String[] args) throws Exception {
    String mode = args[0];
    boolean remaster = mode.equals("remaster"), enhanced = mode.equals("enhanced");
    // as the launcher leaves the file
    ModSettings.set("ai.mode", mode);
    ModSettings.setBool("ai.enabled", !mode.equals("classic"));
    ModSettings.set("audio.game", "15");
    if (enhanced) {
      ModSettings.set("ai.provider", "ollama");
      ModSettings.set("ai.understanding", "assist");
      ModSettings.set("ai.answers", "generated");
      ModSettings.set("ai.director", "on");
    }

    // ---- the recordings of 2005
    check(heard(1, 1055) == !remaster && heard(0, 950) == !remaster, mode + ": the first recorded lines are " + (remaster ? "silent" : "heard"));
    check(ModWorld.phoneOff() == (remaster ? 9 : -1), mode + ": a click on the answering machine " + (remaster ? "is" : "is not") + " kept from speaking");
    check(ModSubtitles.gameSounds() == (remaster ? 15 : 100), mode + ": volume of the game " + ModSubtitles.gameSounds());
    check(ModStage.saysTheName(1, 303) && ModStage.saysTheName(1, 308) && ModStage.saysTheName(1, 310) && !ModStage.saysTheName(1, 302) && !ModStage.saysTheName(1, 311)
        && ModStage.saysTheName(0, 198) && ModStage.saysTheName(0, 205) && !ModStage.saysTheName(0, 206) && !ModStage.saysTheName(0, 808), "the scripts that say the guest's name");
    // the list of the installer has them (run_bridge_test.ps1 makes one)
    Field s = Class.forName("facade.ModStage").getDeclaredField("SLOTS"), q = Class.forName("facade.ModStage").getDeclaredField("SILENT");
    s.setAccessible(true);
    q.setAccessible(true);
    java.util.HashSet[] slots = (java.util.HashSet[]) s.get(null);
    int[] silent = (int[]) q.get(null);
    check(slots != null && slots[0].toString().equals("[808]") && slots[1].toString().equals("[1081]") && silent[0] == 805 && silent[1] == -1,
        "the slots without them: " + (slots == null ? "no list" : slots[0] + " " + slots[1]) + ", silent " + silent[0] + " " + silent[1]);

    // ---- the menu chooses the next evening, not this one
    String other = remaster ? "classic" : "remaster";
    ModSettings.nextMode(other);
    check(heard(1, 2875) == !remaster && ModScene.tonight() == remaster, mode + ": the menu's " + other + " waits for the next evening");
    ModSettings.set("ai.understanding", "shadow");
    ModSettings.set("ai.answers", "off");
    ModSettings.set("ai.director", "off");
    ModSettings.nextMode("enhanced");
    check(ModSettings.get("ai.understanding", "").equals("assist") && ModSettings.get("ai.answers", "").equals("generated") && ModSettings.get("ai.director", "").equals("on")
        && ModSettings.get("ai.provider", "").equals("ollama") && ModSettings.getBool("ai.enabled", false), "Enhanced from the menu is what the launcher makes of it");
    ModSettings.set("ai.director", "off");
    ModSettings.nextMode("enhanced");
    check(ModSettings.get("ai.director", "").equals("off"), "Enhanced chosen again keeps what was switched");
    ModSettings.set("ai.director", "on");
    ModSettings.nextMode(mode);

    if (remaster) {
      // the AI cannot start: there is no evening, and the player is told for as long as the game is open
      Class c = Class.forName("facade.ModScene");
      Method fail = c.getDeclaredMethod("fail", new Class[] { "".getClass() }), tick = c.getDeclaredMethod("tick", new Class[] { Long.TYPE });
      fail.setAccessible(true);
      tick.setAccessible(true);
      long now = System.currentTimeMillis();
      fail.invoke(null, new Object[] { "it took too long to start" });
      tick.invoke(null, new Object[] { new Long(now) });
      check(shown().equals("SUBTITLE  N Remastered could not start: the AI helper took too long to start. Close the game (Alt+F4), then try again or choose somebody else in the launcher."),
          "remaster: could not start: " + shown());
      ModSubtitles.clear();
      tick.invoke(null, new Object[] { new Long(now + 50000) });
      boolean early = shown().startsWith("SUBTITLE");
      tick.invoke(null, new Object[] { new Long(now + 101000) });
      check(!early && shown().startsWith("SUBTITLE  N Remastered") && !heard(1, 2886), "remaster: it is said again, and nobody of 2005 steps in");
      finish();
    }
    ModAi.start();
    Thread.sleep(300);
    check(!thread("FacadeMod-scene") && ModScene.stateText().equals("off") && !ModScene.guestOutside(), mode + ": nothing of the live scene runs");
    ModScene.onTyping();
    check(!ModScene.onText("Good evening.") && ModScene.onObject(47, 4, 2) && ModScene.onObject(48, 2, 2), mode + ": words and clicks go to the game");
    if (!enhanced) {
      ModAi.onRawText("Good evening.", false);
      check(!thread("FacadeMod-ai") && ModAi.bridge() == null && ModAi.claimHalt() == null && !ModAi.floorHeld(), "classic: no AI, no helper, nothing is held back");
      finish();
    }

    // ---- Enhanced: the model reads what the guest types
    check(ModAi.understandingMode().equals("assist") && ModAi.answersMode().equals("generated") && ModAi.directorMode().equals("on"), "enhanced: all three parts are on");
    check(ModAi.deadline("nlu") == 2500 && ModAi.deadline("answer") == 8000, "enhanced: a model on this PC gets its time");
    check(helper(true, 10000), "enhanced: the helper is ready");
    ModAi.Row r = type("You look great tonight, Trip", false);
    check(r != null && r.used.equals("model"), "enhanced: a typed line: " + r.used);
    r = type("What a nice jacket, Trip", true);
    check(r != null && r.used.equals("model"), "enhanced: a line from the menu: " + r.used);

    ModSettings.set("ai.deadline.nlu", "300");
    String was = shown();
    for (int i = 0; i < 2; i++) r = type("a slow line " + i, false);
    check(r.used.startsWith("template") && shown().equals(was), "enhanced: too late, the game goes on by itself: " + r.used);
    type("I refuse", false);
    check(shown().equals(was), "enhanced: a refusal is no breakdown");
    type("a slow line again", false);
    check(shown().indexOf("too slow") > 0, "enhanced: after three the player is told: " + shown());
    r = type("one more slow line", false);
    check(r.used.equals("template (deadline)"), "enhanced: and no longer waits for an answer as well: " + r.used);
    ModSettings.set("ai.deadline.nlu", "2500");
    r = type("Still a great jacket", false);
    check(r.used.equals("model"), "enhanced: the model is back: " + r.used);

    r = type("crash now", false);
    check(r.used.startsWith("template"), "enhanced: the helper dies, the game goes on by itself: " + r.used);
    check(helper(false, 3000) && helper(true, 15000), "enhanced: the helper was started again");
    r = type("And a great flat", false);
    check(r.used.equals("model") && !ModAi.floorHeld(), "enhanced: and reads again: " + r.used);

    // ---- a new line of the AI is on the picture as well
    ModAi.Utterance u = new ModAi.Utterance(900, System.currentTimeMillis(), "Do you have a cat?", "assist", false);
    u.answerMode = "generated";
    u.playSent = true;
    ModLlmBridge.Request a = new ModLlmBridge.Request(900, "ANSWER", 5000, null, true);
    Method m = Class.forName("facade.ModAi").getDeclaredMethod("onAnswerMessage", new Class[] { u.getClass(), a.getClass(), "".getClass(), "".getClass() });
    m.setAccessible(true);
    m.invoke(null, new Object[] { u, a, "SAY", "0 1 2 900 A cat? No. Trip sneezes." });
    m.invoke(null, new Object[] { u, a, "PLAYING", "900" });
    check(shown().equals("SUBTITLE  G A cat? No. Trip sneezes."), "enhanced: subtitle of a new line: " + shown());
    ModSettings.setBool("ui.subtitles", false);
    m.invoke(null, new Object[] { u, a, "SAY", "1 1 2 900 I do sneeze." });
    m.invoke(null, new Object[] { u, a, "PLAYING", "900" });
    check(shown().indexOf("I do sneeze") < 0, "enhanced: none when they are switched off");
    ModLlmBridge b = ModAi.bridge();
    check(b != null && b.close(3000), "enhanced: the helper goes with the game");
    finish();
  }

  static void finish() {
    System.out.println("[bridge] " + checks + " checks, " + failures + " failure(s)");
    System.exit(failures == 0 ? 0 : 1);
  }
}
