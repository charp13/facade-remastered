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
 * Components registered with live()/ready() are enabled only when the scene is live / the drama manager exists; dm() and
 * recorded() are for controls that have no meaning in a Remastered evening: there they rest, with the reason as tooltip.
 */
abstract class ModUiPage {
  final String key;
  final String title;
  final String subtitle;
  final int glyph;
  /** Show the "scene not live" banner on this page. */
  boolean needsLive;
  /** The whole page steers the original story: say so in a Remastered evening. */
  boolean oldStory;

  /** Why a control rests in a Remastered evening. */
  static final String OLD_STORY = "Only in Enhanced and Classic. Tonight is a Remastered evening: the AI runs the story, and the original one is silent.";
  static final String OLD_VOICES = "Only in Enhanced and Classic. In a Remastered evening the recordings of 2005 stay silent.";

  private JComponent component;
  private final ArrayList liveGated = new ArrayList();
  private final ArrayList readyGated = new ArrayList();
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

  /** Registers a component that steers the original story: it needs the drama manager, and rests in a Remastered evening. Returns it. */
  JComponent dm(JComponent c) {
    if (ModScene.tonight()) return rests(c, OLD_STORY);
    return ready(c);
  }

  /** Registers a component that works in every evening as soon as the characters' own data exist. Returns it. */
  JComponent ready(JComponent c) {
    readyGated.add(c);
    if (lastDm == 0) c.setEnabled(false);
    return c;
  }

  /** Registers a component that plays recordings of 2005. Returns it. */
  JComponent recorded(JComponent c) {
    return ModScene.tonight() ? rests(c, OLD_VOICES) : live(c);
  }

  /** Disabled for this evening; pointing at it tells why. */
  static JComponent rests(JComponent c, String why) {
    c.setEnabled(false);
    ModUiKit.tip(c, why);
    for (int i = 0; i < c.getComponentCount(); i++) {
      if (c.getComponent(i) instanceof JComponent) rests((JComponent) c.getComponent(i), why);
    }
    return c;
  }

  final void tick(ModSnapshot s) {
    int live = s.isLive() ? 1 : 0;
    int dm = s.dmReady ? 1 : 0;
    if (live != lastLive) {
      lastLive = live;
      ModUiKit.enable(liveGated, live == 1);
      if (banner != null) {
        boolean old = oldStory && ModScene.tonight();
        boolean show = old || needsLive && live == 0;
        if (old) {
          bannerText.setText(OLD_STORY + " How tonight's story stands is on the page AI.");
        } else if (show) {
          bannerText.setText("The apartment scene is not live yet (" + s.phaseName + "). Controls that talk to the 3D engine "
              + "unlock automatically when it starts" + (ModScene.tonight() ? "." : "; story values may already work during the intro."));
        }
        if (banner.isVisible() != show) {
          banner.setVisible(show);
          banner.revalidate();
        }
      }
    }
    if (dm != lastDm) {
      lastDm = dm;
      ModUiKit.enable(readyGated, dm == 1);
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
