package facade;

import java.io.File;
import java.util.ArrayList;

import javax.swing.JPanel;
import javax.swing.JTextArea;
import javax.swing.ListSelectionModel;
import javax.swing.event.ListSelectionEvent;
import javax.swing.event.ListSelectionListener;

/** Saved stageplays (the game's transcript files): list, preview, folder, import and save + exit. */
final class ModUiStageplays extends ModUiPage {
  private ModUiKit.Table table;
  private ModUiKit.RowsModel model;
  private File[] files = new File[0];
  private JTextArea preview;
  private ModUiKit.Lbl folder, info;
  private long lastScan;

  ModUiStageplays() {
    super("stageplays", "Stageplays", "Fa\u00e7ade writes a transcript of every session. Save it before you quit.",
        ModUiTheme.G_DOC);
  }

  void build(ModUiKit.Body body) {
    ModUiKit.Card save = new ModUiKit.Card("Save the current session", ModUiTheme.G_SAVE);
    save.badge(ModUiKit.badge("EXITS THE GAME", ModUiTheme.AMBER));
    save.note("The engine only writes the stageplay when it shuts down. This asks the engine to write it now and then "
        + "closes the game cleanly. Force-killing the game leaves only a 46-byte header.");
    JPanel sr = ModUiKit.line(8);
    sr.add(ModUiKit.filler(), ModUiKit.LineLayout.GROW);
    sr.add(live(ModUiKit.btn("Save stageplay and exit", ModUiKit.K_DANGER, ModUiTheme.G_SAVE, new ModUiKit.Act() {
      void run() {
        if (ModUi.confirm("Save and exit", "Write the stageplay and quit the game now?")) {
          ModUi.result(ModStageplays.saveAndExit());
        }
      }
    })));
    save.add(sr);
    body.add(save);

    ModUiKit.Card lc = new ModUiKit.Card("Saved stageplays", ModUiTheme.G_FOLDER);
    lc.action(ModUiKit.iconBtn(ModUiTheme.G_REFRESH, "Scan the folder again", new ModUiKit.Act() {
      void run() {
        scan();
      }
    }));
    folder = ModUiKit.dim("");
    lc.add(folder);
    JPanel b = ModUiKit.wrap(6, 6);
    b.add(ModUiKit.btn("Open folder", ModUiTheme.G_FOLDER, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModStageplays.openFolder());
      }
    }));
    b.add(ModUiKit.btn("Import old saves", ModUiTheme.G_ARROW_D, new ModUiKit.Act() {
      void run() {
        ModUi.toast("Importing from the VirtualStore...", -1);
        ModUi.async("Import stageplays", new ModEngine.Query() {
          public Object query() {
            return ModStageplays.importVirtualStore();
          }
        }, new ModUi.Done() {
          public void done(Object value, Throwable error) {
            if (error != null) ModLog.warn("stageplay", "Import failed: " + error);
            else ModLog.info("stageplay", String.valueOf(value));
            scan();
          }
        });
      }
    }).tip("Copies stageplays that Windows redirected to %LOCALAPPDATA%\\VirtualStore (original install) into this folder."));
    b.add(ModUiKit.btn("Copy text", ModUiTheme.G_COPY, new ModUiKit.Act() {
      void run() {
        ModUi.copy(preview.getText());
      }
    }));
    lc.add(b);
    model = new ModUiKit.RowsModel(new String[] { "File", "Saved", "Size", "" });
    table = new ModUiKit.Table(model);
    table.widths(new int[] { 260, 150, 70, 110 });
    table.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
    table.getSelectionModel().addListSelectionListener(new ListSelectionListener() {
      public void valueChanged(ListSelectionEvent e) {
        if (!e.getValueIsAdjusting()) showPreview();
      }
    });
    lc.add(ModUiKit.framed(ModUiKit.scroll(table, ModUiTheme.INPUT, 190)));
    info = ModUiKit.dim("");
    lc.add(info);
    preview = ModUiKit.area(true);
    preview.setText("Select a stageplay to preview it.");
    lc.add(ModUiKit.framed(ModUiKit.scroll(preview, ModUiTheme.INPUT, 260)));
    body.add(lc);
  }

  void shown() {
    scan();
  }

  private void scan() {
    lastScan = System.currentTimeMillis();
    String sel = null;
    int r = table.getSelectedRow();
    if (r >= 0 && r < files.length) sel = files[r].getName();
    files = ModStageplays.list();
    File d = ModStageplays.dir();
    folder.text("Folder: " + (d == null ? "?" : d.getPath()));
    ArrayList rows = new ArrayList();
    for (int i = 0; i < files.length; i++) {
      boolean header = ModStageplays.isHeaderOnly(files[i]);
      rows.add(new Object[] { files[i].getName(), ModUiKit.styled(ModStageplays.formatTime(files[i].lastModified()), ModUiTheme.TEXT_DIM),
          ModUiKit.styled(size(files[i].length()), ModUiTheme.TEXT_DIM),
          ModUiKit.styled(header ? "header only" : "", ModUiTheme.AMBER) });
    }
    model.setRows(rows);
    if (sel != null) ModUiKit.selectWhere(table, 0, sel);
    else if (files.length > 0 && table.getSelectedRow() < 0) table.getSelectionModel().setSelectionInterval(0, 0);
    info.text(files.length == 0 ? "No stageplays yet." : files.length + " stageplay(s), newest first. 'header only' = saved before any dialogue or force-killed.");
  }

  static String size(long b) {
    if (b < 1024) return b + " B";
    return (b / 1024) + "." + ((b % 1024) * 10 / 1024) + " KB";
  }

  private void showPreview() {
    int r = table.getSelectedRow();
    if (r < 0 || r >= files.length) return;
    preview.setText(ModStageplays.preview(files[r], 64 * 1024));
    preview.setCaretPosition(0);
  }

  void refresh(ModSnapshot s) {
    if (System.currentTimeMillis() - lastScan > 10000) scan();
  }
}
