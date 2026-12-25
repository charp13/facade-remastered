package facade;

import java.util.ArrayList;
import java.util.StringTokenizer;

import javax.swing.JPanel;
import javax.swing.ListSelectionModel;

/** Player: click-to-teleport map, presets, nudging and typing to Grace and Trip (direct NLU injection). */
final class ModUiPlayer extends ModUiPage {
  private ModUiMap map;
  private ModUiKit.Badge mapBadge;
  private ModUiKit.KV pos;
  private int kPos, kYaw, kNear;
  private ModUiKit.Field tx, tz, tyaw;
  private JPanel presets;
  private String presetKeys = "";
  private ModUiKit.Field say;
  private ModUiKit.Lbl modeLbl;
  private ModUiKit.Switch logToEvents, pressEnter, sendPhrases;
  private ModUiKit.Field pasteDelay;
  private ModUiKit.Table history;
  private ModUiKit.RowsModel historyModel;
  private final ArrayList historyList = new ArrayList();
  static final String HISTORY_KEY = "nlu.history";

  ModUiPlayer() {
    super("player", "Player", "Teleport, face people and talk to Grace and Trip without touching the game's text box.",
        ModUiTheme.G_PERSON);
    needsLive = true;
  }

  void build(ModUiKit.Body body) {
    JPanel grid = ModUiKit.grid(2, 380, 12);
    body.add(grid);

    // ---- map
    ModUiKit.Card mc = new ModUiKit.Card("Apartment map", ModUiTheme.G_MAP);
    mapBadge = ModUiKit.badge("WAITING", ModUiTheme.TEXT_FAINT);
    mc.badge(mapBadge);
    map = new ModUiMap();
    map.setListener(new ModUiMap.Listener() {
      public void picked(float x, float z, float yaw, boolean teleport) {
        tx.setText(f(x));
        tz.setText(f(z));
        tyaw.setText(Float.isNaN(yaw) ? "" : f0(yaw));
        if (teleport) ModUi.result(ModWorld.teleportPlayer(x, z, yaw));
      }
    });
    mc.add(live(map));
    mc.note("Click to set a target, drag to also set the facing, double-click to teleport at once.");
    grid.add(mc);

    // ---- teleport
    ModUiKit.Card tc = new ModUiKit.Card("Teleport", ModUiTheme.G_TARGET);
    pos = new ModUiKit.KV(80);
    kPos = pos.row("Position");
    kYaw = pos.row("Facing");
    kNear = pos.row("Nearest");
    tc.add(pos);
    tc.add(ModUiKit.caption("Target (x, z, yaw)"));
    tx = ModUiKit.field(70, "x", null);
    tz = ModUiKit.field(70, "z", null);
    tyaw = ModUiKit.field(56, "yaw", null);
    ModUiKit.tip(tyaw, "Facing in degrees; empty keeps the current facing");
    JPanel tr = ModUiKit.wrap(6, 6);
    tr.add(live(tx));
    tr.add(live(tz));
    tr.add(live(tyaw));
    tr.add(live(ModUiKit.iconBtn(ModUiTheme.G_PIN, "Use my current position", new ModUiKit.Act() {
      void run() {
        ModSnapshot s = ModUi.snap();
        if (!s.worldValid) return;
        tx.setText(f(s.playerX));
        tz.setText(f(s.playerZ));
        tyaw.setText(f0(s.playerYaw));
        map.setMarker(s.playerX, s.playerZ, s.playerYaw);
      }
    })));
    tr.add(live(ModUiKit.btn("Teleport", ModUiKit.K_PRIMARY, ModUiTheme.G_TARGET, new ModUiKit.Act() {
      void run() {
        float x = tx.floatValue(Float.NaN), z = tz.floatValue(Float.NaN);
        float yaw = tyaw.getText().trim().length() == 0 ? Float.NaN : tyaw.floatValue(Float.NaN);
        map.setMarker(x, z, yaw);
        ModUi.result(ModWorld.teleportPlayer(x, z, yaw));
      }
    })));
    tc.add(tr);
    tc.add(ModUiKit.caption("Spots"));
    presets = ModUiKit.wrap(6, 6);
    tc.add(presets);
    tc.add(ModUiKit.caption("Nudge (20 units) and face"));
    JPanel nr = ModUiKit.wrap(6, 6);
    nr.add(live(nudge(ModUiTheme.G_ARROW_L, -20, 0, "x - 20")));
    nr.add(live(nudge(ModUiTheme.G_ARROW_R, 20, 0, "x + 20")));
    nr.add(live(nudge(ModUiTheme.G_ARROW_U, 0, -20, "z - 20")));
    nr.add(live(nudge(ModUiTheme.G_ARROW_D, 0, 20, "z + 20")));
    nr.add(live(ModUiKit.btn("Face Grace", ModUiTheme.G_EYE, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.face(ModGame.PLAYER, ModGame.GRACE));
      }
    }).tint(ModUiTheme.GRACE)));
    nr.add(live(ModUiKit.btn("Face Trip", ModUiTheme.G_EYE, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.face(ModGame.PLAYER, ModGame.TRIP));
      }
    }).tint(ModUiTheme.TRIP)));
    tc.add(nr);
    grid.add(tc);

    body.add(talkCard());
    rebuildPresets(true);
  }

  private ModUiKit.Btn nudge(int glyph, final float dx, final float dz, String tip) {
    ModUiKit.Btn b = ModUiKit.iconBtn(glyph, "Nudge " + tip, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.nudgePlayer(dx, dz));
      }
    });
    b.kind = ModUiKit.K_DEFAULT;
    return b;
  }

  private void rebuildPresets(boolean force) {
    ModWorld.Spot[] spots = ModWorld.teleportPresets();
    StringBuffer keys = new StringBuffer();
    for (int i = 0; i < spots.length; i++) keys.append(spots[i].key).append(',');
    if (!force && keys.toString().equals(presetKeys)) return;
    presetKeys = keys.toString();
    presets.removeAll();
    for (int i = 0; i < spots.length; i++) {
      final String key = spots[i].key;
      boolean derived = !"known point".equals(spots[i].source);
      ModUiKit.Btn b = ModUiKit.btn(spots[i].label, ModUiTheme.G_PIN, new ModUiKit.Act() {
        void run() {
          ModWorld.Spot sp = ModWorld.findPreset(key);
          if (sp != null) {
            tx.setText(f(sp.x));
            tz.setText(f(sp.z));
            tyaw.setText(f0(sp.yaw));
            map.setMarker(sp.x, sp.z, sp.yaw);
          }
          ModUi.result(ModWorld.teleportTo(key));
        }
      });
      b.compact();
      if (derived) b.experimental();
      b.tip("Teleport: " + spots[i].label + " (" + spots[i].source + ")" + (derived ? ". Derived from live object positions." : ""));
      presets.add(live(b));
    }
    presets.revalidate();
    presets.repaint();
  }

  // =====================================================================================
  // talking
  // =====================================================================================

  private ModUiKit.Card talkCard() {
    ModUiKit.Card c = new ModUiKit.Card("Say something", ModUiTheme.G_SEND);
    c.badge(ModUiKit.experimental());
    modeLbl = ModUiKit.dim("");
    c.action(modeLbl);
    c.note("Text goes straight to Grace and Trip, as if you had typed it and pressed Enter. "
        + "It does not appear in the game's text box. If direct injection is unavailable the line is pasted into the "
        + "game window instead (the overlay hides itself first).");
    say = ModUiKit.field(10, "Type what the player says (max 200 characters)...", null);
    say.addActionListener(new ModUiKit.Act() {
      void run() {
        send(say.getText());
      }
    });
    ModUiKit.Btn send = ModUiKit.btn("Say", ModUiKit.K_PRIMARY, ModUiTheme.G_SEND, new ModUiKit.Act() {
      void run() {
        send(say.getText());
      }
    });
    JPanel row = ModUiKit.line(8);
    row.add(live(say), ModUiKit.LineLayout.GROW);
    row.add(live(send));
    c.add(row);

    sendPhrases = new ModUiKit.Switch("Send phrases immediately", false);
    c.add(ModUiKit.caption("Quick phrases"));
    JPanel q = ModUiKit.wrap(6, 6);
    for (int i = 0; i < ModNlu.QUICK_PHRASES.length; i++) q.add(live(phrase(ModNlu.QUICK_PHRASES[i], null)));
    c.add(q);
    final boolean ai = ModScene.tonight(); // what a phrase does is known for the original story only
    c.add(ModUiKit.caption(ai ? "More phrases" : "Phrases with a known effect"));
    JPanel d = ModUiKit.wrap(6, 6);
    for (int i = 0; i < ModNlu.DISCOURSE_PHRASES.length; i++) {
      d.add(live(phrase(ModNlu.DISCOURSE_PHRASES[i][0], ai ? null : ModNlu.DISCOURSE_PHRASES[i][1])));
    }
    c.add(d);

    JPanel opts = ModUiKit.wrap(14, 6);
    opts.add(sendPhrases);
    logToEvents = new ModUiKit.Switch("Write injected lines to the event log", ModSettings.getBool(ModSettings.NLU_LOG_INJECTED, false));
    ModUiKit.tip(logToEvents, "Also writes 'PLAYER: text' to the engine's event log (experimental: whether it reaches "
        + "the stageplay is unverified)");
    logToEvents.addActionListener(new ModUiKit.Act() {
      void run() {
        ModSettings.setBool(ModSettings.NLU_LOG_INJECTED, logToEvents.isSelected());
      }
    });
    opts.add(logToEvents);
    pressEnter = new ModUiKit.Switch("Paste: press Enter", true);
    opts.add(pressEnter);
    pasteDelay = ModUiKit.field(64, "ms", "700");
    ModUiKit.tip(pasteDelay, "Paste fallback: wait this long after focusing the game (200..10000 ms)");
    opts.add(ModUiKit.row("Paste delay", 70, pasteDelay));
    c.add(opts);

    c.add(ModUiKit.caption("History (double-click to say again)"));
    historyModel = new ModUiKit.RowsModel(new String[] { "Time", "Line", "Route" });
    history = new ModUiKit.Table(historyModel);
    history.widths(new int[] { 70, 500, 80 });
    history.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
    history.addMouseListener(new java.awt.event.MouseAdapter() {
      public void mouseClicked(java.awt.event.MouseEvent e) {
        int r = history.getSelectedRow();
        if (r < 0) return;
        String t = historyModel.getValueAt(r, 1).toString();
        say.setText(t);
        if (e.getClickCount() == 2) send(t);
      }
    });
    loadHistory();
    c.add(ModUiKit.framed(ModUiKit.scroll(history, ModUiTheme.INPUT, 130)));
    return c;
  }

  private ModUiKit.Btn phrase(final String text, String effect) {
    ModUiKit.Btn b = ModUiKit.btn(text, ModUiKit.K_DEFAULT, -1, new ModUiKit.Act() {
      void run() {
        say.setText(text);
        if (sendPhrases.isSelected()) send(text);
        else say.requestFocus();
      }
    });
    b.compact();
    b.setFont(ModUiTheme.FONT_SMALL);
    if (effect != null) b.tip("Effect: " + effect);
    return b;
  }

  private void send(String text) {
    String err = ModNlu.validate(text);
    if (err != null) {
      ModUi.toast(err, ModLog.WARN);
      return;
    }
    String t = text.trim();
    String route;
    if (ModNlu.isReady()) {
      route = "direct";
      ModUi.result(ModNlu.inject(t, logToEvents.isSelected()));
    } else {
      route = "paste";
      int delay = pasteDelay.intValue(700);
      if (delay < 200) delay = 200;
      if (delay > 10000) delay = 10000;
      ModUi.hideOverlay(); // the game window must have the focus for the paste
      ModUi.result(ModNlu.pasteViaClipboard(t, delay, pressEnter.isSelected()));
    }
    say.setText("");
    addHistory(t, route);
  }

  private void addHistory(String t, String route) {
    String time = new java.text.SimpleDateFormat("HH:mm:ss").format(new java.util.Date());
    historyList.add(0, new String[] { time, t, route });
    while (historyList.size() > 30) historyList.remove(historyList.size() - 1);
    showHistory();
    StringBuffer sb = new StringBuffer();
    for (int i = 0; i < historyList.size() && i < 30; i++) {
      String line = ((String[]) historyList.get(i))[1].replace('|', '/');
      if (i > 0) sb.append('|');
      sb.append(line);
    }
    ModSettings.set(HISTORY_KEY, sb.toString());
  }

  private void loadHistory() {
    StringTokenizer st = new StringTokenizer(ModSettings.get(HISTORY_KEY, ""), "|");
    while (st.hasMoreTokens()) {
      String s = st.nextToken().trim();
      if (s.length() > 0) historyList.add(new String[] { "earlier", s, "" });
    }
    showHistory();
  }

  private void showHistory() {
    ArrayList rows = new ArrayList();
    for (int i = 0; i < historyList.size(); i++) {
      String[] h = (String[]) historyList.get(i);
      rows.add(new Object[] { ModUiKit.styled(h[0], ModUiTheme.TEXT_FAINT), h[1], ModUiKit.styled(h[2], ModUiTheme.TEXT_DIM) });
    }
    historyModel.setRows(rows);
  }

  void refresh(ModSnapshot s) {
    map.update(s);
    if (s.worldValid) {
      pos.set(kPos, "x " + f(s.playerX) + "   z " + f(s.playerZ), null);
      pos.set(kYaw, f0(s.playerYaw) + " deg", null);
      int best = -1;
      float bd = Float.MAX_VALUE;
      for (int i = 0; i < ModGame.OBJECT_COUNT; i++) {
        if (i == ModGame.PLAYER || s.heldBy[i] >= 0) continue;
        float dx = s.posX[i] - s.playerX, dz = s.posZ[i] - s.playerZ;
        float d = dx * dx + dz * dz;
        if (d < bd) {
          bd = d;
          best = i;
        }
      }
      pos.set(kNear, best < 0 ? "-" : ModWorld.label(best) + " (" + f0((float) Math.sqrt(bd)) + " away)", ModUiTheme.TEXT_DIM);
    } else {
      pos.set(kPos, "-", null);
      pos.set(kYaw, "-", null);
      pos.set(kNear, "-", null);
    }
    rebuildPresets(false);
    boolean direct = "direct".equals(s.nluMode) || ModNlu.isReady();
    modeLbl.text(direct ? "direct injection" : ("starting".equals(s.nluMode) ? "starting (paste fallback for now)" : "clipboard paste fallback"));
    mapBadge.set(s.worldValid ? "LIVE" : "WAITING", s.worldValid ? ModUiTheme.GREEN : ModUiTheme.TEXT_FAINT);
    modeLbl.fg(direct ? ModUiTheme.GREEN : ModUiTheme.AMBER);
  }
}
