package facade;

import java.awt.Color;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashMap;

import javax.swing.JComboBox;
import javax.swing.JPanel;
import javax.swing.ListSelectionModel;
import javax.swing.SwingUtilities;
import javax.swing.event.ListSelectionEvent;
import javax.swing.event.ListSelectionListener;

/**
 * AI page (experimental, notes/llm_integration.md section 7): enable switch with a privacy note, helper and sign-in
 * status, the three feature modes, provider / models / effort / deadlines, voices with a voice test, a dry-run test
 * box (the game's template DAs next to the model's, nothing committed), the live utterance table, director notes and
 * weights, and counters. Everything here only changes settings or posts to ModAi; nothing blocks the EDT.
 */
final class ModUiAi extends ModUiPage {
  private ModUiKit.Switch enable;
  private ModUiKit.Badge stateBadge;
  private ModUiKit.KV helper;
  private int kHelper, kProvider, kAuth, kModel, kCorpus, kTts, kVoices, kErr, kHook, kGate, kFloor;
  private ModUiKit.Seg understandingSeg, answersSeg, directorSeg, providerSeg;
  private final ArrayList featureGated = new ArrayList();
  private ModUiKit.Field dlNlu, dlAnswer, dlDirector;
  private JComboBox[] modelCombo = new JComboBox[3];
  private ModUiKit.Seg[] effortSeg = new ModUiKit.Seg[3];
  private ModUiKit.Field ollamaUrl, ollamaModel;
  private ModUiKit.Field rate, volume, mouthShapes;
  private ModUiKit.Text voiceResult;
  private ModUiKit.Field tryField;
  private ModUiKit.Text tryStatus;
  private ModUiKit.Text tTpl, tMdl, tInfo, tGist, tStatus, tAssist;
  private ModUiKit.RowsModel liveModel;
  private ModUiKit.Table liveTable;
  private ModUiKit.Text liveDetail;
  private ModAi.Row[] shownRows;
  private ModUiKit.Text dirState, dirNotes;
  private ModUiKit.RowsModel weightModel;
  private ModUiKit.KV counters;
  private int kUtt, kReq, kFall, kPlayed, kP50, kP95, kLog;
  private int lastEnabled = -1;

  static final String[] U_LABELS = { "Off", "Shadow", "Assist" };
  static final String[] A_LABELS = { "Off", "Recorded lines", "Generated + voice" };
  static final String[] D_LABELS = { "Off", "On" };
  static final String[] P_LABELS = { "Claude", "Ollama (local)", "None" };
  static final String[] E_LABELS = { "low", "medium", "high" };

  ModUiAi() {
    super("ai", "AI", "Remastered writes a new evening while you play; Enhanced adds AI to the original story; Classic "
        + "leaves the 2005 game alone.",
        ModUiTheme.G_CHAT);
  }

  private static final String[] MODE_VALUES = { "remaster", "enhanced", "classic" };
  private ModUiKit.KV story;
  private ModUiKit.Text sceneNote;
  private final ArrayList remote = new ArrayList();
  private int remoteOn = -1;
  private int stageChar;

  /** What this evening runs as; a mode picked here only counts from the next start. */
  private final boolean remaster = ModScene.tonight();

  private static int modeIndex() {
    return indexOf(MODE_VALUES, ModScene.mode());
  }

  // ---- who does what tonight, in plain words (settings: notes/choices.md)

  private ModUiKit.Card tonightCard() {
    ModUiKit.Card c = new ModUiKit.Card("Tonight's cast", ModUiTheme.G_STAR);
    ModUiKit.KV kv = new ModUiKit.KV(110);
    kv.set(kv.row("Writes"), writer(), null);
    kv.set(kv.row("Runs the drama"), drama(), null);
    kv.set(kv.row("Grace's voice"), speaker("grace"), null);
    kv.set(kv.row("Trip's voice"), speaker("trip"), null);
    c.add(kv);
    c.add(ModUiKit.text("As chosen in the launcher. To change it, close the game and choose there."));
    return c;
  }

  static String writer() {
    String b = ModSettings.get("ai.brain", "auto").trim();
    if (b.equals("claude")) return model("claude", ModSettings.get("ai.claude.model", "claude-opus-5-6").trim());
    if (b.equals("deepseek")) return model("deepseek", ModSettings.get("ai.brain.model", "deepseek-flash").trim());
    return model("local", ModAi.ollamaModel());
  }

  static String drama() {
    String d = ModSettings.get("ai.drama", "").trim();
    if (d.length() == 0 || d.equals("same")) return writer();
    if (d.equals("cards")) return "Tonight's story card, without AI";
    int i = d.indexOf(':');
    return i < 0 ? d : model(d.substring(0, i), d.substring(i + 1));
  }

  /** claude-opus-5-6 -> Claude Opus 5.6; a model on this PC keeps its exact name. */
  private static String model(String who, String id) {
    if (!who.equals("claude") && !who.equals("deepseek")) return id.length() == 0 ? "A model on this PC" : id + ", on this PC";
    java.util.StringTokenizer st = new java.util.StringTokenizer(id, "-");
    StringBuffer b = new StringBuffer();
    boolean number = false;
    while (st.hasMoreTokens()) {
      String w = st.nextToken();
      boolean n = Character.isDigit(w.charAt(0));
      if (b.length() > 0) b.append(n && number ? '.' : ' ');
      b.append(w.equals("deepseek") ? "DeepSeek" : Character.toUpperCase(w.charAt(0)) + w.substring(1));
      number = n;
    }
    return b.toString();
  }

  /** "breeze:marlowe" -> "Marlowe, on this PC". */
  static String speaker(String who) {
    String v = ModSettings.get("ai.speaker." + who, "").trim(), engine = "", old = ModSettings.get("ai.voice." + who, "").trim();
    int i = v.indexOf(':');
    if (i >= 0) {
      engine = v.substring(0, i);
      v = v.substring(i + 1).trim();
    } else if (v.length() > 0) {
      engine = v;
      v = "";
    } else if ("elevenlabs".equals(ModSettings.get("ai.voices", "local"))) {
      engine = "elevenlabs";
      v = ModSettings.get("ai.eleven." + who, "").trim();
    } else {
      v = old;
    }
    if (engine.equals("none")) return "None, only subtitles";
    if (engine.equals("elevenlabs")) {
      String name = v.equals(ModSettings.get("ai.eleven." + who, "").trim()) ? ModSettings.get("ai.eleven." + who + "Name", "").trim() : "";
      return (name.length() > 0 ? name : v.length() > 0 ? v : "Standard voice") + ", ElevenLabs";
    }
    if (engine.equals("windows")) return v.replaceFirst("^Microsoft ", "").replaceFirst(" Desktop$", "") + ", Windows voice";
    String name = v.length() == 0 ? "Standard voice" : Character.toUpperCase(v.charAt(0)) + v.substring(1);
    return name + (engine.startsWith("qwen3") ? ", Qwen3 on this PC" : engine.equals("kokoro") ? ", Kokoro on this PC" : ", on this PC");
  }

  private ModUiKit.Card remasterCard() {
    ModUiKit.Card c = new ModUiKit.Card("Fa\u00e7ade Remastered", ModUiTheme.G_CHAT);
    ModUiKit.Seg mode = new ModUiKit.Seg(new String[] { "Remastered (AI evening)", "Enhanced (original + AI)", "Classic" },
        ModUiKit.range(0, 3), true, null, new ModUiKit.Pick() {
      public void picked(int v) {
        ModSettings.nextMode(MODE_VALUES[v]);
        ModUi.toast("Saved: takes effect the next time the game starts", ModLog.INFO);
      }
    });
    mode.setSelectedValue(modeIndex());
    c.add(mode);
    c.add(ModUiKit.dim("Counts from the next start of the game."));
    if (!remaster) return c; // the rest belongs to a Remastered evening
    story = storyRows();
    c.add(story);
    c.add(ModUiKit.caption("Director's note (spoilers)"));
    sceneNote = new ModUiKit.Text("-", ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
    c.add(sceneNote);
    c.add(ModUiKit.caption("Stage remote: direct them yourself (while the evening runs)"));
    ModUiKit.Seg who = new ModUiKit.Seg(new String[] { "Grace", "Trip" }, ModUiKit.range(0, 2), true, null, new ModUiKit.Pick() {
      public void picked(int v) {
        stageChar = v;
      }
    });
    who.setSelectedValue(0);
    c.add(who);
    String[] verbs = { "approach_player", "approach_spouse", "step_back", "turn_away", "cross_arms", "hands_on_hips", "open_arms", "arms_down",
      "shrug", "point", "plead", "cry", "kneel", "stand_up", "go_window", "go_bar", "go_couch", "storm_kitchen", "come_back", "make_drinks" };
    JPanel b = ModUiKit.wrap(6, 6);
    for (int i = 0; i < verbs.length; i++) {
      final String verb = verbs[i];
      ModUiKit.Btn v = ModUiKit.btn(ModGame.humanize(verb), -1, new ModUiKit.Act() {
        void run() {
          if (stageChar == ModGame.GRACE && (verb.equals("kneel") || verb.equals("stand_up"))) ModUi.toast("Only Trip can kneel", ModLog.WARN);
          else ModStage.doAct(-1, stageChar, verb, null);
        }
      });
      if (verb.equals("make_drinks")) v.tip("Always Trip");
      remote.add(v);
      b.add(v);
    }
    c.add(b);
    return c;
  }

  /** How tonight's story stands (Remastered); also on the Dashboard. */
  static ModUiKit.KV storyRows() {
    String[] rows = { "Story engine", "Tonight", "Act", "Tension", "Grace & you", "Trip & you", "Grace & Trip" };
    ModUiKit.KV kv = new ModUiKit.KV(118);
    for (int i = 0; i < rows.length; i++) kv.row(rows[i]);
    return kv;
  }

  static void fillStory(ModUiKit.KV kv) {
    String[] keys = { "title", "act", "tension", "grace", "trip", "bond" };
    kv.set(0, ModScene.stateText(), ModScene.owns() ? ModUiTheme.GREEN : ModUiTheme.TEXT_DIM);
    for (int i = 0; i < keys.length; i++) {
      String v = storyValue(keys[i]);
      kv.set(i + 1, keys[i].equals("tension") && !v.equals("-") ? v + " / 10" : v, null);
    }
  }

  static String storyValue(String key) {
    String st = " " + ModScene.storyState();
    int i = st.indexOf(" " + key + "=");
    if (i < 0) return "-";
    i += key.length() + 2;
    if (key.equals("title")) return st.substring(i).trim();
    int e = st.indexOf(' ', i);
    return e < 0 ? st.substring(i) : st.substring(i, e);
  }

  void build(ModUiKit.Body body) {
    if (remaster) { // the rest belongs to the Enhanced mode and does nothing tonight; it is built (refresh fills it) but not shown
      enableCard();
      featuresCard();
      providerCard();
      tryCard();
      liveCard();
      directorCard();
      countersCard();
      voicesCard();
      JPanel two = ModUiKit.grid(2, 380, 12);
      body.add(two);
      two.add(tonightCard());
      two.add(helperCard());
      body.add(remasterCard());
      return;
    }
    body.add(remasterCard());
    body.add(enableCard());
    JPanel grid = ModUiKit.grid(2, 380, 12);
    body.add(grid);
    grid.add(helperCard());
    grid.add(featuresCard());
    grid.add(providerCard());
    grid.add(voicesCard());
    body.add(tryCard());
    body.add(liveCard());
    JPanel g2 = ModUiKit.grid(2, 380, 12);
    body.add(g2);
    g2.add(directorCard());
    g2.add(countersCard());
  }

  // =====================================================================================
  // cards
  // =====================================================================================

  private ModUiKit.Card enableCard() {
    ModUiKit.Card c = new ModUiKit.Card("AI integration", ModUiTheme.G_FLASK);
    c.badge(ModUiKit.experimental());
    stateBadge = ModUiKit.badge("OFF", ModUiTheme.TEXT_FAINT);
    c.action(stateBadge);
    enable = new ModUiKit.Switch("Enable the AI (starts the AI helper)", ModAi.isEnabled());
    enable.addActionListener(new ModUiKit.Act() {
      void run() {
        ModAi.setEnabled(enable.isSelected());
        ModUi.toast(enable.isSelected() ? "AI enabled: starting the helper..." : "AI disabled", ModLog.INFO);
      }
    });
    c.add(enable);
    c.add(ModUiKit.text("Privacy: while this is off nothing leaves your PC and the game runs exactly as shipped. "
        + "With the Claude provider, every line you type (plus the current scene, the beat and the ids of recent lines) "
        + "is sent to Anthropic's API by the helper process; Answers also send the line to be voiced by Windows' "
        + "own speech voices. With Ollama everything stays on this PC. Nothing is stored except the local logs "
        + "(logs/facade-ai-*.jsonl and logs/facade-llm-*.log)."));
    return c;
  }

  private ModUiKit.Card helperCard() {
    ModUiKit.Card c = new ModUiKit.Card(remaster ? "AI helper" : "Helper and sign-in", ModUiTheme.G_BOLT);
    if (!remaster) c.badge(ModUiKit.experimental());
    helper = new ModUiKit.KV(110);
    kHelper = helper.row("AI helper");
    kProvider = helper.row("Provider");
    kAuth = helper.row("Credentials");
    kModel = helper.row("Model");
    kCorpus = helper.row("Line corpus");
    kTts = helper.row("Voice engine");
    kVoices = helper.row("Voices");
    kErr = helper.row("Last error");
    kHook = helper.row("Text hook");
    kGate = helper.row("DA gate");
    kFloor = helper.row("Floor");
    if (remaster) { // these belong to the Enhanced mode
      int[] no = { kProvider, kAuth, kModel, kCorpus, kGate, kFloor, kVoices };
      for (int i = 0; i < no.length; i++) helper.value(no[i]).getParent().setVisible(false);
    }
    c.add(helper);
    JPanel b = ModUiKit.wrap(6, 6);
    ModUiKit.Btn restart = ModUiKit.btn("Restart AI helper", ModUiTheme.G_REFRESH, new ModUiKit.Act() {
      void run() {
        ModAi.restartHelper();
        ModUi.toast(ModScene.stateText().startsWith("failed") ? "Restarting the AI helper; this evening cannot start any more, only the next one"
            : "Restarting the AI helper...", -1);
      }
    });
    featureGated.add(restart);
    b.add(restart);
    ModUiKit.Btn status = ModUiKit.btn("Refresh status", ModUiTheme.G_INFO, new ModUiKit.Act() {
      void run() {
        ModAi.requestStatus();
        ModUi.toast("Asking the AI helper...", -1);
      }
    });
    featureGated.add(status);
    b.add(status);
    c.add(b);
    if (remaster) return c; // the launcher takes care of accounts and models
    c.add(ModUiKit.caption("How to sign in (Claude)"));
    c.add(ModUiKit.text("Either run  ant auth login  in a terminal "
        + "(signs in with your Anthropic account), or set the environment variable ANTHROPIC_API_KEY to an API key "
        + "before starting the game. Restart the AI helper afterwards. The mod never reads or stores keys itself."));
    return c;
  }

  private ModUiKit.Card featuresCard() {
    ModUiKit.Card c = new ModUiKit.Card("Features", ModUiTheme.G_SLIDERS);
    c.badge(ModUiKit.experimental());
    c.add(ModUiKit.caption("Understanding: the model reads what you type"));
    understandingSeg = new ModUiKit.Seg(U_LABELS, ModUiKit.range(0, 3), true, null, new ModUiKit.Pick() {
      public void picked(int v) {
        ModAi.setUnderstanding(ModAi.UNDERSTANDING_MODES[v]);
      }
    });
    understandingSeg.small();
    understandingSeg.setSelectedValue(indexOf(ModAi.UNDERSTANDING_MODES, ModAi.understandingMode()));
    featureGated.add(understandingSeg);
    c.add(understandingSeg);
    c.add(ModUiKit.text("Shadow: the game reacts as usual, the model's reading is only shown and logged. Assist: the game "
        + "waits briefly for the model and uses its reading, keeping the game's own when the model is late or unsure."));
    c.add(ModUiKit.caption("Answers: lines the game cannot handle get a real answer"));
    answersSeg = new ModUiKit.Seg(A_LABELS, ModUiKit.range(0, 3), true, null, new ModUiKit.Pick() {
      public void picked(int v) {
        ModAi.setAnswers(ModAi.ANSWER_MODES[v]);
      }
    });
    answersSeg.small();
    answersSeg.setSelectedValue(indexOf(ModAi.ANSWER_MODES, ModAi.answersMode()));
    featureGated.add(answersSeg);
    c.add(answersSeg);
    c.add(ModUiKit.text("Recorded: the best fitting original line (real voice and lip sync). Generated: a new line in "
        + "a synthetic voice; the mouth movement is approximate. Needs Understanding on."));
    c.add(ModUiKit.caption("Director: nudges which scene comes next"));
    directorSeg = new ModUiKit.Seg(D_LABELS, ModUiKit.range(0, 2), true, null, new ModUiKit.Pick() {
      public void picked(int v) {
        ModAi.setDirector(v == 1);
      }
    });
    directorSeg.small();
    directorSeg.setSelectedValue("on".equals(ModAi.directorMode()) ? 1 : 0);
    featureGated.add(directorSeg);
    c.add(directorSeg);
    c.add(ModUiKit.caption("Deadlines (ms): understanding, answer, director"));
    dlNlu = ModUiKit.field(70, "nlu", String.valueOf(ModAi.deadline("nlu")));
    dlAnswer = ModUiKit.field(70, "answer", String.valueOf(ModAi.deadline("answer")));
    dlDirector = ModUiKit.field(76, "director", String.valueOf(ModAi.deadline("director")));
    ModUiKit.tip(dlNlu, "How long Assist waits for the model before using the game's own reading (300..10000)");
    ModUiKit.tip(dlAnswer, "How long an answer may take before the characters react normally (1000..30000)");
    ModUiKit.tip(dlDirector, "Director time limit (2000..120000)");
    JPanel r = ModUiKit.wrap(6, 6);
    r.add(dlNlu);
    r.add(dlAnswer);
    r.add(dlDirector);
    r.add(ModUiKit.btn("Apply", ModUiTheme.G_CHECK, new ModUiKit.Act() {
      void run() {
        ModSettings.setInt(ModSettings.AI_DEADLINE_NLU, ModAi.clamp(dlNlu.intValue(1500), 300, 10000));
        ModSettings.setInt(ModSettings.AI_DEADLINE_ANSWER, ModAi.clamp(dlAnswer.intValue(6000), 1000, 30000));
        ModSettings.setInt(ModSettings.AI_DEADLINE_DIRECTOR, ModAi.clamp(dlDirector.intValue(20000), 2000, 120000));
        dlNlu.setText(String.valueOf(ModAi.deadline("nlu")));
        dlAnswer.setText(String.valueOf(ModAi.deadline("answer")));
        dlDirector.setText(String.valueOf(ModAi.deadline("director")));
        ModAi.configChanged();
        ModUi.toast("Deadlines saved", ModLog.INFO);
      }
    }));
    c.add(r);
    return c;
  }

  private ModUiKit.Card providerCard() {
    ModUiKit.Card c = new ModUiKit.Card("Provider and models", ModUiTheme.G_GEAR);
    c.badge(ModUiKit.experimental());
    providerSeg = new ModUiKit.Seg(P_LABELS, ModUiKit.range(0, 3), true, null, new ModUiKit.Pick() {
      public void picked(int v) {
        ModSettings.set(ModSettings.AI_PROVIDER, ModAi.PROVIDERS[v]);
        ModAi.configChanged();
      }
    });
    providerSeg.small();
    providerSeg.setSelectedValue(indexOf(ModAi.PROVIDERS, ModAi.provider()));
    c.add(providerSeg);
    String[] roleLabels = { "Understanding", "Answers", "Director" };
    for (int i = 0; i < 3; i++) {
      final int role = i;
      modelCombo[i] = ModUiKit.editableCombo(ModAi.MODELS);
      modelCombo[i].setSelectedItem(ModAi.model(ModAi.ROLES[i]));
      modelCombo[i].addActionListener(new ModUiKit.Act() {
        void run() {
          Object o = modelCombo[role].getSelectedItem();
          String v = o == null ? "" : o.toString().trim();
          if (v.length() == 0 || v.equals(ModAi.model(ModAi.ROLES[role]))) return;
          ModSettings.set(ModSettings.AI_MODEL_PREFIX + ModAi.ROLES[role], v);
          ModAi.configChanged();
        }
      });
      ModUiKit.tip(modelCombo[i], "claude-opus-5-5 is the default; claude-sonnet-5-5 and claude-haiku-5-5 are faster "
          + "and cheaper. Any model id can be typed.");
      effortSeg[i] = new ModUiKit.Seg(E_LABELS, ModUiKit.range(0, 3), true, null, new ModUiKit.Pick() {
        public void picked(int v) {
          ModSettings.set(ModSettings.AI_EFFORT_PREFIX + ModAi.ROLES[role], ModAi.EFFORTS[v]);
          ModAi.configChanged();
        }
      });
      effortSeg[i].small();
      effortSeg[i].setSelectedValue(indexOf(ModAi.EFFORTS, ModAi.effort(ModAi.ROLES[i])));
      c.add(ModUiKit.caption(roleLabels[i] + ": model and effort"));
      JPanel row = ModUiKit.wrap(8, 6);
      row.add(modelCombo[i]);
      row.add(effortSeg[i]);
      c.add(row);
    }
    c.add(ModUiKit.caption("Ollama (local models)"));
    ollamaUrl = ModUiKit.field(200, "http://localhost:11434", ModAi.ollamaUrl());
    ollamaModel = ModUiKit.field(140, "model name", ModAi.ollamaModel());
    JPanel o = ModUiKit.wrap(6, 6);
    o.add(ollamaUrl);
    o.add(ollamaModel);
    o.add(ModUiKit.btn("Save", ModUiTheme.G_SAVE, new ModUiKit.Act() {
      void run() {
        ModSettings.set(ModSettings.AI_OLLAMA_URL, ollamaUrl.getText().trim());
        ModSettings.set(ModSettings.AI_OLLAMA_MODEL, ollamaModel.getText().trim());
        ModAi.configChanged();
        ModUi.toast("Ollama settings saved", ModLog.INFO);
      }
    }));
    c.add(o);
    return c;
  }

  private ModUiKit.Card voicesCard() {
    ModUiKit.Card c = new ModUiKit.Card("Voices (generated answers)", ModUiTheme.G_MUSIC);
    c.badge(ModUiKit.experimental());
    rate = ModUiKit.field(50, "rate", String.valueOf(ModAi.ttsRate()));
    volume = ModUiKit.field(50, "vol", String.valueOf(ModAi.ttsVolume()));
    ModUiKit.tip(rate, "Speaking rate -10..10");
    ModUiKit.tip(volume, "Volume 0..100");
    ModUiKit.KV who = new ModUiKit.KV(60);
    who.set(who.row("Grace"), speaker("grace"), null);
    who.set(who.row("Trip"), speaker("trip"), null);
    c.add(who);
    c.add(ModUiKit.caption("The voices are chosen in the launcher"));
    JPanel r = ModUiKit.wrap(6, 6);
    r.add(ModUiKit.row("Rate", 40, rate));
    r.add(ModUiKit.row("Volume", 50, volume));
    r.add(ModUiKit.btn("Save", ModUiTheme.G_SAVE, new ModUiKit.Act() {
      void run() {
        ModSettings.setInt(ModSettings.AI_TTS_RATE, ModAi.clamp(rate.intValue(0), -10, 10));
        ModSettings.setInt(ModSettings.AI_TTS_VOLUME, ModAi.clamp(volume.intValue(100), 0, 100));
        rate.setText(String.valueOf(ModAi.ttsRate()));
        volume.setText(String.valueOf(ModAi.ttsVolume()));
        ModAi.configChanged();
        ModUi.toast("Voice settings saved", ModLog.INFO);
      }
    }));
    c.add(r);
    JPanel t = ModUiKit.wrap(6, 6);
    ModUiKit.Btn tg = ModUiKit.btn("Test Grace voice", ModUiTheme.G_PLAY, new ModUiKit.Act() {
      void run() {
        ModAi.testVoice(ModGame.GRACE);
      }
    }).tint(ModUiTheme.GRACE);
    ModUiKit.Btn tt = ModUiKit.btn("Test Trip voice", ModUiTheme.G_PLAY, new ModUiKit.Act() {
      void run() {
        ModAi.testVoice(ModGame.TRIP);
      }
    }).tint(ModUiTheme.TRIP);
    featureGated.add(tg);
    featureGated.add(tt);
    t.add(tg);
    t.add(tt);
    c.add(t);
    voiceResult = new ModUiKit.Text("Asks the model for a short hello in that character's voice. It is spoken only in the "
        + "live scene; otherwise just the text is shown.", ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
    c.add(voiceResult);
    c.add(ModUiKit.caption("Mouth shapes for levels 0..9 (calibrate with the mouthscan debug command)"));
    mouthShapes = ModUiKit.field(10, ModAiRules.DEFAULT_MOUTH_SHAPES, ModAi.mouthShapesSpec());
    JPanel m = ModUiKit.line(6);
    m.add(mouthShapes, ModUiKit.LineLayout.GROW);
    m.add(ModUiKit.btn("Save", ModUiTheme.G_SAVE, new ModUiKit.Act() {
      void run() {
        int[] v = ModAiRules.mouthShapes(mouthShapes.getText());
        StringBuffer sb = new StringBuffer();
        for (int i = 0; i < v.length; i++) sb.append(i > 0 ? "," : "").append(v[i]);
        ModSettings.set(ModSettings.AI_MOUTH_SHAPES, sb.toString());
        mouthShapes.setText(sb.toString());
        ModUi.toast("Mouth shapes saved", ModLog.INFO);
      }
    }));
    c.add(m);
    return c;
  }

  private ModUiKit.Card tryCard() {
    ModUiKit.Card c = new ModUiKit.Card("Try a line (dry run)", ModUiTheme.G_SEARCH);
    c.badge(ModUiKit.experimental());
    c.note("Shows how the game's own templates and the model read a line. Nothing is committed: Grace and Trip do not "
        + "react. The model is only asked while the AI is on.");
    tryField = ModUiKit.field(10, "Type a line, e.g.  do you guys have kids?", null);
    ModUiKit.Act go = new ModUiKit.Act() {
      void run() {
        dryRun();
      }
    };
    tryField.addActionListener(go);
    JPanel row = ModUiKit.line(8);
    row.add(tryField, ModUiKit.LineLayout.GROW);
    row.add(ModUiKit.btn("Understand", ModUiKit.K_PRIMARY, ModUiTheme.G_SEARCH, go));
    c.add(row);
    tryStatus = new ModUiKit.Text("", ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
    c.add(tryStatus);
    JPanel cols = ModUiKit.grid(2, 300, 12);
    JPanel left = ModUiKit.column(6);
    left.add(ModUiKit.caption("The game's templates"));
    tTpl = valueText(left, "Acts");
    JPanel right = ModUiKit.column(6);
    right.add(ModUiKit.caption("The model"));
    tMdl = valueText(right, "Acts");
    tInfo = valueText(right, "Reading");
    tGist = valueText(right, "Gist");
    tStatus = valueText(right, "Result");
    tAssist = valueText(right, "Assist uses");
    cols.add(left);
    cols.add(right);
    c.add(cols);
    return c;
  }

  private static ModUiKit.Text valueText(JPanel p, String key) {
    ModUiKit.Text t = new ModUiKit.Text("-", ModUiTheme.FONT, ModUiTheme.TEXT_FAINT);
    p.add(ModUiKit.row(key, 80, t));
    return t;
  }

  private static void set(ModUiKit.Text t, String s, Color c) {
    t.setText(s);
    t.setForeground(c == null ? ModUiTheme.TEXT : c);
    t.repaint();
  }

  private ModUiKit.Card liveCard() {
    ModUiKit.Card c = new ModUiKit.Card("Live utterances (last 20)", ModUiTheme.G_LIST);
    c.badge(ModUiKit.experimental());
    liveModel = new ModUiKit.RowsModel(new String[] { "Time", "Player said", "Templates", "Model", "Used", "ms", "Answer" });
    liveTable = new ModUiKit.Table(liveModel);
    liveTable.widths(new int[] { 66, 190, 170, 170, 120, 46, 200 });
    liveTable.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
    liveTable.getSelectionModel().addListSelectionListener(new ListSelectionListener() {
      public void valueChanged(ListSelectionEvent e) {
        showDetail();
      }
    });
    c.add(ModUiKit.framed(ModUiKit.scroll(liveTable, ModUiTheme.INPUT, 200)));
    liveDetail = new ModUiKit.Text("Select a row for the details. Every utterance is also logged to "
        + "logs/facade-ai-<time>.jsonl.", ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
    c.add(liveDetail);
    return c;
  }

  private ModUiKit.Card directorCard() {
    ModUiKit.Card c = new ModUiKit.Card("Director", ModUiTheme.G_BOOK);
    c.badge(ModUiKit.experimental());
    dirState = new ModUiKit.Text("", ModUiTheme.FONT_SMALL, ModUiTheme.TEXT_DIM);
    c.add(dirState);
    c.add(ModUiKit.caption("Notes"));
    dirNotes = new ModUiKit.Text("-", ModUiTheme.FONT, ModUiTheme.TEXT);
    c.add(dirNotes);
    c.add(ModUiKit.caption("Weights for the next beat choice (restored at the next beat)"));
    weightModel = new ModUiKit.RowsModel(new String[] { "Id", "Beat", "Was", "Factor", "Now" });
    ModUiKit.Table wt = new ModUiKit.Table(weightModel);
    wt.widths(new int[] { 40, 180, 56, 64, 56 });
    c.add(ModUiKit.framed(ModUiKit.scroll(wt, ModUiTheme.INPUT, 110)));
    return c;
  }

  private ModUiKit.Card countersCard() {
    ModUiKit.Card c = new ModUiKit.Card("Counters", ModUiTheme.G_DASH);
    counters = new ModUiKit.KV(130);
    kUtt = counters.row("Utterances");
    kReq = counters.row("Model requests");
    kFall = counters.row("Fallbacks");
    kPlayed = counters.row("Answers played");
    kP50 = counters.row("Latency p50");
    kP95 = counters.row("Latency p95");
    kLog = counters.row("Log file");
    c.add(counters);
    return c;
  }

  // =====================================================================================
  // actions
  // =====================================================================================

  private void dryRun() {
    final String text = tryField.getText();
    String err = ModNlu.validate(text);
    if (err != null) {
      ModUi.toast(err, ModLog.WARN);
      return;
    }
    tryStatus.setText("Reading \"" + text.trim() + "\" ...");
    tryStatus.setForeground(ModUiTheme.TEXT_DIM);
    set(tTpl, "...", ModUiTheme.TEXT_DIM);
    set(tMdl, "...", ModUiTheme.TEXT_DIM);
    String r = ModAi.dryRun(text, new ModAi.DryRunListener() {
      public void dryRunDone(final ModAi.DryRunResult d) {
        SwingUtilities.invokeLater(new Runnable() {
          public void run() {
            showDry(d);
          }
        });
      }
    });
    if (r != null) {
      tryStatus.setText(r);
      tryStatus.setForeground(ModUiTheme.AMBER);
    }
  }

  void showDry(ModAi.DryRunResult d) {
    tryStatus.setText("\"" + d.text + "\"" + (d.note.length() > 0 ? "  -  " + d.note : ""));
    tryStatus.setForeground(d.note.length() > 0 ? ModUiTheme.AMBER : ModUiTheme.TEXT_DIM);
    set(tTpl, d.template == null ? "(not run: the game's NLU is not running)" : ModAiRules.format(d.template),
        d.template == null ? ModUiTheme.TEXT_FAINT : ModUiTheme.TEXT);
    if (d.model == null && d.status.length() == 0) {
      set(tMdl, "(not asked)", ModUiTheme.TEXT_FAINT);
      set(tInfo, "-", ModUiTheme.TEXT_FAINT);
      set(tGist, "-", ModUiTheme.TEXT_FAINT);
      set(tStatus, "-", ModUiTheme.TEXT_FAINT);
      set(tAssist, "-", ModUiTheme.TEXT_FAINT);
      return;
    }
    set(tMdl, d.model == null ? "(none)" : ModAiRules.format(d.model), ModUiTheme.ACCENT_HI);
    set(tInfo, (d.offscript ? "off-script" : "on-script") + ", confidence " + (d.conf.length() == 0 ? "?" : d.conf)
        + ", to " + d.addressee, null);
    set(tGist, d.gist.length() == 0 ? "-" : d.gist, ModUiTheme.TEXT_DIM);
    boolean ok = "ok".equals(d.status);
    set(tStatus, d.status + (d.reason.length() > 0 ? " (" + d.reason + ")" : "") + (d.ms >= 0 ? ", " + d.ms + " ms" : "")
        + (d.modelName.length() > 0 ? ", " + d.modelName : ""), ok ? ModUiTheme.GREEN : ModUiTheme.AMBER);
    set(tAssist, d.assistWould.length() == 0 ? "-" : d.assistWould, null);
  }

  private void showDetail() {
    int r = liveTable.getSelectedRow();
    ModAi.Row[] rows = shownRows;
    if (rows == null || r < 0 || r >= rows.length) return;
    ModAi.Row x = rows[r];
    liveDetail.setText("#" + x.seq + " [" + x.mode + ", " + x.state + "]  \"" + x.text + "\"   Templates: " + x.template
        + "   Model: " + x.model + "   Used: " + x.used + (x.ms.length() > 0 ? " (" + x.ms + " ms)" : "")
        + (x.answer.length() > 0 ? "   Answer: " + x.answer : ""));
    liveDetail.setForeground(ModUiTheme.TEXT);
  }

  private static int indexOf(String[] a, String v) {
    for (int i = 0; i < a.length; i++) {
      if (a[i].equals(v)) return i;
    }
    return 0;
  }

  // =====================================================================================
  // refresh
  // =====================================================================================

  void refresh(ModSnapshot s) {
    if (remaster) {
      fillStory(story);
      String n = ModScene.directorNote();
      sceneNote.setText(n.length() == 0 ? "-" : n);
      int playing = ModScene.playing() ? 1 : 0;
      if (playing != remoteOn) {
        remoteOn = playing;
        ModUiKit.enable(remote, playing == 1);
      }
    }
    boolean on = ModAi.isEnabled();
    int e = on ? 1 : 0;
    if (e != lastEnabled) {
      lastEnabled = e;
      ModUiKit.enable(featureGated, on);
      if (enable.isSelected() != on) enable.setSelected(on);
    }
    String hs = ModAi.helperState();
    Color hc = "ready".equals(hs) ? ModUiTheme.GREEN : ("off".equals(hs) ? ModUiTheme.TEXT_FAINT
        : (hs.startsWith("starting") || hs.startsWith("stopping") ? ModUiTheme.AMBER : ModUiTheme.RED));
    stateBadge.set(!on ? "OFF" : ("ready".equals(hs) ? "ON" : hs.toUpperCase()), !on ? ModUiTheme.TEXT_FAINT : hc);
    HashMap info = ModAi.helperInfo();
    String helperText = hs;
    if ("not installed".equals(hs) || (!ModAi.helperInstalled() && !on)) {
      helperText = ModAi.helperInstalled() ? hs : "not installed (see Status in the launcher)";
    }
    helper.set(kHelper, helperText, on ? hc : ModUiTheme.TEXT_DIM);
    helper.set(kProvider, val(info, "provider", ModAi.provider() + " (configured)"), null);
    String auth = val(info, "auth", "-");
    helper.set(kAuth, "ok".equals(auth) ? "signed in" : ("missing".equals(auth) ? "missing: see How to sign in" : auth),
        "ok".equals(auth) ? ModUiTheme.GREEN : ("missing".equals(auth) ? ModUiTheme.RED : null));
    helper.set(kModel, val(info, "model", ModAi.model("nlu")), null);
    helper.set(kCorpus, val(info, "corpus", "-") + (info.containsKey("corpus") ? " recorded lines" : ""), null);
    helper.set(kTts, val(info, "tts", "-"), null);
    helper.set(kVoices, val(info, "voices", "-").replace('_', ' ').replace('|', ','), ModUiTheme.TEXT_DIM);
    String err = val(info, "lastError", "-");
    helper.set(kErr, err, "-".equals(err) || "none".equals(err) ? ModUiTheme.TEXT_DIM : ModUiTheme.AMBER);
    long calls = ModTextHook.calls();
    helper.set(kHook, calls > 0 ? "active (" + ModTextHook.texts() + " lines)" : "not seen yet (needs the game's NLU)",
        calls > 0 ? ModUiTheme.GREEN : ModUiTheme.TEXT_DIM);
    long[] gc = ModDaGate.counters();
    helper.set(kGate, ModDaGate.state() + (ModDaGate.isInstalled() ? ", " + gc[1] + " claimed, " + gc[2] + " held" : ""),
        ModDaGate.isInstalled() ? ModUiTheme.GREEN : ModUiTheme.TEXT_DIM);
    helper.set(kFloor, ModAi.floorHeld() ? "held by the AI (characters wait)" : "free", ModAi.floorHeld() ? ModUiTheme.AMBER : ModUiTheme.TEXT_DIM);

    String vt = ModAi.lastVoiceTest();
    if (vt.length() > 0) {
      voiceResult.setText(vt);
      voiceResult.setForeground(vt.startsWith("Voice test failed") || vt.startsWith("The AI helper") ? ModUiTheme.AMBER : ModUiTheme.TEXT);
    }

    // live table
    ModAi.Row[] rows = ModAi.rows();
    if (rows != shownRows) {
      shownRows = rows;
      SimpleDateFormat f = new SimpleDateFormat("HH:mm:ss");
      ArrayList out = new ArrayList();
      for (int i = 0; i < rows.length; i++) {
        ModAi.Row x = rows[i];
        Color used = x.used.startsWith("model") ? ModUiTheme.ACCENT_HI : (x.used.startsWith("answer") ? ModUiTheme.GREEN
            : (x.used.startsWith("pending") ? ModUiTheme.AMBER : ModUiTheme.TEXT_DIM));
        out.add(new Object[] { ModUiKit.styled(f.format(new Date(x.time)), ModUiTheme.TEXT_FAINT), x.text,
          ModUiKit.styled(x.template, ModUiTheme.TEXT_DIM), ModUiKit.styled(x.model, ModUiTheme.ACCENT_HI),
          ModUiKit.styled(x.used, used), ModUiKit.styled(x.ms, ModUiTheme.TEXT_DIM), x.answer });
      }
      liveModel.setRows(out);
      showDetail();
    }

    // director
    String ds = ModAi.directorState();
    dirState.setText("State: " + ds + (on && "on".equals(ModAi.directorMode()) ? "" : " (switch the Director on under Features)"));
    String[] notes = ModAi.directorNotes();
    StringBuffer nb = new StringBuffer();
    for (int i = 0; i < notes.length && i < 3; i++) nb.append(i > 0 ? "\n" : "").append(notes[i]);
    String nt = notes.length == 0 ? "No notes yet." : nb.toString();
    if (!nt.equals(dirNotes.getText())) dirNotes.setText(nt);
    String[][] w = ModAi.directorWeights();
    ArrayList wr = new ArrayList();
    for (int i = 0; i < w.length; i++) {
      wr.add(new Object[] { w[i][0], w[i][1], ModUiKit.styled(w[i][2], ModUiTheme.TEXT_DIM), ModUiKit.styled(w[i][3], ModUiTheme.ACCENT_HI),
        w[i][4] });
    }
    weightModel.setRows(wr);

    long[] st = ModAi.stats();
    counters.set(kUtt, String.valueOf(st[0]), null);
    counters.set(kReq, String.valueOf(st[1]), null);
    counters.set(kFall, String.valueOf(st[2]), st[2] > 0 ? ModUiTheme.AMBER : null);
    counters.set(kPlayed, String.valueOf(st[3]), null);
    counters.set(kP50, st[4] < 0 ? "-" : st[4] + " ms", null);
    counters.set(kP95, st[5] < 0 ? "-" : st[5] + " ms", null);
    java.io.File lf = ModAi.logFile();
    counters.set(kLog, lf == null ? "(created with the first utterance)" : lf.getName(), ModUiTheme.TEXT_DIM);
  }

  private static String val(HashMap m, String k, String def) {
    Object v = m.get(k);
    return v == null || v.toString().length() == 0 ? def : v.toString();
  }
}
