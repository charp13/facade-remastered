package facade;

import java.util.Iterator;

import facade.nativeinterface.NativeAnimationInterface;
import facade.util.HeldObjectSensePacket;
import facade.util.ObjectSensePacket;
import facade.util.ObjectStateSensePacket;
import facade.util.Point3D;

/**
 * Thin, throttled wrapper around NativeAnimationInterface. Every queued write goes through
 * ModEngine.beforeNativeWrite(). Only natives that actually exist in the DLL are used
 * (getObjectState / resetObjectActivation / resetAllObjectActivations are NOT exported).
 *
 * Call these only on the ModEngine worker thread, and only once the scene is live
 * (ModGame.requireLive()). Reads are synchronous but lag one engine frame behind writes.
 */
public final class ModNative {
  public static final int GRIP_L = 50; // BeatConstants.gr_/tr_attachPointID_gripL
  public static final int GRIP_R = 66; // BeatConstants.gr_/tr_attachPointID_gripR

  private ModNative() {}

  // ---------------------------------------------------------------- writes (throttled)

  public static void setPosition(int id, float x, float y, float z) {
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.setObjectPosition(id, x, y, z);
  }

  /** Yaw in world degrees; the game always passes (0, yaw, 0). */
  public static void setYaw(int id, float yawDeg) {
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.setObjectRotation(id, 0.0f, yawDeg, 0.0f);
  }

  public static void setRotation(int id, float rx, float ry, float rz) {
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.setObjectRotation(id, rx, ry, rz);
  }

  public static void animEngineInfo(int cmd, int value) {
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.setAnimEngineInfo(cmd, value);
  }

  public static void objectToHold(int charId, int grip, int objId) {
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.setObjectToHold(charId, grip, objId);
  }

  public static void music(int action, int track) {
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.music(action, track);
  }

  public static void littleAction(int charId, int action, int param, float seconds) {
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.miscLittleAction(charId, action, param, seconds);
  }

  public static void resetActivationCopy(int charId) {
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.resetMyCopyOfAllObjectActivations(charId);
  }

  public static void eventLog(String s) {
    ModEngine.beforeNativeWrite();
    NativeAnimationInterface.addEventInfoToLog(s);
  }

  // ---------------------------------------------------------------- reads

  public static Point3D position(int id) {
    Point3D p = new Point3D();
    NativeAnimationInterface.getObjectPosition(id, p);
    return p;
  }

  public static Point3D rotation(int id) {
    Point3D p = new Point3D();
    NativeAnimationInterface.getObjectRotation(id, p);
    return p;
  }

  /** Fills 49-element arrays (indexed by object id). */
  public static void allTransforms(float[] px, float[] py, float[] pz, float[] rx, float[] ry, float[] rz) {
    ObjectSensePacket pos = new ObjectSensePacket();
    ObjectSensePacket rot = new ObjectSensePacket();
    NativeAnimationInterface.getAllObjectPositions(pos);
    NativeAnimationInterface.getAllObjectRotations(rot);
    for (int i = 0; i < pos.info.length; i++) {
      ObjectSensePacket.ObjectSenseInfo in = pos.info[i];
      if (in != null && ModGame.validObject(in.objectID)) {
        px[in.objectID] = in.x;
        py[in.objectID] = in.y;
        pz[in.objectID] = in.z;
      }
    }
    for (int i = 0; i < rot.info.length; i++) {
      ObjectSensePacket.ObjectSenseInfo in = rot.info[i];
      if (in != null && ModGame.validObject(in.objectID)) {
        rx[in.objectID] = in.x;
        ry[in.objectID] = in.y;
        rz[in.objectID] = in.z;
      }
    }
  }

  /**
   * Fresh held-object read (a fresh packet every time: the packet is a HashMap that the native only
   * adds to, so reusing one would keep stale entries). Arrays are indexed by object id; -1 = none.
   */
  public static void heldObjects(int[] heldBy, int[] grip, int[] category) {
    for (int i = 0; i < heldBy.length; i++) {
      heldBy[i] = -1;
      if (grip != null) grip[i] = -1;
      if (category != null) category[i] = -1;
    }
    HeldObjectSensePacket p = new HeldObjectSensePacket();
    NativeAnimationInterface.getAllHeldObjects(p);
    Iterator it = p.iterator();
    while (it.hasNext()) {
      Object o = it.next();
      if (!(o instanceof HeldObjectSensePacket.HeldObjectInfo)) continue;
      HeldObjectSensePacket.HeldObjectInfo h = (HeldObjectSensePacket.HeldObjectInfo) o;
      if (!ModGame.validObject(h.objectID) || h.objectID >= heldBy.length) continue;
      heldBy[h.objectID] = h.characterID;
      if (grip != null) grip[h.objectID] = h.attachPointID;
      if (category != null) category[h.objectID] = h.objectCategory;
    }
  }

  /** Character id holding objId (0/1/2), or -1. */
  public static int holderOf(int objId) {
    int[] by = new int[ModGame.OBJECT_COUNT];
    heldObjects(by, null, null);
    return ModGame.validObject(objId) ? by[objId] : -1;
  }

  /** Object states via getAllObjectStates (the only working state read). -1 = not reported. */
  public static void objectStates(int[] out) {
    for (int i = 0; i < out.length; i++) out[i] = -1;
    ObjectStateSensePacket p = new ObjectStateSensePacket();
    NativeAnimationInterface.getAllObjectStates(p);
    Iterator it = p.iterator();
    while (it.hasNext()) {
      Object o = it.next();
      if (!(o instanceof ObjectStateSensePacket.ObjectStateInfo)) continue;
      ObjectStateSensePacket.ObjectStateInfo s = (ObjectStateSensePacket.ObjectStateInfo) o;
      if (s.objectID >= 0 && s.objectID < out.length) out[s.objectID] = s.state;
    }
  }
}
