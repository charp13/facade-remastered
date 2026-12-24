package facade;

import java.io.BufferedReader;
import java.io.File;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.util.StringTokenizer;

import javax.swing.SwingUtilities;

/**
 * Bridge to util/mod/FacadeOverlayHelper.exe (global hotkey, always-on-top, translucency, focus switching).
 * Protocol: notes/overlay_helper.md. Java 1.4 compatible; no Swing except optional invokeLater dispatch.
 *
 * Typical use (UI agent):
 *   bridge = OverlayBridge.start(listener, OverlayBridge.defaultArgs(), true);  // null = helper missing
 *   on TOGGLE: show/hide window; bridge.topmost(title); bridge.alpha(title, ModSettings.overlayOpacity()); bridge.focus(title)
 *   on hide: bridge.focusGame()
 */
public class OverlayBridge {

  /** Receives helper events (on the EDT if dispatchOnEdt, else on the reader thread). */
  public interface Listener {
    /**
     * @param type first token: TOGGLE, GAMERECT, GAMEFG, GAMEMIN, GAMEGONE, GAME, GAMEWIN, READY, OK, ERR,
     *             PONG, BYE, LOG, or EXIT (synthesised when the helper's stdout closes)
     * @param args rest of the line, "" if none
     */
    void overlayEvent(String type, String args);
  }

  public static final String EXE_NAME = "FacadeOverlayHelper.exe";

  private final Process process;
  private final OutputStream stdin;
  private final Listener listener;
  private final boolean dispatchOnEdt;
  private volatile boolean alive = true;

  private OverlayBridge(Process process, Listener listener, boolean dispatchOnEdt) {
    this.process = process;
    this.stdin = process.getOutputStream();
    this.listener = listener;
    this.dispatchOnEdt = dispatchOnEdt;
  }

  /** -Dfacade.overlayHelper=path, else user.dir/../../mod/FacadeOverlayHelper.exe; null if absent. */
  public static File locateHelper() {
    String prop = System.getProperty("facade.overlayHelper");
    if (prop != null && prop.length() > 0) {
      File f = new File(prop);
      if (f.isFile()) return f;
    }
    String sep = File.separator;
    File f = new File(System.getProperty("user.dir"), ".." + sep + ".." + sep + "mod" + sep + EXE_NAME);
    try {
      f = f.getCanonicalFile();
    } catch (IOException e) {
      // keep the non-canonical path
    }
    return f.isFile() ? f : null;
  }

  /** {"--key", ModSettings.overlayHotkey()}. */
  public static String[] defaultArgs() {
    return new String[] { "--key", ModSettings.overlayHotkey() };
  }

  /** Starts the helper with EDT dispatch. Returns null if unavailable (use a normal window then). */
  public static OverlayBridge start(Listener listener, String[] extraArgs) {
    return start(listener, extraArgs, true);
  }

  /** Starts the helper; extraArgs may be null. Returns null if unavailable. */
  public static OverlayBridge start(Listener listener, String[] extraArgs, boolean dispatchOnEdt) {
    if (listener == null || !isWindows()) return null;
    File exe = locateHelper();
    if (exe == null) {
      ModLog.info("overlay", "Overlay helper not found; using a normal window");
      return null;
    }
    int n = extraArgs == null ? 0 : extraArgs.length;
    String[] cmd = new String[1 + n];
    cmd[0] = exe.getPath();
    for (int i = 0; i < n; i++) cmd[i + 1] = extraArgs[i];
    try {
      Process p = Runtime.getRuntime().exec(cmd, null, exe.getParentFile());
      OverlayBridge b = new OverlayBridge(p, listener, dispatchOnEdt);
      b.startReader();
      ModLog.info("overlay", "Overlay helper started (" + exe.getName() + ")");
      return b;
    } catch (Throwable e) {
      ModLog.warn("overlay", "Cannot start overlay helper: " + e);
      return null;
    }
  }

  private static boolean isWindows() {
    String os = System.getProperty("os.name");
    return os != null && os.toLowerCase().indexOf("windows") >= 0;
  }

  private void startReader() {
    try {
      process.getErrorStream().close(); // helper never writes to stderr
    } catch (IOException e) {
      // ignore
    }
    Thread t = new Thread("OverlayBridge-reader") {
      public void run() {
        try {
          BufferedReader r = new BufferedReader(new InputStreamReader(process.getInputStream()));
          String line;
          while ((line = r.readLine()) != null) {
            if (line.length() > 0) dispatch(line);
          }
        } catch (IOException e) {
          // helper gone
        } finally {
          alive = false;
          dispatch("EXIT");
        }
      }
    };
    t.setDaemon(true);
    t.start();
  }

  private void dispatch(String line) {
    int sp = line.indexOf(' ');
    final String type = sp < 0 ? line : line.substring(0, sp);
    final String args = sp < 0 ? "" : line.substring(sp + 1);
    Runnable r = new Runnable() {
      public void run() {
        try {
          listener.overlayEvent(type, args);
        } catch (Throwable t) {
          ModLog.warn("overlay", "listener threw: " + t);
        }
      }
    };
    if (dispatchOnEdt) SwingUtilities.invokeLater(r);
    else r.run();
  }

  /** Sends one command line. Safe from any thread. Returns false if the helper is gone. */
  public synchronized boolean send(String command) {
    if (!alive) return false;
    try {
      stdin.write((command + "\n").getBytes());
      stdin.flush();
      return true;
    } catch (IOException e) {
      alive = false;
      return false;
    }
  }

  // convenience commands (window title must match exactly)
  public boolean topmost(String title) { return send("TOPMOST " + title); }
  public boolean notTopmost(String title) { return send("NOTOPMOST " + title); }
  public boolean alpha(String title, int alpha) { return send("ALPHA " + title + " " + (alpha < 0 ? 0 : (alpha > 255 ? 255 : alpha))); }
  public boolean focus(String title) { return send("FOCUS " + title); }
  public boolean focusGame() { return send("FOCUSGAME"); }
  public boolean status() { return send("STATUS"); }
  public boolean ping() { return send("PING"); }

  public boolean isAlive() {
    return alive;
  }

  /** Asks the helper to exit (it also exits by itself when this JVM or the game dies). */
  public synchronized void close() {
    if (alive) {
      send("QUIT");
      alive = false;
    }
    try {
      stdin.close();
    } catch (IOException e) {
      // ignore
    }
  }

  /**
   * True for helper ERR replies that are normal operation and should be logged as INFO, not WARN:
   * "FOCUSGAME no-game" (no game window, e.g. offline or the game is closing), "... denied" (Windows refused the
   * foreground switch; the user can click instead) and "... not-found" (our window is not shown at that moment).
   * Argument errors, unknown commands, Win32 failures and exceptions stay warnings.
   * @param args the text after "ERR", e.g. "FOCUSGAME no-game"
   */
  public static boolean isExpectedError(String args) {
    if (args == null) return false;
    String a = args.trim();
    return a.equals("FOCUSGAME no-game") || a.endsWith(" denied") || a.endsWith(" not-found");
  }

  /** Parses "x y w h" style arguments; returns a shorter array on bad input. */
  public static int[] parseInts(String args) {
    StringTokenizer st = new StringTokenizer(args, " ");
    int[] tmp = new int[st.countTokens()];
    int n = 0;
    while (st.hasMoreTokens()) {
      try {
        tmp[n] = Integer.parseInt(st.nextToken());
        n++;
      } catch (NumberFormatException e) {
        break;
      }
    }
    if (n == tmp.length) return tmp;
    int[] out = new int[n];
    System.arraycopy(tmp, 0, out, 0, n);
    return out;
  }
}
