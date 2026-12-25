package facade;

import java.awt.Color;
import java.util.ArrayList;

import javax.swing.JComboBox;
import javax.swing.JPanel;
import javax.swing.ListSelectionModel;
import javax.swing.event.DocumentEvent;
import javax.swing.event.DocumentListener;
import javax.swing.event.ListSelectionEvent;
import javax.swing.event.ListSelectionListener;

/** Objects (search, move, place, hand over, take), drinks and environment effects. */
final class ModUiWorld extends ModUiPage {
  private ModUiKit.Field search;
  private ModUiKit.Seg catSeg;
  private ModUiKit.Table table;
  private ModUiKit.RowsModel model;
  private int[] rowIds = new int[0];
  private ModUiKit.Lbl listInfo;
  private int selected = -1;
  private long lastWorldTime = -1;
  private String lastQuery = "";
  private int lastCat = -99;

  // selected object card
  private ModUiKit.Card objCard;
  private ModUiKit.Lbl objName;
  private ModUiKit.Text objNote;
  private ModUiKit.KV objKv;
  private int kPos, kRot, kHeld, kState;
  private ModUiKit.Badge objRisk;
  private ModUiKit.Field fx, fy, fz, fyaw, dist;
  private ModUiKit.Seg height, grip;
  private final ArrayList objControls = new ArrayList();

  // drinks
  private JComboBox drinkCombo;
  private ModUiKit.Text drinkStatus;
  private ModUiKit.Switch alsoGrace;

  // environment
  private ModUiKit.Seg opener;
  private JComboBox phoneCombo, musicCombo, takeMode;
  private ModUiKit.Switch muteSwitch;

  static final float[] HEIGHTS = { ModWorld.FLOOR_Y, ModWorld.TABLE_Y, ModWorld.BAR_Y, ModWorld.HAND_Y, ModWorld.PLAYER_Y };
  static final String[] HEIGHT_NAMES = { "Floor", "Table", "Bar", "Hand", "Eye" };

  ModUiWorld() {
    super("world", "World & Objects", "Every object in the apartment, drinks, the door, phone, music and sound.", ModUiTheme.G_CUBE);
    needsLive = true;
  }

  void build(ModUiKit.Body body) {
    JPanel top = ModUiKit.grid(2, 400, 12);
    body.add(top);
    top.add(listCard());
    top.add(objectCard());
    JPanel grid = ModUiKit.grid(2, 380, 12);
    body.add(grid);
    grid.add(drinksCard());
    grid.add(takeCard());
    body.add(environmentCard());
    select(-1);
  }

  // =====================================================================================
  // object list
  // =====================================================================================

  private ModUiKit.Card listCard() {
    ModUiKit.Card c = new ModUiKit.Card("Objects", ModUiTheme.G_LIST);
    listInfo = ModUiKit.dim("");
    c.action(listInfo);
    search = ModUiKit.field(10, "Search objects (name, key or id)", null);
    search.getDocument().addDocumentListener(new DocumentListener() {
      public void insertUpdate(DocumentEvent e) {
        fill(true);
      }

      public void removeUpdate(DocumentEvent e) {
        fill(true);
      }

      public void changedUpdate(DocumentEvent e) {
        fill(true);
      }
    });
    c.add(search);
    String[] cats = new String[ModWorld.CATEGORY_NAMES.length + 1];
    int[] cv = new int[cats.length];
    cats[0] = "All";
    cv[0] = -1;
    for (int i = 0; i < ModWorld.CATEGORY_NAMES.length; i++) {
      cats[i + 1] = ModWorld.CATEGORY_NAMES[i];
      cv[i + 1] = i;
    }
    catSeg = new ModUiKit.Seg(cats, cv, true, null, new ModUiKit.Pick() {
      public void picked(int v) {
        fill(true);
      }
    });
    catSeg.small();
    catSeg.setSelectedValue(-1);
    c.add(catSeg);
    model = new ModUiKit.RowsModel(new String[] { "Id", "Object", "Held", "Position x, y, z", "St." });
    table = new ModUiKit.Table(model);
    table.widths(new int[] { 30, 140, 52, 120, 34 });
    table.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
    table.getSelectionModel().addListSelectionListener(new ListSelectionListener() {
      public void valueChanged(ListSelectionEvent e) {
        if (e.getValueIsAdjusting()) return;
        int r = table.getSelectedRow();
        int id = r >= 0 && r < rowIds.length ? rowIds[r] : -1;
        if (id >= 0 && id != selected) select(id);
      }
    });
    c.add(ModUiKit.framed(ModUiKit.scroll(table, ModUiTheme.INPUT, 330)));
    return c;
  }

  private void fill(boolean force) {
    ModSnapshot s = ModUi.snap();
    String q = search.getText().trim().toLowerCase();
    int cat = catSeg.selected;
    long wt = s.worldValid ? s.worldTime + s.statesTime : -2;
    if (!force && wt == lastWorldTime && q.equals(lastQuery) && cat == lastCat) return;
    lastWorldTime = wt;
    lastQuery = q;
    lastCat = cat;
    ModWorld.ObjectInfo[] all = ModWorld.catalog();
    ArrayList rows = new ArrayList();
    ArrayList ids = new ArrayList();
    int count = 0;
    for (int k = 0; k < ModWorld.CATEGORY_NAMES.length; k++) {
      if (cat >= 0 && cat != k) continue;
      boolean headerDone = false;
      for (int i = 0; i < all.length; i++) {
        ModWorld.ObjectInfo o = all[i];
        if (o.category != k) continue;
        if (q.length() > 0 && (o.id + " " + o.label + " " + o.key).toLowerCase().indexOf(q) < 0) continue;
        if (!headerDone && cat < 0) {
          rows.add(new Object[] { ModUiKit.header(""), ModUiKit.header(ModWorld.CATEGORY_NAMES[k]), ModUiKit.header(""),
              ModUiKit.header(""), ModUiKit.header("") });
          ids.add(new Integer(-1));
          headerDone = true;
        }
        int h = s.worldValid ? s.heldBy[o.id] : -1;
        String pos = s.worldValid ? f0(s.posX[o.id]) + ", " + f0(s.posY[o.id]) + ", " + f0(s.posZ[o.id]) : "-";
        String st = s.statesValid && s.objectState[o.id] >= 0 ? String.valueOf(s.objectState[o.id]) : "";
        rows.add(new Object[] { ModUiKit.styled(String.valueOf(o.id), ModUiTheme.TEXT_FAINT),
            ModUiKit.styled(o.label, o.category == ModWorld.CAT_CHARACTER ? ModUiTheme.charColor(o.id) : null),
            ModUiKit.styled(h >= 0 ? ModGame.charName(h) : "", h >= 0 ? ModUiTheme.charColor(h) : null),
            ModUiKit.styled(pos, ModUiTheme.TEXT_DIM), st });
        ids.add(new Integer(o.id));
        count++;
      }
    }
    rowIds = new int[ids.size()];
    for (int i = 0; i < rowIds.length; i++) rowIds[i] = ((Integer) ids.get(i)).intValue();
    if (model.setRows(rows) && selected >= 0) {
      for (int r = 0; r < rowIds.length; r++) {
        if (rowIds[r] == selected) {
          table.getSelectionModel().setSelectionInterval(r, r);
          break;
        }
      }
    }
    listInfo.text(count + " objects" + (s.worldValid ? "" : " (positions when live)"));
  }

  // =====================================================================================
  // selected object
  // =====================================================================================

  private ModUiKit.Card objectCard() {
    objCard = new ModUiKit.Card("Selected object", ModUiTheme.G_CUBE);
    objRisk = ModUiKit.badge("-", ModUiTheme.TEXT_FAINT);
    objCard.badge(objRisk);
    objName = new ModUiKit.Lbl("Nothing selected", ModUiTheme.FONT_H2, ModUiTheme.TEXT);
    objCard.add(objName);
    objNote = ModUiKit.text("");
    objCard.add(objNote);
    objKv = new ModUiKit.KV(80);
    kPos = objKv.row("Position");
    kRot = objKv.row("Rotation");
    kHeld = objKv.row("Held by");
    kState = objKv.row("State");
    objCard.add(objKv);

    objCard.add(ModUiKit.caption("Place in front of the player (the reliable way to 'spawn' an object)"));
    dist = ModUiKit.field(56, "dist", "45");
    ModUiKit.tip(dist, "Distance in front of the camera (5..500; 45 is about arm's length)");
    height = new ModUiKit.Seg(HEIGHT_NAMES, new int[] { 0, 1, 2, 3, 4 }, true, null, null);
    height.small();
    height.setSelectedValue(1);
    for (int i = 0; i < HEIGHT_NAMES.length; i++) {
      ModUiKit.tip(height.chips[i], HEIGHT_NAMES[i] + " height, y = " + f(HEIGHTS[i]) + (i >= 1 && i <= 3 ? " (approximate)" : ""));
    }
    JPanel pl = ModUiKit.wrap(6, 6);
    pl.add(ctl(height));
    pl.add(ctl(dist));
    pl.add(ctl(ModUiKit.btn("Place", ModUiKit.K_PRIMARY, ModUiTheme.G_ARROW_D, new ModUiKit.Act() {
      void run() {
        if (selected < 0) return;
        int h = height.selected < 0 ? 1 : height.selected;
        ModUi.result(ModWorld.placeInFrontOfPlayer(selected, dist.floatValue(45f), HEIGHTS[h]));
      }
    }).tip("Moves the object in front of the camera at the chosen height; held objects are put down first and the result is verified.")));
    objCard.add(pl);

    objCard.add(ModUiKit.caption("Exact position (x, y, z, yaw)"));
    fx = ModUiKit.field(66, "x", null);
    fy = ModUiKit.field(58, "y", null);
    fz = ModUiKit.field(66, "z", null);
    fyaw = ModUiKit.field(54, "yaw", null);
    ModUiKit.tip(fyaw, "Yaw in degrees; empty keeps the current rotation");
    JPanel mv = ModUiKit.wrap(6, 6);
    mv.add(ctl(fx));
    mv.add(ctl(fy));
    mv.add(ctl(fz));
    mv.add(ctl(fyaw));
    mv.add(ctl(ModUiKit.iconBtn(ModUiTheme.G_PIN, "Fill in the object's current position", new ModUiKit.Act() {
      void run() {
        ModSnapshot s = ModUi.snap();
        if (selected < 0 || !s.worldValid) return;
        fx.setText(f(s.posX[selected]));
        fy.setText(f(s.posY[selected]));
        fz.setText(f(s.posZ[selected]));
        fyaw.setText(f0(s.rotY[selected]));
      }
    })));
    mv.add(ctl(ModUiKit.btn("Move", ModUiTheme.G_ARROW_R, new ModUiKit.Act() {
      void run() {
        if (selected < 0) return;
        float yaw = fyaw.getText().trim().length() == 0 ? Float.NaN : fyaw.floatValue(Float.NaN);
        ModUi.result(ModWorld.moveObject(selected, fx.floatValue(Float.NaN), fy.floatValue(Float.NaN), fz.floatValue(Float.NaN), yaw));
      }
    }).tip("One move command, verified 0.3 s later. Objects held by Grace/Trip are put down first.")));
    mv.add(ctl(ModUiKit.btn("Rotate", ModUiTheme.G_REFRESH, new ModUiKit.Act() {
      void run() {
        if (selected < 0) return;
        if (Float.isNaN(fyaw.floatValue(Float.NaN))) ModUi.toast("Type a yaw (degrees) first", ModLog.WARN);
        else ModUi.result(ModWorld.rotateObject(selected, 0f, fyaw.floatValue(0f), 0f));
      }
    }).tip("Sets the yaw only (rotation x/z stay 0)")));
    objCard.add(mv);

    objCard.add(ModUiKit.caption("Hand it to"));
    grip = new ModUiKit.Seg(new String[] { "Left hand", "Right hand" }, new int[] { ModWorld.GRIP_L, ModWorld.GRIP_R }, true, null, null);
    grip.small();
    grip.setSelectedValue(ModWorld.GRIP_R);
    JPanel hd = ModUiKit.wrap(6, 6);
    hd.add(ctl(ModUiKit.btn("Grace", ModUiTheme.G_HAND, new ModUiKit.Act() {
      void run() {
        if (selected >= 0) ModUi.result(ModWorld.handObjectTo(ModGame.GRACE, selected, grip.selected));
      }
    }).experimental()));
    hd.add(ctl(ModUiKit.btn("Trip", ModUiTheme.G_HAND, new ModUiKit.Act() {
      void run() {
        if (selected >= 0) ModUi.result(ModWorld.handObjectTo(ModGame.TRIP, selected, grip.selected));
      }
    }).experimental()));
    hd.add(ctl(grip));
    objCard.add(hd);
    return objCard;
  }

  private javax.swing.JComponent ctl(javax.swing.JComponent c) {
    objControls.add(c);
    return live(c);
  }

  /** Selects an object by id (-1 = none). */
  void select(int id) {
    selected = id;
    ModWorld.ObjectInfo o = id >= 0 ? ModWorld.object(id) : null;
    if (o == null) {
      objName.text("Nothing selected");
      objNote.setText("Pick an object in the list. Characters (Grace, Trip, Player) are moved from their own pages.");
      objRisk.set("-", ModUiTheme.TEXT_FAINT);
    } else {
      objName.text(o.id + "  " + o.label);
      objName.fg(o.category == ModWorld.CAT_CHARACTER ? ModUiTheme.charColor(o.id) : ModUiTheme.TEXT);
      objNote.setText(o.categoryName() + (o.pickupable ? ", can be picked up" : "") + ". Key: " + o.key
          + (o.note.length() > 0 ? ". " + o.note : ""));
      objRisk.set("MOVE: " + ModGame.riskName(o.moveRisk).toUpperCase(), ModUiTheme.riskColor(o.moveRisk));
      fx.setText("");
      fy.setText("");
      fz.setText("");
      fyaw.setText("");
    }
    for (int r = 0; r < rowIds.length; r++) {
      if (rowIds[r] == id && table.getSelectedRow() != r) {
        table.getSelectionModel().setSelectionInterval(r, r);
        table.scrollRectToVisible(table.getCellRect(r, 0, true));
      }
    }
    updateObject(ModUi.snap());
  }

  private void updateObject(ModSnapshot s) {
    boolean ok = selected >= 3 && s.isLive();
    for (int i = 0; i < objControls.size(); i++) {
      javax.swing.JComponent c = (javax.swing.JComponent) objControls.get(i);
      if (c.isEnabled() != ok) c.setEnabled(ok);
    }
    if (selected < 0 || !s.worldValid) {
      objKv.set(kPos, "-", null);
      objKv.set(kRot, "-", null);
      objKv.set(kHeld, "-", null);
      objKv.set(kState, "-", null);
      return;
    }
    objKv.set(kPos, ModGame.fmtXYZ(s.posX[selected], s.posY[selected], s.posZ[selected]), null);
    objKv.set(kRot, ModGame.fmtXYZ(s.rotX[selected], s.rotY[selected], s.rotZ[selected]), ModUiTheme.TEXT_DIM);
    int h = s.heldBy[selected];
    objKv.set(kHeld, h >= 0 ? ModGame.charName(h) + (s.heldGrip[selected] == ModWorld.GRIP_L ? " (left hand)"
        : (s.heldGrip[selected] == ModWorld.GRIP_R ? " (right hand)" : "")) : "nobody", h >= 0 ? ModUiTheme.charColor(h) : ModUiTheme.TEXT_DIM);
    int st = s.statesValid ? s.objectState[selected] : -1;
    objKv.set(kState, st < 0 ? "-" : String.valueOf(st) + (isDrink(selected) ? "  (" + fillName(st) + ", experimental)" : ""), null);
  }

  static boolean isDrink(int id) {
    return id == ModWorld.PLAYER_DRINK || id == ModWorld.TRIP_DRINK || id == ModWorld.GRACE_DRINK;
  }

  /** What is left in the glass: they sip while this is above 0 and bring it back to the bar at 0. */
  static String fillName(int st) {
    switch (st) {
      case 4: return "full";
      case 3: return "3/4";
      case 2: return "half";
      case 1: return "1/4";
      case 0: return "empty";
      default: return "?";
    }
  }

  // =====================================================================================
  // drinks / take / environment
  // =====================================================================================

  private ModUiKit.Card drinksCard() {
    ModUiKit.Card c = new ModUiKit.Card("Drinks", ModUiTheme.G_DRINK);
    c.note("Each character has one glass (player 20, Trip 21, Grace 22). Giving a drink re-skins that glass and puts it in "
        + "the drink hand, then checks it arrived.");
    drinkCombo = ModUiKit.combo(ModWorld.drinkTypes());
    c.add(ModUiKit.row("Drink", 50, live(drinkCombo)));
    JPanel w = ModUiKit.wrap(6, 6);
    w.add(live(ModUiKit.btn("Give Grace", ModUiTheme.G_DRINK, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.giveDrink(ModGame.GRACE, drink()));
      }
    }).tint(ModUiTheme.GRACE)));
    w.add(live(ModUiKit.btn("Give Trip", ModUiTheme.G_DRINK, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.giveDrink(ModGame.TRIP, drink()));
      }
    }).tint(ModUiTheme.TRIP)));
    c.add(w);
    c.add(ModUiKit.caption("For the player"));
    JPanel p = ModUiKit.wrap(6, 6);
    p.add(live(ModUiKit.btn("Place in front of me", ModUiTheme.G_DRINK, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.givePlayerDrink(drink(), ModWorld.PLAYER_DRINK_PLACE));
      }
    }).experimental().tip("Re-skins the player's glass and sets it on a table height in front of the camera.")));
    p.add(live(ModUiKit.btn("Trip offers it", ModUiTheme.G_PEOPLE, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.givePlayerDrink(drink(), ModWorld.PLAYER_DRINK_ASK_TRIP));
      }
    }).experimental().tip("Trip makes the drink at the bar, brings it and holds it out to you.")));
    c.add(p);
    c.add(ModUiKit.caption("Drink-making scene"));
    alsoGrace = new ModUiKit.Switch("Grace too", true);
    JPanel m = ModUiKit.wrap(6, 6);
    m.add(live(ModUiKit.btn("Ask Trip to make drinks", ModUiTheme.G_BOLT, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.askTripToMakeDrinks(drink(), alsoGrace.isSelected()));
      }
    }).experimental()));
    if (!ModScene.tonight()) m.add(live(alsoGrace)); // in a Remastered evening she always fetches hers
    c.add(m);
    drinkStatus = ModUiKit.text("");
    c.add(drinkStatus);
    return c;
  }

  private int drink() {
    ModWorld.DrinkType d = (ModWorld.DrinkType) drinkCombo.getSelectedItem();
    return d == null ? 5000 : d.value;
  }

  private ModUiKit.Card takeCard() {
    ModUiKit.Card c = new ModUiKit.Card("Take things away", ModUiTheme.G_HAND);
    c.badge(ModUiKit.experimental());
    c.note("Makes a character let go of what they are holding (glass, 8-ball, ...).");
    takeMode = ModUiKit.combo(ModWorld.TAKE_MODE_NAMES);
    c.add(ModUiKit.row("Then", 40, live(takeMode)));
    JPanel w = ModUiKit.wrap(6, 6);
    w.add(live(ModUiKit.btn("From Grace", ModUiTheme.G_HAND, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.takeObject(ModGame.GRACE, takeMode.getSelectedIndex()));
      }
    }).tint(ModUiTheme.GRACE).experimental()));
    w.add(live(ModUiKit.btn("From Trip", ModUiTheme.G_HAND, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.takeObject(ModGame.TRIP, takeMode.getSelectedIndex()));
      }
    }).tint(ModUiTheme.TRIP).experimental()));
    c.add(w);
    c.add(ModUiKit.caption("Stuck reaching for an object? Stop and lower the arms"));
    JPanel r = ModUiKit.wrap(6, 6);
    r.add(live(ModUiKit.btn("Stop Grace", ModUiKit.K_WARN, ModUiTheme.G_REFRESH, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.letGo(ModGame.GRACE));
      }
    })));
    r.add(live(ModUiKit.btn("Stop Trip", ModUiKit.K_WARN, ModUiTheme.G_REFRESH, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.letGo(ModGame.TRIP));
      }
    })));
    c.add(r);
    return c;
  }

  private ModUiKit.Card environmentCard() {
    ModUiKit.Card c = new ModUiKit.Card("Apartment & sound", ModUiTheme.G_MUSIC);
    JPanel g = ModUiKit.grid(3, 250, 14);
    // door
    JPanel door = ModUiKit.column(6);
    door.add(ModUiKit.caption("Front door"));
    opener = new ModUiKit.Seg(new String[] { "Grace", "Trip" }, new int[] { 0, 1 }, true,
        new Color[] { ModUiTheme.GRACE, ModUiTheme.TRIP }, null);
    opener.small();
    opener.setSelectedValue(1);
    JPanel dr = ModUiKit.wrap(6, 6);
    dr.add(live(ModUiKit.btn("Open", ModUiTheme.G_DOOR, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.door(true, opener.selected));
      }
    })));
    dr.add(live(ModUiKit.btn("Close", ModUiTheme.G_DOOR, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.door(false, opener.selected));
      }
    })));
    dr.add(live(opener));
    door.add(dr);
    g.add(door);
    // phone
    JPanel ph = ModUiKit.column(6);
    ph.add(ModUiKit.caption("Phone / answering machine"));
    ArrayList calls = new ArrayList();
    ModWorld.PhoneBehavior[] pb = ModWorld.phoneBehaviors();
    for (int i = 0; i < pb.length; i++) if (pb[i].value <= 0 || !ModScene.tonight()) calls.add(pb[i]);
    phoneCombo = ModUiKit.combo(calls.toArray());
    if (ModScene.tonight()) ModUiKit.tip(phoneCombo, "The calls and messages recorded in 2005 are only in Enhanced and Classic.");
    ph.add(ModUiKit.line(new java.awt.Component[] { live(phoneCombo), live(ModUiKit.btn("Go", ModUiTheme.G_PHONE, new ModUiKit.Act() {
      void run() {
        ModWorld.PhoneBehavior b = (ModWorld.PhoneBehavior) phoneCombo.getSelectedItem();
        if (b != null) ModUi.result(ModWorld.phoneCall(b.value));
      }
    })) }, 0));
    g.add(ph);
    // music
    JPanel mu = ModUiKit.column(6);
    mu.add(ModUiKit.caption("Music"));
    musicCombo = ModUiKit.combo(ModWorld.MUSIC_TRACK_NAMES);
    mu.add(ModUiKit.line(new java.awt.Component[] { live(musicCombo), live(ModUiKit.iconBtn(ModUiTheme.G_PLAY, "Play the track", new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.music(0, musicCombo.getSelectedIndex()));
      }
    })), live(ModUiKit.iconBtn(ModUiTheme.G_STOP, "Stop the track", new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.music(1, musicCombo.getSelectedIndex()));
      }
    })) }, 0));
    g.add(mu);
    // sound
    JPanel sf = ModUiKit.column(6);
    sf.add(ModUiKit.caption("Sound effects"));
    JPanel sr = ModUiKit.wrap(6, 6);
    sr.add(live(ModUiKit.btn("Breaking glass", ModUiTheme.G_BOLT, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.soundEffect(ModWorld.SFX_BREAKING_GLASS));
      }
    })));
    sr.add(live(ModUiKit.btn("Blender", ModUiTheme.G_BOLT, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.soundEffect(ModWorld.SFX_BLENDER));
      }
    })));
    sf.add(sr);
    muteSwitch = new ModUiKit.Switch(ModScene.tonight() ? "Mute the game's noises (experimental)" : "Mute voices and noises (experimental)", ModWorld.isMuted());
    ModUiKit.tip(muteSwitch, "The music goes on." + (ModScene.tonight() ? " The voices do not come from the game tonight." : ""));
    muteSwitch.addActionListener(new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.mute(muteSwitch.isSelected()));
      }
    });
    sf.add(live(muteSwitch));
    g.add(sf);
    // player
    JPanel pi = ModUiKit.column(6);
    pi.add(ModUiKit.caption("Player control"));
    JPanel pr = ModUiKit.wrap(6, 6);
    pr.add(live(ModUiKit.btn("Input on", ModUiTheme.G_CHECK, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.playerInput(true));
      }
    })));
    pr.add(live(ModUiKit.btn("Input off", ModUiTheme.G_STOP, new ModUiKit.Act() {
      void run() {
        ModUi.result(ModWorld.playerInput(false));
      }
    })));
    pi.add(pr);
    g.add(pi);
    // physical
    JPanel rk = ModUiKit.column(6);
    rk.add(ModUiKit.caption("Trip gets physical (risky)"));
    JPanel rr = ModUiKit.wrap(6, 6);
    rr.add(live(ModUiKit.btn("Grab player", ModUiKit.K_DANGER, ModUiTheme.G_HAND, new ModUiKit.Act() {
      void run() {
        if (ModUi.confirm("Trip grabs the player", "Let Trip grab the player? Risky: he may hold on until you press 'Throw out'.")) {
          ModUi.result(ModWorld.tripGrabsPlayer());
        }
      }
    }).experimental()));
    rr.add(live(ModUiKit.btn("Throw out", ModUiKit.K_DANGER, ModUiTheme.G_DOOR, new ModUiKit.Act() {
      void run() {
        if (ModUi.confirm("Trip throws the player out", "Let Trip throw the player out? This usually ends the story.")) {
          ModUi.result(ModWorld.tripThrowsPlayer());
        }
      }
    }).experimental()));
    rk.add(rr);
    g.add(rk);
    c.add(g);
    return c;
  }

  void refresh(ModSnapshot s) {
    fill(false);
    updateObject(s);
    if (muteSwitch.isSelected() != ModWorld.isMuted()) muteSwitch.setSelected(ModWorld.isMuted());
    StringBuffer sb = new StringBuffer();
    int[] glasses = { ModWorld.GRACE_DRINK, ModWorld.TRIP_DRINK, ModWorld.PLAYER_DRINK };
    String[] who = { "Grace's glass", "Trip's glass", "Player's glass" };
    if (!s.worldValid) sb.append("Glass status appears when the scene is live.");
    else {
      for (int i = 0; i < 3; i++) {
        int id = glasses[i];
        int h = s.heldBy[id];
        int st = s.statesValid ? s.objectState[id] : -1;
        if (i > 0) sb.append('\n');
        sb.append(who[i]).append(": ").append(h >= 0 ? "held by " + ModGame.charName(h) : "not held");
        if (st >= 0) sb.append(", fill ").append(fillName(st));
      }
    }
    drinkStatus.setText(sb.toString());
  }
}
