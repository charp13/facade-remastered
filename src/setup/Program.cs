using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows;
using FacadeLauncher;

namespace FacadeSetup {
  /// <summary>
  /// Facade-Remastered-Setup.exe                     the window
  ///   --silent                                      no window; progress on the output, exit codes below
  ///   --game DIR --target DIR --parts a,b           the original game, where to install, what (picture, ai, breeze, qwen, kokoro)
  ///                                                 without --parts: picture and ai; a voice model is only fetched when it is named. Model files that are
  ///                                                 already on this PC (Hugging Face cache, another installation, Downloads) are used instead of a download
  ///   --accept-licences                             needed with --silent for parts with a licence of their own (breeze, qwen on NVIDIA cards)
  ///   --desktop / --no-shortcuts                    a shortcut on the desktop as well / no shortcuts and no entry in Windows' list of programs; counts for the
  ///                                                 first installation, later runs keep to it
  ///   --repair [game,mod,ai,slots,voice,picture]    compare all files, or only these parts, and mend them
  ///   --add PART                                    add one part
  ///   --uninstall [--also-mine] [--also-keys]       remove; also stageplays, scripts and settings; also the stored keys. Started from the installation
  ///                                                 itself, a copy in the temporary folder does the work, and this program ends at once with 0
  ///   --plan                                        print what would be done, as JSON
  ///   --downloads DIR                               use files from this folder instead of fetching them
  /// For tests: --find DIR ("" = no game), --keys DIR, --machine "...", --mirror http://127.0.0.1:port/, --free BYTES, --full-after BYTES, --cancel-after MS, --log FILE, --screens DIR, --owned DIR (look for model files only
  /// there, "" = nowhere), --pick DIR (the answer of the folder window), --list FILE (with --mirror: another downloads.json), --out-of-sight (the window opens outside
  /// of the screen, without a place in the taskbar, and never comes to the front)
  /// Exit codes: 0 done, 1 failed, 2 stopped, 3 the game is missing, changed or another version, 4 disk full, 5 the game or another installer is running, 6 the folder cannot be used
  /// </summary>
  public static class Program {
    static readonly Dictionary<string, string> args = new Dictionary<string, string>();
    static string A(string k) { string v; return args.TryGetValue(k, out v) ? v : null; }
    static bool Is(string k) { return args.ContainsKey(k); }
    static Stream output;

    /// <summary>Where the silent mode writes: to a file or a pipe if it was given one, else to the console it was started from.</summary>
    static void Output() {
      if (output != null) return;
      IntPtr h = Native.GetStdHandle(-11); if (h == IntPtr.Zero || h == new IntPtr(-1)) Native.AttachConsole(-1);
      output = Console.OpenStandardOutput();
    }
    delegate bool Key(int kind);
    [System.Runtime.InteropServices.DllImport("kernel32.dll")] static extern bool SetConsoleCtrlHandler(Key k, bool add);
    static Key stop;       // kept here, because Windows only knows its address
    /// <summary>Ctrl+C stops the silent mode in good order. Not with Console.CancelKeyPress: joining a console makes Windows forget it, and .NET then ends the finished program with an error.</summary>
    static void OnCtrlC(Action a) { Output(); stop = delegate(int kind) { if (kind > 1) return false; a(); return true; }; SetConsoleCtrlHandler(stop, true); }
    static void Print(string s) {
      Output();
      byte[] b = new UTF8Encoding(false).GetBytes(s + "\r\n"); try { lock (args) { output.Write(b, 0, b.Length); output.Flush(); } } catch (IOException) { }
    }

    [STAThread]
    public static int Main(string[] a) {
      int code; try { code = Go(a); } catch (Exception e) { Log.Write("crash: " + e); code = SetupException.Failed; if (Is("silent")) Print("That did not work: " + e.Message); else MessageBox.Show(e.Message, SetupWindow.Name_); }
      Vanish(Assembly.GetExecutingAssembly().Location); return code;
    }

    /// <summary>
    /// The command line in pieces. A backslash is only a backslash here: to Windows' usual rules, the end of --target "D:\Games\" is a quotation mark that
    /// belongs to the path, and everything after it as well.
    /// </summary>
    public static List<string> Pieces(string line) {
      var l = new List<string>(); var b = new System.Text.StringBuilder(); bool quoted = false, any = false;
      foreach (char c in line + " ") {
        if (c == '"') { quoted = !quoted; any = true; }
        else if (!quoted && (c == ' ' || c == '\t')) { if (any) l.Add(b.ToString()); b.Length = 0; any = false; }
        else { b.Append(c); any = true; }
      }
      if (any) l.Add(b.ToString().TrimEnd());
      return l;
    }

    static int Go(string[] a) {
      a = Pieces(Environment.CommandLine).Skip(1).ToArray();
      for (int i = 0; i < a.Length; i++) if (a[i].StartsWith("--")) { string k = a[i].Substring(2).ToLowerInvariant(); args[k] = i + 1 < a.Length && !a[i + 1].StartsWith("--") ? a[++i] : ""; }
      AppDomain.CurrentDomain.UnhandledException += delegate(object s, UnhandledExceptionEventArgs e) { Log.Write("crash: " + e.ExceptionObject); };
      string me = Assembly.GetExecutingAssembly().Location, home = Home(me);
      if (Is("machine")) Machine.Fake = Machine.Parse(A("machine"));      // for tests, up to --mirror
      if (Is("free")) Files.FreeOverride = long.Parse(A("free"));
      if (Is("full-after")) GameFolder.FullAfter = long.Parse(A("full-after"));
      if (Is("find")) GameFolder.FindOverride = A("find");
      if (Is("keys")) Uninstaller.KeyFolder = A("keys");
      if (Is("mirror")) { var u = new Uri(A("mirror")); if (!u.IsLoopback) { Print("--mirror only takes an address on this computer"); return 1; } Fetch.Mirror = A("mirror"); Fetch.FirstWait = 1; }
      if (Is("list")) { if (Fetch.Mirror == null) { Print("--list needs --mirror"); return 1; } Fetch.UseList(File.ReadAllText(A("list"))); }
      if (Is("owned")) Owned.Override = A("owned").Length > 0 ? Path.GetFullPath(A("owned")) : "";
      if (Is("pick")) Folder.Answer = A("pick");
      if (Is("downloads")) Fetch.Local = Path.GetFullPath(A("downloads"));
      if (Is("log")) Log.To(Path.GetFullPath(A("log")));
      SetupWindow.OutOfSight = Is("out-of-sight");
      if (Is("screens")) return Shots.Render(A("screens"));

      if (Native.ProcessLevel() < Native.Medium) { Tell("This program was started by a sandboxed program and may not install anything. Start it from the Explorer."); return 1; }
      string target = A("target") ?? home; Tidy();
      if (Is("uninstall") && home != null && target != null && string.Equals(new Place(target).Root, home, StringComparison.OrdinalIgnoreCase))
        try { return FromOutside(me, home); } catch (Exception e) { Log.Write("outside: " + e.Message); }      // no room in the temporary folder, or nothing may run there: it goes on from here, and only this program itself stays
      WaitForParent();
      if (Is("silent") || Is("plan")) return Silent(target);

      // one window at a time; tests with a key folder of their own do not wait for each other
      bool first; using (var mutex = new Mutex(true, "FacadeRemasteredSetup" + (Is("keys") ? Files.Hash(System.Text.Encoding.UTF8.GetBytes(Uninstaller.KeyFolder.ToLowerInvariant())) : ""), out first)) {
        if (!first) { IntPtr there = FindWindow(null, SetupWindow.Name_); if (there != IntPtr.Zero) { if (!SetupWindow.OutOfSight) Native.BringToFront(there); return 0; } }
        var app = new Application { ShutdownMode = ShutdownMode.OnMainWindowClose };
        app.DispatcherUnhandledException += delegate(object s, System.Windows.Threading.DispatcherUnhandledExceptionEventArgs e) { Log.Write("ui: " + e.Exception); var w = app.MainWindow as SetupWindow; e.Handled = w != null && w.IsLoaded; if (e.Handled) w.W.Broken(e.Exception); };
        SetupWindow.LoadTheme(app);
        int code = app.Run(first ? new SetupWindow(target ?? Installer.Existing(), Is("target"), Is("uninstall"), Is("add") ? A("add") : null, Is("repair"), A("game"), Is("no-shortcuts")) : new SetupWindow("The installer is already open", "Look for its window, perhaps behind the others or in the taskbar."));
        GC.KeepAlive(mutex); return code;
      }
    }
    [System.Runtime.InteropServices.DllImport("user32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode)] static extern IntPtr FindWindow(string cls, string title);

    /// <summary>The installation this program lies in (util\setup), or null.</summary>
    static string Home(string me) { string d = Path.GetDirectoryName(me); return d.EndsWith(@"\util\setup", StringComparison.OrdinalIgnoreCase) ? d.Substring(0, d.Length - 11) : null; }

    static void Tell(string s) { if (Is("silent")) { Print(s); return; } var app = new Application(); SetupWindow.LoadTheme(app); app.Run(new SetupWindow("This does not work from here", s)); }

    /// <summary>
    /// A running program cannot delete itself: a copy in the temporary folder does the removal. The copy must not be opened "delete on close" while it starts:
    /// .NET then refuses to run it (80131700, "This application could not be started"). Its last act is Vanish; if that fails, Tidy does it another time.
    /// </summary>
    static int FromOutside(string me, string home) {
      string dir = Path.Combine(Path.GetTempPath(), Leaving + Guid.NewGuid().ToString("n").Substring(0, 8)), exe = Path.Combine(dir, "setup.exe"); Directory.CreateDirectory(dir); File.Copy(me, exe); Files.Unlock(exe);
      string line = string.Join(" ", args.Where(delegate(KeyValuePair<string, string> k) { return k.Key != "target"; }).Select(delegate(KeyValuePair<string, string> k) { return "--" + k.Key + (k.Value.Length > 0 ? " \"" + k.Value + "\"" : ""); })) + " --target \"" + home + "\" --wait " + Process.GetCurrentProcess().Id;
      using (Process.Start(new ProcessStartInfo(exe, line) { UseShellExecute = false, WorkingDirectory = dir })) { }
      return 0;
    }
    /// <summary>The window runs from the installation that is to be removed: a copy in the temporary folder opens in its place and asks. False when it is another program.</summary>
    public static bool HandOver(Place at) {
      string me = Assembly.GetExecutingAssembly().Location, home = Home(me); if (home == null || !home.Equals(at.Root, StringComparison.OrdinalIgnoreCase)) return false;
      foreach (string k in new[] { "add", "repair", "wait" }) args.Remove(k); args["uninstall"] = "";
      try { return FromOutside(me, home) == 0; } catch (Exception e) { Log.Write("hand over: " + e.Message); return false; }
    }
    const string Leaving = "facade-remove-";
    /// <summary>
    /// The temporary copy goes when it has ended: only this one file and its folder, which must be empty by then. Both are tried several times, because a
    /// virus scanner may still hold the file for a moment.
    /// </summary>
    static void Vanish(string me) {
      string dir = Path.GetDirectoryName(me), name = Path.GetFileName(dir);
      if (!System.Text.RegularExpressions.Regex.IsMatch(name, "^" + Leaving + "[0-9a-f]{8}$") || !string.Equals(Path.GetFileName(me), "setup.exe", StringComparison.OrdinalIgnoreCase)) return;
      string wait = Path.Combine(Environment.SystemDirectory, "ping.exe") + " -n 2 127.0.0.1 >nul";       // by its full path: the temporary folder is open to every program
      try {
        using (Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "cmd.exe"), "/d /c \"(for /l %i in (1,1,60) do if exist setup.exe (" + wait + " & del /q setup.exe)) & cd .. & (for /l %i in (1,1,30) do if exist " + name + " (rd " + name + " & if exist " + name + " " + wait + "))\"") { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = dir })) { }
      } catch (Exception e) { Log.Write("vanish: " + e.Message); }
    }
    /// <summary>What an earlier removal left in the temporary folder. A young folder is left alone: its program may be starting at this moment, and Windows would then say that it "could not be started".</summary>
    static void Tidy() {
      try { foreach (string d in Directory.GetDirectories(Path.GetTempPath(), Leaving + "*")) try { if ((DateTime.UtcNow - Directory.GetCreationTimeUtc(d)).TotalHours < 1) continue; string x = Path.Combine(d, "setup.exe"); if (File.Exists(x)) File.Delete(x); Directory.Delete(d, false); } catch (Exception) { } } catch (Exception) { }
    }
    public static void WaitForParent() {
      int pid; if (A("wait") == null || !int.TryParse(A("wait"), out pid)) return;
      try { using (Process p = Process.GetProcessById(pid)) p.WaitForExit(15000); } catch (ArgumentException) { }
    }

    static int Silent(string target) {
      var ct = new CancellationTokenSource(); OnCtrlC(ct.Cancel);
      if (Is("cancel-after")) ct.CancelAfter(int.Parse(A("cancel-after")));      // tests
      try {
        var at = new Place(target ?? Installer.DefaultPlace());
        if (Is("uninstall")) {
          List<string> left = new Uninstaller(at).Run(Is("also-mine"), Is("also-keys"), delegate { }, ct.Token);
          foreach (string l in left.Take(40)) Print("left: " + l);
          Print("Removed." + (left.Count == 1 ? " One thing was left where it is." : left.Count > 0 ? " " + left.Count + " things were left where they are." : "")); return 0;
        }
        State st = State.Read(at); Machine pc = Machine.Look();
        bool repair = Is("repair"), change = Is("parts") || Is("add");
        List<string> parts = Is("parts") ? A("parts").Split(new[] { ',' }, StringSplitOptions.RemoveEmptyEntries).ToList() : st.Exists ? new List<string>(st.Parts) : Parts.Advice(pc);
        foreach (string p in parts.Concat(Is("add") ? new[] { A("add") } : new string[0])) if (!Parts.All.Contains(p)) { Print("Unknown part: " + p); return 1; }
        if (Is("add")) parts.Add(A("add"));
        foreach (string p in parts) { string no = Parts.Not(p, pc); if (no.Length > 0 && !st.Parts.Contains(p)) { Print(p + ": " + no); return 1; } }
        GameFolder game = A("game") != null ? GameFolder.Look(GameFolder.RootNear(A("game")) ?? A("game")) : st.Exists ? null : GameFolder.Find();
        if (parts.Any(Parts.Voices.Contains)) {
          Owned.Look(null, at, delegate { }, ct.Token);
          if (!Is("plan")) { foreach (Download d in parts.SelectMany(delegate(string p) { return Parts.Models(p, pc); })) if (Owned.Has(d)) Print(d.Name + " is already on this PC: " + Owned.Where(d)); foreach (string s in Owned.Refused) Print(s); }
        }
        var x = new Installer(at, game, parts, pc); if (!st.Exists) x.Desktop = Is("desktop"); if (Is("no-shortcuts")) x.Register = false;
        if (Is("plan")) {
          Print(Json.Write(new Dictionary<string, object> { { "version", Installer.Version }, { "target", at.Root }, { "game", x.Game.Root }, { "gameState", x.Game.State.ToString() }, { "parts", x.Wanted }, { "offers", Parts.All.Where(delegate(string p) { return Parts.Built(p, pc); }).ToArray() }, { "steps", x.Steps.Select(delegate(Step s) { return s.Id; }).ToArray() }, { "download", x.ToFetch() }, { "disk", x.Need(false) }, { "free", Files.Free(at.Root) }, { "unfinished", x.Unfinished }, { "card", pc.Sentence() }, { "owned", Owned.Groups.SelectMany(Fetch.Group).Where(Owned.Has).Select(delegate(Download d) { return d.Name; }).ToArray() }, { "refused", Owned.Refused }, { "ollamaModels", pc.OllamaModels }, { "settings", x.FirstSettings() }, { "unheard", Installer.Unheard(at, x.Wanted) } }));
          return 0;
        }
        if (x.Wanted.Any(delegate(string p) { return Licence.Of(p, x).Count > 0 && x.Asks(p); }) && !Is("accept-licences")) { Print("These parts have a licence of their own. Read it (THIRD-PARTY-NOTICES.md) and add --accept-licences."); return 1; }
        string kept = Kept.Of(at); if (kept.Length > 0) Print(kept);
        foreach (string p in Installer.Unheard(at, x.Wanted)) Print("The settings name a voice that is not among the parts: " + p + ". Add it with --add " + p + ", or choose another voice in the launcher.");
        string last = ""; int pct = -1; object gate = new object();
        x.Changed = delegate {
          lock (gate) { int p = (int)(x.Share * 100); string s = x.Now + (x.Note.Length > 0 && !x.Note.Contains("\\") ? ": " + x.Note : ""); if (s == last && p / 5 == pct / 5) return; last = s; pct = p; Print(p.ToString().PadLeft(3) + " % " + s); }
        };
        x.Run(repair, repair && A("repair").Length > 0 ? RepairSteps(A("repair")) : null, ct.Token);
        if (repair) Print(x.Report());
        Print("Done."); return 0;
      } catch (OperationCanceledException) { Print("Stopped."); return SetupException.Cancelled; }
      catch (SetupException e) { Print(e.Title + ". " + e.Message); return e.Code; }
      catch (Exception e) { Log.Write("failed: " + e); Print("That did not work: " + e.Message); return SetupException.Failed; }
    }

    /// <summary>What the launcher's "Status" page calls a part -> the steps to do again.</summary>
    public static List<string> RepairSteps(string what) {
      var l = new List<string>();
      foreach (string w in what.Split(',')) switch (w) {
        case "game": l.AddRange(new[] { "game", "mod" }); break;
        case "ai": l.AddRange(new[] { "mod", "python", "slots" }); break;
        case "voice": l.AddRange(new[] { "mod", "voicepython", "breeze-engine", "qwen-cuda", "qwen-cpu", "cuda", "kokoropython", "kokoro", "qwen", "qwenLarge", "breeze" }); break;
        default: l.Add(w); break;
      }
      return l;
    }
  }

  /// <summary>Terms the player has to agree to before a part is fetched.</summary>
  public sealed class Licence {
    public string Title, Short, Resource;
    public static List<Licence> Of(string part, Installer x) {
      var l = new List<Licence>();
      if (part == Parts.Breeze) l.Add(new Licence { Title = "Breeze TTS 2 (acting voices)", Resource = "licence-breeze.txt", Short = "By BreezeBlue (RESONIA, INC.). For research and non-commercial use only. That also covers everything the voices say: no paid use, no videos or streams that earn money." });
      if (x.Steps.Any(delegate(Step s) { return s.Id == "cuda"; }) && (part == Parts.Breeze || part == Parts.Qwen)) l.Add(new Licence { Title = "NVIDIA CUDA libraries", Resource = "licence-nvidia.txt", Short = "Two files that let the voices run on your graphics card, fetched from NVIDIA. NVIDIA's terms may only be accepted by an adult." });
      return l;
    }
  }
}
