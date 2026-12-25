package facade;

import java.util.ArrayList;
import java.util.List;

import wm.WorkingMemory;

import facade.characters.wmedef.UserTestWME;
import facade.nativeinterface.NativeAnimationInterface;
import facade.util.Point3D;
import facade.util.Staging;

/**
 * Objects, drinks, positions, player teleport and engine effects (native_api sections 2 and 3).
 *
 * Catalog lookups (catalog(), drinkTypes(), teleportPresets(), names) are EDT-safe.
 * Every action method is EDT-safe: it validates, enqueues itself on ModEngine and returns "Queued: ...";
 * the real result (and any delayed verification) arrives via ModLog / ModEngine listeners.
 * On the worker thread the same methods execute immediately and return the real result.
 *
 * Coordinates: Y is up, units ~cm, floor y = -5, player camera y = 97. Yaw is world DEGREES
 * (facade.util.Staging convention), rotation = (0, yaw, 0).
 */
public final class ModWorld {

  // ---------------------------------------------------------------- constants

  public static final float FLOOR_Y = -5f;
  public static final float PLAYER_Y = 97f;
  /** Approximate low-table top height (uncalibrated). */
  public static final float TABLE_Y = 30f;
  /** Bar-top height (calibrated live 2026-12-14: glasses stand on the bar at y=73). */
  public static final float BAR_Y = 73f;
  /** A free spot on the bar top, left of the bottles (live-verified). */
  public static final float BAR_SPOT_X = -150f, BAR_SPOT_Z = -105f;
  /** Approximate hand height in front of the camera (uncalibrated). */
  public static final float HAND_Y = 60f;

  public static final int GRIP_L = ModNative.GRIP_L;
  public static final int GRIP_R = ModNative.GRIP_R;
  public static final int BAR = 7;
  public static final int FRONT_DOOR = 47;
  public static final int PLAYER_DRINK = 20, TRIP_DRINK = 21, GRACE_DRINK = 22;

  public static final int CAT_CHARACTER = 0, CAT_FURNITURE = 1, CAT_INTERACTIVE = 2, CAT_DRINK = 3, CAT_PROP = 4, CAT_DECOR = 5;
  public static final String[] CATEGORY_NAMES = { "Characters", "Furniture", "Interactive", "Drinks", "Props", "Decor" };

  /** facade.util.SpriteID names, ids 0..48 (verified). */
  public static final String[] OBJECT_KEYS = {
    "grace", "trip", "player", "couch", "sideTable", "workTable", "cabinet", "bar",
    "luxTable", "ashtray", "phone", "answeringMachine", "redwinebottle", "whitewinebottle",
    "martiniDisplay1", "martiniDisplay2", "martiniDisplay3", "martiniDisplay4",
    "bar_redwinebottle", "bar_whitewinebottle", "playerDrink", "tripDrink", "graceDrink",
    "eightball", "brassbull", "trinket1", "trinket2", "trinket3", "trinket4", "trinket5",
    "trinket6", "trinket7", "trinket8", "plant", "bigAbstractPainting", "littleTreePainting",
    "maoPainting", "rug", "weddingPicture", "italyPicture", "gownsketch1", "gownsketch2",
    "gownsketch3", "gownsketch4", "tuxedosketch1", "tuxedosketch2", "viewWindow",
    "frontDoor", "elevatorButton"
  };

  private static final String[] LABELS = {
    "Grace", "Trip", "Player", "Couch", "Side table", "Work table", "Cabinet", "Bar",
    "Lux table", "Ashtray", "Phone", "Answering machine", "Red wine bottle", "White wine bottle",
    "Martini display 1", "Martini display 2", "Martini display 3", "Martini display 4",
    "Bar red wine bottle", "Bar white wine bottle", "Player's drink", "Trip's drink", "Grace's drink",
    "Magic 8-ball", "Brass bull", "Trinket 1", "Trinket 2", "Trinket 3", "Trinket 4", "Trinket 5",
    "Trinket 6", "Trinket 7", "Trinket 8", "Plant", "Big abstract painting", "Little tree painting",
    "Mao painting", "Rug", "Wedding picture", "Italy picture", "Gown sketch 1", "Gown sketch 2",
    "Gown sketch 3", "Gown sketch 4", "Tuxedo sketch 1", "Tuxedo sketch 2", "View window",
    "Front door", "Elevator button"
  };

  public static final String[] MUSIC_TRACK_NAMES = {
    "Title", "Tension 1", "Tension 1b", "One-on-one", "Tension 2", "Crisis", "Post-crisis",
    "Therapy game", "Revelation build-up", "Revelations", "Ending: no revelations", "Ending: one leaves", "Ending: best"
  };

  /** One catalog entry (immutable). */
  public static final class ObjectInfo {
    public final int id;
    public final String key;
    public final String label;
    public final int category;
    /** The player/characters can pick it up (props: likely, unverified per object). */
    public final boolean pickupable;
    /** Risk of moving it with moveObject. */
    public final int moveRisk;
    public final String note;

    ObjectInfo(int id, int category, boolean pickupable, int moveRisk, String note) {
      this.id = id;
      this.key = OBJECT_KEYS[id];
      this.label = LABELS[id];
      this.category = category;
      this.pickupable = pickupable;
      this.moveRisk = moveRisk;
      this.note = note == null ? "" : note;
    }

    public String categoryName() {
      return CATEGORY_NAMES[category];
    }

    public String toString() {
      return id + " " + label;
    }
  }

  /** A drink type (DAType.eDrink_*). */
  public static final class DrinkType {
    public final int value;
    public final String key;
    public final String label;

    DrinkType(int value, String key) {
      this.value = value;
      this.key = key;
      this.label = ModGame.humanize(key);
    }

    public String toString() {
      return label;
    }
  }

  /** A named teleport spot for the player. */
  public static final class Spot {
    public final String key;
    public final String label;
    public final float x, z, yaw;
    /** How it was derived (object id, known point, ...). */
    public final String source;

    Spot(String key, String label, float x, float z, float yaw, String source) {
      this.key = key;
      this.label = label;
      this.x = x;
      this.z = z;
      this.yaw = yaw;
      this.source = source;
    }

    public String toString() {
      return label;
    }
  }

  /** A phone/answering machine behaviour for setAnimEngineInfo(17, value). */
  public static final class PhoneBehavior {
    public final int value;
    public final String key;
    public final String label;

    PhoneBehavior(int value, String key) {
      this.value = value;
      this.key = key;
      this.label = value < 0 ? "Stop" : ModGame.humanize(key);
    }

    public String toString() {
      return label;
    }
  }

  private static ObjectInfo[] catalog;
  private static DrinkType[] drinks;
  private static PhoneBehavior[] phoneBehaviors;
  private static volatile boolean muted;

  private ModWorld() {}

  // ---------------------------------------------------------------- catalogs (EDT-safe)

  public static synchronized ObjectInfo[] catalog() {
    if (catalog != null) return catalog;
    ObjectInfo[] c = new ObjectInfo[ModGame.OBJECT_COUNT];
    for (int id = 0; id < c.length; id++) {
      int cat;
      boolean pick = false;
      int risk = ModGame.RISK_SAFE;
      String note = null;
      if (id <= 2) {
        cat = CAT_CHARACTER;
        risk = ModGame.RISK_MODERATE;
        note = id == 2 ? "Move yourself on the page Player" : "Move them on the page Characters; they may walk back";
      } else if (id >= 3 && id <= 8 || id == 37 || id == 46) {
        cat = CAT_FURNITURE;
        risk = ModGame.RISK_MODERATE;
        note = "Engine staging/collision data may not follow the model";
        if (id == BAR) note = "The bar is the putdown surface for drinks; moving it confuses staging";
        if (id == 46) risk = ModGame.RISK_RISKY;
      } else if (id == 10 || id == 11 || id == 47 || id == 48) {
        cat = CAT_INTERACTIVE;
        risk = id == FRONT_DOOR ? ModGame.RISK_RISKY : ModGame.RISK_MODERATE;
        if (id == 10 || id == 11) note = "It rings with the button below";
        if (id == FRONT_DOOR) note = "Open and close it with the buttons below";
        if (id == 48) note = "Trip monitors clicks on it";
      } else if (id >= 12 && id <= 22) {
        cat = CAT_DRINK;
        pick = id >= 20;
        if (id >= 20) note = "To hand it out use Drinks below";
      } else if (id == 33 || id >= 34 && id <= 36 || id >= 38 && id <= 45) {
        cat = CAT_DECOR;
        pick = id >= 38;
        note = id >= 38 ? "Picture/sketch; player can probably pick it up (unverified)" : null;
      } else {
        cat = CAT_PROP;
        pick = true;
        if (id == 23) note = "Trip likes to pick it up";
      }
      c[id] = new ObjectInfo(id, cat, pick, risk, note);
    }
    catalog = c;
    return c;
  }

  public static ObjectInfo object(int id) {
    return ModGame.validObject(id) ? catalog()[id] : null;
  }

  public static String label(int id) {
    if (ModGame.validObject(id)) return LABELS[id];
    return id == -1 ? "none" : "obj#" + id;
  }

  public static ObjectInfo[] byCategory(int category) {
    ObjectInfo[] all = catalog();
    ArrayList l = new ArrayList();
    for (int i = 0; i < all.length; i++) if (all[i].category == category) l.add(all[i]);
    return (ObjectInfo[]) l.toArray(new ObjectInfo[l.size()]);
  }

  /** Object id by key or label (case-insensitive), or -1. */
  public static int findObject(String name) {
    if (name == null) return -1;
    String n = name.trim();
    for (int i = 0; i < OBJECT_KEYS.length; i++) {
      if (OBJECT_KEYS[i].equalsIgnoreCase(n) || LABELS[i].equalsIgnoreCase(n)) return i;
    }
    return -1;
  }

  /** Real drink types 5000..5021 decoded from DAType eDrink_ constants (first/last aliases skipped). */
  public static synchronized DrinkType[] drinkTypes() {
    if (drinks != null) return drinks;
    List l = ModGame.intConstants("facade.util.DAType", "eDrink_");
    ArrayList out = new ArrayList();
    ArrayList seen = new ArrayList();
    for (int i = 0; i < l.size(); i++) {
      Object[] e = (Object[]) l.get(i);
      String name = (String) e[0];
      int v = ((Integer) e[1]).intValue();
      if (v < 5000 || v > 5021) continue;
      if (name.startsWith("first") || name.startsWith("last")) continue;
      Integer key = new Integer(v);
      if (seen.contains(key)) continue;
      seen.add(key);
      out.add(new DrinkType(v, name));
    }
    if (out.size() == 0) { // fallback if reflection failed
      out.add(new DrinkType(5000, "whiteWine"));
      out.add(new DrinkType(5001, "merlot"));
      out.add(new DrinkType(5015, "martiniClassic"));
    }
    drinks = (DrinkType[]) out.toArray(new DrinkType[out.size()]);
    return drinks;
  }

  public static String drinkName(int value) {
    DrinkType[] d = drinkTypes();
    for (int i = 0; i < d.length; i++) if (d[i].value == value) return d[i].label;
    return "drink " + value;
  }

  public static boolean validDrink(int v) {
    return v >= 5000 && v <= 5021;
  }

  /** ePhoneCallBehavior_* (-1 = both off, 0..4 phone, 5..8 answering machine). */
  public static synchronized PhoneBehavior[] phoneBehaviors() {
    if (phoneBehaviors != null) return phoneBehaviors;
    List l = ModGame.intConstants("facade.util.BeatConstants", "ePhoneCallBehavior_");
    ArrayList out = new ArrayList();
    for (int i = 0; i < l.size(); i++) {
      Object[] e = (Object[]) l.get(i);
      out.add(new PhoneBehavior(((Integer) e[1]).intValue(), (String) e[0]));
    }
    phoneBehaviors = (PhoneBehavior[]) out.toArray(new PhoneBehavior[out.size()]);
    return phoneBehaviors;
  }

  public static boolean isMuted() {
    return muted;
  }

  /**
   * Named player teleport spots derived from known points and the latest snapshot's object positions
   * (object spots need a live snapshot). EDT-safe. Derived spots are approximate.
   */
  public static Spot[] teleportPresets() {
    ArrayList out = new ArrayList();
    ModSnapshot s = ModSnapshot.latest();
    if (s.worldValid) {
      float[] c = roomCenter(s);
      addObjectSpot(out, s, c, "door", "Front door (inside)", FRONT_DOOR, 70f);
      addObjectSpot(out, s, c, "bar", "Bar", BAR, 70f);
      addObjectSpot(out, s, c, "couch", "Couch", 3, 80f);
      addObjectSpot(out, s, c, "window", "View window", 46, 80f);
      addObjectSpot(out, s, c, "luxTable", "Lux table", 8, 70f);
      addObjectSpot(out, s, c, "workTable", "Work table", 5, 70f);
      addObjectSpot(out, s, c, "cabinet", "Cabinet", 6, 70f);
      addObjectSpot(out, s, c, "wedding", "Wedding picture", 38, 70f);
      addCharSpot(out, s, "grace", "Facing Grace", ModGame.GRACE);
      addCharSpot(out, s, "trip", "Facing Trip", ModGame.TRIP);
      // between Grace and Trip, stepped back towards the player's side
      float mx = (s.posX[0] + s.posX[1]) / 2f, mz = (s.posZ[0] + s.posZ[1]) / 2f;
      float dx = s.posX[1] - s.posX[0], dz = s.posZ[1] - s.posZ[0];
      float len = (float) Math.sqrt(dx * dx + dz * dz);
      if (len > 1f) {
        float nx = -dz / len, nz = dx / len;
        float side = (s.playerX - mx) * nx + (s.playerZ - mz) * nz >= 0 ? 1f : -1f;
        float px = mx + nx * side * 90f, pz = mz + nz * side * 90f;
        out.add(new Spot("between", "Between Grace and Trip", px, pz, Staging.getXZAngleBetweenPoints(px, pz, mx, mz), "Grace/Trip midpoint"));
      }
      out.add(new Spot("center", "Room centre (estimate)", c[0], c[1], s.playerYaw, "furniture centroid"));
    }
    out.add(new Spot("doorwayKnown", "Doorway (known Trip-at-door point)", -154f, 126f, 218f, "known point"));
    out.add(new Spot("graceStartKnown", "Grace's start spot (known point)", -62f, 291f, 64f, "known point"));
    out.add(new Spot("waitForKnown", "Grace/Trip 'WaitFor' spot (known point)", -40f, 271f, 274f, "known point"));
    return (Spot[]) out.toArray(new Spot[out.size()]);
  }

  private static float[] roomCenter(ModSnapshot s) {
    int[] ids = { 3, 4, 5, 6, 7, 8 };
    float x = 0, z = 0;
    for (int i = 0; i < ids.length; i++) {
      x += s.posX[ids[i]];
      z += s.posZ[ids[i]];
    }
    return new float[] { x / ids.length, z / ids.length };
  }

  private static void addObjectSpot(ArrayList out, ModSnapshot s, float[] c, String key, String label, int id, float dist) {
    float ox = s.posX[id], oz = s.posZ[id];
    float dx = c[0] - ox, dz = c[1] - oz;
    float len = (float) Math.sqrt(dx * dx + dz * dz);
    if (len < 1f) {
      dx = 0;
      dz = 1;
      len = 1;
    }
    float px = ox + dx / len * dist, pz = oz + dz / len * dist;
    out.add(new Spot(key, label, px, pz, Staging.getXZAngleBetweenPoints(px, pz, ox, oz), "object " + id));
  }

  private static void addCharSpot(ArrayList out, ModSnapshot s, String key, String label, int ch) {
    Point3D p = new Point3D(s.posX[ch], 0f, s.posZ[ch]);
    Point3D t = Staging.pointAtAngleAndDist(75f, s.rotY[ch], p);
    out.add(new Spot(key, label, t.x, t.z, Staging.getXZAngleBetweenPoints(t.x, t.z, p.x, p.z), ModGame.charName(ch)));
  }

  public static Spot findPreset(String key) {
    Spot[] all = teleportPresets();
    for (int i = 0; i < all.length; i++) if (all[i].key.equalsIgnoreCase(key) || all[i].label.equalsIgnoreCase(key)) return all[i];
    return null;
  }

  // ---------------------------------------------------------------- player

  /** Teleports the player (y is always 97). yaw NaN keeps the current facing. */
  public static String teleportPlayer(final float x, final float z, final float yaw) {
    if (!ModGame.finite(x) || !ModGame.finite(z)) return "Coordinates must be finite";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Teleport player", new ModTask() {
        public String run() {
          return teleportPlayer(x, z, yaw);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      ModNative.setPosition(ModGame.PLAYER, x, PLAYER_Y, z);
      if (ModGame.finite(yaw)) ModNative.setYaw(ModGame.PLAYER, Staging.normalizeNeg180to180(yaw));
      scheduleVerify(ModGame.PLAYER, x, PLAYER_Y, z);
      return "Player -> " + ModGame.fmtXYZ(x, PLAYER_Y, z) + (ModGame.finite(yaw) ? " yaw " + ModGame.fmt(yaw) : "");
    } catch (Throwable t) {
      return "Teleport failed: " + t;
    }
  }

  /** Teleports to a named preset (see teleportPresets; key or label). */
  public static String teleportTo(String presetKey) {
    Spot s = findPreset(presetKey);
    if (s == null) return "Unknown teleport preset '" + presetKey + "' (scene live?)";
    return teleportPlayer(s.x, s.z, s.yaw);
  }

  /** Moves the player relative to the current position (from a fresh read). */
  public static String nudgePlayer(final float dx, final float dz) {
    if (!ModGame.finite(dx) || !ModGame.finite(dz)) return "Offsets must be finite";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Nudge player", new ModTask() {
        public String run() {
          return nudgePlayer(dx, dz);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      Point3D p = ModNative.position(ModGame.PLAYER);
      return teleportPlayer(p.x + dx, p.z + dz, Float.NaN);
    } catch (Throwable t) {
      return "Nudge failed: " + t;
    }
  }

  /** Enables/disables the engine's text input (setAnimEngineInfo 4). */
  public static String playerInput(final boolean active) {
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(active ? "Enable player input" : "Disable player input", new ModTask() {
        public String run() {
          return playerInput(active);
        }
      });
    }
    try {
      ModNative.animEngineInfo(4, active ? 1 : 0);
      return active ? "Player input enabled" : "Player input disabled";
    } catch (Throwable t) {
      return "Player input failed: " + t;
    }
  }

  // ---------------------------------------------------------------- facing / characters

  /**
   * Turns Grace (0), Trip (1) or the Player (2) to face any object 0..48 (instant rotation, world degrees).
   * Grace/Trip: moderate (ABL staging may turn them back).
   */
  public static String face(final int charId, final int targetId) {
    if (charId < 0 || charId > 2) return "Character must be 0..2";
    if (!ModGame.validObject(targetId)) return "Target must be an object id 0..48";
    if (charId == targetId) return "A character cannot face itself";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(ModGame.charName(charId) + " face " + label(targetId), new ModTask() {
        public String run() {
          return face(charId, targetId);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      Point3D c = ModNative.position(charId);
      Point3D t = ModNative.position(targetId);
      float yaw = Staging.getXZAngleBetweenPoints(c.x, c.z, t.x, t.z);
      ModNative.setYaw(charId, yaw);
      return ModGame.charName(charId) + " faces " + label(targetId) + " (yaw " + ModGame.fmt(yaw) + ")";
    } catch (Throwable t) {
      return "Face failed: " + t;
    }
  }

  /** Places Grace/Trip on the floor at (x, -5, z); yaw NaN keeps facing. Moderate. */
  public static String moveCharacter(final int charId, final float x, final float z, final float yaw) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1); use teleportPlayer for the player";
    if (!ModGame.finite(x) || !ModGame.finite(z)) return "Coordinates must be finite";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Move " + ModGame.charName(charId), new ModTask() {
        public String run() {
          return moveCharacter(charId, x, z, yaw);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      ModNative.setPosition(charId, x, FLOOR_Y, z);
      if (ModGame.finite(yaw)) ModNative.setYaw(charId, Staging.normalizeNeg180to180(yaw));
      scheduleVerify(charId, x, FLOOR_Y, z);
      return ModGame.charName(charId) + " -> " + ModGame.fmtXYZ(x, FLOOR_Y, z);
    } catch (Throwable t) {
      return "Move character failed: " + t;
    }
  }

  // ---------------------------------------------------------------- objects

  /**
   * Moves a prop/furniture object with ONE position command (+ optional yaw; NaN = keep) and verifies by a
   * delayed read. If Grace/Trip holds it, it is first released with a putdown gesture (experimental) and the
   * move follows ~1.5 s later. Objects held by the player cannot be released and are refused.
   */
  public static String moveObject(final int id, final float x, final float y, final float z, final float yaw) {
    if (!ModGame.validObject(id)) return "Object id must be 0..48";
    if (id <= 2) return "Use teleportPlayer / moveCharacter for characters";
    if (!ModGame.finite(x) || !ModGame.finite(y) || !ModGame.finite(z)) return "Coordinates must be finite";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Move " + label(id), new ModTask() {
        public String run() {
          return moveObject(id, x, y, z, yaw);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      int[] by = new int[ModGame.OBJECT_COUNT];
      int[] grip = new int[ModGame.OBJECT_COUNT];
      ModNative.heldObjects(by, grip, null);
      int holder = by[id];
      if (holder == ModGame.PLAYER) return label(id) + " is held by the player; it cannot be released through the API";
      if (holder == ModGame.GRACE || holder == ModGame.TRIP) {
        String rel = releaseNow(holder, id, grip[id], false);
        ModEngine.schedule("Move " + label(id) + " (after release)", new ModTask() {
          public String run() {
            int h = ModNative.holderOf(id);
            if (h != -1) return label(id) + " is still held by " + ModGame.charName(h) + "; move skipped";
            return moveNow(id, x, y, z, yaw);
          }
        }, 1500);
        return rel + "; move follows in ~1.5 s";
      }
      return moveNow(id, x, y, z, yaw);
    } catch (Throwable t) {
      return "Move failed: " + t;
    }
  }

  private static String moveNow(int id, float x, float y, float z, float yaw) {
    ModNative.setPosition(id, x, y, z);
    if (ModGame.finite(yaw)) ModNative.setYaw(id, Staging.normalizeNeg180to180(yaw));
    scheduleVerify(id, x, y, z);
    return label(id) + " -> " + ModGame.fmtXYZ(x, y, z) + (ModGame.finite(yaw) ? " yaw " + ModGame.fmt(yaw) : "");
  }

  /** Raw rotation write (power users; the game only ever uses (0, yaw, 0)). */
  public static String rotateObject(final int id, final float rx, final float ry, final float rz) {
    if (!ModGame.validObject(id)) return "Object id must be 0..48";
    if (!ModGame.finite(rx) || !ModGame.finite(ry) || !ModGame.finite(rz)) return "Rotation must be finite";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Rotate " + label(id), new ModTask() {
        public String run() {
          return rotateObject(id, rx, ry, rz);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      ModNative.setRotation(id, rx, ry, rz);
      return label(id) + " rotation -> " + ModGame.fmtXYZ(rx, ry, rz);
    } catch (Throwable t) {
      return "Rotate failed: " + t;
    }
  }

  /** Places an object dist units in front of the camera at absolute height y (e.g. TABLE_Y). */
  public static String placeInFrontOfPlayer(final int id, final float dist, final float height) {
    if (!ModGame.validObject(id) || id <= 2) return "Object id must be 3..48";
    if (!ModGame.finite(dist) || dist < 5f || dist > 500f) return "Distance must be 5..500";
    if (!ModGame.finite(height)) return "Height must be finite";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Place " + label(id) + " in front of player", new ModTask() {
        public String run() {
          return placeInFrontOfPlayer(id, dist, height);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      Point3D p = ModNative.position(ModGame.PLAYER);
      Point3D r = ModNative.rotation(ModGame.PLAYER);
      Point3D t = Staging.pointAtAngleAndDist(dist, r.y, p);
      return moveObject(id, t.x, height, t.z, Float.NaN);
    } catch (Throwable t) {
      return "Place failed: " + t;
    }
  }

  /**
   * Attaches an object to Grace's/Trip's hand instantly (setObjectToHold; grip GRIP_L 50 / GRIP_R 66).
   * Drinks belong in the left hand for the sip scripts. Moderate: ABL hold/putdown behaviours may act on it.
   */
  public static String handObjectTo(final int charId, final int objId, final int grip) {
    if (charId == ModGame.PLAYER) return "The engine refuses setObjectToHold for the player; use placeInFrontOfPlayer";
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (!ModGame.validObject(objId) || objId <= 2) return "Object id must be 3..48";
    if (grip != GRIP_L && grip != GRIP_R) return "Grip must be 50 (left) or 66 (right)";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Hand " + label(objId) + " to " + ModGame.charName(charId), new ModTask() {
        public String run() {
          return handObjectTo(charId, objId, grip);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      int prev = ModNative.holderOf(objId);
      ModNative.objectToHold(charId, grip, objId);
      scheduleHoldVerify(objId, charId);
      return label(objId) + " -> " + ModGame.charName(charId) + " (" + (grip == GRIP_L ? "left" : "right") + " hand)"
          + (prev >= 0 && prev != charId ? ", taken from " + ModGame.charName(prev) : "");
    } catch (Throwable t) {
      return "Hand object failed: " + t;
    }
  }

  public static final int TAKE_HIDE = 0;
  public static final int TAKE_TO_BAR = 1;
  public static final int TAKE_TO_OTHER = 2;
  public static final String[] TAKE_MODE_NAMES = { "Hide it (putdown, not drawn)", "Put it on the bar", "Give it to the other character" };

  /**
   * Takes everything Grace/Trip is holding. HIDE / TO_BAR use the putdown gesture (experimental: works at the
   * drop cue, the character is not walked to the bar); TO_OTHER transfers instantly with setObjectToHold.
   */
  public static String takeObject(final int charId, final int mode) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (mode < TAKE_HIDE || mode > TAKE_TO_OTHER) return "Mode must be 0..2";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Take object from " + ModGame.charName(charId), new ModTask() {
        public String run() {
          return takeObject(charId, mode);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      int[] by = new int[ModGame.OBJECT_COUNT];
      int[] grip = new int[ModGame.OBJECT_COUNT];
      ModNative.heldObjects(by, grip, null);
      StringBuffer sb = new StringBuffer();
      int n = 0;
      for (int id = 0; id < by.length; id++) {
        if (by[id] != charId) continue;
        if (n++ > 0) sb.append("; ");
        if (mode == TAKE_TO_OTHER) {
          int other = 1 - charId;
          ModNative.objectToHold(other, GRIP_L, id);
          scheduleHoldVerify(id, other);
          sb.append(label(id)).append(" -> ").append(ModGame.charName(other));
        } else {
          sb.append(releaseNow(charId, id, grip[id], mode == TAKE_HIDE));
          scheduleHoldVerify(id, -1);
        }
      }
      if (n == 0) return ModGame.charName(charId) + " is not holding anything";
      return sb.toString();
    } catch (Throwable t) {
      return "Take failed: " + t;
    }
  }

  /** Putdown gesture onto the bar (worker only). hide = dontDrawMe. */
  private static String releaseNow(int charId, int objId, int grip, boolean hide) {
    int bodyPart = grip == GRIP_R ? 1 : 0;
    int script = putdownScript(charId, objId, bodyPart);
    if (script < 0) return "No putdown script known for " + ModGame.charName(charId);
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.doPutdownObjGestureAnimation(charId, bodyPart, script, objId, BAR, 0f, 0f, 0f,
        hide ? 1 : 0, new facade.primact.DoPutdownObjGestureAnimation());
    return ModGame.charName(charId) + " puts down " + label(objId) + (hide ? " (hidden)" : " (onto the bar)");
  }

  private static int putdownScript(int charId, int objId, int bodyPart) {
    boolean drink = objId >= 12 && objId <= 22;
    String side = bodyPart == 1 ? "R" : "L";
    if (drink) {
      String cls = charId == ModGame.GRACE ? "facade.util.GraceScript" : "facade.util.TripScript";
      String pre = charId == ModGame.GRACE ? "egraceScript_layer_arm" : "etripScript_layer_arm";
      int s = ModGame.intConstant(cls, pre + side + "_drinkPutOnBar", -1);
      if (s >= 0) return s;
    }
    int g = ModGame.entityIntField(charId, "g_arm" + side + "Gesture_objectDrop", -1);
    if (g > 0) return g;
    if (charId == ModGame.GRACE) return 56;
    return side.equals("R") ? 186 : 162;
  }

  // ---------------------------------------------------------------- drinks

  /**
   * Gives Grace (0) or Trip (1) their own drink glass of drinkType (5000..5021).
   *
   * Live-verified 2026-12-14: unused glasses are parked under the floor (-100,-100,-100) and not drawn, so the old
   * instant setObjectToHold attached an invisible glass. The engine only draws a glass after a pickup (or a putdown
   * with drawMe) animation. So: setAnimEngineInfo(9/8, type) re-skins it, the glass is put on the bar if parked, and the
   * character plays their own pick-up-from-bar arm animation (Grace 52, Trip 159), which attaches AND shows it.
   * Trip only starts it when his arm is free of conversation gestures (a few seconds). If the scene doesn't call for a
   * drink, the character may later walk over and put it back on the bar (game behaviour).
   */
  public static String giveDrink(final int charId, final int drinkType) {
    if (charId == ModGame.PLAYER) return "Use givePlayerDrink for the player";
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (!validDrink(drinkType)) return "Drink type must be 5000..5021";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Give " + ModGame.charName(charId) + " " + drinkName(drinkType), new ModTask() {
        public String run() {
          return giveDrink(charId, drinkType);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      int obj = charId == ModGame.GRACE ? GRACE_DRINK : TRIP_DRINK;
      ModNative.animEngineInfo(charId == ModGame.GRACE ? 9 : 8, drinkType);
      int h = ModNative.holderOf(obj);
      if (h == charId) return ModGame.charName(charId) + "'s glass re-filled as " + drinkName(drinkType);
      if (h >= 0) return label(obj) + " is held by " + ModGame.charName(h) + "; take it first";
      unparkGlass(obj);
      pickupAnim(charId, obj);
      scheduleDrinkVerify(obj, charId, drinkName(drinkType), 0);
      return ModGame.charName(charId) + " reaches for a " + drinkName(drinkType)
          + (charId == ModGame.TRIP ? " (Trip waits until his hands are free)" : "");
    } catch (Throwable t) {
      return "Give drink failed: " + t;
    }
  }

  /** Moves a glass parked under the floor onto the bar so pick-up animations have something sensible to grab. */
  static void unparkGlass(int obj) {
    Point3D p = ModNative.position(obj);
    if (p.y < 0f) {
      ModEngine.beforeNativeWrite();
      ModNative.setPosition(obj, BAR_SPOT_X, BAR_Y, BAR_SPOT_Z);
    }
  }

  /** Character's own pick-up-from-bar arm animation (left arm); attaches and draws the object at the script cue. */
  static void pickupAnim(int charId, int obj) {
    int script = charId == ModGame.GRACE
        ? ModGame.intConstant("facade.util.GraceScript", "egraceScript_layer_armL_pickupAtBar_in", 52)
        : ModGame.intConstant("facade.util.TripScript", "etripScript_layer_armL_pickupFromBar_in", 159);
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.doPickupObjGestureAnimation(charId, 0, script, obj, -1, new facade.primact.DoPickupObjGestureAnimation());
  }

  /** Polls every 500 ms (up to 10 s) until the glass is in the character's hand, then logs the result. */
  private static void scheduleDrinkVerify(final int obj, final int charId, final String drink, final int attempt) {
    ModEngine.schedule("Verify " + label(obj), new ModTask() {
      public String run() {
        int h = ModNative.holderOf(obj);
        if (h == charId) return ModGame.charName(charId) + " is holding the " + drink;
        if (attempt < 20) {
          scheduleDrinkVerify(obj, charId, drink, attempt + 1);
          return null;
        }
        return ModGame.charName(charId) + " did not pick up the " + drink + " within 10 s (busy?); try again";
      }
    }, 500);
  }

  public static final int PLAYER_DRINK_PLACE = 0;
  public static final int PLAYER_DRINK_ASK_TRIP = 1;

  /**
   * Player drink. PLACE (live-verified mechanism): re-skins sprite 20, Grace picks it up (pick-up animation draws it)
   * and puts it down with drawMe at a spot ~45 units in front of the player at hand height, where the player can click
   * it. Takes 2-4 s; Grace's left arm briefly reaches. ASK_TRIP: game-driven, Trip makes drinks and offers the player's.
   */
  public static String givePlayerDrink(final int drinkType, final int mode) {
    if (!validDrink(drinkType)) return "Drink type must be 5000..5021";
    if (mode == PLAYER_DRINK_ASK_TRIP) return askTripToMakeDrinks(drinkType, true);
    if (mode != PLAYER_DRINK_PLACE) return "Mode must be 0 (place) or 1 (ask Trip)";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Player drink " + drinkName(drinkType), new ModTask() {
        public String run() {
          return givePlayerDrink(drinkType, mode);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      int h = ModNative.holderOf(PLAYER_DRINK);
      if (h == ModGame.TRIP) {
        return "Trip is holding the player's glass; use takeObject first";
      }
      ModNative.animEngineInfo(7, drinkType);
      if (h == ModGame.PLAYER) return "Player's glass re-filled as " + drinkName(drinkType);
      unparkGlass(PLAYER_DRINK);
      if (h != ModGame.GRACE) pickupAnim(ModGame.GRACE, PLAYER_DRINK);
      schedulePlayerDrinkHandover(drinkName(drinkType), 0);
      return "Player glass is now " + drinkName(drinkType) + "; Grace is passing it over";
    } catch (Throwable t) {
      return "Player drink failed: " + t;
    }
  }

  /** Waits (500 ms steps, up to 8 s) for Grace to hold glass 20, then puts it down visibly in front of the player. */
  private static void schedulePlayerDrinkHandover(final String drink, final int attempt) {
    ModEngine.schedule("Hand over player's drink", new ModTask() {
      public String run() {
        int h = ModNative.holderOf(PLAYER_DRINK);
        if (h != ModGame.GRACE) {
          if (attempt < 16) {
            schedulePlayerDrinkHandover(drink, attempt + 1);
            return null;
          }
          return "Grace did not pick up the player's glass within 8 s (busy?); try again";
        }
        Point3D p = ModNative.position(ModGame.PLAYER);
        Point3D r = ModNative.rotation(ModGame.PLAYER);
        Point3D t = Staging.pointAtAngleAndDist(45f, r.y, p);
        int script = ModGame.intConstant("facade.util.GraceScript", "egraceScript_layer_armL_drinkPutOnBar", 56);
        ModEngine.beforeNativeWrite();
        NativeAnimationInterface.doPutdownObjGestureAnimation(ModGame.GRACE, 0, script, PLAYER_DRINK, BAR, t.x, HAND_Y + 10f,
            t.z, 0 /* drawMe */, new facade.primact.DoPutdownObjGestureAnimation());
        scheduleHoldVerify(PLAYER_DRINK, -1);
        return "The " + drink + " is in front of you (click it to drink)";
      }
    }, 500);
  }

  /**
   * Trip walks to the bar, makes the drinks and offers the player theirs. In a Remastered evening ModStage runs it, so that
   * the story knows about it (and Grace always fetches her glass). In the original story it goes through the UserTestWME hook
   * (p1=3; only Trip has it: in Grace's memory such a WME is never used up and keeps her test behaviour spinning), with "what
   * will you have?" answered, or he would wait behind the bar for ever. alsoGrace: she fetches her glass from the bar if the
   * scene does not send her. Moderate (interrupts the current beat's staging). Experimental.
   */
  public static String askTripToMakeDrinks(final int drinkType, final boolean alsoGrace) {
    if (!validDrink(drinkType)) return "Drink type must be 5000..5021";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Ask Trip to make " + drinkName(drinkType), new ModTask() {
        public String run() {
          return askTripToMakeDrinks(drinkType, alsoGrace);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    if (ModScene.tonight()) {
      if (!ModScene.playing()) return "Not now: the evening is over";
      ModStage.order(drinkType);
      return "Trip is asked for drinks (" + drinkName(drinkType) + ")";
    }
    try {
      WorkingMemory tm = ModGame.charMemory(ModGame.TRIP);
      if (tm == null) return "Trip's memory not found";
      if (ModGame.tension() == 2f) return "Not now: at tension 2 Trip would wait behind the bar for ever. Use 'Give' or 'Place in front of me'";
      String[] decided = { "AmbInit_Fixdrinkopt()", "Amb_Fixdrinkopt()" };
      for (int i = 0; i < decided.length; i++) {
        ModAbl.post(ModGame.TRIP, "SucceedGoal(String)", new Object[] { decided[i] }, 0, false, 5000, "menu");
      }
      tm.addWME(new UserTestWME(3, drinkType, drinkType, 1));
      if (alsoGrace) graceFetches(0, 0);
      return "Asked Trip to make drinks (" + drinkName(drinkType) + ")" + (alsoGrace ? "; Grace fetches hers" : "");
    } catch (Throwable t) {
      return "Drink request failed: " + t;
    }
  }

  /** Looks every 2 s, for two minutes, whether her glass stands on the bar; when nobody has taken it twice in a row she is sent to get it. */
  private static void graceFetches(final int attempt, final int seen) {
    ModEngine.schedule("Grace's glass", new ModTask() {
      public String run() {
        int h = ModNative.holderOf(GRACE_DRINK);
        if (h == ModGame.GRACE) return "Grace has her glass";
        if (attempt >= 60) return "Failed: Grace's glass never came to the bar";
        Point3D p = ModNative.position(GRACE_DRINK);
        boolean there = h == -1 && p.y > 40f && ModStage.dist(p, new Point3D(BAR_SPOT_X, 0f, BAR_SPOT_Z)) < 90f;
        if (!there || seen < 2) {
          graceFetches(attempt + 1, there ? seen + 1 : 0);
          return null;
        }
        ModAbl.post(ModGame.GRACE, "StagingObjectPickup(int, int, int, int)",
            new Object[] { new Integer(60), new Integer(GRACE_DRINK), new Integer(0), new Integer(0) }, 0, true, 20000, "menu");
        return "Grace goes to get her glass";
      }
    }, 2000);
  }

  // ---------------------------------------------------------------- engine effects

  /** Opens/closes the front door; opener = character doing it (0 Grace, 1 Trip). */
  public static String door(final boolean open, final int opener) {
    if (!ModGame.validActor(opener)) return "Opener must be Grace (0) or Trip (1)";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(open ? "Open door" : "Close door", new ModTask() {
        public String run() {
          return door(open, opener);
        }
      });
    }
    try {
      if (!open && ModScene.tonight()) ModStage.doorShutByGuest(); // or Trip opens it again at once for a guest who waits outside
      ModNative.animEngineInfo(open ? 12 : 13, opener);
      return open ? "Front door opened" : "Front door closed";
    } catch (Throwable t) {
      return "Door failed: " + t;
    }
  }

  /** action 0 = start, 1 = stop; track 0..12 (MUSIC_TRACK_NAMES). */
  public static String music(final int action, final int track) {
    if (action != 0 && action != 1) return "Music action must be 0 (start) or 1 (stop)";
    if (track < 0 || track >= MUSIC_TRACK_NAMES.length) return "Track must be 0.." + (MUSIC_TRACK_NAMES.length - 1);
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue((action == 0 ? "Play " : "Stop ") + MUSIC_TRACK_NAMES[track], new ModTask() {
        public String run() {
          return music(action, track);
        }
      });
    }
    try {
      ModNative.music(action, track);
      return (action == 0 ? "Playing " : "Stopped ") + MUSIC_TRACK_NAMES[track];
    } catch (Throwable t) {
      return "Music failed: " + t;
    }
  }

  /** setAnimEngineInfo(15) - never used by the game: no sound effect and no recorded voice starts any more; music goes on, and so do the voices of the AI. */
  public static String mute(final boolean mute) {
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(mute ? "Mute" : "Unmute", new ModTask() {
        public String run() {
          return mute(mute);
        }
      });
    }
    try {
      ModNative.animEngineInfo(15, mute ? 1 : 0);
      muted = mute;
      return mute ? "The game's sounds are muted (not the music)" : "The game's sounds are back";
    } catch (Throwable t) {
      return "Mute failed: " + t;
    }
  }

  /**
   * The value for "no phone". A click on the answering machine makes the engine play its recorded voice by itself ("No new messages"), unless the
   * machine is busy: in a Remastered evening it is, with 9, which is nothing at all.
   */
  static int phoneOff() {
    return ModDialogTap.isBlocked() ? 9 : -1;
  }

  /** Phone/answering machine behaviour (setAnimEngineInfo 17, value -1..8; see phoneBehaviors()). */
  public static String phoneCall(final int behavior) {
    if (behavior < -1 || behavior > 8) return "Phone behaviour must be -1..8";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Phone: " + phoneName(behavior), new ModTask() {
        public String run() {
          return phoneCall(behavior);
        }
      });
    }
    // 1..8 are recorded voices (Trip's mother, Grace's father, the machine's own message); 0 only rings
    if (behavior > 0 && ModDialogTap.isBlocked()) return "Not played: the recordings of 2005 stay silent in a Remastered evening";
    try {
      ModNative.animEngineInfo(17, behavior == -1 ? phoneOff() : behavior);
      if (behavior == 0 && ModDialogTap.isBlocked()) {
        ModEngine.schedule("Phone", new ModTask() { // it has rung four times
          public String run() {
            ModNative.animEngineInfo(17, phoneOff());
            return null;
          }
        }, 20000);
      }
      return "Phone behaviour: " + phoneName(behavior);
    } catch (Throwable t) {
      return "Phone failed: " + t;
    }
  }

  public static String phoneName(int v) {
    PhoneBehavior[] p = phoneBehaviors();
    for (int i = 0; i < p.length; i++) if (p[i].value == v) return p[i].label;
    return "behaviour " + v;
  }

  public static final int SFX_BREAKING_GLASS = 20;
  public static final int SFX_BLENDER = 21;

  /** Plays one of the two engine sound effects that exist (20 breaking glass, 21 blender). */
  public static String soundEffect(final int which) {
    if (which != SFX_BREAKING_GLASS && which != SFX_BLENDER) return "Sound effect must be 20 (breaking glass) or 21 (blender)";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(which == 20 ? "Breaking glass SFX" : "Blender SFX", new ModTask() {
        public String run() {
          return soundEffect(which);
        }
      });
    }
    try {
      ModNative.animEngineInfo(which, -1);
      return which == 20 ? "Breaking glass sound" : "Blender sound";
    } catch (Throwable t) {
      return "SFX failed: " + t;
    }
  }

  /** RISKY: engine animation of Trip grabbing the player (cmd 10). Story logic is not informed. */
  public static String tripGrabsPlayer() {
    return engineRisky(10, "Trip grabs player");
  }

  /** RISKY: engine animation of Trip throwing the player out (cmd 11). May end the visible scene. */
  public static String tripThrowsPlayer() {
    return engineRisky(11, "Trip throws player out");
  }

  private static String engineRisky(final int cmd, final String what) {
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(what, new ModTask() {
        public String run() {
          return engineRisky(cmd, what);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      ModNative.animEngineInfo(cmd, 0);
      return what + " (engine animation only; story logic unaware)";
    } catch (Throwable t) {
      return what + " failed: " + t;
    }
  }

  /**
   * For a character stuck reaching for something: the game's own StopStaging (ends the current walk or reach) and arms back to
   * rest. (Clearing the character's copy of the player's clicks, which this did before, frees nobody: it only holds what was
   * clicked since the game last looked.) Moderate: a scene may send them again.
   */
  public static String letGo(final int charId) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Stop " + ModGame.charName(charId), new ModTask() {
        public String run() {
          return letGo(charId);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    if (ModAbl.post(charId, "StopStaging()", null, 0, false, 3000, "menu") == null) return "Not now: " + ModGame.charName(charId) + " takes no orders";
    ModAbl.post(charId, "DoLowerArms()", null, 0, false, 4000, "menu");
    return ModGame.charName(charId) + " stops and lowers the arms";
  }

  // ---------------------------------------------------------------- verification

  private static void scheduleVerify(final int id, final float x, final float y, final float z) {
    ModEngine.schedule("Verify " + label(id), new ModTask() {
      public String run() {
        Point3D p = ModNative.position(id);
        float dx = p.x - x, dy = p.y - y, dz = p.z - z;
        float d = (float) Math.sqrt(dx * dx + dy * dy + dz * dz);
        if (d < 3f) return label(id) + " verified at " + ModGame.fmtXYZ(p.x, p.y, p.z);
        return label(id) + " did NOT stick: now at " + ModGame.fmtXYZ(p.x, p.y, p.z) + " (off by " + ModGame.fmt(d) + ")";
      }
    }, 300);
  }

  /** expected = character id, or -1 for "nobody holds it". */
  private static void scheduleHoldVerify(final int objId, final int expected) {
    ModEngine.schedule("Verify " + label(objId), new ModTask() {
      public String run() {
        int h = ModNative.holderOf(objId);
        if (h == expected) {
          return expected < 0 ? label(objId) + " released" : label(objId) + " verified in " + ModGame.charName(h) + "'s hand";
        }
        return label(objId) + " NOT as expected: held by " + ModGame.charName(h) + " (expected "
            + (expected < 0 ? "nobody" : ModGame.charName(expected)) + ")";
      }
    }, expected < 0 ? 2000 : 400);
  }
}
