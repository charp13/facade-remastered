package facade;

/**
 * A unit of work executed on the ModEngine worker thread.
 * Return a short human-readable result; throwing is allowed (the engine catches everything).
 */
public interface ModTask {
  String run() throws Throwable;
}
