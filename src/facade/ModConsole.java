package facade;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.io.PrintStream;
import java.text.SimpleDateFormat;
import java.util.Arrays;
import java.util.Date;

/**
 * Copies the game JVM's System.out / System.err (ABL runtime errors, StringUtil.println, ModLog echo) into
 * logs/facade-console-<time>.log in the mod folder. The JVM is created inside the native engine, so without this
 * its console output is lost. Keeps the newest 10 files. Disable with -Dfacade.consoleLog=false.
 */
final class ModConsole {
  private static final int KEEP = 10;
  private static volatile File current;

  private ModConsole() {}

  static File file() {
    return current;
  }

  static void install() {
    if ("false".equals(System.getProperty("facade.consoleLog"))) return;
    try {
      String sep = File.separator;
      // user.dir is util/sources/facade -> mod root is three levels up
      File dir = new File(System.getProperty("user.dir"), ".." + sep + ".." + sep + ".." + sep + "logs").getCanonicalFile();
      if (!dir.isDirectory() && !dir.mkdirs()) return;
      prune(dir);
      String stamp = new SimpleDateFormat("yyyyMMdd-HHmmss").format(new Date());
      File f = new File(dir, "facade-console-" + stamp + ".log");
      final OutputStream file = new FileOutputStream(f, true);
      current = f;
      System.setOut(new PrintStream(new Tee(System.out, file), true));
      System.setErr(new PrintStream(new Tee(System.err, file), true));
      System.out.println("[FacadeMod] console log started " + new Date() + " java " + System.getProperty("java.version"));
    } catch (Throwable t) {
      // logging must never stop the game
    }
  }

  private static void prune(File dir) {
    try {
      File[] fs = dir.listFiles();
      if (fs == null) return;
      String[] names = new String[fs.length];
      int n = 0;
      for (int i = 0; i < fs.length; i++) {
        String name = fs[i].getName();
        if (name.startsWith("facade-console-") && name.endsWith(".log")) names[n++] = name;
      }
      if (n < KEEP) return;
      String[] sorted = new String[n];
      System.arraycopy(names, 0, sorted, 0, n);
      Arrays.sort(sorted);
      for (int i = 0; i <= n - KEEP; i++) new File(dir, sorted[i]).delete();
    } catch (Throwable ignore) {
    }
  }

  /** Writes to the original stream and the file; a failing file never breaks the original stream. */
  private static final class Tee extends OutputStream {
    private final OutputStream a;
    private OutputStream b;

    Tee(OutputStream a, OutputStream b) {
      this.a = a;
      this.b = b;
    }

    public synchronized void write(int c) {
      try {
        a.write(c);
      } catch (Throwable ignore) {
      }
      if (b != null) {
        try {
          b.write(c);
        } catch (Throwable t) {
          b = null;
        }
      }
    }

    public synchronized void write(byte[] buf, int off, int len) {
      try {
        a.write(buf, off, len);
      } catch (Throwable ignore) {
      }
      if (b != null) {
        try {
          b.write(buf, off, len);
        } catch (Throwable t) {
          b = null;
        }
      }
    }

    public synchronized void flush() {
      try {
        a.flush();
      } catch (Throwable ignore) {
      }
      if (b != null) {
        try {
          b.flush();
        } catch (Throwable t) {
          b = null;
        }
      }
    }
  }
}
