package facade;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;

/**
 * Status/log ring buffer for the mod backend. Thread-safe; any thread may log.
 *
 * Listeners are called synchronously on the logging thread (often the ModEngine worker).
 * A UI listener must marshal to the EDT itself (SwingUtilities.invokeLater) and must not block.
 */
public final class ModLog {
  public static final int INFO = 0;
  public static final int WARN = 1;
  public static final int ERROR = 2;
  public static final String[] LEVEL_NAMES = { "INFO", "WARN", "ERROR" };

  public static final int CAPACITY = 500;

  /** One immutable log entry. */
  public static final class Entry {
    public final long seq;
    public final long time;
    public final int level;
    public final String source;
    public final String message;

    Entry(long seq, long time, int level, String source, String message) {
      this.seq = seq;
      this.time = time;
      this.level = level;
      this.source = source == null ? "" : source;
      this.message = message == null ? "" : message;
    }

    public String levelName() {
      return level >= 0 && level < LEVEL_NAMES.length ? LEVEL_NAMES[level] : "?";
    }

    /** "HH:mm:ss.SSS" */
    public String timeText() {
      synchronized (TIME_FMT) {
        return TIME_FMT.format(new Date(time));
      }
    }

    public String toString() {
      StringBuffer sb = new StringBuffer(64);
      sb.append(timeText()).append(' ').append(levelName()).append(' ');
      if (source.length() > 0) sb.append('[').append(source).append("] ");
      sb.append(message);
      return sb.toString();
    }
  }

  /** Receives every new entry on the logging thread. Must be fast and must not throw. */
  public interface Listener {
    void logged(Entry e);
  }

  private static final SimpleDateFormat TIME_FMT = new SimpleDateFormat("HH:mm:ss.SSS");
  private static final Object LOCK = new Object();
  private static final Entry[] RING = new Entry[CAPACITY];
  private static int head; // next write index
  private static int count;
  private static long nextSeq = 1;
  private static final ArrayList LISTENERS = new ArrayList();
  private static volatile boolean echoToConsole = true;

  private ModLog() {}

  public static void info(String source, String msg) { log(INFO, source, msg); }
  public static void warn(String source, String msg) { log(WARN, source, msg); }
  public static void error(String source, String msg) { log(ERROR, source, msg); }

  public static void error(String source, String msg, Throwable t) {
    log(ERROR, source, msg + (t == null ? "" : ": " + t));
  }

  public static void log(int level, String source, String msg) {
    Entry e;
    Object[] ls;
    synchronized (LOCK) {
      e = new Entry(nextSeq++, System.currentTimeMillis(), level, source, msg);
      RING[head] = e;
      head = (head + 1) % CAPACITY;
      if (count < CAPACITY) count++;
      ls = LISTENERS.toArray();
    }
    if (echoToConsole) {
      try {
        System.out.println("[FacadeMod] " + e.toString());
      } catch (Throwable ignored) {
      }
    }
    for (int i = 0; i < ls.length; i++) {
      try {
        ((Listener) ls[i]).logged(e);
      } catch (Throwable ignored) {
      }
    }
  }

  /** Oldest-first copy of the buffer. EDT-safe. */
  public static Entry[] entries() {
    synchronized (LOCK) {
      Entry[] out = new Entry[count];
      int start = (head - count + CAPACITY) % CAPACITY;
      for (int i = 0; i < count; i++) out[i] = RING[(start + i) % CAPACITY];
      return out;
    }
  }

  /** Entries with seq greater than afterSeq (for incremental UI refresh). */
  public static Entry[] entriesAfter(long afterSeq) {
    Entry[] all = entries();
    int first = all.length;
    for (int i = 0; i < all.length; i++) {
      if (all[i].seq > afterSeq) {
        first = i;
        break;
      }
    }
    Entry[] out = new Entry[all.length - first];
    System.arraycopy(all, first, out, 0, out.length);
    return out;
  }

  public static Entry latest() {
    synchronized (LOCK) {
      if (count == 0) return null;
      return RING[(head - 1 + CAPACITY) % CAPACITY];
    }
  }

  public static void clear() {
    synchronized (LOCK) {
      for (int i = 0; i < CAPACITY; i++) RING[i] = null;
      head = 0;
      count = 0;
    }
  }

  public static void addListener(Listener l) {
    if (l == null) return;
    synchronized (LOCK) {
      if (!LISTENERS.contains(l)) LISTENERS.add(l);
    }
  }

  public static void removeListener(Listener l) {
    synchronized (LOCK) {
      LISTENERS.remove(l);
    }
  }

  public static void setEchoToConsole(boolean b) {
    echoToConsole = b;
  }
}
