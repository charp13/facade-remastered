package facade;

import java.awt.Component;
import java.awt.Container;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileReader;
import java.util.ArrayList;
import java.util.List;
import java.util.StringTokenizer;

import javax.swing.AbstractButton;
import javax.swing.JComboBox;

import facade.nativeinterface.NativeAnimationInterface;
import facade.util.Point3D;

/**
 * Developer command channel (off unless util/mod/facademod.debug exists when the game starts).
 * Every 500 ms the worker looks for util/mod/debug-cmd.txt, renames it to debug-cmd.done and runs each line,
 * logging results under [debug]. Lets engine experiments run without rebuilding or restarting the game.
 *
 * Commands: where OBJ | pos OBJ X Y Z | yaw OBJ DEG | hold CHAR GRIP OBJ | info CMD VAL |
 * pickup CHAR PART SCRIPT OBJ | putdown CHAR PART SCRIPT OBJ SURFACE X Y Z PARAM | front OBJ DIST HEIGHT |
 * held | sleep MS | say TEXT | guest TEXT (typed by the guest, remaster mode)
 * Recordings of 2005: line CHAR SCRIPT (pushes one, as the original does) | block 0 / block 1 (0 lets them be heard in a
 * Remastered evening until block 1)
 * Mod menu: click PAGE TEXT (presses the first button, chip or switch of a page that has this text or tooltip, questions are
 * answered with yes; PAGE is its key: dashboard characters story therapy world player ai params stageplays settings) |
 * controls PAGE (lists them all, with the reason why one rests) | pick PAGE TEXT (chooses the first list entry that starts with TEXT)
 * AI calibration: mouthscan CHAR MS [SCRIPT] (samples getMouthShape every 50 ms for MS ms, optionally while the
 * character speaks recorded line SCRIPT, and logs the histogram) | mouth CHAR SHAPE (setMouthShape) |
 * ai TEXT (dry-run understanding: the game's template DAs and, if the AI is on, the model's DAs; nothing is committed)
 */
final class ModDebug {
  private ModDebug() {}

  static File modDir() {
    String sep = File.separator;
    try {
      return new File(System.getProperty("user.dir"), ".." + sep + ".." + sep + "mod").getCanonicalFile();
    } catch (Throwable t) {
      return new File(System.getProperty("user.dir"), ".." + sep + ".." + sep + "mod");
    }
  }

  static boolean enabled() {
    return new File(modDir(), "facademod.debug").exists();
  }

  static void start() {
    if (!enabled()) return;
    ModEngine.addPeriodic("debug-cmd", 500, new ModTask() {
      public String run() {
        poll();
        return null;
      }
    });
    ModLog.info("debug", "Debug command channel on: write commands to " + new File(modDir(), "debug-cmd.txt"));
  }

  private static void poll() {
    File f = new File(modDir(), "debug-cmd.txt");
    if (!f.isFile()) return;
    File done = new File(modDir(), "debug-cmd.done");
    done.delete();
    if (!f.renameTo(done)) return;
    BufferedReader r = null;
    try {
      r = new BufferedReader(new FileReader(done));
      String line;
      while ((line = r.readLine()) != null) {
        line = line.trim();
        if (line.length() == 0 || line.startsWith("#")) continue;
        String res;
        try {
          res = run(line);
        } catch (Throwable t) {
          res = "failed: " + t;
        }
        ModLog.info("debug", line + "  =>  " + res);
      }
    } catch (Throwable t) {
      ModLog.warn("debug", "Could not read commands: " + t);
    } finally {
      try {
        if (r != null) r.close();
      } catch (Throwable ignored) {
      }
    }
  }

  /** A click by the developer is running: ModUi.confirm says yes. */
  static boolean sure;

  /** Every button, chip and switch under c, top to bottom. */
  static void buttons(Component c, List out) {
    if (c instanceof AbstractButton && !(c.getParent() instanceof JComboBox)) out.add(c);
    if (c instanceof Container) {
      Component[] cs = ((Container) c).getComponents();
      for (int k = 0; k < cs.length; k++) buttons(cs[k], out);
    }
  }

  /** "Text (tooltip)" of a button, without markup. */
  static String name(AbstractButton b) {
    String tip = b.getToolTipText();
    tip = tip == null ? "" : tip.replaceAll("<br>", " ").replaceAll("<[^>]*>", "").replaceAll("&amp;", "&");
    return b.getText().length() == 0 ? tip : b.getText() + (tip.length() > 0 ? " (" + tip + ")" : "");
  }

  private static void combos(Component c, List out) {
    if (c instanceof JComboBox) out.add(c);
    else if (c instanceof Container) {
      Component[] cs = ((Container) c).getComponents();
      for (int k = 0; k < cs.length; k++) combos(cs[k], out);
    }
  }

  /** EDT. */
  private static String menu(String what, String page, String text) {
    int p = ModUi.indexOf(page);
    if (p < 0) return "no page " + page;
    ModUi.showPage(p);
    Component root = ModUi.pages()[p].component();
    ArrayList l = new ArrayList();
    if (what.equals("pick")) {
      combos(root, l);
      for (int k = 0; k < l.size(); k++) {
        JComboBox b = (JComboBox) l.get(k);
        for (int n = 0; n < b.getItemCount(); n++) {
          if (!String.valueOf(b.getItemAt(n)).toLowerCase().startsWith(text.toLowerCase())) continue;
          b.setSelectedIndex(n);
          return "chosen: " + b.getItemAt(n);
        }
      }
      return "no such list entry";
    }
    buttons(root, l);
    StringBuffer sb = new StringBuffer();
    for (int pass = 0; pass < 2; pass++) { // the exact text first, then any that contains it
      for (int k = 0; k < l.size(); k++) {
        AbstractButton b = (AbstractButton) l.get(k);
        if (!b.isVisible() || name(b).length() == 0) continue; // a scroll bar's arrows
        if (what.equals("controls")) {
          if (pass == 0) sb.append(b.isEnabled() ? "\n  on   " : "\n  off  ").append(name(b));
          continue;
        }
        if (pass == 0 ? !b.getText().equalsIgnoreCase(text) : name(b).toLowerCase().indexOf(text.toLowerCase()) < 0) continue;
        if (!b.isEnabled()) return "rests: " + name(b);
        sure = true;
        try {
          b.doClick();
        } finally {
          sure = false;
        }
        return "pressed: " + name(b);
      }
    }
    return sb.length() == 0 ? "no such control" : sb.toString();
  }

  private static String run(String line) throws Exception {
    StringTokenizer st = new StringTokenizer(line);
    String c = st.nextToken().toLowerCase();
    if (c.equals("sleep")) {
      Thread.sleep(Math.min(5000, Integer.parseInt(st.nextToken())));
      return "ok";
    }
    if (c.equals("click") || c.equals("controls") || c.equals("pick")) {
      final String what = c, page = st.nextToken().toLowerCase(), text = st.hasMoreTokens() ? st.nextToken("").trim() : "";
      javax.swing.SwingUtilities.invokeLater(new Runnable() {
        public void run() {
          String r;
          try {
            r = menu(what, page, text);
          } catch (Throwable t) {
            r = "failed: " + t;
          }
          ModLog.info("debug", what + " " + page + " " + text + "  =>  " + r);
        }
      });
      return "asked the menu";
    }
    if (c.equals("say")) return ModNlu.inject(line.substring(3).trim());
    if (c.equals("guest")) return "taken: " + ModScene.onText(line.substring(5).trim()); // as if typed, for the live story engine
    if (c.equals("ai")) {
      final String text = line.substring(2).trim();
      String r = ModAi.dryRun(text, new ModAi.DryRunListener() {
        public void dryRunDone(ModAi.DryRunResult d) {
          ModLog.info("debug", "ai \"" + text + "\": template " + (d.template == null ? "(not run)" : ModAiRules.format(d.template))
              + " | model " + (d.model == null ? "(none)" : ModAiRules.format(d.model)) + " [" + d.status + " " + d.reason + " "
              + d.ms + " ms] offscript=" + d.offscript + " addressee=" + d.addressee + " gist=" + d.gist
              + (d.assistWould.length() > 0 ? " | assist would use: " + d.assistWould : "") + (d.note.length() > 0 ? " | " + d.note : ""));
        }
      });
      return r == null ? "dry run started" : r;
    }
    if (c.equals("mouthscan")) {
      int ch = i(st);
      int ms = Math.max(100, Math.min(30000, i(st)));
      int script = st.hasMoreTokens() ? i(st) : -1;
      return mouthScan(ch, ms, script);
    }
    if (c.equals("mouth")) {
      int ch = i(st), shape = i(st);
      if (!ModGame.validActor(ch)) return "CHAR must be 0 (Grace) or 1 (Trip)";
      String live = ModGame.requireLive();
      if (live != null) return live;
      ModEngine.beforeNativeWrite();
      NativeAnimationInterface.setMouthShape(ch, shape);
      facade.util.IntegerRef r = new facade.util.IntegerRef();
      NativeAnimationInterface.getMouthShape(ch, r);
      return "setMouthShape(" + ch + ", " + shape + "); getMouthShape now reads " + r.getI() + " (one frame behind)";
    }
    if (c.equals("goal")) { // goal CH PRIO STAGING(0|1) MAXMS Signature(int, int) | i1 f2 ...
      int ch = i(st), prio = i(st), staging = i(st), max = i(st);
      String rest = st.nextToken("").trim();
      int bar = rest.indexOf('|');
      String sig = (bar < 0 ? rest : rest.substring(0, bar)).trim();
      java.util.ArrayList a = new java.util.ArrayList();
      if (bar >= 0) {
        StringTokenizer at = new StringTokenizer(rest.substring(bar + 1));
        while (at.hasMoreTokens()) a.add(ModAbl.parseArg(at.nextToken()));
      }
      final ModAbl.Goal g = ModAbl.post(ch, sig, a.toArray(), prio, staging != 0, max, "debug");
      if (g == null) return "refused";
      ModEngine.schedule("goal state", new ModTask() {
        public String run() {
          return "debug goal after 1.5 s: " + g;
        }
      }, 1500);
      return "posted " + sig;
    }
    if (c.equals("abt")) {
      ModAbl.dumpRoot(i(st));
      return "pumps " + ModAbl.pumps(0) + "/" + ModAbl.pumps(1);
    }
    if (c.equals("block")) {
      ModDialogTap.setBlocked(i(st) != 0);
      return "recorded dialogue " + (ModDialogTap.isBlocked() ? "blocked" : "allowed");
    }
    if (c.equals("line")) {
      int ch = i(st);
      return ModActions.sayLine(ch, i(st));
    }
    if (c.equals("dropbeats")) return ModStory.dropBeats(i(st)); // removes every unused beat with id >= N
    if (c.equals("beat")) {
      return "active " + (ModGame.activeBeat() == null ? "none" : ModGame.activeBeat().getBeatName()) + ", unused " + ModStory.unusedBeats().size()
          + ", phase " + ModGame.computePhase() + ", tension " + ModGame.tension() + ", affinity "
          + (ModGame.storyStatus() == null ? "-" : String.valueOf(ModGame.storyStatus().getAffinity())) + ", status "
          + (ModGame.beatStatusWME() == null ? "-" : String.valueOf(ModGame.beatStatusWME().getStatus())) + ", evening: " + ModScene.stateText();
    }
    if (c.equals("ctxoff")) return ModStory.clearReactionContexts();
    if (c.equals("where")) {
      int o = i(st);
      Point3D p = ModNative.position(o);
      Point3D r = ModNative.rotation(o);
      return ModWorld.label(o) + " at (" + p.x + ", " + p.y + ", " + p.z + ") rot (" + r.x + ", " + r.y + ", " + r.z
          + ") held by " + ModNative.holderOf(o);
    }
    if (c.equals("voice")) {
      final int ch = i(st);
      ModAi.testVoice(ch);
      return "voice test requested for " + ModGame.charName(ch);
    }
    if (c.equals("givedrink")) {
      int ch = i(st);
      return ModWorld.giveDrink(ch, i(st));
    }
    if (c.equals("playerdrink")) return ModWorld.givePlayerDrink(i(st), ModWorld.PLAYER_DRINK_PLACE);
    if (c.equals("tp")) return ModWorld.teleportTo(st.nextToken());
    if (c.equals("look")) {
      int ch = i(st);
      Point3D p = ModNative.position(ch);
      Point3D me = ModNative.position(ModGame.PLAYER);
      float yaw = (float) Math.toDegrees(Math.atan2(p.x - me.x, -(p.z - me.z)));
      ModNative.setYaw(ModGame.PLAYER, yaw);
      return "player yaw " + yaw;
    }
    if (c.equals("held")) {
      int[] by = new int[ModGame.OBJECT_COUNT], grip = new int[ModGame.OBJECT_COUNT], cat = new int[ModGame.OBJECT_COUNT];
      ModNative.heldObjects(by, grip, cat);
      StringBuffer sb = new StringBuffer();
      for (int k = 0; k < by.length; k++) {
        if (by[k] < 0) continue;
        sb.append(k).append("->").append(by[k]).append("/grip").append(grip[k]).append("/cat").append(cat[k]).append(' ');
      }
      return sb.length() == 0 ? "nothing held" : sb.toString();
    }
    ModEngine.beforeNativeWrite();
    if (c.equals("pos")) {
      int o = i(st);
      ModNative.setPosition(o, f(st), f(st), f(st));
      return "ok";
    }
    if (c.equals("yaw")) {
      int o = i(st);
      ModNative.setYaw(o, f(st));
      return "ok";
    }
    if (c.equals("hold")) {
      int ch = i(st), grip = i(st), o = i(st);
      ModNative.objectToHold(ch, grip, o);
      return "ok";
    }
    if (c.equals("info")) {
      int cmd = i(st), val = i(st);
      ModNative.animEngineInfo(cmd, val);
      return "ok";
    }
    if (c.equals("pickup")) {
      int ch = i(st), part = i(st), script = i(st), o = i(st);
      NativeAnimationInterface.doPickupObjGestureAnimation(ch, part, script, o, -1, new facade.primact.DoPickupObjGestureAnimation());
      return "ok";
    }
    if (c.equals("putdown")) {
      int ch = i(st), part = i(st), script = i(st), o = i(st), surf = i(st);
      float x = f(st), y = f(st), z = f(st);
      int param = i(st);
      NativeAnimationInterface.doPutdownObjGestureAnimation(ch, part, script, o, surf, x, y, z, param,
          new facade.primact.DoPutdownObjGestureAnimation());
      return "ok";
    }
    if (c.equals("rehearse")) return ModEnding.rehearse(st.nextToken());
    if (c.equals("front")) {
      int o = i(st);
      return ModWorld.placeInFrontOfPlayer(o, f(st), f(st));
    }
    return "unknown command";
  }

  /** Samples getMouthShape(ch) every 50 ms on the worker (non-blocking periodic job) and logs a histogram. */
  private static String mouthScan(final int ch, final int ms, int script) {
    if (!ModGame.validActor(ch)) return "CHAR must be 0 (Grace) or 1 (Trip)";
    String live = ModGame.requireLive();
    if (live != null) return live;
    if (script >= 0) ModActions.sayLine(ch, script); // runs inline: we are on the worker
    final long end = System.currentTimeMillis() + ms;
    final java.util.TreeMap hist = new java.util.TreeMap();
    final StringBuffer seq = new StringBuffer();
    final int[] n = new int[1];
    ModEngine.addPeriodic("mouthscan", 50, new ModTask() {
      public String run() {
        facade.util.IntegerRef r = new facade.util.IntegerRef();
        NativeAnimationInterface.getMouthShape(ch, r);
        Integer k = new Integer(r.getI());
        Integer old = (Integer) hist.get(k);
        hist.put(k, new Integer(old == null ? 1 : old.intValue() + 1));
        n[0]++;
        if (seq.length() < 1500) seq.append(r.getI()).append(' ');
        if (System.currentTimeMillis() >= end) {
          ModEngine.removePeriodic("mouthscan");
          ModLog.info("debug", "mouthscan " + ModGame.charName(ch) + ": " + n[0] + " samples, value -> count " + hist
              + "; sequence: " + seq.toString().trim());
        }
        return null;
      }
    });
    return "sampling " + ModGame.charName(ch) + "'s mouth shape for " + ms + " ms" + (script >= 0 ? " while saying line " + script : "");
  }

  private static int i(StringTokenizer st) {
    return Integer.parseInt(st.nextToken());
  }

  private static float f(StringTokenizer st) {
    return Float.parseFloat(st.nextToken());
  }
}
