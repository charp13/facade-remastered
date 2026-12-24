using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Speech.Synthesis;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace FacadeLauncher {
  public sealed class VoiceChoice { public string Id, Name, About = "", For = "", Kokoro = ""; }   // For: "grace" or "trip"

  /// <summary>
  /// The neural voice engine as seen from outside (notes/voice.md): util/mod/llm/voice with its own venv, voice_worker.py
  /// and models. The list of voices comes from the AI helper's own table (facadellm/tts_neural.py), a sample is spoken by
  /// a short-lived worker. Everything degrades to "not installed".
  /// </summary>
  public sealed class VoiceEngine {
    public bool Installed;
    public string Detail = "";
    public List<VoiceChoice> Voices = new List<VoiceChoice>();
    public Dictionary<string, string> Default = new Dictionary<string, string> { { "grace", "" }, { "trip", "" } };
    string dir;

    /// <summary>The voice models whose files are here: breeze, qwen3 (also on the processor), kokoro.</summary>
    public List<string> Models = new List<string>();
    public bool Has(string model) { return Installed && Models.Contains(model); }
    /// <summary>The voice exists and its model is here.</summary>
    public bool Can(string model, string voice) { return Has(model) && (Voices.Count == 0 || Voices.Any(delegate(VoiceChoice c) { return c.Id == voice; })); }

    public static VoiceEngine Find(Paths p) {
      var v = new VoiceEngine { dir = p.VoiceDir };
      bool worker = File.Exists(Path.Combine(v.dir, "voice_worker.py")), venv = File.Exists(v.Python), models = false;
      try {
        string m = Path.Combine(v.dir, "models");
        foreach (string f in Directory.Exists(m) ? Directory.GetFiles(m) : new string[0]) {
          string n = Path.GetFileName(f).ToLowerInvariant();
          foreach (string k in n.EndsWith(".gguf") ? n.StartsWith("breeze") ? new[] { "breeze" } : n.StartsWith("qwen-talker") ? new[] { "qwen3", "qwen3-cpu" } : new string[0] : n.StartsWith("kokoro") && n.EndsWith(".onnx") ? new[] { "kokoro" } : new string[0])
            if (!v.Models.Contains(k)) v.Models.Add(k);
        }
        models = v.Models.Count > 0;
      } catch (Exception) { }
      v.Installed = worker && venv && models;
      if (!v.Installed) {
        string part = worker || venv || models ? "The realistic voices are only partly installed. " : "The realistic voices are not installed yet. ";
        v.Detail = Kit.Here(p) ? "There are no voices on this PC yet." : part + (File.Exists(p.VoiceBuild) ? "Installing downloads several gigabytes." : "This version has no installer for them.");
      }
      v.ReadVoices(Path.Combine(p.Llm, @"facadellm\tts_neural.py"));
      if (v.Installed) v.Detail = v.Voices.Count > 0 ? "Installed with " + v.Voices.Count + " voices." : "Installed.";
      return v;
    }

    string Python { get { return Path.Combine(dir, @"venv\Scripts\python.exe"); } }

    void ReadVoices(string file) {
      try {
        string t = File.ReadAllText(file);
        foreach (Match m in Regex.Matches(t, "\"([\\w-]+)\"\\s*:\\s*\\{\\s*\"who\"\\s*:\\s*\"(\\w+)\"\\s*,\\s*\"about\"\\s*:\\s*\"([^\"]*)\"\\s*(?:,\\s*\"kokoro\"\\s*:\\s*\"([^\"]*)\")?")) {
          string id = m.Groups[1].Value;
          Voices.Add(new VoiceChoice { Id = id, Name = char.ToUpperInvariant(id[0]) + id.Substring(1), For = m.Groups[2].Value, About = m.Groups[3].Value, Kokoro = m.Groups[4].Value });
        }
        Match d = Regex.Match(t, "DEFAULT_VOICE\\s*=\\s*\\{([^}]*)\\}");
        foreach (Match m in Regex.Matches(d.Groups[1].Value, "\"(\\w+)\"\\s*:\\s*\"([\\w-]+)\"")) Default[m.Groups[1].Value] = m.Groups[2].Value;
      } catch (Exception) { }
    }

    /// <summary>MB of graphics memory of a voice model: VOICE_MB of the AI helper (facadellm/brain.py).</summary>
    public static int NeedMB(string model, Paths p) {
      if (model != "breeze" && model != "qwen3") return 0;
      if (needs == null) {
        string t = ""; try { t = File.ReadAllText(Path.Combine(p.Llm, @"facadellm\brain.py")); } catch (Exception) { }
        var d = new Dictionary<string, int> { { "breeze", 4250 }, { "qwen3", 1900 } };
        foreach (Match m in Regex.Matches(Regex.Match(t, "VOICE_MB\\s*=\\s*\\{([^}]*)\\}").Groups[1].Value, "\"([\\w-]+)\"\\s*:\\s*(\\d+)")) d[m.Groups[1].Value] = int.Parse(m.Groups[2].Value);
        needs = d;
      }
      return needs[model];
    }
    static Dictionary<string, int> needs;

    static string Tiers(string model) { return model == "qwen3" ? "gpu,gpu-small" : model == "qwen3-cpu" ? "cpu" : model; }

    static readonly Dictionary<string, KeyValuePair<int, byte[]>> heard = new Dictionary<string, KeyValuePair<int, byte[]>>();     // samples of this session come at once

    public const string SampleGrace = "Oh, hi! Come in, come in. We were just talking about you.";
    public const string SampleTrip = "Hey! There you are. Let me fix you a drink.";

    /// <summary>Starts a voice worker, lets it say one line and plays it; null on success. The first sound takes some seconds.</summary>
    public string Listen(string who, string voice, string engine, int volume, int pace, CancellationToken ct, Action begins) {
      if (!Installed) return Detail;
      VoiceChoice c = Voices.FirstOrDefault(delegate(VoiceChoice x) { return x.Id == voice; });
      if (c == null) return "This voice is not installed.";
      if (!Has(engine)) return char.ToUpperInvariant(Speaker.ModelName(engine)[0]) + Speaker.ModelName(engine).Substring(1) + " are not installed.";
      string id = engine + "|" + voice + "|" + pace; KeyValuePair<int, byte[]> old; bool got;
      lock (heard) got = heard.TryGetValue(id, out old);
      if (begins == null) begins = delegate { };
      if (got) { begins(); Sound.Play(old.Value, old.Key, volume, ct); return null; }
      var i = Tool.Hidden(Python, string.Format("-u \"{0}\" --parent {1} --tiers {2}", Path.Combine(dir, "voice_worker.py"), Process.GetCurrentProcess().Id, Tiers(engine)), dir);
      i.RedirectStandardError = false;
      i.EnvironmentVariables["PYTHONUTF8"] = "1"; i.EnvironmentVariables.Remove("PYTHONHOME"); i.EnvironmentVariables.Remove("PYTHONPATH");
      byte[] pcm; int rate = 24000;
      using (Process p = Process.Start(i))
      using (ct.Register(delegate { try { p.Kill(); } catch (Exception) { } }))
      using (var limit = new Timer(delegate { try { p.Kill(); } catch (Exception) { } }, null, 90000, -1)) {
        try {
          string text = who == "grace" ? SampleGrace : SampleTrip;
          string say = Json.Write(new Dictionary<string, object> { { "op", "say" }, { "id", 1 }, { "text", text }, { "clauses", new[] { text } }, { "voice", c.Id }, { "kokoro", c.Kokoro }, { "mood", "happy" }, { "strength", 1 }, { "speed", Math.Pow(2, pace / 14.0) } });
          p.StandardInput.WriteLine(say); p.StandardInput.Flush();
          Stream o = p.StandardOutput.BaseStream; var all = new MemoryStream();
          while (true) {
            string line = Line(o);
            if (line == null) { ct.ThrowIfCancellationRequested(); return "The voice engine stopped without speaking."; }
            object m = Json.Parse(line); string t = Json.Str(m, "t");
            if (t == "ready" && Json.Long(m, "sample_rate") > 0) rate = (int)Json.Long(m, "sample_rate");
            if (t == "failed" || t == "error" || t == "skip") return "This voice could not speak: " + Json.Str(m, "error");
            if (t == "audio") { var b = new byte[Json.Long(m, "n")]; int n = 0, k; while (n < b.Length && (k = o.Read(b, n, b.Length - n)) > 0) n += k; all.Write(b, 0, n); }
            if (t == "done") break;
          }
          pcm = all.ToArray();
        } finally { try { if (!p.HasExited) p.Kill(); } catch (Exception) { } }
      }
      if (pcm.Length < 1000) return "The voice engine said nothing.";
      lock (heard) heard[id] = new KeyValuePair<int, byte[]>(rate, pcm);
      begins(); Sound.Play(pcm, rate, volume, ct);
      return null;
    }

    static string Line(Stream s) {
      var b = new List<byte>(); int c;
      while ((c = s.ReadByte()) >= 0) { if (c == 10) return Encoding.UTF8.GetString(b.ToArray()); b.Add((byte)c); }
      return null;
    }
  }

  public static class Sound {
    /// <summary>Plays 16-bit mono samples; returns when they are over or cancelled.</summary>
    public static void Play(byte[] samples, int rate, int volume, CancellationToken ct) {
      var pcm = (byte[])samples.Clone();
      for (int k = 0; k + 1 < pcm.Length; k += 2) { int v = (short)(pcm[k] | pcm[k + 1] << 8) * volume / 100; pcm[k] = (byte)v; pcm[k + 1] = (byte)(v >> 8); }
      using (var ms = new MemoryStream()) {
        var w = new BinaryWriter(ms);
        w.Write(Encoding.ASCII.GetBytes("RIFF")); w.Write(36 + pcm.Length); w.Write(Encoding.ASCII.GetBytes("WAVEfmt ")); w.Write(16); w.Write((short)1); w.Write((short)1);
        w.Write(rate); w.Write(rate * 2); w.Write((short)2); w.Write((short)16); w.Write(Encoding.ASCII.GetBytes("data")); w.Write(pcm.Length); w.Write(pcm); w.Flush();
        ms.Position = 0;
        using (var sp = new System.Media.SoundPlayer(ms)) { sp.Play(); ct.WaitHandle.WaitOne(pcm.Length / 2 * 1000 / rate + 150); sp.Stop(); }
      }
    }
  }

  /// <summary>The voices built into Windows.</summary>
  public static class WindowsVoices {
    public static string Short(string name) { return name.Replace("Microsoft ", "").Replace(" Desktop", ""); }
    static List<string> cache;
    public static List<string> Names() {
      if (cache != null) return cache;
      var l = new List<string>();
      try { using (var s = new SpeechSynthesizer()) foreach (InstalledVoice v in s.GetInstalledVoices()) if (v.Enabled) l.Add(v.VoiceInfo.Name); } catch (Exception) { }
      cache = l; return l;
    }
    public static string Listen(string who, string voice, int volume, int rate, CancellationToken ct) {
      try {
        using (var s = new SpeechSynthesizer()) {
          s.SelectVoice(voice); s.Volume = volume; s.Rate = rate;
          Prompt p = s.SpeakAsync(who == "grace" ? VoiceEngine.SampleGrace : VoiceEngine.SampleTrip);
          while (!p.IsCompleted) { if (ct.WaitHandle.WaitOne(50)) { s.SpeakAsyncCancelAll(); break; } }
        }
        return null;
      } catch (Exception e) { return "Windows could not use this voice: " + e.Message; }
    }
  }
}
