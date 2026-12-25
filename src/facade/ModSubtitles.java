package facade;

/** Subtitles for AI lines, drawn by the native overlay helper (commands: src/helper/Subtitles.cs). Setting ui.subtitles. */
public final class ModSubtitles {
  private static boolean warned;

  private ModSubtitles() {}

  public static boolean on() {
    return ModSettings.getBool("ui.subtitles", true);
  }

  static void line(int ch, String text, int ms) {
    if (on()) show(who(ch), text, ms);
  }

  /** The line on screen stays until another moment than first announced. Nothing happens when something else is shown. */
  static void until(int ch, String text, long at) {
    if (!on() || text == null) return;
    String l = "SUBTITLE " + line(who(ch), text);
    synchronized (LOCK) {
      if (!l.equals(last) || Math.abs(at - lastUntil) < 100) return;
    }
    show(who(ch), text, (int) Math.max(1, at - System.currentTimeMillis()));
  }

  /** Tonight's title, in the upper half of the picture for three seconds. */
  static void title(String text) {
    OverlayBridge b = ModUi.bridge;
    if (b != null) b.send("TITLE 0" + line('T', text).substring(2));
  }

  /** The Home key in the game. */
  static void toggle() {
    boolean show = !on();
    ModSettings.setBool("ui.subtitles", show);
    if (!show) clear();
    ModLog.info("subtitles", show ? "on" : "off");
    OverlayBridge b = ModUi.bridge;
    if (b != null) b.send("NOTICE 2000 " + (show ? "Subtitles on" : "Subtitles off"));
  }

  /** The closing words, in the middle of the picture. */
  static void epilogue(String text, int ms) {
    send("EPILOGUE " + line('E', text).substring(2), ms);
  }

  private static char who(int ch) {
    return ch == ModGame.GRACE ? 'G' : ch == ModGame.TRIP ? 'T' : 'P';
  }

  /** Status text; shown even when subtitles are off. */
  static void notice(String text, int ms) {
    show('N', text, ms);
  }

  private static String question = "";

  /** "statement|1 option|2 option": a card that stays until it is answered (typed like any line). Empty = take it away. Shown even
   *  when subtitles are off. */
  static void ask(String text) {
    synchronized (LOCK) {
      if (text.length() == 0 && question.length() == 0) return;
      question = text;
    }
    OverlayBridge b = ModUi.bridge;
    if (b != null) b.send(text.length() == 0 ? "ASK" : "ASK" + line('A', text).substring(2));
  }

  static final String[] SIZES = { "small", "normal", "large", "huge" };
  private static final int[] PERCENT = { 82, 100, 125, 155 };

  /** Index in SIZES. */
  static int size() {
    String s = ModSettings.get("ui.subtitles.size", "normal").trim().toLowerCase();
    for (int i = 0; i < SIZES.length; i++) if (SIZES[i].equals(s)) return i;
    return 1;
  }

  static boolean names() {
    return ModSettings.getBool("ui.subtitles.names", true);
  }

  static boolean band() {
    return ModSettings.getBool("ui.subtitles.band", true);
  }

  /** Tells the overlay helper how the lines look (ui.subtitles.*); a line on the picture changes at once. */
  static void style() {
    OverlayBridge b = ModUi.bridge;
    if (b != null) b.send("SUBSTYLE " + PERCENT[size()] + (names() ? " 1" : " 0") + (band() ? " 1" : " 0"));
  }

  /**
   * Remastered: music and sounds; the voices come from the AI helper and have their own volume. In Enhanced and Classic Grace and Trip of 2005 are part of
   * the game's sound: it has a number of its own there, so that a quiet Remastered evening does not make them silent in the next one.
   */
  static String volumeKey() {
    return ModScene.tonight() ? "audio.game" : "audio.game.2005";
  }

  static int gameSounds() {
    return ModAi.clamp(ModSettings.getInt(volumeKey(), 100), 0, 100);
  }

  /** The volume of the game itself, see volumeKey(). */
  static void gameVolume() {
    OverlayBridge b = ModUi.bridge;
    if (b != null) b.send("GAMEVOLUME " + gameSounds());
  }

  static void clear() {
    synchronized (LOCK) {
      last = null;
    }
    OverlayBridge b = ModUi.bridge;
    if (b != null) b.send("SUBCLEAR");
  }

  /** The overlay helper runs. */
  static boolean ready() {
    OverlayBridge b = ModUi.bridge;
    return b != null && b.isAlive();
  }

  private static String last;
  private static long lastUntil;

  /** The overlay helper was started again: what should still be on screen is sent once more. */
  static void again() {
    OverlayBridge b = ModUi.bridge;
    String l, q;
    long left;
    synchronized (ModSubtitles.LOCK) {
      l = last;
      q = question;
      left = lastUntil - System.currentTimeMillis();
    }
    warned = false;
    if (b != null && l != null && left > 300) b.send(withTime(l, left));
    if (b != null && q.length() > 0) b.send("ASK" + line('A', q).substring(2));
  }

  private static final Object LOCK = new Object();

  /** " <who> <text>" with everything outside ASCII escaped. */
  private static String line(char who, String text) {
    StringBuffer sb = new StringBuffer(" ").append(who).append(' ');
    for (int i = 0; i < text.length(); i++) {
      char c = text.charAt(i);
      if (c == '\\' || c > 126 || c < 32) {
        String h = Integer.toHexString(c);
        sb.append('\\').append('u');
        for (int k = h.length(); k < 4; k++) sb.append('0');
        sb.append(h);
      } else {
        sb.append(c);
      }
    }
    return sb.toString();
  }

  private static void show(char who, String text, int ms) {
    if (text != null) send("SUBTITLE " + line(who, text), ms);
  }

  /** "COMMAND  text" and its time as the command's first argument. */
  private static String withTime(String command, long ms) {
    int sp = command.indexOf(' ');
    return command.substring(0, sp + 1) + ms + command.substring(sp + 1);
  }

  private static void send(String command, int ms) {
    OverlayBridge b = ModUi.bridge;
    if (b == null && !warned) {
      warned = true;
      ModLog.warn("subtitles", "No overlay helper: no subtitles");
    }
    synchronized (LOCK) {
      last = command;
      lastUntil = System.currentTimeMillis() + ms;
    }
    if (b != null && !b.send(withTime(command, ms)) && !warned) {
      warned = true;
      ModLog.warn("subtitles", "The overlay helper is not running: no subtitles");
    }
  }
}
