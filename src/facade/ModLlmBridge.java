package facade;

import java.io.BufferedReader;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Iterator;
import java.util.StringTokenizer;

/**
 * Bridge to the AI sidecar (util/mod/llm/facade_llm.py, protocol: notes/llm_integration.md section 4).
 * Same lifecycle pattern as OverlayBridge: one child process, a reader thread for stdout, a drain thread for stderr
 * (the sidecar never writes there; anything that arrives is logged as a warning), commands written to stdin.
 *
 * Requests (id > 0) live in a table until their END (or until finish()/cancel()): every reply line with that id is
 * passed to the request's Handler on the reader thread, and a timer thread enforces the per-request deadline by
 * synthesising "END id fallback deadline <ms> -" (and sending CANCEL). If the helper dies, every pending request
 * receives "END id fallback helper-exit". Handlers must be fast and must not block (ModAi posts them to its own thread).
 *
 * Parent PID: Java 1.4 has no API for the JVM's own process id, so "--parent-pid 0" is passed. The sidecar then relies
 * on stdin EOF (the pipe closes when the JVM dies) and may use os.getppid() itself; Java also destroys the process in a
 * shutdown hook.
 *
 * Command: util/mod/llm/venv/Scripts/pythonw.exe -u facade_llm.py --parent-pid 0 (cwd util/mod/llm), or
 * -Dfacade.llmCmd=exe|arg|arg (pipe separated) with -Dfacade.llmDir=dir for tests.
 * Java 1.4 compatible, no game classes.
 */
public final class ModLlmBridge {

  /** Receives every reply line of one request (type = DA, NLUX, END, LINE, SAY, MOUTH, PLAYING, DONE, ...). */
  public interface Handler {
    /** @param args the text after "TYPE id " ("" if none) */
    void message(Request r, String type, String args);
  }

  /** Receives control lines (id 0): READY, OK, STATUS, PONG, ERR, LOG, plus EXIT when the helper is gone. */
  public interface Listener {
    void control(String type, String args);
  }

  /** One pending request. */
  public static final class Request {
    public final int id;
    public final String op;
    public final long sentAt;
    final Handler handler;
    volatile long deadlineAt;
    /** Keep the entry after END (generated ANSWER: PLAYING/DONE may follow); remove with finish(). */
    final boolean keepOpen;
    volatile boolean doneSeen;
    private boolean ended;
    private String endStatus = "";
    private String endReason = "";
    private long endModelMs = -1;
    private String endModel = "";
    private long endAt;
    private final ArrayList lines = new ArrayList();

    Request(int id, String op, long deadlineMs, Handler h, boolean keepOpen) {
      this.id = id;
      this.op = op;
      this.sentAt = System.currentTimeMillis();
      this.deadlineAt = deadlineMs > 0 ? sentAt + deadlineMs : 0;
      this.handler = h;
      this.keepOpen = keepOpen;
    }

    synchronized void line(String l) {
      if (lines.size() < 500) lines.add(l);
    }

    /** Copy of every line received for this request (including the synthesised END). */
    public synchronized String[] lines() {
      return (String[]) lines.toArray(new String[lines.size()]);
    }

    /** Marks the request ended; false if it already was (exactly one caller delivers END). */
    synchronized boolean end(String args) {
      if (ended) return false;
      ended = true;
      endAt = System.currentTimeMillis();
      StringTokenizer st = new StringTokenizer(args == null ? "" : args, " ");
      endStatus = st.hasMoreTokens() ? st.nextToken() : "fallback";
      if (!"ok".equals(endStatus) && !"none".equals(endStatus) && st.hasMoreTokens()) endReason = st.nextToken();
      if (st.hasMoreTokens()) {
        try {
          endModelMs = Long.parseLong(st.nextToken());
        } catch (NumberFormatException ignored) {
        }
      }
      if (st.hasMoreTokens()) endModel = st.nextToken();
      notifyAll();
      return true;
    }

    public synchronized boolean ended() {
      return ended;
    }

    /** "ok", "none", "fallback" ("" before END). */
    public synchronized String endStatus() {
      return endStatus;
    }

    /** timeout, refusal, invalid, error, disabled, deadline, helper-exit, cancelled... ("" for ok/none). */
    public synchronized String endReason() {
      return endReason;
    }

    /** Model latency reported by the sidecar (-1 unknown). */
    public synchronized long endModelMs() {
      return endModelMs;
    }

    public synchronized String endModel() {
      return endModel;
    }

    /** Wall time from send to END as measured by Java (-1 before END). */
    public synchronized long elapsedMs() {
      return ended ? endAt - sentAt : -1;
    }

    /** Waits up to timeoutMs for END. Never call on the EDT or a game thread. */
    public synchronized boolean awaitEnd(long timeoutMs) {
      long until = System.currentTimeMillis() + timeoutMs;
      while (!ended) {
        long left = until - System.currentTimeMillis();
        if (left <= 0) return false;
        try {
          wait(left);
        } catch (InterruptedException e) {
          return ended;
        }
      }
      return true;
    }

    long elapsedSoFar() {
      return System.currentTimeMillis() - sentAt;
    }

    /** Pushes the deadline to now + ms (0 = no deadline). */
    public void extendDeadline(long ms) {
      deadlineAt = ms > 0 ? System.currentTimeMillis() + ms : 0;
    }
  }

  // =====================================================================================

  public static final int PROTOCOL = 1;
  private static volatile String lastStartError = "";

  private final Process process;
  private final Writer stdin;
  private final Listener listener;
  private final HashMap pending = new HashMap(); // Integer -> Request
  private int nextId = 1;
  private volatile boolean alive = true;
  private volatile boolean closing;
  private volatile boolean ready;
  private volatile int protocol = -1;
  private volatile HashMap readyInfo = new HashMap();
  private volatile HashMap statusInfo = new HashMap();
  private final long startedAt = System.currentTimeMillis();
  private volatile long readyAt;
  private volatile int exitCode = Integer.MIN_VALUE;
  private Thread shutdownHook;

  private ModLlmBridge(Process p, Listener l) throws IOException {
    this.process = p;
    this.stdin = new OutputStreamWriter(p.getOutputStream(), "UTF-8");
    this.listener = l;
  }

  // =====================================================================================
  // locating and starting
  // =====================================================================================

  /** util/mod (user.dir/../../mod, the game's working directory is util/sources/facade). */
  static File modDir() {
    String sep = File.separator;
    File f = new File(System.getProperty("user.dir"), ".." + sep + ".." + sep + "mod");
    try {
      return f.getCanonicalFile();
    } catch (IOException e) {
      return f;
    }
  }

  /** The sidecar's working directory (util/mod/llm or -Dfacade.llmDir). */
  public static File helperDir() {
    String d = System.getProperty("facade.llmDir");
    if (d != null && d.length() > 0) return new File(d);
    return new File(modDir(), "llm");
  }

  /** Test override: -Dfacade.llmCmd or the setting ai.helper.cmd ("exe|arg|arg"). */
  private static String testCommand() {
    String c = System.getProperty("facade.llmCmd");
    return c != null && c.trim().length() > 0 ? c : ModSettings.get("ai.helper.cmd", "");
  }

  /** The command line, or null when the helper is not installed (lastStartError explains). */
  public static String[] command() {
    String cmd = testCommand();
    if (cmd != null && cmd.trim().length() > 0) {
      StringTokenizer st = new StringTokenizer(cmd, "|");
      String[] out = new String[st.countTokens()];
      for (int i = 0; i < out.length; i++) out[i] = st.nextToken().trim();
      return out;
    }
    File dir = helperDir();
    String sep = File.separator;
    File exe = new File(dir, "venv" + sep + "Scripts" + sep + "pythonw.exe");
    File script = new File(dir, "facade_llm.py");
    if (!exe.isFile() || !script.isFile()) {
      lastStartError = "AI helper not installed (see Status in the launcher)";
      return null;
    }
    return new String[] { exe.getPath(), "-u", "facade_llm.py", "--parent-pid", "0" };
  }

  /** True when the helper files exist (or a test command is configured). */
  public static boolean installed() {
    String cmd = testCommand();
    if (cmd != null && cmd.trim().length() > 0) return true;
    File dir = helperDir();
    String sep = File.separator;
    return new File(dir, "venv" + sep + "Scripts" + sep + "pythonw.exe").isFile() && new File(dir, "facade_llm.py").isFile();
  }

  /** Why the last start() returned null. */
  public static String lastStartError() {
    return lastStartError;
  }

  /** Starts the helper. Returns null (see lastStartError) when it is missing or cannot start. Any thread but the EDT. */
  public static ModLlmBridge start(Listener l) {
    String[] cmd = command();
    if (cmd == null) return null;
    File dir = helperDir();
    try {
      Process p = Runtime.getRuntime().exec(cmd, null, dir.isDirectory() ? dir : null);
      ModLlmBridge b = new ModLlmBridge(p, l);
      b.startThreads();
      lastStartError = "";
      return b;
    } catch (Throwable t) {
      lastStartError = "Cannot start the AI helper: " + t;
      return null;
    }
  }

  private void startThreads() {
    Thread r = new Thread("FacadeMod-llm-reader") {
      public void run() {
        readLoop();
      }
    };
    r.setDaemon(true);
    r.start();
    Thread e = new Thread("FacadeMod-llm-stderr") {
      public void run() {
        drainStderr();
      }
    };
    e.setDaemon(true);
    e.start();
    Thread t = new Thread("FacadeMod-llm-timer") {
      public void run() {
        timerLoop();
      }
    };
    t.setDaemon(true);
    t.start();
    try {
      shutdownHook = new Thread("FacadeMod-llm-shutdown") {
        public void run() {
          sayGoodbye();
        }
      };
      Runtime.getRuntime().addShutdownHook(shutdownHook);
    } catch (Throwable ignored) {
      shutdownHook = null;
    }
  }

  // =====================================================================================
  // reading
  // =====================================================================================

  private void readLoop() {
    try {
      BufferedReader r = new BufferedReader(new InputStreamReader(process.getInputStream(), "UTF-8"));
      String line;
      while ((line = r.readLine()) != null) {
        try {
          if (line.length() > 0) dispatch(line);
        } catch (Throwable t) {
          safeLog(ModLog.WARN, "Bad line from the AI helper (" + t + "): " + clip(line, 120));
        }
      }
    } catch (Throwable e) {
      // helper gone
    } finally {
      alive = false;
      ready = false;
      try {
        exitCode = waitExit(2000);
      } catch (Throwable ignored) {
      }
      failAll("helper-exit");
      fireControl("EXIT", exitCode == Integer.MIN_VALUE ? "" : String.valueOf(exitCode));
      removeHook();
    }
  }

  private void drainStderr() {
    try {
      InputStream in = process.getErrorStream();
      byte[] buf = new byte[1024];
      int n, logged = 0;
      while ((n = in.read(buf)) > 0) {
        if (logged < 20) {
          logged++;
          safeLog(ModLog.WARN, "AI helper stderr: " + clip(new String(buf, 0, n, "UTF-8").trim(), 300));
        }
      }
    } catch (Throwable ignored) {
    }
  }

  /** Parses one line and routes it. Package-private for tests. */
  void dispatch(String line) {
    int sp = line.indexOf(' ');
    String type = sp < 0 ? line : line.substring(0, sp);
    String rest = sp < 0 ? "" : line.substring(sp + 1);
    if (type.equals("LOG")) {
      int s2 = rest.indexOf(' ');
      String lvl = s2 < 0 ? rest : rest.substring(0, s2);
      String text = s2 < 0 ? "" : rest.substring(s2 + 1);
      int level = "error".equalsIgnoreCase(lvl) ? ModLog.ERROR : ("warn".equalsIgnoreCase(lvl) ? ModLog.WARN : ModLog.INFO);
      // sidecar errors are not mod errors: report them as warnings in the mod log
      safeLog(level == ModLog.ERROR ? ModLog.WARN : level, text);
      fireControl("LOG", rest);
      return;
    }
    int s2 = rest.indexOf(' ');
    String idText = s2 < 0 ? rest : rest.substring(0, s2);
    String args = s2 < 0 ? "" : rest.substring(s2 + 1);
    int id;
    try {
      id = Integer.parseInt(idText);
    } catch (NumberFormatException e) {
      fireControl(type, rest); // unknown shape: let the listener decide (it ignores unknown types)
      return;
    }
    if (ModScene.handle(type, id, args)) return; // story engine messages (notes/remaster_spec.md)
    if (id == 0) {
      if (type.equals("READY")) {
        StringTokenizer st = new StringTokenizer(args, " ");
        int proto = -1;
        if (st.hasMoreTokens()) {
          try {
            proto = Integer.parseInt(st.nextToken());
          } catch (NumberFormatException ignored) {
          }
        }
        protocol = proto;
        readyInfo = parseKeyValues(args);
        ready = true;
        readyAt = System.currentTimeMillis();
        if (proto != PROTOCOL) safeLog(ModLog.WARN, "AI helper speaks protocol " + proto + ", the mod expects " + PROTOCOL);
      } else if (type.equals("STATUS")) {
        statusInfo = parseKeyValues(args);
      }
      fireControl(type, args);
      return;
    }
    Request r;
    synchronized (pending) {
      r = (Request) pending.get(new Integer(id));
    }
    if (r == null) return; // cancelled, finished or timed out: late lines are dropped
    r.line(line);
    if (type.equals("ERR")) {
      deliver(r, type, args);
      endRequest(r, "fallback error " + (r.elapsedSoFar()) + " -", true);
      return;
    }
    if (type.equals("END")) {
      endRequest(r, args, false);
      return;
    }
    if (type.equals("DONE")) r.doneSeen = true;
    deliver(r, type, args);
    if (type.equals("DONE") && r.keepOpen && r.ended()) remove(r);
  }

  private void endRequest(Request r, String args, boolean synthesised) {
    if (r.ended()) {
      if (!r.keepOpen) remove(r);
      return;
    }
    if (synthesised) r.line("END " + r.id + " " + args);
    if (!r.end(args)) return;
    if (!r.keepOpen || !"ok".equals(r.endStatus()) || r.doneSeen) remove(r);
    deliver(r, "END", args);
  }

  private void deliver(Request r, String type, String args) {
    if (r.handler == null) return;
    try {
      r.handler.message(r, type, args);
    } catch (Throwable t) {
      safeLog(ModLog.WARN, "AI request handler threw: " + t);
    }
  }

  private void remove(Request r) {
    synchronized (pending) {
      pending.remove(new Integer(r.id));
    }
  }

  private void fireControl(String type, String args) {
    if (listener == null) return;
    try {
      listener.control(type, args);
    } catch (Throwable t) {
      safeLog(ModLog.WARN, "AI control listener threw: " + t);
    }
  }

  /** key=value tokens; a token without '=' continues the previous value (voice names contain spaces). */
  public static HashMap parseKeyValues(String args) {
    HashMap m = new HashMap();
    StringTokenizer st = new StringTokenizer(args == null ? "" : args, " ");
    String lastKey = null;
    while (st.hasMoreTokens()) {
      String t = st.nextToken();
      int eq = t.indexOf('=');
      if (eq > 0) {
        lastKey = t.substring(0, eq);
        m.put(lastKey, t.substring(eq + 1));
      } else if (lastKey != null) {
        m.put(lastKey, m.get(lastKey) + " " + t);
      }
    }
    return m;
  }

  // =====================================================================================
  // deadlines
  // =====================================================================================

  private void timerLoop() {
    while (alive) {
      try {
        Thread.sleep(25);
      } catch (InterruptedException ignored) {
      }
      long now = System.currentTimeMillis();
      ArrayList expired = new ArrayList();
      synchronized (pending) {
        Iterator it = pending.values().iterator();
        while (it.hasNext()) {
          Request r = (Request) it.next();
          if (r.deadlineAt > 0 && now >= r.deadlineAt) expired.add(r);
        }
      }
      for (int i = 0; i < expired.size(); i++) {
        Request r = (Request) expired.get(i);
        send("CANCEL " + r.id + " {}");
        remove(r);
        if (r.end("fallback deadline " + (now - r.sentAt) + " -")) {
          r.line("END " + r.id + " fallback deadline");
          deliver(r, "END", "fallback deadline " + (now - r.sentAt) + " -");
        } else {
          deliver(r, "DONE", ""); // kept open after END ok but DONE never came: let the handler clean up
        }
      }
    }
  }

  private void failAll(String reason) {
    ArrayList all;
    synchronized (pending) {
      all = new ArrayList(pending.values());
      pending.clear();
    }
    for (int i = 0; i < all.size(); i++) {
      Request r = (Request) all.get(i);
      String args = "fallback " + reason + " " + r.elapsedSoFar() + " -";
      if (!r.end(args)) {
        deliver(r, "DONE", ""); // a kept-open request waiting for DONE: let the handler clean up
        continue;
      }
      r.line("END " + r.id + " " + args);
      deliver(r, "END", args);
    }
  }

  // =====================================================================================
  // sending
  // =====================================================================================

  /** Writes one line. Safe from any thread except the EDT (a full pipe would block). */
  public boolean send(String line) {
    if (!alive) return false;
    synchronized (stdin) {
      try {
        stdin.write(line);
        stdin.write('\n');
        stdin.flush();
        return true;
      } catch (IOException e) {
        alive = false;
        return false;
      }
    }
  }

  /** Control message with id 0 ("CONFIG", "STATUS", "PING", "BYE"). */
  public boolean control(String op, String json) {
    return send(op + " 0 " + (json == null || json.length() == 0 ? "{}" : json));
  }

  /**
   * Sends a request. deadlineMs > 0: synthesised "END id fallback deadline" when nothing ended it in time.
   * Returns the Request (already ended with "fallback helper-exit" when the helper is gone).
   */
  public Request request(String op, String json, long deadlineMs, Handler h, boolean keepOpen) {
    int id;
    synchronized (pending) {
      id = nextId++;
      if (nextId > 1000000000) nextId = 1;
    }
    Request r = new Request(id, op, deadlineMs, h, keepOpen);
    synchronized (pending) {
      pending.put(new Integer(id), r);
    }
    if (!send(op + " " + id + " " + (json == null ? "{}" : json))) {
      remove(r);
      if (r.end("fallback helper-exit 0 -")) deliver(r, "END", "fallback helper-exit 0 -");
    }
    return r;
  }

  /** Drops a pending request and tells the sidecar (no END is delivered). */
  public void cancel(int id) {
    Request r;
    synchronized (pending) {
      r = (Request) pending.remove(new Integer(id));
    }
    if (r != null) {
      send("CANCEL " + id + " {}");
      r.end("fallback cancelled 0 -");
    }
  }

  /** Removes a kept-open request without telling the sidecar. */
  public void finish(int id) {
    synchronized (pending) {
      pending.remove(new Integer(id));
    }
  }

  public void ping() {
    control("PING", "{}");
  }

  public int pendingCount() {
    synchronized (pending) {
      return pending.size();
    }
  }

  // =====================================================================================
  // state
  // =====================================================================================

  public boolean isAlive() {
    return alive;
  }

  public boolean isReady() {
    return ready && alive;
  }

  public int protocol() {
    return protocol;
  }

  /** key=value pairs of the READY line (provider, auth, corpus, tts). */
  public HashMap readyInfo() {
    return readyInfo;
  }

  /** key=value pairs of the last STATUS line (provider, auth, model, corpus, tts, voices, lastError). */
  public HashMap statusInfo() {
    return statusInfo;
  }

  public long startedAt() {
    return startedAt;
  }

  /** ms from start to READY, -1 before READY. */
  public long readyDelay() {
    return readyAt == 0 ? -1 : readyAt - startedAt;
  }

  /** Exit code once the helper exited (Integer.MIN_VALUE before / unknown). */
  public int exitCode() {
    return exitCode;
  }

  /**
   * Polite shutdown: BYE, close stdin (EOF), wait up to waitMs for the exit, then destroy. Blocks up to waitMs:
   * never call on the EDT or a game thread. Returns true if the process exited by itself.
   */
  public boolean close(long waitMs) {
    closing = true;
    if (alive) control("BYE", "{}");
    try {
      synchronized (stdin) {
        stdin.close();
      }
    } catch (Throwable ignored) {
    }
    int code = waitExit(waitMs);
    boolean clean = code != Integer.MIN_VALUE;
    if (!clean) {
      try {
        process.destroy();
      } catch (Throwable ignored) {
      }
      code = waitExit(2000);
    }
    exitCode = code;
    alive = false;
    removeHook();
    return clean;
  }

  /** Shutdown hook: BYE and up to 2.5 s, so that the helper can write the transcript, then the end. */
  private void sayGoodbye() {
    try {
      if (alive && !closing) {
        Thread t = new Thread("FacadeMod-llm-bye") { // a full pipe must not hold up the exit
          public void run() {
            control("BYE", "{}");
            try {
              stdin.close();
            } catch (Throwable ignored) {
            }
          }
        };
        t.setDaemon(true);
        t.start();
        waitExit(2500);
      }
    } catch (Throwable ignored) {
    }
    try {
      process.destroy();
    } catch (Throwable ignored) {
    }
  }

  /** Kills the process at once (no BYE). */
  public void destroy() {
    closing = true;
    alive = false;
    try {
      process.destroy();
    } catch (Throwable ignored) {
    }
  }

  public boolean isClosing() {
    return closing;
  }

  /** Polls exitValue() for up to ms; Integer.MIN_VALUE if still running. */
  private int waitExit(long ms) {
    long until = System.currentTimeMillis() + ms;
    while (true) {
      try {
        return process.exitValue();
      } catch (IllegalThreadStateException e) {
        if (System.currentTimeMillis() >= until) return Integer.MIN_VALUE;
        try {
          Thread.sleep(20);
        } catch (InterruptedException ie) {
          return Integer.MIN_VALUE;
        }
      }
    }
  }

  private void removeHook() {
    Thread h = shutdownHook;
    shutdownHook = null;
    if (h == null) return;
    try {
      Runtime.getRuntime().removeShutdownHook(h);
    } catch (Throwable ignored) {
      // the JVM is already shutting down
    }
  }

  private static void safeLog(int level, String msg) {
    try {
      ModLog.log(level, "ai-helper", msg);
    } catch (Throwable ignored) {
    }
  }

  static String clip(String s, int n) {
    if (s == null) return "";
    return s.length() <= n ? s : s.substring(0, n) + "...";
  }

  // =====================================================================================
  // JSON builder (ASCII output; non-ASCII is escaped as \\uXXXX)
  // =====================================================================================

  /** Tiny JSON writer: new Json().obj().key("a").val(1).key("b").str("x").end().toString(). */
  public static final class Json {
    private final StringBuffer sb = new StringBuffer(256);
    private boolean[] comma = new boolean[16];
    private int depth;
    private boolean afterKey;

    private void pre() {
      if (afterKey) {
        afterKey = false;
        return;
      }
      if (depth > 0) {
        if (comma[depth]) sb.append(',');
        comma[depth] = true;
      }
    }

    private void push() {
      depth++;
      if (depth >= comma.length) {
        boolean[] n = new boolean[comma.length * 2];
        System.arraycopy(comma, 0, n, 0, comma.length);
        comma = n;
      }
      comma[depth] = false;
    }

    public Json obj() {
      pre();
      sb.append('{');
      push();
      return this;
    }

    public Json arr() {
      pre();
      sb.append('[');
      push();
      return this;
    }

    public Json end() {
      return close('}');
    }

    public Json endArr() {
      return close(']');
    }

    private Json close(char c) {
      if (depth > 0) depth--;
      sb.append(c);
      return this;
    }

    public Json key(String k) {
      pre();
      quote(sb, k);
      sb.append(':');
      afterKey = true;
      return this;
    }

    public Json str(String v) {
      pre();
      if (v == null) sb.append("null");
      else quote(sb, v);
      return this;
    }

    public Json val(long v) {
      pre();
      sb.append(v);
      return this;
    }

    public Json val(double v) {
      pre();
      if (Double.isNaN(v) || Double.isInfinite(v)) sb.append("null");
      else if (v == Math.rint(v) && Math.abs(v) < 1e15) sb.append((long) v).append(".0");
      else sb.append(v);
      return this;
    }

    public Json val(boolean v) {
      pre();
      sb.append(v ? "true" : "false");
      return this;
    }

    /** Inserts pre-built JSON. */
    public Json raw(String json) {
      pre();
      sb.append(json == null ? "null" : json);
      return this;
    }

    public Json kv(String k, String v) {
      return key(k).str(v);
    }

    public Json kv(String k, long v) {
      return key(k).val(v);
    }

    public Json kv(String k, double v) {
      return key(k).val(v);
    }

    public Json kv(String k, boolean v) {
      return key(k).val(v);
    }

    public String toString() {
      return sb.toString();
    }

    /** Appends s as a JSON string literal. */
    public static void quote(StringBuffer out, String s) {
      out.append('"');
      for (int i = 0; i < s.length(); i++) {
        char c = s.charAt(i);
        switch (c) {
          case '"': out.append("\\\""); break;
          case '\\': out.append("\\\\"); break;
          case '\n': out.append("\\n"); break;
          case '\r': out.append("\\r"); break;
          case '\t': out.append("\\t"); break;
          case '\b': out.append("\\b"); break;
          case '\f': out.append("\\f"); break;
          default:
            if (c < 0x20 || c > 0x7e) {
              String h = Integer.toHexString(c);
              out.append("\\u");
              for (int k = h.length(); k < 4; k++) out.append('0');
              out.append(h);
            } else {
              out.append(c);
            }
        }
      }
      out.append('"');
    }

    public static String quote(String s) {
      StringBuffer b = new StringBuffer(s == null ? 4 : s.length() + 8);
      if (s == null) return "null";
      quote(b, s);
      return b.toString();
    }
  }
}
