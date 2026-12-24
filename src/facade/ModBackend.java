package facade;

/**
 * Single entry point for the new backend. Main calls start() after the NLU thread is up and before the UI.
 * start() never throws.
 */
public final class ModBackend {
  public static final String VERSION = "2.0-backend";

  private static boolean started;

  private ModBackend() {}

  public static synchronized void start() {
    if (started) return;
    started = true;
    try {
      ModSettings.load();
      ModEngine.start();
      ModSnapshot.startPolling();
      ModMood.start();
      ModDebug.start();
      ModAi.start(); // off unless ai.enabled=true (experimental)
      ModLog.info("backend", "Facade mod backend " + VERSION + " started; text injection: " + ModNlu.mode());
    } catch (Throwable t) {
      try {
        ModLog.error("backend", "Backend start failed", t);
      } catch (Throwable ignored) {
      }
    }
  }

  public static boolean isStarted() {
    return started;
  }
}
