package facade.primact;

import java.util.Hashtable;

/**
 * The table in which the game's FacadeAsynchronousAction looks up running actions by number; at install time that class is
 * made to create this one instead of a plain Hashtable (src/setup/patches.json).
 *
 * Why: when the engine reports the end of an action that is not in the table, or the action fails while being told, the
 * game throws on the character's own thread, and Grace or Trip stands still for the rest of the evening. Here every look-up
 * gives an answer that cannot fail; what went wrong is written to the log.
 */
public class ModActionRegistry extends Hashtable {
  private static int seen;

  public synchronized Object get(Object id) {
    return new Safe(id, (FacadeAsynchronousAction) super.get(id));
  }

  /** An action that was stopped before the engine gave it a number has none. */
  public synchronized Object remove(Object id) {
    return id == null ? null : super.remove(id);
  }

  static synchronized void note(String what, Throwable t) {
    if (++seen > 50) return; // never flood the log
    try {
      System.out.println("[FacadeMod] WARN [primact] " + what);
      if (t != null) t.printStackTrace(System.out);
    } catch (Throwable ignored) {
    }
  }

  /** Passes the news on to the real action, if there is one. */
  static final class Safe extends FacadeAsynchronousAction {
    private final Object id;
    private final FacadeAsynchronousAction real;

    Safe(Object id, FacadeAsynchronousAction real) {
      this.id = id;
      this.real = real;
    }

    public void execute(Object[] args) {}

    public void completionCallback(boolean success) {
      if (real == null) {
        note("the engine finished action " + id + ", which nobody is waiting for", null);
        return;
      }
      try {
        real.completionCallback(success);
      } catch (RuntimeException e) {
        note("action " + id + " (" + real.getClass().getName() + ") failed at its end: " + e, e);
      }
    }
  }
}
