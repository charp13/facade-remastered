package facade;

import java.util.StringTokenizer;

import facade.nativeinterface.NativeAnimationInterface;
import facade.util.ObjectActivationSensePacket;
import facade.util.Point3D;

/**
 * Remaster mode (notes/remaster_spec.md): takes the evening away from the 2005 script and connects the game to the
 * sidecar's story engine. Reports what the player does (EV), plays what the engine sends (ModStage) and stages endings.
 */
public final class ModScene {
  static final int OFF = 0, WAITING = 1, TAKING_OVER = 2, LIVE = 3, ENDING = 4, FAILED = 5;
  private static final String[] STATE_NAMES = { "off", "waiting for the player", "taking over", "live", "ending", "failed" };

  private ModScene() {}

  private static volatile int state = OFF;
  private static volatile String engineState = "", stateLine = "", note = "";
  private static volatile String loading = ""; // what the helper is doing before the evening
  private static volatile boolean fresh; // tonight's story is invented while the game loads
  private static volatile String playerName = "", playerGender = "";
  private static volatile int gestureName = -1, gestureGender;
  private static volatile boolean typing, entered;
  private static volatile long typedAt;
  private static Thread thread;
  private static long takeoverAt, nameAt, lastNotice, lastPosAt;
  private static boolean abortPosted, quiet;
  private static String lastPos = "";
  private static int lastGlasses;

  // ------------------------------------------------------------------------------------------------ status

  /** remaster | enhanced | classic. Older settings files have no ai.mode: AI on meant the hybrid. */
  public static String mode() {
    String m = ModSettings.get("ai.mode", "").trim();
    if (m.length() == 0) return ModSettings.getBool(ModSettings.AI_ENABLED, false) ? "enhanced" : "classic";
    return m;
  }

  private static volatile Boolean tonight;

  /** This evening is a Remastered one (never without the mod, in safe mode). Decided once, when the game starts: the menu in the game sets the mode of the next evening. */
  static boolean tonight() {
    Boolean t = tonight;
    if (t == null) tonight = t = !ModTextHook.safe() && "remaster".equals(mode()) && ModSettings.getBool(ModSettings.AI_ENABLED, false) ? Boolean.TRUE : Boolean.FALSE;
    return t.booleanValue();
  }

  public static boolean remaster() {
    return tonight() && ModAi.isEnabled();
  }

  /** The story engine owns the evening: player text no longer goes to the 2005 language parser. */
  static boolean owns() {
    return state == TAKING_OVER || state == LIVE || state == ENDING;
  }

  /** The evening runs: somebody listens to what the guest types, and Grace and Trip take directions. */
  static boolean playing() {
    return state == LIVE;
  }

  public static String stateText() {
    return STATE_NAMES[state] + (engineState.length() > 0 ? " (" + engineState + ")" : "");
  }

  /** Remastered was chosen and could not start; there is no evening until the game is started again. */
  static boolean failed() {
    return state == FAILED && tonight();
  }

  /** Latest "act=.. tension=.. grace=.. trip=.. bond=.. title=.." line. */
  public static String storyState() {
    return stateLine;
  }

  public static String directorNote() {
    return note;
  }

  // ------------------------------------------------------------------------------------------------ lifecycle

  /** Called when the game starts, before the AI helper does. The 2005 scenes have no voices tonight, so none of them may begin either. */
  static synchronized void prepare() {
    if (!tonight() || state != OFF) return;
    ModLog.info("scene", "A Remastered evening: the recordings of 2005 stay silent");
    state = WAITING;
    thread = new Thread("FacadeMod-scene") {
      public void run() {
        loop();
      }
    };
    thread.setDaemon(true);
    thread.start();
  }

  /** Called when the AI helper has been configured (ModAi loop). */
  static synchronized void helperReady() {
    if (!remaster()) return;
    if (state == ENDING || state == FAILED) return;
    boolean again = owns();
    if (again) {
      ModLog.warn("scene", "The AI helper restarted in the middle of the evening");
      resync = true; // the new story engine knows nothing yet: tell it again where everybody is once it is ready
    } else {
      state = WAITING;
    }
    lost = false;
    engineState = "loading";
    ModStage.start(new ModStage.Listener() {
      public void cue(int cue, String st) {
        send("CUE " + cue + " {\"st\":\"" + st + "\"}");
      }

      public void start(int cue, float pan, float dist, boolean shut) {
        send("CUE " + cue + " {\"st\":\"start\",\"pan\":" + Math.round(pan * 100f) / 100f + ",\"dist\":" + Math.round(dist) + ",\"shut\":" + shut + "}");
      }

      public void acted(int act, boolean ok) {
        send("ACTED " + act + " {\"st\":\"" + (ok ? "done" : "fail") + "\"}");
      }
    });
    ModLlmBridge.Json j = new ModLlmBridge.Json().obj();
    j.kv("op", "start").kv("player", playerName).kv("gender", playerGender);
    String story = ModSettings.get("ai.story", "random").trim(), idea = ModSettings.get("ai.story.idea", "").trim();
    fresh = story.equals("fresh");
    j.kv("story", story).kv("length", ModSettings.get("ai.length", "normal"));
    if (fresh && idea.length() > 0) j.kv("idea", idea.length() > 300 ? idea.substring(0, 300) : idea);
    j.kv("seed", System.currentTimeMillis() % 1000000000L).kv("content", ModSettings.get("ai.content", "mature"));
    if (again) j.kv("resume", true);
    send("SCENE 0 " + j.end());
  }

  private static void loop() {
    while (true) {
      try {
        Thread.sleep(150);
        tick(System.currentTimeMillis());
      } catch (Throwable t) {
        ModLog.warn("scene", "scene loop: " + t);
        try {
          Thread.sleep(1000);
        } catch (InterruptedException ignored) {
        }
      }
    }
  }

  static void helperGone() {
    if (state == OFF) return;
    engineState = "AI helper stopped";
    ask(""); // the next one asks again if it has to
    ModStage.cut(); // nobody waits for these lines any more
    if (owns() && state != ENDING) ModSubtitles.notice("The AI helper stopped. Restarting it...", 6000);
  }

  /** The helper will not come back (it could not start, or it died too often). */
  static void helperLost(String why) {
    if (!remaster() || lost || state == ENDING || state == FAILED) return;
    lost = true;
    engineState = "error: " + why;
    ModLog.warn("scene", "The AI helper is gone for good: " + why);
    ask("");
    if (owns()) {
      ModSubtitles.notice("The AI has stopped, so Grace and Trip have nothing more to say tonight. Leave with the elevator, or close the game.", 30000);
    } // WAITING: tick() tells the player as soon as there is a picture
  }

  private static volatile boolean lost, resync;

  /** The restarted story engine is ready: the evening goes on from here. */
  private static void resync() {
    resync = false;
    if (state != LIVE) return; // still taking over: begin is sent when that is done
    ModLog.info("scene", "The story engine is back; telling it where everybody is");
    lastPos = "";
    lastGlasses = 0;
    sitting = false;
    event(ev("begin").kv("resume", true));
    if (entered) event(ev("entered").kv("resume", true));
  }

  /** Stage thread: Trip stands in front of the guest and holds out the glass. */
  static void offer() {
    event(ev("offer"));
  }

  /** Stage thread: the guest's glass has been filled again. */
  static void refilled() {
    event(ev("drinks").kv("ok", true));
  }

  /** Stage thread: the guest did not take the new glass (or has something else in the hand): it stands on the bar. */
  static void onTheBar() {
    event(ev("drinks").kv("ok", true).kv("bar", true));
  }

  /** Stage thread: Trip could not make the drinks; the story engine decides whether he tries again. */
  static void noDrinks(String why) {
    event(ev("drinks").kv("ok", false).kv("why", why));
  }

  private static boolean send(String line) {
    ModLlmBridge b = ModAi.bridge();
    return b != null && b.send(line);
  }

  /** Any thread: hands an event to the AI loop, which writes it to the sidecar in order. */
  private static void event(ModLlmBridge.Json j) {
    if (state != LIVE && state != TAKING_OVER) return;
    final String line = "EV 0 " + j.end();
    ModAi.post(new Runnable() {
      public void run() {
        send(line);
      }
    });
  }

  private static ModLlmBridge.Json ev(String t) {
    return new ModLlmBridge.Json().obj().kv("t", t);
  }

  private static void tick(long now) {
    if (state == OFF) return;
    if (state == FAILED) { // nothing else happens tonight: it stays on the picture
      if (now - lastNotice > 100000) {
        lastNotice = now;
        ModSubtitles.notice(failure, 110000);
      }
      return;
    }
    if (playerName.length() == 0) readPlayer(now);
    else if (state != ENDING) clicks();
    if (state == WAITING) {
      if (playerName.length() > 0 && !quiet && ModGame.dm() != null) {
        quiet = true; // no next 2005 scene while the AI gets ready
        ModLog.info("scene", ModStory.dropBeats(1));
      }
      if (playerName.length() > 0 && lost) {
        fail(engineState.startsWith("error: ") ? engineState.substring(7) : engineState);
        return;
      }
      if (playerName.length() > 0 && now - nameAt > (fresh ? 480000 : 300000)) { // a new story is written first; a busy online writer takes its time
        fail("it took too long to start");
        return;
      }
      if (playerName.length() == 0 || now - nameAt < 2500 || ModGame.dm() == null || !ModAbl.ready()) return;
      if (!"ready".equals(engineState)) {
        if (engineState.startsWith("error")) {
          fail(engineState);
        } else if (now - lastNotice > 4000 && now - nameAt > 5000) {
          lastNotice = now;
          ModSubtitles.notice(loading.startsWith("waiting for ") ? loading.substring(12) + " is slow to answer right now. Still waiting..."
              : loading.startsWith("writing") ? "Tonight's story is being written. This takes a moment..." : "Grace and Trip are getting ready...", 4500);
        }
        return;
      }
      state = TAKING_OVER;
      takeoverAt = now;
      abortPosted = false;
      ModLog.info("scene", "The story engine takes over the evening");
      ModLog.info("scene", ModStory.dropBeats(0));
      return;
    }
    if (state == TAKING_OVER) {
      takeOver(now);
      return;
    }
    if (state != LIVE) return;
    if (typing && now - typedAt > 1600) {
      typing = false;
      event(ev("typing").kv("on", false));
    }
    door(now);
    if (now - lastPosAt > 500) {
      lastPosAt = now;
      position();
    }
  }

  private static void takeOver(long now) {
    if (ModGame.activeBeat() != null) {
      // The opening scene starts about 7 s after the name was chosen; an abort before that is lost. Its first
      // (suppressed) line proves that it runs. If the abort fails, the silent scene still ends by itself.
      if (!abortPosted && ModDialogTap.blockedCount() > 0) {
        abortPosted = true;
        ModAbl.onThread(ModGame.TRIP, new Runnable() {
          public void run() { // AbortTheBeat asserts (and would end the game) without an active beat
            if (ModGame.activeBeat() != null) {
              ModAbl.post(ModGame.TRIP, "AbortTheBeat(int)", new Object[] { new Integer(0) }, 90, false, 10000, "stopBeat");
            }
          }
        });
      } else if (now - takeoverAt > 60000) {
        fail("the original scene could not be stopped");
      }
      return;
    }
    if (now - takeoverAt < 600) return;
    ModGame.markLive();
    ModLog.info("scene", ModStory.clearReactionContexts());
    String[] amb = { "AmbInit_MetaCommentary()", "AmbInit_Dreamrec_Start()", "AmbInit_Eightball_Start()", "AmbInit_Fixdrinkopt()" };
    for (int i = 0; i < amb.length; i++) {
      ModAbl.post(ModGame.TRIP, "SucceedGoal(String)", new Object[] { amb[i] }, 0, false, 5000, "quiet");
    }
    // The 2005 reactions to what the guest does stay quiet (nothing they say could be heard, but they would cost Trip
    // five seconds each and move the affinity), and so do the two that change the music with tension and affinity.
    ModAbl.post(ModGame.TRIP, "SetDAHandlersActive(boolean)", new Object[] { new Boolean(false) }, 0, false, 5000, "quiet");
    String[] music = { "WaitForMusicChangeAtTension1b()", "WaitForMusicChangeAtTension2()" };
    for (int i = 0; i < music.length; i++) {
      ModAbl.post(ModGame.TRIP, "SucceedGoal(String)", new Object[] { music[i] }, 0, false, 5000, "quiet");
    }
    Point3D pl = ModNative.position(ModGame.PLAYER);
    if (zoneOf(pl.x, pl.z).equals("outside")) { // both just inside the door, facing each other
      Point3D t = new Point3D(-112f, 0f, 62f), g = new Point3D(-52f, 0f, 36f);
      ModNative.setPosition(ModGame.TRIP, t.x, -5f, t.z);
      ModNative.setPosition(ModGame.GRACE, g.x, -5f, g.z);
      ModNative.setYaw(ModGame.TRIP, ModStage.yawTo(t, g));
      ModNative.setYaw(ModGame.GRACE, ModStage.yawTo(g, t));
    }
    ModNative.animEngineInfo(4, 1); // the player may move and type
    ModNative.animEngineInfo(17, ModWorld.phoneOff());
    titleCard();
    state = LIVE;
    liveAt = now;
    ModStage.setAuto(true);
    event(ev("begin"));
    ask(question); // it could not be answered before
  }

  private static boolean titled;

  /** Tonight's title, once, over the picture of the corridor; nothing when it comes too late for that. */
  private static void titleCard() {
    int i = (" " + stateLine).indexOf(" title=");
    if (titled || entered || i < 0) return;
    String t = stateLine.substring(i + 6).trim();
    if (t.length() == 0) return;
    titled = true;
    ModLog.info("scene", "Tonight: " + t);
    ModSubtitles.title(t);
  }

  private static volatile String question = "";

  /** The story engine cannot go on without a decision, or ("") has one. Shown from the moment the player can type. */
  private static synchronized void ask(String text) {
    boolean over = state == ENDING || state == FAILED;
    question = over ? "" : text;
    if (over || state == LIVE || text.length() == 0) ModSubtitles.ask(question);
  }

  /** What the player reads when Remastered cannot start: what failed, and where to choose somebody else. */
  private static String notStarted(String why) {
    if (why.startsWith("error: ")) why = why.substring(7);
    if (why.startsWith("it ")) why = "the AI helper" + why.substring(2);
    while (why.endsWith(".")) why = why.substring(0, why.length() - 1);
    return "Remastered could not start: " + why + ". Close the game (Alt+F4), then try again or choose somebody else in the launcher.";
  }

  private static String failure = "";

  /** There is no evening. The door stays shut and nobody speaks: the voices of 2005 are no stand-in for the ones the player chose. */
  private static void fail(String why) {
    state = FAILED;
    if (!quiet) ModLog.info("scene", ModStory.dropBeats(1));
    ModLog.warn("scene", "Remaster mode unavailable: " + why + ". Restart the game.");
    ask("");
    failure = notStarted(why);
    lastNotice = 0; // tick() shows it
  }

  private static void readPlayer(long now) {
    int idx = gestureName;
    if (idx < 0) return; // the engine has not reported the chosen name yet
    playerGender = gestureGender == 1 ? "female" : "male";
    playerName = ModNames.get(idx);
    nameAt = now;
    ModLog.info("scene", "Tonight's guest: " + playerName + " (" + playerGender + ")");
    send("SCENE 0 " + new ModLlmBridge.Json().obj().kv("op", "player").kv("player", playerName).kv("gender", playerGender).end());
  }

  // ------------------------------------------------------------------------------------------------ what the player does

  /** Zones of the apartment. The front door is near (-173, 136); outwards is world yaw 218. */
  /** How far outside the front door a point is (negative = inside). */
  static float outward(float x, float z) {
    return (x + 173f) * -0.616f + (z - 136f) * 0.788f;
  }

  static String zoneOf(float x, float z) {
    float out = outward(x, z);
    if (x < -120f && out > 0f) return "outside";
    if (z > 95f && x > -110f) return "kitchen";
    if (x < -95f && z > 20f) return "door";
    if (x < -95f && z < -60f && z > -190f) return "bar";
    return "living";
  }

  private static void position() {
    Point3D p = ModNative.position(ModGame.PLAYER);
    float yaw = ModNative.rotation(ModGame.PLAYER).y;
    String zone = zoneOf(p.x, p.z);
    Point3D g = ModNative.position(ModGame.GRACE), t = ModNative.position(ModGame.TRIP);
    boolean ng = ModStage.dist(p, g) < 110f, nt = ModStage.dist(p, t) < 110f;
    String near = ng && nt ? "both" : ng ? "grace" : nt ? "trip" : "none";
    float ag = ModStage.angleDiff(yaw, ModStage.yawTo(p, g)), at = ModStage.angleDiff(yaw, ModStage.yawTo(p, t));
    String looking = Math.min(ag, at) > 32f ? "away" : ag < at ? "grace" : "trip";
    if (!entered && !zone.equals("outside")) {
      entered = true;
      event(ev("entered"));
    }
    boolean sits = p.y < 85f; // eyes at 97 standing, 73 on the couch
    if (sits != sitting) {
      sitting = sits;
      event(ev("posture").kv("sit", sits));
    }
    int glasses = (ModNative.holderOf(ModWorld.PLAYER_DRINK) == ModGame.PLAYER ? 1 : 0) + (ModNative.holderOf(ModWorld.TRIP_DRINK) == ModGame.TRIP ? 2 : 0)
        + (ModNative.holderOf(ModWorld.GRACE_DRINK) == ModGame.GRACE ? 4 : 0);
    if (glasses != lastGlasses) { // so that nobody talks about drinks that do not exist
      lastGlasses = glasses;
      event(ev("glasses").kv("guest", (glasses & 1) != 0).kv("trip", (glasses & 2) != 0).kv("grace", (glasses & 4) != 0));
    }
    String zg = zoneOf(g.x, g.z), zt = zoneOf(t.x, t.z); // so that nobody speaks as if somebody were in another room
    String key = zone + near + looking + zg + zt;
    if (!key.equals(lastPos)) {
      lastPos = key;
      event(ev("pos").kv("zone", zone).kv("near", near).kv("looking", looking).kv("grace", zg).kv("trip", zt));
    }
  }

  /** NLU thread. True = the line belongs to the story engine; the 2005 parser must not see it. */
  static boolean onText(String text) {
    if (!owns()) return false;
    typing = false;
    ModLog.info("scene", "PLAYER: " + text);
    event(ev("say").kv("text", text));
    return true;
  }

  static void onTyping() {
    typedAt = System.currentTimeMillis();
    if (state != LIVE || typing) return;
    typing = true;
    ModStage.lookAtPlayer();
    event(ev("typing").kv("on", true));
  }

  /** Sensor tap (Trip's thread): 1 comfort, 2 hug, 3 kiss, 4 throw drink, 5 name chosen (object = index, param = gender). */
  public static void onPlayerGesture(int gesture, int object, int param) {
    if (gesture == 5) {
      gestureGender = param;
      gestureName = object;
      return;
    }
    String g = gesture == 1 ? "comfort" : gesture == 2 ? "hug" : gesture == 3 ? "kiss" : gesture == 4 ? "throw_drink" : null;
    if (g != null) event(ev("gesture").kv("g", g).kv("to", object == 0 ? "grace" : object == 1 ? "trip" : "none"));
  }

  /** Sensor tap. Returns false to hide the activation from the game (the elevator would end it at once). */
  public static boolean onObject(int object, int activation, int activator) {
    if (lost) return true; // without the AI only the game itself can end the evening
    return state != LIVE || activator != ModGame.PLAYER || object != ModWorld.FRONT_DOOR && object != 48;
  }

  private static boolean clicksReset;

  /**
   * What the guest clicks. Trip's own sensor only listens while one of his behaviours waits for a click, which without the
   * 2005 scenes is almost never; the engine keeps a separate copy for Grace that the game does not use, so that is read here.
   */
  private static void clicks() {
    if (!clicksReset) {
      clicksReset = true;
      NativeAnimationInterface.resetMyCopyOfAllObjectActivations(ModGame.GRACE);
      return;
    }
    ObjectActivationSensePacket packet = new ObjectActivationSensePacket();
    NativeAnimationInterface.getMyCopyOfAllObjectActivations(ModGame.GRACE, packet);
    for (int i = 0; i < 49; i++) {
      ObjectActivationSensePacket.ObjectActivationEntry e = packet.getActivationInfo(i);
      if (e.activation != -1 && e.activatorID == ModGame.PLAYER) onClick(i, e.activation);
    }
    shutBefore = ModStage.doorShut();
  }

  private static void onClick(int object, int activation) {
    if (object == ModWorld.FRONT_DOOR) {
      onFrontDoor(activation);
      return;
    }
    if (ModDebug.enabled()) ModLog.info("scene", "The guest: object " + object + ", activation " + activation);
    if (state != LIVE) return;
    if (object == 48) {
      left = true;
      event(ev("left"));
      return;
    }
    String key = object >= 0 && object < ModWorld.OBJECT_KEYS.length ? ModWorld.OBJECT_KEYS[object] : "object";
    event(ev("object").kv("a", activation == 0 ? "pickup" : activation == 1 ? "putdown" : "use").kv("o", key));
  }

  /** Still in the corridor, waiting to be let in. */
  static boolean guestOutside() {
    return state == LIVE && !entered;
  }

  /**
   * A click on the front door, at any time. Every knock is answered: before the AI has taken over it is remembered, the
   * first one goes to the story engine (Trip opens and greets), and if the door is still shut a moment later, or was shut
   * again, it is opened here.
   */
  private static void onFrontDoor(int activation) { // 4 is a knock
    long now = System.currentTimeMillis();
    if (now - clickedAt > 700) {
      ModLog.info("scene", "The guest clicks the front door (" + activation + ", " + STATE_NAMES[state] + ", " + (entered ? "already been inside" : "not inside yet") + (shutBefore ? ", shut)" : ", open)"));
    }
    clickedAt = now;
    if (!shutBefore) { // a click on the open door shuts it
      if (entered) ModStage.doorShutByGuest();
      return;
    }
    if (doorWanted == 0) doorWanted = now + 900;
  }

  private static boolean sitting;
  private static boolean shutBefore = true; // the door before the clicks of this tick
  private static long clickedAt, doorWanted;
  private static boolean knocked;
  private static long outsideSince;

  /** Scene thread, LIVE: knocks (early ones too), and a guest who has walked out. */
  private static void door(long now) {
    if (doorWanted > 0 && now >= doorWanted && now - liveAt > 1500) { // a moment of the quarrel can be heard first
      doorWanted = 0;
      if (!entered && !knocked) {
        knocked = true;
        event(ev("knock"));
      }
      ModStage.openFrontDoor();
    }
    if (!entered) return;
    Point3D p = ModNative.position(ModGame.PLAYER);
    if (!zoneOf(p.x, p.z).equals("outside") || outward(p.x, p.z) < 90f) {
      outsideSince = 0;
    } else if (outsideSince == 0) {
      outsideSince = now;
    } else if (now - outsideSince > 7000 && !left) { // down the corridor for a while: gone
      left = true;
      event(ev("left"));
    }
  }

  private static boolean left;
  private static long liveAt;

  // ------------------------------------------------------------------------------------------------ what the engine wants

  /** Bridge reader thread. True = handled. */
  static boolean handle(String type, int id, String args) {
    if (type.equals("VOICE")) {
      StringTokenizer st = new StringTokenizer(args, " ");
      int ch = n(st), script = n(st), dur = n(st), mood = n(st), strength = n(st);
      String look = st.nextToken(), doing = st.nextToken();
      int gap = n(st);
      ModStage.voice(id, ch, script, dur, mood, strength, look, doing, gap, st.hasMoreTokens() ? st.nextToken("").trim() : "");
    } else if (type.equals("DUR")) {
      ModStage.length(id, n(new StringTokenizer(args, " ")));
    } else if (type.equals("CUT")) {
      ModStage.cut();
    } else if (type.equals("HOLD")) {
      ModStage.hold(args.trim().startsWith("1"));
    } else if (type.equals("ACT")) {
      if (state == ENDING) return true; // ModEnding has the stage
      StringTokenizer st = new StringTokenizer(args, " ");
      int ch = n(st);
      String verb = st.nextToken();
      ModStage.doAct(id, ch, verb, st.hasMoreTokens() ? st.nextToken("").trim() : null);
    } else if (type.equals("THINK")) {
      StringTokenizer st = new StringTokenizer(args, " ");
      int ch = n(st);
      ModStage.think(ch, n(st) != 0);
    } else if (type.equals("STATE")) {
      stateLine = args;
      if (state == LIVE && System.currentTimeMillis() - liveAt < 8000) titleCard();
    } else if (type.equals("SCENE")) {
      int sp = args.indexOf(' ');
      String w = sp < 0 ? args : args.substring(0, sp), rest = sp < 0 ? "" : args.substring(sp + 1);
      engineState = w.equals("error") ? "error: " + rest : w;
      loading = w.equals("loading") ? rest : "";
      ModLog.info("scene", "Story engine: " + args);
      if (w.equals("ready") && resync) resync();
      if (w.equals("error") && owns()) ModSubtitles.notice(rest.length() == 0 ? "The AI stopped answering" : rest, 8000);
    } else if (type.equals("ENDING")) {
      int sp = args.indexOf(' ');
      ending(sp < 0 ? args.trim() : args.substring(0, sp), sp < 0 ? "" : args.substring(sp + 1));
    } else if (type.equals("ASK")) {
      ModLog.info("scene", args.trim().length() == 0 ? "The question is answered" : "Question: " + args);
      ask(args.trim());
    } else if (type.equals("NOTICE")) {
      ModLog.warn("scene", args);
      ModSubtitles.notice(args, 9000);
    } else if (type.equals("NOTE") && id == 0) {
      note = args;
    } else {
      return false;
    }
    return true;
  }

  private static int n(StringTokenizer st) {
    return Integer.parseInt(st.nextToken());
  }

  // ------------------------------------------------------------------------------------------------ endings

  private static final Object ENDING_LOCK = new Object();

  private static void ending(String kind, String text) {
    synchronized (ENDING_LOCK) {
      if (state != LIVE) return;
      state = ENDING;
    }
    ask("");
    ModLog.info("scene", "Ending: " + kind + " " + text);
    ModEnding.start(kind.toLowerCase(), text.trim());
  }

  /** The guest has walked out of the flat, or taken the elevator. */
  static boolean guestLeft() {
    return left;
  }
}
