package facade;

import java.awt.Component;
import java.awt.Container;
import java.awt.Dimension;
import java.awt.Graphics2D;
import java.awt.event.KeyEvent;
import java.awt.image.BufferedImage;
import java.io.File;
import java.io.OutputStream;
import java.io.PrintStream;
import java.lang.reflect.Field;
import java.util.ArrayList;

import javax.imageio.ImageIO;
import javax.swing.JComponent;
import javax.swing.JScrollPane;
import javax.swing.SwingUtilities;

import facade.characters.wmedef.MoodWME;

/**
 * Offline smoke test for the overlay UI (runs on the bundled Java 1.4.2 JRE, without the game).
 * 1. starts the backend + UI (no helper), renders every page while the game is "not live";
 * 2. stops the snapshot poller, installs a fake LIVE snapshot and renders every page again;
 * 3. checks that a mood editor selection survives a snapshot with a different live mood;
 * 4. checks which controls rest in a Remastered evening (ai.mode=remaster, ai.enabled=true in the settings file) and that they
 *    work in the others, presses every button of every page before the game and in the fake live scene, and reads both kinds of
 *    stageplays;
 * 5. fails (exit 1) on any stderr output or ERROR log entry.
 * Usage: java -Xverify:none -Dfacade.modSettings=<tmp> -cp <test>;util/mod;util/classes facade.UiSmoke <outDir> [helper]
 */
public class UiSmoke {
  static final int W = 1100, H = 720;
  static int stderrBytes;
  static final ArrayList errors = new ArrayList();
  static File out;

  public static void main(String[] args) throws Exception {
    out = new File(args.length > 0 ? args[0] : "screenshots");
    out.mkdirs();
    final PrintStream realErr = System.err;
    System.setErr(new PrintStream(new OutputStream() {
      public void write(int b) {
        stderrBytes++;
        realErr.write(b);
      }
    }, true));
    ModLog.addListener(new ModLog.Listener() {
      public void logged(ModLog.Entry e) {
        if (e.level == ModLog.ERROR) errors.add(e.toString());
      }
    });
    boolean helper = args.length > 1 && "helper".equals(args[1]);
    if (helper) {
      helperCheck();
      return;
    }

    ModBackend.start();
    ModUi.start(false);
    waitFor("UI root", new Check() {
      public boolean ok() {
        return ModUi.root != null && ModUi.pages() != null;
      }
    });
    edt(new Runnable() {
      public void run() {
        ((JComponent) ModUi.frame.getContentPane()).setPreferredSize(new Dimension(W, H));
        ModUi.frame.pack();
        ModUi.frame.validate();
      }
    });
    Thread.sleep(1500); // let the real poller deliver a couple of (not live) snapshots

    renderAll("offline-");
    pressAll("offline");
    texts();

    // ---- fake live snapshot
    ModEngine.removePeriodic("snapshot");
    ModEngine.removePeriodic("snapshot-slow");
    Thread.sleep(700);
    install(fake(1 /* happy */, 2 /* anxious */, false));
    ModAi.installDemo(); // AI page: utterance table, director notes/weights, counters
    edt(new Runnable() {
      public void run() {
        ((ModUiAi) ModUi.pages()[ModUi.indexOf("ai")]).showDry(ModAi.demoDryResult());
        ModUi.go("world");
        ((ModUiWorld) ModUi.pages()[ModUi.indexOf("world")]).select(ModWorld.GRACE_DRINK);
      }
    });
    renderAll("live-");
    rests();
    pressAll("live");

    // ---- mood editor must keep the user's selection when the live mood changes
    edt(new Runnable() {
      public void run() {
        ModUi.go("characters");
        ModUi.refreshNow();
        ModUiCharacters c = (ModUiCharacters) ModUi.pages()[ModUi.indexOf("characters")];
        ModUiCharacters.MoodEditor g = c.editors[0];
        g.instant.setSelected(false); // do not enqueue anything for this check
        g.types.chips[2].doClick(); // user picks Angry
        g.strengths.chips[3].doClick(); // High
      }
    });
    install(fake(4 /* rejected */, 0, true));
    Thread.sleep(300);
    edt(new Runnable() {
      public void run() {
        ModUi.refreshNow();
        ModUi.refreshNow();
        ModUiCharacters c = (ModUiCharacters) ModUi.pages()[ModUi.indexOf("characters")];
        ModUiCharacters.MoodEditor g = c.editors[0];
        if (g.selType != 2 || g.selStrength != 3 || !g.types.chips[2].isSelected()) {
          errors.add("mood editor selection was overwritten: type=" + g.selType + " strength=" + g.selStrength);
        } else {
          System.out.println("[smoke] mood editor kept the user's selection (Angry/High) while the game reported Rejected");
        }
      }
    });
    render("live-characters-editing", "characters", false);

    // ---- raw inspector expanded (static fields of TherapyGameState)
    edt(new Runnable() {
      public void run() {
        ModUi.go("params");
        ((ModUiParams) ModUi.pages()[ModUi.indexOf("params")]).rawToggle.doClick();
      }
    });
    render("live-params-raw", "params", true);

    // ---- page interactions that must not throw
    edt(new Runnable() {
      public void run() {
        ModUi.go("params");
        ModUi.refreshNow();
        ModUi.go("settings");
        ModUi.refreshNow();
        ModUi.go("story");
        ModUi.refreshNow();
      }
    });
    Thread.sleep(500);
    edt(new Runnable() {
      public void run() {
        ModUi.shutdown();
      }
    });
    System.out.println("[smoke] stderr bytes: " + stderrBytes + ", ERROR log entries: " + errors.size());
    for (int i = 0; i < errors.size(); i++) System.out.println("[smoke] ERROR: " + errors.get(i));
    boolean ok = stderrBytes == 0 && errors.size() == 0;
    System.out.println(ok ? "[smoke] PASS" : "[smoke] FAIL");
    System.exit(ok ? 0 : 1);
  }

  // =====================================================================================

  interface Check {
    boolean ok();
  }

  static void waitFor(String what, Check c) throws Exception {
    long end = System.currentTimeMillis() + 20000;
    while (System.currentTimeMillis() < end) {
      final boolean[] r = new boolean[1];
      final Check cc = c;
      edt(new Runnable() {
        public void run() {
          r[0] = cc.ok();
        }
      });
      if (r[0]) return;
      Thread.sleep(100);
    }
    throw new Exception("timeout waiting for " + what);
  }

  static void edt(Runnable r) throws Exception {
    SwingUtilities.invokeAndWait(r);
  }

  /** Buttons that leave the test: programs, files, the clipboard, the helper, the log this test reads, the real state of the game. */
  static final String[] NOT_HERE = { "Refresh now", "Open folder", "Import old saves", "Copy", "Clear the log", "Enable the AI", "Restart AI helper",
    "Use the overlay helper", "Save stageplay", "Remastered (AI evening)", "Enhanced (original + AI)", "Classic" };

  /** Presses everything that can be pressed; what goes wrong in the menu is an ERROR in the log. */
  static void pressAll(final String when) throws Exception {
    final int[] n = new int[1];
    final ModUiPage[] ps = ModUi.pages();
    for (int i = 0; i < ps.length; i++) {
      final ModUiPage p = ps[i];
      final ArrayList l = new ArrayList();
      edt(new Runnable() {
        public void run() {
          ModUi.go(p.key);
          ModDebug.buttons(p.component(), l);
        }
      });
      for (int k = 0; k < l.size(); k++) {
        final javax.swing.AbstractButton b = (javax.swing.AbstractButton) l.get(k);
        edt(new Runnable() {
          public void run() {
            String name = ModDebug.name(b);
            for (int x = 0; x < NOT_HERE.length; x++) if (name.indexOf(NOT_HERE[x]) >= 0) return;
            if (!b.isEnabled()) return;
            ModDebug.sure = true;
            try {
              b.doClick(1);
              if (b instanceof ModUiKit.Switch) b.doClick(1); // back to what it was
              n[0]++;
            } finally {
              ModDebug.sure = false;
            }
            ModUi.go(p.key); // some of them lead to another page
          }
        });
        if (ModEngine.queueLength() > 200) Thread.sleep(200);
      }
    }
    for (int i = 0; i < 100 && ModEngine.queueLength() > 0; i++) Thread.sleep(100);
    System.out.println("[smoke] " + when + ": pressed " + n[0] + " buttons");
  }

  /** In a Remastered evening everything that belongs to the original story rests and says why; otherwise it works. */
  static void rests() throws Exception {
    final boolean ai = ModScene.tonight();
    final String[][] old = {
      { "story", "Succeed" }, { "story", "Fail / skip" }, { "story", "Act II" },
      { "story", "Act III (crisis)" }, { "story", "Set" }, { "story", "Grace++" }, { "story", "3 - crisis" }, { "story", "End story now" },
      { "therapy", "Apply ending preset" }, { "therapy", "Facade" }, { "characters", "Reset engine state" },
    };
    final String[][] both = {
      { "dashboard", "Release all moods" }, { "dashboard", "Open door" }, { "characters", "Perform" }, { "characters", "Stop & lower arms" },
      { "characters", "Move" }, { "world", "Give Grace" }, { "world", "Trip offers it" }, { "world", "Input on" }, { "player", "Say" }, { "player", "Teleport" },
    };
    edt(new Runnable() {
      public void run() {
        for (int i = 0; i < old.length; i++) check(old[i], !ai);
        for (int i = 0; i < both.length; i++) check(both[i], true);
        ModUi.go("characters"); // a line has to be chosen before it can be said
        ModUiCharacters c = (ModUiCharacters) ModUi.pages()[ModUi.indexOf("characters")];
        c.dialogTable.getSelectionModel().setSelectionInterval(3, 3);
        ModUi.refreshNow();
        check(new String[] { "characters", "Say it" }, !ai);
        c.dialogTable.clearSelection();
        System.out.println("[smoke] controls of the original story " + (ai ? "rest, with the reason" : "work"));
      }
    });
  }

  static void check(String[] what, boolean on) {
    ModUi.go(what[0]);
    ArrayList l = new ArrayList();
    ModDebug.buttons(ModUi.currentPage().component(), l);
    for (int i = 0; i < l.size(); i++) {
      javax.swing.AbstractButton b = (javax.swing.AbstractButton) l.get(i);
      if (!what[1].equals(b.getText())) continue;
      if (b.isEnabled() != on) errors.add(what[0] + ": " + what[1] + " is " + (on ? "off" : "on"));
      if (!on && ModDebug.name(b).indexOf("Enhanced and Classic") < 0) errors.add(what[0] + ": " + what[1] + " rests without a reason");
      return;
    }
    errors.add(what[0] + ": no button " + what[1]);
  }

  /** Stageplays of the AI helper (UTF-8) and of the game (Windows' code page); results that count as warnings. */
  static void texts() throws Exception {
    String line = "Fa\u00e7ade \u2013 caf\u00e9";
    String[] codes = { "UTF-8", "Cp1252" };
    for (int i = 0; i < codes.length; i++) {
      File f = File.createTempFile("stageplay", ".txt");
      java.io.FileOutputStream o = new java.io.FileOutputStream(f);
      o.write(line.getBytes(codes[i]));
      o.close();
      String got = ModStageplays.preview(f, 1000);
      if (!line.equals(got)) errors.add("stageplay in " + codes[i] + " read as " + got);
      f.delete();
    }
    if (!ModEngine.looksLikeProblem("Not now: the evening is over") || ModEngine.looksLikeProblem("Grace has her glass")) errors.add("looksLikeProblem");
  }

  static void renderAll(String prefix) throws Exception {
    ModUiPage[] ps = ModUi.pages();
    for (int i = 0; i < ps.length; i++) {
      render(prefix + ps[i].key, ps[i].key, true);
    }
  }

  static void render(final String name, final String page, final boolean full) throws Exception {
    edt(new Runnable() {
      public void run() {
        ModUi.go(page);
        ModUi.refreshNow();
      }
    });
    Thread.sleep(250);
    edt(new Runnable() {
      public void run() {
        try {
          ModUi.refreshNow();
          JComponent root = ModUi.root;
          root.validate();
          paint(root, new File(out, name + ".png"));
          if (full) {
            JScrollPane sp = findScroll(ModUi.currentPage().component());
            if (sp != null) {
              Component view = sp.getViewport().getView();
              int w = sp.getViewport().getWidth();
              int h = view.getPreferredSize().height;
              Dimension old = view.getSize();
              view.setSize(w, h);
              if (view instanceof Container) layoutAll((Container) view);
              paint((JComponent) view, new File(out, name + "-full.png"));
              view.setSize(old);
              sp.getViewport().revalidate();
            }
          }
        } catch (Throwable t) {
          errors.add("render " + name + ": " + t);
        }
      }
    });
  }

  static JScrollPane findScroll(Component c) {
    if (c instanceof JScrollPane) return (JScrollPane) c;
    if (c instanceof Container) {
      Container k = (Container) c;
      for (int i = 0; i < k.getComponentCount(); i++) {
        JScrollPane s = findScroll(k.getComponent(i));
        if (s != null) return s;
      }
    }
    return null;
  }

  static void layoutAll(Container c) {
    c.doLayout();
    for (int i = 0; i < c.getComponentCount(); i++) {
      Component k = c.getComponent(i);
      if (k instanceof Container) layoutAll((Container) k);
    }
  }

  static void paint(JComponent c, File f) throws Exception {
    int w = Math.max(1, c.getWidth()), h = Math.max(1, c.getHeight());
    BufferedImage img = new BufferedImage(w, h, BufferedImage.TYPE_INT_RGB);
    Graphics2D g = img.createGraphics();
    g.setColor(ModUiTheme.BG);
    g.fillRect(0, 0, w, h);
    c.paint(g);
    g.dispose();
    ImageIO.write(img, "png", f);
    System.out.println("[smoke] wrote " + f.getPath() + " (" + w + "x" + h + ")");
  }

  // =====================================================================================
  // fake live snapshot
  // =====================================================================================

  static void install(ModSnapshot s) throws Exception {
    Field f = Class.forName("facade.ModSnapshot").getDeclaredField("latest");
    f.setAccessible(true);
    f.set(null, s);
  }

  static ModSnapshot fake(int graceMood, int tripMood, boolean graceLocked) {
    ModSnapshot.Builder b = new ModSnapshot.Builder();
    b.seq = System.currentTimeMillis();
    b.time = System.currentTimeMillis();
    b.phase = ModGame.PHASE_LIVE;
    b.dmReady = true;
    b.activeBeatId = 17;
    b.activeBeatName = "ArtistAdvertising_GPA_T2";
    b.beatCount = 6;
    b.previousBeatId = 12;
    b.beatStatus = 1;
    b.beatAbortReason = 0;
    b.conflictIds = new int[] { 18, 21, 22 };
    b.conflictNames = new String[] { "Facade_GPA_T2", "RockyMarriage_GPA_T2", "RockyMarriage_TPA_T2" };
    b.affinity = 1;
    b.tension = 2f;
    b.therapyMixins = 3;
    b.therapyMaxMixins = 12;
    b.therapyMinMixins = 6;
    b.therapyThreshold = 4;
    b.therapyMood = 1;
    b.therapyTopic = 60;
    b.therapyFocus = 2;
    int[] sc = { 2, 1, 0, 1, 3, 2, 1, 0, 3 };
    System.arraycopy(sc, 0, b.therapyScores, 0, 9);
    b.moods[0] = mood(0, graceMood, 2, graceLocked);
    b.moods[1] = mood(1, tripMood, 1, false);
    b.worldValid = true;
    b.worldTime = b.time;
    float[][] p = layout();
    for (int i = 0; i < ModGame.OBJECT_COUNT; i++) {
      b.px[i] = p[i][0];
      b.py[i] = p[i][1];
      b.pz[i] = p[i][2];
      b.ry[i] = p[i][3];
      b.heldBy[i] = -1;
      b.objectState[i] = -1;
    }
    b.heldBy[21] = 1;
    b.heldGrip[21] = 66;
    b.heldBy[22] = 0;
    b.heldGrip[22] = 50;
    b.statesValid = true;
    b.statesTime = b.time;
    b.objectState[20] = 0;
    b.objectState[21] = 2;
    b.objectState[22] = 1;
    b.beats = beats();
    ModParams.Param[] ps = ModParams.all();
    b.paramValues = new String[ps.length];
    for (int i = 0; i < ps.length; i++) {
      ModParams.Param q = ps[i];
      if (q.enumValues != null) b.paramValues[i] = String.valueOf(q.enumValues[Math.min(1, q.enumValues.length - 1)]);
      else if (q.type == ModParams.TYPE_BOOL) b.paramValues[i] = "false";
      else if (q.type == ModParams.TYPE_STRING) b.paramValues[i] = "FAskDrink.bg3";
      else if (!Float.isNaN(q.min)) b.paramValues[i] = ModGame.fmt(q.min + (q.max - q.min) / 3f);
      else b.paramValues[i] = "0";
    }
    b.nluReady = true;
    b.nluMode = "direct";
    b.engineQueue = 0;
    b.engineCurrent = "";
    return new ModSnapshot(b);
  }

  static ModSnapshot.MoodInfo mood(int ch, int type, int strength, boolean locked) {
    MoodWME m = new MoodWME();
    m.setType(type);
    m.setStrength(strength);
    m.setAlt(-1);
    m.setPriority(locked ? Integer.MAX_VALUE : 0);
    m.setDecay(locked ? 86400f : 20f);
    m.setDecayToType(0);
    m.setDecayAtMillis(System.currentTimeMillis() + (locked ? 86400000L : 14000L));
    return new ModSnapshot.MoodInfo(ch, m, locked, locked ? type : -1, locked ? strength : -1);
  }

  /** Plausible apartment layout: x, y, z, yaw per object id. */
  static float[][] layout() {
    float[][] p = new float[ModGame.OBJECT_COUNT][];
    for (int i = 0; i < p.length; i++) p[i] = new float[] { 0, 0, 0, 0 };
    set(p, 0, -40, -5, 120, 200); // Grace
    set(p, 1, 20, -5, 110, 160); // Trip
    set(p, 2, -10, 97, 220, 0); // player
    set(p, 3, 150, -5, -40, 270); // couch
    set(p, 4, 190, -5, 20, 0);
    set(p, 5, -180, -5, -120, 90); // work table
    set(p, 6, -200, -5, 60, 90); // cabinet
    set(p, 7, 60, -5, -170, 180); // bar
    set(p, 8, 90, -5, -20, 0); // lux table
    set(p, 9, 92, 30, -22, 0);
    set(p, 10, -190, 30, -100, 0); // phone
    set(p, 11, -185, 30, -130, 0);
    for (int i = 12; i <= 19; i++) set(p, i, 30 + (i - 12) * 9, 45, -175, 0);
    set(p, 20, 70, 45, -160, 0);
    set(p, 21, 25, 60, 112, 0);
    set(p, 22, -36, 60, 118, 0);
    set(p, 23, -160, 30, -110, 0);
    set(p, 24, 160, 30, 25, 0);
    for (int i = 25; i <= 32; i++) set(p, i, -210 + (i - 25) * 8, 60, 40 + (i - 25) * 6, 0);
    set(p, 33, 210, -5, -150, 0);
    for (int i = 34; i <= 45; i++) set(p, i, -230 + (i - 34) * 38, 120, -230, 0);
    set(p, 46, 40, 100, -250, 0); // window
    set(p, 47, -150, -5, 290, 30); // front door
    set(p, 48, -175, 100, 300, 0);
    set(p, 37, 40, -5, 0, 0); // rug
    set(p, 38, 230, 120, -60, 0); // wedding picture
    return p;
  }

  static void set(float[][] p, int id, float x, float y, float z, float yaw) {
    p[id] = new float[] { x, y, z, yaw };
  }

  static ModStory.BeatInfo[] beats() {
    String[] names = { "ArtistAdvertising_GPA_T2", "Facade_GPA_T2", "RockyMarriage_GPA_T2", "RockyMarriage_TPA_T2", "TFetchesG_T1",
      "GGreetsP_T1", "TGreetsP_T1", "Facade_NTPA_T1", "TherapyGame_P2", "Revelations_P2", "EndingGTR" };
    int[] ids = { 17, 19, 21, 22, 2, 3, 1, 13, 33, 35, 40 };
    String[] st = { "ACTIVE", "CONFLICT", "CONFLICT", "CONFLICT", "USED", "USED", "USED", "USED", "POOL", "POOL", "POOL" };
    ArrayList out = new ArrayList();
    for (int i = 0; i < names.length; i++) {
      boolean force = "CONFLICT".equals(st[i]) || (ids[i] >= 31 && ids[i] <= 35 && "POOL".equals(st[i]));
      String note = force ? ("CONFLICT".equals(st[i]) ? "in the last conflict set" : "trivial precondition (31-35)")
          : ("USED".equals(st[i]) ? "already used" : ("ACTIVE".equals(st[i]) ? "already running" : "precondition not known to be satisfied"));
      out.add(new ModStory.BeatInfo(ids[i], names[i], st[i], i % 4, 1f + i % 3, "POOL".equals(st[i]) || "CONFLICT".equals(st[i]) ? 0.25f : 0f,
          force, note));
    }
    return (ModStory.BeatInfo[]) out.toArray(new ModStory.BeatInfo[out.size()]);
  }

  // =====================================================================================
  // helper check (overlay mode)
  // =====================================================================================

  static void helperCheck() throws Exception {
    ModBackend.start();
    ModUi.start(true);
    waitFor("helper READY", new Check() {
      public boolean ok() {
        return ModUi.helperState.startsWith("running") || ModUi.helperState.startsWith("missing");
      }
    });
    final String[] state = new String[3];
    edt(new Runnable() {
      public void run() {
        state[0] = ModUi.helperState;
        state[1] = String.valueOf(ModUi.overlayMode);
        state[2] = String.valueOf(ModUi.frame.isUndecorated());
        ModUi.showOverlay();
      }
    });
    Thread.sleep(800);
    escapeFromTables();
    questionLeftOpen();
    edt(new Runnable() {
      public void run() {
        ModUi.hideOverlay();
        ModUi.shutdown();
      }
    });
    Thread.sleep(500);
    System.out.println("[smoke] helper: " + state[0] + ", overlayMode=" + state[1] + ", undecorated=" + state[2]);
    boolean ok = stderrBytes == 0 && errors.size() == 0 && "true".equals(state[1]) && "true".equals(state[2]);
    for (int i = 0; i < errors.size(); i++) System.out.println("[smoke] ERROR: " + errors.get(i));
    System.out.println(ok ? "[smoke] helper PASS" : "[smoke] helper FAIL");
    System.exit(ok ? 0 : 1);
  }

  /** Esc closes the menu also when a row of a table was clicked last (Java's tables keep that key for themselves). */
  static void escapeFromTables() throws Exception {
    edt(new Runnable() {
      public void run() {
        int seen = 0;
        for (int i = 0; i < ModUi.pages().length; i++) {
          ModUi.showPage(i);
          ArrayList l = new ArrayList();
          tables(ModUi.currentPage().component(), l);
          for (int k = 0; k < l.size(); k++) {
            JComponent t = (JComponent) l.get(k);
            SwingUtilities.processKeyBindings(new KeyEvent(t, KeyEvent.KEY_PRESSED, System.currentTimeMillis(), 0, KeyEvent.VK_ESCAPE, (char) 27));
            if (ModUi.isShowing()) errors.add("Esc in a table of page " + ModUi.pages()[i].key + " does not close the menu");
            else ModUi.showOverlay();
            seen++;
          }
        }
        System.out.println("[smoke] Esc from " + seen + " tables");
        if (seen < 5) errors.add("only " + seen + " tables found");
      }
    });
  }

  static void tables(Component c, ArrayList out) {
    if (c instanceof javax.swing.JTable) out.add(c);
    if (c instanceof Container) {
      Component[] k = ((Container) c).getComponents();
      for (int i = 0; i < k.length; i++) tables(k[i], out);
    }
  }

  /** The menu's key while a question is open: both go, the answer is No, and the question does not come back with the menu. */
  static void questionLeftOpen() throws Exception {
    final int[] answer = { -1 };
    SwingUtilities.invokeLater(new Runnable() {
      public void run() {
        answer[0] = ModUi.confirm("Smoke test", "Is this a question?") ? 1 : 0;
      }
    });
    Thread.sleep(700);
    if (questions() != 1) errors.add("the question did not open");
    for (int i = 0; i < 2; i++) {
      SwingUtilities.invokeLater(new Runnable() { // not invokeAndWait: showing it could wait for an old question
        public void run() {
          ModUi.toggleOverlay();
        }
      });
      Thread.sleep(700);
      if (i == 0 && (ModUi.isShowing() || answer[0] != 0)) errors.add("menu closed over a question: showing=" + ModUi.isShowing() + ", answer=" + answer[0]);
    }
    if (!ModUi.isShowing() || questions() != 0) errors.add("the menu opened again with " + questions() + " old question(s)");
    System.out.println("[smoke] question closed with the menu, " + questions() + " left");
  }

  static int questions() {
    java.awt.Window[] w = ModUi.frame.getOwnedWindows();
    int n = 0;
    for (int i = 0; i < w.length; i++) if (w[i] instanceof java.awt.Dialog && w[i].isVisible()) n++;
    return n;
  }
}
