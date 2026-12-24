using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.NetworkInformation;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace FacadeLauncher {
  public sealed class ModelInfo {
    public string Name; public long Size; public string Params = ""; public bool OnDisk;   // OnDisk: read from the folder, Ollama itself is asleep
    public double GB { get { return Size / 1e9; } }
    public int MiB { get { return (int)(Size / 1048576); } }
    public static bool Same(string a, string b) { return Norm(a) == Norm(b); }
    static string Norm(string s) { s = (s ?? "").Trim().ToLowerInvariant(); return s.LastIndexOf(':') > s.LastIndexOf('/') ? s : s + ":latest"; }
    static readonly string[] Spelling = { "DeepSeek", "GPT", "GLM", "QwQ", "LLaVA", "OSS", "TinyLlama", "OpenHermes", "WizardLM", "MythoMax", "StableLM" };

    /// <summary>
    /// A name for people: "somebody/storyteller-8b-instruct:latest" -> "somebody Storyteller 8B", "gemma4:12b" -> "Gemma 4 12B".
    /// The menu shows the exact Ollama name below it.
    /// </summary>
    public static string Nice(string full, string size) {
      int c = full.LastIndexOf(':'); string tag = "";
      if (c > full.LastIndexOf('/')) { tag = full.Substring(c + 1); full = full.Substring(0, c); }
      string[] p = full.Split('/');
      string owner = p.Length > 1 ? p[p.Length - 2] : "", name = Regex.Replace(p[p.Length - 1], "[-_](GGUF|abliterated|instruct|uncensored)(?=[-_]|$)", "", RegexOptions.IgnoreCase);
      if (tag == "latest" || tag.Length > 0 && name.IndexOf(tag, StringComparison.OrdinalIgnoreCase) >= 0) tag = "";
      var words = new List<string>(); bool sized = false;
      foreach (string part in (name + "-" + tag).Split('-', ' ')) {
        string w = part; if (w.Length == 0) continue;
        if (Regex.IsMatch(w, "^\\d+(\\.\\d+)?[bB]$")) { words.Add(w.ToUpperInvariant()); sized = true; continue; }
        Match m = Regex.Match(w, "^([A-Za-z]{2,})(\\d.*)$"); string rest = "";
        if (m.Success && !Regex.IsMatch(w, "^I?Q\\d")) { w = m.Groups[1].Value; rest = m.Groups[2].Value; }
        string known = Array.Find(Spelling, delegate(string k) { return string.Equals(k, w, StringComparison.OrdinalIgnoreCase); });
        words.Add((known ?? char.ToUpperInvariant(w[0]) + w.Substring(1)) + (rest.Length > 0 ? " " + rest : ""));
      }
      if (!sized && owner.Length == 0 && !string.IsNullOrEmpty(size)) words.Add(size.Replace(".0B", "B"));
      return (owner.Length > 0 ? owner + " " : "") + string.Join(" ", words);
    }

    public static string Short(string n) { return Nice(n, ""); }
  }
  /// <summary>
  /// The models in Ollama's folder, read without waking Ollama. Same filter as OllamaClient.Models. A folder chosen in the
  /// Ollama app itself is unknown here; then the list is empty until Ollama runs.
  /// </summary>
  public static class OllamaDisk {
    public static string Dir;    // tests
    /// <summary>Quotation marks around the folder are common, and Ollama takes them off itself.</summary>
    static string Chosen { get { string v = (Environment.GetEnvironmentVariable("OLLAMA_MODELS") ?? "").Trim('"', ' '); return v.Length > 0 ? v : null; } }
    static string Folder { get { return Dir ?? (Chosen ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), @".ollama\models")); } }

    public static List<ModelInfo> Models() {
      try { return Read(); } catch (Exception e) { Program.Log("Ollama's folder cannot be read: " + e.GetType().Name); return new List<ModelInfo>(); }        // no right to read it, or no path at all
    }
    static List<ModelInfo> Read() {
      var list = new List<ModelInfo>();
      string root = Path.Combine(Folder, "manifests");
      if (!Directory.Exists(root)) return list;
      foreach (string f in Directory.GetFiles(root, "*", SearchOption.AllDirectories)) {
        try {
          string[] p = f.Substring(root.Length + 1).Split('\\');
          if (p.Length < 3) continue;
          object m = Json.Parse(File.ReadAllText(f));
          long size = 0; bool weights = false;
          foreach (object l in Json.Arr(m, "layers")) { size += Json.Long(l, "size"); weights |= Json.Str(l, "mediaType").EndsWith("image.model"); }
          if (!weights || size < 100000000) continue;       // a cloud model is only a note
          object cfg = null;
          try { cfg = Json.Parse(File.ReadAllText(Path.Combine(Folder, "blobs", Json.Str(Json.Get(m, "config"), "digest").Replace(':', '-')))); } catch (Exception) { }
          if (Json.Str(cfg, "remote_host").Length > 0 || Json.Str(cfg, "model_family").Contains("bert")) continue;   // *bert* = embedding models
          string name = string.Join("/", p, 0, p.Length - 1);
          if (name.StartsWith("registry.ollama.ai/")) name = name.Substring(19);
          if (name.StartsWith("library/")) name = name.Substring(8);
          list.Add(new ModelInfo { Name = name + ":" + p[p.Length - 1], Size = size, Params = Json.Str(cfg, "model_type"), OnDisk = true });
        } catch (Exception) { }
      }
      return list;
    }
  }

  /// <summary>What was found out about local models: util/mod/llm/data/local_models.json (notes/local_models.md), optional, best first.</summary>
  public static class Verdicts {
    static Dictionary<string, object> All(Paths p) { try { return Json.Obj(Json.Parse(File.ReadAllText(p.P(@"util\mod\llm\data\local_models.json")))); } catch (Exception) { return null; } }
    static object Of(Paths p, string model) { var all = All(p); if (all != null) foreach (var kv in all) if (ModelInfo.Same(kv.Key, model)) return kv.Value; return null; }
    static string Dot(string v) { v = v.Trim(); return v.Length > 0 && ".!?".IndexOf(v[v.Length - 1]) < 0 ? v + "." : v; }

    /// <summary>For every model that is not in the list. It can be used like the others.</summary>
    public const string Untested = "Not tested with this mod.";

    /// <summary>As a writer.</summary>
    public static string For(Paths p, string model) {
      object o = Of(p, model); if (o == null) return Untested;
      object s = Json.Get(o, "first_s"); string sec = "";
      try { if (s != null) sec = " First words after " + Convert.ToDouble(s).ToString("0.#", System.Globalization.CultureInfo.InvariantCulture) + " s."; } catch (Exception) { }
      return (Dot(Json.Str(o, "verdict")) + sec).Trim();
    }
    /// <summary>As the drama manager.</summary>
    public static string Drama(Paths p, string model) { return Dot(Json.Str(Of(p, model), "drama")); }

    /// <summary>Can this model on this PC lead the evening, or does the story card lead and only asks it now and then (brain.directs)?</summary>
    public static bool Directs(Paths p, string model) { object v = Json.Get(Of(p, model), "directs"); return v is bool && (bool)v; }

    public const int Unknown = 1000;
    /// <summary>Place in the list; models without a verdict come last.</summary>
    public static int Rank(Paths p, string model) {
      var all = All(p); int n = 0;
      if (all != null) foreach (var kv in all) { if (ModelInfo.Same(kv.Key, model)) return n; n++; }
      return Unknown;
    }
  }

  public sealed class LoadedModel { public string Name; public long Size, Vram; public int Ctx; }

  public sealed class OllamaException : Exception { public OllamaException(string m) : base(m) { } }

  /// <summary>Talks to Ollama on this PC only. All calls block; use them from a worker thread.</summary>
  public sealed class OllamaClient {
    public readonly Uri Base;
    public readonly bool Local;

    public OllamaClient(string url) {
      Uri u;
      if (!Uri.TryCreate(url, UriKind.Absolute, out u)) u = new Uri(LauncherSettings.DefaultUrl);
      Local = u.IsLoopback;
      // "localhost" tries IPv6 first and costs a second or two each time; Ollama listens on 127.0.0.1
      var b = new UriBuilder(u);
      if (string.Equals(b.Host, "localhost", StringComparison.OrdinalIgnoreCase)) b.Host = "127.0.0.1";
      Base = b.Uri;
    }

    HttpWebRequest Request(string path, string body, int timeoutMs) {
      if (!Local) throw new OllamaException("The AI address in the settings points to another computer.");
      var r = (HttpWebRequest)WebRequest.Create(new Uri(Base, path));
      r.Proxy = null; r.Timeout = timeoutMs; r.ReadWriteTimeout = timeoutMs; r.KeepAlive = false;
      r.AllowAutoRedirect = false;   // a redirect could leave this PC
      if (body != null) {
        byte[] b = Encoding.UTF8.GetBytes(body);
        r.Method = "POST"; r.ContentType = "application/json"; r.ContentLength = b.Length;
        r.ServicePoint.Expect100Continue = false;
        using (Stream s = r.GetRequestStream()) s.Write(b, 0, b.Length);
      }
      return r;
    }

    string Call(string path, string body, int timeoutMs, CancellationToken ct) {
      HttpWebRequest r;
      try { r = Request(path, body, timeoutMs); } catch (WebException e) { ct.ThrowIfCancellationRequested(); throw new OllamaException(ErrorText(e)); }      // nobody answers: Ollama was closed
      using (ct.Register(delegate { r.Abort(); })) {
        try {
          using (var resp = r.GetResponse())
          using (var sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8)) return sr.ReadToEnd();
        } catch (WebException e) {
          ct.ThrowIfCancellationRequested();
          throw new OllamaException(ErrorText(e));
        }
      }
    }

    static string ErrorText(WebException e) {
      if (e.Response != null) {
        try {
          using (var sr = new StreamReader(e.Response.GetResponseStream())) {
            string s = Json.Str(Json.Parse(sr.ReadToEnd()), "error");
            if (s.Length > 0) return s;
          }
        } catch (Exception) { }
      }
      return e.Status == WebExceptionStatus.Timeout ? "Ollama did not answer in time." : e.Message;
    }

    /// <summary>More than 1 when an answer is worth waiting for: PLAY on a busy computer.</summary>
    public int Patience = 1;

    /// <summary>null = no answer in this time. That does not mean that nobody is there: OllamaStarter.Somebody.</summary>
    public string Version() { return Version(2500, CancellationToken.None); }
    public string Version(int ms, CancellationToken ct) {
      try { return Json.Str(Json.Parse(Call("/api/version", null, ms, ct)), "version"); }
      catch (OperationCanceledException) { throw; }
      catch (Exception) { return null; }
    }

    /// <summary>Installed text models. Cloud models (they would send the evening to the internet) and embedders are left out.</summary>
    public List<ModelInfo> Models() {
      var list = new List<ModelInfo>();
      foreach (object m in Json.Arr(Json.Parse(Call("/api/tags", null, 8000 * Patience, CancellationToken.None)), "models")) {
        if (Json.Str(m, "remote_host").Length > 0 || Json.Str(m, "remote_model").Length > 0) continue;
        string name = Json.Str(m, "name");
        if (name.EndsWith("-cloud") || name.EndsWith(":cloud")) continue;
        object[] caps = Json.Arr(m, "capabilities");
        if (caps.Length > 0 && Array.IndexOf(caps, "completion") < 0) continue;
        list.Add(new ModelInfo { Name = name, Size = Json.Long(m, "size"), Params = Json.Str(Json.Get(m, "details"), "parameter_size") });
      }
      return list;
    }

    public List<LoadedModel> Loaded() {
      var list = new List<LoadedModel>();
      foreach (object m in Json.Arr(Json.Parse(Call("/api/ps", null, 5000 * Patience, CancellationToken.None)), "models"))
        list.Add(new LoadedModel { Name = Json.Str(m, "name"), Size = Json.Long(m, "size"), Vram = Json.Long(m, "size_vram"), Ctx = (int)Json.Long(m, "context_length") });
      return list;
    }

    /// <summary>One-word chat with the sidecar's num_ctx, so the game finds the model already loaded.</summary>
    public void Warm(string model, int numCtx, CancellationToken ct) {
      var body = new Dictionary<string, object>();
      body["model"] = model;
      body["stream"] = false;
      body["keep_alive"] = "30m";
      body["think"] = false;
      body["messages"] = new object[] { new Dictionary<string, object> { { "role", "user" }, { "content", "Hi" } } };
      body["options"] = new Dictionary<string, object> { { "num_ctx", numCtx }, { "num_predict", 1 } };
      try { Call("/api/chat", Json.Write(body), 240000, ct); }
      catch (OllamaException e) {
        if (e.Message.IndexOf("think", StringComparison.OrdinalIgnoreCase) < 0) throw;
        body.Remove("think");
        Call("/api/chat", Json.Write(body), 240000, ct);
      }
    }

    public void Unload(string model) {
      var body = new Dictionary<string, object> { { "model", model }, { "keep_alive", 0 }, { "stream", false }, { "messages", new object[0] } };
      Call("/api/chat", Json.Write(body), 15000 * Patience, CancellationToken.None);
    }

    /// <summary>Asks Ollama to download a model. Only called after the question that names the size (AppModel.GetModel). Reports percent.</summary>
    public void Pull(string model, Action<string> progress, CancellationToken ct) {
      HttpWebRequest r = Request("/api/pull", Json.Write(new Dictionary<string, object> { { "model", model }, { "stream", true } }), 600000);
      using (ct.Register(delegate { r.Abort(); })) {
        try {
          using (var resp = r.GetResponse())
          using (var sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8)) {
            string l; bool ok = false;
            while ((l = sr.ReadLine()) != null) {
              if (l.Trim().Length == 0) continue;
              object o = Json.Parse(l);
              string err = Json.Str(o, "error");
              if (err.Length > 0) throw new OllamaException(err);
              string st = Json.Str(o, "status"); long total = Json.Long(o, "total"), done = Json.Long(o, "completed");
              ok = st == "success";
              if (total > 0) progress(string.Format("Downloading: {0:0} % of {1:0.0} GB", 100.0 * done / total, total / 1e9));
              else progress(st);
            }
            if (!ok) throw new OllamaException("The download stopped early.");
          }
        } catch (WebException e) { ct.ThrowIfCancellationRequested(); throw new OllamaException(ErrorText(e)); }
      }
    }
  }

  public sealed class OllamaStarter {
    public string Dir;                     // folder with ollama.exe, or null
    public int ServeWaitMs = 60000, AppWaitMs = 60000, PatientMs = 120000;      // PatientMs: for an Ollama that is there but does not answer
    /// <summary>Tests: only programs below this folder count as Ollama; the user's own may be running.</summary>
    public static string Only;
    /// <summary>Minutes after its start in which an ollama.exe may still be opening its port.</summary>
    public static double Young = 3;

    // ---------------------------------------------------------------- is somebody there?

    /// <summary>Somebody listens on this port, on any address of this PC. Windows lets a second program listen on 127.0.0.1 beside one that listens on 0.0.0.0, so starting one "works" and then there are two.</summary>
    public static bool Listens(int port) {
      try { return IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners().Any(delegate(IPEndPoint e) { return e.Port == port; }); } catch (NetworkInformationException) { return false; }
    }
    /// <summary>An ollama.exe is running, whoever started it; young = one that was started only now may still be opening its port.</summary>
    static bool Runs(out bool young) {
      bool any = false; young = false;
      foreach (Process p in Process.GetProcessesByName("ollama")) using (p) {
        string f = Native.ImagePath(p.Id); if (Only != null && !f.StartsWith(Only.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase)) continue;
        any = true; try { young |= (DateTime.Now - p.StartTime).TotalMinutes < Young; } catch (Exception) { young = true; }       // of another user: not to be asked
      }
      return any;
    }
    public static bool Somebody(Uri at) { bool young; return Listens(at.Port) || Runs(out young); }

    // ---------------------------------------------------------------- the one we started ourselves

    /// <summary>The "ollama serve" of this launcher, also of an earlier start that ended while the game was still open; null = there is none.</summary>
    static Process own;
    static string ownNote;
    static void Own(Process p) {
      own = p; if (ownNote == null) return;
      try { if (p == null) File.Delete(ownNote); else { Directory.CreateDirectory(Path.GetDirectoryName(ownNote)); File.WriteAllText(ownNote, p.Id + "|" + p.StartTime.ToUniversalTime().Ticks); } } catch (Exception e) { Program.Log("ollama: " + e.Message); }
    }
    /// <summary>Called once at the start: an Ollama that an earlier launcher had to leave behind is ours again.</summary>
    public static void Remember(Paths p) {
      ownNote = Path.Combine(p.Logs, "ollama-started.txt"); if (own != null) return;
      try {
        if (!File.Exists(ownNote)) return; string[] x = File.ReadAllText(ownNote).Split('|'); Process q = null;
        try { q = Process.GetProcessById(int.Parse(x[0])); } catch (ArgumentException) { }
        if (q != null && q.ProcessName.Equals("ollama", StringComparison.OrdinalIgnoreCase) && q.StartTime.ToUniversalTime().Ticks == long.Parse(x[1])) own = q; else File.Delete(ownNote);
      } catch (Exception e) { Program.Log("ollama: " + e.Message); }
    }
    public static bool Ours { get { try { return own != null && !own.HasExited; } catch (Exception) { return false; } } }

    /// <summary>
    /// The launcher closes: the Ollama it started goes as well, unless the game is still open or somebody else uses it (another program is connected, or
    /// a model is loaded that this launcher did not ask for). Returns what happened, for the log.
    /// </summary>
    public static string Finish(OllamaClient c, bool gameOpen, ICollection<string> models) {
      if (!Ours) { if (own != null) Own(null); return ""; }
      if (gameOpen) return "Ollama stays: the game is still open";
      try {
        // the last question of our own checks may still be open: only a connection that lasts belongs to somebody else
        for (int i = 0; IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpConnections().Any(delegate(TcpConnectionInformation t) { return t.LocalEndPoint.Port == c.Base.Port && t.State == TcpState.Established; }); i++) { if (i == 8) return "Ollama stays: another program is connected to it"; Thread.Sleep(150); }
        if (c.Version(1500, CancellationToken.None) != null && c.Loaded().Any(delegate(LoadedModel l) { return !models.Any(delegate(string m) { return ModelInfo.Same(m, l.Name); }); })) return "Ollama stays: another program has loaded a model";
      } catch (OllamaException) { } catch (NetworkInformationException) { }
      Tool.KillTree(own.Id); Own(null); return "Ollama, started by this launcher, is closed again";
    }

    public OllamaStarter(string overrideDir) {
      var cand = new List<string>();
      if (!string.IsNullOrEmpty(overrideDir)) cand.Add(overrideDir);
      else {
        cand.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\Ollama"));
        cand.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Ollama"));
        foreach (string d in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';')) if (d.Trim().Length > 0) cand.Add(d.Trim().Trim('"'));
      }
      foreach (string d in cand) {
        try { if (File.Exists(Path.Combine(d, "ollama.exe"))) { Dir = d; break; } } catch (Exception) { }
      }
    }

    public string Exe { get { return Dir == null ? null : Path.Combine(Dir, "ollama.exe"); } }
    public string App { get { return Dir == null ? null : Path.Combine(Dir, "ollama app.exe"); } }

    /// <summary>
    /// Never a second one: whoever already listens on the port, or an ollama.exe that is running, is waited for, however long a busy computer takes. Only
    /// when nobody is there, "ollama serve" is started without a window: it answers in a second or two, shows nothing and checks for no updates. The
    /// tray app (which knows a model folder chosen in its own settings) is the fallback.
    /// </summary>
    public void EnsureRunning(OllamaClient c, string model, Action<string> say, CancellationToken ct) {
      if (!c.Local) throw new OllamaException("The AI address in the settings points to another computer.");
      if (c.Version() != null || Patiently(c, say, ct)) return;
      if (Dir == null) throw new OllamaException("Ollama is not installed.");
      say("Waking Ollama up");
      var i = new ProcessStartInfo(Exe, "serve") { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Dir };
      i.EnvironmentVariables["OLLAMA_HOST"] = c.Base.Host + ":" + c.Base.Port;
      try { Own(Process.Start(i)); } catch (Exception e) { Own(null); say("ollama serve: " + e.Message); }
      bool up = own != null && Wait(c, ServeWaitMs, own, ct);
      if (up && (model == null || Has(c, model))) return;
      if (!File.Exists(App)) {
        if (up) return;
        throw new OllamaException("Ollama was started but does not answer.");
      }
      if (own != null) { Tool.KillTree(own.Id); Own(null); }
      say(up ? "Looking for your models" : "Trying the Ollama app");
      Process.Start(new ProcessStartInfo(App, "--hide") { UseShellExecute = false, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden, WorkingDirectory = Dir });
      if (!Wait(c, AppWaitMs, null, ct)) throw new OllamaException("Ollama was started but does not answer.");
    }

    /// <summary>Waits for an Ollama that is there already; false = nobody is there. Throws when it stays silent.</summary>
    bool Patiently(OllamaClient c, Action<string> say, CancellationToken ct) {
      var sw = Stopwatch.StartNew(); bool young = false, told = false; string where = c.Base.Host + ":" + c.Base.Port;
      while (true) {
        ct.ThrowIfCancellationRequested();
        bool listens = Listens(c.Base.Port), runs = !listens && Runs(out young);
        if (!listens && !runs) return false;
        if (runs && !young) throw new OllamaException("Ollama is running, but not at " + where + ". Close it from its icon beside the clock, then try again.");       // it listens somewhere else
        if (!told) { told = true; say("Ollama is there but does not answer yet. This computer is very busy, so that can take a minute or two"); }
        long left = PatientMs - sw.ElapsedMilliseconds; if (left <= 0) break;
        // one long question instead of many short ones: a server that needs twenty seconds would never answer a question that is given up after two
        if (listens && c.Version((int)Math.Min(left, 60000), ct) != null) return true;
        ct.WaitHandle.WaitOne(300);
      }
      throw new OllamaException("Ollama is running but has not answered for " + (PatientMs / 1000) + " seconds, so this computer is too busy. Close other programs, or close Ollama from its icon beside the clock, then try again.");
    }

    static bool Has(OllamaClient c, string model) {
      try { foreach (ModelInfo m in c.Models()) if (model.Length == 0 || ModelInfo.Same(m.Name, model)) return true; } catch (OllamaException) { }       // "" = any
      return false;
    }

    static bool Wait(OllamaClient c, int ms, Process p, CancellationToken ct) {
      var sw = Stopwatch.StartNew();
      while (sw.ElapsedMilliseconds < ms) {
        ct.ThrowIfCancellationRequested();
        if (c.Version() != null) return true;
        if (p != null && p.HasExited) return c.Version() != null;
        ct.WaitHandle.WaitOne(300);
      }
      return false;
    }
  }
}
