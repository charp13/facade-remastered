package facade;

import java.io.File;
import java.io.IOException;
import java.io.RandomAccessFile;

/**
 * The first names the player can choose from. They belong to the game, so they are read from the player's own
 * animEngineDLL.dll when the first one is needed: a table of 95 pairs of pointers (name, "m" or "f"), in the order of
 * the ids the engine sends.
 */
final class ModNames {
  private static final int TABLE = 0x1c6c00, COUNT = 95; // place in the file, version 1.1
  private static String[] names;

  private ModNames() {}

  /** The chosen name, or "buddy" when it cannot be read. */
  static synchronized String get(int id) {
    if (names == null) names = read(new File(System.getProperty("user.dir"), "animEngineDLL.dll"));
    return id >= 0 && id < names.length ? names[id] : "buddy";
  }

  static String[] read(File dll) {
    RandomAccessFile f = null;
    try {
      f = new RandomAccessFile(dll, "r");
      int pe = le(f, 0x3c), first = pe + 24 + (le(f, pe + 20) & 0xffff), sections = le(f, pe + 4) >>> 16, base = le(f, pe + 52);
      String[] out = new String[COUNT];
      for (int i = 0; i < COUNT; i++) {
        int at = le(f, TABLE + 8 * i) - base;
        StringBuffer s = new StringBuffer();
        for (int k = 0; k < sections; k++) {
          int h = first + 40 * k, start = le(f, h + 12);
          if (at < start || at >= start + le(f, h + 16)) continue;
          f.seek(at - start + le(f, h + 20));
          for (int c = f.read(); c > 0 && s.length() < 30; c = f.read()) s.append((char) c);
        }
        for (int k = 0; k < s.length(); k++) if (!Character.isLetter(s.charAt(k))) throw new IOException("not a name: " + s);
        if (s.length() == 0) throw new IOException("no name at " + i);
        out[i] = s.toString();
      }
      return out;
    } catch (Exception e) {
      ModLog.info("scene", "the list of names cannot be read: " + e);
      return new String[0];
    } finally {
      try {
        if (f != null) f.close();
      } catch (IOException ignored) {
      }
    }
  }

  private static int le(RandomAccessFile f, int at) throws IOException {
    f.seek(at);
    return f.read() | f.read() << 8 | f.read() << 16 | f.read() << 24;
  }
}
