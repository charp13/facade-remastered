package facade;

/**
 * Plain-English titles and one-line descriptions for Facade's beats (story scenes), keyed by beat name
 * (e.g. "Facade_NTPA_T1", with or without the "eBeatID_" prefix). Descriptions summarise what the beat is about;
 * the exact lines vary with affinity, tension and what the player says.
 *
 * Name suffixes: T1/T2 = tension tier, P1/P2 = crisis parts, GPA / TPA = the player has been siding with Grace / Trip,
 * N = neutral, NGPA / NTPA = neutral-or-Grace / neutral-or-Trip variant.
 */
final class ModBeatText {
  private ModBeatText() {}

  // prefix, short title, description. Longest prefixes first where one prefix contains another.
  private static final String[][] BEATS = {
    { "PBehindDoor", "Outside the door",
      "You arrive in the hallway while Trip and Grace argue behind the closed door. Knock (click the door) or wait and Trip opens up." },
    { "TGreetsP", "Trip greets you",
      "Trip opens the door and welcomes you in, a little too cheerfully." },
    { "TFetchesG", "Trip fetches Grace",
      "Trip goes off to get Grace, who is still in the kitchen." },
    { "GGreetsP", "Grace greets you",
      "Grace comes out to say hello; she may go for a kiss on the cheek." },
    { "ExplDatAnniv", "The anniversary",
      "Trip announces tonight is a celebration: almost exactly ten years since you introduced them in college." },
    { "PhoneCall", "The phone call",
      "The phone rings (family calling); one of them takes the call while you're left with the other." },
    { "TxnT1ToT2", "Things get tense",
      "Transition: the polite small talk cracks and the evening moves to tension level 2." },
    { "TxnT2ToT3", "Boiling over",
      "Transition: the arguing escalates to tension level 3 and the crisis is close." },
    { "ArtistAdv", "Grace's art vs advertising",
      "Grace's redecorating and the art she put aside for advertising work; Trip is dismissive." },
    { "Facade", "Drinks and appearances",
      "Trip insists on fixing drinks and they bicker about what to serve, keeping up the perfect-couple facade." },
    { "RockyMarriage", "The Italy picture",
      "Their Italy holiday photo: Trip's guessing game and Grace's barbs show the marriage is rocky." },
    { "OneOnOneGAffChr", "Alone with Grace (your ally)",
      "Trip leaves the room; Grace, whom you've been siding with, confides in you alone." },
    { "OneOnOneTAffChr", "Alone with Trip (your ally)",
      "Grace leaves the room; Trip, whom you've been siding with, confides in you alone." },
    { "OneOnOneGNonAffChr", "Alone with Grace",
      "Trip leaves the room; Grace, whom you haven't sided with, talks to you alone." },
    { "OneOnOneTNonAffChr", "Alone with Trip",
      "Grace leaves the room; Trip, whom you haven't sided with, talks to you alone." },
    { "NonAffChrGReturns", "Grace comes back",
      "Grace returns to the room after the one-on-one." },
    { "NonAffChrTReturns", "Trip comes back",
      "Trip returns to the room after the one-on-one." },
    { "RomPrp", "Romantic gesture",
      "Trip makes a romantic gesture towards Grace in front of you; it doesn't go down well." },
    { "CrisisToTherapyGameGlue", "After the blow-up",
      "The fight burns out and they turn to you; bridge into the 'therapy' part." },
    { "C2TGGlue", "After the blow-up",
      "The fight burns out and they turn to you; bridge into the 'therapy' part." },
    { "CrisisP1", "The crisis",
      "The full-blown fight: accusations fly and they demand you take a side." },
    { "PartI_Crisis", "The crisis",
      "The full-blown fight: accusations fly and they demand you take a side." },
    { "TherapyGame", "Therapy game",
      "They ask what you think is wrong; what you say pushes Grace, Trip or the marriage towards a revelation." },
    { "RevelationBuildup", "Building to the truth",
      "They edge towards admitting what's really wrong." },
    { "RevBuildup", "Building to the truth",
      "They edge towards admitting what's really wrong." },
    { "Revelations", "Revelations",
      "Grace and Trip confess their secrets (how much depends on the therapy game)." },
    { "EndingNoRevelations", "Ending: nothing resolved",
      "No revelations came out; the evening ends without them facing the truth." },
    { "EndingNoRevs", "Ending: nothing resolved",
      "No revelations came out; the evening ends without them facing the truth." },
    { "EndingSelfRevelationOnly", "Ending: personal truths only",
      "They each admitted something about themselves, but not about the marriage." },
    { "EndingSelfsOnly", "Ending: personal truths only",
      "They each admitted something about themselves, but not about the marriage." },
    { "EndingRelationshipRevelationOnly", "Ending: the marriage only",
      "The truth about the marriage came out, but not their personal secrets." },
    { "EndingRelatsOnly", "Ending: the marriage only",
      "The truth about the marriage came out, but not their personal secrets." },
    { "EndingSelfAndRelationshipNotGTR", "Ending: partial truth",
      "Personal and relationship truths came out, but not everything." },
    { "EndingSRNotGTR", "Ending: partial truth",
      "Personal and relationship truths came out, but not everything." },
    { "EndingGTR", "Ending: everything revealed",
      "The best ending: Grace, Trip and the marriage all get their revelation." },
  };

  static String strip(String name) {
    if (name == null) return "";
    String n = name.trim();
    if (n.startsWith("eBeatID_")) n = n.substring(8);
    return n;
  }

  private static String[] find(String name) {
    String n = strip(name);
    String[] best = null;
    for (int i = 0; i < BEATS.length; i++) {
      if (n.toLowerCase().startsWith(BEATS[i][0].toLowerCase()) && (best == null || BEATS[i][0].length() > best[0].length())) best = BEATS[i];
    }
    return best;
  }

  /** Short title ("Trip greets you"), or the raw name if unknown. */
  static String title(String name) {
    String[] b = find(name);
    return b != null ? b[1] : strip(name);
  }

  /** One-line description plus the variant (affinity / tier), or "" if unknown. */
  static String describe(String name) {
    String[] b = find(name);
    if (b == null) return "";
    String v = variant(name);
    return v.length() > 0 ? b[2] + " (" + v + ")" : b[2];
  }

  /** "Grace-leaning variant, tension tier 1" etc. */
  static String variant(String name) {
    String n = strip(name);
    StringBuffer sb = new StringBuffer();
    String[] parts = split(n);
    for (int i = 1; i < parts.length; i++) {
      String p = parts[i];
      String t = null;
      if (p.equals("GPA")) t = "you've sided with Grace";
      else if (p.equals("TPA")) t = "you've sided with Trip";
      else if (p.equals("N")) t = "neutral";
      else if (p.equals("NGPA")) t = "neutral or Grace-leaning";
      else if (p.equals("NTPA")) t = "neutral or Trip-leaning";
      else if (p.equals("T1")) t = "tension tier 1";
      else if (p.equals("T2")) t = "tension tier 2";
      else if (p.equals("T2ToT3")) t = "moving to tier 3";
      if (t == null) continue;
      if (sb.length() > 0) sb.append(", ");
      sb.append(t);
    }
    return sb.toString();
  }

  private static String[] split(String s) {
    java.util.ArrayList out = new java.util.ArrayList();
    int start = 0;
    for (int i = 0; i <= s.length(); i++) {
      if (i == s.length() || s.charAt(i) == '_') {
        out.add(s.substring(start, i));
        start = i + 1;
      }
    }
    return (String[]) out.toArray(new String[out.size()]);
  }
}
