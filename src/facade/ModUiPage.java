package facade;

import java.awt.BorderLayout;
import java.awt.Graphics;
import java.awt.Graphics2D;
import java.util.ArrayList;

import javax.swing.JComponent;
import javax.swing.JPanel;
import javax.swing.JScrollPane;

/**
 * Base class of an overlay page. A page builds its components once (lazily), then receives refresh(snapshot)
 * at most 4 times per second while the overlay is visible and the page is selected.
 * Components registered with live()/dm() are enabled only when the scene is live / the drama manager exists.
 */
abstract class ModUiPage {
  final String key;
  final String title;
  final String subtitle;
  final int glyph;
  /** Show the "scene not live" banner on this page. */
  boolean needsLive;

  private JComponent component;
  private final ArrayList liveGated = new ArrayList();
  private final ArrayList dmGated = new ArrayList();
  private int lastLive = -1, lastDm = -1;
  private JComponent banner;
  private ModUiKit.Text bannerText;
  private JScrollPane scroller;

  ModUiPage(String key, String title, String subtitle, int glyph) {
    this.key = key;
    this.title = title;
    this.subtitle = subtitle;
    this.glyph = glyph;
  }

  /** Builds the contents of a scrolling page into body (after the page header). */
  abstract void build(ModUiKit.Body body);

  /** Non-scrolling pages return their centre component here (build() is then not called). */
  JComponent buildFixed() {
    return null;
  }

  /** Called at <= 4 Hz while visible and selected. Never block here. */
  void refresh(ModSnapshot s) {}

  /** Called when the page becomes selected (before the first refresh). */
  void shown() {}

  final JComponent component() {
    if (component != null) return component;
    JComponent fixed = buildFixed();
    if (fixed == null) {
      ModUiKit.Body body = new ModUiKit.Body();
      body.add(header());
      build(body);
      scroller = ModUiKit.scroll(body, ModUiTheme.BG);
      component = scroller;
    } else {
      JPanel p = new JPanel(new BorderLayout(0, 10));
      p.setBackground(ModUiTheme.BG);
      p.setBorder(ModUiTheme.empty(14, 16, 14, 16));
      p.add(header(), BorderLayout.NORTH);
      p.add(fixed, BorderLayout.CENTER);
      component = p;
    }
    return component;
  }

  private JComponent header() {
    JPanel h = ModUiKit.column(4);
    ModUiKit.Lbl t = new ModUiKit.Lbl(title, ModUiTheme.FONT_TITLE, ModUiTheme.TEXT);
    h.add(t);
    if (subtitle != null) h.add(ModUiKit.text(subtitle));
    banner = new JPanel(new ModUiKit.LineLayout(10)) {
      protected void paintComponent(Graphics g) {
        Graphics2D g2 = ModUiTheme.aa(g);
        g2.setColor(ModUiTheme.alpha(ModUiTheme.AMBER, 28));
        g2.fillRoundRect(0, 0, getWidth() - 1, getHeight() - 1, 10, 10);
        g2.setColor(ModUiTheme.alpha(ModUiTheme.AMBER, 90));
        g2.drawRoundRect(0, 0, getWidth() - 1, getHeight() - 1, 10, 10);
      }
    };
    banner.setOpaque(false);
    banner.setBorder(ModUiTheme.empty(8, 10, 8, 10));
    ModUiKit.Lbl icon = new ModUiKit.Lbl("");
    icon.setIcon(ModUiTheme.icon(ModUiTheme.G_WARN, 16, ModUiTheme.AMBER));
    bannerText = new ModUiKit.Text("", ModUiTheme.FONT_SMALL, ModUiTheme.mix(ModUiTheme.AMBER, ModUiTheme.TEXT, 0.5f));
    banner.add(icon);
    banner.add(bannerText, ModUiKit.LineLayout.GROW);
    banner.setVisible(false);
    JPanel wrapH = ModUiKit.column(10);
    wrapH.add(h);
    wrapH.add(banner);
    return wrapH;
  }

  /** Registers a component that needs a live apartment scene. Returns it. */
  JComponent live(JComponent c) {
    liveGated.add(c);
    if (lastLive == 0) c.setEnabled(false);
    return c;
  }

  /** Registers a component that needs the drama manager. Returns it. */
  JComponent dm(JComponent c) {
    dmGated.add(c);
    if (lastDm == 0) c.setEnabled(false);
    return c;
  }

  final void tick(ModSnapshot s) {
    int live = s.isLive() ? 1 : 0;
    int dm = s.dmReady ? 1 : 0;
    if (live != lastLive) {
      lastLive = live;
      ModUiKit.enable(liveGated, live == 1);
      if (banner != null) {
        boolean show = needsLive && live == 0;
        if (show) {
          bannerText.setText("The apartment scene is not live yet (" + s.phaseName + "). Controls that talk to the 3D engine "
              + "unlock automatically when it starts; story values may already work during the intro.");
        }
        if (banner.isVisible() != show) {
          banner.setVisible(show);
          banner.revalidate();
        }
      }
    }
    if (dm != lastDm) {
      lastDm = dm;
      ModUiKit.enable(dmGated, dm == 1);
    }
    refresh(s);
  }

  /** Forces gates to be re-applied on the next tick. */
  final void resetGates() {
    lastLive = -1;
    lastDm = -1;
  }

  /** Revalidates the scroll body after visibility changes inside it. */
  void relayout() {
    if (component != null) {
      component.revalidate();
      component.repaint();
    }
  }

  // ---------------------------------------------------------------- small helpers for pages

  static String f(float v) {
    return ModGame.fmt(v);
  }

  static String f0(float v) {
    if (!ModGame.finite(v)) return "-";
    return String.valueOf(Math.round(v));
  }
}
