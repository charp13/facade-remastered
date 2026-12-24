package facade;

import java.awt.Color;
import java.util.ArrayList;
import java.util.List;

import javax.swing.JComboBox;
import javax.swing.JPanel;
import javax.swing.ListSelectionModel;
import javax.swing.event.DocumentEvent;
import javax.swing.event.DocumentListener;
import javax.swing.event.ListSelectionEvent;
import javax.swing.event.ListSelectionListener;

/** Beats, story values, acts and the end of the story. */
final class ModUiStory extends ModUiPage {
  private ModUiKit.KV cur;
  private ModUiKit.Text curAbout;
  private int kBeatId;
  private int kBeat, kStatus, kAbort, kCount, kPrev, kConflict;
  private JComboBox failReason;
  private ModUiKit.Seg affSeg, tensionSeg;
  private JComboBox actMethod;
  private ModUiKit.Field svName, svValue;
  private ModUiKit.Text svOut;
  private ModUiKit.Table beatTable;
  private ModUiKit.RowsModel beatModel;
  private ModUiKit.Field beatFilter;
  private ModUiKit.Seg beatStatusFilter;
  private ModUiKit.Lbl beatInfo, beatCount;
  private ModUiKit.Btn forceBtn;
  private ModUiKit.Field forceTimeout;
  private ModStory.BeatInfo[] beatsShown = new ModStory.BeatInfo[0];
  private ModStory.BeatInfo[] lastBeats;
  private String lastFilter = "";
  private int lastStatusFilter = -99;

  ModUiStory() {
    super("story", "Story", "Drive the drama manager: beats, affinity, tension, acts and the ending.", ModUiTheme.G_BOOK);
  }

  void build(ModUiKit.Body body) {
    JPanel grid = ModUiKit.grid(2, 380, 12);
    body.add(grid);

    // ---- current beat
    ModUiKit.Card c = new ModUiKit.Card("Current beat", ModUiTheme.G_PLAY);
    cur = new ModUiKit.KV(110);
    kBeat = cur.row("Beat");
    kBeatId = cur.row("Beat id");
    kStatus = cur.row("Status");
    kAbort = cur.row("Abort reason");
    kCount = cur.row("Beats played");
    kPrev = cur.row("Previous");
    kConflict = cur.row("Candidates");
    c.add(cur);
    curAbout = ModUiKit.text("");
    curAbout.setForeground(ModUiTheme.TEXT_DIM);
    c.add(curAbout);
    JPanel b1 = ModUiKit.wrap(6, 6);
    b1.add(dm(ModUiKit.btn("Succeed", ModUiKit.K_PRIMARY, ModUiTheme.G_CHECK, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModStory.succeedBeat());
      }
    }).tip("Ends the current beat as a success through the drama manager (moderate).")));
    failReason = ModUiKit.combo(ModGame.ABORT_REASON_NAMES);
    ModUiKit.tip(failReason, "Abort reason passed to the drama manager");
    b1.add(dm(ModUiKit.btn("Fail / skip", ModUiKit.K_WARN, ModUiTheme.G_SKIP, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModStory.failBeat(failReason.getSelectedIndex()));
      }
    }).tip("Aborts the current beat with the selected reason; the drama manager picks the next beat (moderate).")));
    b1.add(dm(failReason));
    c.add(b1);
    c.add(ModUiKit.caption("Alternative route (beat status WME)"));
    JPanel b2 = ModUiKit.wrap(6, 6);
    b2.add(dm(ModUiKit.btn("Mark completed", ModUiTheme.G_CHECK, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModStory.skipBeatViaStatus(false, 0));
      }
    }).experimental().tip("Sets BeatStatusWME to 'completed' (5). Use if Succeed does not move on.")));
    b2.add(dm(ModUiKit.btn("Mark aborted", ModUiTheme.G_STOP, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModStory.skipBeatViaStatus(true, failReason.getSelectedIndex()));
      }
    }).experimental().tip("Sets BeatStatusWME to 'aborted' (6) with the selected reason.")));
    c.add(b2);
    grid.add(c);

    // ---- story values
    ModUiKit.Card v = new ModUiKit.Card("Story values", ModUiTheme.G_SLIDERS);
    v.add(ModUiKit.caption("Affinity (who the player sides with)"));
    affSeg = new ModUiKit.Seg(new String[] { "Grace++", "Grace", "Neutral", "Trip", "Trip++" }, new int[] { -2, -1, 0, 1, 2 },
        false, new Color[] { ModUiTheme.GRACE, ModUiTheme.GRACE, ModUiTheme.TEXT_DIM, ModUiTheme.TRIP, ModUiTheme.TRIP },
        new ModUiKit.Pick() {
          public void picked(int val) {
            ModUi.result(ModStory.setAffinity(val));
          }
        });
    affSeg.small();
    ModUiKit.tip(affSeg, "Click to set. The dot marks the live value. Past tension 1 the game re-randomises 'Neutral'.");
    v.add(dm(affSeg));
    v.add(ModUiKit.caption("Tension"));
    tensionSeg = new ModUiKit.Seg(new String[] { "1 - calm", "2 - rising", "3 - crisis" }, new int[] { 1, 2, 3 }, false,
        new Color[] { ModUiTheme.GREEN, ModUiTheme.AMBER, ModUiTheme.RED }, new ModUiKit.Pick() {
          public void picked(int val) {
            ModUi.result(ModStory.setTension(val));
          }
        });
    tensionSeg.small();
    v.add(dm(tensionSeg));
    v.add(ModUiKit.caption("Jump to act"));
    actMethod = ModUiKit.combo(new String[] { "End beat via drama manager", "End beat via beat status" });
    JPanel acts = ModUiKit.wrap(6, 6);
    acts.add(dm(ModUiKit.btn("Act II", ModUiTheme.G_ARROW_R, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModStory.jumpToAct(2, actMethod.getSelectedIndex()));
      }
    }).tip("Tension 2 + picks a side if affinity is neutral, then ends the current beat.")));
    acts.add(dm(ModUiKit.btn("Act III (crisis)", ModUiTheme.G_ARROW_R, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModStory.jumpToAct(3, actMethod.getSelectedIndex()));
      }
    }).tip("Tension 3 + picks a side if affinity is neutral, then ends the current beat.")));
    acts.add(dm(actMethod));
    v.add(acts);
    v.add(ModUiKit.caption("Any story value (StoryMemory)"));
    svName = ModUiKit.field(180, "WME class", "TensionStoryValueWME");
    svValue = ModUiKit.field(70, "value", null);
    JPanel sv = ModUiKit.wrap(6, 6);
    sv.add(dm(svName));
    sv.add(dm(svValue));
    sv.add(dm(ModUiKit.btn("Set", ModUiTheme.G_CHECK, new ModUiKit.Act() {
      void run() {
        float v = svValue.floatValue(Float.NaN);
        if (Float.isNaN(v) || Float.isInfinite(v)) {
          ModUi.toast("Type a number in the value box first", ModLog.WARN);
          return;
        }
        ModUi.result(ModStory.setStoryValue(svName.getText(), v));
      }
    })));
    sv.add(dm(ModUiKit.btn("Read", ModUiTheme.G_REFRESH, new ModUiKit.Act() {
      void run() {
        svOut.setText("Reading...");
        ModUi.async("Read story values", new ModEngine.Query() {
          public Object query() {
            return ModStory.storyValues();
          }
        }, new ModUi.Done() {
          public void done(Object value, Throwable error) {
            if (error != null) {
              svOut.setText("Failed: " + error);
              return;
            }
            List l = (List) value;
            StringBuffer sb = new StringBuffer();
            for (int i = 0; i < l.size(); i++) {
              String[] kv = (String[]) l.get(i);
              sb.append(kv[0]).append(" = ").append(kv[1]).append('\n');
            }
            svOut.setText(sb.length() == 0 ? "No story values yet." : sb.toString().trim());
          }
        });
      }
    })));
    v.add(sv);
    svOut = ModUiKit.text("");
    v.add(svOut);
    grid.add(v);

    // ---- beats
    ModUiKit.Card bc = new ModUiKit.Card("All beats", ModUiTheme.G_LIST);
    beatCount = ModUiKit.dim("");
    bc.action(beatCount);
    beatFilter = ModUiKit.field(10, "Filter by id or name", null);
    beatFilter.getDocument().addDocumentListener(new DocumentListener() {
      public void insertUpdate(DocumentEvent e) {
        fillBeats(true);
      }

      public void removeUpdate(DocumentEvent e) {
        fillBeats(true);
      }

      public void changedUpdate(DocumentEvent e) {
        fillBeats(true);
      }
    });
    beatStatusFilter = new ModUiKit.Seg(new String[] { "All", "Active", "Candidates", "Pool", "Used" },
        new int[] { 0, 1, 2, 3, 4 }, true, null, new ModUiKit.Pick() {
          public void picked(int val) {
            fillBeats(true);
          }
        });
    beatStatusFilter.small();
    beatStatusFilter.setSelectedValue(0);
    JPanel ft = ModUiKit.line(8);
    ft.add(beatFilter, ModUiKit.LineLayout.GROW);
    ft.add(beatStatusFilter);
    bc.add(ft);
    beatModel = new ModUiKit.RowsModel(new String[] { "Id", "Beat", "What happens", "Status", "Priority", "Weight", "Prob.", "Force" });
    beatTable = new ModUiKit.Table(beatModel);
    beatTable.widths(new int[] { 40, 210, 190, 80, 60, 60, 50, 180 });
    beatTable.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
    beatTable.getSelectionModel().addListSelectionListener(new ListSelectionListener() {
      public void valueChanged(ListSelectionEvent e) {
        updateForce();
      }
    });
    bc.add(ModUiKit.framed(ModUiKit.scroll(beatTable, ModUiTheme.INPUT, 260)));
    beatInfo = ModUiKit.dim("Select a beat.");
    forceTimeout = ModUiKit.field(64, "ms", "5000");
    ModUiKit.tip(forceTimeout, "How long to wait for the drama manager to pick the beat (1000..10000 ms)");
    forceBtn = ModUiKit.btn("Force this beat", ModUiKit.K_DANGER, ModUiTheme.G_BOLT, new ModUiKit.Act() {
      void run() {
        ModStory.BeatInfo b = selectedBeat();
        if (b == null) return;
        if (!ModUi.confirm("Force beat", "Force beat " + b.id + " " + b.name + " now?\n\n"
            + "This is risky and experimental: it ends the current beat and makes the drama manager choose this one. "
            + "The story can stall if the beat's situation does not fit.\nSave a stageplay first if you care about this run.")) return;
        ModUi.result(ModStory.forceBeat(b.name, forceTimeout.intValue(5000)));
      }
    }).experimental();
    forceBtn.tip("Only beats still in the pool that are current candidates (or 31-35) can be forced.");
    JPanel fb = ModUiKit.line(8);
    fb.add(beatInfo, ModUiKit.LineLayout.GROW);
    fb.add(forceTimeout);
    fb.add(forceBtn);
    bc.add(fb);
    body.add(bc);

    // ---- end
    ModUiKit.Card end = new ModUiKit.Card("End the story", ModUiTheme.G_STOP);
    end.badge(ModUiKit.risk(ModGame.RISK_RISKY));
    end.note("Terminates the drama immediately (the characters stop; you can still save the stageplay). For a real "
        + "ending use the Therapy & Endings page.");
    JPanel endRow = ModUiKit.line(8);
    endRow.add(ModUiKit.filler(), ModUiKit.LineLayout.GROW);
    end.add(endRow);
    endRow.add(dm(ModUiKit.btn("End story now", ModUiKit.K_DANGER, ModUiTheme.G_STOP, new ModUiKit.Act() {
      void run() {
        if (ModUi.confirm("End story", "End the story now? This cannot be undone for this run.")) {
          ModUi.result(ModStory.endStory());
        }
      }
    })));
    body.add(end);
  }

  private ModStory.BeatInfo selectedBeat() {
    int r = beatTable.getSelectedRow();
    return r >= 0 && r < beatsShown.length ? beatsShown[r] : null;
  }

  private void updateForce() {
    ModStory.BeatInfo b = selectedBeat();
    ModSnapshot s = ModUi.snap();
    if (b == null) {
      beatInfo.text("Select a beat to see whether it can be forced.");
      beatInfo.fg(ModUiTheme.TEXT_DIM);
      forceBtn.setEnabled(false);
      return;
    }
    ModUiKit.tip(beatInfo, ModBeatText.describe(b.name));
    beatInfo.text(b.id + " " + ModBeatText.title(b.name) + ": " + (b.forceable ? "can be forced (" + b.forceNote + ")" : b.forceNote));
    beatInfo.fg(b.forceable ? ModUiTheme.TEXT : ModUiTheme.TEXT_DIM);
    forceBtn.setEnabled(b.forceable && s.dmReady);
  }

  private static Color statusColor(String st) {
    if ("ACTIVE".equals(st)) return ModUiTheme.GREEN;
    if ("CONFLICT".equals(st)) return ModUiTheme.ACCENT_HI;
    if ("USED".equals(st)) return ModUiTheme.TEXT_FAINT;
    return ModUiTheme.TEXT_DIM;
  }

  private static String statusName(String st) {
    if ("CONFLICT".equals(st)) return "candidate";
    return st == null ? "" : st.toLowerCase();
  }

  private void fillBeats(boolean force) {
    ModSnapshot s = ModUi.snap();
    String q = beatFilter.getText().trim().toLowerCase();
    int sf = beatStatusFilter.selected;
    if (!force && s.beats == lastBeats && q.equals(lastFilter) && sf == lastStatusFilter) return;
    lastBeats = s.beats;
    lastFilter = q;
    lastStatusFilter = sf;
    ModStory.BeatInfo sel = selectedBeat();
    String selKey = sel == null ? null : String.valueOf(sel.id);
    ArrayList keep = new ArrayList(), rows = new ArrayList();
    String[] want = { null, "ACTIVE", "CONFLICT", "POOL", "USED" };
    for (int i = 0; i < s.beats.length; i++) {
      ModStory.BeatInfo b = s.beats[i];
      if (sf > 0 && !want[sf].equals(b.status)) continue;
      if (q.length() > 0 && (b.id + " " + b.name + " " + ModBeatText.title(b.name) + " " + ModBeatText.describe(b.name)).toLowerCase().indexOf(q) < 0) continue;
      keep.add(b);
      Color c = statusColor(b.status);
      rows.add(new Object[] { ModUiKit.styled(String.valueOf(b.id), c), ModUiKit.styled(b.name, "USED".equals(b.status) ? ModUiTheme.TEXT_FAINT : null),
          ModUiKit.styled(ModBeatText.title(b.name), "USED".equals(b.status) ? ModUiTheme.TEXT_FAINT : ModUiTheme.TEXT),
          ModUiKit.styled(statusName(b.status), c), f(b.staticPriority), f(b.staticWeight), f(b.probability),
          ModUiKit.styled(b.forceable ? "yes - " + b.forceNote : b.forceNote, b.forceable ? ModUiTheme.AMBER : ModUiTheme.TEXT_FAINT) });
    }
    beatsShown = (ModStory.BeatInfo[]) keep.toArray(new ModStory.BeatInfo[keep.size()]);
    if (beatModel.setRows(rows) && selKey != null) ModUiKit.selectWhere(beatTable, 0, selKey);
    beatCount.text(s.beats.length == 0 ? (s.dmReady ? "loading..." : "drama manager not running") : beatsShown.length + " of " + s.beats.length);
    updateForce();
  }

  void refresh(ModSnapshot s) {
    cur.set(kBeat, s.activeBeatId >= 0 ? ModBeatText.title(s.activeBeatName) : "none", s.activeBeatId >= 0 ? ModUiTheme.GREEN : ModUiTheme.TEXT_FAINT);
    cur.set(kBeatId, s.activeBeatId >= 0 ? s.activeBeatId + "  " + s.activeBeatName : "-", ModUiTheme.TEXT_DIM);
    String about = s.activeBeatId >= 0 ? ModBeatText.describe(s.activeBeatName) : "";
    if (!about.equals(curAbout.getText())) curAbout.setText(about);
    cur.set(kStatus, s.beatStatus < 0 ? "-" : s.beatStatusName, null);
    cur.set(kAbort, s.beatAbortReason < 0 || s.beatStatus != 6 ? "-" : ModGame.abortReasonName(s.beatAbortReason), null);
    cur.set(kCount, s.beatCount < 0 ? "-" : String.valueOf(s.beatCount), null);
    cur.set(kPrev, s.previousBeatId < 0 ? "-" : ModBeatText.title(ModGame.beatIdName(s.previousBeatId)) + "  (" + s.previousBeatId + ")", ModUiTheme.TEXT_DIM);
    StringBuffer cf = new StringBuffer();
    for (int i = 0; i < s.conflictNames.length; i++) cf.append(i > 0 ? ", " : "").append(ModBeatText.title(s.conflictNames[i]));
    cur.set(kConflict, cf.length() == 0 ? "-" : cf.toString(), ModUiTheme.TEXT_DIM);
    affSeg.setLive(s.affinity);
    tensionSeg.setLive(Float.isNaN(s.tension) ? -1 : Math.round(s.tension));
    fillBeats(false);
  }
}
