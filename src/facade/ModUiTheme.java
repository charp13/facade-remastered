package facade;

import java.awt.BasicStroke;
import java.awt.Color;
import java.awt.Component;
import java.awt.Dimension;
import java.awt.Font;
import java.awt.FontMetrics;
import java.awt.Graphics;
import java.awt.Graphics2D;
import java.awt.GraphicsEnvironment;
import java.awt.Insets;
import java.awt.Rectangle;
import java.awt.RenderingHints;
import java.awt.Stroke;
import java.awt.geom.GeneralPath;

import javax.swing.BorderFactory;
import javax.swing.Icon;
import javax.swing.JButton;
import javax.swing.JComponent;
import javax.swing.UIManager;
import javax.swing.border.AbstractBorder;
import javax.swing.border.Border;
import javax.swing.plaf.ColorUIResource;
import javax.swing.plaf.FontUIResource;
import javax.swing.plaf.basic.BasicScrollBarUI;
import javax.swing.plaf.metal.DefaultMetalTheme;
import javax.swing.plaf.metal.MetalLookAndFeel;

/**
 * Colours, fonts, vector glyphs and look-and-feel defaults of the overlay UI (Java 1.4 / Swing 1.4).
 * Everything here is pure painting code; no game access.
 */
final class ModUiTheme {
  private ModUiTheme() {}

  // ---------------------------------------------------------------- palette
  static final Color BG = new Color(16, 18, 23);
  static final Color BG_SIDE = new Color(21, 23, 30);
  static final Color CARD = new Color(27, 30, 38);
  static final Color CARD_HI = new Color(35, 39, 50);
  static final Color INPUT = new Color(20, 22, 29);
  static final Color HOVER = new Color(44, 49, 62);
  static final Color BORDER = new Color(46, 51, 64);
  static final Color BORDER_HI = new Color(70, 77, 96);
  static final Color TEXT = new Color(231, 234, 241);
  static final Color TEXT_DIM = new Color(153, 161, 179);
  static final Color TEXT_FAINT = new Color(101, 110, 129);
  static final Color ACCENT = new Color(139, 122, 255);
  static final Color ACCENT_HI = new Color(161, 147, 255);
  static final Color ACCENT_LO = new Color(96, 82, 200);
  static final Color GREEN = new Color(74, 214, 128);
  static final Color AMBER = new Color(245, 185, 66);
  static final Color RED = new Color(244, 104, 104);
  static final Color BLUE = new Color(90, 160, 250);
  static final Color GRACE = new Color(240, 120, 180);
  static final Color TRIP = new Color(70, 190, 245);
  static final Color PLAYER = new Color(110, 224, 150);

  static final Color[] MOOD_COLORS = {
    new Color(160, 168, 186), // neutral
    new Color(250, 204, 21),  // happy
    new Color(244, 92, 92),   // angry
    new Color(167, 139, 250), // anxious
    new Color(96, 165, 250),  // rejected
    new Color(251, 146, 60)   // impatient
  };

  // ---------------------------------------------------------------- fonts
  static String family = "Dialog";
  static Font FONT, FONT_BOLD, FONT_SMALL, FONT_SMALL_BOLD, FONT_TINY, FONT_TITLE, FONT_H2, FONT_MONO, FONT_BIG;

  static {
    initFonts();
  }

  private static void initFonts() {
    String[] prefs = { "Segoe UI", "Tahoma", "Verdana", "Dialog" };
    try {
      String[] avail = GraphicsEnvironment.getLocalGraphicsEnvironment().getAvailableFontFamilyNames();
      outer:
      for (int p = 0; p < prefs.length; p++) {
        for (int i = 0; i < avail.length; i++) {
          if (avail[i].equalsIgnoreCase(prefs[p])) {
            family = avail[i];
            break outer;
          }
        }
      }
    } catch (Throwable ignored) {
      family = "Dialog";
    }
    FONT = new Font(family, Font.PLAIN, 12);
    FONT_BOLD = new Font(family, Font.BOLD, 12);
    FONT_SMALL = new Font(family, Font.PLAIN, 11);
    FONT_SMALL_BOLD = new Font(family, Font.BOLD, 11);
    FONT_TINY = new Font(family, Font.BOLD, 9);
    FONT_TITLE = new Font(family, Font.BOLD, 17);
    FONT_H2 = new Font(family, Font.BOLD, 13);
    FONT_BIG = new Font(family, Font.BOLD, 20);
    FONT_MONO = new Font("Monospaced", Font.PLAIN, 12);
  }

  // ---------------------------------------------------------------- helpers

  static Graphics2D aa(Graphics g) {
    Graphics2D g2 = (Graphics2D) g;
    g2.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
    g2.setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING, RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
    return g2;
  }

  /** Text antialiasing only (keeps crisp 1px lines). */
  static void aaText(Graphics g) {
    ((Graphics2D) g).setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING, RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
  }

  static Color alpha(Color c, int a) {
    return new Color(c.getRed(), c.getGreen(), c.getBlue(), a < 0 ? 0 : (a > 255 ? 255 : a));
  }

  static Color mix(Color a, Color b, float t) {
    float u = 1f - t;
    return new Color(clamp((int) (a.getRed() * u + b.getRed() * t)), clamp((int) (a.getGreen() * u + b.getGreen() * t)),
        clamp((int) (a.getBlue() * u + b.getBlue() * t)));
  }

  private static int clamp(int v) {
    return v < 0 ? 0 : (v > 255 ? 255 : v);
  }

  static Color moodColor(int type) {
    return type >= 0 && type < MOOD_COLORS.length ? MOOD_COLORS[type] : TEXT_FAINT;
  }

  static Color charColor(int ch) {
    return ch == 0 ? GRACE : (ch == 1 ? TRIP : (ch == 2 ? PLAYER : TEXT_DIM));
  }

  static Color levelColor(int level) {
    return level == ModLog.ERROR ? RED : (level == ModLog.WARN ? AMBER : GREEN);
  }

  static Color riskColor(int risk) {
    return risk == ModGame.RISK_RISKY ? RED : (risk == ModGame.RISK_MODERATE ? AMBER : GREEN);
  }

  static Color phaseColor(int phase) {
    switch (phase) {
      case ModGame.PHASE_LIVE: return GREEN;
      case ModGame.PHASE_INTRO: return BLUE;
      case ModGame.PHASE_STORY_OVER: return AMBER;
      default: return TEXT_FAINT;
    }
  }

  /** Clips text with an ellipsis to fit width (uses the graphics' metrics). */
  static String ellipsize(String s, FontMetrics fm, int width) {
    if (s == null) return "";
    if (fm.stringWidth(s) <= width) return s;
    String dots = "...";
    int dw = fm.stringWidth(dots);
    int n = s.length();
    while (n > 0 && fm.stringWidth(s.substring(0, n)) + dw > width) n--;
    return n <= 0 ? dots : s.substring(0, n) + dots;
  }

  static void drawCentered(Graphics2D g, String s, Rectangle r) {
    FontMetrics fm = g.getFontMetrics();
    int x = r.x + (r.width - fm.stringWidth(s)) / 2;
    int y = r.y + (r.height - fm.getHeight()) / 2 + fm.getAscent();
    g.drawString(s, x, y);
  }

  // ---------------------------------------------------------------- borders

  /** Rounded 1px outline border with padding; accent when the component has focus. */
  static final class RoundBorder extends AbstractBorder {
    final int arc;
    final Insets pad;

    RoundBorder(int arc, Insets pad) {
      this.arc = arc;
      this.pad = pad;
    }

    public void paintBorder(Component c, Graphics g, int x, int y, int w, int h) {
      Graphics2D g2 = (Graphics2D) g.create();
      try {
        aa(g2);
        boolean focus = c.hasFocus() && c.isEnabled();
        g2.setColor(focus ? ACCENT : BORDER_HI);
        g2.drawRoundRect(x, y, w - 1, h - 1, arc, arc);
      } finally {
        g2.dispose();
      }
    }

    public Insets getBorderInsets(Component c) {
      return new Insets(pad.top, pad.left, pad.bottom, pad.right);
    }

    public boolean isBorderOpaque() {
      return false;
    }
  }

  static Border fieldBorder() {
    return new RoundBorder(8, new Insets(4, 8, 4, 8));
  }

  static Border empty(int t, int l, int b, int r) {
    return BorderFactory.createEmptyBorder(t, l, b, r);
  }

  // ---------------------------------------------------------------- look and feel

  /** Dark Metal theme so that every non-custom component (popups, tooltips, spinners) matches. */
  static final class DarkMetal extends DefaultMetalTheme {
    public String getName() {
      return "Facade dark";
    }

    protected ColorUIResource getPrimary1() { return new ColorUIResource(ACCENT); }
    protected ColorUIResource getPrimary2() { return new ColorUIResource(ACCENT_LO); }
    protected ColorUIResource getPrimary3() { return new ColorUIResource(HOVER); }
    protected ColorUIResource getSecondary1() { return new ColorUIResource(BORDER_HI); }
    protected ColorUIResource getSecondary2() { return new ColorUIResource(BORDER); }
    protected ColorUIResource getSecondary3() { return new ColorUIResource(CARD); }
    protected ColorUIResource getWhite() { return new ColorUIResource(INPUT); }
    protected ColorUIResource getBlack() { return new ColorUIResource(TEXT); }

    public FontUIResource getControlTextFont() { return new FontUIResource(FONT); }
    public FontUIResource getSystemTextFont() { return new FontUIResource(FONT); }
    public FontUIResource getUserTextFont() { return new FontUIResource(FONT); }
    public FontUIResource getMenuTextFont() { return new FontUIResource(FONT); }
    public FontUIResource getWindowTitleFont() { return new FontUIResource(FONT_BOLD); }
    public FontUIResource getSubTextFont() { return new FontUIResource(FONT_SMALL); }
  }

  private static boolean installed;

  static synchronized void install() {
    if (installed) return;
    installed = true;
    try {
      MetalLookAndFeel.setCurrentTheme(new DarkMetal());
      UIManager.setLookAndFeel(new MetalLookAndFeel());
    } catch (Throwable t) {
      ModLog.warn("ui", "Look and feel: " + t);
    }
    try {
      put("Panel.background", BG);
      put("Viewport.background", CARD);
      put("ScrollPane.background", CARD);
      put("Label.foreground", TEXT);
      put("ToolTip.background", new Color(36, 40, 52));
      put("ToolTip.foreground", TEXT);
      UIManager.put("ToolTip.border", BorderFactory.createCompoundBorder(BorderFactory.createLineBorder(BORDER_HI),
          empty(5, 8, 5, 8)));
      UIManager.put("ToolTip.font", new FontUIResource(FONT_SMALL));
      put("TextField.background", INPUT);
      put("TextField.foreground", TEXT);
      put("TextField.caretForeground", TEXT);
      put("TextField.selectionBackground", ACCENT_LO);
      put("TextField.selectionForeground", Color.white);
      put("TextField.inactiveForeground", TEXT_FAINT);
      put("TextArea.background", INPUT);
      put("TextArea.foreground", TEXT);
      put("TextArea.caretForeground", TEXT);
      put("TextArea.selectionBackground", ACCENT_LO);
      put("TextArea.selectionForeground", Color.white);
      put("FormattedTextField.background", INPUT);
      put("FormattedTextField.foreground", TEXT);
      put("List.background", INPUT);
      put("List.foreground", TEXT);
      put("List.selectionBackground", ACCENT_LO);
      put("List.selectionForeground", Color.white);
      put("Table.background", CARD);
      put("Table.foreground", TEXT);
      put("Table.selectionBackground", ACCENT_LO);
      put("Table.selectionForeground", Color.white);
      put("TableHeader.background", CARD_HI);
      put("TableHeader.foreground", TEXT_DIM);
      put("ComboBox.background", INPUT);
      put("ComboBox.foreground", TEXT);
      put("ComboBox.selectionBackground", ACCENT_LO);
      put("ComboBox.selectionForeground", Color.white);
      put("ComboBox.disabledBackground", CARD);
      put("ComboBox.disabledForeground", TEXT_FAINT);
      put("PopupMenu.background", CARD_HI);
      put("MenuItem.background", CARD_HI);
      put("MenuItem.foreground", TEXT);
      put("MenuItem.selectionBackground", ACCENT_LO);
      put("MenuItem.selectionForeground", Color.white);
      put("ScrollBar.background", CARD);
      put("ScrollBar.track", CARD);
      put("ScrollBar.thumb", BORDER_HI);
      put("CheckBox.background", CARD);
      put("CheckBox.foreground", TEXT);
      put("OptionPane.background", CARD);
      put("OptionPane.messageForeground", TEXT);
      put("SplitPane.background", BG);
      UIManager.put("SplitPane.border", BorderFactory.createEmptyBorder());
      UIManager.put("ScrollPane.border", BorderFactory.createEmptyBorder());
      UIManager.put("Table.focusCellHighlightBorder", BorderFactory.createEmptyBorder(0, 6, 0, 6));
      UIManager.put("List.focusCellHighlightBorder", BorderFactory.createEmptyBorder(0, 6, 0, 6));
      UIManager.put("ToolTipManager.enableToolTipMode", "allWindows");
    } catch (Throwable t) {
      ModLog.warn("ui", "UI defaults: " + t);
    }
    try {
      javax.swing.ToolTipManager.sharedInstance().setInitialDelay(450);
      javax.swing.ToolTipManager.sharedInstance().setDismissDelay(15000);
    } catch (Throwable ignored) {
    }
  }

  private static void put(String key, Color c) {
    UIManager.put(key, new ColorUIResource(c));
  }

  // ---------------------------------------------------------------- scroll bars

  static final class ScrollUI extends BasicScrollBarUI {
    /** Own rollover tracking (BasicScrollBarUI.isThumbRollover is Java 1.5). */
    boolean hover;
    private java.awt.event.MouseAdapter hoverListener;

    protected void installListeners() {
      super.installListeners();
      hoverListener = new java.awt.event.MouseAdapter() {
        public void mouseEntered(java.awt.event.MouseEvent e) {
          hover = true;
          scrollbar.repaint();
        }

        public void mouseExited(java.awt.event.MouseEvent e) {
          hover = false;
          scrollbar.repaint();
        }
      };
      scrollbar.addMouseListener(hoverListener);
    }

    protected void uninstallListeners() {
      if (hoverListener != null) scrollbar.removeMouseListener(hoverListener);
      super.uninstallListeners();
    }

    protected void configureScrollBarColors() {
      thumbColor = BORDER_HI;
      trackColor = CARD;
    }

    protected JButton createDecreaseButton(int orientation) {
      return zeroButton();
    }

    protected JButton createIncreaseButton(int orientation) {
      return zeroButton();
    }

    private JButton zeroButton() {
      JButton b = new JButton();
      b.setPreferredSize(new Dimension(0, 0));
      b.setMinimumSize(new Dimension(0, 0));
      b.setMaximumSize(new Dimension(0, 0));
      b.setFocusable(false);
      return b;
    }

    protected void paintTrack(Graphics g, JComponent c, Rectangle r) {
      g.setColor(c.getParent() != null ? c.getParent().getBackground() : CARD);
      g.fillRect(r.x, r.y, r.width, r.height);
    }

    protected void paintThumb(Graphics g, JComponent c, Rectangle r) {
      if (r.isEmpty() || !scrollbar.isEnabled()) return;
      Graphics2D g2 = aa(g);
      boolean v = scrollbar.getOrientation() == javax.swing.JScrollBar.VERTICAL;
      int pad = 3;
      int x = r.x + (v ? pad : 1), y = r.y + (v ? 1 : pad);
      int w = r.width - (v ? pad * 2 : 2), h = r.height - (v ? 2 : pad * 2);
      g2.setColor(isDragging || hover ? TEXT_FAINT : BORDER_HI);
      int arc = Math.min(w, h);
      g2.fillRoundRect(x, y, w, h, arc, arc);
    }

    public Dimension getPreferredSize(JComponent c) {
      return scrollbar.getOrientation() == javax.swing.JScrollBar.VERTICAL ? new Dimension(11, 40) : new Dimension(40, 11);
    }
  }

  // ---------------------------------------------------------------- glyphs

  static final int G_DASH = 0, G_PEOPLE = 1, G_BOOK = 2, G_HEART = 3, G_CUBE = 4, G_PERSON = 5, G_SLIDERS = 6,
      G_DOC = 7, G_GEAR = 8, G_LIST = 9, G_LOCK = 10, G_UNLOCK = 11, G_CLOSE = 12, G_DOCK_L = 13, G_DOCK_R = 14,
      G_FLOAT = 15, G_SEARCH = 16, G_PLAY = 17, G_STOP = 18, G_REFRESH = 19, G_COPY = 20, G_FLASK = 21,
      G_CHEV_D = 22, G_CHEV_R = 23, G_WARN = 24, G_CHECK = 25, G_SKIP = 26, G_DRINK = 27, G_PIN = 28, G_CHAT = 29,
      G_FOLDER = 30, G_SAVE = 31, G_PLUS = 32, G_MINUS = 33, G_DOOR = 34, G_PHONE = 35, G_MUSIC = 36, G_MUTE = 37,
      G_EYE = 38, G_HAND = 39, G_ARROW_U = 40, G_ARROW_D = 41, G_ARROW_L = 42, G_ARROW_R = 43, G_STAR = 44,
      G_INFO = 45, G_SEND = 46, G_TARGET = 47, G_BOLT = 48, G_FILTER = 49, G_EXPAND = 50, G_MAP = 51, G_GRIP = 52;

  /** A vector icon painted with strokes. */
  static final class Glyph implements Icon {
    final int glyph;
    final int size;
    Color color;

    Glyph(int glyph, int size, Color color) {
      this.glyph = glyph;
      this.size = size;
      this.color = color;
    }

    public void paintIcon(Component c, Graphics g, int x, int y) {
      Graphics2D g2 = (Graphics2D) g.create();
      try {
        Color col = color;
        if (c != null && !c.isEnabled()) col = TEXT_FAINT;
        paintGlyph(g2, glyph, x, y, size, col);
      } finally {
        g2.dispose();
      }
    }

    public int getIconWidth() {
      return size;
    }

    public int getIconHeight() {
      return size;
    }
  }

  static Glyph icon(int glyph, int size, Color c) {
    return new Glyph(glyph, size, c);
  }

  /** Paints a glyph in a size x size box at (x, y). Coordinates below use a 16-unit design grid. */
  static void paintGlyph(Graphics2D g, int glyph, int x, int y, int size, Color c) {
    aa(g);
    java.awt.geom.AffineTransform saved = g.getTransform();
    g.translate(x, y);
    double s = size / 16.0;
    g.scale(s, s);
    Stroke old = g.getStroke();
    g.setStroke(new BasicStroke(1.6f, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND));
    g.setColor(c);
    try {
      switch (glyph) {
        case G_DASH:
          g.drawRoundRect(2, 2, 5, 5, 2, 2);
          g.drawRoundRect(9, 2, 5, 5, 2, 2);
          g.drawRoundRect(2, 9, 5, 5, 2, 2);
          g.drawRoundRect(9, 9, 5, 5, 2, 2);
          break;
        case G_PEOPLE:
          g.drawOval(3, 2, 5, 5);
          g.drawArc(0, 9, 11, 9, 0, 180);
          g.drawOval(10, 4, 4, 4);
          g.drawArc(9, 10, 7, 7, 0, 160);
          break;
        case G_BOOK:
          g.drawLine(8, 4, 8, 14);
          g.drawRoundRect(1, 3, 7, 10, 2, 2);
          g.drawRoundRect(8, 3, 7, 10, 2, 2);
          break;
        case G_HEART: {
          GeneralPath p = new GeneralPath();
          p.moveTo(8, 14);
          p.curveTo(1, 9, 0, 6, 2, 3.5f);
          p.curveTo(4, 1.5f, 7, 2, 8, 5);
          p.curveTo(9, 2, 12, 1.5f, 14, 3.5f);
          p.curveTo(16, 6, 15, 9, 8, 14);
          g.draw(p);
          break;
        }
        case G_CUBE: {
          GeneralPath p = new GeneralPath();
          p.moveTo(8, 1.5f);
          p.lineTo(14, 4.5f);
          p.lineTo(14, 11.5f);
          p.lineTo(8, 14.5f);
          p.lineTo(2, 11.5f);
          p.lineTo(2, 4.5f);
          p.closePath();
          g.draw(p);
          g.drawLine(2, 4, 8, 7);
          g.drawLine(14, 4, 8, 7);
          g.drawLine(8, 7, 8, 14);
          break;
        }
        case G_PERSON:
          g.drawOval(5, 1, 6, 6);
          g.drawArc(2, 9, 12, 11, 0, 180);
          break;
        case G_SLIDERS:
          g.drawLine(2, 4, 14, 4);
          g.drawLine(2, 8, 14, 8);
          g.drawLine(2, 12, 14, 12);
          g.fillOval(4, 2, 4, 4);
          g.fillOval(9, 6, 4, 4);
          g.fillOval(5, 10, 4, 4);
          break;
        case G_DOC:
          g.drawRoundRect(3, 1, 10, 14, 2, 2);
          g.drawLine(6, 5, 10, 5);
          g.drawLine(6, 8, 10, 8);
          g.drawLine(6, 11, 9, 11);
          break;
        case G_GEAR: {
          g.drawOval(5, 5, 6, 6);
          for (int i = 0; i < 8; i++) {
            double a = i * Math.PI / 4;
            g.drawLine((int) Math.round(8 + Math.cos(a) * 5), (int) Math.round(8 + Math.sin(a) * 5),
                (int) Math.round(8 + Math.cos(a) * 7), (int) Math.round(8 + Math.sin(a) * 7));
          }
          break;
        }
        case G_LIST:
          g.drawLine(5, 4, 14, 4);
          g.drawLine(5, 8, 14, 8);
          g.drawLine(5, 12, 14, 12);
          g.fillOval(1, 3, 2, 2);
          g.fillOval(1, 7, 2, 2);
          g.fillOval(1, 11, 2, 2);
          break;
        case G_LOCK:
          g.fillRoundRect(3, 7, 10, 8, 2, 2);
          g.drawArc(5, 2, 6, 9, 0, 180);
          g.drawLine(5, 6, 5, 8);
          g.drawLine(11, 6, 11, 8);
          break;
        case G_UNLOCK:
          g.drawRoundRect(3, 7, 10, 8, 2, 2);
          g.drawArc(5, 1, 6, 8, 20, 160);
          g.drawLine(5, 5, 5, 7);
          break;
        case G_CLOSE:
          g.drawLine(4, 4, 12, 12);
          g.drawLine(12, 4, 4, 12);
          break;
        case G_DOCK_L:
          g.drawRoundRect(1, 2, 14, 12, 2, 2);
          g.fillRect(2, 3, 5, 11);
          break;
        case G_DOCK_R:
          g.drawRoundRect(1, 2, 14, 12, 2, 2);
          g.fillRect(10, 3, 5, 11);
          break;
        case G_FLOAT:
          g.drawRoundRect(1, 4, 10, 10, 2, 2);
          g.drawRoundRect(5, 1, 10, 9, 2, 2);
          break;
        case G_SEARCH:
          g.drawOval(2, 2, 8, 8);
          g.drawLine(9, 9, 14, 14);
          break;
        case G_PLAY: {
          GeneralPath p = new GeneralPath();
          p.moveTo(4, 2);
          p.lineTo(13, 8);
          p.lineTo(4, 14);
          p.closePath();
          g.fill(p);
          break;
        }
        case G_STOP:
          g.fillRoundRect(3, 3, 10, 10, 2, 2);
          break;
        case G_REFRESH:
          g.drawArc(2, 2, 12, 12, 60, 270);
          g.drawLine(13, 1, 13, 5);
          g.drawLine(13, 5, 9, 5);
          break;
        case G_COPY:
          g.drawRoundRect(5, 5, 9, 10, 2, 2);
          g.drawRoundRect(2, 1, 9, 10, 2, 2);
          break;
        case G_FLASK: {
          GeneralPath p = new GeneralPath();
          p.moveTo(6, 1);
          p.lineTo(6, 6);
          p.lineTo(2, 14);
          p.lineTo(14, 14);
          p.lineTo(10, 6);
          p.lineTo(10, 1);
          g.draw(p);
          g.drawLine(5, 1, 11, 1);
          g.drawLine(4, 10, 12, 10);
          break;
        }
        case G_CHEV_D:
          g.drawLine(4, 6, 8, 10);
          g.drawLine(8, 10, 12, 6);
          break;
        case G_CHEV_R:
          g.drawLine(6, 4, 10, 8);
          g.drawLine(10, 8, 6, 12);
          break;
        case G_WARN: {
          GeneralPath p = new GeneralPath();
          p.moveTo(8, 1.5f);
          p.lineTo(15, 14);
          p.lineTo(1, 14);
          p.closePath();
          g.draw(p);
          g.drawLine(8, 6, 8, 9);
          g.fillOval(7, 11, 2, 2);
          break;
        }
        case G_CHECK:
          g.drawLine(3, 8, 7, 12);
          g.drawLine(7, 12, 13, 4);
          break;
        case G_SKIP: {
          GeneralPath p = new GeneralPath();
          p.moveTo(2, 3);
          p.lineTo(10, 8);
          p.lineTo(2, 13);
          p.closePath();
          g.fill(p);
          g.drawLine(13, 3, 13, 13);
          break;
        }
        case G_DRINK: {
          GeneralPath p = new GeneralPath();
          p.moveTo(2, 2);
          p.lineTo(14, 2);
          p.lineTo(8, 9);
          p.closePath();
          g.draw(p);
          g.drawLine(8, 9, 8, 14);
          g.drawLine(5, 14, 11, 14);
          break;
        }
        case G_PIN:
          g.drawOval(4, 1, 8, 8);
          g.drawLine(8, 9, 8, 15);
          g.fillOval(7, 4, 2, 2);
          break;
        case G_CHAT:
          g.drawRoundRect(1, 2, 14, 9, 4, 4);
          g.drawLine(4, 11, 3, 14);
          g.drawLine(3, 14, 8, 11);
          break;
        case G_FOLDER: {
          GeneralPath p = new GeneralPath();
          p.moveTo(1, 3);
          p.lineTo(6, 3);
          p.lineTo(8, 5);
          p.lineTo(15, 5);
          p.lineTo(15, 13);
          p.lineTo(1, 13);
          p.closePath();
          g.draw(p);
          break;
        }
        case G_SAVE:
          g.drawRoundRect(2, 2, 12, 12, 2, 2);
          g.drawRect(5, 2, 6, 4);
          g.drawRect(5, 9, 6, 5);
          break;
        case G_PLUS:
          g.drawLine(8, 3, 8, 13);
          g.drawLine(3, 8, 13, 8);
          break;
        case G_MINUS:
          g.drawLine(3, 8, 13, 8);
          break;
        case G_DOOR:
          g.drawRect(3, 1, 10, 14);
          g.fillOval(10, 8, 2, 2);
          break;
        case G_PHONE: {
          g.drawRoundRect(4, 1, 8, 14, 3, 3);
          g.drawLine(7, 12, 9, 12);
          break;
        }
        case G_MUSIC:
          g.drawLine(6, 12, 6, 2);
          g.drawLine(6, 2, 14, 1);
          g.drawLine(14, 1, 14, 11);
          g.fillOval(2, 10, 5, 4);
          g.fillOval(10, 9, 5, 4);
          break;
        case G_MUTE: {
          GeneralPath p = new GeneralPath();
          p.moveTo(1, 6);
          p.lineTo(4, 6);
          p.lineTo(8, 2);
          p.lineTo(8, 14);
          p.lineTo(4, 10);
          p.lineTo(1, 10);
          p.closePath();
          g.draw(p);
          g.drawLine(11, 6, 15, 10);
          g.drawLine(15, 6, 11, 10);
          break;
        }
        case G_EYE:
          g.drawArc(1, 3, 14, 12, 20, 140);
          g.drawArc(1, 1, 14, 12, 200, 140);
          g.drawOval(6, 5, 4, 4);
          break;
        case G_HAND:
          g.drawLine(4, 8, 4, 4);
          g.drawLine(7, 7, 7, 2);
          g.drawLine(10, 7, 10, 3);
          g.drawLine(13, 8, 13, 5);
          g.drawArc(3, 5, 10, 10, 180, 180);
          break;
        case G_ARROW_U:
          g.drawLine(8, 2, 8, 14);
          g.drawLine(3, 7, 8, 2);
          g.drawLine(13, 7, 8, 2);
          break;
        case G_ARROW_D:
          g.drawLine(8, 2, 8, 14);
          g.drawLine(3, 9, 8, 14);
          g.drawLine(13, 9, 8, 14);
          break;
        case G_ARROW_L:
          g.drawLine(2, 8, 14, 8);
          g.drawLine(7, 3, 2, 8);
          g.drawLine(7, 13, 2, 8);
          break;
        case G_ARROW_R:
          g.drawLine(2, 8, 14, 8);
          g.drawLine(9, 3, 14, 8);
          g.drawLine(9, 13, 14, 8);
          break;
        case G_STAR: {
          GeneralPath p = new GeneralPath();
          for (int i = 0; i < 10; i++) {
            double a = -Math.PI / 2 + i * Math.PI / 5;
            double r = i % 2 == 0 ? 7 : 3;
            float px = (float) (8 + Math.cos(a) * r), py = (float) (8.5 + Math.sin(a) * r);
            if (i == 0) p.moveTo(px, py);
            else p.lineTo(px, py);
          }
          p.closePath();
          g.draw(p);
          break;
        }
        case G_INFO:
          g.drawOval(1, 1, 14, 14);
          g.drawLine(8, 7, 8, 12);
          g.fillOval(7, 3, 2, 2);
          break;
        case G_SEND: {
          GeneralPath p = new GeneralPath();
          p.moveTo(1, 2);
          p.lineTo(15, 8);
          p.lineTo(1, 14);
          p.lineTo(4, 8);
          p.closePath();
          g.draw(p);
          g.drawLine(4, 8, 9, 8);
          break;
        }
        case G_TARGET:
          g.drawOval(2, 2, 12, 12);
          g.drawLine(8, 0, 8, 4);
          g.drawLine(8, 12, 8, 16);
          g.drawLine(0, 8, 4, 8);
          g.drawLine(12, 8, 16, 8);
          break;
        case G_BOLT: {
          GeneralPath p = new GeneralPath();
          p.moveTo(9, 1);
          p.lineTo(3, 9);
          p.lineTo(8, 9);
          p.lineTo(7, 15);
          p.lineTo(13, 7);
          p.lineTo(8, 7);
          p.closePath();
          g.fill(p);
          break;
        }
        case G_EXPAND:
          g.drawRoundRect(2, 2, 12, 12, 3, 3);
          g.drawLine(5, 5, 7, 5);
          g.drawLine(5, 5, 5, 7);
          g.drawLine(11, 11, 9, 11);
          g.drawLine(11, 11, 11, 9);
          break;
        case G_MAP: {
          GeneralPath p = new GeneralPath();
          p.moveTo(1, 3);
          p.lineTo(5.5f, 1.5f);
          p.lineTo(10.5f, 3.5f);
          p.lineTo(15, 2);
          p.lineTo(15, 13);
          p.lineTo(10.5f, 14.5f);
          p.lineTo(5.5f, 12.5f);
          p.lineTo(1, 14);
          p.closePath();
          g.draw(p);
          g.drawLine(5, 2, 5, 12);
          g.drawLine(11, 4, 11, 14);
          break;
        }
        case G_GRIP:
          g.drawLine(14, 6, 6, 14);
          g.drawLine(14, 10, 10, 14);
          g.drawLine(14, 14, 14, 14);
          break;
        case G_FILTER: {
          GeneralPath p = new GeneralPath();
          p.moveTo(1, 2);
          p.lineTo(15, 2);
          p.lineTo(10, 8);
          p.lineTo(10, 14);
          p.lineTo(6, 12);
          p.lineTo(6, 8);
          p.closePath();
          g.draw(p);
          break;
        }
        default:
          g.fillOval(5, 5, 6, 6);
      }
    } finally {
      g.setStroke(old);
      g.setTransform(saved);
    }
  }
}
