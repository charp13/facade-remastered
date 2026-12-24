using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace FacadeLauncher {
  /// <summary>Who speaks a part: "breeze:marlowe", "elevenlabs:FGY2...", "windows:Microsoft Zira Desktop", "none:" (notes/choices.md).</summary>
  public sealed class Speaker {
    public readonly string Model, Voice;
    /// <summary>In the order of the menu.</summary>
    public static readonly string[] Models = { "breeze", "elevenlabs", "qwen3", "qwen3-cpu", "kokoro", "windows", "none" };
    public static readonly string[] Both = { "grace", "trip" };

    public Speaker(string model, string voice) { Model = model; Voice = voice; }
    /// <summary>null when it is not one of the known voice models.</summary>
    public static Speaker Parse(string s) {
      s = (s ?? "").Trim(); int c = s.IndexOf(':'); string m = (c < 0 ? s : s.Substring(0, c)).Trim().ToLowerInvariant(), v = c < 0 ? "" : s.Substring(c + 1).Trim();
      if (Array.IndexOf(Models, m) < 0 || m != "none" && v.Length == 0) return null;
      return new Speaker(m, m == "none" ? "" : v);
    }
    public override string ToString() { return Model + ":" + Voice; }
    /// <summary>One of the realistic voices that the voice worker makes on this PC.</summary>
    public bool Neural { get { return IsNeural(Model); } }
    public static bool IsNeural(string model) { return model == "breeze" || model == "qwen3" || model == "qwen3-cpu" || model == "kokoro"; }

    public static string ModelName(string model) {
      return model == "breeze" ? "the acting voices" : model == "elevenlabs" ? "ElevenLabs" : model == "qwen3" ? "the Qwen3 voices" : model == "qwen3-cpu" ? "Qwen3 on the processor" : model == "kokoro" ? "Kokoro" : model == "windows" ? "the Windows voices" : "nobody";
    }
    public static string Person(string who) { return who == "grace" ? "Grace" : "Trip"; }
  }

  /// <summary>Names for people instead of ids.</summary>
  public static class Names {
    /// <summary>"claude:claude-opus-5-6" -> "Claude Opus 5.6", "local:gemma4:12b" -> "Gemma 4 12B".</summary>
    public static string Writer(string id) {
      for (int i = 0; i < WriterPicker.Known.GetLength(0); i++) if (WriterPicker.Known[i, 0] == id) return WriterPicker.Known[i, 1];
      int c = id.IndexOf(':'); string brain = id.Substring(0, c), model = id.Substring(c + 1);
      return brain == "local" ? ModelInfo.Short(model) : (brain == "claude" ? "Claude " : "DeepSeek ") + model.Replace(brain + "-", "");
    }

    public static string Voice(Paths p, LauncherSettings s, string who) { return Voice(p, s, who, s.Of(who)); }
    public static string Voice(Paths p, LauncherSettings s, string who, Speaker x) {
      if (x.Model == "none") return "nobody";
      if (x.Model == "windows") return WindowsVoices.Short(x.Voice);
      if (x.Model != "elevenlabs") return char.ToUpperInvariant(x.Voice[0]) + x.Voice.Substring(1);
      ElevenVoice v = Eleven.Known(p, x.Voice);
      if (v != null) return v.Name;
      string id = who == "grace" ? s.ElevenGrace : s.ElevenTrip, name = who == "grace" ? s.ElevenGraceName : s.ElevenTripName;
      return id == x.Voice && name.Length > 0 ? name : "an ElevenLabs voice";
    }
    /// <summary>"Marlowe and Teddy", or one of them.</summary>
    public static string Voices(Paths p, LauncherSettings s, IEnumerable<string> who) { return string.Join(" and ", who.Select(delegate(string w) { return Voice(p, s, w); }).ToArray()); }
    public static string People(IEnumerable<string> who) { return string.Join(" and ", who.Select(Speaker.Person).ToArray()); }
  }

  /// <summary>
  /// Graphics memory a local model needs, as the AI helper works it out itself (facadellm/brain.py: least_mb, with 1 GB to spare).
  /// Asked once per model and remembered; without the helper there is only a rough guess from the size of the file.
  /// </summary>
  public static class ModelNeeds {
    public static string CacheFile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"FacadeRemastered\model_needs.json");   // tests change it
    static readonly object gate = new object();
    static Dictionary<string, int> known;
    static readonly HashSet<string> tried = new HashSet<string>();
    static bool asking;

    static string Key(ModelInfo m) { return m.Name.ToLowerInvariant() + "|" + m.Size; }

    static void Load() {
      if (known != null) return;
      known = new Dictionary<string, int>();
      try { foreach (var kv in Json.Obj(Json.Parse(File.ReadAllText(CacheFile)))) known[kv.Key] = Convert.ToInt32(kv.Value); } catch (Exception) { }
    }

    /// <summary>MB, or 0 when it is not known (yet).</summary>
    public static int Known(ModelInfo m) { lock (gate) { Load(); int n; return known.TryGetValue(Key(m), out n) ? n : 0; } }
    /// <summary>MB; a guess when it is not known.</summary>
    public static int Of(ModelInfo m) { int n = Known(m); return n > 0 ? n : ModelInfo.Same(m.Name, LauncherSettings.DefaultModel) ? LauncherSettings.DefaultModelMB : m.MiB + 900; }

    /// <summary>Asks the helper about models that are new. Worker thread; true = there is something new.</summary>
    public static bool Update(Paths p, IEnumerable<ModelInfo> models) {
      List<ModelInfo> ask;
      lock (gate) {
        if (asking) return false;
        ask = models.Where(delegate(ModelInfo m) { return Known(m) == 0 && !tried.Contains(Key(m)); }).ToList();
        if (ask.Count == 0 || !File.Exists(p.VenvPython)) return false;
        asking = true;
      }
      bool any = false;
      try {
        string code = "import sys,json;sys.path.insert(0,sys.argv[1]);from facadellm import brain,config;c=config.scene(config.normalize(config.deep_merge(config.DEFAULTS,{}))[0]);o={}\n"
          + "for m in sys.argv[2:]:\n try:o[m]=brain.least_mb(brain.resolve_model(m),c)\n except Exception:pass\nprint(json.dumps(o))";
        var a = new StringBuilder("-c \"" + code.Replace("\"", "\\\"") + "\" \"" + p.Llm + "\"");
        foreach (ModelInfo m in ask) if (Regex.IsMatch(m.Name, "^[\\w./:-]+$")) a.Append(" \"" + m.Name + "\"");
        int exit; string o = Tool.Capture(p.VenvPython, a.ToString(), 30000, out exit);
        var all = exit == 0 ? Json.Obj(Json.Parse(o)) : null;
        lock (gate) {
          foreach (ModelInfo m in ask) {
            object v; tried.Add(Key(m));
            if (all != null && all.TryGetValue(m.Name, out v)) { known[Key(m)] = Convert.ToInt32(v); any = true; }
          }
          if (any) try { Directory.CreateDirectory(Path.GetDirectoryName(CacheFile)); File.WriteAllText(CacheFile, Json.Write(known)); } catch (Exception) { }
        }
      } catch (Exception e) { Program.Log("model needs: " + e.GetType().Name + " " + e.Message); lock (gate) foreach (ModelInfo m in ask) tried.Add(Key(m)); }
      finally { lock (gate) asking = false; }
      return any;
    }
  }

  /// <summary>The player's own models. Nobody has to have a certain one: the launcher works with what is there.</summary>
  public static class OwnModels {
    /// <summary>
    /// The best one that fits on the graphics card, beside tonight's voices if there is one, else alone: first those that were tested with this mod, in the order of
    /// local_models.json, then the others, the largest first. Without a card that could be asked the smallest first. null = there is none that fits.
    /// </summary>
    public static string Best(LauncherSettings s, Report r, Paths p) {
      foreach (bool beside in new[] { true, false }) {
        bool together = beside;
        ModelInfo m = r.Models.Where(delegate(ModelInfo x) {
          if (!together) return r.Gpu == null || ModelNeeds.Of(x) <= r.Gpu.TotalMB - Fit.Desktop;
          LauncherSettings n = s.Clone(); n.Write("local:" + x.Name); return Fit.Of(n, r, p).Ok;
        }).OrderBy(delegate(ModelInfo x) { return Verdicts.Rank(p, x.Name); }).ThenBy(delegate(ModelInfo x) { return r.Gpu == null ? x.Size : -x.Size; }).FirstOrDefault();
        if (m != null) return m.Name;
      }
      return null;
    }

    /// <summary>The model this mod was tested with most can be offered: it is not there, Ollama is, and the card is large enough.</summary>
    public static bool CanGet(Report r) {
      return r != null && r.OllamaInstalled && Checker.TooBig(LauncherSettings.DefaultModel, r).Length == 0 && !r.Models.Any(delegate(ModelInfo m) { return ModelInfo.Same(m.Name, LauncherSettings.DefaultModel); });
    }
    public static string GetLabel { get { return "Get " + ModelInfo.Short(LauncherSettings.DefaultModel) + " (" + LauncherSettings.DefaultModelSize + ")"; } }

    /// <summary>Why nothing is suggested, in a full sentence.</summary>
    public static string NoneText(Report r) {
      return r.Models.Count == 0 ? "There are no models in Ollama yet." : r.Models.Count == 1 ? "Your model " + ModelInfo.Short(r.Models[0].Name) + " is too big for the " + r.Gpu.Name + "." : "None of your " + r.Models.Count + " models fits on the " + r.Gpu.Name + ".";
    }
  }

  /// <summary>Does everything that runs on the graphics card tonight fit on it together?</summary>
  public sealed class Fit {
    public int Need, Room;            // MB
    public bool Sure;                 // false = one of the numbers is only a guess
    public bool Partly;               // the drama manager's own model runs partly on the processor; nobody waits for it
    public List<string> What = new List<string>();     // "Gemma 4 12B 7.6 GB"
    public bool Ok { get { return Room <= 0 || Need <= Room; } }

    /// <summary>What Windows and the picture of the game keep for themselves.</summary>
    public const int Desktop = 600;

    public static Fit Of(LauncherSettings s, Report r, Paths p) {
      var f = new Fit { Sure = true, Room = r.Gpu == null ? 0 : r.Gpu.TotalMB - Desktop };
      int all = 0, least = 0; List<string> models = s.LocalModels();
      foreach (string name in models) {
        ModelInfo m = r.Models.FirstOrDefault(delegate(ModelInfo x) { return ModelInfo.Same(x.Name, name); });
        if (m == null) continue;
        int n = ModelNeeds.Of(m); if (ModelNeeds.Known(m) == 0) f.Sure = false;
        // brain.fit_partly: a third of the drama manager's model on the card is enough, the rest runs on the processor
        if (s.DramaId.StartsWith("local:") && name == models[models.Count - 1]) { all = n; least = Math.Min(n, 1900 + (n - 1000) / 3); } else f.Need += n; f.What.Add(ModelInfo.Short(m.Name) + " (" + Checker.GB(n) + ")");
      }
      foreach (string v in s.Speakers().Select(delegate(Speaker x) { return x.Model; }).Distinct()) {
        int n = VoiceEngine.NeedMB(v, p); if (n == 0) continue;
        f.Need += n; f.What.Add(Speaker.ModelName(v) + " (" + Checker.GB(n) + ")");
      }
      f.Partly = f.Room > 0 && f.Need + all > f.Room && f.Need + least <= f.Room;
      f.Need += f.Partly ? least : all;
      return f;
    }
    /// <summary>"Gemma 4 12B (7.6 GB) and the acting voices (4.2 GB) need more than the RTX 5070 has to give (11.4 GB)."</summary>
    public string Text(Report r) {
      string w = What.Count < 2 ? string.Join("", What.ToArray()) : string.Join(", ", What.Take(What.Count - 1).ToArray()) + " and " + What[What.Count - 1];
      return char.ToUpperInvariant(w[0]) + w.Substring(1) + (What.Count == 1 ? " needs" : " together need") + " more than the " + r.Gpu.Name + " has to give (" + Checker.GB(Room) + ").";
    }
    /// <summary>"The next best takes over": the voices on this PC that speak when the acting ones do not fit beside the model, or null. brain.voice_beside decides in the same order.</summary>
    public static string Instead(LauncherSettings s, Report r, Paths p) {
      VoiceEngine have = VoiceEngine.Find(p);
      foreach (string v in new[] { "qwen3", "kokoro" }) {
        if (!have.Has(v)) continue;
        LauncherSettings n = s.Clone(); foreach (string w in Speaker.Both) if (n.Of(w).Model == "breeze") n.Speak(w, new Speaker(v, n.Of(w).Voice), null);
        if (Of(n, r, p).Ok) return v;
      }
      return null;
    }
    /// <summary>With a guess in it the answer is "yes": the helper will know better.</summary>
    public static bool Fits(LauncherSettings s, Report r, Paths p) { Fit f = Of(s, r, p); return f.Ok || !f.Sure; }
  }
}
