package facade;

import java.io.File;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;

/**
 * Where the mod enters the game's Java. The engine starts the class facade.Main; this one lies first on the class path.
 * The game's own start-up class is still there under the name facade.GameMain: the installer makes it from the player's
 * copy by changing nothing but that name (src/setup/patches.json). It runs first, unchanged; then the mod starts.
 */
public class Main {
  private static final String GAME = "facade.GameMain";

  public static void main(String[] args) {
    try {
      ModConsole.install(); // copies what Java prints to logs/ (never throws)
      // The mod's look-up table answers for actions that have no number yet; the game's own check would stop the character.
      ClassLoader.getSystemClassLoader().setClassAssertionStatus("facade.primact.FacadeAsynchronousAction", false);
    } catch (Throwable ignored) {
    }
    try {
      Class.forName(GAME).getMethod("main", new Class[] { args.getClass() }).invoke(null, new Object[] { args });
    } catch (Throwable t) {
      Throwable cause = t instanceof InvocationTargetException ? ((InvocationTargetException) t).getTargetException() : t;
      System.out.println("[FacadeMod] the game's start-up class failed: " + cause);
      cause.printStackTrace(System.out);
      System.exit(1);
    }
    if (safeMode()) {
      System.out.println("[FacadeMod] safe mode: the game runs without the mod");
      return;
    }
    // The game runs from here on. Whatever goes wrong below must never end it.
    try {
      ModBackend.start();
    } catch (Throwable t) {
      problem("the mod's engine", t);
    }
    try {
      ModUi.start();
    } catch (Throwable t) {
      problem("the mod menu", t);
    }
  }

  /** The game's character threads report a fatal error to "Main": pass it on to the class that knows what to do. */
  static void access$0(Throwable error, boolean fatal) {
    try {
      Method m = Class.forName(GAME).getDeclaredMethod("access$0", new Class[] { Class.forName("java.lang.Throwable"), Boolean.TYPE });
      m.setAccessible(true);
      m.invoke(null, new Object[] { error, fatal ? Boolean.TRUE : Boolean.FALSE });
    } catch (Throwable t) {
      problem("a character", error);
      if (fatal) System.exit(1);
    }
  }

  /** util/mod/facademod.safe-mode exists. */
  private static boolean safeMode() {
    try {
      return new File(ModDebug.modDir(), "facademod.safe-mode").exists();
    } catch (Throwable t) {
      return false;
    }
  }

  private static void problem(String who, Throwable t) {
    try {
      ModLog.error("main", who + " failed", t);
    } catch (Throwable ignored) {
    }
  }
}
