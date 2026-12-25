package facade.primact;

/**
 * Sits between the game's PushGraceDialogAnimation / PushTripDialogAnimation and their parent: at install time the name of
 * the parent in those two classes is changed to this one (src/setup/patches.json). It sees every recorded line before the
 * engine does, tells facade.ModDialogTap, and holds the line back while the live story engine owns the voices.
 *
 * The engine's Java side has one place per character for the line whose end is reported. A second line takes the place of the
 * first: nobody hears any more that the first one is over, so whatever waits for it (a scene, a planned change of scene) waits for
 * ever, and when the game drops it later, abortAnimationScripts finds the place empty ("AnimLayer(layerIndex, characterID)->actID
 * != 0") and opens an "Assertion failed" box: the character's thread stands still until somebody answers it, and "Abort" (also the
 * keys Enter and A) ends Java without a word. The game never does that to itself; the mod's own lines ask speaking() first.
 */
public class ModPushDialog extends PushMultipleAnimationScripts {
  private static final ModPushDialog[] SAYING = new ModPushDialog[2];
  private boolean held;

  /** This character has a line whose end somebody waits for. Ask, and say something else, on the character's own thread. */
  public static boolean speaking(int who) {
    ModPushDialog p = SAYING[who];
    return p != null && p.getCompletionStatus() == 0;
  }

  /** The engine forgets this character's line: it counts as spoken. The character's own thread. */
  public static void forget(int who) {
    ModPushDialog p = SAYING[who];
    SAYING[who] = null;
    if (p != null && p.getCompletionStatus() == 0) p.completionCallback(true);
  }

  /** args: the character (0 Grace, 1 Trip), then the numbers of up to four scripts, then what the parent needs. */
  public void execute(Object[] args) {
    int who = ((Integer) args[0]).intValue();
    Object[] scripts = new Object[4];
    System.arraycopy(args, 1, scripts, 0, scripts.length);
    held = facade.ModDialogTap.block(who, scripts);
    if (held) {
      completionCallback(true); // for the character the line has been spoken
      return;
    }
    forget(who); // if there is still one, its end will not be reported any more
    SAYING[who] = this;
    super.execute(args);
    facade.ModDialogTap.record(who, scripts); // never throws
  }

  public void abort() {
    if (held) return; // it never reached the engine
    for (int who = 0; who < SAYING.length; who++) {
      if (SAYING[who] != this) continue;
      SAYING[who] = null;
      super.abort();
      return;
    }
    unregisterAction(); // the engine has forgotten it already
  }
}
