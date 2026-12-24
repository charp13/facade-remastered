using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Threading;

namespace FacadeLauncher {
  /// <summary>The running game: which processes are ours, which belong to another copy.</summary>
  public sealed class GameProcs {
    readonly Paths paths;
    public static bool IgnoreOthers;   // only for the tests, which must work while a real game is running
    readonly string engine, jre;        // where they really are: Windows names a program by its real place, also when a folder on the way is a link to another drive
    public GameProcs(Paths p) { paths = p; engine = Native.RealPath(p.Engine); jre = Native.RealPath(p.Jre); }
    bool Ours(string f) { return string.Equals(f, paths.Engine, StringComparison.OrdinalIgnoreCase) || string.Equals(f, engine, StringComparison.OrdinalIgnoreCase); }
    bool OurJre(string f) { return Under(f, paths.Jre) || Under(f, jre); }

    static bool Under(string file, string dir) { return file.StartsWith(dir.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase); }

    static List<int> Pids(string name, Predicate<string> pathOk) {
      var l = new List<int>();
      foreach (Process p in Process.GetProcessesByName(name)) {
        using (p) { if (pathOk(Native.ImagePath(p.Id))) l.Add(p.Id); }
      }
      return l;
    }

    public List<int> OurEngines() { return Pids("animEngineStarter", Ours); }
    public List<int> OtherEngines() { return IgnoreOthers ? new List<int>() : Pids("animEngineStarter", delegate(string f) { return !Ours(f); }); }
    public List<int> OurJava() {
      var l = Pids("java", OurJre);
      l.AddRange(Pids("javaw", OurJre));
      return l;
    }

    /// <summary>When our engine was started (UTC), or now.</summary>
    public DateTime EngineStart() {
      foreach (int pid in OurEngines()) try { using (var p = Process.GetProcessById(pid)) return p.StartTime.ToUniversalTime(); } catch (Exception) { }
      return DateTime.UtcNow;
    }

    /// <summary>
    /// Ends the engine, its Java and the overlay helper of THIS folder only. The AI helper ends by itself when its Java goes;
    /// the venv's python is never touched because tools may be using it.
    /// </summary>
    public int KillLeftovers() {
      var all = OurEngines();
      all.AddRange(OurJava());
      all.AddRange(Pids("FacadeOverlayHelper", delegate(string f) { return string.Equals(f, paths.OverlayHelper, StringComparison.OrdinalIgnoreCase) || string.Equals(f, Native.RealPath(paths.OverlayHelper), StringComparison.OrdinalIgnoreCase); }));
      foreach (int pid in all) {
        try { using (var p = Process.GetProcessById(pid)) { p.Kill(); p.WaitForExit(5000); } } catch (Exception) { }
      }
      return all.Count;
    }
  }

  /// <summary>The newest transcript, read just far enough for the "last evening" card.</summary>
  public sealed class Evening {
    public string File, When = "", Speaker = "", LastLine = "", Title = "", Ending = "", Epilogue = "";
    public double Minutes;                   // 0 = unknown
    public bool Is, Full;                    // a stageplay at all; with everything that was said (written by the AI helper, also when it lies in the engine's file)
    public DateTime Written;                 // UTC
    public int Lines;

    static bool Ours(FileInfo f) { return f.Name.StartsWith("Facade Remastered", StringComparison.OrdinalIgnoreCase); }

    /// <summary>The engine writes its stageplay in one go when an evening is really over; a silent evening is just a header.</summary>
    public static bool Finished(string dir, DateTime sinceUtc) {
      if (!Directory.Exists(dir)) return false;
      foreach (FileInfo f in new DirectoryInfo(dir).GetFiles("Facade Stageplay*.txt"))
        if (f.LastWriteTimeUtc >= sinceUtc) return true;
      return false;
    }

    public static Evening Newest(string dir, DateTime sinceUtc) {
      if (!Directory.Exists(dir)) return null;
      // an AI evening leaves two files: ours has everything that was said, the 2005 recorder only hears the guest
      FileInfo best = null;
      foreach (FileInfo f in new DirectoryInfo(dir).GetFiles("*.txt")) {
        if (f.LastWriteTimeUtc < sinceUtc) continue;
        if (best == null || Ours(f) && !Ours(best) || Ours(f) == Ours(best) && f.LastWriteTimeUtc > best.LastWriteTimeUtc) best = f;
      }
      if (best == null) return null;
      return Read(best);
    }

    public static Evening Read(FileInfo f) {
      var e = new Evening { File = f.FullName, Written = f.LastWriteTimeUtc, When = f.LastWriteTime.ToString("dddd d MMMM, HH:mm", System.Globalization.CultureInfo.GetCultureInfo("en-GB")) };
      try {
        byte[] raw = System.IO.File.ReadAllBytes(f.FullName);
        string text;
        try { text = new System.Text.UTF8Encoding(false, true).GetString(raw); } catch (Exception) { text = System.Text.Encoding.Default.GetString(raw); }
        // blocks between empty lines: the heading, NAME + speech, (something happens), and EPILOGUE + text at the very end
        string direction = "";
        foreach (string block in text.TrimStart('\uFEFF').Replace("\r", "").Trim().Split(new[] { "\n\n" }, StringSplitOptions.RemoveEmptyEntries)) {
          string b = block.Trim(); if (b.Length == 0) continue;
          string[] l = b.Split('\n'); string rest = string.Join(" ", l, 1, l.Length - 1).Trim(), last = l[l.Length - 1].Trim();
          if (l[0].StartsWith("FACADE ", StringComparison.Ordinal)) { e.Is = true; e.Full |= l[0].StartsWith("FACADE REMASTERED", StringComparison.Ordinal); if (last.Length > 2 && last[0] == '"' && last[last.Length - 1] == '"') e.Title = last.Substring(1, last.Length - 2); }
          else if (l[0].Trim() == "EPILOGUE") e.Epilogue = rest;
          else if (b[0] == '(') direction = b.TrimEnd(')').TrimStart('(').Trim();
          else if (rest.Length > 0 && l[0].Trim() == l[0].Trim().ToUpperInvariant() && l[0].Trim().Length < 24) {
            // the game of 2005 also writes remarks where speech should be: "(unintelligable arguing)"
            string said = ""; for (int i = 1; i < l.Length; i++) if (l[i].Trim().Length > 0 && !System.Text.RegularExpressions.Regex.IsMatch(l[i].Trim(), @"^(\([^()]*\)[\s.]*)+$")) said = l[i].Trim();
            if (said.Length > 0) { e.Lines++; e.Speaker = l[0].Trim(); e.LastLine = said; direction = ""; }
          }
        }
        // our own script always closes with how it ended; in the one of 2005 the last direction is only a direction
        if (e.Full) e.Ending = direction;
      } catch (IOException) { } catch (UnauthorizedAccessException) { }
      return e;
    }

    /// <summary>How long the evening really was, from the AI helper's log ("ending ... after 10.9 min"); 0 = not there.</summary>
    public static double LoggedMinutes(string logs, DateTime sinceUtc) {
      double min = 0;
      if (!Directory.Exists(logs)) return 0;
      foreach (FileInfo f in new DirectoryInfo(logs).GetFiles("facade-llm-*.log")) {
        if (f.LastWriteTimeUtc < sinceUtc) continue;
        try {
          using (var r = new StreamReader(new FileStream(f.FullName, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))) {
            string line;
            while ((line = r.ReadLine()) != null) {
              var m = System.Text.RegularExpressions.Regex.Match(line, @"scene: ending \w+ after (\d+(?:\.\d+)?) min");
              if (m.Success) min = double.Parse(m.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture);
            }
          }
        } catch (IOException) { }
      }
      return min;
    }
  }

  public enum GameEnd { Closed, Cancelled, NoJava, JavaDied, JavaDiedLater, ClosedAtOnce, CouldNotStart }

  public sealed class GameRun {
    readonly Paths paths; readonly GameProcs procs;
    public int JavaWaitMs = 60000, JavaGraceMs = 8000, StartupMs = 150000, SettledMs = 8000, PollMs = 500; public int LingerMs = 20000;        // so long may Java go on after the game was closed
    public Action<string> Say = delegate { };
    public Action Playing = delegate { };    // window up and Java settled: time to minimise
    public Action Moved = delegate { };      // Over or Evenings changed
    public string Error = "";
    public volatile bool Over;               // the evening has ended, the game's own end menu is open
    public int Evenings = 1;                 // "Replay" in that menu starts another one
    public DateTime Since = DateTime.UtcNow; // start of the current evening
    public DateTime Ended;                   // when the last evening was over

    public GameRun(Paths p) { paths = p; procs = new GameProcs(p); }

    public bool Start() {
      try {
        // the engine finds its files through the working directory; ShellExecute is how Explorer (and the old .cmd) starts it
        using (Process.Start(new ProcessStartInfo(paths.Engine) { UseShellExecute = true, WorkingDirectory = paths.GameDir })) { }
        return true;
      } catch (Exception e) { Error = e.Message; return false; }
    }

    /// <summary>Follows the running game until it ends or turns out to be dead. Cancelling while it loads closes it.</summary>
    public GameEnd Watch(bool attach, CancellationToken ct) {
      var sw = Stopwatch.StartNew();
      long javaAt = -1, javaGone = -1, engineAt = -1, begun = 0;
      int misses = 0;
      bool playing = false, first = !attach;
      Since = DateTime.UtcNow; Over = false; Evenings = 1;
      while (true) {
        if (ct.IsCancellationRequested) return GameEnd.Cancelled;
        List<int> eng = procs.OurEngines(), java = procs.OurJava();
        long now = sw.ElapsedMilliseconds;
        if (eng.Count > 0 && engineAt < 0) engineAt = now;
        if (java.Count > 0) {
          if (javaAt < 0) javaAt = now;
          javaGone = -1;
          if (Over) { Over = false; first = true; Evenings++; Since = DateTime.UtcNow; begun = now; Moved(); }   // "Replay" in the game's end menu
        }
        else if (javaAt >= 0 && javaGone < 0) javaGone = now;

        if (eng.Count == 0) {
          if (engineAt < 0 && now < 10000) { ct.WaitHandle.WaitOne(PollMs); continue; }
          if (++misses < 3) { ct.WaitHandle.WaitOne(PollMs); continue; }   // Windows can hide a process for a moment
          if (!attach && !playing) return GameEnd.ClosedAtOnce;
          // give Java and the AI helper a moment to finish writing the transcript
          for (int i = 0; i < LingerMs / 500 && procs.OurJava().Count > 0; i++) Thread.Sleep(500);
          if (procs.OurJava().Count > 0) { Program.Log("the game is gone, its Java stayed: ended"); procs.KillLeftovers(); }       // after a crash; it would keep the AI helper, the voices and their memory
          if (!Over) Ended = DateTime.UtcNow;
          return GameEnd.Closed;
        }
        misses = 0;
        // a window without Java that was there before us is a game in its end menu
        if (attach && javaAt < 0 && !Over && now > 2000) { Over = true; Moved(); }
        if (!attach && javaAt < 0 && now - engineAt > JavaWaitMs) return GameEnd.NoJava;
        if (!Over && javaGone >= 0 && Evening.Finished(paths.Stageplays, Since)) { Over = true; Ended = DateTime.UtcNow; Moved(); }   // the curtain has fallen
        if (!Over && javaGone >= 0 && now - javaGone > JavaGraceMs) return first && now - begun < StartupMs ? GameEnd.JavaDied : GameEnd.JavaDiedLater;
        if (!playing && javaAt >= 0 && javaGone < 0 && now - javaAt > SettledMs && Native.VisibleWindow(eng[0]) != IntPtr.Zero) {
          playing = true; Playing();
        }
        if (!playing) Say(javaAt < 0 ? "Waiting for the story part of the game to start" : "The story part is running, the curtain is going up");
        ct.WaitHandle.WaitOne(PollMs);
      }
    }
  }
}
