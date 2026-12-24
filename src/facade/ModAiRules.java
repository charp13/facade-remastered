package facade;

import java.lang.reflect.Field;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.StringTokenizer;

/**
 * Pure decision logic of the AI integration (notes/llm_integration.md section 5): DA validation, the assist-mode
 * vetoes, the Answers trigger, readable DA names and small statistics helpers. No game classes are needed (names
 * of DA parameters are read by reflection from facade.util.DAType when it is on the classpath), so the headless
 * bridge test can exercise everything here on a plain Java 1.4 JRE.
 *
 * A discourse act is an int[5] {type, charId, p1, p2, p3}.
 */
public final class ModAiRules {
  public static final int DA_SYSTEM_DOESNT_UNDERSTAND = 43;
  public static final int DA_INAPPROPRIATE = 34;
  public static final int DA_GOODBYE = 32;
  public static final int NOPARAM = -1;
  public static final int NOITREF = -2;

  /** facade.util.DAType eDAType_* names, index = type id (0..53). */
  public static final String[] TYPE_NAMES = {
    "Agree", "Disagree", "GeneralExcl", "PositiveExcl", "NegativeExcl", "Express", "MaybeUnsure", "DontUnderstand",
    "Thank", "ApologizeExcuseMe", "ReferTo", "Praise", "Criticize", "Ally", "Oppose", "Flirt", "Hug", "Comfort", "Kiss",
    "Intimate", "HowAreYou", "AreYouOkay", "Support", "Explain", "ExplainNot", "Advice", "AdviceNot", "ExplBig",
    "ExplBigNot", "Pacify", "Greet", "GetAttention", "Goodbye", "Misc", "Inappropriate", "PhysicallyFavor",
    "LeaveApartment", "LeaveForKitchen", "UncoopNotSpeaking", "UncoopNotMoving", "UncoopActingWeird", "UncoopFidgety",
    "Timeout", "SystemDoesntUnderstand", "NonAnswer", "MildAgreement", "StrongAgreement", "MildDisagreement",
    "StrongDisagreement", "Distraction", "MildConfusion", "IgnoreThis", "Utility1", "Utility2"
  };

  private ModAiRules() {}

  // =====================================================================================
  // validation
  // =====================================================================================

  /** Types the model may produce: 0..34 and 42..43, without the gesture types 16..18 (and never 35..41). */
  public static boolean validType(int t) {
    if (t < 0) return false;
    if (t <= 34) return t < 16 || t > 18;
    return t == 42 || t == 43;
  }

  private static boolean none(int p) {
    return p == NOPARAM || p == NOITREF;
  }

  private static boolean in(int p, int lo, int hi) {
    return p >= lo && p <= hi;
  }

  private static boolean drink(int p) {
    return in(p, 4998, 5021);
  }

  /** null if the DA is acceptable from the model, else a short reason. */
  public static String validate(int[] da) {
    if (da == null || da.length < 5) return "malformed";
    int t = da[0], ch = da[1], p1 = da[2], p2 = da[3], p3 = da[4];
    if (!validType(t)) return "type " + t + " not allowed";
    if (ch < -1 || ch > 1) return "charId " + ch;
    switch (t) {
      case 5: // Express: happy/laugh/sad/angry
        if (!in(p1, 54, 57) || !none(p2) || !none(p3)) return "Express params";
        return null;
      case 10: { // ReferTo: topic/beat ref/char/satellite/object/keyword (or a drink), optional wh-word
        boolean ok1 = in(p1, 58, 99) || p1 == 142 || drink(p1);
        boolean ok2 = none(p2) || in(p2, 143, 148);
        if (!ok1 || !ok2 || !none(p3)) return "ReferTo params";
        return null;
      }
      case 23: case 24: case 25: case 26: // Explain/ExplainNot/Advice/AdviceNot
        if (!in(p1, 100, 122) || !none(p2) || !none(p3)) return TYPE_NAMES[t] + " params";
        return null;
      case 27: case 28: // ExplBig: loves/hates/cheating/NOT, two people
        if (!in(p1, 123, 126) || !(none(p2) || in(p2, 127, 132)) || !(none(p3) || in(p3, 127, 132))) {
          return TYPE_NAMES[t] + " params";
        }
        return null;
      case 33: // Misc
        if (!in(p1, 134, 141) || !(none(p2) || drink(p2)) || !none(p3)) return "Misc params";
        return null;
      default:
        if (!none(p1) || !none(p2) || !none(p3)) return TYPE_NAMES[t] + " takes no params";
        return null;
    }
  }

  /** True when das is empty or contains only SystemDoesntUnderstand. */
  public static boolean onlyNotUnderstood(int[][] das) {
    if (das == null) return true;
    for (int i = 0; i < das.length; i++) {
      if (das[i] != null && das[i][0] != DA_SYSTEM_DOESNT_UNDERSTAND) return false;
    }
    return true;
  }

  static boolean hasType(int[][] das, int type) {
    if (das == null) return false;
    for (int i = 0; i < das.length; i++) {
      if (das[i] != null && das[i][0] == type) return true;
    }
    return false;
  }

  // =====================================================================================
  // arbitration (section 5)
  // =====================================================================================

  public static final String SRC_TEMPLATE = "template";
  public static final String SRC_MODEL = "model";
  public static final String SRC_MODEL_KEPT = "model+kept";

  /** Outcome of one utterance. */
  public static final class Decision {
    /** DAs to commit (never null; may be empty). */
    public final int[][] chosen;
    /** SRC_TEMPLATE, SRC_MODEL or SRC_MODEL_KEPT (model DAs plus a kept template Inappropriate/Goodbye). */
    public final String source;
    /** Why the template was used ("" when the model's DAs were accepted). */
    public final String reason;
    /** Answers should handle this utterance: commit nothing, ask the sidecar for an answer. */
    public final boolean answer;

    Decision(int[][] chosen, String source, String reason, boolean answer) {
      this.chosen = chosen == null ? new int[0][] : chosen;
      this.source = source;
      this.reason = reason == null ? "" : reason;
      this.answer = answer;
    }

    public boolean usedModel() {
      return !SRC_TEMPLATE.equals(source);
    }

    public String toString() {
      return source + (reason.length() > 0 ? " (" + reason + ")" : "") + (answer ? " +answer" : "") + " " + format(chosen);
    }
  }

  /**
   * Assist-mode arbitration.
   * @param template the game's template DAs
   * @param model the model's DAs (may be null when the model failed)
   * @param modelOk END ok arrived before the deadline
   * @param failReason the fallback reason when !modelOk (timeout, refusal, ...)
   * @param offscript the model flagged the line as off-script (NLUX offscript=1)
   * @param answersOn Answers mode is recorded or generated
   */
  public static Decision arbitrate(int[][] template, int[][] model, boolean modelOk, String failReason, boolean offscript,
                                   boolean answersOn) {
    if (template == null) template = new int[0][];
    Decision d;
    if (!modelOk || model == null) {
      d = new Decision(template, SRC_TEMPLATE, failReason == null || failReason.length() == 0 ? "no model result" : failReason,
          false);
    } else {
      String bad = null;
      for (int i = 0; i < model.length && bad == null; i++) {
        String v = validate(model[i]);
        if (v != null) bad = "invalid DA from model: " + v;
      }
      if (bad != null) {
        d = new Decision(template, SRC_TEMPLATE, bad, false);
      } else if (onlyNotUnderstood(model)) {
        // the model did not understand either (or returned nothing): never replace real template DAs with that
        d = new Decision(template, SRC_TEMPLATE, onlyNotUnderstood(template) ? "neither understood" : "model did not understand",
            false);
      } else {
        ArrayList out = new ArrayList();
        for (int i = 0; i < model.length; i++) out.add(model[i]);
        boolean kept = false;
        for (int i = 0; i < template.length; i++) {
          int[] t = template[i];
          if (t == null) continue;
          if ((t[0] == DA_INAPPROPRIATE || t[0] == DA_GOODBYE) && !hasType(model, t[0])) {
            out.add(t);
            kept = true;
          }
        }
        d = new Decision((int[][]) out.toArray(new int[out.size()][]), kept ? SRC_MODEL_KEPT : SRC_MODEL, "", false);
      }
    }
    boolean answer = answersOn && ((onlyNotUnderstood(d.chosen) && (offscript || onlyNotUnderstood(template)))
        || (offscript && !storyRelevant(d.chosen) && !storyRelevant(template)));
    return answer ? new Decision(d.chosen, d.source, d.reason, true) : d;
  }

  /**
   * DAs the game's story logic actually reacts to (affinity game, mix-ins, push-too-far, goodbyes). An off-script
   * line carrying none of these is answered by the AI instead of getting the game's generic deflect.
   */
  static boolean storyRelevant(int[][] das) {
    if (das == null) return false;
    for (int i = 0; i < das.length; i++) {
      int[] d = das[i];
      if (d == null) continue;
      switch (d[0]) {
        case 0: case 1: case 9: case 8: case 11: case 12: case 13: case 14: case 15: case 19: case 22:
        case 23: case 24: case 25: case 26: case 27: case 28: case 29: case 32: case 34:
          return true;
        case 10: // ReferTo: only a concrete object / topic counts (a bare "what/why" question does not)
          if (d.length > 2 && d[2] >= 0) return true;
          break;
        default:
          break;
      }
    }
    return false;
  }

  /**
   * Shadow mode: the template DAs are always used. Answers still take over when the game understood nothing
   * (only SystemDoesntUnderstand), because that is exactly when Trip would deflect.
   */
  public static Decision shadow(int[][] template, boolean answersOn) {
    if (template == null) template = new int[0][];
    return new Decision(template, SRC_TEMPLATE, "shadow mode", answersOn && onlyNotUnderstood(template));
  }

  // =====================================================================================
  // readable names
  // =====================================================================================

  private static HashMap paramNames;

  public static String typeName(int t) {
    return t >= 0 && t < TYPE_NAMES.length ? TYPE_NAMES[t] : "DA" + t;
  }

  /** Readable parameter value ("therapy", "italyPicture", "why", "whiteWine"), or the number. */
  public static synchronized String paramName(int v) {
    if (v == NOPARAM) return "-";
    if (paramNames == null) {
      paramNames = new HashMap();
      String[] prefixes = { "eDAExpressParam_", "eDAStoryTopicParam_", "eDABeatRefParam_", "eDACharParam_",
        "eDASatelliteTopicParam_", "eDAObjectParam_", "eDAExplAdvParam_", "eDAExplBigParam_", "eDAMiscParam_",
        "eDAMiscKeywordParam_", "eDAMiscWhatWhereParam_", "eDrink_" };
      try {
        Field[] fs = Class.forName("facade.util.DAType").getFields();
        for (int i = 0; i < fs.length; i++) {
          if (!Modifier.isStatic(fs[i].getModifiers()) || fs[i].getType() != Integer.TYPE) continue;
          String n = fs[i].getName();
          for (int k = 0; k < prefixes.length; k++) {
            if (!n.startsWith(prefixes[k])) continue;
            String s = n.substring(prefixes[k].length());
            if (s.equals("FIRST") || s.equals("LAST") || s.startsWith("first") || s.startsWith("last")) break;
            Integer key = new Integer(fs[i].getInt(null));
            if (!paramNames.containsKey(key)) paramNames.put(key, s);
            break;
          }
        }
      } catch (Throwable ignored) {
        // DAType not on the classpath (headless test): numbers only
      }
    }
    Object n = paramNames.get(new Integer(v));
    return n == null ? String.valueOf(v) : (String) n;
  }

  /** "Advice (therapy)", "ReferTo to Trip (italyPicture, why)", "Praise to Grace". */
  public static String daName(int[] da) {
    if (da == null || da.length < 5) return "?";
    StringBuffer sb = new StringBuffer(typeName(da[0]));
    if (da[1] == 0) sb.append(" to Grace");
    else if (da[1] == 1) sb.append(" to Trip");
    int n = 0;
    for (int i = 2; i < 5; i++) {
      if (da[i] == NOPARAM || da[i] == NOITREF) continue;
      sb.append(n == 0 ? " (" : ", ").append(paramName(da[i]));
      n++;
    }
    if (n > 0) sb.append(')');
    return sb.toString();
  }

  /** Comma separated readable names, "nothing" when empty. */
  public static String format(int[][] das) {
    if (das == null || das.length == 0) return "nothing";
    StringBuffer sb = new StringBuffer();
    for (int i = 0; i < das.length; i++) {
      if (i > 0) sb.append(", ");
      sb.append(daName(das[i]));
    }
    return sb.toString();
  }

  /** Parses "DA <id> type char p1 p2 p3" arguments ("type char p1 p2 p3"); null on bad input. */
  public static int[] parseDa(String args) {
    StringTokenizer st = new StringTokenizer(args == null ? "" : args, " ");
    if (st.countTokens() < 5) return null;
    int[] d = new int[5];
    try {
      for (int i = 0; i < 5; i++) d[i] = Integer.parseInt(st.nextToken());
    } catch (NumberFormatException e) {
      return null;
    }
    return d;
  }

  // =====================================================================================
  // mouth shapes and statistics
  // =====================================================================================

  /** Default level (0..9) -> mouth shape table; unverified, calibrate with the mouthscan debug command. */
  public static final String DEFAULT_MOUTH_SHAPES = "0,1,1,2,2,3,3,4,4,4";

  /** Parses a 10-entry level->shape table; falls back to the default for missing or bad entries. */
  public static int[] mouthShapes(String spec) {
    int[] def = { 0, 1, 1, 2, 2, 3, 3, 4, 4, 4 };
    if (spec == null) return def;
    StringTokenizer st = new StringTokenizer(spec, ", ");
    int[] out = new int[10];
    System.arraycopy(def, 0, out, 0, 10);
    for (int i = 0; i < 10 && st.hasMoreTokens(); i++) {
      try {
        int v = Integer.parseInt(st.nextToken().trim());
        if (v >= 0 && v <= 100) out[i] = v;
      } catch (NumberFormatException ignored) {
      }
    }
    return out;
  }

  /** Parses MOUTH levels "3,5,0,..." clamped to 0..9. */
  public static int[] parseLevels(String csv) {
    StringTokenizer st = new StringTokenizer(csv == null ? "" : csv, ", ");
    int[] tmp = new int[st.countTokens()];
    int n = 0;
    while (st.hasMoreTokens()) {
      try {
        int v = Integer.parseInt(st.nextToken());
        tmp[n++] = v < 0 ? 0 : (v > 9 ? 9 : v);
      } catch (NumberFormatException ignored) {
      }
    }
    int[] out = new int[n];
    System.arraycopy(tmp, 0, out, 0, n);
    return out;
  }

  /**
   * Decimates frames of frameMs to a step of at least minStepMs (e.g. 67 ms = 15 Hz) by taking the maximum level of
   * each group (a short open mouth must not vanish). Returns {stepMs, levels...} packed as a new array: out[0] = step.
   */
  public static int[] decimate(int[] levels, int frameMs, int minStepMs) {
    if (frameMs <= 0) frameMs = 1;
    int k = 1;
    while (frameMs * k < minStepMs) k++;
    int n = (levels.length + k - 1) / k;
    int[] out = new int[n + 1];
    out[0] = frameMs * k;
    for (int i = 0; i < n; i++) {
      int m = 0;
      for (int j = i * k; j < Math.min(levels.length, (i + 1) * k); j++) m = Math.max(m, levels[j]);
      out[i + 1] = m;
    }
    return out;
  }

  /** p-th percentile (0..100) of values (unsorted copy is sorted here); -1 when empty. */
  public static long percentile(long[] values, int n, int p) {
    if (values == null || n <= 0) return -1;
    long[] s = new long[n];
    System.arraycopy(values, 0, s, 0, n);
    java.util.Arrays.sort(s);
    int idx = (int) Math.ceil(p / 100.0 * n) - 1;
    if (idx < 0) idx = 0;
    if (idx >= n) idx = n - 1;
    return s[idx];
  }
}
