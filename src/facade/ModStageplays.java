package facade;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.Date;

/**
 * Stageplay features: engine save + exit, folder listing/preview, open folder, VirtualStore import.
 * File methods are plain file IO (EDT-safe but may take a few ms; listStageplays/preview are cheap).
 * saveAndExit enqueues itself (native call).
 */
public final class ModStageplays {

  private ModStageplays() {}

  /** The engine writes stageplays to ..\..\..\stageplays relative to its working directory. */
  public static File dir() {
    File f = new File(".." + File.separator + ".." + File.separator + ".." + File.separator + "stageplays");
    try {
      return f.getCanonicalFile();
    } catch (Throwable t) {
      return f.getAbsoluteFile();
    }
  }

  /**
   * Engine "drama complete" (setAnimEngineInfo 19): writes the complete stageplay and EXITS the game.
   * EDT-safe (enqueues).
   */
  public static String saveAndExit() {
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Save stageplay and exit", new ModTask() {
        public String run() {
          return saveAndExit();
        }
      });
    }
    try {
      ModLog.info("stageplay", "Requesting engine save + exit");
      ModNative.animEngineInfo(19, 0);
      return "Stageplay save requested; the game is exiting";
    } catch (Throwable t) {
      return "Save + exit failed: " + t;
    }
  }

  /** .txt files in the stageplay folder, newest first. */
  public static File[] list() {
    try {
      File d = dir();
      File[] all = d.listFiles();
      if (all == null) return new File[0];
      ArrayList l = new ArrayList();
      for (int i = 0; i < all.length; i++) {
        if (all[i].isFile() && all[i].getName().toLowerCase().endsWith(".txt")) l.add(all[i]);
      }
      Collections.sort(l, new Comparator() {
        public int compare(Object a, Object b) {
          long ta = ((File) a).lastModified(), tb = ((File) b).lastModified();
          return ta == tb ? 0 : (ta > tb ? -1 : 1);
        }
      });
      return (File[]) l.toArray(new File[l.size()]);
    } catch (Throwable t) {
      return new File[0];
    }
  }

  /** True for header-only (~46 byte) stageplays left by a crash/kill. */
  public static boolean isHeaderOnly(File f) {
    return f != null && f.length() <= 64;
  }

  public static String formatTime(long millis) {
    return new SimpleDateFormat("yyyy-MM-dd HH:mm:ss").format(new Date(millis));
  }

  /** First maxBytes of a file as text. */
  public static String preview(File f, int maxBytes) {
    if (f == null || !f.isFile()) return "";
    FileInputStream in = null;
    try {
      long len = f.length();
      int cap = len > maxBytes ? maxBytes : (int) len;
      byte[] buf = new byte[cap];
      in = new FileInputStream(f);
      int off = 0;
      while (off < cap) {
        int r = in.read(buf, off, cap - off);
        if (r <= 0) break;
        off += r;
      }
      String text = new String(buf, 0, off, "UTF-8"); // written by the AI helper
      int bad = text.indexOf('\uFFFD');
      if (bad >= 0 && bad < text.length() - 3) text = new String(buf, 0, off); // written by the game itself, in Windows' code page
      if (len > maxBytes) text = text + "\n\n... [truncated at " + maxBytes + " of " + len + " bytes]";
      return text;
    } catch (Throwable t) {
      return "Error reading file: " + t;
    } finally {
      try {
        if (in != null) in.close();
      } catch (Throwable ignored) {
      }
    }
  }

  /**
   * Opens the folder in Explorer (creates it if missing). EDT-safe: the process is started on a short-lived
   * daemon thread (a launch failure is logged there), and its pipes are closed so no handles leak.
   */
  public static String openFolder() {
    try {
      final File d = dir();
      if (!d.exists() && !d.mkdirs()) return "Could not create " + d;
      Thread t = new Thread("FacadeMod-explorer") {
        public void run() {
          try {
            Process p = Runtime.getRuntime().exec(new String[] { "explorer.exe", d.getPath() });
            closeQuietly(p.getOutputStream());
            closeQuietly(p.getInputStream());
            closeQuietly(p.getErrorStream());
          } catch (Throwable e) {
            ModLog.warn("stageplay", "Open folder failed: " + e);
          }
        }
      };
      t.setDaemon(true);
      t.start();
      return "Opened " + d;
    } catch (Throwable t) {
      return "Open folder failed: " + t;
    }
  }

  private static void closeQuietly(Object stream) {
    try {
      if (stream instanceof java.io.InputStream) ((java.io.InputStream) stream).close();
      else if (stream instanceof java.io.OutputStream) ((java.io.OutputStream) stream).close();
    } catch (Throwable ignored) {
    }
  }

  /**
   * Copies stageplays that UAC virtualisation redirected to %LOCALAPPDATA%\VirtualStore\Program Files (x86)\Facade
   * (and the 64-bit path) into the mod's stageplay folder. Skips identical files; preserves timestamps.
   */
  public static String importVirtualStore() {
    try {
      String home = System.getProperty("user.home");
      if (home == null) return "user.home not set";
      String local = home + File.separator + "AppData" + File.separator + "Local";
      File dst = dir();
      if (!dst.exists() && !dst.mkdirs()) return "Could not create " + dst;
      File[] sources = {
        new File(local + "\\VirtualStore\\Program Files (x86)\\Facade\\stageplays"),
        new File(local + "\\VirtualStore\\Program Files\\Facade\\stageplays")
      };
      int copied = 0, found = 0;
      for (int s = 0; s < sources.length; s++) {
        if (!sources[s].isDirectory()) continue;
        found++;
        File[] files = sources[s].listFiles();
        for (int i = 0; files != null && i < files.length; i++) {
          File in = files[i];
          if (!in.isFile() || !in.getName().toLowerCase().endsWith(".txt")) continue;
          File out = new File(dst, in.getName());
          if (out.exists() && out.length() == in.length() && out.lastModified() == in.lastModified()) continue;
          copy(in, out);
          copied++;
        }
      }
      if (found == 0) return "No VirtualStore stageplay folder found";
      return "Imported " + copied + " stageplay(s) into " + dst;
    } catch (Throwable t) {
      return "Import failed: " + t;
    }
  }

  private static void copy(File in, File out) throws Exception {
    File tmp = new File(out.getParentFile(), out.getName() + ".tmp");
    copyBytes(in, tmp);
    if (out.exists() && !out.delete()) {
      tmp.delete();
      throw new Exception("Could not replace " + out);
    }
    if (!tmp.renameTo(out)) {
      copyBytes(tmp, out);
      tmp.delete();
    }
    out.setLastModified(in.lastModified());
  }

  private static void copyBytes(File in, File out) throws Exception {
    FileInputStream fis = null;
    FileOutputStream fos = null;
    try {
      fis = new FileInputStream(in);
      fos = new FileOutputStream(out);
      byte[] buf = new byte[8192];
      int n;
      while ((n = fis.read(buf)) > 0) fos.write(buf, 0, n);
      fos.flush();
    } finally {
      try {
        if (fis != null) fis.close();
      } catch (Throwable ignored) {
      }
      try {
        if (fos != null) fos.close();
      } catch (Throwable ignored) {
      }
    }
  }
}
