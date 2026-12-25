package facade;

import java.awt.Color;
import java.awt.Dimension;
import java.util.ArrayList;

import javax.swing.JComboBox;
import javax.swing.JPanel;
import javax.swing.ListSelectionModel;
import javax.swing.event.DocumentEvent;
import javax.swing.event.DocumentListener;
import javax.swing.event.ListSelectionEvent;
import javax.swing.event.ListSelectionListener;

/**
 * Grace and Trip: mood editors (never overwritten by the poll), expressions, little actions, gestures, a
 * searchable dialog-line picker, facing/position and resets.
 */
final class ModUiCharacters extends ModUiPage {
  final MoodEditor[] editors = new MoodEditor[2];
  private int target = ModGame.GRACE;
  private ModUiKit.Seg targetSeg;
  private ModUiKit.Lbl targetNote;

  // expressions
  private JComboBox faceCombo;
  private ModUiKit.Seg baseSeg;
  private ModUiKit.Switch baseDirect;
  // little actions
  private ModUiKit.Seg laType, laTone, laStrength;
  private JComboBox miscCombo;
  private ModUiKit.Field miscSeconds, miscParam;
  // gestures
  private JComboBox gestureCombo;
  private ModUiKit.Lbl gestureInfo;
  private int gestureChar = -1, gestureCount = -1;
  // dialog
  private ModUiKit.Field dialogSearch;
  ModUiKit.Table dialogTable;
  private ModUiKit.RowsModel dialogModel;
  private ModUiKit.Lbl dialogCount;
  private ModUiKit.Switch favOnly;
  private ModActions.DialogLine[] shownLines = new ModActions.DialogLine[0];
  private ModUiKit.Btn sayBtn, favBtn;
  // position
  private ModUiKit.Field posX, posZ, posYaw;
  private JComboBox faceTarget;

  ModUiCharacters() {
    super("characters", "Characters", "Moods, expressions, gestures and lines for Grace and Trip.", ModUiTheme.G_PEOPLE);
  }

  void build(ModUiKit.Body body) {
    ModUiKit.Card help = new ModUiKit.Card(null, -1);
    help.add(ModUiKit.text("Mood editors keep your selection: the live game value is shown separately (dot on a chip) and "
        + "never replaces what you picked. With 'Apply on click' every chip click is applied at once. 'Hold' locks the "
        + "mood with top priority until you press Release; 'Once' is a one-shot change the game may override; "
        + "'Game' runs the characters' own SetMood behaviour. "
        + (ModScene.tonight() ? "The mood drives faces and posture; what they say, and how, is still up to the AI."
            : "The mood drives faces, posture and the game's mood checks; spoken lines keep the tone they were recorded with "
                + "(an 'angry' line still sounds angry).")));
    body.add(help);
    JPanel moods = ModUiKit.grid(2, 380, 12);
    editors[0] = new MoodEditor(ModGame.GRACE);
    editors[1] = new MoodEditor(ModGame.TRIP);
    moods.add(editors[0]);
    moods.add(editors[1]);
    body.add(moods);

    // ---- target selector
    JPanel sel = ModUiKit.line(10);
    sel.add(new ModUiKit.Lbl("Actions for", ModUiTheme.FONT_H2, ModUiTheme.TEXT));
    targetSeg = new ModUiKit.Seg(new String[] { "Grace", "Trip" }, new int[] { 0, 1 }, true,
        new Color[] { ModUiTheme.GRACE, ModUiTheme.TRIP }, new ModUiKit.Pick() {
          public void picked(int v) {
            setTarget(v);
          }
        });
    targetSeg.setSelectedValue(target);
    sel.add(targetSeg);
    targetNote = ModUiKit.dim("");
    sel.add(targetNote, ModUiKit.LineLayout.GROW);
    body.add(sel);

    JPanel grid = ModUiKit.grid(2, 380, 12);
    body.add(grid);
    ModUiKit.Card face = expressionsCard();
    addGestures(face);
    grid.add(face);
    grid.add(littleActionsCard());
    body.add(positionCard());
    body.add(dialogCard());
    setTarget(target);
  }

  // =====================================================================================
  // mood editor
  // =====================================================================================

  static final int MODE_HOLD = 0, MODE_ONCE = 1, MODE_GAME = 2;

  /** One character's mood editor. The selection is user state; the poll only updates the live markers. */
  final class MoodEditor extends ModUiKit.Card {
    final int ch;
    final ModUiKit.Seg types, strengths, mode;
    final ModUiKit.Switch instant, kick;
    final ModUiKit.Field decay;
    final ModUiKit.Btn apply, release, sync;
    final ModUiKit.Lbl liveLbl;
    final ModUiKit.Text liveSub;
    final ModUiKit.Badge state;
    int selType = -1, selStrength = -1, selMode = MODE_HOLD;
    boolean seeded;

    MoodEditor(int ch) {
      super(ModGame.charName(ch) + "'s mood", ModUiTheme.G_HEART);
      this.ch = ch;
      title.setIcon(ModUiTheme.icon(ModUiTheme.G_HEART, 15, ModUiTheme.charColor(ch)));
      state = ModUiKit.badge("GAME", ModUiTheme.TEXT_FAINT);
      badge(state);
      sync = ModUiKit.iconBtn(ModUiTheme.G_COPY, "Copy the live mood into the editor", new ModUiKit.Act() {
        void run() {
          ModSnapshot.MoodInfo m = ModUi.snap().mood(MoodEditor.this.ch);
          if (m != null && m.present) {
            selType = m.locked ? m.lockType : m.type;
            selStrength = m.locked ? m.lockStrength : m.strength;
            types.setSelectedValue(selType);
            strengths.setSelectedValue(selStrength);
          }
        }
      });
      action(sync);

      liveLbl = new ModUiKit.Lbl("-", ModUiTheme.FONT_BIG, ModUiTheme.TEXT_FAINT);
      liveSub = ModUiKit.text("");
      JPanel liveBox = ModUiKit.column(2);
      liveBox.add(ModUiKit.caption("In the game now"));
      liveBox.add(liveLbl);
      liveBox.add(liveSub);
      add(liveBox);

      types = new ModUiKit.Seg(ModMood.TYPE_NAMES, ModUiKit.range(0, 6), true, ModUiTheme.MOOD_COLORS, new ModUiKit.Pick() {
        public void picked(int v) {
          selType = v;
          seeded = true;
          if (instant.isSelected()) applyNow();
        }
      });
      strengths = new ModUiKit.Seg(ModMood.STRENGTH_NAMES, ModUiKit.range(0, 4), true, null, new ModUiKit.Pick() {
        public void picked(int v) {
          selStrength = v;
          seeded = true;
          if (instant.isSelected()) applyNow();
        }
      });
      add(ModUiKit.caption("Mood"));
      add(types);
      add(ModUiKit.caption("Strength"));
      add(strengths);

      mode = new ModUiKit.Seg(new String[] { "Hold (lock)", "Once", "Game" }, new int[] { MODE_HOLD, MODE_ONCE, MODE_GAME },
          true, null, new ModUiKit.Pick() {
            public void picked(int v) {
              selMode = v;
              decay.setEnabled(v == MODE_ONCE && isEnabled());
            }
          });
      mode.small();
      mode.setSelectedValue(selMode);
      ModUiKit.tip(mode.chips[0], "Locks the mood with top priority; the game cannot change it until you press Release.");
      ModUiKit.tip(mode.chips[1], "One-shot change that decays back after the given seconds. The game may override it "
          + "with its next SetMood. Not possible while locked.");
      ModUiKit.tip(mode.chips[2], "Runs the character's own SetMood behaviour (the game decides how long it lasts).");
      decay = ModUiKit.field(56, "sec", "30");
      decay.setEnabled(false);
      ModUiKit.tip(decay, "Seconds until a 'Once' mood decays back (1..3600)");
      JPanel modeRow = ModUiKit.line(8);
      modeRow.add(mode);
      modeRow.add(decay);
      add(ModUiKit.caption("How to apply"));
      add(modeRow);

      instant = new ModUiKit.Switch("Apply on click", true);
      ModUiKit.tip(instant, "Apply as soon as a mood or strength chip is clicked");
      kick = new ModUiKit.Switch("Play face", false);
      ModUiKit.tip(kick, "Also play the matching facial expression once when locking (experimental: can cut off the "
          + "current face animation)");
      apply = ModUiKit.btn("Apply", ModUiKit.K_PRIMARY, ModUiTheme.G_CHECK, new ModUiKit.Act() {
        void run() {
          applyNow();
        }
      });
      release = ModUiKit.btn("Release", ModUiKit.K_WARN, ModUiTheme.G_UNLOCK, new ModUiKit.Act() {
        void run() {
          ModUi.result(ModMood.release(MoodEditor.this.ch));
        }
      });
      release.tip("Gives the mood back to the game (decays to the mood it had before the lock).");
      JPanel switches = ModUiKit.wrap(16, 6);
      switches.add(instant);
      switches.add(kick);
      add(switches);
      JPanel actions = ModUiKit.line(8);
      actions.add(ModUiKit.filler(), ModUiKit.LineLayout.GROW);
      actions.add(release);
      actions.add(apply);
      add(actions);
    }

    void applyNow() {
      if (selType < 0 || selStrength < 0) {
        ModUi.toast("Pick a mood and a strength first", ModLog.WARN);
        return;
      }
      String r;
      if (selMode == MODE_HOLD) r = ModMood.lock(ch, selType, selStrength, kick.isSelected());
      else if (selMode == MODE_ONCE) {
        if (ModMood.isLocked(ch)) {
          ModUi.toast(ModGame.charName(ch) + "'s mood is locked: press Release first, or use Hold to change the lock",
              ModLog.WARN);
          return;
        }
        float sec = decay.floatValue(30f);
        r = ModMood.setOnce(ch, selType, selStrength, sec);
      } else r = ModMood.setViaGame(ch, selType, selStrength);
      ModUi.result(r);
    }

    void refresh(ModSnapshot s) {
      ModSnapshot.MoodInfo m = s.mood(ch);
      boolean present = m != null && m.present;
      boolean en = present || s.isLive();
      types.setEnabled(en);
      strengths.setEnabled(en);
      mode.setEnabled(en);
      decay.setEnabled(en && selMode == MODE_ONCE);
      apply.setEnabled(en);
      instant.setEnabled(en);
      kick.setEnabled(en);
      sync.setEnabled(present);
      boolean locked = present && m.locked;
      release.setEnabled(en && (locked || ModMood.isLocked(ch)));
      if (!present) {
        liveLbl.text("not active yet");
        liveLbl.fg(ModUiTheme.TEXT_FAINT);
        liveSub.setText("The mood exists once the character's mood manager starts (early in the intro).");
        types.setLive(-1);
        strengths.setLive(-1);
        state.set("WAITING", ModUiTheme.TEXT_FAINT);
        return;
      }
      // seed the editor ONCE (before the user touched it); after that the poll never changes the selection
      if (!seeded) {
        seeded = true;
        selType = locked ? m.lockType : m.type;
        selStrength = locked ? m.lockStrength : m.strength;
        types.setSelectedValue(selType);
        strengths.setSelectedValue(selStrength);
      }
      liveLbl.text(m.typeName() + " / " + m.strengthName());
      liveLbl.fg(ModUiTheme.moodColor(m.type));
      StringBuffer sb = new StringBuffer();
      if (locked) sb.append("Locked by the mod (priority max). The game cannot change it.");
      else {
        sb.append("Game-controlled, priority ").append(m.priority);
        if (m.decayRemaining > 0) sb.append(", decays to ").append(ModGame.moodTypeName(m.decayToType)).append(" in ")
            .append(f0(m.decayRemaining)).append(" s");
      }
      liveSub.setText(sb.toString());
      types.setLive(m.type);
      strengths.setLive(m.strength);
      state.set(locked ? "LOCKED" : "GAME", locked ? ModUiTheme.ACCENT : ModUiTheme.TEXT_FAINT);
      state.glyph = locked ? ModUiTheme.G_LOCK : -1;
    }
  }

  // =====================================================================================
  // action cards (for the selected target)
  // =====================================================================================

  private ModUiKit.Card expressionsCard() {
    ModUiKit.Card c = new ModUiKit.Card("Face, expressions & gestures", ModUiTheme.G_EYE);
    c.add(ModUiKit.caption("Base expression (stays until the game changes it)"));
    baseSeg = new ModUiKit.Seg(ModMood.BASE_EXPRESSION_NAMES, ModUiKit.range(0, 9), false, null, new ModUiKit.Pick() {
      public void picked(int v) {
        ModUi.result(ModActions.baseExpression(target, v, !baseDirect.isSelected()));
      }
    });
    baseSeg.small();
    c.add(live(baseSeg));
    baseDirect = new ModUiKit.Switch("Direct (experimental)", false);
    ModUiKit.tip(baseDirect, "Off: asks the character's own behaviour to show the expression (safe). On: pushes the "
        + "animation directly (can cut off the current face action).");
    c.add(live(baseDirect));
    c.add(ModUiKit.separator());
    c.add(ModUiKit.caption("Facial mood flash (one-off)"));
    faceCombo = ModUiKit.combo(ModMood.FACE_MOOD_NAMES);
    ModUiKit.Btn play = ModUiKit.btn("Play", ModUiTheme.G_PLAY, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModMood.kickExpression(target, faceCombo.getSelectedIndex()));
      }
    }).experimental();
    play.tip("Plays a transient facial mood expression (moderate).");
    c.add(ModUiKit.line(new java.awt.Component[] { live(faceCombo), live(play) }, 0));
    return c;
  }

  private ModUiKit.Card littleActionsCard() {
    ModUiKit.Card c = new ModUiKit.Card("Little actions", ModUiTheme.G_BOLT);
    c.badge(ModUiKit.risk(ModGame.RISK_SAFE));
    laType = new ModUiKit.Seg(ModActions.LITTLE_ACTION_TYPE_NAMES, new int[] { 0, 1 }, true, null, null);
    laType.small();
    laType.setSelectedValue(1);
    String[] tones = new String[5];
    for (int i = 0; i < 5; i++) tones[i] = ModActions.TONE_NAMES[i + 1];
    laTone = new ModUiKit.Seg(tones, ModUiKit.range(1, 5), true, null, null);
    laTone.small();
    laTone.setSelectedValue(1);
    laStrength = new ModUiKit.Seg(ModMood.STRENGTH_NAMES, ModUiKit.range(0, 4), true, null, null);
    laStrength.small();
    laStrength.setSelectedValue(2);
    c.add(ModUiKit.caption("Think / react (character's own behaviour)"));
    c.add(live(laType));
    c.add(live(laTone));
    JPanel r = ModUiKit.line(8);
    r.add(live(laStrength), ModUiKit.LineLayout.GROW);
    r.add(live(ModUiKit.btn("Perform", ModUiKit.K_PRIMARY, ModUiTheme.G_PLAY, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModActions.gameLittleAction(target, laType.selected, laTone.selected, laStrength.selected));
      }
    })));
    c.add(r);
    c.add(ModUiKit.separator());
    c.add(ModUiKit.caption("Scripted little action"));
    miscCombo = ModUiKit.combo(ModActions.littleActions());
    miscSeconds = ModUiKit.field(52, "sec", "3");
    ModUiKit.tip(miscSeconds, "Duration in seconds (0..30)");
    miscParam = ModUiKit.field(48, "param", "0");
    ModUiKit.tip(miscParam, "Optional parameter (usually an object or character id, 0 if unused)");
    ModUiKit.Btn go = ModUiKit.btn("Run", ModUiTheme.G_PLAY, new ModUiKit.Act() {
      void run() {
        ModActions.NamedValue nv = (ModActions.NamedValue) miscCombo.getSelectedItem();
        if (nv == null) return;
        ModUi.result(ModActions.littleAction(target, nv.value, miscParam.intValue(0), miscSeconds.floatValue(3f)));
      }
    });
    c.add(ModUiKit.line(new java.awt.Component[] { live(miscCombo), live(miscParam), live(miscSeconds), live(go) }, 0));
    return c;
  }

  private void addGestures(ModUiKit.Card c) {
    c.add(ModUiKit.separator());
    JPanel cap = ModUiKit.line(8);
    cap.add(ModUiKit.caption("Arm gesture"));
    cap.add(ModUiKit.experimental());
    c.add(cap);
    gestureCombo = ModUiKit.combo(new Object[0]);
    gestureInfo = ModUiKit.dim("");
    ModUiKit.Btn play = ModUiKit.btn("Play", ModUiTheme.G_PLAY, new ModUiKit.Act() {
      void run() {
        Object o = gestureCombo.getSelectedItem();
        if (o instanceof ModActions.Gesture) ModUi.result(ModActions.gesture((ModActions.Gesture) o));
      }
    }).experimental();
    play.tip("Plays an arm gesture; it interrupts another one, but not a drink.");
    gestureCombo.addActionListener(new ModUiKit.Act() {
      void run() {
        updateGestureInfo();
      }
    });
    c.add(ModUiKit.line(new java.awt.Component[] { live(gestureCombo), live(play) }, 0));
    c.add(gestureInfo);
    c.note("Gestures are read from the character once the scene is running. Object/door/drink gestures expect a held "
        + "object and are marked risky.");
  }

  private void updateGestureInfo() {
    Object o = gestureCombo.getSelectedItem();
    if (o instanceof ModActions.Gesture) {
      ModActions.Gesture g = (ModActions.Gesture) o;
      gestureInfo.text("Risk: " + ModGame.riskName(g.risk) + (g.note == null || g.note.length() == 0 ? "" : " - " + g.note));
      gestureInfo.fg(ModUiTheme.riskColor(g.risk));
    } else {
      gestureInfo.text(gestureCombo.getItemCount() == 0 ? "No gestures yet (the character is not running)." : "");
      gestureInfo.fg(ModUiTheme.TEXT_DIM);
    }
  }

  private ModUiKit.Card positionCard() {
    ModUiKit.Card card = new ModUiKit.Card("Facing, position & reset", ModUiTheme.G_TARGET);
    JPanel cols = ModUiKit.grid(3, 250, 16);
    JPanel colFace = ModUiKit.column(8), colMove = ModUiKit.column(8), colReset = ModUiKit.column(8);
    cols.add(colFace);
    cols.add(colMove);
    cols.add(colReset);
    card.add(cols);
    colFace.add(ModUiKit.caption("Turn to face"));
    JPanel faces = ModUiKit.wrap(6, 6);
    faces.add(live(ModUiKit.btn("Player", ModUiTheme.G_PERSON, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.face(target, ModGame.PLAYER));
      }
    })));
    faces.add(live(ModUiKit.btn("Other character", ModUiTheme.G_PEOPLE, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.face(target, 1 - target));
      }
    })));
    ModWorld.ObjectInfo[] cat = ModWorld.catalog();
    ArrayList objs = new ArrayList();
    for (int i = 3; i < cat.length; i++) objs.add(cat[i]);
    faceTarget = ModUiKit.combo(objs.toArray());
    faces.add(live(faceTarget));
    faces.add(live(ModUiKit.iconBtn(ModUiTheme.G_EYE, "Face the selected object", new ModUiKit.Act() {
      void run() {
        ModWorld.ObjectInfo o = (ModWorld.ObjectInfo) faceTarget.getSelectedItem();
        if (o != null) ModUi.result(ModWorld.face(target, o.id));
      }
    })));
    colFace.add(faces);
    colMove.add(ModUiKit.caption("Instant move (x, z, yaw)"));
    posX = ModUiKit.field(70, "x", null);
    posZ = ModUiKit.field(70, "z", null);
    posYaw = ModUiKit.field(60, "yaw", null);
    ModUiKit.tip(posYaw, "Facing in degrees; leave empty to keep the current facing");
    JPanel mv = ModUiKit.wrap(6, 6);
    mv.add(live(posX));
    mv.add(live(posZ));
    mv.add(live(posYaw));
    mv.add(live(ModUiKit.iconBtn(ModUiTheme.G_PIN, "Fill in the character's current position", new ModUiKit.Act() {
      void run() {
        ModSnapshot s = ModUi.snap();
        if (!s.worldValid) return;
        posX.setText(f(s.posX[target]));
        posZ.setText(f(s.posZ[target]));
        posYaw.setText(f0(s.rotY[target]));
      }
    })));
    mv.add(live(ModUiKit.iconBtn(ModUiTheme.G_PERSON, "Fill in a spot next to the player", new ModUiKit.Act() {
      void run() {
        ModSnapshot s = ModUi.snap();
        if (!s.worldValid) return;
        double a = Math.toRadians(s.playerYaw - 90 + 35);
        posX.setText(f((float) (s.playerX + Math.cos(a) * 80)));
        posZ.setText(f((float) (s.playerZ + Math.sin(a) * 80)));
        posYaw.setText("");
      }
    })));
    mv.add(live(ModUiKit.btn("Move", ModUiKit.K_PRIMARY, ModUiTheme.G_ARROW_R, new ModUiKit.Act() {
      void run() {
        float x = posX.floatValue(Float.NaN), z = posZ.floatValue(Float.NaN);
        float yaw = posYaw.getText().trim().length() == 0 ? Float.NaN : posYaw.floatValue(Float.NaN);
        ModUi.result(ModWorld.moveCharacter(target, x, z, yaw));
      }
    }).tip("Moves the character instantly (moderate: they may walk back to their beat position).")));
    colMove.add(mv);
    colReset.add(ModUiKit.caption("Reset"));
    JPanel rs = ModUiKit.wrap(6, 6);
    rs.add(live(ModUiKit.btn("Stop & lower arms", ModUiKit.K_WARN, ModUiTheme.G_REFRESH, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.letGo(target));
      }
    }).tip("Ends the walk or reach the character is stuck in and lowers the arms. The scene goes on. Moderate.")));
    rs.add(engineReset(ModUiKit.btn("Reset engine state", ModUiKit.K_DANGER, ModUiTheme.G_WARN, new ModUiKit.Act() {
      void run() {
        if (ModUi.confirm("Reset engine state", "Reset the JNI bookkeeping of " + ModGame.charName(target)
            + "?\nThis is risky: behaviours waiting for an animation callback may hang.")) {
          ModUi.result(ModActions.resetCharacter(target));
        }
      }
    }).tip("Risky: resets pending animation ids in the engine bridge. Not a visual reset.")));
    colReset.add(rs);
    colReset.add(ModUiKit.text("Stop & lower arms: for a character stuck reaching for an object. Engine state: risky last resort "
        + "for a frozen character" + (ModScene.tonight() ? " (not in a Remastered evening)." : ".")));
    return card;
  }

  /** Not in a Remastered evening: the line being spoken would never be reported as finished, and stopping it then hangs the game. */
  private javax.swing.JComponent engineReset(ModUiKit.Btn b) {
    return ModScene.tonight() ? rests(b, "Only in Enhanced and Classic: in a Remastered evening it could hang the game.") : live(b);
  }

  private ModUiKit.Card dialogCard() {
    ModUiKit.Card c = new ModUiKit.Card("Say a line", ModUiTheme.G_CHAT);
    c.badge(ModUiKit.experimental());
    c.badge(ModUiKit.risk(ModGame.RISK_MODERATE));
    dialogSearch = ModUiKit.field(10, "Search the lines (words, tag or id)", null);
    dialogSearch.getDocument().addDocumentListener(new DocumentListener() {
      public void insertUpdate(DocumentEvent e) {
        filterDialog();
      }

      public void removeUpdate(DocumentEvent e) {
        filterDialog();
      }

      public void changedUpdate(DocumentEvent e) {
        filterDialog();
      }
    });
    favOnly = new ModUiKit.Switch("Favourites", false);
    favOnly.addActionListener(new ModUiKit.Act() {
      void run() {
        filterDialog();
      }
    });
    dialogCount = ModUiKit.dim("");
    JPanel top = ModUiKit.line(8);
    top.add(dialogSearch, ModUiKit.LineLayout.GROW);
    top.add(favOnly);
    top.add(dialogCount);
    c.add(top);
    dialogModel = new ModUiKit.RowsModel(new String[] { " ", "Id", "Tag", "Line" });
    dialogTable = new ModUiKit.Table(dialogModel);
    dialogTable.widths(new int[] { 30, 50, 70, 600 });
    dialogTable.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
    dialogTable.getSelectionModel().addListSelectionListener(new ListSelectionListener() {
      public void valueChanged(ListSelectionEvent e) {
        updateDialogButtons();
      }
    });
    dialogTable.addMouseListener(new java.awt.event.MouseAdapter() {
      public void mouseClicked(java.awt.event.MouseEvent e) {
        if (e.getClickCount() == 2 && sayBtn.isEnabled()) sayBtn.doClick();
      }
    });
    c.add(ModUiKit.framed(ModUiKit.scroll(dialogTable, ModUiTheme.INPUT, 230)));
    sayBtn = ModUiKit.btn("Say it", ModUiKit.K_PRIMARY, ModUiTheme.G_CHAT, new ModUiKit.Act() {
      void run() {
        ModActions.DialogLine l = selectedLine();
        if (l != null) ModUi.result(ModActions.sayLine(l.charId, l.scriptId));
      }
    }).experimental();
    sayBtn.tip("Plays the line (audio + lips) now, unless the character is speaking; the story does not know the "
        + "line was said. Double-click a row does the same.");
    favBtn = ModUiKit.btn("Favourite", ModUiTheme.G_STAR, new ModUiKit.Act() {
      void run() {
        ModActions.DialogLine l = selectedLine();
        if (l == null) return;
        boolean on = ModSettings.toggleFavorite(favCategory(), String.valueOf(l.scriptId));
        ModUi.toast(on ? "Added to favourites" : "Removed from favourites", ModLog.INFO);
        String keep = String.valueOf(l.scriptId);
        filterDialog();
        ModUiKit.selectWhere(dialogTable, 1, keep);
      }
    });
    JPanel bottom = ModUiKit.line(8);
    bottom.add(ModUiKit.dim(ModScene.tonight() ? OLD_VOICES : "Lines are decoded from the game's script tables; (words in brackets) are performance notes."),
        ModUiKit.LineLayout.GROW);
    bottom.add(favBtn);
    bottom.add(recorded(sayBtn));
    c.add(bottom);
    return c;
  }

  private String favCategory() {
    return target == ModGame.GRACE ? "dialogGrace" : "dialogTrip";
  }

  private ModActions.DialogLine selectedLine() {
    int r = dialogTable.getSelectedRow();
    return r >= 0 && r < shownLines.length ? shownLines[r] : null;
  }

  private void updateDialogButtons() {
    boolean has = selectedLine() != null;
    favBtn.setEnabled(has);
    sayBtn.setEnabled(has && !ModScene.tonight() && ModUi.snap().isLive());
  }

  private void filterDialog() {
    String q = dialogSearch.getText();
    ModActions.DialogLine[] lines = ModActions.searchDialog(target, q, 0);
    java.util.List favs = ModSettings.favorites(favCategory());
    ArrayList keep = new ArrayList();
    ArrayList rows = new ArrayList();
    int limit = 400;
    for (int i = 0; i < lines.length && keep.size() < limit; i++) {
      boolean fav = favs.contains(String.valueOf(lines[i].scriptId));
      if (favOnly.isSelected() && !fav) continue;
      keep.add(lines[i]);
      rows.add(new Object[] { ModUiKit.styled(fav ? "\u2605" : "", ModUiTheme.AMBER), String.valueOf(lines[i].scriptId),
          ModUiKit.styled(lines[i].tag, ModUiTheme.TEXT_DIM),
          ModUiKit.styled(lines[i].text, lines[i].risk > 0 ? ModUiTheme.AMBER : null) });
    }
    shownLines = (ModActions.DialogLine[]) keep.toArray(new ModActions.DialogLine[keep.size()]);
    dialogModel.setRows(rows);
    dialogCount.text(shownLines.length + (shownLines.length >= limit ? "+" : "") + " of " + ModActions.dialogLines(target).length);
    updateDialogButtons();
  }

  private void setTarget(int t) {
    target = t;
    targetNote.text("Expressions, actions, gestures, position and lines below act on " + ModGame.charName(t) + ".");
    targetNote.fg(ModUiTheme.charColor(t));
    filterDialog();
    gestureChar = -1;
    refreshGestures();
  }

  private void refreshGestures() {
    ModActions.Gesture[] gs = ModActions.gestures(target);
    if (gestureChar == target && gestureCount == gs.length) return;
    gestureChar = target;
    gestureCount = gs.length;
    gestureCombo.removeAllItems();
    for (int i = 0; i < gs.length; i++) gestureCombo.addItem(gs[i]);
    updateGestureInfo();
  }

  void refresh(ModSnapshot s) {
    editors[0].refresh(s);
    editors[1].refresh(s);
    if (s.isLive() && gestureCount <= 0) refreshGestures();
    updateDialogButtons();
  }
}
