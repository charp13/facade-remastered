package facade;

import java.lang.reflect.Field;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;
import java.util.Vector;

import TemplateCompiler.NLUMain;

import jess.JessEvent;
import jess.JessException;
import jess.JessListener;
import jess.Rete;

/**
 * DA commit gate (notes/llm_integration.md 2.2, hook H3). Wraps the template NLU's TemplateCompiler.FactListener (the
 * Jess listener that turns (DA ...) facts into DAWMEs and, on HALT, adds them to TripMemory) in place, at the same
 * position in the listener list. Every event is forwarded unchanged, except:
 * - on the HALT that ends a fresh player utterance which ModAi claims, the DAWMEs collected so far are copied (and,
 *   when ModAi holds the utterance, the list is cleared so the original flushes nothing); the copy goes to ModAi;
 * - during a dry run (ModAi.dryRunActive()), "_timeout" facts are not forwarded (they would arm the NLU's TimeOut).
 * With the AI off, Understanding off or no fresh raw text, the wrapper is a pure pass-through, identical to the game.
 *
 * Any failure inside the mod falls back to the original behaviour; held DAs are committed directly.
 */
public final class ModDaGate implements JessListener {
  public static final int HALT = 16384;
  public static final int FACT = 16;

  private static volatile boolean installed;
  private static volatile String state = "not installed";
  private static Field wmeListField;
  private static volatile long halts, claimed, heldCount;

  private final JessListener original;

  private ModDaGate(JessListener original) {
    this.original = original;
  }

  public static boolean isInstalled() {
    return installed;
  }

  public static String state() {
    return state;
  }

  /** HALT events seen / claimed for the AI / held (DAs withheld from the game until the AI decided). */
  public static long[] counters() {
    return new long[] { halts, claimed, heldCount };
  }

  /**
   * Installs the wrapper once. Safe from any thread (the listener list is copied by Jess on every broadcast, and the
   * swap happens under the list's own lock). Returns a status text.
   */
  public static synchronized String install(NLUMain n) {
    if (installed) return state;
    if (n == null) return state = "not installed: NLU not ready";
    try {
      Field fE = ModGame.declaredField(ModGame.loadClass("TemplateCompiler.NLUMain"), "nluEngine");
      if (fE == null) return state = "not installed: NLUMain.nluEngine not found";
      Rete r = (Rete) fE.get(n);
      if (r == null) return state = "not installed: no Jess engine";
      JessListener orig = null;
      Iterator it = r.listJessListeners();
      while (it.hasNext()) {
        Object o = it.next();
        if (o instanceof ModDaGate) {
          installed = true;
          return state = "installed";
        }
        if (o != null && "TemplateCompiler.FactListener".equals(o.getClass().getName())) orig = (JessListener) o;
      }
      if (orig == null) return state = "not installed: FactListener not found";
      Field fl = ModGame.declaredField(orig.getClass(), "WMElist");
      if (fl == null || !(fl.get(null) instanceof Vector)) return state = "not installed: FactListener.WMElist not found";
      wmeListField = fl;
      ModDaGate gate = new ModDaGate(orig);
      boolean inPlace = false;
      try {
        Field fJes = ModGame.declaredField(r.getClass(), "m_jes");
        Object jes = fJes == null ? null : fJes.get(r);
        Field fL = jes == null ? null : ModGame.declaredField(jes.getClass(), "m_listeners");
        Object l = fL == null ? null : fL.get(jes);
        if (l instanceof List) {
          List list = (List) l;
          synchronized (list) {
            int idx = list.indexOf(orig);
            if (idx >= 0) {
              list.set(idx, gate);
              inPlace = true;
            }
          }
        }
      } catch (Throwable ignored) {
        inPlace = false;
      }
      if (!inPlace) {
        r.removeJessListener(orig);
        r.addJessListener(gate);
      }
      installed = true;
      state = "installed" + (inPlace ? "" : " (appended)");
      ModLog.info("ai", "DA gate " + state + " on the template NLU");
      return state;
    } catch (Throwable t) {
      return state = "not installed: " + t;
    }
  }

  static Vector wmeList() throws Exception {
    return (Vector) wmeListField.get(null);
  }

  public void eventHappened(JessEvent e) throws JessException {
    int type = e.getType();
    if (type != HALT) {
      if (type == FACT && dropFact(e)) return;
      original.eventHappened(e);
      return;
    }
    halts++;
    Object claim = null;
    ArrayList copy = null;
    boolean held = false;
    Vector v = null;
    try {
      claim = ModAi.claimHalt();
      if (claim != null) {
        v = wmeList();
        synchronized (v) {
          copy = new ArrayList(v);
          held = ModAi.shouldHold(claim, copy);
          if (held) v.removeAllElements();
        }
        claimed++;
        if (held) heldCount++;
      }
    } catch (Throwable t) {
      if (held && v != null && copy != null) {
        synchronized (v) {
          v.addAll(0, copy); // undo: the original flushes them as usual
        }
      }
      claim = null;
      held = false;
    }
    try {
      original.eventHappened(e);
    } finally {
      if (claim != null) {
        try {
          ModAi.onTemplateDas(claim, copy, held);
        } catch (Throwable t) {
          if (held) ModAi.commitDirect(copy, "gate error");
        }
      }
    }
  }

  private static boolean dropFact(JessEvent e) {
    try {
      if (!ModAi.dryRunActive()) return false;
      Object o = e.getObject();
      return o instanceof jess.Fact && "_timeout".equals(((jess.Fact) o).getDeftemplate().getBaseName());
    } catch (Throwable t) {
      return false;
    }
  }
}
