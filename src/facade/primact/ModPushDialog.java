package facade.primact;

/**
 * Sits between the game's PushGraceDialogAnimation / PushTripDialogAnimation and their parent: at install time the name of
 * the parent in those two classes is changed to this one (src/setup/patches.json). It sees every recorded line before the
 * engine does, tells facade.ModDialogTap, and holds the line back while the live story engine owns the voices.
 */
public class ModPushDialog extends PushMultipleAnimationScripts {
  private boolean held;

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
    super.execute(args);
    facade.ModDialogTap.record(who, scripts); // never throws
  }

  public void abort() {
    if (!held) super.abort(); // a line that was held back never reached the engine
  }
}
