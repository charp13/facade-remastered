package facade;

import TemplateCompiler.NLUMain;

import facade.characters.wmedef.AnaphoricReferenceWME;
import facade.characters.wmedef.PostBeatMixinInfoWME;

/**
 * The game's own language parser, made known to the mod: ModNlu needs the live object to hand it a typed line, and
 * ModDaGate to listen to what it understood. At install time one name in the game's Main$4NluTemplateThread is changed
 * (src/setup/patches.json), so that the game creates this class instead of its parent. Nothing else about it changes.
 */
public class ModNluMain extends NLUMain {
  /** The live parser; null until the game has created it. */
  public static volatile NLUMain NLU;
  /** True as soon as the game began to create it. */
  public static volatile boolean IN_USE;

  public ModNluMain(String rules, String map, String beat, AnaphoricReferenceWME who, PostBeatMixinInfoWME mixin) {
    super(started(rules), map, beat, who, mixin);
    NLU = this;
    try {
      // only when the AI is on; otherwise ModAi installs the gate when it is switched on
      if (ModSettings.getBool(ModSettings.AI_ENABLED, false)) ModDaGate.install(this);
    } catch (Throwable ignored) {
      // the game parses without the gate as well
    }
  }

  private static String started(String s) {
    IN_USE = true;
    return s;
  }
}
