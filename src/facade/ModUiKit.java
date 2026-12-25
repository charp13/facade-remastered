package facade;

import java.awt.Color;
import java.awt.Component;
import java.awt.Container;
import java.awt.Dimension;
import java.awt.Font;
import java.awt.FontMetrics;
import java.awt.Graphics;
import java.awt.Graphics2D;
import java.awt.Insets;
import java.awt.LayoutManager;
import java.awt.LayoutManager2;
import java.awt.Rectangle;
import java.awt.event.ActionEvent;
import java.awt.event.ActionListener;
import java.awt.event.FocusAdapter;
import java.awt.event.FocusEvent;
import java.util.ArrayList;

import javax.swing.AbstractButton;
import javax.swing.BorderFactory;
import javax.swing.JButton;
import javax.swing.JComboBox;
import javax.swing.JComponent;
import javax.swing.JLabel;
import javax.swing.JList;
import javax.swing.JPanel;
import javax.swing.JScrollPane;
import javax.swing.JTable;
import javax.swing.JTextArea;
import javax.swing.JTextField;
import javax.swing.JToggleButton;
import javax.swing.JViewport;
import javax.swing.ListCellRenderer;
import javax.swing.Scrollable;
import javax.swing.SwingConstants;
import javax.swing.plaf.basic.BasicComboBoxUI;
import javax.swing.plaf.basic.BasicComboPopup;
import javax.swing.plaf.basic.ComboPopup;
import javax.swing.table.TableCellRenderer;
import javax.swing.table.TableModel;

/**
 * Custom-painted components and width-aware layouts for the overlay (Java 1.4 / Swing 1.4).
 * Layouts implement HFWLayout (height for a given width) so wrapping rows and text work inside scroll panes.
 */
final class ModUiKit {
  private ModUiKit() {}

  // =====================================================================================
  // safe listeners
  // =====================================================================================

  /** ActionListener that never lets an exception escape to the EDT. */
  abstract static class Act implements ActionListener {
    public final void actionPerformed(ActionEvent e) {
      try {
        run();
      } catch (Throwable t) {
        ModUi.uiError("action", t);
      }
    }

    abstract void run() throws Throwable;
  }

  static boolean eq(String a, String b) {
    return a == null ? b == null : a.equals(b);
  }

  /** Escapes text for Swing HTML. */
  static String esc(String s) {
    if (s == null) return "";
    StringBuffer sb = new StringBuffer(s.length() + 16);
    for (int i = 0; i < s.length(); i++) {
      char c = s.charAt(i);
      if (c == '<') sb.append("&lt;");
      else if (c == '>') sb.append("&gt;");
      else if (c == '&') sb.append("&amp;");
      else if (c == '\n') sb.append("<br>");
      else sb.append(c);
    }
    return sb.toString();
  }

  /** Sets a word-wrapped HTML tooltip. */
  static void tip(JComponent c, String text) {
    if (text == null || text.length() == 0) {
      c.setToolTipText(null);
      return;
    }
    StringBuffer sb = new StringBuffer("<html>");
    int col = 0;
    String[] words = text.split(" ");
    for (int i = 0; i < words.length; i++) {
      String w = words[i];
      if (col > 0 && col + w.length() > 64) {
        sb.append("<br>");
        col = 0;
      } else if (i > 0) {
        sb.append(' ');
        col++;
      }
      sb.append(esc(w));
      int nl = w.lastIndexOf('\n');
      col = nl >= 0 ? w.length() - nl - 1 : col + w.length();
    }
    sb.append("</html>");
    c.setToolTipText(sb.toString());
  }

  static final String EXPERIMENTAL_TIP = "Experimental: untested against the live game. It is guarded, but watch the log for the result.";

  // =====================================================================================
  // width-aware layouts
  // =====================================================================================

  interface HeightForWidth {
    int heightForWidth(int w);
  }

  interface HFWLayout extends LayoutManager {
    int heightForWidth(Container c, int w);
  }

  static int hfw(Component c, int w) {
    if (c instanceof HeightForWidth) return ((HeightForWidth) c).heightForWidth(w);
    if (c instanceof Container) {
      LayoutManager lm = ((Container) c).getLayout();
      if (lm instanceof HFWLayout) return ((HFWLayout) lm).heightForWidth((Container) c, w);
    }
    return c.getPreferredSize().height;
  }

  /** Vertical stack: every child gets the full width and its height-for-width. */
  static final class ColumnLayout implements HFWLayout {
    final int gap;
    boolean fillLast;

    ColumnLayout(int gap) {
      this.gap = gap;
    }

    public void addLayoutComponent(String name, Component comp) {}

    public void removeLayoutComponent(Component comp) {}

    public Dimension preferredLayoutSize(Container p) {
      Insets in = p.getInsets();
      int maxW = 0;
      for (int i = 0; i < p.getComponentCount(); i++) {
        Component c = p.getComponent(i);
        if (c.isVisible()) maxW = Math.max(maxW, c.getPreferredSize().width);
      }
      int w = p.getWidth() > 0 ? p.getWidth() : maxW + in.left + in.right;
      return new Dimension(maxW + in.left + in.right, heightForWidth(p, w));
    }

    public Dimension minimumLayoutSize(Container p) {
      return new Dimension(10, 10);
    }

    public int heightForWidth(Container p, int w) {
      Insets in = p.getInsets();
      int cw = Math.max(1, w - in.left - in.right);
      int h = in.top + in.bottom;
      int n = 0;
      for (int i = 0; i < p.getComponentCount(); i++) {
        Component c = p.getComponent(i);
        if (!c.isVisible()) continue;
        h += hfw(c, cw);
        n++;
      }
      if (n > 1) h += gap * (n - 1);
      return h;
    }

    public void layoutContainer(Container p) {
      Insets in = p.getInsets();
      int cw = Math.max(1, p.getWidth() - in.left - in.right);
      int y = in.top;
      int last = -1;
      for (int i = 0; i < p.getComponentCount(); i++) if (p.getComponent(i).isVisible()) last = i;
      for (int i = 0; i < p.getComponentCount(); i++) {
        Component c = p.getComponent(i);
        if (!c.isVisible()) continue;
        int h = hfw(c, cw);
        if (fillLast && i == last) h = Math.max(h, p.getHeight() - in.bottom - y);
        c.setBounds(in.left, y, cw, h);
        y += h + gap;
      }
    }
  }

  /** Left-aligned flow that wraps and reports its wrapped height. */
  static final class WrapLayout implements HFWLayout {
    final int hgap, vgap;

    WrapLayout(int hgap, int vgap) {
      this.hgap = hgap;
      this.vgap = vgap;
    }

    public void addLayoutComponent(String name, Component comp) {}

    public void removeLayoutComponent(Component comp) {}

    public Dimension preferredLayoutSize(Container p) {
      Insets in = p.getInsets();
      int w = 0, n = 0;
      for (int i = 0; i < p.getComponentCount(); i++) {
        Component c = p.getComponent(i);
        if (!c.isVisible()) continue;
        w += c.getPreferredSize().width;
        n++;
      }
      if (n > 1) w += hgap * (n - 1);
      w += in.left + in.right;
      int lw = p.getWidth() > 0 ? p.getWidth() : w;
      return new Dimension(w, heightForWidth(p, lw));
    }

    public Dimension minimumLayoutSize(Container p) {
      return new Dimension(10, 10);
    }

    public int heightForWidth(Container p, int w) {
      return run(p, w, false);
    }

    public void layoutContainer(Container p) {
      run(p, p.getWidth(), true);
    }

    private int run(Container p, int w, boolean apply) {
      Insets in = p.getInsets();
      int avail = Math.max(1, w - in.left - in.right);
      int x = 0, y = 0, rowH = 0;
      int rowStart = 0;
      int count = p.getComponentCount();
      int[] xs = new int[count], ws = new int[count], hs = new int[count];
      boolean any = false;
      for (int i = 0; i < count; i++) {
        Component c = p.getComponent(i);
        if (!c.isVisible()) continue;
        Dimension d = c.getPreferredSize();
        int cw = Math.min(d.width, avail);
        if (x > 0 && x + cw > avail) {
          if (apply) place(p, rowStart, i, xs, ws, hs, in.left, in.top + y, rowH);
          y += rowH + vgap;
          x = 0;
          rowH = 0;
          rowStart = i;
        }
        xs[i] = x;
        ws[i] = cw;
        hs[i] = d.height;
        x += cw + hgap;
        rowH = Math.max(rowH, d.height);
        any = true;
      }
      if (apply) place(p, rowStart, count, xs, ws, hs, in.left, in.top + y, rowH);
      return in.top + in.bottom + (any ? y + rowH : 0);
    }

    private void place(Container p, int from, int to, int[] xs, int[] ws, int[] hs, int ox, int oy, int rowH) {
      for (int i = from; i < to; i++) {
        Component c = p.getComponent(i);
        if (!c.isVisible()) continue;
        c.setBounds(ox + xs[i], oy + (rowH - hs[i]) / 2, ws[i], hs[i]);
      }
    }
  }

  /** Responsive equal-width grid: as many columns (up to maxCols) as fit with minCellW. */
  static final class GridFlow implements HFWLayout {
    final int maxCols, minCellW, hgap, vgap;

    GridFlow(int maxCols, int minCellW, int hgap, int vgap) {
      this.maxCols = maxCols;
      this.minCellW = minCellW;
      this.hgap = hgap;
      this.vgap = vgap;
    }

    public void addLayoutComponent(String name, Component comp) {}

    public void removeLayoutComponent(Component comp) {}

    int cols(int avail, int n) {
      int c = (avail + hgap) / (minCellW + hgap);
      if (c > maxCols) c = maxCols;
      if (c > n) c = n;
      return c < 1 ? 1 : c;
    }

    public Dimension preferredLayoutSize(Container p) {
      Insets in = p.getInsets();
      int w = p.getWidth() > 0 ? p.getWidth() : minCellW + in.left + in.right;
      return new Dimension(minCellW + in.left + in.right, heightForWidth(p, w));
    }

    public Dimension minimumLayoutSize(Container p) {
      return new Dimension(10, 10);
    }

    public int heightForWidth(Container p, int w) {
      return run(p, w, false);
    }

    public void layoutContainer(Container p) {
      run(p, p.getWidth(), true);
    }

    private int run(Container p, int w, boolean apply) {
      Insets in = p.getInsets();
      int avail = Math.max(1, w - in.left - in.right);
      ArrayList vis = new ArrayList();
      for (int i = 0; i < p.getComponentCount(); i++) if (p.getComponent(i).isVisible()) vis.add(p.getComponent(i));
      int n = vis.size();
      if (n == 0) return in.top + in.bottom;
      int cols = cols(avail, n);
      int cellW = (avail - (cols - 1) * hgap) / cols;
      int y = in.top;
      for (int r = 0; r * cols < n; r++) {
        int rowH = 0;
        for (int c = 0; c < cols && r * cols + c < n; c++) rowH = Math.max(rowH, hfw((Component) vis.get(r * cols + c), cellW));
        if (apply) {
          for (int c = 0; c < cols && r * cols + c < n; c++) {
            ((Component) vis.get(r * cols + c)).setBounds(in.left + c * (cellW + hgap), y, cellW, rowH);
          }
        }
        y += rowH + vgap;
      }
      return y - vgap + in.bottom;
    }
  }

  /** Single horizontal row; components added with the constraint GROW share the spare width. */
  static final class LineLayout implements LayoutManager2, HFWLayout {
    static final String GROW = "grow";
    final int gap;
    private final ArrayList grow = new ArrayList();

    LineLayout(int gap) {
      this.gap = gap;
    }

    public void addLayoutComponent(Component comp, Object constraints) {
      if (GROW.equals(constraints) && !grow.contains(comp)) grow.add(comp);
    }

    public void addLayoutComponent(String name, Component comp) {
      if (GROW.equals(name) && !grow.contains(comp)) grow.add(comp);
    }

    public void removeLayoutComponent(Component comp) {
      grow.remove(comp);
    }

    public Dimension maximumLayoutSize(Container target) {
      return new Dimension(Integer.MAX_VALUE, Integer.MAX_VALUE);
    }

    public float getLayoutAlignmentX(Container target) {
      return 0f;
    }

    public float getLayoutAlignmentY(Container target) {
      return 0f;
    }

    public void invalidateLayout(Container target) {}

    public Dimension preferredLayoutSize(Container p) {
      Insets in = p.getInsets();
      int w = 0, h = 0, n = 0;
      for (int i = 0; i < p.getComponentCount(); i++) {
        Component c = p.getComponent(i);
        if (!c.isVisible()) continue;
        Dimension d = c.getPreferredSize();
        w += grow.contains(c) ? Math.min(d.width, 120) : d.width;
        h = Math.max(h, d.height);
        n++;
      }
      if (n > 1) w += gap * (n - 1);
      return new Dimension(w + in.left + in.right, h + in.top + in.bottom);
    }

    public Dimension minimumLayoutSize(Container p) {
      return new Dimension(10, 10);
    }

    public int heightForWidth(Container p, int w) {
      return run(p, w, false);
    }

    public void layoutContainer(Container p) {
      run(p, p.getWidth(), true);
    }

    private int run(Container p, int w, boolean apply) {
      Insets in = p.getInsets();
      int avail = Math.max(1, w - in.left - in.right);
      int fixed = 0, ng = 0, n = 0;
      for (int i = 0; i < p.getComponentCount(); i++) {
        Component c = p.getComponent(i);
        if (!c.isVisible()) continue;
        n++;
        if (grow.contains(c)) ng++;
        else fixed += c.getPreferredSize().width;
      }
      if (n > 1) fixed += gap * (n - 1);
      int growW = ng == 0 ? 0 : Math.max(20, (avail - fixed) / ng);
      int rowH = 0;
      for (int i = 0; i < p.getComponentCount(); i++) {
        Component c = p.getComponent(i);
        if (!c.isVisible()) continue;
        int ch = grow.contains(c) ? hfw(c, growW) : c.getPreferredSize().height;
        rowH = Math.max(rowH, ch);
      }
      if (apply) {
        int x = in.left;
        int top = in.top + Math.max(0, (p.getHeight() - in.top - in.bottom - rowH) / 2);
        for (int i = 0; i < p.getComponentCount(); i++) {
          Component c = p.getComponent(i);
          if (!c.isVisible()) continue;
          boolean g = grow.contains(c);
          int cw = g ? growW : c.getPreferredSize().width;
          int ch = g ? hfw(c, growW) : c.getPreferredSize().height;
          if (ch > rowH) ch = rowH;
          c.setBounds(x, top + (rowH - ch) / 2, cw, ch);
          x += cw + gap;
        }
      }
      return rowH + in.top + in.bottom;
    }
  }

  static JPanel column(int gap) {
    JPanel p = new JPanel(new ColumnLayout(gap));
    p.setOpaque(false);
    return p;
  }

  static JPanel wrap(int hgap, int vgap) {
    JPanel p = new JPanel(new WrapLayout(hgap, vgap));
    p.setOpaque(false);
    return p;
  }

  static JPanel grid(int maxCols, int minCellW, int gap) {
    JPanel p = new JPanel(new GridFlow(maxCols, minCellW, gap, gap));
    p.setOpaque(false);
    return p;
  }

  static JPanel line(int gap) {
    JPanel p = new JPanel(new LineLayout(gap));
    p.setOpaque(false);
    return p;
  }

  /** Builds a line: components; the one at index growIndex (or -1) stretches. */
  static JPanel line(Component[] cs, int growIndex) {
    JPanel p = line(8);
    for (int i = 0; i < cs.length; i++) {
      if (cs[i] == null) continue;
      if (i == growIndex) p.add(cs[i], LineLayout.GROW);
      else p.add(cs[i]);
    }
    return p;
  }

  /** Empty component that grows in a line (spacer). */
  static JComponent filler() {
    JPanel p = new JPanel();
    p.setOpaque(false);
    p.setPreferredSize(new Dimension(0, 0));
    return p;
  }

  // =====================================================================================
  // labels and text
  // =====================================================================================

  /** Antialiased JLabel with a little width slack (AA glyphs can be wider than the Toolkit metrics). */
  static class Lbl extends JLabel {
    Lbl(String text) {
      this(text, ModUiTheme.FONT, ModUiTheme.TEXT);
    }

    Lbl(String text, Font f, Color c) {
      super(text);
      setFont(f);
      setForeground(c);
    }

    protected void paintComponent(Graphics g) {
      ModUiTheme.aaText(g);
      super.paintComponent(g);
    }

    public Dimension getPreferredSize() {
      Dimension d = super.getPreferredSize();
      return new Dimension(d.width + 3, Math.max(d.height, 16));
    }

    void text(String s) {
      if (!eq(s, getText())) setText(s);
    }

    void fg(Color c) {
      if (c != null && !c.equals(getForeground())) setForeground(c);
    }
  }

  static Lbl label(String text) {
    return new Lbl(text);
  }

  static Lbl dim(String text) {
    return new Lbl(text, ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
  }

  static Lbl bold(String text) {
    return new Lbl(text, ModUiTheme.FONT_BOLD, ModUiTheme.TEXT);
  }

  /** Word-wrapping read-only text that reports its height for a width. */
  static class Text extends JComponent implements HeightForWidth {
    private String text;
    private int lastW = -1, lastH = -1;

    Text(String text, Font f, Color c) {
      this.text = text == null ? "" : text;
      setFont(f);
      setForeground(c);
      setOpaque(false);
    }

    void setText(String s) {
      if (s == null) s = "";
      if (s.equals(text)) return;
      text = s;
      lastW = -1;
      revalidate();
      repaint();
    }

    String getText() {
      return text;
    }

    ArrayList lines(int w) {
      ArrayList out = new ArrayList();
      FontMetrics fm = getFontMetrics(getFont());
      int avail = Math.max(20, w - 3);
      String[] paras = text.split("\n", -1);
      for (int p = 0; p < paras.length; p++) {
        String para = paras[p];
        if (para.length() == 0) {
          out.add("");
          continue;
        }
        String[] words = para.split(" ");
        String line = "";
        for (int i = 0; i < words.length; i++) {
          String word = words[i];
          String cand = line.length() == 0 ? word : line + " " + word;
          if (fm.stringWidth(cand) <= avail) {
            line = cand;
            continue;
          }
          if (line.length() > 0) out.add(line);
          // the word starts a new line; hard-break it if it is wider than the line
          String rest = word;
          while (fm.stringWidth(rest) > avail && rest.length() > 1) {
            int n = rest.length();
            while (n > 1 && fm.stringWidth(rest.substring(0, n)) > avail) n--;
            out.add(rest.substring(0, n));
            rest = rest.substring(n);
          }
          line = rest;
        }
        out.add(line);
      }
      return out;
    }

    public int heightForWidth(int w) {
      if (w == lastW && lastH >= 0) return lastH;
      FontMetrics fm = getFontMetrics(getFont());
      int h = text.length() == 0 ? 0 : lines(w).size() * fm.getHeight();
      Insets in = getInsets();
      h += in.top + in.bottom;
      lastW = w;
      lastH = h;
      return h;
    }

    public Dimension getPreferredSize() {
      FontMetrics fm = getFontMetrics(getFont());
      int tw = 0;
      String[] paras = text.split("\n");
      for (int i = 0; i < paras.length; i++) tw = Math.max(tw, fm.stringWidth(paras[i]));
      int w = Math.min(tw + 4, 360);
      int lw = getWidth() > 0 ? getWidth() : w;
      return new Dimension(w, heightForWidth(lw));
    }

    protected void paintComponent(Graphics g) {
      ModUiTheme.aaText(g);
      g.setFont(getFont());
      g.setColor(isEnabled() ? getForeground() : ModUiTheme.TEXT_FAINT);
      FontMetrics fm = g.getFontMetrics();
      Insets in = getInsets();
      ArrayList ls = lines(getWidth() - in.left - in.right);
      int y = in.top + fm.getAscent();
      for (int i = 0; i < ls.size(); i++) {
        g.drawString((String) ls.get(i), in.left, y);
        y += fm.getHeight();
      }
    }
  }

  static Text text(String s) {
    return new Text(s, ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
  }

  // =====================================================================================
  // buttons
  // =====================================================================================

  static final int K_DEFAULT = 0, K_PRIMARY = 1, K_GHOST = 2, K_DANGER = 3, K_WARN = 4;

  /** Rounded flat button with an optional glyph and an "experimental" marker. */
  static class Btn extends JButton {
    int kind;
    int glyph;
    Color tint;
    boolean experimental;
    boolean compact;

    Btn(String text, int kind, int glyph) {
      super(text);
      this.kind = kind;
      this.glyph = glyph;
      setFont(kind == K_PRIMARY ? ModUiTheme.FONT_BOLD : ModUiTheme.FONT);
      setContentAreaFilled(false);
      setBorderPainted(false);
      setFocusPainted(false);
      setFocusable(false);
      setOpaque(false);
      setRolloverEnabled(true);
      setMargin(new Insets(0, 0, 0, 0));
      setForeground(ModUiTheme.TEXT);
    }

    Btn experimental() {
      experimental = true;
      if (getToolTipText() == null) ModUiKit.tip(this, EXPERIMENTAL_TIP);
      return this;
    }

    Btn tip(String t) {
      ModUiKit.tip(this, experimental ? t + " (" + EXPERIMENTAL_TIP + ")" : t);
      return this;
    }

    Btn tint(Color c) {
      tint = c;
      return this;
    }

    Btn compact() {
      compact = true;
      return this;
    }

    public Dimension getPreferredSize() {
      FontMetrics fm = getFontMetrics(getFont());
      String t = getText();
      boolean hasText = t != null && t.length() > 0;
      int w = (compact ? 9 : 13) * 2;
      if (hasText) w += fm.stringWidth(t) + 2;
      if (glyph >= 0) w += 14 + (hasText ? 6 : 0);
      if (!hasText && glyph >= 0) w = compact ? 26 : 30;
      return new Dimension(w, compact ? 26 : 30);
    }

    public Dimension getMinimumSize() {
      return getPreferredSize();
    }

    public Dimension getMaximumSize() {
      return getPreferredSize();
    }

    protected void paintComponent(Graphics g) {
      Graphics2D g2 = ModUiTheme.aa(g);
      int w = getWidth(), h = getHeight();
      boolean en = isEnabled();
      boolean hover = en && getModel().isRollover();
      boolean down = en && getModel().isArmed() && getModel().isPressed();
      Color bg, fg, line = null;
      switch (kind) {
        case K_PRIMARY:
          bg = !en ? ModUiTheme.CARD_HI : (down ? ModUiTheme.ACCENT_LO : (hover ? ModUiTheme.ACCENT_HI : ModUiTheme.ACCENT));
          fg = en ? Color.white : ModUiTheme.TEXT_FAINT;
          break;
        case K_GHOST:
          bg = down ? ModUiTheme.BORDER : (hover ? ModUiTheme.HOVER : null);
          fg = en ? (tint != null ? tint : ModUiTheme.TEXT_DIM) : ModUiTheme.TEXT_FAINT;
          if (hover && tint == null) fg = ModUiTheme.TEXT;
          break;
        case K_DANGER:
          bg = !en ? ModUiTheme.CARD_HI : ModUiTheme.alpha(ModUiTheme.RED, down ? 90 : (hover ? 70 : 38));
          fg = en ? ModUiTheme.mix(ModUiTheme.RED, Color.white, 0.25f) : ModUiTheme.TEXT_FAINT;
          line = en ? ModUiTheme.alpha(ModUiTheme.RED, 110) : null;
          break;
        case K_WARN:
          bg = !en ? ModUiTheme.CARD_HI : ModUiTheme.alpha(ModUiTheme.AMBER, down ? 80 : (hover ? 60 : 30));
          fg = en ? ModUiTheme.mix(ModUiTheme.AMBER, Color.white, 0.3f) : ModUiTheme.TEXT_FAINT;
          line = en ? ModUiTheme.alpha(ModUiTheme.AMBER, 100) : null;
          break;
        default:
          bg = !en ? ModUiTheme.CARD : (down ? ModUiTheme.BORDER : (hover ? ModUiTheme.HOVER : ModUiTheme.CARD_HI));
          fg = en ? ModUiTheme.TEXT : ModUiTheme.TEXT_FAINT;
          line = en ? (hover ? ModUiTheme.BORDER_HI : ModUiTheme.BORDER) : ModUiTheme.BORDER;
      }
      int arc = 9;
      if (bg != null) {
        g2.setColor(bg);
        g2.fillRoundRect(0, 0, w - 1, h - 1, arc, arc);
      }
      if (line != null) {
        g2.setColor(line);
        g2.drawRoundRect(0, 0, w - 1, h - 1, arc, arc);
      }
      g2.setFont(getFont());
      FontMetrics fm = g2.getFontMetrics();
      String t = getText();
      boolean hasText = t != null && t.length() > 0;
      int contentW = (hasText ? fm.stringWidth(t) : 0) + (glyph >= 0 ? 14 + (hasText ? 6 : 0) : 0);
      int x = (w - contentW) / 2;
      if (glyph >= 0) {
        Color gc = en ? (tint != null && kind == K_DEFAULT ? tint : fg) : ModUiTheme.TEXT_FAINT;
        ModUiTheme.paintGlyph(g2, glyph, x, (h - 14) / 2, 14, gc);
        x += 14 + (hasText ? 6 : 0);
      }
      if (hasText) {
        g2.setColor(fg);
        if (contentW > w - 8) t = ModUiTheme.ellipsize(t, fm, w - 8 - (glyph >= 0 ? 20 : 0));
        g2.drawString(t, x, (h - fm.getHeight()) / 2 + fm.getAscent());
      }
      if (experimental) {
        g2.setColor(en ? ModUiTheme.AMBER : ModUiTheme.TEXT_FAINT);
        g2.fillOval(w - 8, 3, 5, 5);
      }
    }
  }

  static Btn btn(String text, int glyph, Act a) {
    Btn b = new Btn(text, K_DEFAULT, glyph);
    if (a != null) b.addActionListener(a);
    return b;
  }

  static Btn btn(String text, int kind, int glyph, Act a) {
    Btn b = new Btn(text, kind, glyph);
    if (a != null) b.addActionListener(a);
    return b;
  }

  static Btn iconBtn(int glyph, String tooltip, Act a) {
    Btn b = new Btn("", K_GHOST, glyph);
    b.compact();
    if (tooltip != null) tip(b, tooltip);
    if (a != null) b.addActionListener(a);
    return b;
  }

  /** Pill toggle used for chips and segmented controls. */
  static class Chip extends JToggleButton {
    Color color = ModUiTheme.ACCENT;
    boolean live;
    boolean small;

    Chip(String text) {
      super(text);
      setFont(ModUiTheme.FONT);
      setContentAreaFilled(false);
      setBorderPainted(false);
      setFocusPainted(false);
      setFocusable(false);
      setOpaque(false);
      setRolloverEnabled(true);
    }

    void setLive(boolean b) {
      if (live != b) {
        live = b;
        repaint();
      }
    }

    public Dimension getPreferredSize() {
      FontMetrics fm = getFontMetrics(getFont());
      int w = fm.stringWidth(getText()) + (small ? 18 : 24) + 10;
      return new Dimension(w, small ? 24 : 28);
    }

    public Dimension getMinimumSize() {
      return getPreferredSize();
    }

    public Dimension getMaximumSize() {
      return getPreferredSize();
    }

    protected void paintComponent(Graphics g) {
      Graphics2D g2 = ModUiTheme.aa(g);
      int w = getWidth(), h = getHeight();
      boolean en = isEnabled();
      boolean sel = isSelected();
      boolean hover = en && getModel().isRollover();
      Color bg = sel ? ModUiTheme.alpha(color, en ? 70 : 30) : (hover ? ModUiTheme.HOVER : ModUiTheme.CARD_HI);
      g2.setColor(bg);
      g2.fillRoundRect(0, 0, w - 1, h - 1, h, h);
      Color line = sel ? (en ? color : ModUiTheme.BORDER_HI) : (live ? ModUiTheme.alpha(color, 160) : ModUiTheme.BORDER);
      g2.setColor(line);
      g2.drawRoundRect(0, 0, w - 1, h - 1, h, h);
      g2.setFont(getFont());
      FontMetrics fm = g2.getFontMetrics();
      String t = getText();
      int dot = 10;
      int tw = fm.stringWidth(t);
      int x = (w - tw - dot) / 2 + dot;
      // live-value dot
      g2.setColor(live ? color : (sel ? ModUiTheme.alpha(color, 90) : ModUiTheme.BORDER_HI));
      int ds = live ? 6 : 4;
      g2.fillOval(x - dot + (6 - ds) / 2 - 1, (h - ds) / 2, ds, ds);
      g2.setColor(!en ? ModUiTheme.TEXT_FAINT : (sel ? Color.white : (hover || live ? ModUiTheme.TEXT : ModUiTheme.TEXT_DIM)));
      g2.drawString(t, x, (h - fm.getHeight()) / 2 + fm.getAscent());
    }
  }

  /** Callback for segmented controls. */
  interface Pick {
    void picked(int value) throws Throwable;
  }

  /**
   * A row of chips with values. sticky = editor selection (stays selected); non-sticky = action chips that only
   * show the game's live value with a dot (setLive) and fire on click.
   */
  static class Seg extends JPanel {
    final Chip[] chips;
    final int[] values;
    final boolean sticky;
    int selected = Integer.MIN_VALUE;
    Pick pick;

    Seg(String[] labels, int[] values, boolean sticky, Color[] colors, Pick pick) {
      super(new WrapLayout(6, 6));
      setOpaque(false);
      this.values = values;
      this.sticky = sticky;
      this.pick = pick;
      chips = new Chip[labels.length];
      for (int i = 0; i < labels.length; i++) {
        final int idx = i;
        Chip c = new Chip(labels[i]);
        if (colors != null && i < colors.length && colors[i] != null) c.color = colors[i];
        c.addActionListener(new Act() {
          void run() throws Throwable {
            onClick(idx);
          }
        });
        chips[i] = c;
        add(c);
      }
      sync();
    }

    private void onClick(int idx) throws Throwable {
      if (sticky) selected = values[idx];
      sync();
      if (pick != null) pick.picked(values[idx]);
    }

    void setSelectedValue(int v) {
      selected = v;
      sync();
    }

    void setLive(int v) {
      for (int i = 0; i < chips.length; i++) chips[i].setLive(values[i] == v);
    }

    private void sync() {
      for (int i = 0; i < chips.length; i++) {
        boolean s = sticky && values[i] == selected;
        if (chips[i].isSelected() != s) chips[i].setSelected(s);
      }
    }

    public void setEnabled(boolean b) {
      super.setEnabled(b);
      for (int i = 0; i < chips.length; i++) chips[i].setEnabled(b);
    }

    void small() {
      for (int i = 0; i < chips.length; i++) {
        chips[i].small = true;
        chips[i].setFont(ModUiTheme.FONT_SMALL);
      }
    }
  }

  static int[] range(int from, int n) {
    int[] r = new int[n];
    for (int i = 0; i < n; i++) r[i] = from + i;
    return r;
  }

  /** On/off switch with a label. */
  static class Switch extends JToggleButton {
    Switch(String text, boolean on) {
      super(text, on);
      setFont(ModUiTheme.FONT);
      setContentAreaFilled(false);
      setBorderPainted(false);
      setFocusPainted(false);
      setFocusable(false);
      setOpaque(false);
      setRolloverEnabled(true);
    }

    public Dimension getPreferredSize() {
      FontMetrics fm = getFontMetrics(getFont());
      String t = getText();
      return new Dimension(34 + (t == null || t.length() == 0 ? 0 : 8 + fm.stringWidth(t) + 3), 24);
    }

    public Dimension getMaximumSize() {
      return getPreferredSize();
    }

    protected void paintComponent(Graphics g) {
      Graphics2D g2 = ModUiTheme.aa(g);
      int h = getHeight();
      boolean en = isEnabled();
      boolean on = isSelected();
      int ty = (h - 18) / 2;
      g2.setColor(on ? (en ? ModUiTheme.ACCENT : ModUiTheme.BORDER_HI) : (getModel().isRollover() && en ? ModUiTheme.BORDER_HI : ModUiTheme.BORDER));
      g2.fillRoundRect(0, ty, 34, 18, 18, 18);
      g2.setColor(en ? Color.white : ModUiTheme.TEXT_FAINT);
      g2.fillOval(on ? 18 : 2, ty + 2, 14, 14);
      String t = getText();
      if (t != null && t.length() > 0) {
        g2.setFont(getFont());
        FontMetrics fm = g2.getFontMetrics();
        g2.setColor(en ? ModUiTheme.TEXT : ModUiTheme.TEXT_FAINT);
        g2.drawString(t, 42, (h - fm.getHeight()) / 2 + fm.getAscent());
      }
    }
  }

  // =====================================================================================
  // badges and stats
  // =====================================================================================

  /** Small rounded pill with uppercase text. */
  static class Badge extends JComponent {
    String text;
    Color color;
    int glyph = -1;

    Badge(String text, Color color) {
      this.text = text;
      this.color = color;
      setFont(ModUiTheme.FONT_TINY);
    }

    void set(String t, Color c) {
      if (eq(t, text) && c.equals(color)) return;
      boolean resize = !eq(t, text);
      text = t;
      color = c;
      if (resize) revalidate();
      repaint();
    }

    public Dimension getPreferredSize() {
      FontMetrics fm = getFontMetrics(getFont());
      return new Dimension(fm.stringWidth(text) + 14 + (glyph >= 0 ? 12 : 0), 18);
    }

    public Dimension getMaximumSize() {
      return getPreferredSize();
    }

    protected void paintComponent(Graphics g) {
      Graphics2D g2 = ModUiTheme.aa(g);
      int w = getWidth(), h = getHeight();
      int bh = 16, y = (h - bh) / 2;
      g2.setColor(ModUiTheme.alpha(color, 42));
      g2.fillRoundRect(0, y, w - 1, bh, bh, bh);
      g2.setColor(ModUiTheme.alpha(color, 120));
      g2.drawRoundRect(0, y, w - 1, bh, bh, bh);
      int x = 7;
      if (glyph >= 0) {
        ModUiTheme.paintGlyph(g2, glyph, 5, y + 3, 10, color);
        x += 12;
      }
      g2.setFont(getFont());
      FontMetrics fm = g2.getFontMetrics();
      g2.setColor(ModUiTheme.mix(color, Color.white, 0.25f));
      g2.drawString(text, x, y + (bh - fm.getHeight()) / 2 + fm.getAscent());
    }
  }

  static Badge badge(String text, Color c) {
    return new Badge(text, c);
  }

  static Badge experimental() {
    Badge b = new Badge("EXPERIMENTAL", ModUiTheme.AMBER);
    b.glyph = ModUiTheme.G_FLASK;
    tip(b, EXPERIMENTAL_TIP);
    return b;
  }

  static Badge risk(int risk) {
    Badge b = new Badge(ModGame.riskName(risk).toUpperCase(), ModUiTheme.riskColor(risk));
    tip(b, risk == ModGame.RISK_RISKY ? "Risky: can stall the story or freeze a character. Save your stageplay first."
        : (risk == ModGame.RISK_MODERATE ? "Moderate: works, but can confuse the current beat." : "Safe: pure data the game tolerates."));
    return b;
  }

  // =====================================================================================
  // inputs
  // =====================================================================================

  /** Dark text field with rounded border and a placeholder. */
  static class Field extends JTextField {
    String hint;

    Field(int cols, String hint) {
      super(cols);
      this.hint = hint;
      setFont(ModUiTheme.FONT);
      setBackground(ModUiTheme.INPUT);
      setForeground(ModUiTheme.TEXT);
      setCaretColor(ModUiTheme.TEXT);
      setSelectionColor(ModUiTheme.ACCENT_LO);
      setSelectedTextColor(Color.white);
      setDisabledTextColor(ModUiTheme.TEXT_FAINT);
      setBorder(ModUiTheme.fieldBorder());
      setOpaque(false);
      addFocusListener(new FocusAdapter() {
        public void focusGained(FocusEvent e) {
          repaint();
        }

        public void focusLost(FocusEvent e) {
          repaint();
        }
      });
    }

    public Dimension getPreferredSize() {
      Dimension d = super.getPreferredSize();
      return new Dimension(d.width, 30);
    }

    protected void paintComponent(Graphics g) {
      Graphics2D g2 = ModUiTheme.aa(g);
      g2.setColor(isEnabled() ? ModUiTheme.INPUT : ModUiTheme.CARD);
      g2.fillRoundRect(0, 0, getWidth() - 1, getHeight() - 1, 8, 8);
      super.paintComponent(g);
      if (hint != null && getText().length() == 0 && !hasFocus()) {
        Insets in = getInsets();
        FontMetrics fm = g2.getFontMetrics(getFont());
        g2.setColor(ModUiTheme.TEXT_FAINT);
        g2.setFont(getFont());
        g2.drawString(hint, in.left + 1, (getHeight() - fm.getHeight()) / 2 + fm.getAscent());
      }
    }

    float floatValue(float def) {
      try {
        return Float.parseFloat(getText().trim());
      } catch (Throwable t) {
        return def;
      }
    }

    int intValue(int def) {
      try {
        return Integer.parseInt(getText().trim());
      } catch (Throwable t) {
        return def;
      }
    }
  }

  static Field field(int cols, String hint) {
    return new Field(cols, hint);
  }

  /** Read-only, wrapped, monospace or plain text area. */
  static JTextArea area(boolean mono) {
    JTextArea a = new JTextArea() {
      protected void paintComponent(Graphics g) {
        ModUiTheme.aaText(g);
        super.paintComponent(g);
      }
    };
    a.setFont(mono ? ModUiTheme.FONT_MONO : ModUiTheme.FONT);
    a.setBackground(ModUiTheme.INPUT);
    a.setForeground(ModUiTheme.TEXT);
    a.setCaretColor(ModUiTheme.TEXT);
    a.setSelectionColor(ModUiTheme.ACCENT_LO);
    a.setSelectedTextColor(Color.white);
    a.setEditable(false);
    a.setLineWrap(true);
    a.setWrapStyleWord(true);
    a.setBorder(ModUiTheme.empty(8, 10, 8, 10));
    return a;
  }

  // ---------------------------------------------------------------- combo box

  static final class ComboCell extends Lbl implements ListCellRenderer {
    ComboCell() {
      super("");
      setOpaque(true);
      setBorder(ModUiTheme.empty(3, 8, 3, 8));
    }

    public Component getListCellRendererComponent(JList list, Object value, int index, boolean sel, boolean focus) {
      setText(value == null ? (index < 0 ? "choose..." : "") : value.toString());
      setBackground(sel ? ModUiTheme.ACCENT_LO : ModUiTheme.CARD_HI);
      setForeground(sel ? Color.white : (value == null ? ModUiTheme.TEXT_FAINT : ModUiTheme.TEXT));
      return this;
    }
  }

  static final class FlatComboUI extends BasicComboBoxUI {
    protected JButton createArrowButton() {
      JButton b = new JButton() {
        protected void paintComponent(Graphics g) {
          Graphics2D g2 = ModUiTheme.aa(g);
          ModUiTheme.paintGlyph(g2, ModUiTheme.G_CHEV_D, (getWidth() - 12) / 2, (getHeight() - 12) / 2, 12,
              comboBox.isEnabled() ? ModUiTheme.TEXT_DIM : ModUiTheme.TEXT_FAINT);
        }
      };
      b.setContentAreaFilled(false);
      b.setBorderPainted(false);
      b.setFocusable(false);
      b.setOpaque(false);
      b.setPreferredSize(new Dimension(22, 22));
      return b;
    }

    protected ComboPopup createPopup() {
      BasicComboPopup p = new BasicComboPopup(comboBox) {
        protected JScrollPane createScroller() {
          JScrollPane sp = super.createScroller();
          sp.getVerticalScrollBar().setUI(new ModUiTheme.ScrollUI());
          sp.setBorder(BorderFactory.createEmptyBorder());
          return sp;
        }
      };
      p.setBorder(BorderFactory.createLineBorder(ModUiTheme.BORDER_HI));
      return p;
    }

    public void paint(Graphics g, JComponent c) {
      Graphics2D g2 = ModUiTheme.aa(g);
      boolean en = comboBox.isEnabled();
      g2.setColor(en ? ModUiTheme.INPUT : ModUiTheme.CARD);
      g2.fillRoundRect(0, 0, c.getWidth() - 1, c.getHeight() - 1, 8, 8);
      g2.setColor(comboBox.hasFocus() || isPopupVisible(comboBox) ? ModUiTheme.ACCENT : ModUiTheme.BORDER_HI);
      g2.drawRoundRect(0, 0, c.getWidth() - 1, c.getHeight() - 1, 8, 8);
      if (!comboBox.isEditable()) paintCurrentValue(g, rectangleForCurrentValue(), false);
    }

    public void paintCurrentValue(Graphics g, Rectangle r, boolean focus) {
      ListCellRenderer rend = comboBox.getRenderer();
      Component comp = rend.getListCellRendererComponent(listBox, comboBox.getSelectedItem(), -1, false, false);
      comp.setFont(comboBox.getFont());
      if (comboBox.getSelectedItem() == null || !comboBox.isEnabled()) comp.setForeground(ModUiTheme.TEXT_FAINT);
      else comp.setForeground(ModUiTheme.TEXT);
      comp.setBackground(ModUiTheme.INPUT);
      if (comp instanceof JComponent) ((JComponent) comp).setOpaque(false);
      currentValuePane.paintComponent(g, comp, comboBox, r.x, r.y, r.width, r.height, false);
      if (comp instanceof JComponent) ((JComponent) comp).setOpaque(true);
    }

    public void paintCurrentValueBackground(Graphics g, Rectangle r, boolean focus) {}
  }

  static JComboBox combo(Object[] items) {
    JComboBox c = new JComboBox(items) {
      public Dimension getPreferredSize() {
        Dimension d = super.getPreferredSize();
        return new Dimension(Math.min(d.width + 6, 320), 30);
      }
    };
    c.setUI(new FlatComboUI());
    c.setRenderer(new ComboCell());
    c.setFont(ModUiTheme.FONT);
    c.setForeground(ModUiTheme.TEXT);
    c.setBackground(ModUiTheme.INPUT);
    c.setBorder(ModUiTheme.empty(2, 4, 2, 2));
    c.setOpaque(false);
    c.setMaximumRowCount(16);
    c.setFocusable(false);
    return c;
  }

  /** Editable combo (e.g. class names). */
  static JComboBox editableCombo(Object[] items) {
    JComboBox c = combo(items);
    c.setEditable(true);
    c.setFocusable(true);
    Component ed = c.getEditor().getEditorComponent();
    if (ed instanceof JTextField) {
      JTextField tf = (JTextField) ed;
      tf.setBackground(ModUiTheme.INPUT);
      tf.setForeground(ModUiTheme.TEXT);
      tf.setCaretColor(ModUiTheme.TEXT);
      tf.setBorder(ModUiTheme.empty(2, 6, 2, 2));
      tf.setOpaque(false);
      tf.setFont(ModUiTheme.FONT);
    }
    return c;
  }

  // =====================================================================================
  // containers
  // =====================================================================================

  /** Rounded card with an optional header (glyph, title, badges, right-side actions). */
  static class Card extends JPanel {
    final JPanel header;
    final Lbl title;
    private final JPanel badges;
    private final JPanel actions;

    Card(String titleText, int glyph) {
      super(new ColumnLayout(10));
      setOpaque(false);
      setBorder(ModUiTheme.empty(12, 14, 14, 14));
      if (titleText != null) {
        header = line(8);
        title = new Lbl(titleText, ModUiTheme.FONT_H2, ModUiTheme.TEXT);
        if (glyph >= 0) {
          title.setIcon(ModUiTheme.icon(glyph, 15, ModUiTheme.ACCENT_HI));
          title.setIconTextGap(8);
        }
        badges = wrap(4, 4);
        actions = wrap(4, 4);
        header.add(title);
        header.add(badges);
        header.add(filler(), LineLayout.GROW);
        header.add(actions);
        add(header);
      } else {
        header = null;
        title = null;
        badges = null;
        actions = null;
      }
    }

    Card badge(JComponent b) {
      if (badges != null) badges.add(b);
      return this;
    }

    Card action(JComponent a) {
      if (actions != null) actions.add(a);
      return this;
    }

    Card note(String s) {
      add(text(s));
      return this;
    }

    protected void paintComponent(Graphics g) {
      Graphics2D g2 = ModUiTheme.aa(g);
      g2.setColor(ModUiTheme.CARD);
      g2.fillRoundRect(0, 0, getWidth() - 1, getHeight() - 1, 14, 14);
      g2.setColor(ModUiTheme.BORDER);
      g2.drawRoundRect(0, 0, getWidth() - 1, getHeight() - 1, 14, 14);
    }
  }

  /** Thin horizontal separator. */
  static JComponent separator() {
    JComponent c = new JComponent() {
      protected void paintComponent(Graphics g) {
        g.setColor(ModUiTheme.BORDER);
        g.drawLine(0, getHeight() / 2, getWidth(), getHeight() / 2);
      }
    };
    c.setPreferredSize(new Dimension(10, 5));
    return c;
  }

  /** Small section caption inside a card. */
  static Lbl caption(String s) {
    return new Lbl(s.toUpperCase(), ModUiTheme.FONT_TINY, ModUiTheme.TEXT_FAINT);
  }

  /** Page body that tracks the viewport width and reports its wrapped height. */
  static class Body extends JPanel implements Scrollable {
    Body() {
      super(new ColumnLayout(12));
      setBackground(ModUiTheme.BG);
      setOpaque(true);
      setBorder(ModUiTheme.empty(14, 16, 20, 16));
    }

    public Dimension getPreferredSize() {
      Container p = getParent();
      int w = p instanceof JViewport ? p.getWidth() : getWidth();
      if (w <= 0) w = 420;
      return new Dimension(w, hfw(this, w));
    }

    public Dimension getPreferredScrollableViewportSize() {
      return getPreferredSize();
    }

    public int getScrollableUnitIncrement(Rectangle r, int o, int d) {
      return 24;
    }

    public int getScrollableBlockIncrement(Rectangle r, int o, int d) {
      return Math.max(40, r.height - 40);
    }

    public boolean getScrollableTracksViewportWidth() {
      return true;
    }

    public boolean getScrollableTracksViewportHeight() {
      Container p = getParent();
      return p instanceof JViewport && p.getHeight() > getPreferredSize().height;
    }
  }

  static JScrollPane scroll(Component c, Color bg) {
    JScrollPane sp = new JScrollPane(c);
    sp.setBorder(BorderFactory.createEmptyBorder());
    sp.getViewport().setBackground(bg);
    sp.setBackground(bg);
    sp.getVerticalScrollBar().setUI(new ModUiTheme.ScrollUI());
    sp.getHorizontalScrollBar().setUI(new ModUiTheme.ScrollUI());
    sp.getVerticalScrollBar().setUnitIncrement(20);
    sp.getHorizontalScrollBar().setUnitIncrement(20);
    JPanel corner = new JPanel();
    corner.setBackground(bg);
    sp.setCorner(JScrollPane.UPPER_RIGHT_CORNER, corner);
    sp.setOpaque(true);
    return sp;
  }

  /** Scroll pane with a fixed preferred height (used for tables/lists inside cards). */
  static JScrollPane scroll(Component c, Color bg, final int height) {
    JScrollPane sp = scroll(c, bg);
    sp.setPreferredSize(new Dimension(100, height));
    return sp;
  }

  /** Rounded frame around a table/list scroll pane. */
  static JComponent framed(final JComponent inner) {
    JPanel p = new JPanel(new java.awt.BorderLayout()) {
      protected void paintComponent(Graphics g) {
        Graphics2D g2 = ModUiTheme.aa(g);
        g2.setColor(ModUiTheme.INPUT);
        g2.fillRoundRect(0, 0, getWidth() - 1, getHeight() - 1, 10, 10);
      }

      protected void paintBorder(Graphics g) {
        Graphics2D g2 = ModUiTheme.aa(g);
        g2.setColor(ModUiTheme.BORDER);
        g2.drawRoundRect(0, 0, getWidth() - 1, getHeight() - 1, 10, 10);
      }

      public Dimension getPreferredSize() {
        Dimension d = inner.getPreferredSize();
        return new Dimension(d.width + 4, d.height + 4);
      }
    };
    p.setOpaque(false);
    p.setBorder(ModUiTheme.empty(2, 2, 2, 2));
    p.add(inner, java.awt.BorderLayout.CENTER);
    return p;
  }

  // =====================================================================================
  // tables
  // =====================================================================================

  /** Cell value with colour/weight (or a group header row). */
  static final class Styled {
    final String text;
    final Color color;
    final boolean bold;
    final boolean header;

    Styled(String text, Color color, boolean bold) {
      this(text, color, bold, false);
    }

    Styled(String text, Color color, boolean bold, boolean header) {
      this.text = text;
      this.color = color;
      this.bold = bold;
      this.header = header;
    }

    public String toString() {
      return text;
    }
  }

  static final class Cell extends Lbl implements TableCellRenderer {
    Cell() {
      super("");
      setOpaque(true);
      setBorder(ModUiTheme.empty(0, 8, 0, 8));
    }

    public Component getTableCellRendererComponent(JTable t, Object v, boolean sel, boolean focus, int row, int col) {
      Styled s = v instanceof Styled ? (Styled) v : null;
      setText(v == null ? "" : v.toString());
      boolean header = s != null && s.header;
      if (header) {
        setBackground(ModUiTheme.CARD_HI);
        setForeground(ModUiTheme.ACCENT_HI);
        setFont(ModUiTheme.FONT_SMALL_BOLD);
        return this;
      }
      Color base = row % 2 == 0 ? ModUiTheme.INPUT : new Color(24, 26, 34);
      setBackground(sel ? ModUiTheme.alpha(ModUiTheme.ACCENT, 70) : base);
      setForeground(s != null && s.color != null ? s.color : (sel ? Color.white : ModUiTheme.TEXT));
      setFont(s != null && s.bold ? ModUiTheme.FONT_BOLD : ModUiTheme.FONT);
      return this;
    }
  }

  static final class HeaderCell extends Lbl implements TableCellRenderer {
    HeaderCell() {
      super("", ModUiTheme.FONT_SMALL_BOLD, ModUiTheme.TEXT_DIM);
      setOpaque(true);
      setBackground(ModUiTheme.CARD_HI);
      setBorder(BorderFactory.createCompoundBorder(BorderFactory.createMatteBorder(0, 0, 1, 0, ModUiTheme.BORDER),
          ModUiTheme.empty(5, 8, 5, 8)));
    }

    public Component getTableCellRendererComponent(JTable t, Object v, boolean sel, boolean focus, int row, int col) {
      setText(v == null ? "" : v.toString().toUpperCase());
      return this;
    }
  }

  static class Table extends JTable {
    Table(TableModel m) {
      super(m);
      setFont(ModUiTheme.FONT);
      setRowHeight(24);
      setShowGrid(false);
      setIntercellSpacing(new Dimension(0, 0));
      setBackground(ModUiTheme.INPUT);
      setForeground(ModUiTheme.TEXT);
      setSelectionBackground(ModUiTheme.ACCENT_LO);
      setSelectionForeground(Color.white);
      setDefaultRenderer(new Object().getClass(), new Cell());
      getTableHeader().setDefaultRenderer(new HeaderCell());
      getTableHeader().setReorderingAllowed(false);
      getTableHeader().setBackground(ModUiTheme.CARD_HI);
      setAutoResizeMode(JTable.AUTO_RESIZE_SUBSEQUENT_COLUMNS);
      setFocusable(true);
      // Java's tables keep Esc for themselves ("cancel editing"), also when nothing is edited; here it closes the menu
      getInputMap(WHEN_ANCESTOR_OF_FOCUSED_COMPONENT).put(javax.swing.KeyStroke.getKeyStroke(java.awt.event.KeyEvent.VK_ESCAPE, 0), "none");
    }

    protected void paintComponent(Graphics g) {
      ModUiTheme.aaText(g);
      super.paintComponent(g);
    }

    void widths(int[] w) {
      for (int i = 0; i < w.length && i < getColumnCount(); i++) {
        getColumnModel().getColumn(i).setPreferredWidth(w[i]);
        if (w[i] <= 60) getColumnModel().getColumn(i).setMaxWidth(w[i] * 2);
      }
    }
  }

  // =====================================================================================
  // live-value stepper
  // =====================================================================================

  interface IntSink {
    String set(int value) throws Throwable;
  }

  /**
   * Shows a live integer from the game with - / + buttons that write live +/- 1 immediately (no editor state
   * that a poll could overwrite). A pending value is shown until the snapshot catches up.
   */
  static class LiveStepper extends JPanel {
    final Lbl value;
    final Btn minus, plus;
    final int min, max;
    final IntSink sink;
    int live = Integer.MIN_VALUE;
    int pending = Integer.MIN_VALUE;
    long pendingUntil;

    LiveStepper(int min, int max, IntSink sink) {
      super(new LineLayout(4));
      setOpaque(false);
      this.min = min;
      this.max = max;
      this.sink = sink;
      minus = iconBtn(ModUiTheme.G_MINUS, "Decrease by 1", new Act() {
        void run() throws Throwable {
          step(-1);
        }
      });
      plus = iconBtn(ModUiTheme.G_PLUS, "Increase by 1", new Act() {
        void run() throws Throwable {
          step(1);
        }
      });
      minus.kind = K_DEFAULT;
      plus.kind = K_DEFAULT;
      value = new Lbl("-", ModUiTheme.FONT_BOLD, ModUiTheme.TEXT);
      value.setHorizontalAlignment(SwingConstants.CENTER);
      value.setPreferredSize(new Dimension(40, 24));
      add(minus);
      add(value);
      add(plus);
    }

    private void step(int d) throws Throwable {
      int base = pending != Integer.MIN_VALUE ? pending : live;
      if (base == Integer.MIN_VALUE) return;
      int v = base + d;
      if (v < min || v > max) return;
      pending = v;
      pendingUntil = System.currentTimeMillis() + 3000;
      value.text(String.valueOf(v));
      value.fg(ModUiTheme.AMBER);
      ModUi.result(sink.set(v));
    }

    void update(int v, boolean known) {
      live = known ? v : Integer.MIN_VALUE;
      if (pending != Integer.MIN_VALUE && (pending == live || System.currentTimeMillis() > pendingUntil)) pending = Integer.MIN_VALUE;
      if (pending != Integer.MIN_VALUE) return;
      value.text(known ? String.valueOf(v) : "-");
      value.fg(ModUiTheme.TEXT);
    }

    public void setEnabled(boolean b) {
      super.setEnabled(b);
      minus.setEnabled(b);
      plus.setEnabled(b);
    }
  }

  // =====================================================================================
  // key/value summary
  // =====================================================================================

  /** Two-column key/value list with updatable values. */
  static class KV extends JPanel {
    private final ArrayList values = new ArrayList();
    private final int keyW;

    KV(int keyW) {
      super(new ColumnLayout(5));
      setOpaque(false);
      this.keyW = keyW;
    }

    /** Adds a row; returns its index. */
    int row(String key) {
      Lbl k = new Lbl(key, ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
      k.setPreferredSize(new Dimension(keyW, 18));
      Lbl v = new Lbl("-", ModUiTheme.FONT, ModUiTheme.TEXT);
      JPanel l = line(8);
      l.add(k);
      l.add(v, LineLayout.GROW);
      add(l);
      values.add(v);
      return values.size() - 1;
    }

    void set(int i, String text, Color c) {
      Lbl v = (Lbl) values.get(i);
      v.text(text);
      v.fg(c == null ? ModUiTheme.TEXT : c);
    }

    Lbl value(int i) {
      return (Lbl) values.get(i);
    }
  }

  /** Adds child components to a container (convenience). */
  static JPanel add(JPanel p, Component[] cs) {
    for (int i = 0; i < cs.length; i++) if (cs[i] != null) p.add(cs[i]);
    return p;
  }

  /** Enables/disables a list of components. */
  static void enable(ArrayList cs, boolean b) {
    for (int i = 0; i < cs.size(); i++) {
      Component c = (Component) cs.get(i);
      if (c.isEnabled() != b) c.setEnabled(b);
    }
  }

  static void enableAll(AbstractButton[] bs, boolean b) {
    for (int i = 0; i < bs.length; i++) if (bs[i] != null) bs[i].setEnabled(b);
  }

  // =====================================================================================
  // table model / helpers
  // =====================================================================================

  /** Simple read-only table model backed by a list of Object[] rows. */
  static class RowsModel extends javax.swing.table.AbstractTableModel {
    final String[] cols;
    ArrayList rows = new ArrayList();

    RowsModel(String[] cols) {
      this.cols = cols;
    }

    public int getRowCount() {
      return rows.size();
    }

    public int getColumnCount() {
      return cols.length;
    }

    public String getColumnName(int c) {
      return cols[c];
    }

    public Object getValueAt(int r, int c) {
      Object[] row = (Object[]) rows.get(r);
      return c < row.length ? row[c] : null;
    }

    Object[] row(int r) {
      return r >= 0 && r < rows.size() ? (Object[]) rows.get(r) : null;
    }

    /** Replaces the rows only if they differ (keeps the selection when nothing changed). */
    boolean setRows(ArrayList newRows) {
      if (same(newRows)) return false;
      rows = newRows;
      fireTableDataChanged();
      return true;
    }

    private boolean same(ArrayList n) {
      if (n.size() != rows.size()) return false;
      for (int i = 0; i < n.size(); i++) {
        Object[] a = (Object[]) n.get(i), b = (Object[]) rows.get(i);
        if (a.length != b.length) return false;
        for (int j = 0; j < a.length; j++) {
          String x = a[j] == null ? null : a[j].toString(), y = b[j] == null ? null : b[j].toString();
          if (!eq(x, y)) return false;
          Color cx = a[j] instanceof Styled ? ((Styled) a[j]).color : null;
          Color cy = b[j] instanceof Styled ? ((Styled) b[j]).color : null;
          if (cx == null ? cy != null : !cx.equals(cy)) return false;
        }
      }
      return true;
    }
  }

  /** Selects the first row whose column col has the given text (no-op if not found). */
  static void selectWhere(JTable t, int col, String text) {
    if (text == null) return;
    for (int r = 0; r < t.getRowCount(); r++) {
      Object v = t.getValueAt(r, col);
      if (v != null && text.equals(v.toString())) {
        t.getSelectionModel().setSelectionInterval(r, r);
        t.scrollRectToVisible(t.getCellRect(r, 0, true));
        return;
      }
    }
  }

  static Styled styled(String text, Color c) {
    return new Styled(text, c, false);
  }

  static Styled header(String text) {
    return new Styled(text, null, true, true);
  }

  /** A labelled control: small caption above a component. */
  static JPanel labelled(String caption, Component c) {
    JPanel p = column(4);
    p.add(caption(caption));
    p.add(c);
    return p;
  }

  /** Horizontal row: caption label of fixed width then the component (growing). */
  static JPanel row(String label, int labelW, Component c) {
    JPanel p = line(10);
    Lbl l = new Lbl(label, ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
    l.setPreferredSize(new Dimension(labelW, 20));
    p.add(l);
    p.add(c, LineLayout.GROW);
    return p;
  }

  /** Field with a fixed preferred width. */
  static Field field(int width, String hint, String text) {
    final int w = width;
    Field f = new Field(4, hint) {
      public Dimension getPreferredSize() {
        return new Dimension(w, 30);
      }
    };
    if (text != null) f.setText(text);
    return f;
  }

  /** 0..100 in steps of 5, by mouse or arrow keys. pick hears every change. */
  static class Slider extends JComponent {
    int value;
    final Pick pick;

    Slider(int value, Pick p) {
      this.value = value;
      this.pick = p;
      setFocusable(true);
      setCursor(java.awt.Cursor.getPredefinedCursor(java.awt.Cursor.HAND_CURSOR));
      java.awt.event.MouseAdapter down = new java.awt.event.MouseAdapter() {
        public void mousePressed(java.awt.event.MouseEvent e) {
          requestFocus();
          at(e.getX());
        }
      };
      addMouseListener(down);
      addMouseMotionListener(new java.awt.event.MouseMotionAdapter() {
        public void mouseDragged(java.awt.event.MouseEvent e) {
          at(e.getX());
        }
      });
      addKeyListener(new java.awt.event.KeyAdapter() {
        public void keyPressed(java.awt.event.KeyEvent e) {
          int k = e.getKeyCode();
          if (k == java.awt.event.KeyEvent.VK_LEFT || k == java.awt.event.KeyEvent.VK_DOWN) set(Slider.this.value - 5, true);
          else if (k == java.awt.event.KeyEvent.VK_RIGHT || k == java.awt.event.KeyEvent.VK_UP) set(Slider.this.value + 5, true);
        }
      });
      addFocusListener(new FocusAdapter() {
        public void focusGained(FocusEvent e) {
          repaint();
        }

        public void focusLost(FocusEvent e) {
          repaint();
        }
      });
    }

    private void at(int x) {
      set(Math.round((x - 8) * 20f / Math.max(1, getWidth() - 17)) * 5, true);
    }

    void set(int v, boolean tell) {
      v = Math.max(0, Math.min(100, v));
      if (v == value) return;
      value = v;
      repaint();
      if (!tell || pick == null) return;
      try {
        pick.picked(v);
      } catch (Throwable t) {
        ModLog.warn("ui", "slider: " + t);
      }
    }

    public Dimension getPreferredSize() {
      return new Dimension(120, 22);
    }

    protected void paintComponent(Graphics g) {
      Graphics2D g2 = ModUiTheme.aa(g);
      int w = getWidth(), y = getHeight() / 2, x = 8 + (w - 17) * value / 100;
      g2.setColor(ModUiTheme.INPUT);
      g2.fillRoundRect(0, y - 3, w - 1, 6, 6, 6);
      g2.setColor(ModUiTheme.ACCENT);
      g2.fillRoundRect(0, y - 3, x, 6, 6, 6);
      g2.setColor(ModUiTheme.BORDER);
      g2.drawRoundRect(0, y - 3, w - 1, 6, 6, 6);
      if (isFocusOwner()) {
        g2.setColor(ModUiTheme.ACCENT_LO);
        g2.fillOval(x - 10, y - 10, 20, 20);
      }
      g2.setColor(Color.white);
      g2.fillOval(x - 7, y - 7, 14, 14);
    }
  }

  /** Thin progress bar (value/max) with a marker colour. */
  static class Bar extends JComponent {
    float value, max = 1f;
    Color color = ModUiTheme.ACCENT;
    float mark = Float.NaN;

    public Dimension getPreferredSize() {
      return new Dimension(80, 8);
    }

    void set(float v, float m, Color c) {
      value = v;
      max = m <= 0 ? 1 : m;
      color = c;
      repaint();
    }

    protected void paintComponent(Graphics g) {
      Graphics2D g2 = ModUiTheme.aa(g);
      int w = getWidth(), h = Math.min(getHeight(), 8), y = (getHeight() - h) / 2;
      g2.setColor(ModUiTheme.INPUT);
      g2.fillRoundRect(0, y, w - 1, h, h, h);
      float f = Math.max(0f, Math.min(1f, value / max));
      if (f > 0) {
        g2.setColor(isEnabled() ? color : ModUiTheme.BORDER_HI);
        g2.fillRoundRect(0, y, Math.max(h, (int) ((w - 1) * f)), h, h, h);
      }
      g2.setColor(ModUiTheme.BORDER);
      g2.drawRoundRect(0, y, w - 1, h, h, h);
    }
  }
}
