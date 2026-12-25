package facade;

import java.lang.reflect.Field;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.List;
import java.util.StringTokenizer;

import wm.WorkingMemory;

import abl.runtime.BehavingEntity;

import facade.characters.wmedef.UserTestWME;

/**
 * Character actions for Grace (0) and Trip (1): dialog lines, gestures, little actions, expressions and
 * the UserTestWME hooks (native_api section 4; game_internals 3.7-3.8).
 *
 * Catalog methods are EDT-safe (pure reflection; the dialog catalog is built on first use, ~100 ms).
 * Action methods are EDT-safe: they validate, enqueue themselves and return "Queued: ...".
 *
 * Direct animation pushes (sayLine, expressions) replace ABL's action on that layer; ABL is not told (moderate). The UserTestWME hooks run the characters' own behaviours (safe).
 */
public final class ModActions {

  /** A dialog line (GraceScript/TripScript *_dialog_* script id). */
  public static final class DialogLine {
    public final int charId;
    public final int scriptId;
    public final String field;
    /** Beat/context code prefix, e.g. "AAT1N" (may be ""). */
    public final String tag;
    /** Readable transcript derived from the constant name. */
    public final String text;
    public final int risk;
    /**
     * True for the 8-tone "player name" lines (e.g. "Adam (neutral)", tag "name", or tag MALE/FEMALE for the
     * gender-specific "Chris (warm)"): the character just says one of the player's possible first names.
     * dialogLines() lists them after all real dialogue.
     */
    public final boolean nameOnly;

    DialogLine(int charId, int scriptId, String field, String tag, String text, boolean nameOnly) {
      this.charId = charId;
      this.scriptId = scriptId;
      this.field = field;
      this.tag = tag;
      this.text = text;
      this.risk = ModGame.RISK_MODERATE;
      this.nameOnly = nameOnly;
    }

    public String toString() {
      return (tag.length() > 0 ? "[" + tag + "] " : "") + text;
    }
  }

  /** A gesture from the entity's g_arm*Gesture_* hold-script fields. */
  public static final class Gesture {
    public final int charId;
    public final String field;
    public final String label;
    public final int scriptId;
    /** 0 armL, 1 armR, 2 armsBoth. */
    public final int bodyPart;
    public final int risk;
    public final String note;

    Gesture(int charId, String field, String label, int scriptId, int bodyPart, int risk, String note) {
      this.charId = charId;
      this.field = field;
      this.label = label;
      this.scriptId = scriptId;
      this.bodyPart = bodyPart;
      this.risk = risk;
      this.note = note == null ? "" : note;
    }

    public String toString() {
      return label;
    }
  }

  /** A generic named enum value (little actions, tones, ...). */
  public static final class NamedValue {
    public final int value;
    public final String key;
    public final String label;
    public final int risk;

    NamedValue(int value, String key, int risk) {
      this.value = value;
      this.key = key;
      this.label = ModGame.humanize(key);
      this.risk = risk;
    }

    public String toString() {
      return label;
    }
  }

  public static final String[] BODY_PART_NAMES = { "Left arm", "Right arm", "Both arms" };
  public static final String[] LITTLE_ACTION_TYPE_NAMES = { "Think", "React" };
  /** eLittleActionTone_ 1..5 (index 0 unused). */
  public static final String[] TONE_NAMES = { "None", "Serious", "Happy", "Anxious", "Angry", "Impatient" };

  private static DialogLine[][] dialog = new DialogLine[2][];
  private static Gesture[][] gestures = new Gesture[2][];
  private static NamedValue[] littleActions;

  private ModActions() {}

  // ---------------------------------------------------------------- dialog catalog

  /**
   * All dialog lines of Grace (0) or Trip (1): real dialogue in script-id order first, then the player-name lines
   * (DialogLine.nameOnly, also in script-id order). EDT-safe (built once).
   */
  public static synchronized DialogLine[] dialogLines(int charId) {
    if (!ModGame.validActor(charId)) return new DialogLine[0];
    if (dialog[charId] != null) return dialog[charId];
    String cls = charId == ModGame.GRACE ? "facade.util.GraceScript" : "facade.util.TripScript";
    String prefix = charId == ModGame.GRACE ? "egraceScript_dialog_" : "etripScript_dialog_";
    List l = ModGame.intConstants(cls, prefix);
    ArrayList lines = new ArrayList(l.size());
    ArrayList names = new ArrayList();
    for (int i = 0; i < l.size(); i++) {
      Object[] e = (Object[]) l.get(i);
      String rest = (String) e[0];
      String tag = "";
      String body = rest;
      int us = rest.indexOf('_');
      if (us > 0 && looksLikeTag(rest.substring(0, us))) {
        tag = rest.substring(0, us);
        body = rest.substring(us + 1);
      }
      boolean nameOnly = isNameLine(body) && (tag.length() == 0 || tag.equals("MALE") || tag.equals("FEMALE"));
      DialogLine d = new DialogLine(charId, ((Integer) e[1]).intValue(), prefix + rest,
          nameOnly && tag.length() == 0 ? "name" : tag, toText(body), nameOnly);
      if (nameOnly) names.add(d);
      else lines.add(d);
    }
    lines.addAll(names);
    DialogLine[] out = (DialogLine[]) lines.toArray(new DialogLine[lines.size()]);
    dialog[charId] = out;
    return out;
  }

  /**
   * Tones of the "[MALE_|FEMALE_]<name>_<TONE>" player-name lines: 8 tones per name (Grace: UNDERBREATH, Trip:
   * EXCITED_GREET as the eighth), 84 plain + 6 x 2 gendered names, i.e. 768 lines per character.
   */
  private static final String[] NAME_TONES = {
    "NEUTRAL", "WARM", "UPBEAT", "CONCERNED", "SLIGHTLY_ANNOYED", "MORE_ANNOYED", "SLIGHTLY_DOWN", "UNDERBREATH",
    "EXCITED_GREET"
  };

  /** "adam_NEUTRAL" style body: one lower-case word, '_', then exactly one of NAME_TONES. */
  private static boolean isNameLine(String body) {
    int us = body.indexOf('_');
    if (us <= 0) return false;
    for (int i = 0; i < us; i++) {
      if (!Character.isLowerCase(body.charAt(i))) return false;
    }
    String tone = body.substring(us + 1);
    for (int i = 0; i < NAME_TONES.length; i++) {
      if (NAME_TONES[i].equals(tone)) return true;
    }
    return false;
  }

  /**
   * A tag is a short code containing an upper-case letter and no lower-case run longer than 1 (e.g. AAT1N, FT2),
   * or a longer beat code of only upper-case letters and digits (e.g. THERAPYGAMEP2, ONEONONEGAFFCHRT2,
   * T12L12EXPLAINPREFACE: about 3,000 lines; every first token over 12 characters in Grace/TripScript is one).
   */
  private static boolean looksLikeTag(String s) {
    if (s.length() > 12 && s.length() <= 32) {
      for (int i = 0; i < s.length(); i++) {
        char c = s.charAt(i);
        if (!(Character.isUpperCase(c) || Character.isDigit(c))) return false;
      }
      return true;
    }
    if (s.length() == 0 || s.length() > 12) return false;
    int upper = 0;
    for (int i = 0; i < s.length(); i++) {
      char c = s.charAt(i);
      if (Character.isUpperCase(c)) upper++;
      else if (Character.isLowerCase(c) && i > 0 && Character.isLowerCase(s.charAt(i - 1))) return false;
    }
    return upper >= 2 || (upper >= 1 && s.length() <= 3);
  }

  /**
   * Constant name -> transcript: '_' to spaces, digit markers removed ("have1" -> "have", "1" dropped),
   * runs of ALL-CAPS words (performance directions) become "(lower case)".
   */
  static String toText(String body) {
    StringTokenizer st = new StringTokenizer(body.replace('_', ' '));
    ArrayList toks = new ArrayList();
    while (st.hasMoreTokens()) {
      String w = st.nextToken();
      int end = w.length();
      while (end > 0 && Character.isDigit(w.charAt(end - 1))) end--;
      if (end == 0) continue;
      toks.add(w.substring(0, end));
    }
    int n = toks.size();
    boolean[] dir = new boolean[n];
    for (int i = 0; i < n; i++) dir[i] = isCaps((String) toks.get(i)) && ((String) toks.get(i)).length() >= 2;
    for (int i = 0; i < n; i++) { // single capital letters next to a direction word ("A BIT COLD")
      String w = (String) toks.get(i);
      if (!dir[i] && w.length() == 1 && isCaps(w) && ((i > 0 && dir[i - 1]) || (i + 1 < n && dir[i + 1]))) dir[i] = true;
    }
    StringBuffer sb = new StringBuffer(body.length() + 8);
    for (int i = 0; i < n; i++) {
      String w = (String) toks.get(i);
      if (sb.length() > 0) sb.append(' ');
      if (dir[i]) {
        if (i == 0 || !dir[i - 1]) sb.append('(');
        sb.append(w.toLowerCase());
        if (i == n - 1 || !dir[i + 1]) sb.append(')');
      } else {
        sb.append(w);
      }
    }
    String t = sb.toString().trim();
    if (t.length() == 0) return body;
    return Character.toUpperCase(t.charAt(0)) + t.substring(1);
  }

  private static boolean isCaps(String w) {
    boolean letter = false;
    for (int i = 0; i < w.length(); i++) {
      char c = w.charAt(i);
      if (Character.isLowerCase(c)) return false;
      if (Character.isLetter(c)) letter = true;
    }
    return letter;
  }

  /**
   * Case-insensitive search; every whitespace-separated word must occur in the text, tag or field.
   * charId -1 searches both. Returns at most max lines. EDT-safe.
   */
  public static DialogLine[] searchDialog(int charId, String query, int max) {
    ArrayList out = new ArrayList();
    String q = query == null ? "" : query.toLowerCase().trim();
    ArrayList words = new ArrayList();
    StringTokenizer st = new StringTokenizer(q);
    while (st.hasMoreTokens()) words.add(st.nextToken());
    for (int c = 0; c < 2; c++) {
      if (charId != -1 && charId != c) continue;
      DialogLine[] all = dialogLines(c);
      for (int i = 0; i < all.length && (max <= 0 || out.size() < max); i++) {
        String hay = (all[i].text + " " + all[i].tag + " " + all[i].scriptId).toLowerCase();
        boolean ok = true;
        for (int w = 0; w < words.size() && ok; w++) if (hay.indexOf((String) words.get(w)) < 0) ok = false;
        if (ok) out.add(all[i]);
      }
    }
    return (DialogLine[]) out.toArray(new DialogLine[out.size()]);
  }

  public static DialogLine findDialog(int charId, int scriptId) {
    DialogLine[] all = dialogLines(charId);
    for (int i = 0; i < all.length; i++) if (all[i].scriptId == scriptId) return all[i];
    return null;
  }

  // ---------------------------------------------------------------- gestures / enums

  /**
   * Gestures read from the entity's g_arm*Gesture_* fields. Empty until the character entity exists
   * (cached once non-empty). EDT-safe.
   */
  public static synchronized Gesture[] gestures(int charId) {
    if (!ModGame.validActor(charId)) return new Gesture[0];
    if (gestures[charId] != null) return gestures[charId];
    BehavingEntity e = ModGame.entity(charId);
    if (e == null) return new Gesture[0];
    ArrayList out = new ArrayList();
    int drinkArm = ModGame.entityIntField(charId, "g_drinkArm", 0);
    Class c = e.getClass();
    try {
      Field[] fs = c.getDeclaredFields();
      for (int i = 0; i < fs.length; i++) {
        Field f = fs[i];
        String n = f.getName();
        if (!n.startsWith("g_arm") || n.indexOf("Gesture_") < 0) continue;
        if (Modifier.isStatic(f.getModifiers()) || f.getType() != Integer.TYPE) continue;
        f.setAccessible(true);
        int v = f.getInt(e);
        if (v <= 0) continue;
        String kind = n.substring(5, n.indexOf("Gesture_"));
        String what = n.substring(n.indexOf("Gesture_") + 8);
        int part;
        if (kind.equals("L")) part = 0;
        else if (kind.equals("R")) part = 1;
        else if (kind.equals("sBoth")) part = 2;
        else part = what.startsWith("drink") ? (drinkArm == 1 ? 1 : 0) : 0;
        int risk = ModGame.RISK_SAFE;
        String note = null;
        String lw = what.toLowerCase();
        if (lw.indexOf("object") >= 0 || lw.indexOf("door") >= 0 || lw.indexOf("drink") >= 0) {
          risk = ModGame.RISK_RISKY;
          note = "expects a held object/door; may confuse hold behaviours";
        } else if (lw.indexOf("loop") >= 0 || lw.indexOf("ready") >= 0) {
          risk = ModGame.RISK_MODERATE;
          note = "transition/loop script";
        }
        String label = BODY_PART_NAMES[part] + ": " + ModGame.humanize(what);
        out.add(new Gesture(charId, n, label, v, part, risk, note));
      }
    } catch (Throwable ignored) {
    }
    Gesture[] arr = (Gesture[]) out.toArray(new Gesture[out.size()]);
    if (arr.length > 0) gestures[charId] = arr;
    return arr;
  }

  /** BeatConstants.eMiscLittleAction_* (0..36). Risk: safe (no ABL action slot). EDT-safe. */
  public static synchronized NamedValue[] littleActions() {
    if (littleActions != null) return littleActions;
    List l = ModGame.intConstants("facade.util.BeatConstants", "eMiscLittleAction_");
    NamedValue[] out = new NamedValue[l.size()];
    for (int i = 0; i < out.length; i++) {
      Object[] e = (Object[]) l.get(i);
      String k = (String) e[0];
      int risk = k.startsWith("lookAtEightball") ? ModGame.RISK_MODERATE : ModGame.RISK_SAFE;
      out[i] = new NamedValue(((Integer) e[1]).intValue(), k, risk);
    }
    littleActions = out;
    return out;
  }

  // ---------------------------------------------------------------- actions

  /**
   * Pushes a dialog line (layer 7) for Grace/Trip. Refused while the character is speaking: the game would wait for ever for the
   * end of the line that is replaced (ModPushDialog). ABL does not know the line played.
   */
  public static String sayLine(final int charId, final int scriptId) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (scriptId < 0) return "Invalid script id";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(ModGame.charName(charId) + " says line " + scriptId, new ModTask() {
        public String run() {
          return sayLine(charId, scriptId);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    ModEngine.beforeNativeWrite();
    String no = ModAbl.ask(charId, new ModEngine.Query() {
      public Object query() { // on the character's own thread, so that no line of the game comes in between (see ModPushDialog)
        if (facade.primact.ModPushDialog.speaking(charId)) return "Not now: " + ModGame.charName(charId) + " is speaking; try again when the line is over";
        Object[] args = new Object[] { new Integer(scriptId), new Integer(-1), new Integer(-1), new Integer(-1) };
        if (charId == ModGame.GRACE) new facade.primact.PushGraceDialogAnimation().execute(args);
        else new facade.primact.PushTripDialogAnimation().execute(args);
        return null;
      }
    });
    if (no != null) return no;
    if (ModDialogTap.isBlocked()) return "Not played: the recordings of 2005 stay silent in a Remastered evening";
    DialogLine d = findDialog(charId, scriptId);
    return ModGame.charName(charId) + ": \"" + (d == null ? "#" + scriptId : d.text) + "\"";
  }

  /** Plays an arm gesture hold script (bodyPart 0 armL, 1 armR, 2 both) with the character's own DoGesture. Safe-moderate. */
  public static String gesture(final int charId, final int scriptId, final int bodyPart) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (bodyPart < 0 || bodyPart > 2) return "Body part must be 0..2";
    if (scriptId < 0) return "Invalid script id";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(ModGame.charName(charId) + " gesture " + scriptName(charId, scriptId), new ModTask() {
        public String run() {
          return gesture(charId, scriptId, bodyPart);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    // the character's own behaviour: it takes the arm from whatever moves it (55; not from drinks, 60), and that is told. Pushed past it, the
    // gesture of a scene would wait for ever for the end of its movement, as a line does (see ModPushDialog).
    ModAbl.Goal g = ModAbl.post(charId, "DoGesture(int, int, int, boolean)",
        new Object[] { new Integer(56), new Integer(bodyPart), new Integer(scriptId), new Boolean(true) }, 0, false, 4000, "menu");
    if (g == null) return "Not now: " + ModGame.charName(charId) + " takes no orders";
    return ModGame.charName(charId) + " gesture " + scriptName(charId, scriptId) + " (" + BODY_PART_NAMES[bodyPart] + ")";
  }

  private static java.util.HashMap[] scriptNames = new java.util.HashMap[2];

  /** Readable name of an animation script id ("armL_drinkSip_in (60)"), from GraceScript / TripScript constants. */
  static synchronized String scriptName(int charId, int scriptId) {
    if (charId != ModGame.GRACE && charId != ModGame.TRIP) return String.valueOf(scriptId);
    if (scriptNames[charId] == null) {
      java.util.HashMap m = new java.util.HashMap();
      try {
        String cls = charId == ModGame.GRACE ? "facade.util.GraceScript" : "facade.util.TripScript";
        String pre = charId == ModGame.GRACE ? "egraceScript_" : "etripScript_";
        java.lang.reflect.Field[] fs = Class.forName(cls).getFields();
        for (int k = 0; k < fs.length; k++) {
          if (fs[k].getType() != Integer.TYPE) continue;
          String n = fs[k].getName();
          if (n.startsWith(pre)) n = n.substring(pre.length());
          if (n.startsWith("layer_")) n = n.substring(6);
          Integer key = new Integer(fs[k].getInt(null));
          if (!m.containsKey(key)) m.put(key, n);
        }
      } catch (Throwable ignored) {
      }
      scriptNames[charId] = m;
    }
    Object n = scriptNames[charId].get(new Integer(scriptId));
    return n == null ? String.valueOf(scriptId) : n + " (" + scriptId + ")";
  }

  public static String gesture(Gesture g) {
    if (g == null) return "No gesture";
    return gesture(g.charId, g.scriptId, g.bodyPart);
  }

  /** miscLittleAction(ch, eMiscLittleAction_*, param, seconds). Safe (no callback slot). */
  public static String littleAction(final int charId, final int action, final int param, final float seconds) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (action < 0 || action > 36) return "Little action must be 0..36";
    if (!ModGame.finite(seconds) || seconds < 0f || seconds > 30f) return "Seconds must be 0..30";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(ModGame.charName(charId) + " little action " + action, new ModTask() {
        public String run() {
          return littleAction(charId, action, param, seconds);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      ModNative.littleAction(charId, action, param, seconds);
      return ModGame.charName(charId) + ": " + littleActionName(action);
    } catch (Throwable t) {
      return "Little action failed: " + t;
    }
  }

  public static String littleActionName(int v) {
    NamedValue[] a = littleActions();
    for (int i = 0; i < a.length; i++) if (a[i].value == v) return a[i].label;
    return "action " + v;
  }

  /**
   * Game-driven little action (UserTestWME p1=0): type 0 think / 1 react, tone 1..5 (TONE_NAMES), strength 0..3.
   * Safe: runs the character's own PerformLittleAction behaviour.
   */
  public static String gameLittleAction(final int charId, final int type, final int tone, final int strength) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (type != 0 && type != 1) return "Type must be 0 (think) or 1 (react)";
    if (tone < 1 || tone > 5) return "Tone must be 1..5";
    if (strength < 0 || strength > 3) return "Strength must be 0..3";
    return userTest(charId, 0, type, tone, strength,
        ModGame.charName(charId) + " " + LITTLE_ACTION_TYPE_NAMES[type].toLowerCase() + "s (" + TONE_NAMES[tone] + ")");
  }

  /**
   * Base facial expression eFEBase_* 0..8 (ModMood.BASE_EXPRESSION_NAMES). viaGame = true uses the
   * UserTestWME hook (safe); false pushes the expression directly (moderate).
   */
  public static String baseExpression(final int charId, final int expr, final boolean viaGame) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (expr < 0 || expr > 8) return "Base expression must be 0..8";
    if (viaGame) return userTest(charId, 2, expr, 0, 0, ModGame.charName(charId) + " expression " + ModMood.baseExpressionName(expr));
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(ModGame.charName(charId) + " expression", new ModTask() {
        public String run() {
          return baseExpression(charId, expr, false);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      Object[] args = new Object[] { new Integer(expr), new Integer(-1), new Integer(-1) };
      ModEngine.beforeNativeWrite();
      if (charId == ModGame.GRACE) new facade.primact.DoGraceFullExpressionBaseAnimation().execute(args);
      else new facade.primact.DoTripFullExpressionBaseAnimation().execute(args);
      return ModGame.charName(charId) + " expression " + ModMood.baseExpressionName(expr) + " (direct)";
    } catch (Throwable t) {
      return "Expression failed: " + t;
    }
  }

  /**
   * Posts a raw UserTestWME(p1, p2, p3, p4) to the character's memory (developer test hook).
   * p1: 0 little action, 1 SetMood, 2 base expression, 3 drinks (p4 must be 1).
   */
  public static String userTest(final int charId, final int p1, final int p2, final int p3, final int p4, final String what) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (p1 < 0 || p1 > 3) return "UserTestWME p1 must be 0..3";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue(what == null ? "UserTestWME" : what, new ModTask() {
        public String run() {
          return userTest(charId, p1, p2, p3, p4, what);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    try {
      WorkingMemory wm = ModGame.charMemory(charId);
      if (wm == null) return "No memory for " + ModGame.charName(charId);
      wm.addWME(new UserTestWME(p1, p2, p3, p4));
      return what != null ? what : "UserTestWME(" + p1 + "," + p2 + "," + p3 + "," + p4 + ") -> " + ModGame.charName(charId);
    } catch (Throwable t) {
      return "UserTestWME failed: " + t;
    }
  }

  /**
   * "Break behavior": BehavingEntity.breakNow() only does something when the ABL debugger GUI is enabled
   * (debugLevel 2), which it is not in the shipped game. Kept for parity; reports the debug level.
   */
  public static String breakBehavior(final int charId) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Break " + ModGame.charName(charId), new ModTask() {
        public String run() {
          return breakBehavior(charId);
        }
      });
    }
    try {
      BehavingEntity e = ModGame.entity(charId);
      if (e == null) return "No entity " + ModGame.charName(charId);
      int level = -1;
      Field f = ModGame.declaredField(e.getClass(), "debugLevel");
      if (f != null) level = f.getByte(e);
      if (level != 2) return "breakNow is a no-op (ABL debugger off, debugLevel=" + level + ")";
      e.breakNow();
      return "Debugger break requested for " + ModGame.charName(charId);
    } catch (Throwable t) {
      return "Break failed: " + t;
    }
  }

  /**
   * RISKY: resetCharacterState(ch) resets the JNI bookkeeping (pending action ids) for Grace/Trip. It is not a
   * visual reset; ABL actions waiting for callbacks may hang.
   */
  public static String resetCharacter(final int charId) {
    if (!ModGame.validActor(charId)) return "Character must be Grace (0) or Trip (1)";
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Reset " + ModGame.charName(charId) + " state", new ModTask() {
        public String run() {
          return resetCharacter(charId);
        }
      });
    }
    String live = ModGame.requireLive();
    if (live != null) return live;
    ModEngine.beforeNativeWrite();
    String no = ModAbl.ask(charId, new ModEngine.Query() {
      public Object query() {
        facade.primact.ModPushDialog.forget(charId); // the engine is about to: whoever waits for the end of the line goes on
        facade.nativeinterface.NativeAnimationInterface.resetCharacterState(charId);
        return null;
      }
    });
    return no != null ? no : "Reset JNI state of " + ModGame.charName(charId);
  }
}
