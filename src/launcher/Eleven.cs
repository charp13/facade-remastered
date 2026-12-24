using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace FacadeLauncher {
  public sealed class ElevenVoice { public string Id, Name, About = "", For = ""; }     // For: "grace", "trip" or "" = either

  /// <summary>What ElevenLabs said about the stored key.</summary>
  public sealed class ElevenInfo {
    public bool Bad, Lost;                  // the key is not accepted; the stored one cannot be read any more
    public KeyTrouble Way;                  // what Trouble is about
    public string Trouble = "";             // could not be asked (offline, their problem): says nothing about the key
    public long Left = -1, Limit;           // credits; -1 = unknown (the key lacks user_read)
    public DateTime Reset;                  // when the credits come back, or MinValue
    public bool CanList; public List<ElevenVoice> Voices = new List<ElevenVoice>();   // needs voices_read

    /// <summary>What keeps ElevenLabs from speaking, without a full stop; "" = nothing known.</summary>
    public string Why { get { return Lost ? "the stored ElevenLabs key cannot be read any more" : Bad ? "ElevenLabs does not accept your key" : Left == 0 ? "your ElevenLabs credits are used up" : ""; } }
    public string Credits {
      get {
        if (Left < 0) return "";
        CultureInfo c = CultureInfo.InvariantCulture;
        return Left.ToString("N0", c) + " of " + Limit.ToString("N0", c) + " credits left" + (Reset > DateTime.MinValue ? " until " + Reset.ToString("d MMMM", c) : "") + ".";
      }
    }
  }

  /// <summary>
  /// The online voices (facadellm/eleven.py speaks during the evening). The key is a file encrypted by Windows for this
  /// user, the same one the game reads. It is only ever sent to Address and never shown, logged or put in an error text.
  /// </summary>
  public static class Eleven {
    public static string Address = "https://api.elevenlabs.io";      // only tests change these two
    public static string KeyFile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"FacadeRemastered\elevenlabs.key");
    const string EnvName = "ELEVENLABS_API_KEY";
    public const string KeyPage = "https://elevenlabs.io/app/developers/api-keys";

    static readonly object gate = new object();
    static ElevenInfo last; static DateTime at; static bool asking;
    static readonly Dictionary<string, byte[]> heard = new Dictionary<string, byte[]>();   // samples of this session: hearing one again is free

    // ---------------------------------------------------------------- key

    public static bool FromEnvironment { get { return (Environment.GetEnvironmentVariable(EnvName) ?? "").Trim().Length > 0; } }
    public static bool HasKey() { return FromEnvironment || File.Exists(KeyFile); }

    static string LoadKey() {
      string k = (Environment.GetEnvironmentVariable(EnvName) ?? "").Trim();
      return k.Length > 0 ? k : Secret.Load(KeyFile);
    }

    /// <summary>Asks for a key in a small window, which checks and stores it. Called from a worker thread; what goes wrong is said in the window.</summary>
    public static string AskAndStore() { KeyDialog.Show(Texts(), HasKey()); return null; }

    public static KeyTexts Texts() {
      return new KeyTexts { Service = "ElevenLabs", Page = KeyPage, Variable = EnvName, Check = delegate(string key, Action<string> say, CancellationToken ct) { return Try(key, ct); }, Store = Put, Forget = delegate { Secret.Forget(KeyFile); Stale(); },
        About = "The key needs the permission “Text to Speech”. With “User: read” this launcher can also show your remaining credits, and with “Voices: read” your own voices." };
    }

    static string triedKey = ""; static ElevenInfo tried;       // what was found out while the window was open

    /// <summary>null when the key works.</summary>
    public static KeyTrouble Try(string key, CancellationToken ct) {
      ElevenInfo i = Check(key, 60000, ct); ct.ThrowIfCancellationRequested();
      lock (gate) { tried = i; triedKey = key; }
      return i.Bad ? new KeyTrouble(KeyFault.Refused, "ElevenLabs does not accept this key", (key.StartsWith("sk-") ? "This looks like the key of another service. " : "") + "Copy it once more, or make a new one at elevenlabs.io: it is shown there only once.")
        : i.Trouble.Length > 0 ? i.Way ?? new KeyTrouble(KeyFault.Busy, i.Trouble) : null;
    }
    static void Put(string key) {
      Secret.Save(KeyFile, key);
      lock (gate) { bool known = tried != null && triedKey == key && tried.Trouble.Length == 0; last = known ? tried : null; at = known ? DateTime.UtcNow : DateTime.MinValue; tried = null; triedKey = ""; }
    }

    /// <summary>Checks and stores a key; null on success.</summary>
    public static string Store(string key, CancellationToken ct) {
      key = KeyPanel.Clean(key);
      if (!Regex.IsMatch(key, "^[\\x21-\\x7e]{8,200}$")) return "That does not look like a key.";
      KeyTrouble x = Try(key, ct); if (x != null) return "Not stored: " + x.Why + ".";
      Put(key); return null;
    }

    // ---------------------------------------------------------------- what the account offers (free calls)

    public static ElevenInfo Last { get { lock (gate) return last; } }
    public static void Stale() { lock (gate) { last = null; at = DateTime.MinValue; } }

    /// <summary>Asks again when the last answer is old. Never throws; returns true when there is something new. Worker thread.</summary>
    public static bool Update(CancellationToken ct) {
      lock (gate) {
        if (asking || last != null && (DateTime.UtcNow - at).TotalSeconds < (last.Trouble.Length > 0 ? 60 : 600)) return false;
        asking = true;
      }
      try {
        string k = LoadKey();
        ElevenInfo i = k.Length > 0 ? Check(k, 30000, ct) : new ElevenInfo { Bad = true, Lost = File.Exists(KeyFile) };
        lock (gate) { last = i; at = DateTime.UtcNow; }
        return true;
      } finally { lock (gate) asking = false; }
    }

    public static ElevenInfo Check(string key, int ms, CancellationToken ct) {
      var i = new ElevenInfo();
      string code; object o;
      KeyTrouble way; string bad = Get("/v1/user/subscription", key, ms, ct, out o, out code, out way);
      if (bad == null) {
        i.Limit = Json.Long(o, "character_limit"); i.Left = Math.Max(0, i.Limit - Json.Long(o, "character_count"));
        long t = Json.Long(o, "next_character_count_reset_unix");
        if (t > 0) i.Reset = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc).AddSeconds(t).ToLocalTime();
      } else if (code == "invalid_api_key") { i.Bad = true; return i; }
      else if (code != "missing_permissions") { i.Trouble = bad; i.Way = way; return i; }

      string next = "";
      for (int page = 0; page < 10; page++) {
        if (Get("/v2/voices?page_size=100" + (next.Length > 0 ? "&next_page_token=" + Uri.EscapeDataString(next) : ""), key, ms, ct, out o, out code, out way) != null) break;
        i.CanList = true;
        foreach (object v in Json.Arr(o, "voices")) {
          string id = Json.Str(v, "voice_id"); if (!IsId(id)) continue;
          i.Voices.Add(new ElevenVoice { Id = id, Name = Json.Str(v, "name").Trim(), About = About(v), For = Json.Str(Json.Get(v, "labels"), "gender") == "female" ? "grace" : Json.Str(Json.Get(v, "labels"), "gender") == "male" ? "trip" : "" });
        }
        next = Json.Str(o, "next_page_token");
        if (next.Length == 0 || !(Json.Get(o, "has_more") is bool) || !(bool)Json.Get(o, "has_more")) break;
      }
      return i;
    }

    static string About(object v) {
      object l = Json.Get(v, "labels");
      var parts = new[] { Json.Str(l, "gender"), Json.Str(l, "age").Replace('_', ' '), Json.Str(l, "accent"), Json.Str(l, "descriptive") }.Where(delegate(string s) { return s.Length > 0; }).ToArray();
      return string.Join(", ", parts);
    }

    public static bool IsId(string s) { return Regex.IsMatch(s, "^[A-Za-z0-9]{15,40}$"); }

    // ---------------------------------------------------------------- Listen

    static List<ElevenVoice> standard;
    public static void Use(List<ElevenVoice> l) { standard = l; }      // review images, tests
    /// <summary>Voices to begin with, for a key that may not list its own: the table VOICES of the AI helper (facadellm/eleven.py).</summary>
    public static List<ElevenVoice> Standard(Paths p) {
      if (standard != null) return standard;
      var l = new List<ElevenVoice>();
      foreach (Match m in Regex.Matches(Source(p, "eleven.py"), "\"([A-Za-z0-9]{15,40})\"\\s*:\\s*\\{\\s*\"who\"\\s*:\\s*\"(\\w+)\"\\s*,\\s*\"name\"\\s*:\\s*\"([^\"]+)\"\\s*,\\s*\"about\"\\s*:\\s*\"([^\"]*)\""))
        l.Add(new ElevenVoice { Id = m.Groups[1].Value, For = m.Groups[2].Value, Name = m.Groups[3].Value, About = m.Groups[4].Value });
      if (l.Count == 0) { l.Add(new ElevenVoice { Id = LauncherSettings.ElaraId, Name = "Elara", For = "grace" }); l.Add(new ElevenVoice { Id = LauncherSettings.EddieId, Name = "Eddie", For = "trip" }); }
      return standard = l;
    }
    /// <summary>A voice by its id, from the account or the standard ones; null = unknown.</summary>
    public static ElevenVoice Known(Paths p, string id) {
      ElevenInfo i = Last;
      return (i == null ? null : i.Voices.Find(delegate(ElevenVoice v) { return v.Id == id; })) ?? Standard(p).Find(delegate(ElevenVoice v) { return v.Id == id; });
    }

    static string Model(Paths p) {
      Match m = Regex.Match(Source(p, "config.py"), "\"elevenModel\"\\s*:\\s*\"([\\w.-]+)\"");
      return m.Success ? m.Groups[1].Value : "eleven_v4_turbo";
    }
    static string Source(Paths p, string file) {
      foreach (string d in new[] { p.Llm, p.P(@"src\llm") }) try { return File.ReadAllText(Path.Combine(d, "facadellm", file)); } catch (Exception) { }
      return "";
    }

    /// <summary>Lets a voice say one syllable (about two credits): null = it can speak now, else a plain sentence without a full stop.</summary>
    public static string Probe(Paths p, string voice, CancellationToken ct) {
      if (!IsId(voice)) return "this is not the id of an ElevenLabs voice";
      string key = LoadKey(); if (key.Length == 0) return HasKey() ? "the stored ElevenLabs key cannot be read any more" : "no ElevenLabs key is stored";
      byte[] pcm; string code, err = Speak(p, key, voice, "Hi.", 15000, ct, out pcm, out code);
      ct.ThrowIfCancellationRequested();
      if (code == "quota_exceeded") lock (gate) if (last != null) last.Left = 0;
      return err;
    }

    static string Speak(Paths p, string key, string voice, string text, int ms, CancellationToken ct, out byte[] pcm, out string code) {
      KeyTrouble way; return Send("/v1/text-to-speech/" + voice + "/stream?output_format=pcm_24000", key, Json.Write(new Dictionary<string, object> { { "text", text }, { "model_id", Model(p) } }), ms, ct, out pcm, out code, out way);
    }

    public static string Listen(Paths p, string who, string voice, int volume, CancellationToken ct) {
      if (!IsId(voice)) return "No voice is chosen.";
      string text = who == "grace" ? VoiceEngine.SampleGrace : VoiceEngine.SampleTrip, model = Model(p), id = voice + "|" + model + "|" + who;
      byte[] pcm;
      lock (heard) heard.TryGetValue(id, out pcm);
      if (pcm == null) {
        string key = LoadKey(); if (key.Length == 0) return HasKey() ? "The stored ElevenLabs key cannot be read any more. Enter it once more." : "No ElevenLabs key is stored.";
        string code, err = Speak(p, key, voice, text, 40000, ct, out pcm, out code);
        ct.ThrowIfCancellationRequested();
        if (err != null) return char.ToUpper(err[0]) + err.Substring(1) + ".";
        if (pcm.Length < 1000) return "ElevenLabs sent no sound.";
        lock (heard) heard[id] = pcm;
        Stale();     // the credits have changed
      }
      Sound.Play(pcm, 24000, volume, ct);
      return null;
    }

    // ---------------------------------------------------------------- HTTP

    static string Get(string path, string key, int ms, CancellationToken ct, out object json, out string code, out KeyTrouble way) {
      byte[] b; json = null;
      string err = Send(path, key, null, ms, ct, out b, out code, out way);
      if (err != null) return err;
      try { json = Json.Parse(Encoding.UTF8.GetString(b)); return null; } catch (Exception) { return "ElevenLabs sent an answer that cannot be read"; }
    }

    /// <summary>null on success, else a plain sentence without a full stop; code = ElevenLabs' own word for it, way = what is wrong when nobody answered.</summary>
    static string Send(string path, string key, string body, int timeoutMs, CancellationToken ct, out byte[] data, out string code, out KeyTrouble way) {
      data = new byte[0]; code = ""; way = null;
      try {
        ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
        var r = (HttpWebRequest)WebRequest.Create(Address + path);
        r.Timeout = r.ReadWriteTimeout = timeoutMs; r.Proxy = null; r.KeepAlive = false;
        r.AllowAutoRedirect = false;       // a redirect would take the key somewhere else
        r.Headers["xi-api-key"] = key;
        using (ct.Register(delegate { r.Abort(); })) {
          if (body != null) {
            byte[] b = Encoding.UTF8.GetBytes(body);
            r.Method = "POST"; r.ContentType = "application/json"; r.ContentLength = b.Length; r.ServicePoint.Expect100Continue = false;
            using (Stream s = r.GetRequestStream()) s.Write(b, 0, b.Length);
          }
          using (var a = (HttpWebResponse)r.GetResponse())
          using (Stream s = a.GetResponseStream()) {
            if (a.StatusCode != HttpStatusCode.OK) return "ElevenLabs answered with error " + (int)a.StatusCode;
            var m = new MemoryStream(); s.CopyTo(m); data = m.ToArray(); return null;
          }
        }
      } catch (WebException e) {
        var a = e.Response as HttpWebResponse;
        if (a == null) { way = Net.Why(e, "ElevenLabs"); return way.Why; }
        using (a) {
          int st = (int)a.StatusCode;
          try { using (var sr = new StreamReader(a.GetResponseStream())) { object d = Json.Get(Json.Parse(sr.ReadToEnd()), "detail"); code = Json.Str(d, "status"); if (code.Length == 0) code = Json.Str(d, "code"); } } catch (Exception) { }
          switch (code) {
            case "invalid_api_key": return "ElevenLabs does not accept the key";
            case "missing_permissions": return "this key may not do that (at elevenlabs.io, give it the permission “Text to Speech”)";
            case "quota_exceeded": return "your ElevenLabs credits are used up";
            case "paid_plan_required": return "this voice needs a paid ElevenLabs plan";
            case "voice_not_found": return "ElevenLabs does not know this voice";
          }
          return st == 429 ? "ElevenLabs is busy right now" : st >= 500 ? "ElevenLabs has a problem on its side" : "ElevenLabs answered with error " + st;
        }
      } catch (IOException) { way = Net.Offline("ElevenLabs"); return way.Why; }
    }
  }
}
