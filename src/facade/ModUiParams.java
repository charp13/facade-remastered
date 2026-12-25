package facade;

import java.awt.Color;
import java.awt.Dimension;
import java.util.ArrayList;
import java.util.List;

import javax.swing.JComboBox;
import javax.swing.JComponent;
import javax.swing.JPanel;
import javax.swing.JTextArea;
import javax.swing.ListSelectionModel;
import javax.swing.event.DocumentEvent;
import javax.swing.event.DocumentListener;
import javax.swing.event.ListSelectionEvent;
import javax.swing.event.ListSelectionListener;

/**
 * Structured parameter editors generated from ModParams (labels, descriptions, enum names, ranges, access and
 * risk), plus a collapsible raw inspector for static fields and working-memory dumps.
 */
final class ModUiParams extends ModUiPage {
  private ModUiKit.Field search;
  private ModUiKit.Seg groupSeg;
  private ModUiKit.Switch editableOnly;
  private ModUiKit.Lbl countLbl;
  private final ArrayList rows = new ArrayList();
  private final ArrayList groupHeads = new ArrayList();
  private JPanel list;

  // raw inspector
  private JPanel rawBody;
  ModUiKit.Btn rawToggle;
  private JComboBox rawClass;
  private ModUiKit.Table rawTable;
  private ModUiKit.RowsModel rawModel;
  private ModParams.RawField[] rawFields = new ModParams.RawField[0];
  private ModUiKit.Field rawValue;
  private ModUiKit.Btn rawSet;
  private ModUiKit.Lbl rawInfo;
  private JComboBox memCombo, wmeCombo;
  private JTextArea dump;

  ModUiParams() {
    super("params", "Parameters", "Every decoded game parameter with its meaning, range and current value.", ModUiTheme.G_SLIDERS);
  }

  void build(ModUiKit.Body body) {
    ModUiKit.Card f = new ModUiKit.Card(null, -1);
    search = ModUiKit.field(10, "Search parameters (name, key or description)", null);
    search.getDocument().addDocumentListener(new DocumentListener() {
      public void insertUpdate(DocumentEvent e) {
        applyFilter();
      }

      public void removeUpdate(DocumentEvent e) {
        applyFilter();
      }

      public void changedUpdate(DocumentEvent e) {
        applyFilter();
      }
    });
    editableOnly = new ModUiKit.Switch("Editable only", false);
    editableOnly.addActionListener(new ModUiKit.Act() {
      void run() {
        applyFilter();
      }
    });
    countLbl = ModUiKit.dim("");
    JPanel top = ModUiKit.line(10);
    top.add(search, ModUiKit.LineLayout.GROW);
    top.add(editableOnly);
    top.add(countLbl);
    f.add(top);
    String[] gl = new String[ModParams.GROUPS.length + 1];
    int[] gv = new int[gl.length];
    gl[0] = "All groups";
    gv[0] = -1;
    for (int i = 0; i < ModParams.GROUPS.length; i++) {
      gl[i + 1] = ModParams.GROUPS[i];
      gv[i + 1] = i;
    }
    groupSeg = new ModUiKit.Seg(gl, gv, true, null, new ModUiKit.Pick() {
      public void picked(int v) {
        applyFilter();
      }
    });
    groupSeg.small();
    groupSeg.setSelectedValue(-1);
    f.add(groupSeg);
    f.add(ModUiKit.text("Values refresh every couple of seconds. Your edits are never overwritten: pick or type a value "
        + "and press Set. Read-only values are maintained by the game; 'no effect' fields exist but the game never reads them."));
    if (ModScene.tonight()) f.add(ModUiKit.text("Tonight is a Remastered evening: only the moods have an effect. The "
        + "other values belong to the original story, which is silent."));
    body.add(f);

    list = ModUiKit.column(8);
    ModParams.Param[] all = ModParams.all();
    String group = null;
    for (int i = 0; i < all.length; i++) {
      if (!all[i].group.equals(group)) {
        group = all[i].group;
        GroupHead h = new GroupHead(group);
        groupHeads.add(h);
        list.add(h);
      }
      ParamRow r = new ParamRow(all[i]);
      rows.add(r);
      list.add(r);
    }
    body.add(list);
    body.add(rawCard());
    applyFilter();
  }

  // =====================================================================================
  // rows
  // =====================================================================================

  final class GroupHead extends JPanel {
    final String group;
    final ModUiKit.Lbl count;

    GroupHead(String group) {
      super(new ModUiKit.LineLayout(8));
      this.group = group;
      setOpaque(false);
      setBorder(ModUiTheme.empty(10, 2, 0, 2));
      add(new ModUiKit.Lbl(group, ModUiTheme.FONT_H2, ModUiTheme.ACCENT_HI));
      count = ModUiKit.dim("");
      add(count);
      add(ModUiKit.filler(), ModUiKit.LineLayout.GROW);
    }
  }

  /** Moods work in every evening; every other parameter belongs to the original story. */
  private JComponent gate(ModParams.Param p, JComponent c) {
    return ModParams.G_GRACE_MOOD.equals(p.group) || ModParams.G_TRIP_MOOD.equals(p.group) ? ready(c) : dm(c);
  }

  /** One parameter: description on the left; live value, editor and Set on the right. */
  final class ParamRow extends ModUiKit.Card {
    final ModParams.Param p;
    final ModUiKit.Lbl value;
    final JComponent editor;
    final ModUiKit.Btn set;
    String lastRaw;

    ParamRow(ModParams.Param p) {
      super(null, -1);
      this.p = p;
      setLayout(new ModUiKit.LineLayout(12));
      setBorder(ModUiTheme.empty(8, 12, 8, 10));
      JPanel left = ModUiKit.column(2);
      JPanel head = ModUiKit.wrap(6, 2);
      head.add(new ModUiKit.Lbl(p.label, ModUiTheme.FONT_BOLD, p.editable() ? ModUiTheme.TEXT : ModUiTheme.TEXT_DIM));
      if (p.access == ModParams.ACCESS_READ_ONLY) head.add(ModUiKit.badge("READ-ONLY", ModUiTheme.BLUE));
      else if (p.access == ModParams.ACCESS_NO_EFFECT) {
        ModUiKit.Badge b = ModUiKit.badge("NO EFFECT", ModUiTheme.TEXT_FAINT);
        ModUiKit.tip(b, "The game never reads this field; changing it would do nothing, so it is not editable.");
        head.add(b);
      } else if (p.risk > ModGame.RISK_SAFE) head.add(ModUiKit.risk(p.risk));
      left.add(head);
      left.add(new ModUiKit.Text(p.description, ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM));
      left.add(new ModUiKit.Lbl(p.key + "  -  " + p.typeName() + range(p), ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_FAINT));
      add(left, ModUiKit.LineLayout.GROW);

      value = new ModUiKit.Lbl("-", ModUiTheme.FONT_BOLD, ModUiTheme.TEXT) {
        public Dimension getPreferredSize() {
          return new Dimension(150, 20);
        }
      };
      ModUiKit.tip(value, "Current value in the game");
      add(value);
      if (p.editable()) {
        if (p.enumValues != null || p.type == ModParams.TYPE_BOOL) {
          Object[] items;
          if (p.type == ModParams.TYPE_BOOL) items = new Object[] { "false", "true" };
          else {
            items = new Object[p.enumValues.length];
            for (int i = 0; i < items.length; i++) items[i] = p.enumValues[i] + "  " + p.enumLabels[i];
          }
          final JComboBox cb = ModUiKit.combo(items);
          cb.setSelectedIndex(-1);
          editor = new JPanel(new java.awt.BorderLayout()) {
            public Dimension getPreferredSize() {
              return new Dimension(190, 30);
            }
          };
          editor.setOpaque(false);
          editor.add(cb);
          set = ModUiKit.btn("Set", ModUiTheme.G_CHECK, new ModUiKit.Act() {
            void run() {
              int i = cb.getSelectedIndex();
              if (i < 0) {
                ModUi.toast("Pick a value first", ModLog.WARN);
                return;
              }
              String v = ParamRow.this.p.type == ModParams.TYPE_BOOL ? (i == 1 ? "true" : "false")
                  : String.valueOf(ParamRow.this.p.enumValues[i]);
              ModUi.result(ModParams.set(ParamRow.this.p, v));
            }
          });
          gate(p, cb);
        } else {
          final ModUiKit.Field fld = ModUiKit.field(190, hint(p), null);
          editor = fld;
          set = ModUiKit.btn("Set", ModUiTheme.G_CHECK, new ModUiKit.Act() {
            void run() {
              if (fld.getText().trim().length() == 0) {
                ModUi.toast("Type a value first", ModLog.WARN);
                return;
              }
              ModUi.result(ModParams.set(ParamRow.this.p, fld.getText()));
            }
          });
          fld.addActionListener(new ModUiKit.Act() {
            void run() {
              set.doClick();
            }
          });
          gate(p, fld);
        }
        set.compact();
        add(editor);
        add(gate(p, set));
      } else {
        editor = null;
        set = null;
        ModUiKit.Btn probe = ModUiKit.btn("Set", ModUiTheme.G_CHECK, null);
        probe.compact();
        final int spaceW = 190 + 12 + probe.getPreferredSize().width;
        JComponent spacer = new JPanel() {
          public Dimension getPreferredSize() {
            return new Dimension(spaceW, 10);
          }
        };
        spacer.setOpaque(false);
        add(spacer);
      }
    }

    boolean matches(String q, int group, boolean editOnly) {
      if (editOnly && !p.editable()) return false;
      if (group >= 0 && !p.group.equals(ModParams.GROUPS[group])) return false;
      if (q.length() == 0) return true;
      return (p.label + " " + p.key + " " + p.description).toLowerCase().indexOf(q) >= 0;
    }

    void update(String raw) {
      if (ModUiKit.eq(raw, lastRaw)) return;
      lastRaw = raw;
      String shown = raw == null ? "-" : p.display(raw);
      value.text(shown.length() > 24 ? shown.substring(0, 23) + "..." : shown);
      ModUiKit.tip(value, "Current value: " + shown);
      boolean na = raw == null || raw.startsWith("n/a") || raw.startsWith("err");
      value.fg(na ? ModUiTheme.TEXT_FAINT : (p.editable() ? ModUiTheme.TEXT : ModUiTheme.TEXT_DIM));
    }
  }

  static String range(ModParams.Param p) {
    if (p.enumValues != null) return "  -  " + p.enumValues.length + " values";
    if (!Float.isNaN(p.min) && !Float.isNaN(p.max)) return "  -  range " + num(p, p.min) + " .. " + num(p, p.max);
    return "";
  }

  static String hint(ModParams.Param p) {
    if (!Float.isNaN(p.min) && !Float.isNaN(p.max)) return num(p, p.min) + " .. " + num(p, p.max);
    return p.typeName();
  }

  static String num(ModParams.Param p, float v) {
    if (p.type == ModParams.TYPE_INT || p.type == ModParams.TYPE_LONG) return String.valueOf(Math.round(v));
    return ModGame.fmt(v);
  }

  private void applyFilter() {
    String q = search.getText().trim().toLowerCase();
    int g = groupSeg.selected;
    boolean ed = editableOnly.isSelected();
    int shown = 0;
    int[] perGroup = new int[groupHeads.size()];
    for (int i = 0; i < rows.size(); i++) {
      ParamRow r = (ParamRow) rows.get(i);
      boolean vis = r.matches(q, g, ed);
      if (r.isVisible() != vis) r.setVisible(vis);
      if (vis) {
        shown++;
        for (int h = 0; h < groupHeads.size(); h++) if (((GroupHead) groupHeads.get(h)).group.equals(r.p.group)) perGroup[h]++;
      }
    }
    for (int h = 0; h < groupHeads.size(); h++) {
      GroupHead gh = (GroupHead) groupHeads.get(h);
      gh.setVisible(perGroup[h] > 0);
      gh.count.text(perGroup[h] + " parameter" + (perGroup[h] == 1 ? "" : "s"));
    }
    countLbl.text(shown + " of " + rows.size());
    relayout();
  }

  // =====================================================================================
  // raw inspector
  // =====================================================================================

  private ModUiKit.Card rawCard() {
    ModUiKit.Card c = new ModUiKit.Card("Raw inspector (advanced)", ModUiTheme.G_SEARCH);
    rawToggle = ModUiKit.btn("Show", ModUiKit.K_GHOST, ModUiTheme.G_CHEV_R, new ModUiKit.Act() {
      void run() {
        boolean v = !rawBody.isVisible();
        rawBody.setVisible(v);
        rawToggle.setText(v ? "Hide" : "Show");
        rawToggle.glyph = v ? ModUiTheme.G_CHEV_D : ModUiTheme.G_CHEV_R;
        rawToggle.revalidate();
        relayout();
        if (v && rawModel.getRowCount() == 0) loadRaw();
      }
    });
    c.action(rawToggle);
    c.note("Public static fields of the game's classes and a working-memory dumper, for power users. Constant tables are "
        + "shown read-only.");
    rawBody = ModUiKit.column(10);
    rawBody.setVisible(false);
    rawClass = ModUiKit.editableCombo(ModParams.RAW_CLASSES);
    JPanel r1 = ModUiKit.line(8);
    r1.add(rawClass, ModUiKit.LineLayout.GROW);
    r1.add(ModUiKit.btn("Load", ModUiTheme.G_REFRESH, new ModUiKit.Act() {
      void run() {
        loadRaw();
      }
    }));
    rawBody.add(r1);
    rawModel = new ModUiKit.RowsModel(new String[] { "Field", "Type", "Value", "Writable" });
    rawTable = new ModUiKit.Table(rawModel);
    rawTable.widths(new int[] { 260, 70, 220, 70 });
    rawTable.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
    rawTable.getSelectionModel().addListSelectionListener(new ListSelectionListener() {
      public void valueChanged(ListSelectionEvent e) {
        if (e.getValueIsAdjusting()) return;
        ModParams.RawField f = rawField(rawTable.getSelectedRow());
        rawSet.setEnabled(f != null && f.editable);
        rawInfo.text(f == null ? "" : f.name + (f.editable ? "" : " (constant)"));
        if (f != null) rawValue.setText(f.value);
      }
    });
    rawBody.add(ModUiKit.framed(ModUiKit.scroll(rawTable, ModUiTheme.INPUT, 220)));
    rawInfo = ModUiKit.dim("");
    rawValue = ModUiKit.field(160, "new value", null);
    rawSet = ModUiKit.btn("Set field", ModUiKit.K_WARN, ModUiTheme.G_CHECK, new ModUiKit.Act() {
      void run() {
        ModParams.RawField f = rawField(rawTable.getSelectedRow());
        if (f == null) return;
        ModUi.result(ModParams.rawSetStatic(rawClass.getSelectedItem().toString().trim(), f.name, rawValue.getText()));
      }
    });
    rawSet.setEnabled(false);
    JPanel r2 = ModUiKit.line(8);
    r2.add(rawInfo, ModUiKit.LineLayout.GROW);
    r2.add(rawValue);
    r2.add(rawSet);
    rawBody.add(r2);

    rawBody.add(ModUiKit.separator());
    rawBody.add(ModUiKit.caption("Working memory dump"));
    memCombo = ModUiKit.combo(ModParams.memoryNames());
    wmeCombo = ModUiKit.editableCombo(new Object[0]);
    JPanel r3 = ModUiKit.wrap(8, 6);
    r3.add(memCombo);
    r3.add(ModUiKit.btn("List classes", ModUiTheme.G_LIST, new ModUiKit.Act() {
      void run() {
        Object m = memCombo.getSelectedItem();
        if (m == null) return;
        dump.setText("Listing WME classes...");
        ModParams.wmeClassesAsync(m.toString(), new ModEngine.Callback() {
          public void done(final Object value, final Throwable error) {
            javax.swing.SwingUtilities.invokeLater(new Runnable() {
              public void run() {
                showClasses(value, error);
              }
            });
          }
        });
      }
    }));
    r3.add(wmeCombo);
    r3.add(ModUiKit.btn("Dump", ModUiTheme.G_DOC, new ModUiKit.Act() {
      void run() {
        Object m = memCombo.getSelectedItem();
        Object w = wmeCombo.getSelectedItem();
        if (m == null || w == null || w.toString().trim().length() == 0) {
          ModUi.toast("Pick a memory and a WME class", ModLog.WARN);
          return;
        }
        String cls = w.toString().trim();
        int sp = cls.indexOf(' ');
        if (sp > 0) cls = cls.substring(0, sp);
        dump.setText("Dumping " + cls + "...");
        ModParams.dumpWMEsAsync(m.toString(), cls, new ModEngine.Callback() {
          public void done(final Object value, final Throwable error) {
            javax.swing.SwingUtilities.invokeLater(new Runnable() {
              public void run() {
                dump.setText(error != null ? "Failed: " + error : String.valueOf(value));
                dump.setCaretPosition(0);
              }
            });
          }
        });
      }
    }));
    r3.add(ModUiKit.iconBtn(ModUiTheme.G_COPY, "Copy the dump", new ModUiKit.Act() {
      void run() {
        ModUi.copy(dump.getText());
      }
    }));
    rawBody.add(r3);
    dump = ModUiKit.area(true);
    dump.setText("Runs on the mod's worker thread, never on the UI thread.");
    rawBody.add(ModUiKit.framed(ModUiKit.scroll(dump, ModUiTheme.INPUT, 220)));
    c.add(rawBody);
    return c;
  }

  private void showClasses(Object value, Throwable error) {
    if (error != null) {
      dump.setText("Failed: " + error);
      return;
    }
    List l = (List) value;
    wmeCombo.removeAllItems();
    for (int i = 0; i < l.size(); i++) {
      Object[] e = (Object[]) l.get(i);
      wmeCombo.addItem(e[0] + "  (" + e[1] + ")");
    }
    dump.setText(l.size() == 0 ? "No WMEs in this memory (is the game running?)." : l.size() + " WME classes. Pick one and press Dump.");
  }

  private ModParams.RawField rawField(int row) {
    return row >= 0 && row < rawFields.length ? rawFields[row] : null;
  }

  private void loadRaw() {
    Object o = rawClass.getSelectedItem();
    if (o == null) return;
    String cls = o.toString().trim();
    ModParams.RawField[] fs = ModParams.rawStatics(cls);
    boolean constant = ModParams.isConstantOnly(cls);
    rawFields = fs;
    ArrayList rws = new ArrayList();
    for (int i = 0; i < fs.length; i++) {
      Color c = fs[i].editable && !constant ? null : ModUiTheme.TEXT_DIM;
      rws.add(new Object[] { ModUiKit.styled(fs[i].name, c), ModUiKit.styled(fs[i].type, ModUiTheme.TEXT_FAINT),
          ModUiKit.styled(fs[i].value, c), ModUiKit.styled(fs[i].editable && !constant ? "yes" : "no", fs[i].editable ? ModUiTheme.GREEN : ModUiTheme.TEXT_FAINT) });
    }
    rawModel.setRows(rws);
    rawInfo.text(fs.length == 0 ? "No such class or no public static fields" : fs.length + " fields" + (constant ? " (constant table)" : ""));
  }

  /** The page may have been built before the game had made its memories. */
  void shown() {
    String[] names = ModParams.memoryNames();
    if (names.length == memCombo.getItemCount()) return;
    Object sel = memCombo.getSelectedItem();
    memCombo.removeAllItems();
    for (int i = 0; i < names.length; i++) memCombo.addItem(names[i]);
    if (sel != null) memCombo.setSelectedItem(sel);
  }

  void refresh(ModSnapshot s) {
    String[] v = s.paramValues;
    for (int i = 0; i < rows.size(); i++) {
      ParamRow r = (ParamRow) rows.get(i);
      if (!r.isVisible()) continue;
      r.update(r.p.index < v.length ? v[r.p.index] : null);
    }
  }
}
