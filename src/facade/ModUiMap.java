package facade;

import java.awt.BasicStroke;
import java.awt.Color;
import java.awt.Cursor;
import java.awt.Dimension;
import java.awt.FontMetrics;
import java.awt.Graphics;
import java.awt.Graphics2D;
import java.awt.Stroke;
import java.awt.event.MouseAdapter;
import java.awt.event.MouseEvent;
import java.awt.event.MouseMotionAdapter;

import javax.swing.JComponent;

/**
 * Top-down apartment map drawn from ModSnapshot. Click sets a target marker, drag from the marker sets the facing,
 * double-click teleports (through the listener). World x is drawn to the right and world z downwards; yaw follows
 * facade.util.Staging (forward = (cos(yaw-90), sin(yaw-90)) in x/z).
 */
final class ModUiMap extends JComponent {
  interface Listener {
    /** yaw is NaN when no facing was dragged. teleport = double-click. */
    void picked(float x, float z, float yaw, boolean teleport);
  }

  /** Furniture and fixtures drawn as labelled landmarks. */
  static final int[] LANDMARKS = { 3, 4, 5, 6, 7, 8, 10, 37, 46, 47 };
  static final String[] LANDMARK_SHORT = { "Couch", "Side table", "Work table", "Cabinet", "Bar", "Lux table", "Phone",
    "Rug", "Window", "Door" };

  private ModSnapshot snap;
  private Listener listener;
  private float minX = -250f, maxX = 250f, minZ = -250f, maxZ = 300f;
  private boolean boundsFromWorld;
  private float scale = 1f, offX, offY;
  private boolean hasMarker;
  private float mx, mz, myaw = Float.NaN;
  private boolean dragging;
  private int hoverX = -1, hoverY = -1;

  ModUiMap() {
    setOpaque(false);
    setCursor(Cursor.getPredefinedCursor(Cursor.CROSSHAIR_CURSOR));
    ModUiKit.tip(this, "Click: set a target. Drag: set the target and the facing. Double-click: teleport there.");
    addMouseListener(new MouseAdapter() {
      public void mousePressed(MouseEvent e) {
        if (!isEnabled()) return;
        if (e.getClickCount() >= 2 && hasMarker) {
          if (listener != null) listener.picked(mx, mz, myaw, true);
          return;
        }
        hasMarker = true;
        mx = worldX(e.getX());
        mz = worldZ(e.getY());
        myaw = Float.NaN;
        dragging = true;
        repaint();
      }

      public void mouseReleased(MouseEvent e) {
        if (!dragging) return;
        dragging = false;
        if (listener != null) listener.picked(mx, mz, myaw, false);
      }

      public void mouseExited(MouseEvent e) {
        hoverX = hoverY = -1;
        repaint();
      }
    });
    addMouseMotionListener(new MouseMotionAdapter() {
      public void mouseDragged(MouseEvent e) {
        if (!dragging) return;
        float dx = e.getX() - sx(mx), dy = e.getY() - sy(mz);
        if (dx * dx + dy * dy > 100) {
          myaw = normYaw((float) Math.toDegrees(Math.atan2(dy, dx)) + 90f);
        }
        hoverX = e.getX();
        hoverY = e.getY();
        repaint();
      }

      public void mouseMoved(MouseEvent e) {
        hoverX = e.getX();
        hoverY = e.getY();
        repaint();
      }
    });
  }

  static float normYaw(float y) {
    while (y < 0) y += 360f;
    while (y >= 360f) y -= 360f;
    return y;
  }

  void setListener(Listener l) {
    listener = l;
  }

  /** Sets the marker from outside (e.g. typed coordinates). */
  void setMarker(float x, float z, float yaw) {
    if (!ModGame.finite(x) || !ModGame.finite(z)) {
      hasMarker = false;
    } else {
      hasMarker = true;
      mx = x;
      mz = z;
      myaw = yaw;
    }
    repaint();
  }

  void update(ModSnapshot s) {
    snap = s;
    if (s != null && s.worldValid) {
      float x0 = Float.MAX_VALUE, x1 = -Float.MAX_VALUE, z0 = Float.MAX_VALUE, z1 = -Float.MAX_VALUE;
      int n = 0;
      for (int i = 0; i < ModGame.OBJECT_COUNT; i++) {
        float x = s.posX[i], z = s.posZ[i];
        if (!ModGame.finite(x) || !ModGame.finite(z) || Math.abs(x) > 3000 || Math.abs(z) > 3000) continue;
        if (i >= 3 && x == 0f && z == 0f) continue;
        if (i >= 3 && s.heldBy[i] >= 0) continue;
        x0 = Math.min(x0, x);
        x1 = Math.max(x1, x);
        z0 = Math.min(z0, z);
        z1 = Math.max(z1, z);
        n++;
      }
      if (n >= 3 && x1 - x0 > 50 && z1 - z0 > 50) {
        float px = Math.max(40f, (x1 - x0) * 0.08f), pz = Math.max(40f, (z1 - z0) * 0.08f);
        if (!boundsFromWorld) {
          minX = x0 - px;
          maxX = x1 + px;
          minZ = z0 - pz;
          maxZ = z1 + pz;
          boundsFromWorld = true;
        } else { // only grow, so the map does not jitter as people walk
          minX = Math.min(minX, x0 - px);
          maxX = Math.max(maxX, x1 + px);
          minZ = Math.min(minZ, z0 - pz);
          maxZ = Math.max(maxZ, z1 + pz);
        }
      }
    }
    repaint();
  }

  public Dimension getPreferredSize() {
    return new Dimension(360, 340);
  }

  private void computeTransform() {
    int pad = 18;
    float spanX = Math.max(10f, maxX - minX), spanZ = Math.max(10f, maxZ - minZ);
    scale = Math.max(0.05f, Math.min((getWidth() - pad * 2) / spanX, (getHeight() - pad * 2 - 16) / spanZ));
    offX = (getWidth() - spanX * scale) / 2f;
    offY = (getHeight() - 16 - spanZ * scale) / 2f;
  }

  int sx(float wx) {
    return Math.round(offX + (wx - minX) * scale);
  }

  int sy(float wz) {
    return Math.round(offY + (wz - minZ) * scale);
  }

  float worldX(int px) {
    computeTransform();
    return minX + (px - offX) / scale;
  }

  float worldZ(int py) {
    computeTransform();
    return minZ + (py - offY) / scale;
  }

  protected void paintComponent(Graphics g) {
    Graphics2D g2 = ModUiTheme.aa(g);
    computeTransform();
    int w = getWidth(), h = getHeight();
    g2.setColor(ModUiTheme.INPUT);
    g2.fillRoundRect(0, 0, w - 1, h - 1, 12, 12);
    g2.setColor(ModUiTheme.BORDER);
    g2.drawRoundRect(0, 0, w - 1, h - 1, 12, 12);
    // grid every 50 units
    g2.setColor(new Color(30, 33, 42));
    for (float x = (float) Math.ceil(minX / 50f) * 50f; x <= maxX; x += 50f) g2.drawLine(sx(x), sy(minZ), sx(x), sy(maxZ));
    for (float z = (float) Math.ceil(minZ / 50f) * 50f; z <= maxZ; z += 50f) g2.drawLine(sx(minX), sy(z), sx(maxX), sy(z));
    g2.setColor(ModUiTheme.BORDER);
    g2.drawRect(sx(minX), sy(minZ), sx(maxX) - sx(minX), sy(maxZ) - sy(minZ));
    g2.setFont(ModUiTheme.FONT_SMALL);
    FontMetrics fm = g2.getFontMetrics();
    ModSnapshot s = snap;
    boolean valid = s != null && s.worldValid;
    if (!valid) {
      drawKnown(g2, -154f, 126f, "doorway");
      drawKnown(g2, -62f, 291f, "Grace start");
      drawKnown(g2, -40f, 271f, "WaitFor");
      g2.setColor(ModUiTheme.TEXT_DIM);
      String msg = "The live map appears when the apartment scene is running";
      g2.drawString(msg, (w - fm.stringWidth(msg)) / 2, h / 2);
    } else {
      // small props
      for (int i = 3; i < ModGame.OBJECT_COUNT; i++) {
        if (isLandmark(i) || s.heldBy[i] >= 0) continue;
        g2.setColor(ModUiTheme.alpha(ModUiTheme.TEXT_FAINT, 150));
        g2.fillOval(sx(s.posX[i]) - 2, sy(s.posZ[i]) - 2, 5, 5);
      }
      for (int i = 0; i < LANDMARKS.length; i++) {
        int id = LANDMARKS[i];
        int x = sx(s.posX[id]), y = sy(s.posZ[id]);
        g2.setColor(ModUiTheme.alpha(ModUiTheme.BORDER_HI, 200));
        g2.fillRoundRect(x - 6, y - 6, 12, 12, 4, 4);
        g2.setColor(ModUiTheme.TEXT_DIM);
        g2.drawString(LANDMARK_SHORT[i], x + 9, y + fm.getAscent() / 2 - 1);
      }
      drawChar(g2, s, ModGame.GRACE, "Grace", ModUiTheme.GRACE);
      drawChar(g2, s, ModGame.TRIP, "Trip", ModUiTheme.TRIP);
      drawChar(g2, s, ModGame.PLAYER, "You", ModUiTheme.PLAYER);
    }
    if (hasMarker) {
      int x = sx(mx), y = sy(mz);
      g2.setColor(ModUiTheme.ACCENT_HI);
      Stroke old = g2.getStroke();
      g2.setStroke(new BasicStroke(1.8f));
      g2.drawOval(x - 8, y - 8, 16, 16);
      g2.drawLine(x - 12, y, x - 4, y);
      g2.drawLine(x + 4, y, x + 12, y);
      g2.drawLine(x, y - 12, x, y - 4);
      g2.drawLine(x, y + 4, x, y + 12);
      if (!Float.isNaN(myaw)) {
        double a = Math.toRadians(myaw - 90);
        g2.setStroke(new BasicStroke(2.4f, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND));
        g2.drawLine(x, y, x + (int) Math.round(Math.cos(a) * 24), y + (int) Math.round(Math.sin(a) * 24));
      }
      g2.setStroke(old);
    }
    // footer: hover / marker coordinates
    g2.setColor(ModUiTheme.TEXT_FAINT);
    String foot;
    if (hoverX >= 0) foot = "x " + ModGame.fmt(worldX(hoverX)) + "   z " + ModGame.fmt(worldZ(hoverY));
    else if (hasMarker) foot = "target x " + ModGame.fmt(mx) + "   z " + ModGame.fmt(mz) + (Float.isNaN(myaw) ? "" : "   yaw " + Math.round(myaw));
    else foot = "click: target   drag: facing   double-click: teleport";
    g2.drawString(foot, 10, h - 8);
  }

  private void drawKnown(Graphics2D g2, float x, float z, String label) {
    int px = sx(x), py = sy(z);
    g2.setColor(ModUiTheme.alpha(ModUiTheme.ACCENT, 140));
    g2.drawOval(px - 4, py - 4, 8, 8);
    g2.setColor(ModUiTheme.TEXT_FAINT);
    g2.drawString(label, px + 7, py + 4);
  }

  private static boolean isLandmark(int id) {
    for (int i = 0; i < LANDMARKS.length; i++) if (LANDMARKS[i] == id) return true;
    return false;
  }

  private void drawChar(Graphics2D g2, ModSnapshot s, int id, String label, Color c) {
    int x = sx(s.posX[id]), y = sy(s.posZ[id]);
    double a = Math.toRadians(s.rotY[id] - 90);
    Stroke old = g2.getStroke();
    g2.setStroke(new BasicStroke(2.2f, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND));
    g2.setColor(c);
    g2.drawLine(x, y, x + (int) Math.round(Math.cos(a) * 17), y + (int) Math.round(Math.sin(a) * 17));
    g2.fillOval(x - 6, y - 6, 12, 12);
    g2.setStroke(new BasicStroke(1.4f));
    g2.setColor(ModUiTheme.BG);
    g2.drawOval(x - 6, y - 6, 12, 12);
    g2.setStroke(old);
    g2.setFont(ModUiTheme.FONT_SMALL_BOLD);
    g2.setColor(c);
    g2.drawString(label, x + 9, y - 6);
    g2.setFont(ModUiTheme.FONT_SMALL);
  }
}
