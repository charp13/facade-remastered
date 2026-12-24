using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace FacadeLauncher {
  /// <summary>One way out of a trouble: changes the settings, or runs a repair (Fix = check id).</summary>
  public sealed class Offer { public string Label, Done = "", Fix; public Action<LauncherSettings> Set; }

  /// <summary>
  /// A chosen part that cannot work tonight. Nothing is replaced by itself: the page after PLAY shows these, with buttons for
  /// what could be done instead (unless the player has switched to "let the next best one take over").
  /// </summary>
  public sealed class Trouble {
    public string Part;                    // writer, drama, voices, fit
    public List<string> Who = new List<string>();          // voices: whose
    public string Title = "", Why = "", Done;              // Done = what was chosen instead
    public string FixId, FixLabel;
    public List<Offer> Offers = new List<Offer>();

    static string Cap(string s) { return s.Length == 0 ? s : char.ToUpperInvariant(s[0]) + s.Substring(1); }
    static string Dot(string s) { s = Cap(s.Trim()); return s.Length == 0 || ".!?".IndexOf(s[s.Length - 1]) >= 0 ? s : s + "."; }

    /// <summary>dead: services that have just refused ("claude", "deepseek", "elevenlabs"); they are not offered.</summary>
    public static Trouble Writer(string why, LauncherSettings s, Report r, Paths p, ICollection<string> dead) {
      var t = new Trouble { Part = "writer", Title = s.ModelOpen && s.WriterId.StartsWith("local:") && !r.Models.Any(delegate(ModelInfo m) { return ModelInfo.Same(m.Name, s.Model); }) ? "Nobody writes yet" : Names.Writer(s.WriterId) + " can't write tonight", Why = Dot(why) };
      foreach (string id in Writers(s, r, p, dead, why)) {
        string x = id;
        t.Offers.Add(new Offer { Label = "Let " + Names.Writer(x) + " write", Done = Names.Writer(x) + " writes tonight.", Set = delegate(LauncherSettings n) { n.Write(x); } });
      }
      return t;
    }

    /// <summary>Who else could write, best first, each only when it can start and fits on the graphics card.</summary>
    public static List<string> Writers(LauncherSettings s, Report r, Paths p, ICollection<string> dead, string why) {
      var l = new List<string>(); bool online = s.Mode != Modes.Enhanced;
      if (online && r.Claude != null && r.Claude.Usable) {
        if (!dead.Contains("claude")) l.Add("claude:" + s.ClaudeModel);
        else if (why.IndexOf("Opus limit", StringComparison.OrdinalIgnoreCase) >= 0 || why.IndexOf("cannot use", StringComparison.Ordinal) >= 0) l.Add("claude:claude-sonnet-5-6");
      }
      if (online && r.DeepSeekKey && !dead.Contains("deepseek")) l.Add("deepseek:" + s.DeepSeekModel);
      if (r.OllamaInstalled) {
        // when ElevenLabs is out too, there has to be room for the voices of this PC
        LauncherSettings c = s.Clone(); if (dead.Contains("elevenlabs")) foreach (string w in Speaker.Both) if (c.Of(w).Model == "elevenlabs") c.Speak(w, new Speaker("breeze", LauncherSettings.GraceHere), null);
        ModelInfo m = r.Models.Where(delegate(ModelInfo x) { return Try(c, r, p, delegate(LauncherSettings n) { n.Write("local:" + x.Name); }); })
          .OrderBy(delegate(ModelInfo x) { return ModelInfo.Same(x.Name, s.Model) ? -1 : Verdicts.Rank(p, x.Name); }).ThenByDescending(delegate(ModelInfo x) { return x.Size; }).FirstOrDefault();
        if (m != null) l.Add("local:" + m.Name);
      }
      l.Remove(s.WriterId); l.RemoveAll(delegate(string x) { return x.StartsWith("local:") && s.WriterId.StartsWith("local:") && ModelInfo.Same(x.Substring(6), s.Model); });
      return l;
    }

    /// <summary>For an offer it has to fit by the numbers there are, also when one of them is only a guess: a guess never forbids a choice, but it does not recommend one either.</summary>
    static bool Try(LauncherSettings s, Report r, Paths p, Action<LauncherSettings> change) { LauncherSettings n = s.Clone(); change(n); return Fit.Of(n, r, p).Ok; }

    public static Trouble Drama_(string why, LauncherSettings s, Report r, Paths p, ICollection<string> dead) {
      string w = Names.Writer(s.WriterId), brain = s.WriterId.Substring(0, s.WriterId.IndexOf(':'));
      var t = new Trouble { Part = "drama", Title = Names.Writer(s.DramaId.Length > 0 ? s.DramaId : s.Drama) + " can't run the drama tonight", Why = Dot(why) };
      if (!dead.Contains(brain)) t.Offers.Add(new Offer { Label = "Let " + w + " do both", Done = w + " writes and runs the drama.", Set = delegate(LauncherSettings n) { n.Drama = "same"; } });
      string ds = "deepseek:" + s.DeepSeekModel;
      if (r.DeepSeekKey && !dead.Contains("deepseek") && brain != "deepseek") t.Offers.Add(new Offer { Label = "Let " + Names.Writer(ds) + " run it", Done = Names.Writer(ds) + " runs the drama tonight.", Set = delegate(LauncherSettings n) { n.Drama = ds; } });
      t.Offers.Add(new Offer { Label = "Use the story card", Done = "Tonight's story card leads, without AI.", Set = delegate(LauncherSettings n) { n.Drama = "cards"; } });
      return t;
    }

    /// <summary>who: whose voice does not work; both when the reason is the same.</summary>
    public static Trouble Voices(List<string> who, string why, LauncherSettings s, Report r, Paths p, VoiceEngine v, ICollection<string> dead) {
      string model = s.Of(who[0]).Model, names = Names.Voices(p, s, who);
      var t = new Trouble { Part = "voices", Who = who, Title = Cap(names) + " can't speak tonight", Why = Dot(why) };
      string whom = who.Count == 1 ? " for " + Speaker.Person(who[0]) : "";
      foreach (string m in new[] { "breeze", "qwen3", "kokoro" }) {
        Action<LauncherSettings> set = Here(who, m, v);
        if (set == null || who.All(delegate(string w) { return s.Of(w).Model == m; }) || !Try(s, r, p, set)) continue;
        LauncherSettings n = s.Clone(); set(n);
        t.Offers.Add(new Offer { Label = "Let " + Names.Voices(p, n, who) + " speak" + whom, Done = Names.Voices(p, n, who) + (who.Count == 1 ? " speaks for " + Speaker.Person(who[0]) : " speak tonight") + (m == "breeze" ? "." : ", with " + Speaker.ModelName(m) + "."), Set = set });
        break;
      }
      if (model != "elevenlabs" && s.Mode != Modes.Classic && r.ElevenKey && !dead.Contains("elevenlabs") && (r.Eleven == null || r.Eleven.Why.Length == 0)) {
        Action<LauncherSettings> set = delegate(LauncherSettings n) { foreach (string w in who) n.Speak(w, new Speaker("elevenlabs", w == "grace" ? n.ElevenGrace : n.ElevenTrip), w == "grace" ? n.ElevenGraceName : n.ElevenTripName); };
        LauncherSettings c = s.Clone(); set(c);
        t.Offers.Add(new Offer { Label = "Let " + Names.Voices(p, c, who) + " speak" + whom, Done = Names.Voices(p, c, who) + (who.Count == 1 ? " speaks" : " speak") + ", from ElevenLabs.", Set = set });
      }
      if (!v.Installed && model != "windows" && who.All(delegate(string w) { return WindowsVoices.Names().Contains(w == "grace" ? s.WinGrace : s.WinTrip); }))
        t.Offers.Add(new Offer { Label = who.Count == 1 ? "Use the Windows voice" : "Use the Windows voices", Done = "The Windows voices speak tonight.",
          Set = delegate(LauncherSettings n) { foreach (string w in who) n.Speak(w, new Speaker("windows", w == "grace" ? n.WinGrace : n.WinTrip), null); } });
      t.Offers.Add(new Offer { Label = "Subtitles only" + whom, Done = Names.People(who) + (who.Count == 1 ? " is" : " are") + " silent tonight, with subtitles.",
        Set = delegate(LauncherSettings n) { foreach (string w in who) n.Speak(w, new Speaker("none", ""), null); n.Subtitles = true; } });
      return t;
    }

    /// <summary>The last voices of this PC with another voice model; null when that is not installed.</summary>
    static Action<LauncherSettings> Here(List<string> who, string model, VoiceEngine v) {
      if (!v.Has(model)) return null;
      return delegate(LauncherSettings n) {
        foreach (string w in who) {
          string x = w == "grace" ? n.VoiceGrace : n.VoiceTrip;
          if (!v.Can(model, x)) x = w == "grace" ? LauncherSettings.GraceHere : LauncherSettings.TripHere;
          n.Speak(w, new Speaker(model, x), null);
        }
      };
    }

    public static Trouble TooMuch(Fit f, LauncherSettings s, Report r, Paths p, VoiceEngine v) {
      var t = new Trouble { Part = "fit", Title = "Too much for the graphics card", Why = f.Text(r) };
      Action<string, string, Action<LauncherSettings>> offer = delegate(string label, string done, Action<LauncherSettings> set) { if (Try(s, r, p, set)) t.Offers.Add(new Offer { Label = label, Done = done, Set = set }); };
      var none = new string[0];
      if (s.DramaId.StartsWith("local:")) offer("Let " + Names.Writer(s.WriterId) + " do both", Names.Writer(s.WriterId) + " writes and runs the drama.", delegate(LauncherSettings n) { n.Drama = "same"; });
      List<string> heavy = Speaker.Both.Where(delegate(string w) { return VoiceEngine.NeedMB(s.Of(w).Model, p) > 0; }).ToList();
      if (heavy.Count > 0) foreach (string m in new[] { "qwen3", "kokoro" }) {
        Action<LauncherSettings> set = Here(heavy, m, v);
        if (set == null || heavy.All(delegate(string w) { return s.Of(w).Model == m; }) || !Try(s, r, p, set)) continue;
        LauncherSettings c = s.Clone(); set(c); string who = Names.Voices(p, c, heavy), how = m == "qwen3" ? "Qwen3" : "Kokoro";
        offer(how + " voices for " + Names.People(heavy), who + (heavy.Count == 1 ? " speaks" : " speak") + " with the smaller " + how + " model.", set);
        break;
      }
      foreach (string id in Writers(s, r, p, none, "")) { string x = id; offer("Let " + Names.Writer(x) + " write", Names.Writer(x) + " writes tonight.", delegate(LauncherSettings n) { n.Write(x); }); }
      return t;
    }

    /// <summary>Everything the checks know to be wrong with the chosen parts.</summary>
    public static List<Trouble> From(Report r, LauncherSettings s, Paths p, VoiceEngine v) {
      var l = new List<Trouble>(); var none = new string[0];
      foreach (CheckItem i in r.Items) {
        if (i.State != CheckState.Fail || i.Parts == null || (i.Blocks & s.Mode) == 0) continue;
        string why = i.Short ?? i.Title;
        List<string> who = i.Parts.Where(delegate(string x) { return x == "grace" || x == "trip"; }).ToList();
        if (i.Parts.Contains("writer") && !l.Any(delegate(Trouble t) { return t.Part == "writer"; })) l.Add(Fixed(Writer(why, s, r, p, none), i));
        if (i.Parts.Contains("drama") && !l.Any(delegate(Trouble t) { return t.Part == "drama"; })) l.Add(Fixed(Drama_(why, s, r, p, none), i));
        if (who.Count > 0) l.Add(Fixed(Voices(who, why, s, r, p, v, none), i));
        if (i.Parts.Contains("fit")) l.Add(TooMuch(Fit.Of(s, r, p), s, r, p, v));
      }
      return l;
    }
    static Trouble Fixed(Trouble t, CheckItem i) { if (i.FixLabel != null && i.FixLabel != "Pick another") { t.FixId = i.Id; t.FixLabel = i.FixLabel; } return t; }
  }
}
