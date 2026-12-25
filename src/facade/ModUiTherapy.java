package facade;

import java.awt.Color;
import java.awt.Dimension;
import java.awt.Graphics;
import java.awt.Graphics2D;

import javax.swing.JPanel;
import javax.swing.SwingConstants;

/** Crisis calculus (3x3 scores), therapy game state and ending presets. */
final class ModUiTherapy extends ModUiPage {
  static final String[] TOPICS = { "Artist / advertising", "Facade (appearances)", "Rocky marriage" };
  static final String[] TOPIC_SHORT = { "AA", "F", "RM" };
  static final String[] FOCI = { "Grace", "Trip", "Relationship" };

  private final ScoreCell[] cells = new ScoreCell[9];
  private final ModUiKit.Lbl[] sums = new ModUiKit.Lbl[3];
  private final ModUiKit.Bar[] sumBars = new ModUiKit.Bar[3];
  private ModUiKit.Lbl verdict;
  private ModUiKit.KV kv;
  private int kMix, kThr, kTopic, kFocus, kMood;
  private ModUiKit.Seg topicSeg, focusSeg, moodSeg;
  private ModUiKit.Seg endingSeg;
  private ModUiKit.Switch finishNow;
  private ModUiKit.Text endingNote;
  private ModUiKit.Btn endingBtn;
  private int step = 1;

  ModUiTherapy() {
    super("therapy", "Therapy & Endings", "The crisis calculus decides which revelations happen and so which ending you get.",
        ModUiTheme.G_HEART);
    oldStory = true;
  }

  void build(ModUiKit.Body body) {
    // ---- calculus grid
    ModUiKit.Card g = new ModUiKit.Card("Crisis calculus", ModUiTheme.G_SLIDERS);
    final ModUiKit.Seg stepSeg = new ModUiKit.Seg(new String[] { "\u00b11", "\u00b12", "\u00b15" }, new int[] { 1, 2, 5 }, true, null,
        new ModUiKit.Pick() {
          public void picked(int v) {
            step = v;
          }
        });
    stepSeg.small();
    stepSeg.setSelectedValue(1);
    g.action(ModUiKit.dim("Step"));
    g.action(stepSeg);
    g.note("Rows are the three therapy topics, columns the focus. Scores in one column add up; a column that reaches "
        + "the threshold unlocks that revelation. All three = the best ending.");
    JPanel table = new JPanel(new java.awt.GridLayout(5, 4, 8, 8));
    table.setOpaque(false);
    table.add(ModUiKit.caption(""));
    for (int f = 0; f < 3; f++) table.add(head(FOCI[f], ModUiTheme.charColor(f == 2 ? -1 : f)));
    for (int t = 0; t < 3; t++) {
      ModUiKit.Lbl rl = new ModUiKit.Lbl(TOPICS[t], ModUiTheme.FONT_SMALL_BOLD, ModUiTheme.TEXT_DIM);
      table.add(rl);
      for (int f = 0; f < 3; f++) {
        ScoreCell c = new ScoreCell(59 + t, f);
        cells[t * 3 + f] = c;
        table.add(c);
      }
    }
    table.add(new ModUiKit.Lbl("Sum vs threshold", ModUiTheme.FONT_SMALL_BOLD, ModUiTheme.TEXT));
    for (int f = 0; f < 3; f++) {
      JPanel col = ModUiKit.column(4);
      sums[f] = new ModUiKit.Lbl("-", ModUiTheme.FONT_BOLD, ModUiTheme.TEXT);
      sums[f].setHorizontalAlignment(SwingConstants.CENTER);
      sumBars[f] = new ModUiKit.Bar();
      col.add(sums[f]);
      col.add(sumBars[f]);
      table.add(col);
    }
    JPanel tableWrap = new JPanel(new java.awt.BorderLayout()) {
      public Dimension getPreferredSize() {
        return new Dimension(400, 5 * 46 + 4 * 8);
      }
    };
    tableWrap.setOpaque(false);
    tableWrap.add(table);
    g.add(tableWrap);
    verdict = new ModUiKit.Lbl("", ModUiTheme.FONT_BOLD, ModUiTheme.TEXT);
    g.add(verdict);
    body.add(g);

    JPanel grid = ModUiKit.grid(2, 380, 12);
    body.add(grid);

    // ---- state
    ModUiKit.Card st = new ModUiKit.Card("Therapy game state", ModUiTheme.G_INFO);
    kv = new ModUiKit.KV(120);
    kMix = kv.row("Mix-ins played");
    kThr = kv.row("Threshold");
    kTopic = kv.row("Topic");
    kFocus = kv.row("Focus");
    kMood = kv.row("Narrative mood");
    st.add(kv);
    st.add(ModUiKit.caption("Set topic"));
    topicSeg = new ModUiKit.Seg(new String[] { "none", "AA", "Facade", "Marriage" }, new int[] { 58, 59, 60, 61 }, false, null,
        new ModUiKit.Pick() {
          public void picked(int v) {
            ModUi.result(ModStory.setTherapyTopic(v));
          }
        });
    topicSeg.small();
    st.add(dm(topicSeg));
    st.add(ModUiKit.caption("Set focus"));
    focusSeg = new ModUiKit.Seg(new String[] { "none", "Grace", "Trip", "Relationship" }, new int[] { -1, 0, 1, 2 }, false,
        new Color[] { null, ModUiTheme.GRACE, ModUiTheme.TRIP, null }, new ModUiKit.Pick() {
          public void picked(int v) {
            ModUi.result(ModStory.setTherapyFocus(v));
          }
        });
    focusSeg.small();
    st.add(dm(focusSeg));
    st.add(ModUiKit.caption("Set narrative mood"));
    String[] moods = new String[9];
    int[] mv = new int[9];
    moods[0] = "none";
    mv[0] = -1;
    for (int i = 0; i < 8; i++) {
      moods[i + 1] = ModGame.THERAPY_MOOD_NAMES[i];
      mv[i + 1] = i;
    }
    moodSeg = new ModUiKit.Seg(moods, mv, false, null, new ModUiKit.Pick() {
      public void picked(int v) {
        ModUi.result(ModStory.setTherapyMood(v));
      }
    });
    moodSeg.small();
    st.add(dm(moodSeg));
    st.note("Topic, focus and mood stick until the therapy game's next mix-in. The dot marks the live value.");
    grid.add(st);

    // ---- endings
    ModUiKit.Card en = new ModUiKit.Card("Ending presets", ModUiTheme.G_STAR);
    en.note("Rewrites the calculus so the chosen revelations happen. Works best during the therapy game (beat 33).");
    String[] names = new String[ModStory.ENDING_NAMES.length];
    for (int i = 0; i < names.length; i++) names[i] = ModStory.ENDING_NAMES[i];
    endingSeg = new ModUiKit.Seg(new String[] { "Best (GTR)", "No revelations", "Self only", "Relationship only",
        "Self + relationship" }, new int[] { 0, 1, 2, 3, 4 }, true, null, new ModUiKit.Pick() {
          public void picked(int v) {
            updateEndingNote();
          }
        });
    endingSeg.small();
    endingSeg.setSelectedValue(0);
    for (int i = 2; i < 5; i++) ModUiKit.tip(endingSeg.chips[i], "Experimental: " + names[i]);
    en.add(dm(endingSeg));
    endingNote = ModUiKit.text("");
    en.add(endingNote);
    finishNow = new ModUiKit.Switch("End the therapy game at its next check", true);
    en.add(dm(finishNow));
    endingBtn = ModUiKit.btn("Apply ending preset", ModUiKit.K_PRIMARY, ModUiTheme.G_STAR, new ModUiKit.Act() {
      void run() {
        int e = endingSeg.selected;
        int beat = ModUi.snap().activeBeatId;
        if (beat >= 0 && beat != 33 && !ModUi.confirm("Ending preset", "The therapy game (beat 33) is not running (beat "
            + beat + ").\nApplied now, the game may overwrite the scores or ignore them. Apply anyway?")) return;
        ModUi.result(ModStory.presetEnding(e, finishNow.isSelected()));
      }
    });
    JPanel eb = ModUiKit.line(8);
    eb.add(ModUiKit.filler(), ModUiKit.LineLayout.GROW);
    eb.add(dm(endingBtn));
    en.add(eb);
    updateEndingNote();
    grid.add(en);
  }

  private void updateEndingNote() {
    int e = endingSeg.selected;
    if (e < 0) e = 0;
    endingNote.setText(ModStory.ENDING_NAMES[e] + (e >= 2 ? ". Experimental: this ending has not been verified." : "."));
    endingNote.setForeground(e >= 2 ? ModUiTheme.AMBER : ModUiTheme.TEXT_DIM);
    endingBtn.experimental = e >= 2;
    endingBtn.repaint();
  }

  private static ModUiKit.Lbl head(String s, Color c) {
    ModUiKit.Lbl l = new ModUiKit.Lbl(s, ModUiTheme.FONT_SMALL_BOLD, c == null ? ModUiTheme.TEXT_DIM : c);
    l.setHorizontalAlignment(SwingConstants.CENTER);
    return l;
  }

  /** One calculus score with -/+ buttons (writes are relative, so a poll can never undo an edit). */
  final class ScoreCell extends JPanel {
    final int topic, focus;
    final ModUiKit.Lbl value;
    final ModUiKit.Btn minus, plus;
    int shown = Integer.MIN_VALUE;
    boolean shownKnown;

    ScoreCell(int topic, int focus) {
      super(new java.awt.BorderLayout(4, 0));
      this.topic = topic;
      this.focus = focus;
      setOpaque(false);
      setBorder(ModUiTheme.empty(6, 6, 6, 6));
      value = new ModUiKit.Lbl("-", ModUiTheme.FONT_BIG, ModUiTheme.TEXT);
      value.setHorizontalAlignment(SwingConstants.CENTER);
      minus = ModUiKit.iconBtn(ModUiTheme.G_MINUS, "Subtract the step from this score", new ModUiKit.Act() {
        void run() {
          ModUi.result(ModStory.therapyScore(ScoreCell.this.topic, ScoreCell.this.focus, -step));
        }
      });
      plus = ModUiKit.iconBtn(ModUiTheme.G_PLUS, "Add the step to this score", new ModUiKit.Act() {
        void run() {
          ModUi.result(ModStory.therapyScore(ScoreCell.this.topic, ScoreCell.this.focus, step));
        }
      });
      add(dm(minus), java.awt.BorderLayout.WEST);
      add(value, java.awt.BorderLayout.CENTER);
      add(dm(plus), java.awt.BorderLayout.EAST);
      ModUiKit.tip(this, TOPICS[topic - 59] + " / " + FOCI[focus]);
    }

    void set(int v, boolean known) {
      if (v == shown && known == shownKnown) return;
      shown = v;
      shownKnown = known;
      value.text(known ? String.valueOf(v) : "-");
      value.fg(v > 0 ? ModUiTheme.TEXT : ModUiTheme.TEXT_DIM);
      repaint();
    }

    protected void paintComponent(Graphics g) {
      Graphics2D g2 = ModUiTheme.aa(g);
      g2.setColor(ModUiTheme.INPUT);
      g2.fillRoundRect(0, 0, getWidth() - 1, getHeight() - 1, 10, 10);
      g2.setColor(shown > 0 ? ModUiTheme.alpha(ModUiTheme.charColor(focus == 2 ? -1 : focus), 120) : ModUiTheme.BORDER);
      g2.drawRoundRect(0, 0, getWidth() - 1, getHeight() - 1, 10, 10);
    }
  }

  void refresh(ModSnapshot s) {
    boolean known = s.dmReady;
    for (int i = 0; i < 9; i++) cells[i].set(s.therapyScores[i], known);
    int thr = Math.max(1, s.therapyThreshold);
    int reached = 0;
    for (int f = 0; f < 3; f++) {
      int v = s.therapyFocusSums[f];
      boolean ok = v >= s.therapyThreshold && s.therapyThreshold > 0;
      if (ok) reached++;
      sums[f].text(v + " / " + s.therapyThreshold);
      sums[f].fg(ok ? ModUiTheme.GREEN : ModUiTheme.TEXT);
      sumBars[f].set(v, thr, ok ? ModUiTheme.GREEN : ModUiTheme.ACCENT);
    }
    if (!known) {
      verdict.text("The drama manager is not running yet.");
      verdict.fg(ModUiTheme.TEXT_FAINT);
    } else if (s.therapyGTRReady) {
      verdict.text("All three revelations are reachable: best ending.");
      verdict.fg(ModUiTheme.GREEN);
    } else {
      verdict.text(reached + " of 3 revelations reached.");
      verdict.fg(reached > 0 ? ModUiTheme.AMBER : ModUiTheme.TEXT_DIM);
    }
    kv.set(kMix, s.therapyMixinsPlayed + "  (ends between " + s.therapyMinMixins + " and " + s.therapyMaxMixins + ")", null);
    kv.set(kThr, String.valueOf(s.therapyThreshold), null);
    kv.set(kTopic, s.therapyTopicName, null);
    kv.set(kFocus, s.therapyFocusName, s.therapyFocus >= 0 && s.therapyFocus < 2 ? ModUiTheme.charColor(s.therapyFocus) : null);
    kv.set(kMood, s.therapyMoodName, null);
    topicSeg.setLive(s.therapyTopic);
    focusSeg.setLive(s.therapyFocus);
    moodSeg.setLive(s.therapyMood);
  }
}
