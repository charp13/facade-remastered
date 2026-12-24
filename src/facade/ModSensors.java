package facade;

import facade.nativeinterface.NativeAnimationInterface;
import facade.util.IntegerRef;
import facade.util.ObjectActivationSensePacket;

/**
 * Stands between two of the game's sensors and the engine, so that ModScene hears what the player does with their hands.
 * The sensors stay the game's own classes; at install time each one's call to the engine is pointed here
 * (src/setup/patches.json). Nothing here can throw into the game except the engine call itself.
 */
public final class ModSensors {
  private static final int TRIP = 1;

  private ModSensors() {}

  /** Clicks on objects. ModScene may keep one for itself (front door, lift button): then the game does not see it. */
  public static void getMyCopyOfAllObjectActivations(int who, ObjectActivationSensePacket packet) {
    NativeAnimationInterface.getMyCopyOfAllObjectActivations(who, packet);
    if (who != TRIP) return; // both characters get a copy of every click; one is enough
    for (int i = 0; i < 49; i++) {
      try {
        ObjectActivationSensePacket.ObjectActivationEntry e = packet.getActivationInfo(i);
        if (e.activation != -1 && !ModScene.onObject(i, e.activation, e.activatorID)) e.activation = -1;
      } catch (Throwable ignored) {
      }
    }
  }

  /** Hugs, kisses and so on: reported to ModScene as well. */
  public static void getPlayerGesture(IntegerRef gesture, IntegerRef object, IntegerRef part) {
    NativeAnimationInterface.getPlayerGesture(gesture, object, part);
    if (gesture.i == -1) return;
    try {
      ModScene.onPlayerGesture(gesture.i, object.i, part.i);
    } catch (Throwable ignored) {
    }
  }
}
