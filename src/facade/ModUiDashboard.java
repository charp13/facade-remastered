package facade;

import java.awt.Color;

import javax.swing.JPanel;

/** Overview of the scene with quick actions. */
final class ModUiDashboard extends ModUiPage {
  private ModUiKit.KV scene;
  private ModUiKit.KV story;            // a Remastered evening: the AI's story instead of the original one
  private ModUiKit.Text beatAbout;
  private int kBeatId;
  private int kPhase, kDm, kBeat, kStatus, kCount, kConflict, kTension, kAff, kNlu;
  private ModUiKit.Lbl[] moodLbl = new ModUiKit.Lbl[2];
  private ModUiKit.Text[] moodSub = new ModUiKit.Text[2];
  private ModUiKit.Btn[] releaseBtn = new ModUiKit.Btn[2];
  private ModUiKit.Bar[] sumBars = new ModUiKit.Bar[3];
  private ModUiKit.Lbl[] sumLbl = new ModUiKit.Lbl[3];
  private ModUiKit.Text therapyLine;
  private ModUiKit.Text startHint;
  private ModUiKit.Card hintCard;
  private JPanel recent;
  private long recentSeq = -1;

  ModUiDashboard() {
    super("dashboard", "Dashboard", "Live overview of the scene and the most used actions.", ModUiTheme.G_DASH);
  }

  void build(ModUiKit.Body body) {
    hintCard = new ModUiKit.Card("Getting started", ModUiTheme.G_INFO);
    startHint = ModUiKit.text("");
    hintCard.add(startHint);
    body.add(hintCard);

    JPanel grid = ModUiKit.grid(2, 360, 12);
    body.add(grid);

    // ---- scene
    ModUiKit.Card sc = new ModUiKit.Card("Scene", ModUiTheme.G_BOOK);
    scene = new ModUiKit.KV(118);
    final boolean ai = ModScene.tonight();
    kPhase = scene.row("Phase");
    if (!ai) {
      kDm = scene.row("Drama manager");
      kBeat = scene.row("Active beat");
      kBeatId = scene.row("Beat id");
      kStatus = scene.row("Beat status");
      kCount = scene.row("Beats played");
      kConflict = scene.row("Next candidates");
      kTension = scene.row("Tension / act");
      kAff = scene.row("Affinity");
    }
    kNlu = scene.row("Player text");
    if (ai) sc.add(story = ModUiAi.storyRows());
    sc.add(scene);
    beatAbout = ModUiKit.text("");
    beatAbout.setForeground(ModUiTheme.TEXT_DIM);
    sc.add(beatAbout);
    sc.action(ModUiKit.btn(ai ? "AI" : "Story", ModUiKit.K_GHOST, ModUiTheme.G_CHEV_R, new ModUiKit.Act() {
      void run() {
        ModUi.go(ai ? "ai" : "story");
      }
    }));
    grid.add(sc);

    // ---- characters
    ModUiKit.Card ch = new ModUiKit.Card("Grace & Trip", ModUiTheme.G_PEOPLE);
    for (int c = 0; c < 2; c++) {
      final int id = c;
      JPanel col = ModUiKit.column(3);
      ModUiKit.Lbl name = new ModUiKit.Lbl(ModGame.charName(c), ModUiTheme.FONT_SMALL_BOLD, ModUiTheme.charColor(c));
      moodLbl[c] = new ModUiKit.Lbl("-", ModUiTheme.FONT_H2, ModUiTheme.TEXT);
      moodSub[c] = ModUiKit.text("");
      releaseBtn[c] = ModUiKit.btn("Release lock", ModUiKit.K_GHOST, ModUiTheme.G_UNLOCK, new ModUiKit.Act() {
        void run() {
          ModUi.result(ModMood.release(id));
        }
      });
      releaseBtn[c].compact();
      JPanel head = ModUiKit.line(8);
      head.add(name);
      head.add(ModUiKit.filler(), ModUiKit.LineLayout.GROW);
      head.add(releaseBtn[c]);
      col.add(head);
      col.add(moodLbl[c]);
      col.add(moodSub[c]);
      ch.add(col);
      if (c == 0) ch.add(ModUiKit.separator());
    }
    ch.action(ModUiKit.btn("Moods", ModUiKit.K_GHOST, ModUiTheme.G_CHEV_R, new ModUiKit.Act() {
      void run() {
        ModUi.go("characters");
      }
    }));
    grid.add(ch);

    // ---- quick actions
    ModUiKit.Card qa = new ModUiKit.Card("Quick actions", ModUiTheme.G_BOLT);
    JPanel w1 = ModUiKit.wrap(6, 6);
    if (!ai) w1.add(dm(ModUiKit.btn("Succeed beat", ModUiTheme.G_CHECK, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModStory.succeedBeat());
      }
    }).tip("Ends the current beat; it counts as played through. Moderate.")));
    if (!ai) w1.add(dm(ModUiKit.btn("Skip beat", ModUiTheme.G_SKIP, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModStory.failBeat(0));
      }
    }).tip("Drops the current beat; the drama manager picks the next one. Moderate.")));
    w1.add(ModUiKit.btn("Release all moods", ModUiTheme.G_UNLOCK, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModMood.releaseAll());
      }
    }).tip("Gives both moods back to the game."));
    qa.add(ModUiKit.caption(ai ? "Moods" : "Story & moods"));
    qa.add(w1);
    JPanel w2 = ModUiKit.wrap(6, 6);
    w2.add(live(ModUiKit.btn("Open door", ModUiTheme.G_DOOR, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.door(true, ModGame.TRIP));
      }
    }).tip("Trip opens the front door.")));
    w2.add(live(ModUiKit.btn("Close door", ModUiTheme.G_DOOR, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.door(false, ModGame.TRIP));
      }
    })));
    w2.add(live(ModUiKit.btn("Player input on", ModUiTheme.G_PERSON, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.playerInput(true));
      }
    }).tip("Re-enables walking and typing if a scripted moment left the player frozen.")));
    w2.add(live(ModUiKit.btn("Teleport to centre", ModUiTheme.G_TARGET, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.teleportTo("center"));
      }
    })));
    qa.add(ModUiKit.caption("World"));
    qa.add(w2);
    JPanel w3 = ModUiKit.wrap(6, 6);
    w3.add(ModUiKit.btn("Refresh now", ModUiTheme.G_REFRESH, new ModUiKit.Act() {
      void run() {
        ModSnapshot.refreshNow();
        ModUi.toast("Refreshing game state", ModLog.INFO);
      }
    }));
    w3.add(ModUiKit.btn("Stageplays", ModUiTheme.G_DOC, new ModUiKit.Act() {
      void run() {
        ModUi.go("stageplays");
      }
    }));
    w3.add(ModUiKit.btn("Log", ModUiTheme.G_LIST, new ModUiKit.Act() {
      void run() {
        ModUi.go("settings");
      }
    }));
    qa.add(ModUiKit.caption("Mod"));
    qa.add(w3);
    grid.add(qa);

    // ---- therapy summary
    ModUiKit.Card th = new ModUiKit.Card("Therapy game / ending", ModUiTheme.G_HEART);
    therapyLine = ModUiKit.text("-");
    th.add(therapyLine);
    String[] names = { "Grace revelation", "Trip revelation", "Relationship revelation" };
    for (int i = 0; i < 3; i++) {
      sumBars[i] = new ModUiKit.Bar();
      sumLbl[i] = new ModUiKit.Lbl("-", ModUiTheme.FONT_SMALL, ModUiTheme.TEXT);
      JPanel r = ModUiKit.line(10);
      ModUiKit.Lbl l = new ModUiKit.Lbl(names[i], ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
      l.setPreferredSize(new java.awt.Dimension(150, 18));
      r.add(l);
      r.add(sumBars[i], ModUiKit.LineLayout.GROW);
      r.add(sumLbl[i]);
      th.add(r);
    }
    th.note("Each bar is the summed crisis-calculus score of one focus compared with the revelation threshold. "
        + "All three full = the best ending is reachable.");
    th.action(ModUiKit.btn("Therapy", ModUiKit.K_GHOST, ModUiTheme.G_CHEV_R, new ModUiKit.Act() {
      void run() {
        ModUi.go("therapy");
      }
    }));
    grid.add(ai ? soundCard() : th); // the therapy game belongs to the original story
    if (!ai) body.add(soundCard());

    // ---- recent log
    ModUiKit.Card lg = new ModUiKit.Card("Recent activity", ModUiTheme.G_LIST);
    recent = ModUiKit.column(4);
    lg.add(recent);
    body.add(lg);

    // ---- experimental list
    ModUiKit.Card ex = new ModUiKit.Card("Experimental features", ModUiTheme.G_FLASK);
    ex.badge(ModUiKit.experimental());
    ex.note("These are guarded but have not been confirmed against the running game yet. Buttons for them carry "
        + "an amber dot. Check the log after using them; each result is verified where the backend can read it back.");
    ex.add(ModUiKit.text("- Direct text injection (Player page), force beat\n"
        + "- Take object (hide / to bar / to other), handing objects between characters, release-before-move\n"
        + "- Placing a drink for the player, asking Trip to make drinks, mute\n"
        + "- Trip grabs / throws the player, endings other than 'best' and 'no revelations'\n"
        + "- Face kicks, say-a-line, direct gestures and direct expressions (can cut off the current action)\n"
        + "- Object-derived teleport spots and table / bar / hand heights, drink fill level"));
    body.add(ex);
  }

  private ModUiKit.Switch subs;
  private ModUiKit.Text noHelper;

  private static ModUiKit.Switch look(String text, final String key, boolean on) {
    final ModUiKit.Switch s = new ModUiKit.Switch(text, on);
    s.addActionListener(new ModUiKit.Act() {
      void run() {
        ModSettings.setBool(key, s.isSelected());
        ModSubtitles.style();
      }
    });
    return s;
  }

  private static JPanel volume(String name, int value, final ModUiKit.Pick pick) {
    final ModUiKit.Lbl number = new ModUiKit.Lbl(value + " %", ModUiTheme.FONT_SMALL, ModUiTheme.TEXT);
    number.setPreferredSize(new java.awt.Dimension(44, 18));
    ModUiKit.Slider s = new ModUiKit.Slider(value, new ModUiKit.Pick() {
      public void picked(int v) throws Throwable {
        number.text(v + " %");
        pick.picked(v);
      }
    });
    JPanel r = ModUiKit.line(10);
    ModUiKit.Lbl l = new ModUiKit.Lbl(name, ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
    l.setPreferredSize(new java.awt.Dimension(150, 18));
    r.add(l);
    r.add(s, ModUiKit.LineLayout.GROW);
    r.add(number);
    return r;
  }

  /** What can be changed while the game runs; the same settings as in the launcher. */
  private ModUiKit.Card soundCard() {
    ModUiKit.Card c = new ModUiKit.Card("Subtitles and sound", ModUiTheme.G_MUSIC);
    subs = new ModUiKit.Switch("Subtitles", ModSubtitles.on());
    subs.addActionListener(new ModUiKit.Act() {
      void run() {
        ModSettings.setBool("ui.subtitles", subs.isSelected());
        if (!subs.isSelected()) ModSubtitles.clear();
      }
    });
    JPanel sw = ModUiKit.wrap(22, 6);
    sw.add(subs);
    sw.add(look("Names before the lines", "ui.subtitles.names", ModSubtitles.names()));
    sw.add(look("Dark band behind them", "ui.subtitles.band", ModSubtitles.band()));
    if (!ModScene.tonight()) c.add(ModUiKit.dim("Subtitles belong to the lines of the AI: all of a Remastered evening, the new answers in Enhanced. The recordings of 2005 have none."));
    c.add(sw);
    ModUiKit.Seg size = new ModUiKit.Seg(new String[] { "Small", "Normal", "Large", "Huge" }, ModUiKit.range(0, 4), true, null, new ModUiKit.Pick() {
      public void picked(int v) {
        ModSettings.set("ui.subtitles.size", ModSubtitles.SIZES[v]);
        ModSubtitles.style();
      }
    });
    size.setSelectedValue(ModSubtitles.size());
    c.add(size);
    c.add(volume(ModScene.tonight() ? "Music and sounds" : "The whole game", ModSubtitles.gameSounds(), new ModUiKit.Pick() {
      public void picked(int v) {
        ModSettings.setInt(ModSubtitles.volumeKey(), v);
        ModSubtitles.gameVolume();
      }
    }));
    noHelper = ModUiKit.text("The overlay helper is not running: subtitles and volume change nothing now.");
    noHelper.setForeground(ModUiTheme.AMBER);
    c.add(noHelper);
    return c;
  }

  void refresh(ModSnapshot s) {
    if (subs.isSelected() != ModSubtitles.on()) subs.setSelected(ModSubtitles.on()); // the Home key
    if (noHelper.isVisible() == ModSubtitles.ready()) {
      noHelper.setVisible(!noHelper.isVisible());
      relayout();
    }
    boolean live = s.isLive();
    hintCard.setVisible(!live);
    if (!live && ModScene.tonight() && s.phase != ModGame.PHASE_LOADING) {
      startHint.setText(ModScene.failed() ? "Remastered could not start tonight. Close the game (Alt+F4), then try again or choose somebody else in the launcher."
          : "The evening has not begun yet (" + ModScene.stateText() + "). Moods and settings can be changed already; "
          + "the rest unlocks when Grace and Trip are ready.");
    } else if (!live) {
      startHint.setText(s.phase == ModGame.PHASE_LOADING
          ? "The game is still loading (60-90 s on first start; a black screen after the red curtain is normal). "
              + "Everything here unlocks automatically once the apartment scene is live. Press "
              + ModUi.hotkeyName() + " in the game to open or close this overlay, Esc to hide it."
          : "The intro is playing (" + s.phaseName + "). Story and mood tools may already work; world, object and "
              + "player tools unlock when the apartment scene goes live.");
    }
    scene.set(kPhase, s.phaseName, ModUiTheme.phaseColor(s.phase));
    if (story != null) ModUiAi.fillStory(story);
    else fillOriginal(s);
    scene.set(kNlu, "direct".equals(s.nluMode) ? "direct injection ready" : (s.nluMode + " (paste fallback)"),
        "direct".equals(s.nluMode) ? ModUiTheme.GREEN : ModUiTheme.AMBER);
    for (int c = 0; c < 2; c++) {
      ModSnapshot.MoodInfo m = s.mood(c);
      if (m == null || !m.present) {
        moodLbl[c].text("not active yet");
        moodLbl[c].fg(ModUiTheme.TEXT_FAINT);
        moodSub[c].setText("The mood appears once the character is initialised.");
      } else {
        moodLbl[c].text(m.typeName() + " / " + m.strengthName());
        moodLbl[c].fg(ModUiTheme.moodColor(m.type));
        StringBuffer sb = new StringBuffer();
        sb.append(m.locked ? "Locked by the mod" : "Game-controlled");
        if (!m.locked && m.decayRemaining > 0) sb.append(", decays to ").append(ModGame.moodTypeName(m.decayToType))
            .append(" in ").append(f0(m.decayRemaining)).append(" s");
        if (s.worldValid) {
          int[] held = s.heldByChar(c);
          if (held.length > 0) {
            sb.append(". Holding ");
            for (int i = 0; i < held.length; i++) sb.append(i > 0 ? ", " : "").append(ModWorld.label(held[i]));
          }
        }
        moodSub[c].setText(sb.toString());
      }
      boolean lk = m != null && m.locked;
      if (releaseBtn[c].isVisible() != lk) {
        releaseBtn[c].setVisible(lk);
        relayout();
      }
    }

    int thr = Math.max(1, s.therapyThreshold);
    therapyLine.setText("Mix-ins " + s.therapyMixinsPlayed + " (min " + s.therapyMinMixins + ", max " + s.therapyMaxMixins
        + ")   topic: " + s.therapyTopicName + "   threshold: " + s.therapyThreshold
        + (s.therapyGTRReady ? ". Best ending reachable." : ""));
    for (int i = 0; i < 3; i++) {
      int v = s.therapyFocusSums[i];
      sumBars[i].set(v, thr, v >= thr ? ModUiTheme.GREEN : ModUiTheme.ACCENT);
      sumLbl[i].text(v + " / " + s.therapyThreshold);
    }

    ModLog.Entry last = ModLog.latest();
    long seq = last == null ? 0 : last.seq;
    if (seq != recentSeq) {
      recentSeq = seq;
      recent.removeAll();
      ModLog.Entry[] all = ModLog.entries();
      int n = 0;
      for (int i = all.length - 1; i >= 0 && n < 7; i--, n++) recent.add(logRow(all[i]));
      if (all.length == 0) recent.add(ModUiKit.dim("Nothing yet."));
      recent.revalidate();
      recent.repaint();
    }
  }

  /** The drama manager of 2005 (Enhanced and Classic). */
  private void fillOriginal(ModSnapshot s) {
    scene.set(kDm, s.dmReady ? "running" : "not started", s.dmReady ? ModUiTheme.GREEN : ModUiTheme.TEXT_FAINT);
    scene.set(kBeat, s.activeBeatId >= 0 ? ModBeatText.title(s.activeBeatName) : "none", s.activeBeatId >= 0 ? ModUiTheme.GREEN : null);
    scene.set(kBeatId, s.activeBeatId >= 0 ? s.activeBeatId + "  " + s.activeBeatName : "-", ModUiTheme.TEXT_DIM);
    String about = ModStory.about(s);
    if (!about.equals(beatAbout.getText())) beatAbout.setText(about);
    scene.set(kStatus, s.beatStatus < 0 ? "-" : s.beatStatusName, null);
    scene.set(kCount, s.beatCount < 0 ? "-" : String.valueOf(s.beatCount), null);
    StringBuffer cf = new StringBuffer();
    for (int i = 0; i < s.conflictNames.length && i < 4; i++) {
      if (i > 0) cf.append(", ");
      cf.append(ModBeatText.title(s.conflictNames[i]));
    }
    if (s.conflictNames.length > 4) cf.append(" +").append(s.conflictNames.length - 4);
    scene.set(kConflict, cf.length() == 0 ? "-" : cf.toString(), ModUiTheme.TEXT_DIM);
    scene.set(kTension, Float.isNaN(s.tension) ? "-" : s.tensionLabel + "  /  " + ModUi.actName(s),
        Float.isNaN(s.tension) ? null : ModUi.tensionColor(s.tension));
    scene.set(kAff, s.affinityLabel, ModUi.affColor(s.affinity));
  }

  static JPanel logRow(ModLog.Entry e) {
    JPanel r = ModUiKit.line(8);
    ModUiKit.Lbl t = new ModUiKit.Lbl(e.timeText().substring(0, 8), ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_FAINT);
    ModUiKit.Badge b = ModUiKit.badge(e.levelName(), ModUiTheme.levelColor(e.level));
    ModUiKit.Lbl src = new ModUiKit.Lbl(e.source, ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
    src.setPreferredSize(new java.awt.Dimension(64, 18));
    Color c = e.level == ModLog.ERROR ? ModUiTheme.RED : (e.level == ModLog.WARN ? ModUiTheme.AMBER : ModUiTheme.TEXT);
    ModUiKit.Text m = new ModUiKit.Text(e.message, ModUiTheme.FONT_SMALL, c);
    r.add(t);
    r.add(b);
    r.add(src);
    r.add(m, ModUiKit.LineLayout.GROW);
    return r;
  }
}
