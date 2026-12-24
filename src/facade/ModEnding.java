package facade;

import facade.util.Point3D;

/**
 * How the evening ends (protocol message ENDING 0 kind text). Each kind is a short piece of staging, then the curtain:
 * the picture fades, the epilogue stands on screen long enough to read, and the engine ends the evening. The curtain
 * depends on none of the characters' behaviours, and the staging has a time limit, so every ending arrives there.
 */
final class ModEnding {
  private static final int G = ModGame.GRACE, T = ModGame.TRIP, P = ModGame.PLAYER;
  private static final int PRIO = 75;
  private static final float ANY = -666f;
  /** Music tracks (MusicDefs): what the 2005 endings used. */
  private static final int NOBODY_CHANGED = 10, ONE_LEAVES = 11, BEST = 12;

  private ModEnding() {}

  private static volatile boolean fade;

  static void start(final String kind, final String text) {
    fade = !kind.equals("party"); // the lights stay on
    Thread t = new Thread("FacadeMod-ending") {
      public void run() {
        run2(kind, text);
      }
    };
    t.setDaemon(true);
    t.start();
  }

  private static void run2(final String kind, String text) {
    try {
      for (int i = 0; i < 60 && ModStage.speaking(); i++) Thread.sleep(100); // the last line is heard to its end
      ModStage.ending();
      Thread stage = new Thread("FacadeMod-ending-stage") {
        public void run() {
          try {
            stage(kind);
          } catch (InterruptedException e) {
            ModLog.warn("ending", kind + ": took too long, the curtain falls");
          } catch (Throwable e) {
            ModLog.warn("ending", kind + ": " + e);
          }
        }
      };
      stage.setDaemon(true);
      stage.start();
      stage.join(kind.equals("throw_out") ? 42000 : 34000);
      if (stage.isAlive()) stage.interrupt();
    } catch (Throwable e) {
      ModLog.warn("ending", String.valueOf(e));
    }
    curtain(text);
  }

  /** Debug command: the staging only, then the evening goes on. */
  static String rehearse(final String kind) {
    Thread t = new Thread("FacadeMod-rehearsal") {
      public void run() {
        try {
          ModStage.ending();
          ModLog.info("ending", "rehearsal: " + kind);
          stage(kind);
        } catch (Throwable e) {
          ModLog.warn("ending", kind + ": " + e);
        }
        ModStage.goOn();
        ModLog.info("ending", "rehearsal over: " + kind);
      }
    };
    t.setDaemon(true);
    t.start();
    return "rehearsing " + kind;
  }

  private static void curtain(String text) {
    try {
      long read = text.length() == 0 ? 3000 : Math.max(6000, 60L * text.length());
      ModLog.info("ending", "curtain" + (fade ? "" : " (the lights stay on)") + ", epilogue for " + read + " ms");
      if (fade) ModNative.animEngineInfo(5, -1);
      if (text.length() > 0) ModSubtitles.epilogue(text, (int) read + 1500);
      Thread.sleep(3000);
      ModNative.animEngineInfo(4, 0); // no more walking or typing
      Thread.sleep(Math.max(500, read - 1200)); // the text has faded out by itself
    } catch (Throwable e) {
      ModLog.warn("ending", String.valueOf(e));
    }
    ModLog.info("ending", "the end");
    ModNative.animEngineInfo(19, -1); // saves the 2005 stageplay and shows the end menu
    try {
      Thread.sleep(20000);
    } catch (InterruptedException ignored) {
    }
    ModLog.warn("ending", "still here after 20 s: asking again");
    ModAbl.post(T, "EndExperience()", null, 90, false, 0, "end");
    ModNative.animEngineInfo(19, -1);
  }

  // ================================================================================================ the kinds

  private static void stage(String k) throws InterruptedException {
    Thread.sleep(150); // the cancelled walks and gestures have let go
    if (k.equals("throw_out")) throwOut();
    else if (k.equals("grace_leaves")) leaves(G, 3);
    else if (k.equals("trip_leaves")) leaves(T, 3);
    else if (k.equals("separate")) separate();
    else if (k.equals("grace_with_guest")) withGuest(G);
    else if (k.equals("trip_with_guest")) withGuest(T);
    else if (k.equals("all_out")) allOut();
    else if (k.equals("reconcile")) reconcile();
    else if (k.equals("dance")) dance();
    else if (k.equals("party")) party();
    else if (k.equals("alone")) alone();
    else if (k.equals("truth")) truth();
    else if (k.equals("player_leaves")) playerLeaves();
    else quietEnd();
  }

  /** The game's own scene; it would end the evening itself, so the rest of it is dropped once the guest is outside. */
  private static void throwOut() throws InterruptedException {
    ModAbl.Goal g = ModAbl.post(T, "gmT12L3_PushTooFar_Provocative_ThrowPlayerOutOfApartment()", null, 0, false, 45000, "end");
    mood(T, 2, 3);
    mood(G, 3, 2);
    face(G, P);
    gaze(G, 0, P);
    long seen = 0, end = now() + 40000;
    while (g != null && g.active() && now() < end) {
      Point3D p = ModStage.pos(P);
      if (seen == 0 && ModScene.outward(p.x, p.z) > 15f) seen = now();
      if (seen > 0 && now() - seen > 2600) break;
      Thread.sleep(100);
    }
    ModAbl.cancel(g);
    ModNative.music(0, ONE_LEAVES);
    Thread.sleep(1500);
  }

  private static void leaves(int ch, int walk) throws InterruptedException {
    int mate = 1 - ch;
    mood(ch, 2, 2);
    ModNative.music(0, ONE_LEAVES);
    gaze(mate, 0, ch);
    openDoor(ch, walk);
    ModAbl.Goal g = walk(ch, -290f, 428f, 218f, walk);
    walkFacing(mate, -80f, 15f, ModWorld.FRONT_DOOR, 0); // goes after, and stops
    until(g, 3800);
    ModNative.animEngineInfo(13, ch); // the door falls shut behind them
    Thread.sleep(1600);
    mood(mate, 4, 2);
    gaze(mate, 0, mate);
    Thread.sleep(2600);
    gaze(mate, 0, P);
    face(mate, P);
    Thread.sleep(2200);
  }

  private static void separate() throws InterruptedException {
    mood(G, 4, 2);
    mood(T, 4, 2);
    ModNative.music(0, ONE_LEAVES);
    face(T, G);
    gaze(T, 0, G);
    gaze(G, 0, T);
    Thread.sleep(1800); // a last look
    walk(T, -10f, 271f, ANY, 2);
    openDoor(G, 2);
    ModAbl.Goal g = walk(G, -290f, 428f, 218f, 2);
    until(g, 6000);
    ModNative.animEngineInfo(13, G);
    Thread.sleep(2500);
  }

  /** One of them goes with the guest: waits in the corridor, and the other one is left standing there. */
  private static void withGuest(int ch) throws InterruptedException {
    int mate = 1 - ch;
    mood(ch, 1, 1);
    mood(mate, 4, 1);
    ModNative.music(0, ONE_LEAVES);
    gaze(mate, 0, ch);
    openDoor(ch, 0);
    ModAbl.Goal g = walkFacing(ch, -225f, 212f, P, 0);
    walkFacing(mate, -52f, 36f, ModWorld.FRONT_DOOR, 2);
    until(g, 7000);
    gaze(ch, 0, P);
    base(ch, 1);
    gaze(mate, 0, ch);
    wave(ch);
    boolean came = waitForGuest(13000);
    if (came) {
      face(ch, P);
      Thread.sleep(2200);
    }
    gaze(mate, 0, mate);
    Thread.sleep(1500);
  }

  private static void allOut() throws InterruptedException {
    mood(G, 1, 1);
    mood(T, 1, 1);
    ModNative.music(0, BEST);
    gaze(G, 0, T);
    openDoor(T, 1);
    ModAbl.Goal t = walkFacing(T, -248f, 214f, P, 0);
    Thread.sleep(700);
    ModAbl.Goal g = walkFacing(G, -206f, 236f, P, 0);
    until(t, 6500);
    until(g, 5000);
    gaze(T, 0, P);
    gaze(G, 0, P);
    base(T, 1);
    base(G, 1);
    wave(T);
    waitForGuest(13000);
    gaze(G, 0, T);
    Thread.sleep(2500);
  }

  private static void reconcile() throws InterruptedException {
    ModNative.music(0, BEST);
    mood(G, 4, 1);
    mood(T, 4, 1);
    Point3D[] p = pair(140f, 19f);
    together(p, 0);
    gaze(G, 0, G);
    gaze(T, 0, T);
    Thread.sleep(1500);
    gaze(T, 0, G);
    gesture(T, 0, 69);
    Thread.sleep(1200);
    gaze(G, 0, T);
    mood(G, 1, 1);
    mood(T, 1, 1);
    base(G, 1);
    base(T, 1);
    Thread.sleep(3500);
    lower(T);
    gaze(G, 0, P);
    Thread.sleep(700);
    gaze(T, 0, P);
    Thread.sleep(2500);
  }

  private static void dance() throws InterruptedException {
    ModNative.music(0, BEST);
    mood(G, 1, 1);
    mood(T, 1, 1);
    Point3D[] p = pair(150f, 17f);
    together(p, 0);
    base(G, 1);
    base(T, 1);
    gesture(T, 0, 69);
    gesture(G, 1, 134);
    later(T, 1, 75);
    later(G, 0, 129);
    Point3D c = new Point3D((p[G].x + p[T].x) / 2f, 0f, (p[G].z + p[T].z) / 2f);
    float a = ModStage.yawTo(c, p[T]);
    for (int i = 0; i < 7; i++) { // a slow turn around each other
      a += 38f;
      Point3D t = at(c, a, 17f), g = at(c, a + 180f, 17f);
      ModAbl.Goal x = walk(T, t.x, t.z, a + 180f, 2), y = walk(G, g.x, g.z, a, 2);
      until(x, 3200);
      until(y, 1200);
      gaze(T, 0, G);
      gaze(G, 0, T);
      Thread.sleep(500);
    }
  }

  private static void party() throws InterruptedException {
    mood(G, 1, 2);
    mood(T, 1, 2);
    glass(G);
    glass(T);
    Point3D[] p = pair(105f, 42f);
    ModAbl.Goal g = walkFacing(G, p[G].x, p[G].z, P, 0), t = walkFacing(T, p[T].x, p[T].z, P, 0);
    until(g, 9000);
    until(t, 5000);
    gaze(G, 0, P);
    gaze(T, 0, P);
    base(G, 1);
    base(T, 1);
    Thread.sleep(600);
    gesture(T, 1, 188); // glasses up
    Thread.sleep(400);
    gesture(G, 0, 58);
    Thread.sleep(1800);
    gesture(T, 1, 192);
    gesture(G, 0, 62);
    gaze(G, 0, T);
    Thread.sleep(2600);
    gesture(T, 1, 185);
    gesture(G, 0, 55);
    gaze(G, 0, P);
    gaze(T, 0, G);
    Thread.sleep(1500);
  }

  /** Both turn away, from each other and from the guest. Nobody moves any more. */
  private static void alone() throws InterruptedException {
    ModNative.music(0, NOBODY_CHANGED);
    mood(G, 4, 2);
    mood(T, 4, 2);
    Point3D pl = ModStage.pos(P);
    for (int i = 0; i < 2; i++) {
      int c = i == 0 ? T : G;
      Point3D me = ModStage.pos(c);
      float a = ModStage.yawTo(me, pl), b = ModStage.yawTo(me, ModStage.pos(1 - c)), best = a + 180f, score = -1f;
      for (float y = 0f; y < 360f; y += 15f) {
        float s = Math.min(ModStage.angleDiff(y, a), ModStage.angleDiff(y, b));
        if (s > score) {
          score = s;
          best = y;
        }
      }
      goal(c, "DoLowerArms()", null, false, 4000);
      goal(c, "StagingFace(int, float)", new Object[] { I(PRIO), new Float(best) }, true, 6000);
      gaze(c, 0, -1);
      Thread.sleep(1700);
    }
    Thread.sleep(1000);
    gaze(G, 0, G);
    gaze(T, 0, T);
    Thread.sleep(4500);
  }

  /** It has been said: they stand apart, look at each other, then at the one who heard it. */
  private static void truth() throws InterruptedException {
    ModNative.music(0, NOBODY_CHANGED);
    mood(G, 3, 1);
    mood(T, 4, 1);
    Point3D[] p = pair(150f, 55f);
    together(p, 2);
    base(G, 5);
    base(T, 5);
    Thread.sleep(2800);
    gaze(T, 0, T);
    Thread.sleep(1600);
    gaze(G, 0, P);
    face(G, P);
    Thread.sleep(1500);
    gaze(T, 0, P);
    face(T, P);
    Thread.sleep(3000);
  }

  /** Nothing is decided: each goes to a corner of their own. */
  private static void quietEnd() throws InterruptedException {
    ModNative.music(0, NOBODY_CHANGED);
    gaze(G, 0, P);
    gaze(T, 0, P);
    Thread.sleep(1500);
    Point3D w = ModStage.pos(46), i = ModStage.pos(34);
    float wy = ModStage.yawTo(w, new Point3D(0f, 0f, -193f)), iy = ModStage.yawTo(i, new Point3D(0f, 0f, -193f));
    Point3D a = ModStage.inside(at(w, wy, 95f)), b = ModStage.inside(at(i, iy, 90f));
    ModAbl.Goal g = walkFacing(G, a.x, a.z, 46, 2);
    Thread.sleep(1200);
    ModAbl.Goal t = walkFacing(T, b.x, b.z, 34, 2);
    until(g, 9000);
    until(t, 4000);
    Thread.sleep(2500);
  }

  /** The guest is on the way out: they come to the door and look after them; then it closes. */
  private static void playerLeaves() throws InterruptedException {
    ModNative.music(0, NOBODY_CHANGED);
    mood(G, 4, 1);
    mood(T, 4, 1);
    base(G, 5);
    base(T, 5);
    gaze(G, 0, P);
    gaze(T, 0, P);
    if (ModStage.doorShut()) {
      ModNative.animEngineInfo(12, T);
      Thread.sleep(500);
    }
    ModAbl.Goal t = walkFacing(T, -202f, 151f, P, 0);
    Thread.sleep(500);
    ModAbl.Goal g = walkFacing(G, -139f, 124f, P, 0);
    until(t, 9000);
    until(g, 4000);
    face(T, P);
    wave(T);
    Thread.sleep(3500);
    gaze(T, 0, G);
    gaze(G, 0, T);
    Thread.sleep(2500);
  }

  // ================================================================================================ pieces

  /** Opens the front door, with the engine's help when the arm is not free (a glass) or the way is blocked. */
  private static void openDoor(int ch, int walk) throws InterruptedException {
    if (!ModStage.doorShut()) return;
    ModAbl.Goal g = goal(ch, "StagingOpenDoor(int, int, int)", new Object[] { I(PRIO), I(47), I(walk) }, true, 12000);
    long end = now() + 10000;
    while (g != null && g.active() && ModStage.doorShut() && now() < end) Thread.sleep(50);
    if (ModStage.doorShut()) {
      ModLog.info("ending", "the engine opens the front door");
      ModNative.animEngineInfo(12, ch);
    }
    for (int i = 0; i < 40 && ModNative.rotation(ModWorld.FRONT_DOOR).y > -20f; i++) Thread.sleep(50);
    ModAbl.cancel(g);
    gesture(ch, 1, ch == G ? 98 : 64); // the arm that opened it
    Thread.sleep(100);
  }

  /** Waits until the guest has come out into the corridor. */
  private static boolean waitForGuest(long ms) throws InterruptedException {
    long end = now() + ms;
    while (now() < end) {
      Point3D p = ModStage.pos(P);
      if (p.x < -120f && ModScene.outward(p.x, p.z) > 12f) return true;
      Thread.sleep(100);
    }
    return false;
  }

  /**
   * Two free places next to each other in front of the guest, this far away and with half this gap to the middle
   * (index = character). Looks around when there is no room straight ahead, and nearer when the room is small.
   */
  private static Point3D[] pair(float d, float half) {
    Point3D pl = ModStage.pos(P), gr = ModStage.pos(G), tr = ModStage.pos(T);
    float yaw = ModNative.rotation(P).y;
    float[] offs = { 0f, 20f, -20f, 45f, -45f, 80f, -80f, 120f, -120f, 180f };
    for (int near = 0; near < 3; near++) {
      for (int i = 0; i < offs.length; i++) {
        float y = yaw + offs[i], dd = d - near * 30f;
        Point3D a = at(at(pl, y, dd), y + 90f, half), b = at(at(pl, y, dd), y - 90f, half);
        if (!roomy(a) || !roomy(b)) continue;
        boolean straight = ModStage.dist(gr, a) + ModStage.dist(tr, b) <= ModStage.dist(gr, b) + ModStage.dist(tr, a);
        return straight ? new Point3D[] { a, b } : new Point3D[] { b, a };
      }
    }
    return new Point3D[] { new Point3D(half - 20f, 0f, -193f), new Point3D(-half - 20f, 0f, -193f) }; // the middle of the room
  }

  private static boolean roomy(Point3D p) {
    Point3D q = ModStage.inside(new Point3D(p.x, 0f, p.z));
    return Math.abs(p.x - q.x) + Math.abs(p.z - q.z) < 4f;
  }

  /** Both walk to their place and turn to each other. */
  private static void together(Point3D[] p, int walk) throws InterruptedException {
    gaze(G, 0, T);
    gaze(T, 0, G);
    ModAbl.Goal g = walk(G, p[G].x, p[G].z, ModStage.yawTo(p[G], p[T]), walk);
    ModAbl.Goal t = walk(T, p[T].x, p[T].z, ModStage.yawTo(p[T], p[G]), walk);
    until(g, 10000);
    until(t, 5000);
    gaze(G, 0, T);
    gaze(T, 0, G);
  }

  /** "Come on": an open arm for a moment. */
  private static void wave(int ch) throws InterruptedException {
    gesture(ch, 0, ch == G ? 77 : 48);
    Thread.sleep(2200);
    lower(ch);
  }

  private static void lower(int ch) {
    if (ch < 0) return;
    gesture(ch, 0, ch == G ? 98 : 64);
  }

  /** Puts their own glass into their hand if they have none. */
  private static void glass(int ch) throws InterruptedException {
    int o = ch == G ? ModWorld.GRACE_DRINK : ModWorld.TRIP_DRINK;
    if (ModNative.holderOf(o) != ch) {
      ModNative.animEngineInfo(ch == G ? 9 : 8, ch == G ? 5000 : 5017);
      // only a pick-up gesture makes a glass visible that has not been out yet; it works anywhere
      ModAbl.Goal g = ch == G ? goal(ch, "DoPickupObjGesture_ArmL(int, int, int)", new Object[] { I(PRIO), I(52), I(o) }, false, 4000)
          : goal(ch, "DoPickupObjGesture_ArmsBoth(int, int, int, int)", new Object[] { I(PRIO), I(156), I(-1), I(o) }, false, 4000);
      until(g, 3000);
      lower(ch == G ? -1 : ch);
    }
    goal(ch, "DoGesture(int, int, int, boolean)", new Object[] { I(PRIO), I(ch == G ? 0 : 1), I(ch == G ? 55 : 185), new Boolean(false) }, false, 4000);
  }

  private static void later(int ch, int part, int script) throws InterruptedException {
    Thread.sleep(80);
    gesture(ch, part, script);
  }

  private static long now() {
    return System.currentTimeMillis();
  }

  private static Integer I(int v) {
    return new Integer(v);
  }

  private static ModAbl.Goal goal(int ch, String sig, Object[] a, boolean staging, long maxMs) {
    return ModAbl.post(ch, sig, a, 0, staging, maxMs, "end");
  }

  private static final ModAbl.Goal[] legs = new ModAbl.Goal[2];

  private static ModAbl.Goal leg(int ch, String sig, Object[] a, long maxMs) {
    ModAbl.cancel(legs[ch]);
    return legs[ch] = goal(ch, sig, a, true, maxMs);
  }

  private static ModAbl.Goal walk(int ch, float x, float z, float yaw, int type) {
    return leg(ch, "StagingWalkToPoint(int, Point3D, float, int)", new Object[] { I(PRIO), new Point3D(x, -5f, z), new Float(yaw), I(type) }, 20000);
  }

  private static ModAbl.Goal walkFacing(int ch, float x, float z, int sprite, int type) {
    return leg(ch, "StagingWalkToPoint(int, Point3D, int, int)", new Object[] { I(PRIO), new Point3D(x, -5f, z), I(sprite), I(type) }, 20000);
  }

  private static ModAbl.Goal face(int ch, int sprite) {
    return leg(ch, "StagingFace(int, int)", new Object[] { I(PRIO), I(sprite) }, 5000);
  }

  private static void gesture(int ch, int part, int script) {
    goal(ch, "DoGesture(int, int, int, boolean)", new Object[] { I(PRIO), I(part), I(script), new Boolean(script >= 0 && !drinking(ch, script)) }, false, 4000);
  }

  private static boolean drinking(int ch, int s) {
    return ch == G ? s >= 55 && s <= 66 : s >= 185 && s <= 196;
  }

  private static void gaze(int ch, int type, int target) {
    goal(ch, "DoGaze(int, int, int)", new Object[] { I(PRIO), I(type), I(target) }, false, 3000);
  }

  private static void base(int ch, int face) {
    goal(ch, "DoFullExpressionBase(int, int)", new Object[] { I(PRIO), I(face) }, false, 3000);
  }

  private static void mood(int ch, int type, int strength) {
    ModStage.mood(ch, type, strength, 60f);
  }

  private static void until(ModAbl.Goal g, long ms) throws InterruptedException {
    long end = now() + ms;
    while (g != null && g.active() && now() < end) Thread.sleep(50);
  }

  private static Point3D at(Point3D p, float yaw, float d) {
    double r = Math.toRadians(yaw - 90.0);
    return new Point3D((float) (p.x + d * Math.cos(r)), 0f, (float) (p.z + d * Math.sin(r)));
  }
}
