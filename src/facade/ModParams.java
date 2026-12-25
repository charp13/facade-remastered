package facade;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Comparator;
import java.util.Enumeration;
import java.util.Hashtable;
import java.util.List;

import wm.WorkingMemory;

import dramaman.runtime.StoryMemory;

/**
 * Structured catalog of every decoded game parameter (game_internals section 2), plus a raw reflection
 * inspector for power users.
 *
 * Metadata (all(), byGroup(), find()) is EDT-safe. Current values: ModSnapshot.latest().paramValues[i]
 * (same order as all(), refreshed on the slow poll). set() is EDT-safe (validates, then enqueues).
 */
public final class ModParams {
  public static final int TYPE_INT = 0, TYPE_FLOAT = 1, TYPE_BOOL = 2, TYPE_LONG = 3, TYPE_STRING = 4;
  public static final String[] TYPE_NAMES = { "int", "float", "boolean", "long", "string" };

  public static final int ACCESS_EDITABLE = 0, ACCESS_READ_ONLY = 1, ACCESS_NO_EFFECT = 2;
  public static final String[] ACCESS_NAMES = { "editable", "read-only", "no effect" };

  public static final String G_THERAPY = "Therapy game";
  public static final String G_SCORES = "Therapy scores / endings";
  public static final String G_CRISIS = "Crisis calculus";
  public static final String G_STORY = "Story status";
  public static final String G_GRACE_MOOD = "Grace mood (MoodWME)";
  public static final String G_TRIP_MOOD = "Trip mood (MoodWME)";
  public static final String G_BEAT = "Current beat (BeatStatusWME)";
  public static final String[] GROUPS = { G_STORY, G_BEAT, G_GRACE_MOOD, G_TRIP_MOOD, G_THERAPY, G_SCORES, G_CRISIS };

  // targets
  private static final int T_THERAPY = 0, T_CRISIS = 1, T_STORY_STATUS = 2, T_TENSION = 3, T_MOOD_G = 4, T_MOOD_T = 5, T_BEAT_STATUS = 6;

  /** One parameter (immutable metadata). */
  public static final class Param {
    public final int index;
    /** Unique key, e.g. "TherapyGameState.currentMood", "Grace.MoodWME.type". */
    public final String key;
    public final String group;
    public final String label;
    public final String description;
    public final int type;
    public final int access;
    public final int risk;
    /** Enum values/labels, or null. */
    public final int[] enumValues;
    public final String[] enumLabels;
    /** Numeric range (NaN = unbounded). */
    public final float min, max;
    final int target;
    final String member;

    Param(int index, String key, String group, String label, String description, int type, int access, int risk,
          int[] ev, String[] el, float min, float max, int target, String member) {
      this.index = index;
      this.key = key;
      this.group = group;
      this.label = label;
      this.description = description;
      this.type = type;
      this.access = access;
      this.risk = risk;
      this.enumValues = ev;
      this.enumLabels = el;
      this.min = min;
      this.max = max;
      this.target = target;
      this.member = member;
    }

    public boolean editable() {
      return access == ACCESS_EDITABLE;
    }

    public String typeName() {
      return TYPE_NAMES[type];
    }

    public String accessName() {
      return ACCESS_NAMES[access];
    }

    /** Enum label for a raw value text, or null. */
    public String enumLabel(String raw) {
      if (enumValues == null || raw == null) return null;
      try {
        int v = Integer.parseInt(raw.trim());
        for (int i = 0; i < enumValues.length; i++) if (enumValues[i] == v) return enumLabels[i];
      } catch (Throwable ignored) {
      }
      return null;
    }

    /** "3 (Anxious)" style display text. */
    public String display(String raw) {
      if (raw == null) return "-";
      String l = enumLabel(raw);
      return l == null ? raw : raw + " (" + l + ")";
    }

    /** Current value from the latest snapshot (EDT-safe). */
    public String current() {
      String[] v = ModSnapshot.latest().paramValues;
      return index < v.length ? v[index] : null;
    }

    public String toString() {
      return label;
    }
  }

  // ---------------------------------------------------------------- enums

  static final int[] E_TOPIC_V = { 58, 59, 60, 61 };
  static final String[] E_TOPIC_L = { "none", "Artist/Advertising", "Facade (appearances)", "Rocky marriage" };
  static final int[] E_FOCUS_V = { -1, 0, 1, 2 };
  static final String[] E_FOCUS_L = { "none", "Grace", "Trip", "Relationship" };
  static final int[] E_WHO_V = { -1, 0, 1, 2, 3 };
  static final String[] E_WHO_L = { "none", "Grace", "Trip", "Grace or Trip", "anyone" };
  static final int[] E_CHAR_V = { -1, 0, 1, 2 };
  static final String[] E_CHAR_L = { "none", "Grace", "Trip", "Player" };
  static final int[] E_TMOOD_V = { -1, 0, 1, 2, 3, 4, 5, 6, 7 };
  static final String[] E_TMOOD_L = { "none", "Grace angry", "Grace sad", "Grace furious", "Grace upset", "Trip angry", "Trip sad", "Trip furious", "Trip upset" };
  static final int[] E_PP_V = { -1, 0, 1 };
  static final String[] E_PP_L = { "unset", "past", "present" };
  static final int[] E_MIXIN_V = { -1, 0, 1, 2, 3, 4, 5, 6, 7 };
  static final String[] E_MIXIN_L = { "none", "test", "redirect", "cajole", "strong mood", "short custom", "repeat version", "accusation", "misc autonomous" };
  static final int[] E_AFF_V = { -2, -1, 0, 1, 2 };
  static final String[] E_AFF_L = { "Grace (strong)", "Grace", "Neutral", "Trip", "Trip (strong)" };
  static final int[] E_MOOD_V = { 0, 1, 2, 3, 4, 5 };
  static final int[] E_STR_V = { 0, 1, 2, 3 };
  static final int[] E_BSTAT_V = { 0, 1, 2, 3, 4, 5, 6 };
  static final int[] E_ABORT_V = { 0, 1, 2, 3, 4, 5 };
  static final int[] E_META_V = { 0, 1 };
  static final String[] E_META_L = { "never connected (self/each other)", "dysfunctional relationship" };
  static final int[] E_SEG_V = { 1, 2, 3 };
  static final String[] E_SEG_L = { "segment 1", "segment 2", "segment 3" };

  private static Param[] all;

  private ModParams() {}

  // ---------------------------------------------------------------- catalog

  /** All parameters, grouped in GROUPS order. EDT-safe. */
  public static synchronized Param[] all() {
    if (all != null) return all;
    ArrayList l = new ArrayList();
    buildStory(l);
    buildBeat(l);
    buildMood(l, T_MOOD_G, "Grace", G_GRACE_MOOD);
    buildMood(l, T_MOOD_T, "Trip", G_TRIP_MOOD);
    buildTherapy(l);
    buildScores(l);
    buildCrisis(l);
    all = (Param[]) l.toArray(new Param[l.size()]);
    return all;
  }

  public static Param[] byGroup(String group) {
    Param[] a = all();
    ArrayList out = new ArrayList();
    for (int i = 0; i < a.length; i++) if (a[i].group.equals(group)) out.add(a[i]);
    return (Param[]) out.toArray(new Param[out.size()]);
  }

  /** By key (exact) or label (case-insensitive). */
  public static Param find(String keyOrLabel) {
    Param[] a = all();
    for (int i = 0; i < a.length; i++) if (a[i].key.equals(keyOrLabel)) return a[i];
    for (int i = 0; i < a.length; i++) if (a[i].label.equalsIgnoreCase(keyOrLabel)) return a[i];
    return null;
  }

  private static void add(ArrayList l, int target, String member, String key, String group, String label, String desc,
                          int type, int access, int risk, int[] ev, String[] el, float min, float max) {
    l.add(new Param(l.size(), key, group, label, desc, type, access, risk, ev, el, min, max, target, member));
  }

  private static void addEnum(ArrayList l, int target, String member, String key, String group, String label, String desc,
                              int access, int risk, int[] ev, String[] el) {
    add(l, target, member, key, group, label, desc, TYPE_INT, access, risk, ev, el, Float.NaN, Float.NaN);
  }

  private static void addNum(ArrayList l, int target, String member, String key, String group, String label, String desc,
                             int type, int access, int risk, float min, float max) {
    add(l, target, member, key, group, label, desc, type, access, risk, null, null, min, max);
  }

  private static void buildStory(ArrayList l) {
    String g = G_STORY;
    addNum(l, T_TENSION, "TensionStoryValueWME", "Story.tension", g, "Tension (act)",
        "1 = Part I / tier 1, 2 = tier 2, 3 = crisis and Part II. Main act gate for beat choice; CrisisP1 needs 3. Trip's code also writes it.",
        TYPE_FLOAT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, 1f, 3f);
    addEnum(l, T_STORY_STATUS, "Affinity", "StoryStatusWME.affinity", g, "Affinity",
        "Which spouse the player sides with. Past tension 1, neutral is 'corrected' by Trip to a random side; the game clamps to +-1.",
        ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_AFF_V, E_AFF_L);
    addNum(l, T_STORY_STATUS, "BeatCount", "StoryStatusWME.beatCount", g, "Beat count",
        "Starts at 1, +1 per successful beat. Read by many beat preconditions.", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, 0f, 100f);
    addNum(l, T_STORY_STATUS, "CurrentBeat", "StoryStatusWME.currentBeat", g, "Current beat id",
        "Beat id of the running beat (-1 between beats). Maintained by the drama manager.", TYPE_INT, ACCESS_READ_ONLY, ModGame.RISK_RISKY, -1f, 40f);
    addNum(l, T_STORY_STATUS, "PreviousBeat", "StoryStatusWME.previousBeat", g, "Previous beat id",
        "Beat id of the last finished beat. Maintained by the drama manager.", TYPE_INT, ACCESS_READ_ONLY, ModGame.RISK_RISKY, -1f, 40f);
    addNum(l, T_STORY_STATUS, "BeatCountOfLastGreetingBeat", "StoryStatusWME.beatCountOfLastGreetingBeat", g, "Beat count at last greeting beat",
        "Topic-beat pacing bookkeeping.", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, -1f, 100f);
    addNum(l, T_STORY_STATUS, "StoryTopicBeatCount", "StoryStatusWME.storyTopicBeatCount", g, "Story-topic beats played",
        "Topic-beat pacing (max 2 topic beats per tier).", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, 0f, 20f);
    addEnum(l, T_STORY_STATUS, "StorySegment", "StoryStatusWME.storySegment", g, "Story segment",
        "Dead field: set to 1 at init and never read by game code.", ACCESS_NO_EFFECT, ModGame.RISK_SAFE, E_SEG_V, E_SEG_L);
    add(l, T_STORY_STATUS, "DramaManagerEnabled", "StoryStatusWME.dramaManagerEnabled", g, "Drama manager enabled",
        "Set true at init; never read by game code.", TYPE_BOOL, ACCESS_NO_EFFECT, ModGame.RISK_SAFE, null, null, Float.NaN, Float.NaN);
    add(l, T_STORY_STATUS, "NLPProcessingStarted", "StoryStatusWME.NLPProcessingStarted", g, "Last NLU start (ms)",
        "Timestamp of the last player-text NLU processing start (Trip's reaction pipeline).", TYPE_LONG, ACCESS_READ_ONLY, ModGame.RISK_MODERATE, null, null, Float.NaN, Float.NaN);
  }

  private static void buildBeat(ArrayList l) {
    String g = G_BEAT;
    addEnum(l, T_BEAT_STATUS, "Status", "BeatStatusWME.status", g, "Beat status",
        "Set by the game: 5 when a scene is done, 6 when it is dropped. Changed by hand, the same scene begins again; to move on use the Story page.",
        ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_BSTAT_V, ModGame.BEAT_STATUS_NAMES);
    addEnum(l, T_BEAT_STATUS, "AbortReason", "BeatStatusWME.abortReason", g, "Abort reason",
        "Reason reported when the beat is aborted.", ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_ABORT_V, ModGame.ABORT_REASON_NAMES);
    add(l, T_BEAT_STATUS, "CurBGSig", "BeatStatusWME.curBGSig", g, "Current beat goal",
        "Signature of the running beat goal.", TYPE_STRING, ACCESS_READ_ONLY, ModGame.RISK_SAFE, null, null, Float.NaN, Float.NaN);
    String[] flags = { "CommitPointReached", "GistPointReached", "TxningOut" };
    String[] flabels = { "Commit point reached", "Gist point reached", "Transitioning out" };
    String[] fdesc = {
      "Beat passed its commit point (aborting after it is less likely).",
      "The beat's gist (main point) has been delivered.",
      "The beat is playing its transition-out."
    };
    for (int i = 0; i < flags.length; i++) {
      add(l, T_BEAT_STATUS, flags[i], "BeatStatusWME." + flags[i], g, flabels[i], fdesc[i], TYPE_BOOL,
          ACCESS_EDITABLE, ModGame.RISK_MODERATE, null, null, Float.NaN, Float.NaN);
    }
    String[] mix = { "pushTooFar", "satellite", "redirectConnect", "object", "DA", "deflect", "pattern", "ltb" };
    String[] mixDesc = {
      "push-too-far reactions", "satellite-topic mix-ins", "redirect/connect mix-ins", "object reactions",
      "discourse-act reactions", "deflections", "pattern mix-ins", "long-term behaviours"
    };
    for (int i = 0; i < mix.length; i++) {
      add(l, T_BEAT_STATUS, "MixInAllowed_" + mix[i], "BeatStatusWME.mixInAllowed_" + mix[i], g, "Allow " + mixDesc[i],
          "Whether the current beat allows " + mixDesc[i] + " to interrupt it.", TYPE_BOOL, ACCESS_EDITABLE,
          ModGame.RISK_MODERATE, null, null, Float.NaN, Float.NaN);
    }
  }

  private static void buildMood(ArrayList l, int target, String who, String g) {
    String k = who + ".MoodWME.";
    addEnum(l, target, "Type", k + "type", g, "Mood type", "Drives face and body performance. The game overwrites raw edits; to keep a mood use 'Hold' on the Characters page.",
        ACCESS_EDITABLE, ModGame.RISK_SAFE, E_MOOD_V, ModGame.MOOD_TYPE_NAMES);
    addEnum(l, target, "Strength", k + "strength", g, "Mood strength", "0 barely .. 3 high.",
        ACCESS_EDITABLE, ModGame.RISK_SAFE, E_STR_V, ModGame.MOOD_STRENGTH_NAMES);
    addNum(l, target, "Alt", k + "alt", g, "Alternate variant", "-1 default; 1 selects some alternate performances.",
        TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_SAFE, -1f, 3f);
    addNum(l, target, "Priority", k + "priority", g, "Override priority",
        "A game SetMood only applies if its priority >= this. The game uses 0; the mood lock uses Integer.MAX_VALUE.",
        TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_SAFE, 0f, (float) Integer.MAX_VALUE);
    addNum(l, target, "Decay", k + "decay", g, "Decay (s)", "Seconds until the mood decays to 'decay to'. Setting restarts the timer. Never 0 while overriding.",
        TYPE_FLOAT, ACCESS_EDITABLE, ModGame.RISK_SAFE, 0f, 86400f);
    addEnum(l, target, "DecayToType", k + "decayToType", g, "Decay to", "Mood type assigned when the decay timer fires.",
        ACCESS_EDITABLE, ModGame.RISK_SAFE, E_MOOD_V, ModGame.MOOD_TYPE_NAMES);
    addNum(l, target, "BurstDecay", k + "burstDecay", g, "Burst decay (s)", "Short 'burst' mood timer (0 = none).",
        TYPE_FLOAT, ACCESS_EDITABLE, ModGame.RISK_SAFE, 0f, 600f);
    addEnum(l, target, "CharID1", k + "charID1", g, "Mood about", "Character the mood is about/directed at.",
        ACCESS_EDITABLE, ModGame.RISK_SAFE, E_CHAR_V, E_CHAR_L);
    add(l, target, "BTerminate", k + "bTerminate", g, "Force re-dispatch", "Set by burst moods to restart PerformMood; reset by the game.",
        TYPE_BOOL, ACCESS_EDITABLE, ModGame.RISK_MODERATE, null, null, Float.NaN, Float.NaN);
    addNum(l, target, "StagingConverseDist", k + "stagingConverseDist", g, "Conversation distance",
        "How far the character stands from the player (set by beats). Not a face/mood setting.",
        TYPE_FLOAT, ACCESS_READ_ONLY, ModGame.RISK_MODERATE, 0f, 300f);
  }

  private static void buildTherapy(ArrayList l) {
    String g = G_THERAPY;
    String c = "TherapyGameState.";
    addNum(l, T_THERAPY, "maxNumMixinsTimeout", c + "maxNumMixinsTimeout", g, "Max mix-ins",
        "The therapy game ends once more than this many mix-ins played (default 25). Lower it to shorten it.",
        TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_SAFE, 0f, 100f);
    addNum(l, T_THERAPY, "minNumMixinsTimeout", c + "minNumMixinsTimeout", g, "Min mix-ins before early end",
        "After this many mix-ins an early end is allowed if the score stalled (default 17).", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_SAFE, 0f, 100f);
    addNum(l, T_THERAPY, "noScoreStretchEarlyEnd", c + "noScoreStretchEarlyEnd", g, "No-score stretch for early end",
        "Early end if this many mix-ins pass without a score change (default 6).", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_SAFE, 0f, 100f);
    addNum(l, T_THERAPY, "numMixinsPlayed", c + "numMixinsPlayed", g, "Mix-ins played",
        "Counter that drives the end condition. Set above 'Max mix-ins' to end at the next check.", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, 0f, 200f);
    addEnum(l, T_THERAPY, "currentMood", c + "currentMood", g, "Therapy mood",
        "Narrative mood of the argument (not the face). Selects strong-mood dialog; sticks until the next mix-in.",
        ACCESS_EDITABLE, ModGame.RISK_SAFE, E_TMOOD_V, E_TMOOD_L);
    addEnum(l, T_THERAPY, "currentStoryTopic", c + "currentStoryTopic", g, "Story topic",
        "Topic being argued; steers mix-in choice.", ACCESS_EDITABLE, ModGame.RISK_SAFE, E_TOPIC_V, E_TOPIC_L);
    addEnum(l, T_THERAPY, "currentCharFocus", c + "currentCharFocus", g, "Character focus",
        "Whose issues are being argued; steers mix-in choice. The player's standing position also selects it.",
        ACCESS_EDITABLE, ModGame.RISK_SAFE, E_FOCUS_V, E_FOCUS_L);
    addEnum(l, T_THERAPY, "previousStoryTopic", c + "previousStoryTopic", g, "Previous topic", "Previous mix-in topic.",
        ACCESS_READ_ONLY, ModGame.RISK_MODERATE, E_TOPIC_V, E_TOPIC_L);
    addEnum(l, T_THERAPY, "previousCharFocus", c + "previousCharFocus", g, "Previous focus", "Previous mix-in focus.",
        ACCESS_READ_ONLY, ModGame.RISK_MODERATE, E_FOCUS_V, E_FOCUS_L);
    addEnum(l, T_THERAPY, "initialAccuser", c + "initialAccuser", g, "Initial accuser",
        "Who starts accusing in the therapy game. Editing before beat 33 may change the opening (unverified).",
        ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_FOCUS_V, E_FOCUS_L);
    addNum(l, T_THERAPY, "currentMixinID", c + "currentMixinID", g, "Current mix-in id", "Index into the private mix-in list. Don't edit.",
        TYPE_INT, ACCESS_READ_ONLY, ModGame.RISK_RISKY, -1f, 10000f);
    addEnum(l, T_THERAPY, "currentMixinType", c + "currentMixinType", g, "Current mix-in type", "Type of the playing mix-in.",
        ACCESS_READ_ONLY, ModGame.RISK_RISKY, E_MIXIN_V, E_MIXIN_L);
    addEnum(l, T_THERAPY, "prevMixinType", c + "prevMixinType", g, "Previous mix-in type", "Type of the previous mix-in.",
        ACCESS_READ_ONLY, ModGame.RISK_RISKY, E_MIXIN_V, E_MIXIN_L);
    addNum(l, T_THERAPY, "currentMixinDAType", c + "currentMixinDAType", g, "Current mix-in DA type", "Discourse act of the mix-in.",
        TYPE_INT, ACCESS_READ_ONLY, ModGame.RISK_RISKY, -1f, 10000f);
    add(l, T_THERAPY, "bMixinCausedByPlayer", c + "bMixinCausedByPlayer", g, "Mix-in caused by player",
        "Current mix-in was triggered by the player's input.", TYPE_BOOL, ACCESS_EDITABLE, ModGame.RISK_MODERATE, null, null, Float.NaN, Float.NaN);
    addNum(l, T_THERAPY, "currentMoodCause", c + "currentMoodCause", g, "Mood cause", "2 if caused by the player, else -1.",
        TYPE_INT, ACCESS_READ_ONLY, ModGame.RISK_MODERATE, -1f, 2f);
    addEnum(l, T_THERAPY, "currentPastPresent", c + "currentPastPresent", g, "Past/present framing", "Write-only bookkeeping.",
        ACCESS_NO_EFFECT, ModGame.RISK_SAFE, E_PP_V, E_PP_L);
    addNum(l, T_THERAPY, "numTestMixinsPlayed", c + "numTestMixinsPlayed", g, "Test mix-ins played", "Counter.", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, 0f, 200f);
    addNum(l, T_THERAPY, "numCajolesPlayed", c + "numCajolesPlayed", g, "Cajoles played", "Counter of 'come stand here' mix-ins.", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, 0f, 200f);
    addNum(l, T_THERAPY, "numLeaveRoomCajolesPlayed", c + "numLeaveRoomCajolesPlayed", g, "Leave-room cajoles played", "Counter of 'come back' mix-ins.", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, 0f, 200f);
    addNum(l, T_THERAPY, "strongMoodDialogStage", c + "strongMoodDialogStage", g, "Strong-mood dialog stage", "Internal stage counter.", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, -1f, 20f);
    addNum(l, T_THERAPY, "numTimesScoreChanged", c + "numTimesScoreChanged", g, "Score changes", "Incremented by AddToScore.", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, 0f, 200f);
    addNum(l, T_THERAPY, "lastTimeScoreChanged", c + "lastTimeScoreChanged", g, "Mix-in of last score change", "Drives the no-score early end.", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, -1f, 200f);
    addNum(l, T_THERAPY, "numSignalsPlayed", c + "numSignalsPlayed", g, "Focus signals played", "Internal.", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, 0f, 200f);
    addNum(l, T_THERAPY, "currentStagingID", c + "currentStagingID", g, "Staging id", "Therapy staging layout; editing may move where they walk (unverified).", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_RISKY, -1f, 100f);
    addNum(l, T_THERAPY, "curGraceX", c + "curGraceX", g, "Staging Grace X", "Therapy staging position.", TYPE_FLOAT, ACCESS_READ_ONLY, ModGame.RISK_RISKY, -500f, 500f);
    addNum(l, T_THERAPY, "curGraceZ", c + "curGraceZ", g, "Staging Grace Z", "Therapy staging position.", TYPE_FLOAT, ACCESS_READ_ONLY, ModGame.RISK_RISKY, -500f, 500f);
    addNum(l, T_THERAPY, "curTripX", c + "curTripX", g, "Staging Trip X", "Therapy staging position.", TYPE_FLOAT, ACCESS_READ_ONLY, ModGame.RISK_RISKY, -500f, 500f);
    addNum(l, T_THERAPY, "curTripZ", c + "curTripZ", g, "Staging Trip Z", "Therapy staging position.", TYPE_FLOAT, ACCESS_READ_ONLY, ModGame.RISK_RISKY, -500f, 500f);
    add(l, T_THERAPY, "timeTherapyGameBegan", c + "timeTherapyGameBegan", g, "Therapy start (ms)", "-1 before the therapy game.", TYPE_LONG, ACCESS_READ_ONLY, ModGame.RISK_SAFE, null, null, Float.NaN, Float.NaN);
  }

  private static void buildScores(ArrayList l) {
    String g = G_SCORES;
    String c = "TherapyGameState.";
    addNum(l, T_THERAPY, "calculusScoreThreshold", c + "calculusScoreThreshold", g, "Revelation threshold",
        "Per-focus score sum needed for a revelation (default 1). Also the bonus for a helpful crisis answer.",
        TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_SAFE, 0f, 20f);
    String[] topics = { "AA", "F", "RM" };
    String[] tl = { "Artist/Advertising", "Facade", "Rocky marriage" };
    String[] foci = { "G", "T", "R" };
    String[] fl = { "Grace", "Trip", "Relationship" };
    for (int t = 0; t < 3; t++) {
      for (int f = 0; f < 3; f++) {
        String n = "calculusScore_" + topics[t] + "_" + foci[f];
        addNum(l, T_THERAPY, n, c + n, g, "Score " + tl[t] + " / " + fl[f],
            "Revelation score for this topic and focus. Revelations need the per-focus sum over topics >= threshold. Key ending lever.",
            TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_SAFE, -20f, 20f);
      }
    }
    for (int t = 0; t < 3; t++) {
      for (int f = 0; f < 3; f++) {
        String n = "calculusScoreWhenCtr_" + topics[t] + "_" + foci[f];
        addNum(l, T_THERAPY, n, c + n, g, "When " + tl[t] + " / " + fl[f],
            "Mix-in counter when that score last changed (orders revelations). Set >= 0 when forcing scores.",
            TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_SAFE, -1f, 200f);
      }
    }
    for (int t = 0; t < 3; t++) {
      for (int f = 0; f < 3; f++) {
        String n = "bDidRevelationOutburst_" + topics[t] + "_" + foci[f];
        add(l, T_THERAPY, n, c + n, g, "Outburst done " + tl[t] + " / " + fl[f], "Whether that revelation outburst played.",
            TYPE_BOOL, ACCESS_EDITABLE, ModGame.RISK_MODERATE, null, null, Float.NaN, Float.NaN);
      }
    }
  }

  private static void buildCrisis(ArrayList l) {
    String g = G_CRISIS;
    String c = "CrisisCalculus.";
    String pre = " Computed at the start of the crisis; edits before it are overwritten, edits after it affect the therapy game, revelations and ending.";
    addNum(l, T_CRISIS, "gpta", c + "gpta", g, "Grace provocation affinity", "Sum of affinity effects of provocative content bugging Grace." + pre, TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, -100f, 100f);
    addNum(l, T_CRISIS, "tpta", c + "tpta", g, "Trip provocation affinity", "Sum of affinity effects of provocative content bugging Trip." + pre, TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, -100f, 100f);
    addNum(l, T_CRISIS, "gbp", c + "gbp", g, "Grace button pushes", "Sum of button pushes against Grace." + pre, TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, -100f, 100f);
    addNum(l, T_CRISIS, "tbp", c + "tbp", g, "Trip button pushes", "Sum of button pushes against Trip." + pre, TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, -100f, 100f);
    addEnum(l, T_CRISIS, "mostBuggedChr", c + "mostBuggedChr", g, "Most bugged character", "Who the player bugged most." + pre, ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_CHAR_V, E_CHAR_L);
    addEnum(l, T_CRISIS, "focusStoryTopic", c + "focusStoryTopic", g, "Crisis topic", "What the crisis argues about." + pre, ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_TOPIC_V, E_TOPIC_L);
    addEnum(l, T_CRISIS, "focusMetaTopic", c + "focusMetaTopic", g, "Crisis meta-topic", "Underlying problem." + pre, ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_META_V, E_META_L);
    addEnum(l, T_CRISIS, "initialAccuserChr", c + "initialAccuserChr", g, "Initial accuser", "Crisis accusation sequence." + pre, ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_CHAR_V, E_CHAR_L);
    addEnum(l, T_CRISIS, "initialAccusedChr", c + "initialAccusedChr", g, "Initially accused", "Crisis accusation sequence." + pre, ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_CHAR_V, E_CHAR_L);
    addEnum(l, T_CRISIS, "secondAccuserChr", c + "secondAccuserChr", g, "Second accuser", "Crisis accusation sequence." + pre, ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_CHAR_V, E_CHAR_L);
    addEnum(l, T_CRISIS, "secondAccusedChr", c + "secondAccusedChr", g, "Second accused", "Crisis accusation sequence." + pre, ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_CHAR_V, E_CHAR_L);
    addNum(l, T_CRISIS, "dramaticQuestion", c + "dramaticQuestion", g, "Big question", "The 'big question' asked to the player (enum values unverified)." + pre, TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_RISKY, -1f, 1000f);
    addEnum(l, T_CRISIS, "dramaticQuestionWho", c + "dramaticQuestionWho", g, "Big question asker", "Who asks the big question." + pre, ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_CHAR_V, E_CHAR_L);
    add(l, T_CRISIS, "bWantYesToBigQuestion", c + "bWantYesToBigQuestion", g, "Wants 'yes' to big question", "Big-question bookkeeping.", TYPE_BOOL, ACCESS_EDITABLE, ModGame.RISK_MODERATE, null, null, Float.NaN, Float.NaN);
    add(l, T_CRISIS, "bGotYesNoAnswerToBigQuestion", c + "bGotYesNoAnswerToBigQuestion", g, "Got yes/no answer", "Big-question bookkeeping.", TYPE_BOOL, ACCESS_EDITABLE, ModGame.RISK_MODERATE, null, null, Float.NaN, Float.NaN);
    add(l, T_CRISIS, "bGotRightAnswerToBigQuestion", c + "bGotRightAnswerToBigQuestion", g, "Got right answer", "Big-question bookkeeping.", TYPE_BOOL, ACCESS_EDITABLE, ModGame.RISK_MODERATE, null, null, Float.NaN, Float.NaN);
    add(l, T_CRISIS, "bGotHelpfulAnswerToBigQuestion", c + "bGotHelpfulAnswerToBigQuestion", g, "Got helpful answer",
        "A helpful answer gives a therapy score head start (= threshold).", TYPE_BOOL, ACCESS_EDITABLE, ModGame.RISK_MODERATE, null, null, Float.NaN, Float.NaN);
    addNum(l, T_CRISIS, "overallConstructiveness", c + "overallConstructiveness", g, "Constructiveness", "How constructive the player was." + pre, TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_MODERATE, -100f, 100f);
    addEnum(l, T_CRISIS, "whoSelfRevelation", c + "whoSelfRevelation", g, "Self-revelation by", "Self-revelation used by endings.", ACCESS_EDITABLE, ModGame.RISK_MODERATE, E_CHAR_V, E_CHAR_L);
    addNum(l, T_CRISIS, "whichSelfRevelation", c + "whichSelfRevelation", g, "Self-revelation id", "Which self-revelation (enum unverified).", TYPE_INT, ACCESS_EDITABLE, ModGame.RISK_RISKY, -1f, 100f);
    add(l, T_CRISIS, "bFuriousOrUpsetAtEndOfCrisis", c + "bFuriousOrUpsetAtEndOfCrisis", g, "Furious/upset after crisis", "Ending bookkeeping.", TYPE_BOOL, ACCESS_EDITABLE, ModGame.RISK_MODERATE, null, null, Float.NaN, Float.NaN);
    addNum(l, T_CRISIS, "firstPostGreetingBeatCtr", c + "firstPostGreetingBeatCtr", g, "First post-greeting beat #", "Bookkeeping.", TYPE_INT, ACCESS_READ_ONLY, ModGame.RISK_MODERATE, -1f, 100f);
    addNum(l, T_CRISIS, "firstT2BeatCtr", c + "firstT2BeatCtr", g, "First tier-2 beat #", "Bookkeeping.", TYPE_INT, ACCESS_READ_ONLY, ModGame.RISK_MODERATE, -1f, 100f);
  }

  // ---------------------------------------------------------------- get / set

  private static Object targetObject(int target) {
    switch (target) {
      case T_STORY_STATUS: return ModGame.storyStatus();
      case T_MOOD_G: return ModGame.moodWME(ModGame.GRACE);
      case T_MOOD_T: return ModGame.moodWME(ModGame.TRIP);
      case T_BEAT_STATUS: return ModGame.beatStatusWME();
      default: return null;
    }
  }

  private static Class staticClass(int target) {
    if (target == T_THERAPY) return ModGame.loadClass("facade.util.TherapyGameState");
    if (target == T_CRISIS) return ModGame.loadClass("facade.util.CrisisCalculus");
    return null;
  }

  /** Reads one value as text ("n/a" if its WME does not exist yet). Worker (or EDT for statics). */
  public static String read(Param p) {
    try {
      if (p.target == T_THERAPY || p.target == T_CRISIS) {
        Object v = staticClass(p.target).getField(p.member).get(null);
        return fmtValue(v);
      }
      if (p.target == T_TENSION) {
        float t = ModGame.tension();
        return Float.isNaN(t) ? "n/a" : ModGame.fmt(t);
      }
      Object o = targetObject(p.target);
      if (o == null) return "n/a";
      Method m = findMethod(o.getClass(), "get" + p.member, 0);
      if (m == null) return "n/a";
      return fmtValue(m.invoke(o, new Object[0]));
    } catch (Throwable t) {
      return "err: " + t;
    }
  }

  private static String fmtValue(Object v) {
    if (v == null) return "null";
    if (v instanceof Float) return ModGame.fmt(((Float) v).floatValue());
    return v.toString();
  }

  /** Worker only (slow poll): values for all() in order. */
  static String[] readAllValues() {
    Param[] a = all();
    String[] out = new String[a.length];
    for (int i = 0; i < a.length; i++) out[i] = read(a[i]);
    return out;
  }

  /** Validates and sets a parameter (EDT-safe; enqueues). Read-only / no-effect params are refused. */
  public static String set(final Param p, final String value) {
    if (p == null) return "Unknown parameter";
    if (p.access == ACCESS_READ_ONLY) return p.label + " is read-only";
    if (p.access == ACCESS_NO_EFFECT) return p.label + " has no effect in the game (not written)";
    final Object parsed;
    try {
      parsed = parse(p, value);
    } catch (Throwable t) {
      return p.label + ": " + t.getMessage();
    }
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Set " + p.label, new ModTask() {
        public String run() {
          return set(p, value);
        }
      });
    }
    try {
      if (p.target == T_THERAPY || p.target == T_CRISIS) {
        Field f = staticClass(p.target).getField(p.member);
        if (Modifier.isFinal(f.getModifiers())) return p.label + " is final";
        f.set(null, parsed);
      } else if (p.target == T_TENSION) {
        StoryMemory m = ModGame.storyMemory();
        if (m == null) return "No story memory";
        m.setStoryValue("TensionStoryValueWME", ((Float) parsed).floatValue());
      } else {
        Object o = targetObject(p.target);
        if (o == null) return p.label + ": the WME does not exist yet";
        Method m = findMethod(o.getClass(), "set" + p.member, 1);
        if (m == null) return p.label + ": no setter";
        m.invoke(o, new Object[] { parsed });
        if ((p.target == T_MOOD_G || p.target == T_MOOD_T) && ModMood.isLocked(p.target == T_MOOD_G ? 0 : 1)) {
          return p.label + " = " + p.display(value.trim()) + " (note: mood lock re-asserts type/strength/priority/decay)";
        }
      }
      return p.label + " = " + p.display(value.trim());
    } catch (Throwable t) {
      return "Set " + p.label + " failed: " + t;
    }
  }

  public static String set(String keyOrLabel, String value) {
    Param p = find(keyOrLabel);
    if (p == null) return "Unknown parameter '" + keyOrLabel + "'";
    return set(p, value);
  }

  private static Object parse(Param p, String value) throws Exception {
    if (value == null) throw new Exception("no value");
    String v = value.trim();
    switch (p.type) {
      case TYPE_BOOL:
        if (v.equalsIgnoreCase("true") || v.equals("1")) return Boolean.TRUE;
        if (v.equalsIgnoreCase("false") || v.equals("0")) return Boolean.FALSE;
        throw new Exception("expected true/false");
      case TYPE_INT: {
        int i;
        try {
          i = Integer.parseInt(v);
        } catch (NumberFormatException e) {
          throw new Exception("expected an integer");
        }
        if (p.enumValues != null) {
          boolean ok = false;
          for (int k = 0; k < p.enumValues.length; k++) if (p.enumValues[k] == i) ok = true;
          if (!ok) throw new Exception("value must be one of " + enumList(p));
        } else checkRange(p, i);
        return new Integer(i);
      }
      case TYPE_FLOAT: {
        float f;
        try {
          f = Float.parseFloat(v);
        } catch (NumberFormatException e) {
          throw new Exception("expected a number");
        }
        if (!ModGame.finite(f)) throw new Exception("must be finite");
        checkRange(p, f);
        return new Float(f);
      }
      case TYPE_LONG:
        try {
          return new Long(Long.parseLong(v));
        } catch (NumberFormatException e) {
          throw new Exception("expected an integer");
        }
      default:
        return v;
    }
  }

  private static void checkRange(Param p, float x) throws Exception {
    if (!Float.isNaN(p.min) && x < p.min) throw new Exception("minimum is " + p.min);
    if (!Float.isNaN(p.max) && x > p.max) throw new Exception("maximum is " + p.max);
  }

  private static String enumList(Param p) {
    StringBuffer sb = new StringBuffer();
    for (int i = 0; i < p.enumValues.length; i++) {
      if (i > 0) sb.append(", ");
      sb.append(p.enumValues[i]).append('=').append(p.enumLabels[i]);
    }
    return sb.toString();
  }

  private static Method findMethod(Class c, String name, int args) {
    Method[] ms = c.getMethods();
    for (int i = 0; i < ms.length; i++) {
      if (ms[i].getName().equals(name) && ms[i].getParameterTypes().length == args) return ms[i];
    }
    return null;
  }

  // =====================================================================================
  // Raw inspector (power users)
  // =====================================================================================

  /** Classes offered in the raw static inspector. */
  public static final String[] RAW_CLASSES = {
    "facade.util.TherapyGameState", "facade.util.CrisisCalculus", "dramaman.runtime.DramaManager",
    "facade.util.BeatConstants", "facade.util.SpriteID", "facade.util.MusicDefs", "facade.util.DAType",
    "facade.util.FullExpressions", "facade.util.TherapyGameConstants", "dramaman.runtime.DramaManagerConstants"
  };

  /** One raw public static field. */
  public static final class RawField {
    public final String name;
    public final String type;
    public final String value;
    public final boolean editable;

    RawField(String name, String type, String value, boolean editable) {
      this.name = name;
      this.type = type;
      this.value = value;
      this.editable = editable;
    }
  }

  /** True if the class has no non-final public static fields (pure constant table: never editable). */
  public static boolean isConstantOnly(String className) {
    Class c = ModGame.loadClass(className);
    if (c == null) return true;
    Field[] fs = c.getFields();
    for (int i = 0; i < fs.length; i++) {
      int m = fs[i].getModifiers();
      if (Modifier.isStatic(m) && !Modifier.isFinal(m)) return false;
    }
    return true;
  }

  /** Public static fields sorted by name. EDT-safe (no game locks). */
  public static RawField[] rawStatics(String className) {
    ArrayList out = new ArrayList();
    Class c = ModGame.loadClass(className);
    if (c == null) return new RawField[0];
    Field[] fs = c.getFields();
    Arrays.sort(fs, new Comparator() {
      public int compare(Object a, Object b) {
        return ((Field) a).getName().compareToIgnoreCase(((Field) b).getName());
      }
    });
    for (int i = 0; i < fs.length; i++) {
      int m = fs[i].getModifiers();
      if (!Modifier.isStatic(m)) continue;
      String type = fs[i].getType().getName();
      int dot = type.lastIndexOf('.');
      if (dot >= 0) type = type.substring(dot + 1);
      String v;
      boolean ed = !Modifier.isFinal(m) && simpleType(fs[i].getType());
      try {
        v = fmtValue(fs[i].get(null));
      } catch (Throwable t) {
        v = "<" + t + ">";
        ed = false;
      }
      out.add(new RawField(fs[i].getName(), type, v, ed));
    }
    return (RawField[]) out.toArray(new RawField[out.size()]);
  }

  private static boolean simpleType(Class t) {
    return t == Integer.TYPE || t == Float.TYPE || t == Boolean.TYPE || t == Long.TYPE || t == Double.TYPE
        || t == Short.TYPE || t == Byte.TYPE || "java.lang.String".equals(t.getName());
  }

  /** Sets a raw public static non-final field (EDT-safe; enqueues). */
  public static String rawSetStatic(final String className, final String field, final String value) {
    if (!ModEngine.isWorkerThread()) {
      return ModEngine.enqueue("Set " + field, new ModTask() {
        public String run() {
          return rawSetStatic(className, field, value);
        }
      });
    }
    try {
      Class c = ModGame.loadClass(className);
      if (c == null) return "No class " + className;
      Field f = c.getField(field);
      int m = f.getModifiers();
      if (!Modifier.isStatic(m) || Modifier.isFinal(m)) return field + " is not writable (constant)";
      Class t = f.getType();
      String v = value == null ? "" : value.trim();
      if (t == Integer.TYPE) f.setInt(null, Integer.parseInt(v));
      else if (t == Float.TYPE) f.setFloat(null, Float.parseFloat(v));
      else if (t == Boolean.TYPE) f.setBoolean(null, "true".equalsIgnoreCase(v) || "1".equals(v));
      else if (t == Long.TYPE) f.setLong(null, Long.parseLong(v));
      else if (t == Double.TYPE) f.setDouble(null, Double.parseDouble(v));
      else if (t == Short.TYPE) f.setShort(null, Short.parseShort(v));
      else if (t == Byte.TYPE) f.setByte(null, Byte.parseByte(v));
      else if ("java.lang.String".equals(t.getName())) f.set(null, v);
      else return "Unsupported type " + t.getName();
      return className.substring(className.lastIndexOf('.') + 1) + "." + field + " = " + v;
    } catch (Throwable t) {
      return "Set failed: " + t;
    }
  }

  /** Registered working-memory names (sorted). EDT-safe. */
  public static String[] memoryNames() {
    ArrayList names = new ArrayList();
    try {
      Field f = ModGame.declaredField(ModGame.loadClass("wm.WorkingMemory"), "workingMemoryRegistry");
      Object o = f == null ? null : f.get(null);
      if (o instanceof Hashtable) {
        Enumeration e = ((Hashtable) o).keys();
        while (e.hasMoreElements()) names.add(String.valueOf(e.nextElement()));
      }
    } catch (Throwable ignored) {
    }
    if (names.size() == 0) {
      names.add("GraceMemory");
      names.add("TripMemory");
      names.add("PlayerMemory");
      names.add("StoryMemory");
      names.add("BeatMemory");
    }
    Collections.sort(names);
    return (String[]) names.toArray(new String[names.size()]);
  }

  /** {className, count} of WMEs in a memory. Worker preferred (brief memory lock). */
  public static List wmeClasses(String memoryName) {
    ArrayList out = new ArrayList();
    WorkingMemory m = ModGame.memory(memoryName);
    if (m == null) return out;
    try {
      Field f = ModGame.declaredField(ModGame.loadClass("wm.WorkingMemory"), "memory");
      Object o = f == null ? null : f.get(m);
      if (o instanceof Hashtable) {
        Hashtable ht = (Hashtable) o;
        // Every WorkingMemory mutator is synchronized on the memory, so this brief lock gives a consistent count
        // (the per-class LinkedLists are mutated in place by ABL threads). Only pure-Java reads under the lock.
        synchronized (m) {
          Enumeration keys = ht.keys();
          while (keys.hasMoreElements()) {
            String k = String.valueOf(keys.nextElement());
            Object val = ht.get(k);
            int n = val instanceof List ? ((List) val).size() : 0;
            if (n > 0) out.add(new Object[] { k, new Integer(n) });
          }
        }
      }
    } catch (Throwable ignored) {
    }
    Collections.sort(out, new Comparator() {
      public int compare(Object a, Object b) {
        return ((String) ((Object[]) a)[0]).compareToIgnoreCase((String) ((Object[]) b)[0]);
      }
    });
    return out;
  }

  /** Text dump of all WMEs of a class in a memory (all instance fields via reflection). Worker preferred. */
  public static String dumpWMEs(String memoryName, String wmeClass) {
    StringBuffer sb = new StringBuffer(512);
    List list = ModGame.wmes(memoryName, wmeClass);
    sb.append(memoryName).append(" / ").append(wmeClass).append(" : ").append(list.size()).append(" WME(s)\n");
    for (int i = 0; i < list.size(); i++) {
      sb.append("--- #").append(i).append(" ---\n");
      sb.append(dumpFields(list.get(i)));
    }
    return sb.toString();
  }

  /** Async dump: callback receives the String on the worker thread. EDT-safe. */
  public static void dumpWMEsAsync(final String memoryName, final String wmeClass, ModEngine.Callback cb) {
    ModEngine.query("Dump " + wmeClass, new ModEngine.Query() {
      public Object query() {
        return dumpWMEs(memoryName, wmeClass);
      }
    }, cb);
  }

  /** Async class list: callback receives the List of {className, Integer count}. EDT-safe. */
  public static void wmeClassesAsync(final String memoryName, ModEngine.Callback cb) {
    ModEngine.query("WME classes " + memoryName, new ModEngine.Query() {
      public Object query() {
        return wmeClasses(memoryName);
      }
    }, cb);
  }

  public static String dumpFields(Object o) {
    if (o == null) return "null\n";
    StringBuffer sb = new StringBuffer(256);
    Class c = o.getClass();
    while (c != null && !"java.lang.Object".equals(c.getName())) {
      Field[] fs = c.getDeclaredFields();
      for (int i = 0; i < fs.length; i++) {
        if (Modifier.isStatic(fs[i].getModifiers())) continue;
        sb.append("  ").append(fs[i].getName()).append(" = ");
        try {
          fs[i].setAccessible(true);
          sb.append(String.valueOf(fs[i].get(o)));
        } catch (Throwable t) {
          sb.append('<').append(t.toString()).append('>');
        }
        sb.append('\n');
      }
      c = c.getSuperclass();
    }
    return sb.toString();
  }
}
