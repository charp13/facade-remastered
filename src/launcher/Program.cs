using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Windows;

namespace FacadeLauncher {
  public static class Program {
    static Paths paths;

    /// <summary>logs\launcher.log. It can be posted in a bug report, so names are taken out.</summary>
    public static void Log(string s) {
      try {
        if (paths == null) return;
        Directory.CreateDirectory(paths.Logs);
        File.AppendAllText(Path.Combine(paths.Logs, "launcher.log"), DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ") + Private.Text(s) + Environment.NewLine);
      } catch (Exception) { }
    }

    /// <summary>
    /// Facade Remastered.exe [--root dir] [--selfcheck | --screens dir [--only a,b] [--part k/n] | --keep] [--unseen]
    ///   --selfcheck   prints the checks as JSON; exit code 0 when the chosen mode can start, 1 when not
    ///   --keep        copies the evenings that are not in the player's folder yet, as at the start of the window, and prints how that went; exit code 1 when it did not
    ///   --screens     renders every screen and state to PNG files; --only: those whose name contains one of these words; --part 2/4: the second of four
    ///                 equal parts, so that several of them can run side by side
    ///   --unseen      for tests: every window stays off the screen and transparent (Unseen in Ui.cs). --screens always runs on a desktop that nobody sees (Backstage in Native.cs)
    ///   --root        uses another project folder (tests); a running game of any other folder is then ignored
    /// </summary>
    [STAThread]
    public static int Main(string[] args) {
      string root = null, screens = null; bool self = false, keep = false;
      for (int i = 0; i < args.Length; i++) {
        if (args[i] == "--root" && i + 1 < args.Length) root = args[++i];
        else if (args[i] == "--screens" && i + 1 < args.Length) screens = args[++i];
        else if (args[i] == "--only" && i + 1 < args.Length) Screens.Only = args[++i].Split(',');
        else if (args[i] == "--part" && i + 1 < args.Length) { string[] k = args[++i].Split('/'); Screens.Part = int.Parse(k[0]); Screens.Parts = int.Parse(k[1]); }
        else if (args[i] == "--unseen") Unseen.On = true;
        else if (args[i] == "--keep") keep = true;
        else if (args[i] == "--selfcheck") self = true;
      }
      paths = new Paths(root ?? Paths.FindRoot(AppDomain.CurrentDomain.BaseDirectory));
      GameProcs.IgnoreOthers = root != null;
      if (self) return SelfCheck();
      if (keep) return KeepCopies();

      AppDomain.CurrentDomain.UnhandledException += delegate(object s, UnhandledExceptionEventArgs e) { Log("crash: " + e.ExceptionObject); };
      if (screens != null && !Backstage.Here) {        // drop-down lists come back to the screen wherever their window is, so this never runs in front of the user
        try { return Backstage.Run("\"" + System.Reflection.Assembly.GetExecutingAssembly().Location + "\" " + string.Join(" ", args.Select(delegate(string a) { return "\"" + a.TrimEnd('\\') + "\""; }).ToArray()), Environment.CurrentDirectory); }
        catch (Exception e) { Log("review pictures: " + e.Message); return 2; }
      }
      if (screens != null) { new Application { ShutdownMode = ShutdownMode.OnExplicitShutdown }; MainWindow.LoadTheme(Application.Current); return Screens.Render(screens, paths); }

      // one launcher per project folder; a second start brings the first one forward
      string id = "FacadeRemastered-" + paths.Root.ToLowerInvariant().Replace('\\', '/').GetHashCode().ToString("x8");
      bool first, dummy;
      using (var mutex = new Mutex(true, id, out first))
      using (var wake = new EventWaitHandle(false, EventResetMode.AutoReset, id + "-wake", out dummy)) {
        if (!first) { wake.Set(); return 0; }
        var app = new Application { ShutdownMode = ShutdownMode.OnMainWindowClose };
        app.DispatcherUnhandledException += delegate(object s, System.Windows.Threading.DispatcherUnhandledExceptionEventArgs e) { Log("ui: " + e.Exception); e.Handled = app.MainWindow != null && app.MainWindow.IsLoaded; };
        MainWindow.LoadTheme(app);
        var w = new MainWindow(new AppModel(paths));
        RegisteredWaitHandle reg = ThreadPool.RegisterWaitForSingleObject(wake, delegate { app.Dispatcher.BeginInvoke(new Action(w.ComeForward)); }, null, -1, false);
        int code = app.Run(w);
        reg.Unregister(null);
        GC.KeepAlive(mutex);
        return code;
      }
    }

    /// <summary>Changes no settings: when Documents is protected, the window finds that out for itself and tells the player.</summary>
    static int KeepCopies() {
      Kept k = new Stageplays(paths).Keep(LauncherSettings.From(PropsFile.Load(paths.Settings), ""), CancellationToken.None);
      Say(Json.Write(new Dictionary<string, object> { { "on", k.On }, { "dir", k.Dir }, { "moved", k.Moved }, { "refused", k.Refused }, { "new", k.New }, { "there", k.Files.Count }, { "waiting", k.Waiting }, { "error", k.Error } }));
      return k.Error == null ? 0 : 1;
    }

    static int SelfCheck() {
      LauncherSettings s; string setErr = null;
      try { s = LauncherSettings.From(PropsFile.Load(paths.Settings), paths.DefaultModel()); } catch (Exception e) { s = new LauncherSettings(); setErr = e.Message; }
      Report r = new Checker(paths).Run(s);
      Readiness ready = Readiness.For(s.Mode, r);
      var o = new Dictionary<string, object>();
      o["root"] = paths.Root;
      o["mode"] = LauncherSettings.ModeKey(s.Mode);
      o["ready"] = ready.CanPlay;
      o["status"] = ready.Text;
      if (setErr != null) o["settingsError"] = setErr;
      o["modes"] = new[] { Modes.Remaster, Modes.Enhanced, Modes.Classic }.ToDictionary(LauncherSettings.ModeKey, delegate(Modes m) {
        Readiness x = Readiness.For(m, r); return (object)new Dictionary<string, object> { { "ready", x.CanPlay }, { "missing", x.Reasons } }; });
      o["numCtx"] = paths.NumCtx();
      o["model"] = s.ModelOpen ? r.Suggested : s.Model; o["modelChosen"] = !s.ModelOpen;
      o["writer"] = r.Writer; o["writerModel"] = s.WriterId; o["drama"] = s.Drama; o["grace"] = s.Of("grace").ToString(); o["trip"] = s.Of("trip").ToString(); o["standIn"] = s.StandIn;
      if (r.Claude != null) o["claude"] = r.Claude.State.ToString().ToLowerInvariant();
      if (r.Gpu != null) o["gpu"] = new Dictionary<string, object> { { "name", r.Gpu.Name }, { "totalMB", r.Gpu.TotalMB }, { "freeMB", r.Gpu.FreeMB } };
      o["models"] = r.Models.Select(delegate(ModelInfo m) { return new Dictionary<string, object> { { "name", m.Name }, { "gb", Math.Round(m.GB, 1) }, { "needMB", ModelNeeds.Of(m) }, { "note", Checker.FitNote(m, s, r, paths, delegate(LauncherSettings n) { n.Write("local:" + m.Name); }) } }; }).ToList();
      o["stories"] = StoryCard.Load(paths.Cards).Select(delegate(StoryCard c) { return c.Id; }).ToList();
      o["checks"] = r.Items.Select(delegate(CheckItem i) {
        return new Dictionary<string, object> { { "id", i.Id }, { "group", i.Group }, { "title", i.Title }, { "state", i.State.ToString().ToLowerInvariant() }, { "detail", i.Detail }, { "fix", i.FixLabel }, { "blocks", i.State == CheckState.Fail ? i.Blocks.ToString() : "None" } }; }).ToList();
      Say(Json.Write(o));
      return ready.CanPlay ? 0 : 1;
    }

    static void Say(string json) {
      byte[] b = new UTF8Encoding(false).GetBytes(Pretty(json) + "\r\n");
      IntPtr h = Native.GetStdHandle(-11);
      if (h == IntPtr.Zero || h == new IntPtr(-1)) Native.AttachConsole(-1);   // started from a console without a pipe
      using (Stream so = Console.OpenStandardOutput()) so.Write(b, 0, b.Length);
    }

    static string Pretty(string s) {
      var b = new StringBuilder(); int d = 0; bool q = false;
      for (int i = 0; i < s.Length; i++) {
        char c = s[i];
        if (q) { b.Append(c); if (c == '\\') b.Append(s[++i]); else if (c == '"') q = false; continue; }
        if (c == '"') { q = true; b.Append(c); }
        else if (c == '{' || c == '[') { b.Append(c); if (i + 1 < s.Length && (s[i + 1] == '}' || s[i + 1] == ']')) b.Append(s[++i]); else b.AppendLine().Append(' ', 2 * ++d); }
        else if (c == '}' || c == ']') b.AppendLine().Append(' ', 2 * --d).Append(c);
        else if (c == ',') b.Append(c).AppendLine().Append(' ', 2 * d);
        else if (c == ':') b.Append(": ");
        else b.Append(c);
      }
      // the serializer writes < > & ' as \u00xx; make them readable again
      return b.ToString().Replace("\\u0027", "'").Replace("\\u003c", "<").Replace("\\u003e", ">").Replace("\\u0026", "&");
    }
  }
}
