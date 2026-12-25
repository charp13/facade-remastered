package facade;

import java.awt.BorderLayout;
import java.awt.CardLayout;
import java.awt.Color;
import java.awt.Component;
import java.awt.Container;
import java.awt.Cursor;
import java.awt.Dimension;
import java.awt.FontMetrics;
import java.awt.Frame;
import java.awt.Graphics;
import java.awt.Graphics2D;
import java.awt.GraphicsDevice;
import java.awt.GraphicsEnvironment;
import java.awt.Insets;
import java.awt.LayoutManager;
import java.awt.Point;
import java.awt.Rectangle;
import java.awt.Toolkit;
import java.awt.Window;
import java.awt.event.ActionEvent;
import java.awt.event.ActionListener;
import java.awt.event.ComponentAdapter;
import java.awt.event.ComponentEvent;
import java.awt.event.KeyEvent;
import java.awt.event.MouseAdapter;
import java.awt.event.MouseEvent;
import java.awt.event.MouseMotionAdapter;
import java.awt.event.WindowAdapter;
import java.awt.event.WindowEvent;
import java.util.ArrayList;

import javax.swing.AbstractAction;
import javax.swing.InputMap;
import javax.swing.JComponent;
import javax.swing.JFrame;
import javax.swing.JOptionPane;
import javax.swing.JPanel;
import javax.swing.JRootPane;
import javax.swing.KeyStroke;
import javax.swing.MenuSelectionManager;
import javax.swing.SwingUtilities;
import javax.swing.Timer;

/**
 * The in-game overlay (Java 1.4 / Swing). Opens with the Insert key through FacadeOverlayHelper.exe
 * (OverlayBridge): undecorated, translucent, top-most and docked over the game window. Without the helper it is
 * an ordinary decorated window.
 *
 * Threading: everything in this class runs on the EDT. Game access only goes through the backend's self-enqueuing
 * actions or ModEngine.query (see async()); the UI reads ModSnapshot.latest() (non-blocking) at most 4 times a
 * second, and only while the window is visible.
 */
final class ModUi {
  private ModUi() {}

  /** Window title; the helper finds the window by this exact (ASCII) text. */
  static final String TITLE = "Facade Mod Overlay";
  static final String APP_NAME = "Fa\u00e7ade Mod";
  static final String VERSION = "2.0";

  static final String DOCK_KEY = "ui.dock";
  static final String DOCK_FILL = "fill", DOCK_LEFT = "left", DOCK_RIGHT = "right", DOCK_FLOAT = "float";

  static JFrame frame;
  static OverlayBridge bridge;
  /** True while the helper drives the window (undecorated overlay). */
  static boolean overlayMode;
  static String helperState = "not started";
  static String lastHelperEvent = "";
  static Rectangle gameRect;
  static boolean gameMinimized;
  static String foreground = "?";
  private static boolean autoHidden;
  private static boolean started;
  private static final Object START_LOCK = new Object();
  private static boolean shuttingDown;

  private static ModUiPage[] pages;
  private static int current = -1;
  private static JPanel cards;
  private static Sidebar sidebar;
  private static Header header;
  private static StatusStrip strip;
  private static Timer timer;
  private static ModSnapshot lastShown;
  private static long lastTickMs;

  // =====================================================================================
  // entry points
  // =====================================================================================

  /** Called by Main after ModBackend.start(). Never throws; builds the UI on the EDT. */
  static void start() {
    start(true);
  }

  /** useHelper=false: never start the overlay helper (normal window); used by tests. */
  static void start(final boolean useHelper) {
    synchronized (START_LOCK) {
      if (started) return;
      started = true;
    }
    try {
      SwingUtilities.invokeLater(new Runnable() {
        public void run() {
          try {
            build(useHelper);
          } catch (Throwable t) {
            ModLog.error("ui", "Overlay UI failed to start", t);
          }
        }
      });
    } catch (Throwable t) {
      ModLog.error("ui", "Overlay UI failed to start", t);
    }
  }

  private static void build(boolean useHelper) {
    ModUiTheme.install();
    pages = new ModUiPage[] {
      new ModUiDashboard(), new ModUiCharacters(), new ModUiStory(), new ModUiTherapy(), new ModUiWorld(),
      new ModUiPlayer(), new ModUiAi(), new ModUiParams(), new ModUiStageplays(), new ModUiSettings()
    };
    boolean helperWanted = useHelper && ModSettings.getBool(ModSettings.OVERLAY_ENABLED, true)
        && !"false".equals(System.getProperty("facade.overlay"));
    if (helperWanted) {
      bridge = startBridge();
      helperState = bridge == null ? "missing (normal window)" : "starting";
    } else {
      helperState = useHelper ? "disabled in settings (normal window)" : "off (test mode)";
    }
    overlayMode = bridge != null;
    createFrame();
    String last = ModSettings.get(ModSettings.LAST_TAB, "dashboard");
    showPage(indexOf(last) < 0 ? 0 : indexOf(last));
    timer = new Timer(250, new ActionListener() {
      public void actionPerformed(ActionEvent e) {
        tick(false);
      }
    });
    timer.setRepeats(true);
    ModLog.addListener(new ModLog.Listener() {
      public void logged(final ModLog.Entry e) {
        SwingUtilities.invokeLater(new Runnable() {
          public void run() {
            if (strip != null) strip.entry(e);
          }
        });
      }
    });
    if (overlayMode) {
      ModLog.info("ui", "Overlay ready: press " + hotkeyName() + " in the game to open it, Esc or " + hotkeyName()
          + " to hide it");
    } else {
      frame.setVisible(true);
      timer.start();
      ModLog.info("ui", "Mod window ready (overlay helper " + helperState + ")");
    }
  }

  private static OverlayBridge startBridge() {
    return OverlayBridge.start(new OverlayBridge.Listener() {
      public void overlayEvent(String type, String args) {
        onHelperEvent(type, args);
      }
    }, OverlayBridge.defaultArgs(), true);
  }

  private static boolean bridgeRestarted;

  static String hotkeyName() {
    return ModSettings.overlayHotkeyName();
  }

  // =====================================================================================
  // window
  // =====================================================================================

  private static void createFrame() {
    frame = new JFrame(TITLE);
    frame.setUndecorated(overlayMode);
    frame.setDefaultCloseOperation(JFrame.DO_NOTHING_ON_CLOSE);
    frame.addWindowListener(new WindowAdapter() {
      public void windowClosing(WindowEvent e) {
        hideOverlay();
      }

      public void windowIconified(WindowEvent e) {
        if (timer != null) timer.stop();
      }

      public void windowDeiconified(WindowEvent e) {
        if (timer != null) timer.start();
        tick(true);
      }
    });
    frame.getContentPane().removeAll();
    frame.getContentPane().add(buildRoot(), BorderLayout.CENTER);
    installKeys(frame.getRootPane());
    frame.addComponentListener(new ComponentAdapter() {
      public void componentMoved(ComponentEvent e) {
        rememberBounds();
      }

      public void componentResized(ComponentEvent e) {
        rememberBounds();
      }
    });
    applyInitialBounds();
  }

  /** The whole UI (sidebar, header, pages, status strip). Exposed for offline rendering. */
  static JComponent root;

  private static JComponent buildRoot() {
    JPanel rootPanel = new JPanel(new BorderLayout()) {
      protected void paintBorder(Graphics g) {
        if (!overlayMode) return;
        g.setColor(ModUiTheme.BORDER_HI);
        g.drawRect(0, 0, getWidth() - 1, getHeight() - 1);
      }
    };
    rootPanel.setBackground(ModUiTheme.BG);
    rootPanel.setBorder(ModUiTheme.empty(1, 1, 1, 1));
    sidebar = new Sidebar();
    header = new Header();
    strip = new StatusStrip();
    cards = new JPanel(new CardLayout());
    cards.setBackground(ModUiTheme.BG);
    JPanel right = new JPanel(new BorderLayout());
    right.setBackground(ModUiTheme.BG);
    right.add(header, BorderLayout.NORTH);
    right.add(cards, BorderLayout.CENTER);
    rootPanel.add(sidebar, BorderLayout.WEST);
    rootPanel.add(right, BorderLayout.CENTER);
    rootPanel.add(strip, BorderLayout.SOUTH);
    root = rootPanel;
    return rootPanel;
  }

  private static void installKeys(JRootPane rp) {
    InputMap im = rp.getInputMap(JComponent.WHEN_IN_FOCUSED_WINDOW);
    im.put(KeyStroke.getKeyStroke(KeyEvent.VK_ESCAPE, 0), "modui.hide");
    im.put(KeyStroke.getKeyStroke(KeyEvent.VK_F5, 0), "modui.refresh");
    if (!overlayMode) im.put(KeyStroke.getKeyStroke(KeyEvent.VK_INSERT, 0), "modui.hide");
    for (int i = 0; i < 9; i++) im.put(KeyStroke.getKeyStroke(KeyEvent.VK_1 + i, java.awt.Event.CTRL_MASK), "modui.page" + i);
    rp.getActionMap().put("modui.hide", new AbstractAction() {
      public void actionPerformed(ActionEvent e) {
        if (MenuSelectionManager.defaultManager().getSelectedPath().length > 0) {
          MenuSelectionManager.defaultManager().clearSelectedPath();
          return;
        }
        hideOverlay();
      }
    });
    rp.getActionMap().put("modui.refresh", new AbstractAction() {
      public void actionPerformed(ActionEvent e) {
        ModSnapshot.refreshNow();
        toast("Refreshing game state", ModLog.INFO);
      }
    });
    for (int i = 0; i < 9; i++) {
      final int idx = i;
      rp.getActionMap().put("modui.page" + i, new AbstractAction() {
        public void actionPerformed(ActionEvent e) {
          if (pages != null && idx < pages.length) showPage(idx);
        }
      });
    }
  }

  private static void applyInitialBounds() {
    Dimension scr = Toolkit.getDefaultToolkit().getScreenSize();
    int[] b = ModSettings.getBounds();
    Rectangle r;
    if (b != null && b.length == 4 && b[2] >= 600 && b[3] >= 400) r = new Rectangle(b[0], b[1], b[2], b[3]);
    else r = new Rectangle((scr.width - 1100) / 2, (scr.height - 720) / 2, 1100, 720);
    frame.setBounds(clampToScreen(r));
  }

  /** The screen that holds most of this rectangle: the game may be on another one than the first. */
  static Rectangle screenOf(Rectangle r) {
    Rectangle best = new Rectangle(Toolkit.getDefaultToolkit().getScreenSize());
    try {
      GraphicsDevice[] all = GraphicsEnvironment.getLocalGraphicsEnvironment().getScreenDevices();
      long most = 0;
      for (int i = 0; i < all.length; i++) {
        Rectangle s = all[i].getDefaultConfiguration().getBounds();
        Rectangle c = s.intersection(r);
        long area = c.isEmpty() ? 0 : (long) c.width * c.height;
        if (area > most) {
          most = area;
          best = s;
        }
      }
    } catch (Throwable t) {
      ModLog.warn("ui", "Screens unknown: " + t);
    }
    return best;
  }

  static Rectangle clampToScreen(Rectangle r) {
    return clamp(r, screenOf(r));
  }

  static Rectangle clamp(Rectangle r, Rectangle scr) {
    int w = Math.min(Math.max(r.width, 640), scr.width);
    int h = Math.min(Math.max(r.height, 440), scr.height);
    int x = Math.max(scr.x, Math.min(r.x, scr.x + scr.width - w));
    int y = Math.max(scr.y, Math.min(r.y, scr.y + scr.height - h));
    return new Rectangle(x, y, w, h);
  }

  private static boolean applyingDock;

  private static void rememberBounds() {
    if (frame == null || applyingDock || !frame.isVisible()) return;
    if (overlayMode && !DOCK_FLOAT.equals(dockMode())) return;
    Rectangle r = frame.getBounds();
    ModSettings.setBounds(r.x, r.y, r.width, r.height);
  }

  static String dockMode() {
    return ModSettings.get(DOCK_KEY, DOCK_FILL);
  }

  /** Changes the dock mode (fill / left / right / float) and re-applies it. */
  static void setDock(String mode) {
    ModSettings.set(DOCK_KEY, mode);
    applyDock();
    if (header != null) header.repaint();
  }

  /** Positions the overlay over the game client area according to the dock mode. */
  static void applyDock() {
    if (frame == null || !overlayMode) return;
    String mode = dockMode();
    if (gameRect == null || DOCK_FLOAT.equals(mode)) return;
    Rectangle g = gameRect;
    int minW = 760, minH = 520;
    Rectangle r;
    if (DOCK_LEFT.equals(mode) || DOCK_RIGHT.equals(mode)) {
      int w = Math.max(minW, Math.min(g.width, (int) (g.width * 0.58f)));
      int h = Math.max(minH, g.height);
      int x = DOCK_LEFT.equals(mode) ? g.x : g.x + g.width - w;
      r = new Rectangle(x, g.y, w, h);
    } else {
      int inset = g.width > 1000 ? 18 : 8;
      int w = Math.max(minW, g.width - inset * 2);
      int h = Math.max(minH, g.height - inset * 2);
      r = new Rectangle(g.x + (g.width - w) / 2, g.y + (g.height - h) / 2, w, h);
    }
    r = clampToScreen(r);
    if (!r.equals(frame.getBounds())) {
      applyingDock = true;
      try {
        frame.setBounds(r);
        frame.validate();
      } finally {
        applyingDock = false;
      }
    }
  }

  static boolean isShowing() {
    return frame != null && frame.isVisible() && frame.getState() != Frame.ICONIFIED;
  }

  /** Shows the overlay and gives it the focus. */
  static void showOverlay() {
    if (frame == null) return;
    autoHidden = false;
    if (overlayMode) applyDock();
    if (frame.getState() == Frame.ICONIFIED) frame.setState(Frame.NORMAL);
    boolean wasVisible = frame.isVisible();
    frame.setVisible(true);
    if (overlayMode && bridge != null) {
      bridge.topmost(TITLE);
      bridge.alpha(TITLE, ModSettings.overlayOpacity());
      bridge.focus(TITLE);
    } else {
      frame.toFront();
    }
    if (!wasVisible) ModSnapshot.refreshNow();
    if (timer != null) timer.start();
    tick(true);
  }

  /** Hides the overlay (fallback window: minimises it) and gives the focus back to the game. */
  static void hideOverlay() {
    if (frame == null) return;
    if (timer != null) timer.stop();
    if (overlayMode) {
      hideFrame();
      if (bridge != null) bridge.focusGame();
    } else {
      frame.setState(Frame.ICONIFIED);
    }
  }

  /**
   * Hides the overlay together with what it has opened. A question or a list that Java hides along with the frame
   * would come back at the next opening: the question with nobody waiting for the answer, and in front of a menu
   * that does not react until it is answered. Hidden here, a question counts as answered with No.
   */
  private static void hideFrame() {
    MenuSelectionManager.defaultManager().clearSelectedPath();
    Window[] w = frame.getOwnedWindows();
    for (int i = 0; i < w.length; i++) if (w[i].isVisible()) w[i].setVisible(false);
    frame.setVisible(false);
  }

  /**
   * Hides the overlay and hands the focus back to the game (FOCUSGAME through the helper; the fallback window is
   * minimised). Any thread: marshals to the EDT. Used before a clipboard paste, which types into the focused window.
   */
  static void releaseFocusToGame() {
    if (SwingUtilities.isEventDispatchThread()) {
      hideOverlay();
      return;
    }
    SwingUtilities.invokeLater(new Runnable() {
      public void run() {
        hideOverlay();
      }
    });
  }

  static void toggleOverlay() {
    if (isShowing()) hideOverlay();
    else showOverlay();
  }

  /** Somebody types in the menu and the key moves the cursor there (Home, End, Delete...): Esc still closes the menu. */
  private static boolean editing() {
    String k = ModSettings.overlayHotkey();
    if (k.equals("INSERT") || k.equals("PAUSE") || k.startsWith("F")) return false;
    return java.awt.KeyboardFocusManager.getCurrentKeyboardFocusManager().getFocusOwner() instanceof javax.swing.text.JTextComponent;
  }

  // =====================================================================================
  // helper events (EDT)
  // =====================================================================================

  private static void onHelperEvent(String type, String args) {
    lastHelperEvent = args.length() > 0 ? type + " " + args : type;
    if ("READY".equals(type)) {
      helperState = "running (" + args + ")";
      bridge.status();
      ModSubtitles.style();
      ModSubtitles.gameVolume();
      ModSubtitles.again();
    } else if ("TOGGLE".equals(type)) {
      if (!(isShowing() && editing())) toggleOverlay();
    } else if ("GAMEAUDIO".equals(type)) {
      ModLog.info("sound", args.startsWith("mixer") ? "The game's volume was changed in Windows' volume mixer; it stays as it is"
          : "Music and sounds of the game at " + args.substring(0, (args + " ").indexOf(' ')) + " %");
    } else if ("SUBTITLES".equals(type)) {
      ModSubtitles.toggle();
    } else if ("GAMERECT".equals(type)) {
      int[] r = OverlayBridge.parseInts(args);
      if (r.length == 4 && r[2] > 50 && r[3] > 50) {
        gameRect = new Rectangle(r[0], r[1], r[2], r[3]);
        if (isShowing()) applyDock();
      }
    } else if ("GAMEMIN".equals(type)) {
      gameMinimized = args.startsWith("1");
      if (gameMinimized && isShowing()) {
        hideFrame();
        if (timer != null) timer.stop();
        autoHidden = true;
      } else if (!gameMinimized && autoHidden) {
        showOverlay();
      }
    } else if ("GAMEFG".equals(type)) {
      foreground = args;
      if (bridge != null && isShowing()) {
        // another app in front: stop covering it; back to the game: top-most again (no focus steal)
        if (args.startsWith("0")) bridge.notTopmost(TITLE);
        else bridge.topmost(TITLE);
      }
    } else if ("GAMEGONE".equals(type)) {
      helperState = "game window gone";
    } else if ("ERR".equals(type)) {
      if (OverlayBridge.isExpectedError(args)) ModLog.info("overlay", "Helper: " + args);
      else ModLog.warn("overlay", "Helper: " + args);
    } else if ("EXIT".equals(type)) {
      if (shuttingDown) return;
      if ("game window gone".equals(helperState)) {
        // the game is closing: just hide, don't pop up a normal window
        bridge = null;
        if (timer != null) timer.stop();
        if (frame != null) hideFrame();
        return;
      }
      bridge = null;
      if (!bridgeRestarted && overlayMode) { // once: without it there are no subtitles either
        bridgeRestarted = true;
        ModLog.warn("overlay", "Overlay helper stopped; starting it again");
        bridge = startBridge();
        if (bridge != null) {
          helperState = "starting";
          return;
        }
      }
      helperState = "stopped (normal window)";
      fallBackToWindow();
    }
  }

  /** The helper died: rebuild the frame as a normal decorated window so the UI stays usable. */
  private static void fallBackToWindow() {
    if (!overlayMode || frame == null) return;
    overlayMode = false;
    boolean vis = frame.isVisible();
    Rectangle r = frame.getBounds();
    frame.dispose();
    frame.setUndecorated(false);
    installKeys(frame.getRootPane());
    frame.setBounds(r);
    if (vis) frame.setVisible(true);
    else {
      frame.setState(Frame.ICONIFIED);
      frame.setVisible(true);
    }
    ModLog.warn("overlay", "Overlay helper stopped; the mod now uses a normal window");
  }

  // =====================================================================================
  // pages and refresh
  // =====================================================================================

  static int indexOf(String key) {
    if (pages == null || key == null) return -1;
    for (int i = 0; i < pages.length; i++) if (pages[i].key.equals(key)) return i;
    return -1;
  }

  static ModUiPage[] pages() {
    return pages;
  }

  /** Selects a page by key (EDT). */
  static void go(String key) {
    int i = indexOf(key);
    if (i >= 0) showPage(i);
  }

  static void showPage(int idx) {
    if (pages == null || idx < 0 || idx >= pages.length) return;
    ModUiPage p = pages[idx];
    JComponent c;
    try {
      c = p.component();
    } catch (Throwable t) {
      uiError("build page " + p.key, t);
      return;
    }
    if (c.getParent() != cards) cards.add(c, p.key);
    ((CardLayout) cards.getLayout()).show(cards, p.key);
    current = idx;
    sidebar.repaint();
    ModSettings.set(ModSettings.LAST_TAB, p.key);
    try {
      p.resetGates();
      p.shown();
      p.tick(snap());
    } catch (Throwable t) {
      uiError("show page " + p.key, t);
    }
    cards.revalidate();
    cards.repaint();
  }

  static ModUiPage currentPage() {
    return pages == null || current < 0 ? null : pages[current];
  }

  /** Latest game snapshot (EDT-safe, non-blocking). */
  static ModSnapshot snap() {
    return ModSnapshot.latest();
  }

  /** Refreshes header, page and strip from the latest snapshot. force = even if nothing changed. */
  static void tick(boolean force) {
    if (pages == null) return;
    long now = System.currentTimeMillis();
    ModSnapshot s = snap();
    boolean changed = s != lastShown;
    if (force || changed || now - lastTickMs >= 1000) {
      lastShown = s;
      lastTickMs = now;
      try {
        header.update(s);
      } catch (Throwable t) {
        uiError("header", t);
      }
      ModUiPage p = currentPage();
      if (p != null) {
        try {
          p.tick(s);
        } catch (Throwable t) {
          uiError("refresh " + p.key, t);
        }
      }
      sidebar.update(s);
    }
    strip.tick(s, now);
  }

  /** Synchronous refresh for tests/offline rendering (EDT). */
  static void refreshNow() {
    tick(true);
  }

  // =====================================================================================
  // results, errors, async
  // =====================================================================================

  private static long lastUiErrorMs;

  /** Reports an exception in UI code (never rethrows). */
  static void uiError(String where, Throwable t) {
    long now = System.currentTimeMillis();
    if (now - lastUiErrorMs < 200) return; // avoid log storms from repeating paint/refresh errors
    lastUiErrorMs = now;
    ModLog.error("ui", "UI error in " + where, t);
  }

  /**
   * Shows the immediate return value of a backend action. "Queued: ..." is shown briefly; anything else is a
   * refusal (validation error, engine not started) and is logged as a warning.
   */
  static void result(String text) {
    if (text == null) return;
    if (text.startsWith("Queued: ")) toast(text.substring(8) + " ...", -1);
    else if (text.startsWith("Paste armed") || text.startsWith("Opened ")) ModLog.info("ui", text);
    else ModLog.warn("ui", text); // validation refusal (bad value, engine not running, ...)
  }

  /** Shows a message in the status strip without logging it (level -1 = neutral/pending). */
  static void toast(String text, int level) {
    if (strip != null) strip.show(text, level);
  }

  /** EDT callback for async(). */
  interface Done {
    void done(Object value, Throwable error);
  }

  /** Runs q on the backend worker and delivers the value on the EDT. Never blocks. */
  static void async(String label, ModEngine.Query q, final Done done) {
    long id = -1;
    try {
      id = ModEngine.query(label, q, new ModEngine.Callback() {
        public void done(final Object value, final Throwable error) {
          SwingUtilities.invokeLater(new Runnable() {
            public void run() {
              try {
                done.done(value, error);
              } catch (Throwable t) {
                uiError("async result", t);
              }
            }
          });
        }
      });
    } catch (Throwable t) {
      id = -1;
    }
    if (id < 0) {
      final Throwable err = new Exception("mod engine not running");
      SwingUtilities.invokeLater(new Runnable() {
        public void run() {
          try {
            done.done(null, err);
          } catch (Throwable t) {
            uiError("async result", t);
          }
        }
      });
    }
  }

  /** Yes/No confirmation owned by the overlay (EDT). */
  static boolean confirm(String title, String message) {
    if (ModDebug.sure) return true;
    try {
      int r = JOptionPane.showConfirmDialog(frame, message, title, JOptionPane.YES_NO_OPTION,
          JOptionPane.WARNING_MESSAGE);
      return r == JOptionPane.YES_OPTION;
    } catch (Throwable t) {
      uiError("confirm", t);
      return false;
    }
  }

  /** Copies text to the system clipboard (EDT). */
  static void copy(String text) {
    try {
      java.awt.datatransfer.StringSelection sel = new java.awt.datatransfer.StringSelection(text);
      Toolkit.getDefaultToolkit().getSystemClipboard().setContents(sel, sel);
      toast("Copied to the clipboard", ModLog.INFO);
    } catch (Throwable t) {
      ModLog.warn("ui", "Clipboard unavailable: " + t);
    }
  }

  // =====================================================================================
  // sidebar
  // =====================================================================================

  static final class Sidebar extends JPanel {
    final ArrayList items = new ArrayList();
    final ModUiKit.Lbl helperLbl, hintLbl;

    Sidebar() {
      super(new BorderLayout());
      setBackground(ModUiTheme.BG_SIDE);
      setPreferredSize(new Dimension(196, 100));
      JPanel top = ModUiKit.column(2);
      top.setBorder(ModUiTheme.empty(14, 10, 10, 10));
      JPanel brand = ModUiKit.column(0);
      brand.setBorder(ModUiTheme.empty(0, 8, 12, 4));
      ModUiKit.Lbl name = new ModUiKit.Lbl(APP_NAME, ModUiTheme.FONT_TITLE, ModUiTheme.TEXT);
      brand.add(name);
      brand.add(new ModUiKit.Lbl("live control overlay " + VERSION, ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_FAINT));
      top.add(brand);
      for (int i = 0; i < pages.length; i++) {
        NavItem n = new NavItem(i);
        items.add(n);
        top.add(n);
      }
      add(top, BorderLayout.NORTH);
      JPanel bottom = ModUiKit.column(3);
      bottom.setBorder(ModUiTheme.empty(8, 16, 12, 10));
      helperLbl = new ModUiKit.Lbl("", ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
      hintLbl = new ModUiKit.Lbl("", ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_FAINT);
      bottom.add(helperLbl);
      bottom.add(hintLbl);
      add(bottom, BorderLayout.SOUTH);
    }

    void update(ModSnapshot s) {
      if (overlayMode) {
        helperLbl.text("Overlay mode");
        helperLbl.fg(ModUiTheme.GREEN);
        hintLbl.text(hotkeyName() + " / Esc: hide");
      } else {
        helperLbl.text("Window mode");
        helperLbl.fg(ModUiTheme.AMBER);
        hintLbl.text("Esc / Insert: minimise");
      }
      for (int i = 0; i < items.size(); i++) ((NavItem) items.get(i)).repaint();
    }

    protected void paintComponent(Graphics g) {
      super.paintComponent(g);
      g.setColor(ModUiTheme.BORDER);
      g.drawLine(getWidth() - 1, 0, getWidth() - 1, getHeight());
    }
  }

  static final class NavItem extends JComponent {
    final int idx;
    boolean hover;

    NavItem(int idx) {
      this.idx = idx;
      setFont(ModUiTheme.FONT);
      ModUiKit.tip(this, pages[idx].title + (idx < 9 ? " (Ctrl+" + (idx + 1) + ")" : ""));
      addMouseListener(new MouseAdapter() {
        public void mouseEntered(MouseEvent e) {
          hover = true;
          repaint();
        }

        public void mouseExited(MouseEvent e) {
          hover = false;
          repaint();
        }

        public void mousePressed(MouseEvent e) {
          showPage(NavItem.this.idx);
        }
      });
    }

    public Dimension getPreferredSize() {
      return new Dimension(170, 34);
    }

    protected void paintComponent(Graphics g) {
      Graphics2D g2 = ModUiTheme.aa(g);
      boolean sel = idx == current;
      int w = getWidth(), h = getHeight();
      if (sel || hover) {
        g2.setColor(sel ? ModUiTheme.alpha(ModUiTheme.ACCENT, 46) : ModUiTheme.HOVER);
        g2.fillRoundRect(0, 1, w - 1, h - 3, 10, 10);
      }
      if (sel) {
        g2.setColor(ModUiTheme.ACCENT);
        g2.fillRoundRect(0, 8, 3, h - 17, 3, 3);
      }
      Color c = sel ? ModUiTheme.ACCENT_HI : (hover ? ModUiTheme.TEXT : ModUiTheme.TEXT_DIM);
      ModUiTheme.paintGlyph(g2, pages[idx].glyph, 12, (h - 16) / 2, 16, c);
      g2.setFont(sel ? ModUiTheme.FONT_BOLD : ModUiTheme.FONT);
      FontMetrics fm = g2.getFontMetrics();
      g2.setColor(sel ? ModUiTheme.TEXT : (hover ? ModUiTheme.TEXT : ModUiTheme.TEXT_DIM));
      g2.drawString(pages[idx].title, 38, (h - fm.getHeight()) / 2 + fm.getAscent());
      // attention dot: page needs the live scene and it is not live yet
      ModSnapshot s = snap();
      if (pages[idx].needsLive && !s.isLive()) {
        g2.setColor(ModUiTheme.alpha(ModUiTheme.TEXT_FAINT, 160));
        g2.fillOval(w - 14, (h - 6) / 2, 6, 6);
      }
    }
  }

  // =====================================================================================
  // header with live status chips
  // =====================================================================================

  /** Pill: caption + value with a coloured dot (or glyph). */
  static final class Pill extends JComponent {
    String caption, value;
    /** Caption used when the header is too narrow (null = no caption). */
    String shortCaption;
    boolean compact;
    Color color;
    int glyph = -1;

    Pill(String caption) {
      this(caption, caption);
    }

    Pill(String caption, String shortCaption) {
      this.caption = caption;
      this.shortCaption = shortCaption;
      this.value = "-";
      this.color = ModUiTheme.TEXT_FAINT;
      setFont(ModUiTheme.FONT_BOLD);
    }

    void set(String v, Color c, String tooltip) {
      boolean resize = !ModUiKit.eq(v, value);
      if (!resize && c.equals(color)) return;
      value = v;
      color = c;
      if (tooltip != null) ModUiKit.tip(this, tooltip);
      if (resize) {
        revalidate();
        Container p = getParent();
        if (p != null) p.doLayout();
      }
      repaint();
    }

    public Dimension getPreferredSize() {
      FontMetrics fv = getFontMetrics(ModUiTheme.FONT_BOLD);
      FontMetrics fc = getFontMetrics(ModUiTheme.FONT_SMALL);
      int w = 22 + fv.stringWidth(value) + 10;
      String cap = shownCaption();
      if (cap != null) w += fc.stringWidth(cap) + 6;
      return new Dimension(w, 26);
    }

    String shownCaption() {
      return compact ? shortCaption : caption;
    }

    protected void paintComponent(Graphics g) {
      Graphics2D g2 = ModUiTheme.aa(g);
      int w = getWidth(), h = getHeight();
      String caption = shownCaption();
      g2.setColor(ModUiTheme.alpha(color, 26));
      g2.fillRoundRect(0, 0, w - 1, h - 1, h, h);
      g2.setColor(ModUiTheme.alpha(color, 110));
      g2.drawRoundRect(0, 0, w - 1, h - 1, h, h);
      int x = 10;
      if (glyph >= 0) {
        ModUiTheme.paintGlyph(g2, glyph, x - 1, (h - 11) / 2, 11, color);
        x += 14;
      } else {
        g2.setColor(color);
        g2.fillOval(x, (h - 7) / 2, 7, 7);
        x += 12;
      }
      if (caption != null) {
        g2.setFont(ModUiTheme.FONT_SMALL);
        FontMetrics fc = g2.getFontMetrics();
        g2.setColor(ModUiTheme.TEXT_DIM);
        g2.drawString(caption, x, (h - fc.getHeight()) / 2 + fc.getAscent());
        x += fc.stringWidth(caption) + 6;
      }
      g2.setFont(ModUiTheme.FONT_BOLD);
      FontMetrics fv = g2.getFontMetrics();
      g2.setColor(ModUiTheme.TEXT);
      g2.drawString(value, x, (h - fv.getHeight()) / 2 + fv.getAscent());
    }
  }

  /** Lays children out left to right and hides the ones that do not fit (priority = order). */
  static final class FitRow implements LayoutManager {
    final int gap;

    FitRow(int gap) {
      this.gap = gap;
    }

    public void addLayoutComponent(String n, Component c) {}

    public void removeLayoutComponent(Component c) {}

    public Dimension preferredLayoutSize(Container p) {
      int w = 0, h = 0;
      for (int i = 0; i < p.getComponentCount(); i++) {
        Dimension d = p.getComponent(i).getPreferredSize();
        w += d.width + gap;
        h = Math.max(h, d.height);
      }
      Insets in = p.getInsets();
      return new Dimension(w + in.left + in.right, h + in.top + in.bottom);
    }

    public Dimension minimumLayoutSize(Container p) {
      return new Dimension(10, 26);
    }

    public void layoutContainer(Container p) {
      Insets in = p.getInsets();
      int x = in.left, avail = p.getWidth() - in.right;
      // Too narrow for every chip with full captions: switch pills to short captions first,
      // and only hide chips (lowest priority last) if even that does not fit.
      setCompact(p, false);
      if (rowWidth(p) + in.left > avail) setCompact(p, true);
      boolean full = false;
      for (int i = 0; i < p.getComponentCount(); i++) {
        Component c = p.getComponent(i);
        Dimension d = c.getPreferredSize();
        if (full || x + d.width > avail) {
          full = true;
          c.setBounds(0, 0, 0, 0);
          continue;
        }
        c.setBounds(x, in.top + (p.getHeight() - in.top - in.bottom - d.height) / 2, d.width, d.height);
        x += d.width + gap;
      }
    }

    private int rowWidth(Container p) {
      int w = 0;
      for (int i = 0; i < p.getComponentCount(); i++) w += p.getComponent(i).getPreferredSize().width + gap;
      return w - gap;
    }

    private static void setCompact(Container p, boolean b) {
      for (int i = 0; i < p.getComponentCount(); i++) {
        Component c = p.getComponent(i);
        if (c instanceof Pill) ((Pill) c).compact = b;
      }
    }
  }

  static final class Header extends JPanel {
    final Pill phase = new Pill(null);
    final Pill beat = new Pill("Beat", null);
    final Pill tension = new Pill("Tension", "Tens.");
    final Pill act = new Pill(null);
    final Pill aff = new Pill("Affinity", "Aff.");
    final Pill grace = new Pill("Grace", "G");
    final Pill trip = new Pill("Trip", "T");
    final Pill nlu = new Pill("Text");
    final JPanel chips;
    final ArrayList dockButtons = new ArrayList();
    Point dragFrom;

    Header() {
      super(new BorderLayout(10, 0));
      setBackground(ModUiTheme.BG);
      setBorder(ModUiTheme.empty(9, 16, 9, 10));
      chips = new JPanel(new FitRow(6));
      chips.setOpaque(false);
      chips.add(phase);
      chips.add(beat);
      chips.add(grace);
      chips.add(trip);
      chips.add(tension);
      chips.add(act);
      if (ModScene.tonight()) beat.caption = null;
      else chips.add(aff); // whose side you are on: a value of the original story
      chips.add(nlu);
      add(chips, BorderLayout.CENTER);
      JPanel tools = ModUiKit.line(2);
      tools.add(ModUiKit.iconBtn(ModUiTheme.G_REFRESH, "Refresh the game state now (F5)", new ModUiKit.Act() {
        void run() {
          ModSnapshot.refreshNow();
          toast("Refreshing game state", ModLog.INFO);
        }
      }));
      tools.add(dockBtn(ModUiTheme.G_DOCK_L, DOCK_LEFT, "Dock to the left half of the game window"));
      tools.add(dockBtn(ModUiTheme.G_EXPAND, DOCK_FILL, "Cover the game window"));
      tools.add(dockBtn(ModUiTheme.G_DOCK_R, DOCK_RIGHT, "Dock to the right half of the game window"));
      tools.add(dockBtn(ModUiTheme.G_FLOAT, DOCK_FLOAT, "Free-floating window (drag this bar to move it)"));
      ModUiKit.Btn close = ModUiKit.iconBtn(ModUiTheme.G_CLOSE, "Hide the overlay (Esc). The game keeps running.",
          new ModUiKit.Act() {
            void run() {
              hideOverlay();
            }
          });
      tools.add(close);
      add(tools, BorderLayout.EAST);
      MouseAdapter drag = new MouseAdapter() {
        public void mousePressed(MouseEvent e) {
          if (overlayMode) dragFrom = e.getPoint();
        }

        public void mouseReleased(MouseEvent e) {
          dragFrom = null;
        }
      };
      addMouseListener(drag);
      chips.addMouseListener(drag);
      MouseMotionAdapter move = new MouseMotionAdapter() {
        public void mouseDragged(MouseEvent e) {
          if (!overlayMode || dragFrom == null || frame == null) return;
          Point loc = frame.getLocation();
          Point src = e.getComponent() == Header.this ? e.getPoint()
              : SwingUtilities.convertPoint(e.getComponent(), e.getPoint(), Header.this);
          if (!DOCK_FLOAT.equals(dockMode())) ModSettings.set(DOCK_KEY, DOCK_FLOAT);
          frame.setLocation(loc.x + src.x - dragFrom.x, loc.y + src.y - dragFrom.y);
        }
      };
      addMouseMotionListener(move);
      chips.addMouseMotionListener(move);
    }

    private ModUiKit.Btn dockBtn(int glyph, final String mode, String tip) {
      ModUiKit.Btn b = new ModUiKit.Btn("", ModUiKit.K_GHOST, glyph) {
        protected void paintComponent(Graphics g) {
          tint = overlayMode && mode.equals(dockMode()) ? ModUiTheme.ACCENT_HI : null;
          super.paintComponent(g);
        }
      };
      b.compact();
      ModUiKit.tip(b, tip);
      b.addActionListener(new ModUiKit.Act() {
        void run() {
          setDock(mode);
        }
      });
      dockButtons.add(b);
      return b;
    }

    protected void paintComponent(Graphics g) {
      super.paintComponent(g);
      g.setColor(ModUiTheme.BORDER);
      g.drawLine(0, getHeight() - 1, getWidth(), getHeight() - 1);
    }

    void update(ModSnapshot s) {
      for (int i = 0; i < dockButtons.size(); i++) {
        JComponent b = (JComponent) dockButtons.get(i);
        if (b.isEnabled() != overlayMode) b.setEnabled(overlayMode);
      }
      phase.set(s.phaseName, ModUiTheme.phaseColor(s.phase), phaseTip(s));
      if (ModScene.tonight()) { // the original drama manager rests: its values say nothing about this evening
        String title = ModUiAi.storyValue("title"), t = ModUiAi.storyValue("tension"), a = ModUiAi.storyValue("act");
        beat.set(shortBeat(title.equals("-") ? ModScene.stateText() : title), ModUiTheme.ACCENT, "Tonight's story (" + ModScene.stateText() + ")");
        tension.set(t.equals("-") ? t : t + " / 10", t.equals("-") ? ModUiTheme.TEXT_FAINT : ModUiTheme.AMBER, "Tension of tonight's story (0..10)");
        act.set("Act " + a, a.equals("-") ? ModUiTheme.TEXT_FAINT : ModUiTheme.BLUE, "Act of tonight's story");
      } else if (s.activeBeatId >= 0) {
        beat.set(shortBeat(ModBeatText.title(s.activeBeatName)), ModUiTheme.ACCENT,
            "<html><b>" + ModUiKit.esc(ModBeatText.title(s.activeBeatName)) + "</b> (beat " + s.activeBeatId + " "
                + ModUiKit.esc(s.activeBeatName) + ", " + s.beatStatusName + ")<br>"
                + ModUiKit.esc(ModBeatText.describe(s.activeBeatName)) + "<br>Beats played: "
                + (s.beatCount < 0 ? "-" : String.valueOf(s.beatCount)) + "</html>");
      } else {
        beat.set(s.dmReady && s.isLive() ? "no scene" : "-", ModUiTheme.TEXT_FAINT, "No scene is running; the page Story says why");
      }
      if (!ModScene.tonight()) {
        if (Float.isNaN(s.tension)) tension.set("-", ModUiTheme.TEXT_FAINT, "Story tension (1..3)");
        else tension.set(ModGame.fmt(s.tension), tensionColor(s.tension), "Story tension " + s.tensionLabel);
        act.set(actName(s), Float.isNaN(s.tension) ? ModUiTheme.TEXT_FAINT : ModUiTheme.BLUE,
            "Story act derived from tension and the beat id");
      }
      aff.set(s.affinity == Integer.MIN_VALUE ? "-" : s.affinityLabel, affColor(s.affinity),
          "Player affinity: who the player has sided with");
      moodPill(grace, s.mood(0));
      moodPill(trip, s.mood(1));
      nlu.set(s.nluMode == null || s.nluMode.length() == 0 ? "-" : s.nluMode,
          "direct".equals(s.nluMode) ? ModUiTheme.GREEN : ModUiTheme.AMBER,
          "Player text injection mode: direct (no clipboard) or clipboard paste fallback");
    }

    private void moodPill(Pill p, ModSnapshot.MoodInfo m) {
      if (m == null || !m.present) {
        p.glyph = -1;
        p.set("-", ModUiTheme.TEXT_FAINT, "Mood not available yet");
        return;
      }
      p.glyph = m.locked ? ModUiTheme.G_LOCK : -1;
      p.set(m.typeName() + " " + m.strengthName().toLowerCase(), ModUiTheme.moodColor(m.type),
          (m.locked ? "LOCKED by the mod. " : "") + m.summary());
    }
  }

  static String phaseTip(ModSnapshot s) {
    switch (s.phase) {
      case ModGame.PHASE_LIVE: return "The apartment scene is live: every feature is available.";
      case ModGame.PHASE_INTRO: return ModScene.failed() ? "Remastered could not start tonight. Close the game, then try again or choose somebody else in the launcher."
          : ModScene.tonight() ? "The evening has not begun yet. The rest unlocks when Grace and Trip are ready."
          : "Intro (beat 0): story values work, engine features unlock when the scene goes live.";
      case ModGame.PHASE_STORY_OVER: return "The story has ended; the scene is still running.";
      default: return "The game is still loading. Features unlock automatically.";
    }
  }

  static String shortBeat(String n) {
    if (n == null) return "";
    return n.length() > 22 ? n.substring(0, 21) + "..." : n;
  }

  static Color tensionColor(float t) {
    if (t >= 2.5f) return ModUiTheme.RED;
    if (t >= 1.5f) return ModUiTheme.AMBER;
    return ModUiTheme.GREEN;
  }

  static Color affColor(int a) {
    if (a == Integer.MIN_VALUE) return ModUiTheme.TEXT_FAINT;
    if (a < 0) return ModUiTheme.GRACE;
    if (a > 0) return ModUiTheme.TRIP;
    return ModUiTheme.TEXT_DIM;
  }

  /** Rough act from tension/beat id: I (tension 1), II (tension 2), III crisis/therapy (tension 3 or beat >= 31). */
  static String actName(ModSnapshot s) {
    if (s.phase == ModGame.PHASE_STORY_OVER) return "Ended";
    if (s.activeBeatId >= 36) return "Ending";
    if (s.activeBeatId >= 31) return "Act III";
    if (Float.isNaN(s.tension)) return "Act -";
    if (s.tension >= 2.5f) return "Act III";
    if (s.tension >= 1.5f) return "Act II";
    return "Act I";
  }

  // =====================================================================================
  // status / toast strip
  // =====================================================================================

  static final class StatusStrip extends JPanel {
    String text = "Ready";
    int level = -1;
    long shownAt;
    final ModUiKit.Lbl msg;
    final ModUiKit.Lbl queue;
    final JComponent dot;
    final JComponent grip;

    StatusStrip() {
      super(new ModUiKit.LineLayout(10));
      setBackground(ModUiTheme.BG_SIDE);
      setBorder(ModUiTheme.empty(5, 14, 5, 4));
      dot = new JComponent() {
        public Dimension getPreferredSize() {
          return new Dimension(10, 10);
        }

        protected void paintComponent(Graphics g) {
          Graphics2D g2 = ModUiTheme.aa(g);
          g2.setColor(level < 0 ? ModUiTheme.ACCENT : ModUiTheme.levelColor(level));
          g2.fillOval(1, 1, 8, 8);
        }
      };
      msg = new ModUiKit.Lbl("Ready", ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
      msg.setCursor(Cursor.getPredefinedCursor(Cursor.HAND_CURSOR));
      ModUiKit.tip(msg, "Latest log message. Click to open the full log.");
      msg.addMouseListener(new MouseAdapter() {
        public void mousePressed(MouseEvent e) {
          go("settings");
        }
      });
      queue = new ModUiKit.Lbl("", ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_FAINT);
      grip = new JComponent() {
        public Dimension getPreferredSize() {
          return new Dimension(overlayMode ? 16 : 0, 16);
        }

        protected void paintComponent(Graphics g) {
          if (!overlayMode) return;
          ModUiTheme.paintGlyph((Graphics2D) g, ModUiTheme.G_GRIP, 0, 0, 16, ModUiTheme.TEXT_FAINT);
        }
      };
      grip.setCursor(Cursor.getPredefinedCursor(Cursor.SE_RESIZE_CURSOR));
      ModUiKit.tip(grip, "Drag to resize (switches to the floating layout)");
      grip.addMouseMotionListener(new MouseMotionAdapter() {
        public void mouseDragged(MouseEvent e) {
          if (!overlayMode || frame == null) return;
          Point p = SwingUtilities.convertPoint(grip, e.getPoint(), frame.getRootPane());
          if (!DOCK_FLOAT.equals(dockMode())) ModSettings.set(DOCK_KEY, DOCK_FLOAT);
          frame.setSize(Math.max(640, p.x + 4), Math.max(440, p.y + 4));
          frame.validate();
        }
      });
      add(dot);
      add(msg, ModUiKit.LineLayout.GROW);
      add(queue);
      add(grip);
    }

    public Dimension getPreferredSize() {
      return new Dimension(100, 28);
    }

    protected void paintComponent(Graphics g) {
      super.paintComponent(g);
      g.setColor(ModUiTheme.BORDER);
      g.drawLine(0, 0, getWidth(), 0);
    }

    void entry(ModLog.Entry e) {
      if (e == null) return;
      show("[" + e.source + "] " + e.message, e.level);
    }

    void show(String t, int lvl) {
      text = t;
      level = lvl;
      shownAt = System.currentTimeMillis();
      msg.text(t);
      msg.fg(lvl == ModLog.ERROR ? ModUiTheme.RED : (lvl == ModLog.WARN ? ModUiTheme.AMBER : ModUiTheme.TEXT));
      dot.repaint();
      setBackground(lvl == ModLog.ERROR ? ModUiTheme.mix(ModUiTheme.BG_SIDE, ModUiTheme.RED, 0.16f)
          : (lvl == ModLog.WARN ? ModUiTheme.mix(ModUiTheme.BG_SIDE, ModUiTheme.AMBER, 0.12f) : ModUiTheme.BG_SIDE));
      repaint();
    }

    void tick(ModSnapshot s, long now) {
      if (shownAt > 0 && now - shownAt > 7000) {
        shownAt = 0;
        msg.fg(ModUiTheme.TEXT_DIM);
        setBackground(ModUiTheme.BG_SIDE);
        repaint();
      }
      int q = s.engineQueue;
      String cur = s.engineCurrent;
      String qt;
      try {
        q = ModEngine.queueLength();
        cur = ModEngine.currentTaskLabel();
      } catch (Throwable ignored) {
      }
      if (!ModEngine.isRunning()) qt = "engine stopped";
      else if (cur != null && cur.length() > 0 && !cur.startsWith("snapshot")) qt = "running: " + cur + (q > 0 ? " (+" + q + ")" : "");
      else qt = q > 0 ? q + " queued" : "idle";
      queue.text(qt);
      queue.fg(q > 0 ? ModUiTheme.AMBER : ModUiTheme.TEXT_FAINT);
    }
  }

  // =====================================================================================
  // shutdown
  // =====================================================================================

  /** Stops the helper (used by tests; the helper also exits with the JVM or the game). */
  static void shutdown() {
    shuttingDown = true;
    if (timer != null) timer.stop();
    if (bridge != null) bridge.close();
    bridge = null;
    if (frame != null) frame.dispose();
  }
}
