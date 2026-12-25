package facade;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedList;

/**
 * The mod's worker thread. All native calls and game-state writes of the mod menu run here, never on the
 * Swing EDT (a Remastered evening has threads of its own: ModScene, ModStage, ModEnding). Work items are executed in FIFO order; periodic jobs (snapshot poller, mood lock) and
 * delayed jobs (verification reads) are interleaved with the FIFO queue.
 *
 * Native writes are throttled (beforeNativeWrite) to at most MAX_WRITES_PER_WINDOW per WINDOW_MS so
 * the engine's 100-slot request queue never overflows.
 *
 * Results are delivered to registered Listeners ON THE WORKER THREAD; UI code must marshal to the
 * EDT itself and must not block in the listener.
 */
public final class ModEngine {

  /** Called on the worker thread after each non-quiet task (and after quiet tasks that fail). */
  public interface Listener {
    void taskDone(Result r);
  }

  /** Worker-side computation returning an arbitrary value (for structured results). */
  public interface Query {
    Object query() throws Throwable;
  }

  /** Receives a Query's value or error ON THE WORKER THREAD. */
  public interface Callback {
    void done(Object value, Throwable error);
  }

  /** Immutable outcome of one task. */
  public static final class Result {
    public final long id;
    public final String label;
    /** Task's result text, or a "failed: ..." text if it threw. Never null. */
    public final String text;
    /** Throwable if the task threw, else null. */
    public final Throwable error;
    public final long startMs;
    public final long endMs;

    Result(long id, String label, String text, Throwable error, long startMs, long endMs) {
      this.id = id;
      this.label = label;
      this.text = text == null ? "" : text;
      this.error = error;
      this.startMs = startMs;
      this.endMs = endMs;
    }

    public boolean ok() {
      return error == null;
    }

    public String toString() {
      return label + ": " + text;
    }
  }

  private static final class Job {
    long id;
    String label;
    ModTask task;
    Query query;
    Callback callback;
    boolean quiet;
    // timers
    long due;
    long interval; // > 0: periodic
    String periodicName;
  }

  public static final int MAX_QUEUE = 400;
  /**
   * 10 writes per 100 ms (100/s) is far above any click rate but leaves most of the engine's 100-slot queue
   * (drained once per frame, shared with ABL's own requests) free even if the engine stalls for ~1 s.
   */
  public static final int MAX_WRITES_PER_WINDOW = 10;
  public static final long WINDOW_MS = 100;
  public static final long STALL_MS = 20000;
  public static final int MAX_RESTARTS = 3;

  private static final Object LOCK = new Object();
  private static final LinkedList QUEUE = new LinkedList();
  private static final ArrayList TIMERS = new ArrayList();
  private static final ArrayList LISTENERS = new ArrayList();
  private static final HashMap LAST_QUIET_ERROR = new HashMap();

  private static long nextId = 1;
  private static int generation;
  private static int restarts;
  private static volatile Thread worker;
  private static volatile boolean started;

  private static volatile String currentLabel;
  private static volatile long currentStart;

  // throttle state (ring of the last MAX_WRITES_PER_WINDOW write timestamps)
  private static final Object THROTTLE_LOCK = new Object();
  private static final long[] WRITE_TIMES = new long[MAX_WRITES_PER_WINDOW];
  private static int writeIdx;
  private static long totalWrites;
  private static long throttledWaits;
  private static boolean warnedOffWorker;

  private ModEngine() {}

  // ---------------------------------------------------------------- lifecycle

  /** Starts the worker and watchdog (idempotent). Call from Main (not from an ABL thread). */
  public static void start() {
    synchronized (LOCK) {
      if (started) return;
      started = true;
      startWorkerLocked();
    }
    Thread wd = new Thread("FacadeMod-watchdog") {
      public void run() {
        watchdogLoop();
      }
    };
    wd.setDaemon(true);
    wd.setPriority(Thread.NORM_PRIORITY);
    wd.start();
    ModLog.info("engine", "ModEngine started");
  }

  public static boolean isRunning() {
    Thread w = worker;
    return started && w != null && w.isAlive();
  }

  private static void startWorkerLocked() {
    final int gen = ++generation;
    Thread t = new Thread("FacadeMod-worker-" + gen) {
      public void run() {
        workerLoop(gen);
      }
    };
    t.setDaemon(true);
    t.setPriority(Thread.NORM_PRIORITY);
    worker = t;
    t.start();
  }

  /** True when called from the (current) worker thread. */
  public static boolean isWorkerThread() {
    return Thread.currentThread() == worker;
  }

  // ---------------------------------------------------------------- submission

  /** Queues a task. Returns its id, or -1 if the queue is full / engine not started. EDT-safe. */
  public static long submit(String label, ModTask task) {
    return submitInternal(label, task, null, null, false);
  }

  /** Like submit, but successful results are neither logged nor sent to listeners. */
  public static long submitQuiet(String label, ModTask task) {
    return submitInternal(label, task, null, null, true);
  }

  /**
   * Convenience for self-enqueuing action methods: queues the task and returns "Queued: label"
   * (or a refusal text). The real result arrives through Listeners and the log.
   */
  public static String enqueue(String label, ModTask task) {
    long id = submit(label, task);
    if (id < 0) return "Refused (mod engine " + (started ? "queue full" : "not started") + "): " + label;
    return "Queued: " + label;
  }

  /** Runs a Query on the worker; callback receives the value on the worker thread. */
  public static long query(String label, Query q, Callback cb) {
    return submitInternal(label, null, q, cb, true);
  }

  /**
   * Runs a Query on the worker and waits for it. Runs inline if already on the worker.
   * NEVER call from the EDT (it blocks). Throws the query's Throwable wrapped in Exception, or
   * an Exception on timeout.
   */
  public static Object callAndWait(String label, final Query q, long timeoutMs) throws Exception {
    if (isWorkerThread()) {
      try {
        return q.query();
      } catch (Exception e) {
        throw e;
      } catch (Throwable t) {
        throw new Exception(t.toString());
      }
    }
    final Object[] box = new Object[3]; // value, error, doneFlag
    final Object waitLock = new Object();
    long id = submitInternal(label, null, q, new Callback() {
      public void done(Object value, Throwable error) {
        synchronized (waitLock) {
          box[0] = value;
          box[1] = error;
          box[2] = Boolean.TRUE;
          waitLock.notifyAll();
        }
      }
    }, true);
    if (id < 0) throw new Exception("mod engine unavailable");
    long end = System.currentTimeMillis() + timeoutMs;
    synchronized (waitLock) {
      while (box[2] == null) {
        long left = end - System.currentTimeMillis();
        if (left <= 0) throw new Exception("timeout waiting for " + label);
        waitLock.wait(left);
      }
    }
    if (box[1] != null) {
      Throwable t = (Throwable) box[1];
      if (t instanceof Exception) throw (Exception) t;
      throw new Exception(t.toString());
    }
    return box[0];
  }

  private static long submitInternal(String label, ModTask task, Query q, Callback cb, boolean quiet) {
    synchronized (LOCK) {
      if (!started) return -1;
      if (QUEUE.size() >= MAX_QUEUE) {
        ModLog.warn("engine", "Queue full, dropped: " + label);
        return -1;
      }
      Job j = new Job();
      j.id = nextId++;
      j.label = label == null ? "task" : label;
      j.task = task;
      j.query = q;
      j.callback = cb;
      j.quiet = quiet;
      QUEUE.addLast(j);
      LOCK.notifyAll();
      return j.id;
    }
  }

  /** Runs a task once after delayMs (non-quiet: result is logged and sent to listeners). */
  public static long schedule(String label, ModTask task, long delayMs) {
    synchronized (LOCK) {
      if (!started) return -1;
      Job j = new Job();
      j.id = nextId++;
      j.label = label == null ? "delayed task" : label;
      j.task = task;
      j.due = System.currentTimeMillis() + Math.max(0, delayMs);
      TIMERS.add(j);
      LOCK.notifyAll();
      return j.id;
    }
  }

  /** Adds or replaces a quiet periodic job (errors are logged, rate-limited). */
  public static void addPeriodic(String name, long intervalMs, ModTask task) {
    synchronized (LOCK) {
      removePeriodicLocked(name);
      Job j = new Job();
      j.id = nextId++;
      j.label = name;
      j.periodicName = name;
      j.task = task;
      j.quiet = true;
      j.interval = Math.max(20, intervalMs);
      j.due = System.currentTimeMillis() + j.interval;
      TIMERS.add(j);
      LOCK.notifyAll();
    }
  }

  public static void setPeriodicInterval(String name, long intervalMs) {
    synchronized (LOCK) {
      for (int i = 0; i < TIMERS.size(); i++) {
        Job j = (Job) TIMERS.get(i);
        if (name.equals(j.periodicName)) {
          j.interval = Math.max(20, intervalMs);
          long d = System.currentTimeMillis() + j.interval;
          if (j.due > d) j.due = d;
        }
      }
      LOCK.notifyAll();
    }
  }

  public static void removePeriodic(String name) {
    synchronized (LOCK) {
      removePeriodicLocked(name);
    }
  }

  private static void removePeriodicLocked(String name) {
    for (int i = TIMERS.size() - 1; i >= 0; i--) {
      Job j = (Job) TIMERS.get(i);
      if (name != null && name.equals(j.periodicName)) TIMERS.remove(i);
    }
  }

  // ---------------------------------------------------------------- status

  public static int queueLength() {
    synchronized (LOCK) {
      return QUEUE.size();
    }
  }

  /** Label of the task running right now, or null. */
  public static String currentTaskLabel() {
    return currentLabel;
  }

  /** How long the current task has been running (0 if idle). */
  public static long currentTaskMillis() {
    long s = currentStart;
    return currentLabel == null || s == 0 ? 0 : System.currentTimeMillis() - s;
  }

  public static long totalNativeWrites() {
    synchronized (THROTTLE_LOCK) {
      return totalWrites;
    }
  }

  public static long throttledWaits() {
    synchronized (THROTTLE_LOCK) {
      return throttledWaits;
    }
  }

  /** Drops all queued (not yet started) FIFO tasks. Periodic jobs are kept. */
  public static int clearQueue() {
    synchronized (LOCK) {
      int n = QUEUE.size();
      QUEUE.clear();
      return n;
    }
  }

  public static void addListener(Listener l) {
    if (l == null) return;
    synchronized (LISTENERS) {
      if (!LISTENERS.contains(l)) LISTENERS.add(l);
    }
  }

  public static void removeListener(Listener l) {
    synchronized (LISTENERS) {
      LISTENERS.remove(l);
    }
  }

  // ---------------------------------------------------------------- throttle

  /**
   * Must be called before every queued native write (ModNative does this). Sleeps when more than
   * MAX_WRITES_PER_WINDOW writes happened within WINDOW_MS. Any thread but the EDT: the engine takes requests from every thread
   * (a named mutex guards its queue; the game itself writes from Grace's and Trip's), so the scene, stage and ending threads
   * of a Remastered evening may write directly.
   */
  public static void beforeNativeWrite() {
    if (!warnedOffWorker && Thread.currentThread().getName().startsWith("AWT-EventQueue")) { // it may wait below: never in the menu's thread
      warnedOffWorker = true;
      ModLog.warn("engine", "Native write issued in the menu's own thread");
    }
    synchronized (THROTTLE_LOCK) {
      long now = System.currentTimeMillis();
      long oldest = WRITE_TIMES[writeIdx];
      if (oldest != 0 && now - oldest < WINDOW_MS) {
        long wait = WINDOW_MS - (now - oldest);
        throttledWaits++;
        try {
          THROTTLE_LOCK.wait(wait);
        } catch (InterruptedException ignored) {
        }
        now = System.currentTimeMillis();
      }
      WRITE_TIMES[writeIdx] = now;
      writeIdx = (writeIdx + 1) % MAX_WRITES_PER_WINDOW;
      totalWrites++;
    }
  }

  // ---------------------------------------------------------------- worker

  private static void workerLoop(int gen) {
    while (true) {
      Job job = null;
      synchronized (LOCK) {
        if (gen != generation) return;
        long now = System.currentTimeMillis();
        Job timer = null;
        long nextDue = Long.MAX_VALUE;
        for (int i = 0; i < TIMERS.size(); i++) {
          Job t = (Job) TIMERS.get(i);
          if (t.due <= now) {
            if (timer == null || t.due < timer.due) timer = t;
          } else if (t.due < nextDue) {
            nextDue = t.due;
          }
        }
        if (timer != null) {
          if (timer.interval > 0) timer.due = now + timer.interval;
          else TIMERS.remove(timer);
          job = timer;
        } else if (!QUEUE.isEmpty()) {
          job = (Job) QUEUE.removeFirst();
        } else {
          long wait = nextDue == Long.MAX_VALUE ? 1000 : Math.max(1, nextDue - now);
          if (wait > 1000) wait = 1000;
          try {
            LOCK.wait(wait);
          } catch (InterruptedException ignored) {
          }
          continue;
        }
        currentLabel = job.label;
        currentStart = System.currentTimeMillis();
      }
      try {
        runJob(job);
      } catch (Throwable t) {
        // runJob already catches the task's own exceptions; this guards the logging/listener plumbing
        // (e.g. a game exception whose toString() throws, or an Error in ModLog) so the worker never dies.
        try {
          ModLog.error("engine", "Worker recovered from an internal error in '" + job.label + "': " + t.getClass().getName());
        } catch (Throwable ignored) {
        }
      }
      synchronized (LOCK) {
        if (gen != generation) return; // a replacement worker owns the status fields now
        currentLabel = null;
        currentStart = 0;
      }
    }
  }

  private static void runJob(Job job) {
    long start = System.currentTimeMillis();
    if (job.query != null) {
      Object value = null;
      Throwable err = null;
      try {
        value = job.query.query();
      } catch (Throwable t) {
        err = t;
      }
      if (err != null) ModLog.warn("engine", job.label + " failed: " + err);
      if (job.callback != null) {
        try {
          job.callback.done(value, err);
        } catch (Throwable t) {
          ModLog.warn("engine", job.label + " callback threw: " + t);
        }
      }
      return;
    }
    String text;
    Throwable err = null;
    try {
      text = job.task.run();
    } catch (Throwable t) {
      err = t;
      text = "failed: " + t;
    }
    long end = System.currentTimeMillis();
    if (job.quiet) {
      if (err != null) logQuietError(job, err);
      else if (job.periodicName != null) {
        synchronized (LAST_QUIET_ERROR) {
          LAST_QUIET_ERROR.remove(job.periodicName);
        }
      }
      if (err == null) return;
    } else {
      if (err != null) ModLog.error(job.label, text);
      else if (looksLikeProblem(text)) ModLog.warn(job.label, text);
      else ModLog.info(job.label, text == null ? "done" : text);
    }
    Result r = new Result(job.id, job.label, text, err, start, end);
    Object[] ls;
    synchronized (LISTENERS) {
      ls = LISTENERS.toArray();
    }
    for (int i = 0; i < ls.length; i++) {
      try {
        ((Listener) ls[i]).taskDone(r);
      } catch (Throwable t) {
        // never let a UI listener kill the worker
      }
    }
  }

  /** Heuristic used for log levels: refusals and failures returned as text are logged as WARN. */
  public static boolean looksLikeProblem(String text) {
    if (text == null) return false;
    String t = text.toLowerCase();
    return t.startsWith("refused") || t.startsWith("not ") || t.indexOf("failed") >= 0 || t.startsWith("scene not live")
        || t.indexOf("not ready") >= 0 || t.indexOf("did not stick") >= 0 || t.indexOf(" not as expected") >= 0
        || t.indexOf("timed out") >= 0 || t.startsWith("no ") || t.indexOf("error") >= 0 || t.indexOf(" yet") >= 0;
  }

  private static void logQuietError(Job job, Throwable err) {
    String key = job.periodicName != null ? job.periodicName : job.label;
    String msg = String.valueOf(err);
    long now = System.currentTimeMillis();
    synchronized (LAST_QUIET_ERROR) {
      Object[] last = (Object[]) LAST_QUIET_ERROR.get(key);
      if (last != null && msg.equals(last[0]) && now - ((Long) last[1]).longValue() < 30000) return;
      LAST_QUIET_ERROR.put(key, new Object[] { msg, new Long(now) });
    }
    ModLog.warn(key, "failed: " + msg);
  }

  // ---------------------------------------------------------------- watchdog

  private static void watchdogLoop() {
    while (true) {
      try {
        Thread.sleep(1000);
      } catch (InterruptedException ignored) {
      }
      try {
        String label = currentLabel;
        long s = currentStart;
        if (label != null && s != 0 && System.currentTimeMillis() - s > STALL_MS) {
          synchronized (LOCK) {
            if (currentLabel == null || currentStart != s) continue;
            if (restarts >= MAX_RESTARTS) {
              continue;
            }
            restarts++;
            ModLog.error("engine", "Worker stalled for " + (STALL_MS / 1000) + "s in '" + label
                + "'; starting replacement worker (" + restarts + "/" + MAX_RESTARTS + ")");
            currentLabel = null;
            currentStart = 0;
            startWorkerLocked();
          }
        }
      } catch (Throwable ignored) {
      }
    }
  }
}
