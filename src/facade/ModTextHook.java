package facade;

import java.io.File;

import facade.nativeinterface.NativeAnimationInterface;

/**
 * Raw player text hook (notes/llm_integration.md 2.1). The patched TemplateCompiler.NLUMain (src/setup/patches.json)
 * calls ModTextHook.textSensor() instead of NativeAnimationInterface.textSensor() at the start of its private
 * processPlayerText(), on the NLU thread, every 300 ms.
 *
 * Returns the native result unchanged, or a line from the mod menu (ModNlu.inject) when nothing was typed. Real player text (not empty, not the typing signal " ", not a ':' debug code,
 * not q / qabl / g) is also handed to ModAi.onRawText, which only records it. Nothing here can throw except the
 * native call itself, exactly like the original. With util/mod/facademod.safe-mode present the hook is a pure
 * pass-through.
 */
public final class ModTextHook {
  private static final boolean SAFE = safeMode();
  private static volatile long calls;
  private static volatile long texts;

  private ModTextHook() {}

  private static boolean safeMode() {
    try {
      String sep = File.separator;
      return new File(System.getProperty("user.dir"), ".." + sep + ".." + sep + "mod" + sep + "facademod.safe-mode").exists();
    } catch (Throwable t) {
      return false;
    }
  }

  public static String textSensor() {
    String t = NativeAnimationInterface.textSensor();
    if (SAFE) return t;
    calls++;
    boolean injected = false;
    if (t == null || t.length() == 0) { // nothing typed: a line from the mod menu takes the place of the player's
      String mine = ModNlu.next();
      if (mine == null) return t;
      t = mine;
      injected = true;
    }
    try {
      if (t.equals(" ")) ModScene.onTyping();
      if (isPlayerText(t)) {
        texts++;
        if (ModScene.onText(t.trim())) return ""; // remaster mode: the 2005 parser never sees the line
        ModAi.onRawText(t, injected);
      }
    } catch (Throwable ignored) {
      // never disturb the NLU thread
    }
    return t;
  }

  /** True for text the NLU will parse as a typed line. */
  static boolean isPlayerText(String t) {
    if (t == null || t.equals(" ")) return false;
    String s = t.trim();
    if (s.length() == 0 || s.startsWith(":")) return false;
    // "warm up nlu" is the game's own start-up text (sent by the engine through the same text sensor), not the player
    return !(s.equals("q") || s.equals("qabl") || s.equals("g") || s.equalsIgnoreCase("warm up nlu"));
  }

  /** Number of textSensor polls seen (0 = the patched NLUMain is not loaded). */
  public static long calls() {
    return calls;
  }

  /** Number of player lines seen. */
  public static long texts() {
    return texts;
  }

  public static boolean safe() {
    return SAFE;
  }
}
