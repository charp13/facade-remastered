using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using FacadeLauncher;
using Microsoft.Win32;

namespace FacadeSetup {
  /// <summary>What the player ticks. Everything else follows from it.</summary>
  public static class Parts {
    public const string Picture = "picture", Ai = "ai", Breeze = "breeze", Qwen = "qwen", Kokoro = "kokoro";
    public static readonly string[] All = { Picture, Ai, Breeze, Qwen, Kokoro };
    public static readonly string[] Voices = { Breeze, Qwen, Kokoro };

    /// <summary>Ticked at first. A voice model is a large download and a choice of its own, so none is.</summary>
    public static List<string> Advice(Machine m) { var l = new List<string> { Picture }; if (m.X64 && m.Windows10) l.Add(Ai); return l; }
    /// <summary>The best voice that surely runs on this computer: only a label next to it. "" when none does.</summary>
    public static string Recommended(Machine m) {
      if (!m.X64 || !m.Windows10) return "";
      return m.Fast && m.CardMB >= 7900 && Not(Breeze, m).Length == 0 ? Breeze : m.Fast && m.CardMB >= 3900 && Not(Qwen, m).Length == 0 ? Qwen : Kokoro;
    }
    /// <summary>The model files of a voice.</summary>
    public static List<Download> Models(string part, Machine m) { return !Voices.Contains(part) ? new List<Download>() : part == Qwen && m.Fast ? Fetch.Group(Qwen).Concat(Fetch.Group("qwenLarge")).ToList() : Fetch.Group(part); }
    /// <summary>Why a part cannot be used on this computer, or "".</summary>
    public static string Not(string part, Machine m) {
      if (part == Picture) return "";
      if (!m.X64) return "Needs a 64-bit Windows.";
      if (!m.Windows10) return "Needs Windows 10 or newer.";
      string card = part != Breeze ? "" : !m.Nvidia ? "Needs an NVIDIA card with 6 GB or more." : m.OldCard ? "Needs a GeForce GTX 16, RTX 20 or newer." : m.OldDriver ? "Needs an NVIDIA driver " + Machine.MinDriver + " or newer." : m.CardMB < 5900 ? "Needs a graphics card with 6 GB or more." : ""; if (card.Length > 0) return card;
      if (part == Qwen && !m.Fast && !m.Avx2) return "This processor is too old for it.";
      if (Built(part, m)) return "";
      // the reason that stays true comes first
      if (part == Qwen && !m.Fast) return (m.OldCard ? "This graphics card is too old for them." : m.OldDriver ? "They need an NVIDIA driver " + Machine.MinDriver + " or newer." : "They need an NVIDIA card from 2018 or later.") + " The slow version for the processor is not in this installer.";
      return "This installer was built without it.";
    }
    /// <summary>Is the program for this part in this installer? Everything else comes from the internet.</summary>
    public static bool Built(string part, Machine m) { return part == Breeze ? Payload.Has("breeze-engine") : part == Qwen ? Payload.Has(m.Fast ? "qwen-cuda" : "qwen-cpu") : true; }
    public static List<string> Clean(IEnumerable<string> parts) {
      var l = All.Where(parts.Contains).ToList(); if (l.Any(Voices.Contains) && !l.Contains(Ai)) l.Insert(l.Contains(Picture) ? 1 : 0, Ai);
      return l;
    }
  }

  /// <summary>
  /// util/setup/installed.json: what is there. A unit is only listed while it is complete. There is a second copy; when both are damaged (a power cut),
  /// the lists in util/setup/files tell which parts there were, and every file is compared once ("check"). "offers" is for the launcher: the parts that the
  /// installer in this installation can bring on this computer. "made": the folders around the installation that were made for it.
  /// </summary>
  public sealed class State {
    public string Version = "", Source = "", Engine = "", Root = "", Raw = ""; public List<string> Parts = new List<string>(), Links = new List<string>(), Offers = new List<string>(), Made = new List<string>(); public Dictionary<string, string> Units = new Dictionary<string, string>();
    /// <summary>Was it ever finished? A first installation that was stopped is still the first one.</summary>
    public const string Leaving = "removing";        // the note of a removal that has begun
    public bool HalfGone { get { return Exists && Units.ContainsKey(Leaving); } }
    public bool Ready { get { return Exists && (Units.ContainsKey("end") || Links.Count > 0); } }
    public bool Exists, Check, Desktop, Plain;          // Plain: made without shortcuts and without an entry in Windows' list of programs

    public static State Read(Place at) {
      bool any = false;
      foreach (string f in new[] { at.State, at.StateCopy }) try {
        if (!File.Exists(f)) continue;
        any = true; State s = Parse(File.ReadAllText(f, Encoding.UTF8)); if (f != at.State) s.Check = true; return s;
      } catch (Exception e) { Log.Write(Path.GetFileName(f) + " cannot be read: " + e.Message); }
      string[] lists = new string[0]; try { string d = Path.Combine(at.Setup, "files"); if (Directory.Exists(d)) lists = Directory.GetFiles(d, "*.txt"); } catch (Exception) { }
      return any || lists.Length > 0 ? Rebuild(at, lists) : new State();
    }
    static State Parse(string raw) {
      object o = Json.Parse(raw); var u = Json.Get(o, "units") as Dictionary<string, object>; if (u == null) throw new InvalidDataException("not complete");
      var s = new State { Exists = true, Raw = raw, Version = Json.Str(o, "version"), Source = Json.Str(o, "source"), Engine = Json.Str(o, "engine"), Root = Json.Str(o, "root"), Parts = Json.Strs(o, "parts").ToList(), Links = Json.Strs(o, "links").ToList(), Offers = Json.Strs(o, "offers").ToList(), Made = Json.Strs(o, "made").ToList() };
      s.Check = Json.Str(o, "check") == "True"; s.Desktop = Json.Str(o, "desktop") == "True"; s.Plain = Json.Get(o, "plain") == null ? s.Links.Count == 0 : Json.Str(o, "plain") == "True";
      foreach (var k in u) s.Units[k.Key] = Convert.ToString(k.Value);
      if (s.Root.Length > 0) try { new Place(s.Root); } catch (Exception) { s.Root = ""; s.Check = true; }        // damaged
      return s;
    }
    static State Rebuild(Place at, string[] lists) {
      var s = new State { Exists = true, Check = true, Root = at.Root, Links = Shortcut.To(at.Launcher) }; var parts = new List<string>();
      foreach (string f in lists) {
        string id = Path.GetFileNameWithoutExtension(f), first = ""; try { first = File.ReadLines(f, Encoding.UTF8).FirstOrDefault() ?? ""; } catch (Exception) { }
        if (id == "runtime") continue;
        s.Units[id == "core" ? "mod" : id] = first.StartsWith("# ") ? first.Substring(2) : "?";
        string part = id == "python" || id == "slots" ? FacadeSetup.Parts.Ai : id.StartsWith("qwen") ? FacadeSetup.Parts.Qwen : id.StartsWith("breeze") ? FacadeSetup.Parts.Breeze : id.StartsWith("kokoro") ? FacadeSetup.Parts.Kokoro : id;
        if (FacadeSetup.Parts.All.Contains(part)) parts.Add(part);
      }
      s.Parts = FacadeSetup.Parts.Clean(parts); s.Engine = s.Units.ContainsKey("qwen-cuda") ? "cuda" : s.Units.ContainsKey("qwen-cpu") ? "cpu" : "";
      if (File.Exists(at.P(Patches.EngineFile))) s.Units["game"] = "?";
      s.Plain = s.Links.Count == 0; try { using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Uninstaller.Key(at))) if (k != null) s.Plain = false; } catch (Exception) { }
      Log.Write("the state was rebuilt from the lists: " + string.Join(",", s.Parts)); return s;
    }
    public void Save(Place at) {
      Raw = Json.Write(new Dictionary<string, object> { { "version", Version }, { "source", Source }, { "engine", Engine }, { "root", Root }, { "parts", Parts }, { "offers", Offers }, { "made", Made }, { "links", Links }, { "units", Units }, { "check", Check }, { "desktop", Desktop }, { "plain", Plain } });
      Files.Write(at.State, Raw); Files.Write(at.StateCopy, Raw); Exists = true;
    }
  }

  /// <summary>Only one installer at a time in a folder. Windows lets go of it by itself when a program ends in any way.</summary>
  public sealed class Hold : IDisposable {
    [DllImport("kernel32.dll")] static extern uint SetThreadExecutionState(uint s);
    FileStream f;
    public Hold(Place at) {
      try { Directory.CreateDirectory(at.Setup); f = new FileStream(Path.Combine(at.Setup, "lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None, 1, FileOptions.DeleteOnClose); }
      catch (IOException e) {
        int c = Marshal.GetHRForException(e) & 0xffff;
        if (Files.Full(e)) throw new SetupException(SetupException.NoRoom, "The disk is full", "There is no room left on drive " + Path.GetPathRoot(at.Root).TrimEnd('\\') + ".");
        if (c != 32 && c != 33) throw new SetupException(SetupException.BadPlace, "This folder cannot be used", e.Message);
        throw new SetupException(SetupException.Running, "Another installer is at work", "A second installer, or a repair from the launcher, is working in this folder right now. Wait until it is done, then try again.");
      } catch (UnauthorizedAccessException) { throw new SetupException(SetupException.BadPlace, "This folder cannot be used", "Windows does not let this program write in " + at.Root + ". Choose a folder of your own."); }
      SetThreadExecutionState(0x80000001);        // the computer does not fall asleep in the middle of a download
    }
    public void Dispose() { SetThreadExecutionState(0x80000000); f.Dispose(); }
  }

  public enum StepState { Todo, Active, Done, Failed }
  public sealed class Step { public string Id, Text; public StepState State; public long Work, Disk; public string Stamp; public Action<Action<long>, Action<string>, CancellationToken> Do; public Func<CancellationToken, List<string>> Wrong; }

  /// <summary>Installs, changes, updates and repairs. Every step can be repeated; only a finished one is written down.</summary>
  public sealed class Installer {
    public readonly Place At; public readonly State Old; public GameFolder Game; public readonly List<string> Wanted; public readonly Machine Pc;
    public bool Desktop, Register = true, KeepDownloads;
    public List<Step> Steps = new List<Step>();
    public Action Changed = delegate { };
    public string Now = "", Note = ""; long work, total; readonly object gate = new object();
    public double Share { get { return total <= 0 ? 0 : Math.Min(1, (double)Interlocked.Read(ref work) / total); } }
    public long Bytes { get { return Interlocked.Read(ref work); } }
    public long Total { get { return total; } }

    public static string Version { get { return Json.Str(Release, "version"); } }
    public static string Repo { get { return Json.Str(Release, "repo"); } }
    public static string Page { get { return "https://github.com/" + Repo + "/releases/latest"; } }
    /// <summary>The number of the latest version, from GitHub. Asked only when the player presses the button; nothing about them or their computer is sent. Throws when there is no answer.</summary>
    public static string Newest() {
      ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
      var q = (HttpWebRequest)WebRequest.Create(Fetch.Mirror != null ? Fetch.Mirror.TrimEnd('/') + "/latest" : "https://api.github.com/repos/" + Repo + "/releases/latest");
      q.UserAgent = "facade-remastered-setup"; q.Accept = "application/vnd.github+json"; q.Timeout = q.ReadWriteTimeout = 15000;
      string text; using (WebResponse r = q.GetResponse()) using (var s = new StreamReader(r.GetResponseStream(), Encoding.UTF8)) { var b = new char[1 << 20]; text = new string(b, 0, s.ReadBlock(b, 0, b.Length)); }
      string v = Json.Str(Json.Parse(text), "tag_name").Trim().TrimStart('v', 'V'); Version x; if (!System.Version.TryParse(v, out x)) throw new InvalidDataException("no version in the answer");
      return v;
    }
    static object release; static object Release { get { return release ?? (release = Json.Parse(Res.Text("release.json"))); } }

    public Installer(Place at, GameFolder game, IEnumerable<string> parts, Machine pc) {
      At = at; Game = game; Pc = pc; Old = State.Read(at); Wanted = Parts.Clean(parts); if (Old.Exists) { Register = !Old.Plain; Desktop = Old.Desktop; }
      if (Game == null) Game = Old.Source.Length > 0 && Directory.Exists(Old.Source) ? GameFolder.Look(Old.Source) : new GameFolder();
      cuda = Wanted.Contains(Parts.Breeze) || Wanted.Contains(Parts.Qwen) && (Old.Engine.Length > 0 ? Old.Engine == "cuda" || pc.Fast : pc.Fast);
      Plan();
    }
    readonly bool cuda;
    bool Has(string p) { return Wanted.Contains(p); }

    void Add(string id, string text, string stamp, long bytes, long disk, Action<Action<long>, Action<string>, CancellationToken> run, Func<CancellationToken, List<string>> wrong) { Steps.Add(new Step { Id = id, Text = text, Stamp = stamp, Work = bytes, Disk = disk, Do = run, Wrong = wrong }); }

    void Plan() {
      Add("game", "Copy the game", "1.1", GameFolder.Bytes, GameFolder.Bytes * 6 / 5, CopyGame, null);
      Add("mod", "Put the mod in", Payload.Stamp("core") + Patches.Stamp, 40000000, 60000000, PutMod, delegate(CancellationToken ct) { List<string> l = Payload.Wrong("core", At, ct); l.AddRange(Patches.ClassesWrong(At)); if (!Same(Patches.EngineFile, Patches.EngineAfter)) l.Add(Patches.EngineFile); return l; });
      if (Has(Parts.Picture)) AddPayload("picture", "Add the large, sharp picture");
      if (Has(Parts.Ai)) {
        AddZips("python", "Fetch the AI helper", "aiPython", At.AiPython, 190000000, FinishPython);
        Add("slots", "Prepare Grace's and Trip's new lines", SlotStamp(), 30000000, 20000000, MakeSlots, SlotsWrong);
      }
      if (Parts.Voices.Any(Has)) { AddZips("voicepython", "Fetch the voice helper", "voicePython", At.VoicePython, 100000000, FinishVoicePython); Step v = Steps.Last(); Func<CancellationToken, List<string>> rest = v.Wrong; v.Wrong = delegate(CancellationToken ct) { return rest(ct).Concat(Payload.Wrong("runtime", At, ct)).ToList(); }; }
      if (Has(Parts.Breeze)) AddPayload("breeze-engine", "Put in the acting voices' program");
      if (Has(Parts.Qwen)) AddPayload(cuda ? "qwen-cuda" : "qwen-cpu", "Put in the Qwen voices' program");
      if (cuda) Add("cuda", "Fetch NVIDIA's libraries", Stamp(Fetches("cuda", "cuda", At.Cache)), Sum(Fetch.Group("cuda")), 960000000, GetCuda, RecordWrong("cuda"));
      if (Has(Parts.Kokoro)) { AddZips("kokoropython", "Fetch what Kokoro needs", "kokoroPython", At.VoicePython, 130000000, delegate { }); AddModels("kokoro", "Fetch the Kokoro voices"); }
      if (Has(Parts.Qwen)) { AddModels("qwen", "Fetch the Qwen voices"); if (cuda) AddModels("qwenLarge", "Fetch the larger Qwen model"); }
      if (Has(Parts.Breeze)) AddModels("breeze", "Fetch the acting voices");
      Add("end", "Finish", "", 1000000, 0, Finish, null);
    }

    static long Sum(IEnumerable<Download> l) { return l.Sum(delegate(Download d) { return d.Size; }); }
    static string Stamp(List<Download> l) { return Files.Hash(Encoding.ASCII.GetBytes(string.Join(" ", l.Select(delegate(Download d) { return d.Sha; })))).Substring(0, 16); }

    // what a step fetches, and where it lies when it has arrived
    readonly Dictionary<string, List<Tuple<Download, string>>> fetches = new Dictionary<string, List<Tuple<Download, string>>>();
    List<Download> Fetches(string id, string group, string dir) { List<Download> g = Fetch.Group(group); fetches[id] = g.Select(delegate(Download d) { return Tuple.Create(d, Path.Combine(dir, d.Name)); }).ToList(); return g; }
    /// <summary>A package that a later step needs as well is kept until then.</summary>
    void Used(string id, Download d, string zip) { if (!KeepDownloads && !Steps.SkipWhile(delegate(Step s) { return s.Id != id; }).Skip(1).Any(delegate(Step s) { return s.State == StepState.Todo && !Done(s) && fetches.ContainsKey(s.Id) && fetches[s.Id].Any(delegate(Tuple<Download, string> t) { return t.Item1.Sha == d.Sha; }); })) Files.Delete(zip); }

    void AddModels(string id, string text) {
      string dir = Path.Combine(At.Voice, "models"); List<Download> g = Fetches(id, id, dir);
      Add(id, text, Stamp(g), Sum(g), Sum(g), delegate(Action<long> got, Action<string> note, CancellationToken ct) {
        Directory.CreateDirectory(dir);
        foreach (Download d in g) Fetch.Get(d, Path.Combine(dir, d.Name), got, note, ct);
        Record(id, g.Select(delegate(Download d) { return Tuple.Create(d.Sha, @"util\mod\llm\voice\models\" + d.Name); }));
      }, RecordWrong(id));
    }
    void AddPayload(string id, string text) {
      string was; if (!Payload.Has(id) && Old.Units.TryGetValue(id, out was)) { Add(id, text, was, 1000000, 0, delegate { Payload.Size(id); }, RecordWrong(id)); return; }      // installed by a program that had it, this one does not: it stays as it is
      Add(id, text, Payload.Stamp(id), Payload.Size(id), Payload.Size(id), delegate(Action<long> got, Action<string> note, CancellationToken ct) { Payload.Put(id, At, got, ct); }, delegate(CancellationToken ct) { return Payload.Wrong(id, At, ct); });
    }
    void AddZips(string id, string text, string group, string dir, long disk, Action<CancellationToken> then) {
      List<Download> g = Fetches(id, group, At.Cache);
      Add(id, text, Stamp(g), Sum(g), disk, delegate(Action<long> got, Action<string> note, CancellationToken ct) {
        var files = new List<Tuple<string, string>>(); string rel = dir.Substring(At.Root.Length + 1);
        foreach (Download d in g) {
          string zip = Path.Combine(At.Cache, d.Name); Fetch.Get(d, zip, got, note, ct); note("Unpacking " + d.Name);
          bool wheel = d.Name.EndsWith(".whl");
          files.AddRange(Unpack.Zip(zip, dir, delegate(string n) { return wheel ? Unpack.Wheel(n) : n; }, ct).Select(delegate(Tuple<string, string> f) { return Tuple.Create(f.Item1, Path.Combine(rel, f.Item2)); }));
          Used(id, d, zip);
        }
        note(""); then(ct);
        foreach (string pth in Directory.GetFiles(dir, "python3*._pth")) files.Add(Tuple.Create(Files.Hash(pth), pth.Substring(At.Root.Length + 1)));       // changed after unpacking
        Record(id, files);
      }, RecordWrong(id));
    }

    // ------------------------------------------------------------------------------------------------ lists of installed files: "# stamp of the step", then "SHA-256 path"
    string ListFile(string id) { return Path.Combine(At.Setup, @"files\" + id + ".txt"); }
    void Record(string id, IEnumerable<Tuple<string, string>> files) { Files.Write(ListFile(id), "# " + Steps.First(delegate(Step s) { return s.Id == id; }).Stamp + "\n" + string.Join("\n", files.GroupBy(delegate(Tuple<string, string> t) { return t.Item2.ToLowerInvariant(); }).Select(delegate(IGrouping<string, Tuple<string, string>> x) { return x.Last().Item1 + " " + x.Last().Item2; })) + "\n"); }
    public static IEnumerable<Tuple<string, string>> Recorded(string file) { return !File.Exists(file) ? new Tuple<string, string>[0] : File.ReadAllLines(file, Encoding.UTF8).Where(delegate(string l) { return l.IndexOf(' ') > 0 && l[0] != '#'; }).Select(delegate(string l) { int i = l.IndexOf(' '); return Tuple.Create(l.Substring(0, i), l.Substring(i + 1)); }).Where(delegate(Tuple<string, string> t) { return Inside(t.Item2); }); }
    /// <summary>A path that stays in the installation. The lists are our own, but a damaged one must never lead to a file somewhere else.</summary>
    public static bool Inside(string rel) { return rel.Length > 0 && rel.IndexOfAny(Path.GetInvalidPathChars()) < 0 && rel.IndexOf(':') < 0 && !Path.IsPathRooted(rel) && !rel.Split('\\', '/').Contains(".."); }
    static bool Theirs(string rel) { return Place.Personal.Any(delegate(string p) { return rel.Equals(p, StringComparison.OrdinalIgnoreCase) || Files.Under(rel, p); }); }
    public static bool MayGo(string rel) { return Inside(rel) && !Theirs(rel.Replace('/', '\\')); }
    Func<CancellationToken, List<string>> RecordWrong(string id) {
      return delegate(CancellationToken ct) {
        var l = Recorded(ListFile(id)).ToList(); if (l.Count == 0) return new List<string> { ListFile(id).Substring(At.Root.Length + 1) };
        return l.AsParallel().WithDegreeOfParallelism(Math.Min(8, Environment.ProcessorCount)).Where(delegate(Tuple<string, string> t) { ct.ThrowIfCancellationRequested(); return !Same(t.Item2, t.Item1); }).Select(delegate(Tuple<string, string> t) { return t.Item2; }).ToList();
      };
    }
    bool Same(string rel, string sha) { string f = At.P(rel); return File.Exists(f) && Files.Hash(f) == sha; }

    // ------------------------------------------------------------------------------------------------ running
    /// <summary>Checks before anything is touched. Throws a SetupException that says what to do.</summary>
    public void Before(bool repair) {
      string bad = BadPlace(At, Old.Exists); if (bad.Length > 0) throw new SetupException(SetupException.BadPlace, "This folder cannot be used", bad);
      string link = Linked(At); if (link != null) throw new SetupException(SetupException.BadPlace, "A folder leads somewhere else", link + " in the installation is only a link to another folder. Writing there would change what lies behind it, perhaps your original game, so nothing was done. Delete the link (not what it leads to), then use “Repair”: it puts a real folder there.");
      if (Older) throw new SetupException(SetupException.Failed, "This program is older", "Version " + Old.Version + " is installed, and this program brings version " + Version + ". Use the newer one, also for changes and repairs.");
      string busy = Running(At, false); if (busy.Length > 0) throw new SetupException(SetupException.Running, "Something is still running", busy);
      if (!Old.Units.ContainsKey("game") && !Game.Ok) throw new SetupException(SetupException.WrongGame, "The original game is needed", Game.Sentence());
      long need = Need(repair), free = Files.Free(At.Root);
      if (free >= 0 && free < need) throw new SetupException(SetupException.NoRoom, "Not enough room on the disk", "About " + Files.Size(need) + " are needed on drive " + Path.GetPathRoot(At.Root).TrimEnd('\\') + ", " + Files.Size(free) + " are free. Make some room, choose fewer parts, or another drive.");
    }
    public const long Spare = 700000000;    // never fill the disk to the last byte
    /// <summary>What is installed is newer than what this program brings.</summary>
    public bool Older { get { Version a, b; return System.Version.TryParse(Old.Version, out a) && System.Version.TryParse(Version, out b) && a > b; } }
    bool Done(Step s) { string v; return s.Id != "end" && Old.Units.TryGetValue(s.Id, out v) && v == s.Stamp; }
    /// <summary>Is something missing that the player chose? Moved: the folder has another name or place than when it was made.</summary>
    public bool Unfinished { get { return Old.Check || Steps.Any(delegate(Step s) { return s.Id != "end" && !Done(s); }); } }
    /// <summary>Everything is there, but some of it is not what this program brings: another edition of the same version.</summary>
    public bool OtherFiles { get { return !Old.Check && Unfinished && Steps.All(delegate(Step s) { return s.Id == "end" || Old.Units.ContainsKey(s.Id); }); } }
    public bool Moved { get { return Old.Root.Length > 0 && !Old.Root.Equals(At.Root, StringComparison.OrdinalIgnoreCase); } }
    long need = -1;
    /// <summary>Room for everything that is not done yet; what a stopped installation has already written counts as there.</summary>
    public long Need(bool repair) {
      if (need >= 0) return need;
      long n = 0; bool any = false;
      foreach (Step s in Steps) if (!Done(s) && s.Disk > 0) { any = true; n += Math.Max(0, s.Disk - (s.Id == "game" ? GameFolder.Present(At) * 6 / 5 : fetches.ContainsKey(s.Id) ? fetches[s.Id].Where(delegate(Tuple<Download, string> t) { return !Files.Under(t.Item2, At.Cache); }).Sum(delegate(Tuple<Download, string> t) { return Owned.Links(t.Item1, t.Item2) ? t.Item1.Size : Here(t); }) : 0)); }
      return need = n + (any ? Spare : 50000000);
    }
    /// <summary>How much of a download is already on the disk.</summary>
    static long Here(Tuple<Download, string> t) { var f = new FileInfo(t.Item2); if (f.Exists && f.Length == t.Item1.Size) return f.Length; f = new FileInfo(t.Item2 + ".part"); return f.Exists ? Math.Min(f.Length, t.Item1.Size) : 0; }
    /// <summary>Bytes that will come from the internet.</summary>
    public long ToFetch() { return Steps.Where(delegate(Step s) { return !Done(s) && fetches.ContainsKey(s.Id); }).SelectMany(delegate(Step s) { return fetches[s.Id]; }).GroupBy(delegate(Tuple<Download, string> t) { return t.Item1.Sha; }).Sum(delegate(IGrouping<string, Tuple<Download, string>> g) { return Owned.Has(g.First().Item1) ? 0 : g.First().Item1.Size - Here(g.First()); }); }
    /// <summary>The files that a repair found damaged or missing and has put right.</summary>
    public readonly HashSet<string> Mended = new HashSet<string>(StringComparer.OrdinalIgnoreCase); bool more, moved;
    void Mends(IEnumerable<string> files) { foreach (string f in files) Mended.Add(f.Replace('/', '\\')); }
    public string Report() {
      return "Every file was compared. " + (Mended.Count == 0 ? more ? "" : "Everything was in order." : Mended.Count == 1 ? "One file was damaged or missing and has been replaced." : Mended.Count + " files were damaged or missing and have been replaced.") + (more ? (Mended.Count > 0 ? " " : "") + (moved ? "The paths were adjusted to the new place of the folder." : "What was not finished is done now.") : "");
    }

    public bool Asks(string part) { return Has(part) && !Old.Parts.Contains(part); }

    void Say(string s) { if (Now != s) { Now = s; Changed(); } }

    /// <summary>only: null = everything that is not done; else the ids of the steps to do again. deep: compare every file first and mend what is wrong.</summary>
    public void Run(bool deep, ICollection<string> only, CancellationToken ct) {
      Before(deep); var around = new List<string>(); if (!Old.Exists) for (string d = Path.GetDirectoryName(At.Root); d != null && !Directory.Exists(d); d = Path.GetDirectoryName(d)) around.Add(d);
      using (new Hold(At)) {
        if (State.Read(At).Raw != Old.Raw) throw new SetupException(SetupException.Running, "Another installer was at work", "It changed this installation in the meantime. Try again.");
        Log.To(At.P(@"logs\setup.log")); deep |= only == null && Old.Check;
        Log.Write("setup " + Version + ", " + (deep ? "repair" : Old.Exists ? "change or update from " + Old.Version : "new") + ", parts " + string.Join(",", Wanted) + (only != null ? ", only " + string.Join(",", only) : "") + ", card '" + Pc.Card + "' " + Pc.CardMB + " MB driver " + Pc.Driver + ", " + Environment.OSVersion.Version + ", code page " + Encoding.Default.CodePage);
        try {
          foreach (string d in new[] { "new", "old" }) Files.DeleteTree(Path.Combine(At.Setup, d));       // left by a stop
          if (!Old.Exists) { Old.Plain = !Register; Old.Desktop = Desktop; Old.Made = around.Concat(Kept.Made(At)).Distinct(StringComparer.OrdinalIgnoreCase).ToList(); }
          moved = Moved; Old.Offers = Parts.All.Where(delegate(string p) { return Parts.Built(p, Pc); }).ToList();
          Old.Version = Version; if (Game.Ok) Old.Source = Game.Root; Old.Engine = cuda ? "cuda" : Has(Parts.Qwen) ? "cpu" : Old.Engine;
          Old.Save(At);
          if (only == null) { RemoveUnwanted(); Old.Parts = Wanted; Old.Save(At); }
        } catch (Exception e) { throw Plain(e, "The start"); }
        total = Steps.Sum(delegate(Step s) { return s.Work; }); work = 0;
        foreach (Step s in Steps) {
          ct.ThrowIfCancellationRequested();
          s.State = StepState.Active; Note = ""; Say(s.Text);
          long begun = work, got = 0;
          try {
            bool skip = s.Id != "end" && (only != null && !only.Contains(s.Id) || only == null && !deep && Done(s));
            if (!skip && deep && Done(s) && s.Wrong != null) { Tell("Comparing files"); List<string> l = s.Wrong(ct); Mends(l); skip = l.Count == 0; if (!skip) Log.Write(s.Id + " needs repair: " + string.Join(", ", l.Take(20)) + (l.Count > 20 ? " and " + (l.Count - 20) + " more" : "")); }
            else if (!skip && s.Id != "end" && !Done(s)) more = true;
            if (!skip) {
              if (s.Id != "end" && !(deep && s.Id == "game")) { Old.Units.Remove(s.Id); Old.Save(At); }
              var watch = Stopwatch.StartNew();
              s.Do(delegate(long n) { Interlocked.Add(ref got, n); Interlocked.Exchange(ref work, begun + Math.Max(0, Math.Min(s.Work, Interlocked.Read(ref got)))); Changed(); }, Tell, ct);
              if (s.Id == "end") { if (deep && only == null) Old.Check = false; } else Old.Units[s.Id] = s.Stamp;
              Old.Save(At); Log.Write(s.Id + ": done in " + watch.Elapsed.TotalSeconds.ToString("0.0", CultureInfo.InvariantCulture) + " s");
            }
            s.State = StepState.Done;
          } catch (Exception e) {
            s.State = StepState.Failed; Changed();
            if (e is OperationCanceledException || ct.IsCancellationRequested) { Log.Write("stopped by the player at " + s.Id); throw new OperationCanceledException(ct); }
            Log.Write(s.Id + " failed: " + e);
            throw Plain(e, "“" + s.Text + "”");
          }
          Interlocked.Exchange(ref work, begun + s.Work); Changed();
        }
      }
      Say("Done");
    }
    /// <summary>What went wrong, in words the player can act on.</summary>
    Exception Plain(Exception e, string what) {
      if (e is AggregateException) e = e.GetBaseException();
      if (e is SetupException && ((SetupException)e).Code != SetupException.Failed || e is OperationCanceledException) return e;
      long free = Files.Free(At.Root);
      if (Files.Full(e) || free >= 0 && free < 20000000) return new SetupException(SetupException.NoRoom, "The disk is full", "There is no room left on drive " + Path.GetPathRoot(At.Root).TrimEnd('\\') + ". Make some room and press “Try again”; what is done stays done.");
      if (e is SetupException) return e;
      string busy = Running(At, true); if (busy.Length > 0) return new SetupException(SetupException.Running, "Something is still running", busy);
      return new SetupException(SetupException.Failed, what + " did not work", e.Message.TrimEnd('.') + ". Press “Try again”; what is done stays done. If it happens again, a virus scanner may be holding the file. Details are in logs\\setup.log.");
    }
    void Tell(string s) { if (Note != s) { Note = s; Changed(); } }

    // ------------------------------------------------------------------------------------------------ the steps
    public const string Readme = "Readme of the game (2005).txt";
    static readonly string[] Scripts = { @"animation\grace\graceScript.sbinary", @"animation\trip\tripScript.sbinary" };

    /// <summary>Is the unchanged game at hand? The folder it came from may be gone, but the game may be somewhere else.</summary>
    bool Original() { if (Game.Ok) return true; GameFolder g = GameFolder.Find(); if (g.Ok) { Game = g; Old.Source = g.Root; } return g.Ok; }

    void CopyGame(Action<long> got, Action<string> note, CancellationToken ct) {
      note("Comparing files"); List<GameFolder.Entry> todo = GameFolder.Todo(At, got, ct);
      if (Old.Units.ContainsKey("game")) Mends(todo.Select(delegate(GameFolder.Entry e) { return e.Rel; }));
      if (todo.Count > 0) {
        if (!Original()) throw new SetupException(SetupException.WrongGame, "The original game is needed", (todo.Count == 1 ? "One file of the game is" : todo.Count + " files of the game are") + " missing or damaged in the installation. " + (Game.State == GameState.Missing ? "Façade was not found on this computer." : Game.Sentence()) + " Choose the folder of the unchanged game.");
        Log.Write("game: copying " + todo.Count + " files from " + Game.Root);
        Game.CopyTo(At, todo, delegate(long n, string file) { got(n); note(file.Length > 60 ? "…" + file.Substring(file.Length - 58) : file); }, ct);
      }
      // the game's own readme, with its makers' copyright and terms, stays with the copy
      try { string f = Path.Combine(Game.Root ?? "", "readme.txt"); if (Game.Ok && File.Exists(f) && !File.Exists(At.P(Readme))) File.Copy(f, At.P(Readme)); } catch (Exception e) { Log.Write("readme: " + e.Message); }
      // the two files that the new voice lines change are kept as they were, so that they can always be made again
      foreach (string s in Scripts) {
        string rel = @"util\sources\facade\" + s, keep = Path.Combine(At.Setup, "original", s), sha = GameFolder.List.First(delegate(GameFolder.Entry e) { return e.Rel.Equals(rel, StringComparison.OrdinalIgnoreCase); }).Sha;
        if (File.Exists(keep) && Files.Hash(keep) == sha) continue;
        string from = new[] { At.P(rel), Original() ? Path.Combine(Game.Root, rel) : "" }.FirstOrDefault(delegate(string f) { return f.Length > 0 && File.Exists(f) && Files.Hash(f) == sha; });
        if (from == null) throw new SetupException(SetupException.WrongGame, "The original game is needed", Path.GetFileName(s) + " is missing. Choose the folder of the unchanged game.");
        Files.Write(keep, File.ReadAllBytes(from));
      }
      const string sounds = @"util\sources\facade\Sounds\";
      Files.Write(At.P(sounds + ".mod-owned"), "../../../setup/original/Sounds\n"); Files.Write(At.P(@"util\sources\facade\animation\.mod-owned"), "../../../setup/original/animation\n");
      Files.Write(At.P(sounds + ".recorded"), string.Join("\n", GameFolder.List.Where(delegate(GameFolder.Entry e) { return e.Rel.StartsWith(sounds + "grace", StringComparison.OrdinalIgnoreCase) || e.Rel.StartsWith(sounds + "trip", StringComparison.OrdinalIgnoreCase); }).Select(delegate(GameFolder.Entry e) { return e.Rel.Substring(sounds.Length).Replace('\\', '/'); })) + "\n");
      foreach (string d in new[] { "stageplays", @"util\sources\facade\eventlogs" }) Directory.CreateDirectory(At.P(d));
    }

    void PutMod(Action<long> got, Action<string> note, CancellationToken ct) {
      Payload.Put("core", At, got, ct);
      note("Changing the names in the game's own classes"); Patches.Classes(At);
      string dll = At.P(Patches.EngineFile); byte[] d = File.ReadAllBytes(dll), p;
      try { p = Patches.Engine(d); } catch (SetupException) { if (!Original()) throw; d = File.ReadAllBytes(Path.Combine(Game.Root, Patches.EngineFile.Replace('/', '\\'))); p = Patches.Engine(d); }
      if (p != d || Files.Hash(dll) != Patches.EngineAfter) Files.Write(dll, p);
      if (!File.Exists(At.Settings)) PropsFile.Update(At.Settings, FirstSettings());
      string me = System.Reflection.Assembly.GetExecutingAssembly().Location;
      if (!string.Equals(me, At.Exe, StringComparison.OrdinalIgnoreCase) && !(File.Exists(At.Exe) && Files.Hash(At.Exe) == Files.Hash(me))) { File.Copy(me, At.Exe + ".fr-new", true); Files.Unlock(At.Exe + ".fr-new"); Files.Swap(At.Exe + ".fr-new", At.Exe); }
    }

    /// <summary>Who speaks according to the settings in this folder: "kokoro", "windows", "elevenlabs" ... Nobody in a Classic evening, or without settings.</summary>
    public static List<string> Speakers(Place at) {
      var l = new List<string>(); if (!File.Exists(at.Settings)) return l;
      try {
        PropsFile p = PropsFile.Load(at.Settings); if (p.Get("ai.mode", "").Trim().ToLowerInvariant() == "classic") return l;
        foreach (string w in new[] { "ai.speaker.grace", "ai.speaker.trip" }) { string m = p.Get(w, "").Split(':')[0].Trim().ToLowerInvariant(); if (m.Length > 0 && !l.Contains(m)) l.Add(m); }
      } catch (Exception e) { Log.Write("speakers: " + e.Message); }
      return l;
    }
    /// <summary>Voices that the settings name and that are not among these parts: after a removal that left the settings, or when a voice is taken away.</summary>
    public static List<string> Unheard(Place at, ICollection<string> parts) {
      if (!parts.Contains(Parts.Ai)) return new List<string>();
      return Speakers(at).Select(delegate(string m) { return m.StartsWith("qwen3") ? Parts.Qwen : m; }).Where(delegate(string p) { return Parts.Voices.Contains(p) && !parts.Contains(p); }).Distinct().ToList();
    }

    /// <summary>The settings of the first evening. Everything not named here has its default in the launcher and in the game.</summary>
    public Dictionary<string, string> FirstSettings() {
      bool ai = Has(Parts.Ai); string v = Has(Parts.Breeze) ? "breeze" : Has(Parts.Qwen) ? cuda ? "qwen3" : "qwen3-cpu" : Has(Parts.Kokoro) ? "kokoro" : "";
      var d = new Dictionary<string, string> { { "ai.mode", ai ? "remaster" : "classic" }, { "ai.enabled", ai ? "true" : "false" } };
      if (!ai) return d;
      d["ai.brain"] = Pc.Claude ? "claude" : Pc.DeepSeekKey ? "deepseek" : Pc.Ollama ? "auto" : "claude";
      d["ai.speaker.grace"] = v.Length > 0 ? v + ":marlowe" : "windows:Microsoft Zira Desktop"; d["ai.speaker.trip"] = v.Length > 0 ? v + ":teddy" : "windows:Microsoft David Desktop";
      return d;
    }

    void FinishPython(CancellationToken ct) {
      // "anthropic" is only looked for: loading it means compiling 3,500 files (half a minute), and only one choice in the mod menu uses it
      PythonPaths(At.AiPython); OwnCache(); Tell("Starting it for the first time");
      Python(At.AiPython, "-c \"import importlib.util, numpy, win32crypt, win32com.client; assert importlib.util.find_spec('anthropic')\"", 900000, null, ct, "The AI helper does not start on this computer");
    }
    /// <summary>pywin32 (the Windows voices) keeps notes about COM in a folder of its own, if there is one; otherwise in %TEMP%\gen_py, together with every other Python.</summary>
    void OwnCache() {
      string com = Path.Combine(At.AiPython, @"Lib\site-packages\win32com"), own = Path.Combine(com, @"gen_py\__init__.py");
      if (Directory.Exists(com) && !File.Exists(own)) Files.Write(own, "# Generated COM support files of this installation. This folder may be emptied at any time.\n");
    }
    void FinishVoicePython(CancellationToken ct) {
      PythonPaths(At.VoicePython); Payload.Put("runtime", At, delegate { }, ct); Tell("Starting it for the first time");
      Python(At.VoicePython, "-c \"import numpy\"", 900000, null, ct, "The voice helper does not start on this computer");
    }
    /// <summary>The embeddable Python only looks where this file says: not into another Python on the computer, and nothing outside our folders.</summary>
    static void PythonPaths(string dir) {
      string pth = Directory.GetFiles(dir, "python3*._pth").First(), zip = Path.GetFileNameWithoutExtension(pth) + ".zip";
      Files.Write(pth, zip + "\r\n.\r\nLib\\site-packages\r\n..\\..\r\nimport site\r\n");
    }

    void Python(string dir, string args, int ms, Action<string> line, CancellationToken ct, string problem) {
      foreach (string e in new[] { "python.exe", "pythonw.exe" }) Medium(Path.Combine(dir, e));
      string last = "";
      int code = Tool.Run(Path.Combine(dir, "python.exe"), args, At.Root, ms, delegate(string l) { if (l.Trim().Length == 0) return; lock (args) last = l.Trim(); Log.Write("  " + l); if (line != null) line(l); }, ct);
      ct.ThrowIfCancellationRequested();
      if (code != 0) throw new SetupException(SetupException.Failed, problem, "Python ended with " + (code == -2 ? "no answer" : "error " + code) + (last.Length > 0 ? ": " + last : "") + ". Details are in logs\\setup.log.");
    }

    // new voice lines: places in the game's own list of sounds, and the 2005 dialogue as text for the Enhanced mode
    string SlotStamp() { return Files.Hash(Encoding.UTF8.GetBytes(Payload.Sha("util/build_slots.py") + Payload.Sha("util/mod/llm/tools/build_corpus.py") + Payload.Sha("util/mod/llm/tools/class_consts.py") + Payload.Sha("util/mod/llm/tools/extract_constants.py") + At.Root.ToLowerInvariant())).Substring(0, 16); }
    void MakeSlots(Action<long> got, Action<string> note, CancellationToken ct) {
      string llm = @"util\mod\llm\", data = At.P(llm + "data"); Directory.CreateDirectory(data);
      foreach (string m in Patches.Made.Keys) Files.Unlock(At.P(m));
      Python(At.AiPython, Q(@"util\build_slots.py"), 900000, null, ct, "The voice lines could not be prepared"); got(8000000);
      Python(At.AiPython, Q(llm + @"tools\extract_constants.py") + " --classes " + Q(@"util\classes") + " --out " + Q(llm + @"data\datypes.json"), 900000, null, ct, "The game's list of meanings could not be read"); got(2000000);
      note("Reading the dialogue of 2005 from your copy");
      Python(At.AiPython, Q(llm + @"tools\build_corpus.py") + " --facade " + Q(@"util\sources\facade") + " --classes " + Q(@"util\classes") + " --out " + Q(llm + @"data\lines.jsonl"), 1800000, null, ct, "The game's dialogue could not be read");
      foreach (var m in Patches.Made) if (Files.Hash(At.P(m.Key)) != m.Value) throw new SetupException(SetupException.Failed, "The voice lines came out wrong", Path.GetFileName(m.Key) + " is not as expected. Use “Repair”.");
      Record("slots", new[] { @"data\slots.json", @"data\datypes.json", @"data\lines.jsonl" }.Select(delegate(string f) { return Tuple.Create(Files.Hash(At.P(llm + f)), llm + f); }).Concat(new[] { Tuple.Create(Files.Hash(At.P(@"util\mod\slots-silence.txt")), @"util\mod\slots-silence.txt") }));
    }
    List<string> SlotsWrong(CancellationToken ct) { return RecordWrong("slots")(ct).Concat(Patches.Made.Where(delegate(KeyValuePair<string, string> m) { return !Same(m.Key, m.Value); }).Select(delegate(KeyValuePair<string, string> m) { return m.Key; })).ToList(); }
    string Q(string rel) { return "\"" + At.P(rel) + "\""; }

    void GetCuda(Action<long> got, Action<string> note, CancellationToken ct) {
      var l = new List<Tuple<string, string>>();
      foreach (var x in fetches["cuda"]) {
        Fetch.Get(x.Item1, x.Item2, got, note, ct); note("Unpacking " + x.Item1.Name);
        l.AddRange(Unpack.Zip(x.Item2, Path.Combine(At.Voice, "bin"), delegate(string n) { string f = n.Substring(n.LastIndexOf('/') + 1); return f == "cublas64_13.dll" || f == "cublasLt64_13.dll" ? f : f == "LICENSE" ? "LICENSE-NVIDIA.txt" : null; }, ct));
        Used("cuda", x.Item1, x.Item2);
      }
      note(""); Record("cuda", l.Select(delegate(Tuple<string, string> t) { return Tuple.Create(t.Item1, @"util\mod\llm\voice\bin\" + t.Item2); }));
    }

    /// <summary>Everything of a part that is no longer wanted.</summary>
    void RemoveUnwanted() {
      var keep = new HashSet<string>(Steps.Select(delegate(Step s) { return s.Id; }));
      foreach (string id in Old.Units.Keys.ToList()) {
        if (keep.Contains(id)) continue;
        Log.Write("removing " + id); Old.Units[id] = "removing"; Old.Save(At);       // stays on the list until everything of it is gone
        var stay = new HashSet<string>(Steps.Where(delegate(Step s) { return s.Id != id; }).SelectMany(delegate(Step s) { return Recorded(ListFile(s.Id)); }).Select(delegate(Tuple<string, string> t) { return t.Item2; }), StringComparer.OrdinalIgnoreCase);
        foreach (var t in Recorded(ListFile(id))) if (!stay.Contains(t.Item2) && MayGo(t.Item2)) { Files.Delete(At.P(t.Item2)); Uninstaller.Prune(Path.GetDirectoryName(At.P(t.Item2)), At.P(@"util\mod")); }
        if (id == "python") Files.DeleteTree(At.P(@"util\mod\llm\venv")); if (id == "voicepython") { Files.DeleteTree(At.P(@"util\mod\llm\voice\venv")); Files.Delete(ListFile("runtime")); }
        Files.Delete(ListFile(id)); Old.Units.Remove(id); Old.Save(At);
      }
    }

    void Finish(Action<long> got, Action<string> note, CancellationToken ct) {
      foreach (string f in new[] { At.P(@"util\sources\facade\animEngineStarter.exe"), At.P(@"util\j2re1.4.2_06\bin\java.exe"), At.P(@"util\j2re1.4.2_06\bin\javaw.exe"), At.P(@"util\sources\facade\DINPUT8.dll"), At.P(@"util\mod\FacadeOverlayHelper.exe"), At.Launcher, Path.Combine(At.AiPython, "python.exe"), Path.Combine(At.AiPython, "pythonw.exe"), Path.Combine(At.VoicePython, "python.exe"), At.P(@"util\mod\llm\voice\breeze\breeze-server.exe") }) Medium(f);
      if (!KeepDownloads) Files.DeleteTree(At.Cache);
      OwnCache(); Kept.Forget(At);
      string was = Old.Root; Old.Root = At.Root; bool first = !Old.Units.ContainsKey("end") && Old.Links.Count == 0; Old.Units["end"] = Version;
      if (!Register) return;
      if (was.Length > 0 && !was.Equals(At.Root, StringComparison.OrdinalIgnoreCase) && !State.Read(new Place(was)).Exists) try { Registry.CurrentUser.DeleteSubKeyTree(Uninstaller.Key(new Place(was)), false); } catch (Exception) { }      // the folder was moved
      // later runs only look after the shortcuts that are still there; one that the player deleted does not come back
      foreach (string link in Old.Links.ToList()) {
        if (!File.Exists(link)) { Old.Links.Remove(link); continue; }
        string to = Shortcut.Target(link) ?? ""; if (!to.Equals(At.Launcher, StringComparison.OrdinalIgnoreCase) && was.Length > 0 && to.Equals(new Place(was).Launcher, StringComparison.OrdinalIgnoreCase) && !State.Read(new Place(was)).Exists) Link(link);
      }
      foreach (Environment.SpecialFolder x in first ? Desktop ? new[] { Environment.SpecialFolder.Programs, Environment.SpecialFolder.DesktopDirectory } : new[] { Environment.SpecialFolder.Programs } : new Environment.SpecialFolder[0]) {
        string dir = Environment.GetFolderPath(x); if (dir.Length == 0) continue;
        for (int i = 1; i < 9; i++) {       // never replace a shortcut to something else
          string link = Path.Combine(dir, "Façade Remastered" + (i > 1 ? " (" + i + ")" : "") + ".lnk");
          if (File.Exists(link) && !string.Equals(Shortcut.Target(link), At.Launcher, StringComparison.OrdinalIgnoreCase)) continue;
          if (Link(link) && !Old.Links.Contains(link)) Old.Links.Add(link); break;
        }
      }
      try {
        using (RegistryKey k = Registry.CurrentUser.CreateSubKey(Uninstaller.Key(At))) {
          k.SetValue("DisplayName", "Façade Remastered (fan mod)"); k.SetValue("DisplayVersion", Version); k.SetValue("Publisher", "Fan project"); k.SetValue("DisplayIcon", At.Launcher); k.SetValue("InstallLocation", At.Root);
          k.SetValue("UninstallString", "\"" + At.Exe + "\" --uninstall"); k.SetValue("QuietUninstallString", "\"" + At.Exe + "\" --uninstall --silent"); k.SetValue("ModifyPath", "\"" + At.Exe + "\"");
          k.SetValue("EstimatedSize", (int)Math.Min(int.MaxValue, Steps.Sum(delegate(Step s) { return s.Disk; }) / 1024), RegistryValueKind.DWord); k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        }
      } catch (Exception e) { Log.Write("uninstall entry: " + e.Message); }
    }
    bool Link(string link) { try { Shortcut.Make(link, At.Launcher, "An evening with Grace and Trip"); return true; } catch (Exception e) { Log.Write("shortcut: " + e.Message); return false; } }

    /// <summary>Windows marks files in some folders as untrusted (label "Low"); then the game and its Java cannot talk to each other.</summary>
    static void Medium(string f) {
      if (!File.Exists(f) || Native.FileLevel(f) == Native.Medium) return;
      int code; Tool.Capture(Path.Combine(Environment.SystemDirectory, "icacls.exe"), "\"" + f + "\" /setintegritylevel M", 10000, out code); Log.Write("label of " + Path.GetFileName(f) + ": " + code);
    }

    // ------------------------------------------------------------------------------------------------ places and processes
    /// <summary>Windows allows 259 letters. The longest path below an installation has 168 (a file of the package "anthropic"), and 7 more while it is exchanged.</summary>
    public const int Longest = 80;
    /// <summary>Why this folder cannot be used, or "".</summary>
    public static string BadPlace(Place at, bool exists) {
      string p = at.Root;
      if (p.Length < 4 || p.StartsWith(@"\\")) return "Choose a folder on a drive of this computer.";
      if (p.Length > (exists ? 90 : Longest)) return "The path of this folder is too long: with more than " + Longest + " letters, some files in it would not fit. Choose a shorter one.";
      if (!Readable(p, Encoding.Default.CodePage)) return "The game of 2005 cannot read all letters in this path. Choose a folder like " + Fallback() + ".";
      if (p.IndexOfAny(new[] { ';', '%', '!' }) >= 0) return "The characters ; % and ! in the path would confuse the game. Choose another folder.";
      foreach (string v in new[] { "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "windir" }) { string d = Environment.GetEnvironmentVariable(v); if (!string.IsNullOrEmpty(d) && (Files.Under(p + "\\", d) || p.Equals(d.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase))) return "Windows does not let programs write in this folder, and the mod writes while you play. Choose a folder of your own."; }
      if (!exists) {
        try { if (new DriveInfo(Path.GetPathRoot(p)).DriveType == DriveType.Network) return "Choose a folder on a drive of this computer, not in the network."; } catch (Exception) { }
        if (File.Exists(p)) return "There is a file with this name. Choose another folder.";
        try { if (Directory.Exists(p) && !OnlyOurs(p)) return "This folder is not empty. Choose a new one; the mod never installs over other files."; } catch (Exception e) { return e.Message; }
        for (string d = Path.GetDirectoryName(p); d != null; d = Path.GetDirectoryName(d)) if (File.Exists(Path.Combine(d, @"util\sources\facade\animEngineDLL.dll"))) return "This folder lies inside a copy of the game. The original must stay as it is, so choose another place.";
        if (InCloud(p)) return "OneDrive looks after this folder. It would upload the whole game and could take files away while you play. Choose a folder outside of OneDrive.";
      }
      return "";
    }
    /// <summary>Nothing in it, or only what a removal left of the player's things, or a first try that did not get further than its log.</summary>
    static bool OnlyOurs(string p) { return Directory.EnumerateFiles(p, "*", SearchOption.AllDirectories).All(delegate(string f) { string r = f.Substring(p.Length + 1); return r.Equals(@"logs\setup.log", StringComparison.OrdinalIgnoreCase) || Files.Under(r, @"util\setup") || Place.Personal.Any(delegate(string own) { return r.Equals(own, StringComparison.OrdinalIgnoreCase) || Files.Under(r, own); }); }) && Directory.EnumerateDirectories(p).All(delegate(string d) { string n = Path.GetFileName(d).ToLowerInvariant(); return n == "logs" || n == "util" || n == "stageplays"; }); }
    static bool InCloud(string p) {
      var roots = new List<string>(); foreach (string v in new[] { "OneDrive", "OneDriveConsumer", "OneDriveCommercial" }) roots.Add(Environment.GetEnvironmentVariable(v));
      try { using (RegistryKey k = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\OneDrive\Accounts")) if (k != null) foreach (string n in k.GetSubKeyNames()) using (RegistryKey a = k.OpenSubKey(n)) roots.Add(a.GetValue("UserFolder") as string); } catch (Exception) { }
      if (roots.Any(delegate(string r) { return !string.IsNullOrEmpty(r) && Files.Under(p + "\\", r); })) return true;
      for (string d = p; d != null; d = Path.GetDirectoryName(d)) if (Files.IsCloud(d)) return true;
      return false;
    }
    /// <summary>
    /// The engine and Java 1.4 use the letters of Windows' "ANSI" code page. When that is UTF-8, both only understand plain Latin letters. In the
    /// East Asian ones the second half of a letter can look like a backslash, which old programs take for one.
    /// </summary>
    public static bool Readable(string s, int page) {
      if (page == 65001) return s.All(delegate(char c) { return c < 128; });
      try {
        Encoding e = Encoding.GetEncoding(page, new EncoderExceptionFallback(), new DecoderExceptionFallback());
        return e.GetString(e.GetBytes(s)) == s && s.All(delegate(char c) { if (char.IsSurrogate(c)) return false; byte[] b = e.GetBytes(new[] { c }); return b.Length < 2 || b[b.Length - 1] != 0x5c && b[b.Length - 1] != 0x7c; });
      } catch (Exception) { return false; }
    }
    /// <summary>
    /// The first folder in the installation that is only a link to another place, or null. Somebody may have put one there to save room; then our
    /// changes would land in what lies behind it. Allowed where only our own large or loose files go.
    /// </summary>
    public static string Linked(Place at) { return Linked(new DirectoryInfo(at.P("util")), at.Root.Length + 1); }
    static readonly string[] MayLead = { @"util\mod\scripts", @"util\mod\llm\tmp", @"util\mod\llm\voice\models", @"util\mod\llm\voice\cache", @"util\mod\llm\voice\tmp" };
    static string Linked(DirectoryInfo d, int cut) {
      if (!d.Exists) return null; string rel = d.FullName.Substring(cut);
      if (MayLead.Any(delegate(string m) { return m.Equals(rel, StringComparison.OrdinalIgnoreCase); })) return null;
      if ((d.Attributes & FileAttributes.ReparsePoint) != 0 && Files.IsLink(d.FullName)) return rel;
      foreach (DirectoryInfo x in d.EnumerateDirectories()) { string l = Linked(x, cut); if (l != null) return l; }
      return null;
    }
    static string Fallback() { return Path.Combine(Path.GetPathRoot(Environment.SystemDirectory), @"Games\Facade Remastered"); }
    public static string DefaultPlace() {
      string kept = Kept.Root(); if (kept != null) return kept;
      string p = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\Facade Remastered");
      return BadPlace(new Place(p), false).Length == 0 || State.Read(new Place(p)).Exists ? p : Fallback();
    }
    /// <summary>The installations on this computer: those in Windows' list of apps, behind our shortcuts, and in the usual places.</summary>
    public static List<string> All() {
      var l = new List<string>(); Action<string> see = delegate(string d) { try { if (string.IsNullOrEmpty(d)) return; string r = new Place(d).Root; if (!l.Contains(r, StringComparer.OrdinalIgnoreCase) && State.Read(new Place(r)).Exists) l.Add(r); } catch (Exception) { } };
      try {
        using (RegistryKey u = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall")) if (u != null)
          foreach (string n in u.GetSubKeyNames()) if (n.StartsWith("FacadeRemastered-")) using (RegistryKey k = u.OpenSubKey(n)) see(k.GetValue("InstallLocation") as string);
      } catch (Exception) { }
      foreach (string t in Shortcut.Targets()) see(Path.GetDirectoryName(t));
      see(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\Facade Remastered")); see(Fallback());
      return l;
    }
    public static string Existing() { return All().FirstOrDefault(); }
    /// <summary>The installation that a folder named by the player belongs to: the folder itself, one around it, or one right inside it; else null.</summary>
    public static string Near(string dir) {
      try {
        for (string d = dir; !string.IsNullOrEmpty(d); d = Path.GetDirectoryName(d)) if (State.Read(new Place(d)).Exists) return d;
        return Directory.GetDirectories(dir).FirstOrDefault(delegate(string d) { return !Files.IsLink(d) && State.Read(new Place(d)).Exists; });
      } catch (Exception e) { Log.Write("near: " + e.Message); return null; }
    }

    /// <summary>What still runs from this folder, as a sentence, or "". all: the launcher and the helpers as well.</summary>
    public static string Running(Place at, bool all) {
      string real = Native.RealPath(at.Root);        // a folder on the way may be a link to another drive
      foreach (Process p in Process.GetProcesses()) using (p) {
        string n = p.ProcessName.ToLowerInvariant(); bool game = n == "animenginestarter" || n == "java" || n == "javaw";
        if (!game && !(all && (n == "facade remastered" || n == "python" || n == "pythonw" || n == "breeze-server" || n == "facadeoverlayhelper"))) continue;
        string f = Native.ImagePath(p.Id); if (!Files.Under(f, at.Root) && !Files.Under(f, real)) continue;
        return game ? "The game is open. Finish the evening and close it, then try again." : n == "facade remastered" ? "The launcher of Façade Remastered is open. Close it, then try again." : "A helper of the game is still running (" + p.ProcessName + "). Wait a moment, then try again.";
      }
      return "";
    }
  }

  /// <summary>Our own files inside this program: payload.zip with "group/path", and payload.json with the SHA-256 of each.</summary>
  public static class Payload {
    static Dictionary<string, Dictionary<string, string>> index; static Dictionary<string, long> size; static readonly Dictionary<string, string> stamps = new Dictionary<string, string>();
    static void Load() {
      if (index != null) return;
      var i = new Dictionary<string, Dictionary<string, string>>(); size = new Dictionary<string, long>();
      foreach (object[] f in Json.Arr(Json.Parse(Res.Text("payload.json")), "files")) {
        string p = (string)f[0]; int s = p.IndexOf('/'); string g = p.Substring(0, s); if (!i.ContainsKey(g)) { i[g] = new Dictionary<string, string>(); size[g] = 0; }
        i[g][p.Substring(s + 1)] = (string)f[1]; size[g] += Convert.ToInt64(f[2]);
      }
      index = i;
    }
    static Dictionary<string, string> Group(string g) { Load(); Dictionary<string, string> d; if (!index.TryGetValue(g, out d)) throw new SetupException(SetupException.Failed, "This installer is incomplete", "It was built without “" + g + "”. Download it again from the project's page."); return d; }
    public static bool Pretend;         // tests of an installer that was built without the voice programs
    public static bool Has(string g) { Load(); return Pretend || index.ContainsKey(g); }
    public static long Size(string g) { Group(g); return size[g]; }
    public static string Sha(string rel) { return Group("core")[rel]; }
    public static string Stamp(string g) { lock (stamps) { string s; if (!stamps.TryGetValue(g, out s)) stamps[g] = s = Files.Hash(Encoding.UTF8.GetBytes(string.Join("\n", Group(g).OrderBy(delegate(KeyValuePair<string, string> k) { return k.Key; }, StringComparer.Ordinal).Select(delegate(KeyValuePair<string, string> k) { return k.Key + " " + k.Value; })))).Substring(0, 16); return s; } }
    public static List<string> Wrong(string g, Place at, CancellationToken ct) { return Group(g).Where(delegate(KeyValuePair<string, string> k) { ct.ThrowIfCancellationRequested(); string f = at.P(k.Key); return !File.Exists(f) || Files.Hash(f) != k.Value; }).Select(delegate(KeyValuePair<string, string> k) { return k.Key; }).ToList(); }

    static void Move(string from, string to) { try { Files.Patient(delegate { File.Move(from, to); }); } catch (Exception e) { if (!(e is IOException || e is UnauthorizedAccessException)) throw; throw new IOException(e.Message.TrimEnd('.') + " (" + to + ")", Marshal.GetHRForException(e)); } }
    /// <summary>Unpacks beside the installation first, then puts the files in place; when one of them cannot be replaced, the others go back.</summary>
    public static void Put(string g, Place at, Action<long> got, CancellationToken ct) {
      Dictionary<string, string> want = Group(g); string fresh = Path.Combine(at.Setup, "new"), old = Path.Combine(at.Setup, "old"), list = Path.Combine(at.Setup, @"files\" + g + ".txt");
      foreach (string d in new[] { fresh, old }) Files.DeleteTree(d);
      var changed = new HashSet<string>(want.Where(delegate(KeyValuePair<string, string> k) { string f = at.P(k.Key); return !File.Exists(f) || Files.Hash(f) != k.Value; }).Select(delegate(KeyValuePair<string, string> k) { return k.Key; }));
      Dictionary<string, string> came = changed.Count == 0 ? new Dictionary<string, string>() : Unpack.Zip(delegate { return Res.Open("payload.zip"); }, fresh, delegate(string n) { return n.StartsWith(g + "/") && changed.Contains(n.Substring(g.Length + 1)) ? n.Substring(g.Length + 1) : null; }, ct).ToDictionary(delegate(Tuple<string, string> t) { return t.Item2.Replace('\\', '/'); }, delegate(Tuple<string, string> t) { return t.Item1; });
      foreach (string c in changed) if (!came.ContainsKey(c) || came[c] != want[c]) throw new SetupException(SetupException.Failed, "This installer is damaged", "Download it again from the project's page.");
      var moved = new List<string>();
      try {
        foreach (string c in changed) {
          string to = at.P(c), back = Path.Combine(old, c.Replace('/', '\\')); Directory.CreateDirectory(Path.GetDirectoryName(to));
          if (File.Exists(to)) { Directory.CreateDirectory(Path.GetDirectoryName(back)); Move(to, back); }      // also works for a program that is running
          moved.Add(c); Move(Path.Combine(fresh, c.Replace('/', '\\')), to);
        }
      } catch (Exception) {
        foreach (string c in moved) { string to = at.P(c), back = Path.Combine(old, c.Replace('/', '\\')); try { Files.Delete(to); if (File.Exists(back)) Move(back, to); } catch (Exception e) { Log.Write("back: " + e.Message); } }
        throw;
      }
      foreach (var t in Installer.Recorded(list).ToList()) if (!want.ContainsKey(t.Item2.Replace('\\', '/')) && Installer.MayGo(t.Item2)) { Files.Delete(at.P(t.Item2)); Uninstaller.Prune(Path.GetDirectoryName(at.P(t.Item2)), at.P("util")); }     // no longer part of this version
      Files.Write(list, "# " + Stamp(g) + "\n" + string.Join("\n", want.Select(delegate(KeyValuePair<string, string> k) { return k.Value + " " + k.Key.Replace('/', '\\'); })) + "\n");
      Files.DeleteTree(fresh);
      try { Files.DeleteTree(old); } catch (Exception) { }       // a running program: gone at the next start
      got(size[g]);
    }
  }
}
