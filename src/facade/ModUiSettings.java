package facade;

import java.util.ArrayList;

import javax.swing.JComboBox;
import javax.swing.JPanel;
import javax.swing.event.DocumentEvent;
import javax.swing.event.DocumentListener;

/** Overlay and polling settings, helper/engine status and the full mod log. */
final class ModUiSettings extends ModUiPage {
  private ModUiKit.KV helper;
  private int kMode, kHelper, kGame, kFg, kEvent, kHotkey;
  private ModUiKit.KV engine;
  private int kRun, kQueue, kCur, kWrites, kThrottle, kBackend;
  private ModUiKit.Seg opacity;
  private ModUiKit.Switch overlayEnabled;
  private JComboBox hotkey;
  private ModUiKit.Field fast, slow;
  private ModUiKit.Seg levelSeg;
  private ModUiKit.Field logSearch;
  private ModUiKit.Table logTable;
  private ModUiKit.RowsModel logModel;
  private ModUiKit.Lbl logCount;
  private long logSeq = -1;
  private String logQuery = "";
  private int logLevel = -99;
  private ModUiKit.Switch follow;

  static final int[] OPACITIES = { 170, 200, 220, 235, 250, 255 };

  ModUiSettings() {
    super("settings", "Settings & Log", "Overlay behaviour, polling, status of the helper and engine, and the full log.",
        ModUiTheme.G_GEAR);
  }

  void build(ModUiKit.Body body) {
    JPanel grid = ModUiKit.grid(2, 380, 12);
    body.add(grid);

    // ---- overlay
    ModUiKit.Card ov = new ModUiKit.Card("Overlay", ModUiTheme.G_EXPAND);
    helper = new ModUiKit.KV(110);
    kMode = helper.row("Window");
    kHelper = helper.row("Helper");
    kHotkey = helper.row("Hotkey");
    kGame = helper.row("Game window");
    kFg = helper.row("Foreground");
    kEvent = helper.row("Last event");
    ov.add(helper);
    ov.add(ModUiKit.caption("Opacity"));
    String[] ol = new String[OPACITIES.length];
    for (int i = 0; i < OPACITIES.length; i++) ol[i] = Math.round(OPACITIES[i] * 100f / 255f) + "%";
    opacity = new ModUiKit.Seg(ol, OPACITIES, true, null, new ModUiKit.Pick() {
      public void picked(int v) {
        ModSettings.setInt(ModSettings.OVERLAY_OPACITY, v);
        if (ModUi.bridge != null && ModUi.isShowing()) ModUi.bridge.alpha(ModUi.TITLE, ModSettings.overlayOpacity());
      }
    });
    opacity.small();
    opacity.setSelectedValue(nearest(ModSettings.overlayOpacity()));
    ov.add(opacity);
    ov.add(ModUiKit.caption("Layout"));
    JPanel dk = ModUiKit.wrap(6, 6);
    dk.add(dock("Cover game", ModUi.DOCK_FILL, ModUiTheme.G_EXPAND));
    dk.add(dock("Left half", ModUi.DOCK_LEFT, ModUiTheme.G_DOCK_L));
    dk.add(dock("Right half", ModUi.DOCK_RIGHT, ModUiTheme.G_DOCK_R));
    dk.add(dock("Floating", ModUi.DOCK_FLOAT, ModUiTheme.G_FLOAT));
    ov.add(dk);
    ov.add(ModUiKit.caption("After a restart of the game"));
    hotkey = ModUiKit.combo(ModSettings.HOTKEYS);
    hotkey.setSelectedItem(ModSettings.overlayHotkey());
    hotkey.addActionListener(new ModUiKit.Act() {
      void run() {
        Object o = hotkey.getSelectedItem();
        if (o != null && !o.toString().equalsIgnoreCase(ModSettings.overlayHotkey())) {
          ModSettings.set(ModSettings.OVERLAY_HOTKEY, o.toString());
          ModUi.toast("The new key counts from the next start of the game", ModLog.INFO);
        }
      }
    });
    overlayEnabled = new ModUiKit.Switch("Use the overlay helper", ModSettings.getBool(ModSettings.OVERLAY_ENABLED, true));
    ModUiKit.tip(overlayEnabled, "Off: always use a normal window instead of the Insert-key overlay");
    overlayEnabled.addActionListener(new ModUiKit.Act() {
      void run() {
        ModSettings.setBool(ModSettings.OVERLAY_ENABLED, overlayEnabled.isSelected());
        ModUi.toast("Takes effect after restarting the game", ModLog.INFO);
      }
    });
    JPanel hk = ModUiKit.wrap(10, 6);
    hk.add(ModUiKit.row("Hotkey", 50, hotkey));
    hk.add(overlayEnabled);
    ov.add(hk);
    grid.add(ov);

    // ---- engine
    ModUiKit.Card en = new ModUiKit.Card("Mod engine", ModUiTheme.G_BOLT);
    engine = new ModUiKit.KV(120);
    kBackend = engine.row("Backend");
    kRun = engine.row("Worker");
    kQueue = engine.row("Queue");
    kCur = engine.row("Running");
    kWrites = engine.row("Engine writes");
    kThrottle = engine.row("Throttled waits");
    en.add(engine);
    JPanel eb = ModUiKit.wrap(6, 6);
    eb.add(ModUiKit.btn("Clear queue", ModUiKit.K_WARN, ModUiTheme.G_CLOSE, new ModUiKit.Act() {
      void run() {
        ModLog.info("ui", "Cleared " + ModEngine.clearQueue() + " queued task(s)");
      }
    }));
    eb.add(ModUiKit.btn("Release all mood locks", ModUiTheme.G_UNLOCK, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModMood.releaseAll());
      }
    }));
    en.add(eb);
    en.add(ModUiKit.caption("Polling (ms)"));
    fast = ModUiKit.field(70, "fast", String.valueOf(ModSettings.pollInterval()));
    ModUiKit.tip(fast, "Positions, moods and story values (100..10000 ms)");
    slow = ModUiKit.field(70, "slow", String.valueOf(ModSettings.slowPollInterval()));
    ModUiKit.tip(slow, "Object states, beat list and parameter values (500..60000 ms)");
    JPanel pr = ModUiKit.wrap(6, 6);
    pr.add(fast);
    pr.add(slow);
    pr.add(ModUiKit.btn("Apply", ModUiTheme.G_CHECK, new ModUiKit.Act() {
      void run() {
        String r = ModSnapshot.setIntervals(fast.intValue(-1), slow.intValue(-1));
        if (r.startsWith("Poll")) ModLog.info("ui", r);
        else ModLog.warn("ui", r);
      }
    }));
    en.add(pr);
    en.add(ModUiKit.text("Settings file: " + ModSettings.file().getPath() + ". The UI itself refreshes at most 4 times "
        + "a second and only while it is open."));
    grid.add(en);

    // ---- keys
    ModUiKit.Card keys = new ModUiKit.Card("Keys", ModUiTheme.G_INFO);
    keys.add(ModUiKit.text(ModUi.hotkeyName() + " (in the game): open / close the overlay\n"
        + "Esc: hide the overlay and return to the game\n"
        + ("HOME".equals(ModSettings.overlayHotkey()) ? "Insert" : "Home") + " (in the game): subtitles on / off\n"
        + "F5: refresh the game state now\n"
        + "Ctrl+1 ... Ctrl+9: switch pages\n"
        + "Without the helper the mod runs as a normal window: Insert / Esc minimise it."));
    body.add(keys);

    // ---- log
    ModUiKit.Card lg = new ModUiKit.Card("Log", ModUiTheme.G_LIST);
    logCount = ModUiKit.dim("");
    lg.action(logCount);
    logSearch = ModUiKit.field(10, "Filter the log", null);
    logSearch.getDocument().addDocumentListener(new DocumentListener() {
      public void insertUpdate(DocumentEvent e) {
        fillLog(true);
      }

      public void removeUpdate(DocumentEvent e) {
        fillLog(true);
      }

      public void changedUpdate(DocumentEvent e) {
        fillLog(true);
      }
    });
    levelSeg = new ModUiKit.Seg(new String[] { "All", "Warnings+", "Errors" }, new int[] { 0, 1, 2 }, true, null,
        new ModUiKit.Pick() {
          public void picked(int v) {
            fillLog(true);
          }
        });
    levelSeg.small();
    levelSeg.setSelectedValue(0);
    follow = new ModUiKit.Switch("Newest first", true);
    follow.addActionListener(new ModUiKit.Act() {
      void run() {
        fillLog(true);
      }
    });
    JPanel lt = ModUiKit.line(8);
    lt.add(logSearch, ModUiKit.LineLayout.GROW);
    lt.add(levelSeg);
    lt.add(follow);
    lt.add(ModUiKit.iconBtn(ModUiTheme.G_COPY, "Copy the visible log", new ModUiKit.Act() {
      void run() {
        StringBuffer sb = new StringBuffer();
        for (int r = 0; r < logModel.getRowCount(); r++) {
          for (int c = 0; c < 4; c++) sb.append(c > 0 ? "  " : "").append(logModel.getValueAt(r, c));
          sb.append('\n');
        }
        ModUi.copy(sb.toString());
      }
    }));
    lt.add(ModUiKit.iconBtn(ModUiTheme.G_CLOSE, "Clear the log", new ModUiKit.Act() {
      void run() {
        ModLog.clear();
        fillLog(true);
      }
    }));
    lg.add(lt);
    logModel = new ModUiKit.RowsModel(new String[] { "Time", "Level", "Source", "Message" });
    logTable = new ModUiKit.Table(logModel);
    logTable.widths(new int[] { 90, 56, 80, 700 });
    lg.add(ModUiKit.framed(ModUiKit.scroll(logTable, ModUiTheme.INPUT, 320)));
    body.add(lg);
  }

  private ModUiKit.Btn dock(String label, final String mode, int glyph) {
    ModUiKit.Btn b = ModUiKit.btn(label, glyph, new ModUiKit.Act() {
      void run() {
        ModUi.setDock(mode);
      }
    });
    b.compact();
    return b;
  }

  static int nearest(int v) {
    int best = OPACITIES[0];
    for (int i = 0; i < OPACITIES.length; i++) if (Math.abs(OPACITIES[i] - v) < Math.abs(best - v)) best = OPACITIES[i];
    return best;
  }

  private void fillLog(boolean force) {
    ModLog.Entry last = ModLog.latest();
    long seq = last == null ? 0 : last.seq;
    String q = logSearch.getText().trim().toLowerCase();
    int lv = levelSeg.selected;
    if (!force && seq == logSeq && q.equals(logQuery) && lv == logLevel) return;
    logSeq = seq;
    logQuery = q;
    logLevel = lv;
    ModLog.Entry[] all = ModLog.entries();
    ArrayList rows = new ArrayList();
    boolean newest = follow.isSelected();
    for (int k = 0; k < all.length; k++) {
      ModLog.Entry e = all[newest ? all.length - 1 - k : k];
      if (e.level < lv) continue;
      if (q.length() > 0 && (e.source + " " + e.message).toLowerCase().indexOf(q) < 0) continue;
      java.awt.Color c = e.level == ModLog.ERROR ? ModUiTheme.RED : (e.level == ModLog.WARN ? ModUiTheme.AMBER : null);
      rows.add(new Object[] { ModUiKit.styled(e.timeText(), ModUiTheme.TEXT_FAINT), ModUiKit.styled(e.levelName(), ModUiTheme.levelColor(e.level)),
          ModUiKit.styled(e.source, ModUiTheme.TEXT_DIM), ModUiKit.styled(e.message, c) });
    }
    logModel.setRows(rows);
    logCount.text(rows.size() + " of " + all.length + " entries");
  }

  void refresh(ModSnapshot s) {
    helper.set(kMode, ModUi.overlayMode ? "overlay (undecorated, top-most)" : "normal window", ModUi.overlayMode ? ModUiTheme.GREEN : ModUiTheme.AMBER);
    helper.set(kHelper, ModUi.helperState, ModUi.bridge != null && ModUi.bridge.isAlive() ? ModUiTheme.GREEN : ModUiTheme.TEXT_DIM);
    helper.set(kHotkey, ModUi.hotkeyName() + (ModUi.overlayMode ? "" : " (needs the helper)"), null);
    helper.set(kGame, ModUi.gameRect == null ? "not found yet" : ModUi.gameRect.width + " x " + ModUi.gameRect.height + " at "
        + ModUi.gameRect.x + ", " + ModUi.gameRect.y + (ModUi.gameMinimized ? " (minimised)" : ""), null);
    helper.set(kFg, ModUi.foreground, ModUiTheme.TEXT_DIM);
    helper.set(kEvent, ModUi.lastHelperEvent.length() == 0 ? "-" : ModUi.lastHelperEvent, ModUiTheme.TEXT_DIM);
    engine.set(kBackend, ModBackend.isStarted() ? "started (" + ModBackend.VERSION + ")" : "not started",
        ModBackend.isStarted() ? ModUiTheme.GREEN : ModUiTheme.RED);
    engine.set(kRun, ModEngine.isRunning() ? "running" : "stopped", ModEngine.isRunning() ? ModUiTheme.GREEN : ModUiTheme.RED);
    engine.set(kQueue, String.valueOf(ModEngine.queueLength()), null);
    String cur = ModEngine.currentTaskLabel();
    engine.set(kCur, cur == null || cur.length() == 0 ? "idle" : cur + " (" + ModEngine.currentTaskMillis() + " ms)", null);
    engine.set(kWrites, String.valueOf(ModEngine.totalNativeWrites()), null);
    engine.set(kThrottle, String.valueOf(ModEngine.throttledWaits()), null);
    fillLog(false);
  }
}
