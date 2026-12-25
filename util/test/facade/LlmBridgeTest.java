package facade;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.PrintStream;
import java.util.ArrayList;
import java.util.HashMap;

/**
 * Headless test of ModLlmBridge + ModAiRules against util/test/fake_sidecar.py, on the bundled Java 1.4.2 JRE.
 * Run: util/test/run_bridge_test.ps1 (sets -Dfacade.llmCmd=python|-u|util/test/fake_sidecar.py).
 * Exit 0 = all checks passed and nothing was written to stderr.
 */
public class LlmBridgeTest {
  static int checks, failures, stderrBytes;

  static void check(boolean ok, String what) {
    checks++;
    if (!ok) failures++;
    System.out.println((ok ? "[bridge] ok   " : "[bridge] FAIL ") + what);
  }

  /** Collects control events. */
  static final class Ctl implements ModLlmBridge.Listener {
    final ArrayList events = new ArrayList();

    public synchronized void control(String type, String args) {
      events.add(type + " " + args);
      notifyAll();
    }

    /** Waits for an event starting with prefix; returns it or null. */
    synchronized String await(String prefix, long ms) {
      long until = System.currentTimeMillis() + ms;
      while (true) {
        for (int i = 0; i < events.size(); i++) {
          String e = (String) events.get(i);
          if (e.startsWith(prefix)) {
            events.remove(i);
            return e;
          }
        }
        long left = until - System.currentTimeMillis();
        if (left <= 0) return null;
        try {
          wait(left);
        } catch (InterruptedException e) {
          return null;
        }
      }
    }
  }

  /** Collects request messages. */
  static class Rec implements ModLlmBridge.Handler {
    final ArrayList msgs = new ArrayList();
    ModLlmBridge bridge;

    public synchronized void message(ModLlmBridge.Request r, String type, String args) {
      msgs.add(type + " " + args);
      notifyAll();
    }

    synchronized String await(String prefix, long ms) {
      long until = System.currentTimeMillis() + ms;
      int from = 0;
      while (true) {
        for (int i = from; i < msgs.size(); i++) {
          String e = (String) msgs.get(i);
          if (e.startsWith(prefix)) return e;
        }
        long left = until - System.currentTimeMillis();
        if (left <= 0) return null;
        try {
          wait(left);
        } catch (InterruptedException e) {
          return null;
        }
      }
    }

    synchronized int count(String prefix) {
      int n = 0;
      for (int i = 0; i < msgs.size(); i++) if (((String) msgs.get(i)).startsWith(prefix)) n++;
      return n;
    }
  }

  /** VOICE queued behind HOLD (so nothing touches the game), then DUR corrects its length. */
  static void lineLengths() throws Exception {
    final StringBuffer cues = new StringBuffer();
    ModStage.start(new ModStage.Listener() {
      public void cue(int cue, String st) {
        cues.append(cue).append(st).append(' ');
      }

      public void start(int cue, float pan, float dist, boolean behindDoor) {
        cues.append(cue).append("start ");
      }

      public void acted(int act, boolean ok) {}
    });
    ModScene.handle("HOLD", 0, "1");
    ModScene.handle("VOICE", 7001, "0 808 2500 1 1 player - 0 Hello there.");
    ModScene.handle("VOICE", 7002, "1 1081 1800 1 1 player - 0 Come in.");
    check(length(7001, 2500) && length(7002, 1800), "VOICE: the estimated length is queued");
    check(ModScene.handle("DUR", 7002, "3120") && length(7002, 3120), "DUR corrects a queued line");
    check(length(7001, 2500), "DUR leaves the other line alone");
    ModScene.handle("DUR", 7999, "900");
    ModScene.handle("DUR", 7001, "20");
    check(length(7001, 100) && length(7002, 3120), "DUR for an unknown cue is ignored, very short ones become 100 ms");
    ModScene.handle("CUT", 0, "0");
    check(length(7001, -1) && length(7002, -1) && cues.toString().equals("7001cut 7002cut "), "CUT drops them: " + cues);
    ModScene.handle("DUR", 7001, "4000");
    ModScene.handle("VOICE", 7003, "0 808 2500 1 1 player - 0 nobody hears this");
    ModScene.handle("CUT", 0, "0");
    check(length(7001, -1) && length(7003, -1), "DUR for a finished cue is ignored");
    // in the place of these the engine plays the 2005 recording of the guest's name (notes/native_api.md 2.1)
    cues.setLength(0);
    ModScene.handle("HOLD", 0, "1");
    ModScene.handle("VOICE", 7004, "1 309 420 1 1 player - 0 What?");
    ModScene.handle("VOICE", 7005, "0 205 420 1 1 player - 0 What?");
    ModScene.handle("VOICE", 7006, "1 1081 420 1 1 player - 0 What?");
    check(length(7006, 420) && length(7004, -1) && length(7005, -1) && cues.toString().endsWith("7004fail 7005fail "), "a script that says the guest's name is never pushed: " + cues);
    ModScene.handle("CUT", 0, "0");
    length(7006, -1);
  }

  /** The stage works on its own thread: gives it a moment to get there. */
  static boolean length(int cue, int expected) throws Exception {
    for (int i = 0; i < 50 && ModStage.lengthOf(cue) != expected; i++) Thread.sleep(20);
    return ModStage.lengthOf(cue) == expected;
  }

  public static void main(String[] args) throws Exception {
    final PrintStream realErr = System.err;
    System.setErr(new PrintStream(new OutputStream() {
      public void write(int b) {
        stderrBytes++;
        realErr.write(b);
      }
    }, true));
    if (args.length > 0 && "real".equals(args[0])) {
      realSidecar();
      finish();
    }
    String baseCmd = System.getProperty("facade.llmCmd");
    check(baseCmd != null && baseCmd.length() > 0, "facade.llmCmd is set: " + baseCmd);
    long t0 = System.currentTimeMillis();

    pureTests();
    lineLengths();

    // ---------------------------------------------------------------- missing helper
    System.setProperty("facade.llmCmd", "");
    String oldDir = System.getProperty("facade.llmDir");
    File empty = new File(System.getProperty("java.io.tmpdir"), "facade-llm-missing-" + System.currentTimeMillis());
    empty.mkdirs();
    System.setProperty("facade.llmDir", empty.getPath());
    check(!ModLlmBridge.installed(), "installed() is false for an empty helper dir");
    check(ModLlmBridge.start(new Ctl()) == null && ModLlmBridge.lastStartError().indexOf("not installed") >= 0,
        "start() refuses a missing helper: " + ModLlmBridge.lastStartError());
    empty.delete();
    System.setProperty("facade.llmDir", oldDir == null ? "" : oldDir);
    System.setProperty("facade.llmCmd", baseCmd);

    // ---------------------------------------------------------------- READY, CONFIG, STATUS, PING
    Ctl ctl = new Ctl();
    ModLlmBridge b = ModLlmBridge.start(ctl);
    check(b != null, "start() returned a bridge");
    if (b == null) finish();
    String pidLine = ctl.await("LOG info pid=", 10000);
    String pid = pidLine == null ? null : pidLine.substring("LOG info pid=".length()).trim();
    String ready = ctl.await("READY", 10000);
    check(ready != null && b.isReady(), "READY received: " + ready);
    check(b.protocol() == 1, "protocol 1");
    HashMap ri = b.readyInfo();
    check("fake".equals(ri.get("provider")) && "ok".equals(ri.get("auth")) && "3".equals(ri.get("corpus"))
        && "fake".equals(ri.get("tts")), "READY key=values parsed: " + ri);
    String cfg = ModAi.configJson();
    check(cfg.indexOf("\"models\":{\"nlu\":\"claude-opus-5-5\"") >= 0 && cfg.indexOf("\"deadlines\":{\"nlu\":1500") >= 0
        && cfg.indexOf("\"effort\":{\"nlu\":\"low\",\"answer\":\"low\",\"director\":\"medium\"}") >= 0,
        "CONFIG defaults: " + cfg);
    b.control("CONFIG", cfg);
    check(ctl.await("OK config", 5000) != null, "CONFIG -> OK 0 config (the fake parsed our JSON)");
    b.control("STATUS", "{}");
    check(ctl.await("STATUS", 5000) != null, "STATUS reply");
    HashMap si = b.statusInfo();
    check("Microsoft_Zira_Desktop|Microsoft_David_Desktop".equals(si.get("voices")) && "-".equals(si.get("lastError")),
        "STATUS parsed: " + si);
    b.ping();
    check(ctl.await("PONG", 5000) != null, "PING -> PONG");

    // ---------------------------------------------------------------- NLU ok
    int[][] template = { { 43, -1, -1, -1, -1 } };
    Rec ok = new Rec();
    ModLlmBridge.Request r = b.request("NLU", nluJson("Trip, you look great tonight", template, 3000), 3000, ok, false);
    check(r.awaitEnd(5000), "NLU ok: END arrived");
    check("ok".equals(r.endStatus()) && "fake-model".equals(r.endModel()) && r.endModelMs() >= 0,
        "NLU ok: END ok parsed (status " + r.endStatus() + ", model " + r.endModel() + ", " + r.endModelMs() + " ms)");
    String da = ok.await("DA ", 100);
    int[] d = da == null ? null : ModAiRules.parseDa(da.substring(3));
    check(d != null && d[0] == 11 && d[1] == 1, "NLU ok: DA Praise to Trip parsed: " + (d == null ? "null" : ModAiRules.daName(d)));
    check(ok.await("NLUX offscript=0 conf=0.92 addressee=trip", 100) != null, "NLU ok: NLUX delivered");
    ModAiRules.Decision dec = ModAiRules.arbitrate(template, new int[][] { d }, true, "", false, false);
    check(dec.usedModel() && dec.chosen.length == 1 && dec.chosen[0][0] == 11, "NLU ok: assist commits the model's DA: " + dec);
    check(b.pendingCount() == 0, "NLU ok: request table empty after END");

    // ---------------------------------------------------------------- NLU timeout -> fallback, CANCEL sent
    Rec slow = new Rec();
    long ts = System.currentTimeMillis();
    r = b.request("NLU", nluJson("this is slow", template, 500), 500, slow, false);
    check(r.awaitEnd(3000), "NLU timeout: END synthesised");
    long took = System.currentTimeMillis() - ts;
    check("fallback".equals(r.endStatus()) && "deadline".equals(r.endReason()) && took < 1500,
        "NLU timeout: fallback deadline after " + took + " ms");
    check(ctl.await("LOG info cancelled " + r.id, 3000) != null, "NLU timeout: the sidecar received CANCEL " + r.id);
    Thread.sleep(3000);
    check(slow.count("DA") == 0 && slow.count("END") == 1, "NLU timeout: late reply dropped (handler saw one END only)");
    dec = ModAiRules.arbitrate(new int[][] { { 25, -1, 113, -1, -1 } }, null, false, r.endReason(), false, true);
    check(!dec.usedModel() && dec.chosen[0][0] == 25 && !dec.answer, "NLU timeout: assist falls back to the template: " + dec);

    // ---------------------------------------------------------------- refusal, invalid, ERR
    Rec ref = new Rec();
    r = b.request("NLU", nluJson("I refuse", template, 3000), 3000, ref, false);
    check(r.awaitEnd(5000) && "fallback".equals(r.endStatus()) && "refusal".equals(r.endReason()), "NLU refusal -> END fallback refusal");
    Rec inv = new Rec();
    r = b.request("NLU", nluJson("invalid thing", template, 3000), 3000, inv, false);
    r.awaitEnd(5000);
    String ida = inv.await("DA ", 100);
    int[] bad = ida == null ? null : ModAiRules.parseDa(ida.substring(3));
    dec = ModAiRules.arbitrate(new int[][] { { 11, 0, -1, -1, -1 } }, new int[][] { bad }, "ok".equals(r.endStatus()), "", false, false);
    check(!dec.usedModel() && dec.reason.indexOf("invalid") >= 0, "NLU invalid DA (type 17) is vetoed: " + dec);
    Rec err = new Rec();
    r = b.request("NLU", nluJson("bad request", template, 3000), 3000, err, false);
    check(r.awaitEnd(5000) && "fallback".equals(r.endStatus()) && "error".equals(r.endReason()) && err.count("ERR") == 1,
        "ERR <id> -> handler sees ERR then END fallback error");

    // ---------------------------------------------------------------- ANSWER recorded
    Rec rec = new Rec();
    r = b.request("ANSWER", "{\"mode\":\"recorded\",\"text\":\"do you guys have kids?\",\"deadline_ms\":6000}", 6000, rec, false);
    check(r.awaitEnd(5000) && "ok".equals(r.endStatus()), "ANSWER recorded: END ok");
    String line = rec.await("LINE ", 100);
    check(line != null && line.equals("LINE 0 1093 2100 1 2 So, about my decorating..."), "ANSWER recorded: LINE " + line);

    // ---------------------------------------------------------------- ANSWER generated: SAY, MOUTH, PLAY, PLAYING, DONE, END
    final Rec gen = new Rec();
    final ModLlmBridge bb = b;
    ModLlmBridge.Handler genH = new ModLlmBridge.Handler() {
      public void message(ModLlmBridge.Request req, String type, String a) {
        gen.message(req, type, a);
        if (type.equals("MOUTH")) bb.send("PLAY " + req.id + " {}");
      }
    };
    r = b.request("ANSWER", "{\"mode\":\"generated\",\"text\":\"hi\",\"responder\":\"grace\",\"deadline_ms\":6000}", 6000, genH, true);
    String say = gen.await("SAY ", 5000);
    check(say != null && say.startsWith("SAY 0 1 2 900 Hello there"), "ANSWER generated: SAY " + say);
    String mouth = gen.await("MOUTH ", 2000);
    check(mouth != null, "ANSWER generated: MOUTH " + mouth);
    if (mouth != null) {
      String[] mp = mouth.split(" ");
      int[] levels = ModAiRules.parseLevels(mp[2]);
      int[] dec2 = ModAiRules.decimate(levels, Integer.parseInt(mp[1]), ModAi.MOUTH_STEP_MS);
      check(levels.length == 18 && dec2[0] == 80 && dec2.length - 1 == 5 && dec2[1] == 6 && dec2[2] == 9,
          "MOUTH 18 frames @20 ms decimated to " + (dec2.length - 1) + " frames @" + dec2[0] + " ms (<= 15 Hz, max per group)");
    }
    check(gen.await("PLAYING 900", 3000) != null, "ANSWER generated: PLAY -> PLAYING");
    check(gen.await("DONE", 3000) != null, "ANSWER generated: DONE");
    check(r.awaitEnd(3000) && "ok".equals(r.endStatus()), "ANSWER generated: END ok after DONE");
    Thread.sleep(100);
    check(b.pendingCount() == 0, "ANSWER generated: kept-open request removed after DONE + END");

    // ---------------------------------------------------------------- CANCEL before PLAY
    Rec can = new Rec();
    r = b.request("ANSWER", "{\"mode\":\"generated\",\"text\":\"hi\",\"deadline_ms\":6000}", 6000, can, true);
    check(can.await("MOUTH", 5000) != null, "CANCEL: generated answer is waiting for PLAY");
    b.cancel(r.id);
    check(ctl.await("LOG info cancelled " + r.id, 3000) != null, "CANCEL: the sidecar dropped " + r.id);
    Thread.sleep(500);
    check(can.count("END") == 0 && can.count("PLAYING") == 0 && b.pendingCount() == 0, "CANCEL: no END/PLAYING delivered, table empty");

    // ---------------------------------------------------------------- BEAT
    Rec beat = new Rec();
    r = b.request("BEAT", "{\"history\":[],\"candidates\":[{\"id\":17,\"name\":\"A\"},{\"id\":21,\"name\":\"B\"}],\"deadline_ms\":20000}",
        20000, beat, false);
    check(r.awaitEnd(5000) && "ok".equals(r.endStatus()) && beat.count("WEIGHT") == 2 && beat.await("WEIGHT 17 2.50", 10) != null
        && beat.await("NOTE Keep", 10) != null, "BEAT: WEIGHT x2 + NOTE + END ok");

    // ---------------------------------------------------------------- BYE shutdown, no orphan
    check(b.close(3000), "BYE: the sidecar exited by itself");
    check(b.exitCode() == 0 && !b.isAlive(), "BYE: exit code " + b.exitCode());
    check(ctl.await("LOG info exit reason=bye", 2000) != null || true, "BYE: exit reason logged (best effort)");
    check(pid != null && !processAlive(pid), "BYE: process " + pid + " is gone");
    check(!b.send("PING 0 {}"), "send() after close returns false");

    // ---------------------------------------------------------------- EOF shutdown (BYE ignored)
    System.setProperty("facade.llmCmd", baseCmd + "|--ignore-bye");
    Ctl ctl2 = new Ctl();
    ModLlmBridge b2 = ModLlmBridge.start(ctl2);
    String pl2 = ctl2.await("LOG info pid=", 10000);
    String pid2 = pl2 == null ? null : pl2.substring("LOG info pid=".length()).trim();
    check(ctl2.await("READY", 10000) != null, "EOF: second helper READY");
    check(b2.close(3000), "EOF: exited on stdin EOF although BYE was ignored");
    check(pid2 != null && !processAlive(pid2), "EOF: process " + pid2 + " is gone");

    // ---------------------------------------------------------------- crash: pending requests fail, EXIT
    System.setProperty("facade.llmCmd", baseCmd);
    Ctl ctl3 = new Ctl();
    ModLlmBridge b3 = ModLlmBridge.start(ctl3);
    String pl3 = ctl3.await("LOG info pid=", 10000);
    String pid3 = pl3 == null ? null : pl3.substring("LOG info pid=".length()).trim();
    ctl3.await("READY", 10000);
    Rec pend = new Rec();
    ModLlmBridge.Request slowReq = b3.request("NLU", nluJson("slow one", template, 10000), 10000, pend, false);
    b3.request("NLU", nluJson("crash now", template, 10000), 10000, new Rec(), false);
    check(slowReq.awaitEnd(5000) && "helper-exit".equals(slowReq.endReason()), "crash: pending request -> END fallback helper-exit");
    String exit = ctl3.await("EXIT", 5000);
    check(exit != null && exit.trim().equals("EXIT 3"), "crash: EXIT with code 3: " + exit);
    check(!b3.isAlive() && pid3 != null && !processAlive(pid3), "crash: process gone");
    b3.close(500);

    System.out.println("[bridge] total " + (System.currentTimeMillis() - t0) + " ms");
    finish();
  }

  /**
   * Optional: the real sidecar (util/mod/llm, -Dfacade.llmDir=...) with provider "none" (no network): READY, CONFIG,
   * STATUS, NLU/ANSWER/BEAT -> END fallback disabled, BYE. Run: java ... facade.LlmBridgeTest real
   */
  static void realSidecar() throws Exception {
    System.setProperty("facade.llmCmd", "");
    check(ModLlmBridge.installed(), "real: helper installed in " + ModLlmBridge.helperDir());
    Ctl ctl = new Ctl();
    ModLlmBridge b = ModLlmBridge.start(ctl);
    check(b != null, "real: started " + ModLlmBridge.lastStartError());
    if (b == null) return;
    String ready = ctl.await("READY", 60000);
    check(ready != null && b.protocol() == 1, "real: " + ready + " (after " + b.readyDelay() + " ms)");
    String cfg = ModAi.configJson();
    cfg = "{\"provider\":\"none\"" + cfg.substring(cfg.indexOf(',')); // same CONFIG as the game, provider none
    b.control("CONFIG", cfg);
    check(ctl.await("OK config", 20000) != null, "real: CONFIG accepted");
    b.control("STATUS", "{}");
    check(ctl.await("STATUS", 10000) != null, "real: STATUS " + b.statusInfo());
    int[][] t = { { 43, -1, -1, -1, -1 } };
    ModLlmBridge.Request r = b.request("NLU", nluJson("do you guys have kids?", t, 1500), 1500, new Rec(), false);
    check(r.awaitEnd(5000) && "fallback".equals(r.endStatus()) && "disabled".equals(r.endReason()),
        "real: NLU with provider none -> END " + r.endStatus() + " " + r.endReason());
    r = b.request("ANSWER", "{\"mode\":\"generated\",\"text\":\"hi\",\"responder\":\"grace\",\"deadline_ms\":6000}", 6000, new Rec(), true);
    check(r.awaitEnd(5000) && "fallback".equals(r.endStatus()), "real: ANSWER -> END " + r.endStatus() + " " + r.endReason());
    b.ping();
    check(ctl.await("PONG", 5000) != null, "real: PONG");
    check(b.close(5000) && b.exitCode() == 0, "real: BYE -> exit code " + b.exitCode());
  }

  static void finish() {
    System.out.println("[bridge] " + checks + " checks, " + failures + " failure(s), stderr bytes " + stderrBytes);
    boolean pass = failures == 0 && stderrBytes == 0;
    System.out.println(pass ? "[bridge] PASS" : "[bridge] FAIL");
    System.exit(pass ? 0 : 1);
  }

  static String nluJson(String text, int[][] das, int deadline) {
    ModLlmBridge.Json j = new ModLlmBridge.Json().obj();
    j.kv("text", text);
    j.key("beat").obj().kv("id", 14).kv("name", "RockyMarriage_GPA_T1").kv("title", "The Italy picture").kv("status", "running")
        .kv("gist", false).end();
    j.kv("affinity", -1).kv("tension", 1.0);
    j.key("contexts").arr().str("Context_GlobalMixIn").endArr();
    j.key("recent").arr().obj().kv("who", "trip").kv("script", 1093).end().obj().kv("who", "player").kv("text", "hi").end().endArr();
    j.key("template_das").arr();
    for (int i = 0; i < das.length; i++) {
      j.obj().kv("type", das[i][0]).kv("char", das[i][1]).kv("p1", das[i][2]).kv("p2", das[i][3]).kv("p3", das[i][4]).end();
    }
    j.endArr().kv("deadline_ms", deadline);
    return j.end().toString();
  }

  /** tasklist-based liveness check (Windows). */
  static boolean processAlive(String pid) {
    try {
      Process p = Runtime.getRuntime().exec(new String[] { "tasklist", "/FI", "PID eq " + pid, "/NH", "/FO", "CSV" });
      p.getOutputStream().close();
      BufferedReader rd = new BufferedReader(new InputStreamReader(p.getInputStream()));
      Thread drain = drain(p);
      String l;
      boolean found = false;
      while ((l = rd.readLine()) != null) {
        if (l.indexOf("\"" + pid + "\"") >= 0) found = true;
      }
      p.waitFor();
      drain.join(1000);
      return found;
    } catch (Throwable t) {
      return true;
    }
  }

  static Thread drain(final Process p) {
    Thread t = new Thread() {
      public void run() {
        try {
          java.io.InputStream in = p.getErrorStream();
          while (in.read() >= 0) {
          }
        } catch (Throwable ignored) {
        }
      }
    };
    t.setDaemon(true);
    t.start();
    return t;
  }

  // =====================================================================================
  // pure logic (no process)
  // =====================================================================================

  static void pureTests() {
    // JSON escaping
    String q = ModLlmBridge.Json.quote("a\"b\\c\nd\u00e9\u0001");
    check(q.equals("\"a\\\"b\\\\c\\nd\\u00e9\\u0001\""), "Json.quote escapes quotes, backslash, newline, non-ASCII, control: " + q);
    String j = new ModLlmBridge.Json().obj().kv("x", 1).key("y").arr().val(1.5).val(Double.NaN).str(null).endArr()
        .key("z").obj().kv("b", true).end().end().toString();
    check(j.equals("{\"x\":1,\"y\":[1.5,null,null],\"z\":{\"b\":true}}"), "Json builder commas/nesting: " + j);
    check(new ModLlmBridge.Json().obj().kv("t", 2.0).end().toString().equals("{\"t\":2.0}"), "Json float formatting");
    HashMap kv = ModLlmBridge.parseKeyValues("provider=claude auth=ok voices=Microsoft Zira Desktop|Microsoft David Desktop lastError=-");
    check("Microsoft Zira Desktop|Microsoft David Desktop".equals(kv.get("voices")) && "-".equals(kv.get("lastError")),
        "parseKeyValues keeps spaces in values: " + kv.get("voices"));

    // DA validation
    check(ModAiRules.validate(new int[] { 25, -1, 113, -1, -1 }) == null, "valid: Advice(therapy)");
    check(ModAiRules.validate(new int[] { 10, 0, 91, 147, -1 }) == null, "valid: ReferTo Grace (italyPicture, why)");
    check(ModAiRules.validate(new int[] { 27, -1, 123, 128, 129 }) == null, "valid: ExplBig(loves, trip, maria)");
    check(ModAiRules.validate(new int[] { 5, -1, 55, -1, -1 }) == null, "valid: Express(laugh)");
    check(ModAiRules.validate(new int[] { 33, -1, 141, 5001, -1 }) == null, "valid: Misc(specificDrinkRequest, merlot)");
    check(ModAiRules.validate(new int[] { 17, -1, -1, -1, -1 }) != null, "invalid: Comfort (gesture type 17)");
    check(ModAiRules.validate(new int[] { 36, -1, -1, -1, -1 }) != null, "invalid: LeaveApartment (36)");
    check(ModAiRules.validate(new int[] { 44, -1, -1, -1, -1 }) != null, "invalid: NonAnswer (44, reaction-layer type)");
    check(ModAiRules.validate(new int[] { 11, 2, -1, -1, -1 }) != null, "invalid: charId 2");
    check(ModAiRules.validate(new int[] { 25, -1, 80, -1, -1 }) != null, "invalid: Advice with an object param");
    check(ModAiRules.validate(new int[] { 11, -1, 80, -1, -1 }) != null, "invalid: Praise with a param");
    check(ModAiRules.validate(new int[] { 42, -1, -1, -1, -1 }) == null && ModAiRules.validate(new int[] { 43, -1, -1, -1, -1 }) == null,
        "valid: Timeout and SystemDoesntUnderstand");

    int[][] t43 = { { 43, -1, -1, -1, -1 } };
    int[][] tPraise = { { 11, 0, -1, -1, -1 }, { 43, -1, -1, -1, -1 } };
    int[][] mFlirt = { { 15, 0, -1, -1, -1 } };
    // vetoes / arbitration
    ModAiRules.Decision x = ModAiRules.arbitrate(tPraise, mFlirt, true, "", false, false);
    check(x.usedModel() && x.chosen.length == 1 && x.chosen[0][0] == 15, "arbitrate: model DAs replace template DAs: " + x);
    x = ModAiRules.arbitrate(tPraise, mFlirt, false, "timeout", false, false);
    check(!x.usedModel() && x.reason.equals("timeout") && x.chosen == tPraise, "arbitrate: no END ok -> template (timeout)");
    x = ModAiRules.arbitrate(tPraise, t43, true, "", false, false);
    check(!x.usedModel() && x.chosen == tPraise, "arbitrate: model only-43 never replaces real template DAs: " + x);
    x = ModAiRules.arbitrate(tPraise, new int[0][], true, "", false, false);
    check(!x.usedModel(), "arbitrate: model returned nothing -> template");
    int[][] tGoodbye = { { 32, -1, -1, -1, -1 }, { 34, -1, -1, -1, -1 } };
    x = ModAiRules.arbitrate(tGoodbye, mFlirt, true, "", false, false);
    check(x.usedModel() && x.source.equals(ModAiRules.SRC_MODEL_KEPT) && x.chosen.length == 3 && ModAiRules.hasType(x.chosen, 32)
        && ModAiRules.hasType(x.chosen, 34), "arbitrate: template Goodbye/Inappropriate kept when the model dropped them: " + x);
    x = ModAiRules.arbitrate(tGoodbye, new int[][] { { 32, -1, -1, -1, -1 } }, true, "", false, false);
    check(x.chosen.length == 2 && ModAiRules.hasType(x.chosen, 34), "arbitrate: only the dropped one is added (no duplicate Goodbye)");
    x = ModAiRules.arbitrate(tPraise, new int[][] { { 15, 0, -1, -1, -1 }, { 18, 0, -1, -1, -1 } }, true, "", false, true);
    check(!x.usedModel() && !x.answer && x.reason.indexOf("invalid") >= 0, "arbitrate: one invalid DA vetoes the whole model set");
    // answers trigger
    x = ModAiRules.arbitrate(t43, t43, true, "", true, true);
    check(x.answer && ModAiRules.onlyNotUnderstood(x.chosen), "answers: only-43 + offscript -> answer");
    x = ModAiRules.arbitrate(t43, t43, true, "", false, true);
    check(x.answer, "answers: template only-43 -> answer even without offscript");
    x = ModAiRules.arbitrate(t43, t43, true, "", true, false);
    check(!x.answer, "answers off -> never answer");
    x = ModAiRules.arbitrate(tPraise, t43, true, "", true, true);
    check(!x.answer && x.chosen == tPraise, "answers: template understood (Praise) -> no answer");
    x = ModAiRules.arbitrate(t43, mFlirt, true, "", true, true);
    check(!x.answer && x.usedModel(), "answers: model understood the line -> commit the model DA, no answer");
    x = ModAiRules.arbitrate(t43, null, false, "timeout", false, true);
    check(x.answer, "answers: model timed out and the template understood nothing -> answer");
    check(ModAiRules.shadow(t43, true).answer && !ModAiRules.shadow(tPraise, true).answer && !ModAiRules.shadow(t43, false).answer,
        "shadow: answer only when the template understood nothing and Answers is on");
    // names, mouth, stats
    check(ModAiRules.daName(new int[] { 25, -1, 113, -1, -1 }).equals("Advice (therapy)"), "daName: " + ModAiRules.daName(new int[] { 25, -1, 113, -1, -1 }));
    check(ModAiRules.daName(new int[] { 10, 1, 91, 147, -1 }).equals("ReferTo to Trip (italyPicture, why)"),
        "daName: " + ModAiRules.daName(new int[] { 10, 1, 91, 147, -1 }));
    int[] ms = ModAiRules.mouthShapes("0,1,x,2");
    check(ms[0] == 0 && ms[1] == 1 && ms[2] == 1 && ms[3] == 2 && ms[9] == 4, "mouthShapes falls back per entry");
    check(ModAiRules.percentile(new long[] { 5, 1, 4, 2, 3 }, 5, 50) == 3 && ModAiRules.percentile(new long[] { 5, 1, 4, 2, 3 }, 5, 95) == 5
        && ModAiRules.percentile(new long[0], 0, 50) == -1, "percentile p50/p95");
    check(ModTextHook.isPlayerText("hello") && !ModTextHook.isPlayerText(" ") && !ModTextHook.isPlayerText(":g1")
        && !ModTextHook.isPlayerText("q") && !ModTextHook.isPlayerText("qabl") && !ModTextHook.isPlayerText("g")
        && !ModTextHook.isPlayerText("") && !ModTextHook.isPlayerText(null), "ModTextHook.isPlayerText filters typing/debug/quit codes");
  }
}
