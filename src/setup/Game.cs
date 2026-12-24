using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Runtime.InteropServices;
using System.Runtime.ExceptionServices;
using System.Runtime.InteropServices.ComTypes;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

namespace FacadeSetup {
  public enum GameState { Ok, Missing, Incomplete, Unfinished, Modded, Older, Unknown, Unreadable }

  /// <summary>One copy of the game on this computer and what is known about it.</summary>
  public sealed class GameFolder {
    public string Root = ""; public GameState State = GameState.Missing; public List<string> Wrong = new List<string>();
    public bool Ok { get { return State == GameState.Ok; } }

    public string Sentence() {
      switch (State) {
        case GameState.Ok: return "Façade 1.1, complete and unchanged.";
        case GameState.Modded: return "This copy has already been changed by a mod. Please choose an untouched one: a fresh installation of the game.";
        case GameState.Incomplete: return (Wrong.Count == 1 ? "One file is missing or damaged: " : Wrong.Count + " files are missing or damaged, for example ") + Wrong[0] + ". Install the game again, then come back.";
        case GameState.Unfinished: return "The game's own setup did not finish: its speech is still packed. Uninstall the game, install it again and let its setup run to the end. That can take up to 30 minutes, also when it seems to stand still.";
        case GameState.Older: return "This is version 1.0 of Façade. The mod needs version 1.1, which the makers' page offers today (FacadeInstaller1.1b.exe).";
        case GameState.Unknown: return "This is Façade, but not the version this mod was made for (1.1 for Windows, English).";
        case GameState.Unreadable: return "This is Façade, but Windows does not let this program read its files. Close the game and other programs that may use it, then look again.";
        default: return "Façade is not in this folder.";
      }
    }

    /// <summary>Sha "-" = speech. The game's setup unpacks it on every computer anew, so it is only checked for being complete sound of about the right length.</summary>
    public sealed class Entry {
      public string Rel, Sha; public long Size;
      public bool Speech { get { return Sha == "-"; } }
      public bool Length(long n) { return Speech ? Math.Abs(n - Size) <= 8192 && n > 44 : n == Size; }
      public bool Same(string file, CancellationToken ct) {
        var f = new FileInfo(file); if (!f.Exists || !Length(f.Length)) return false;
        if (!Speech) return Files.Hash(file, null, ct) == Sha;
        using (FileStream s = f.OpenRead()) { var b = new byte[4]; return s.Read(b, 0, 4) == 4 && b[0] == 'R' && b[1] == 'I' && b[2] == 'F' && b[3] == 'F'; }
      }
    }
    const string OldEngine = "9a76cf5167a58f3d";      // animEngineDLL.dll of version 1.0
    static List<Entry> list;
    /// <summary>Every file of the unmodified game that is needed: SHA-256, size, path.</summary>
    public static List<Entry> List {
      get {
        if (list != null) return list;
        var l = new List<Entry>();
        using (var r = new StreamReader(new GZipStream(Res.Open("game-files.gz"), CompressionMode.Decompress), Encoding.UTF8))
          for (string s; (s = r.ReadLine()) != null; ) { string[] p = s.Split(new[] { ' ' }, 3); if (p.Length == 3) l.Add(new Entry { Sha = p[0], Size = long.Parse(p[1]), Rel = p[2] }); }
        return list = l;
      }
    }
    public static long Bytes { get { return List.Sum(delegate(Entry e) { return e.Size; }); } }
    static readonly string[] Key = { @"util\sources\facade\animEngineDLL.dll", @"util\sources\facade\animEngineStarter.exe", @"util\sources\facade\nativeaniminterface.dll", @"util\classes\facade\Main.class", @"util\j2re1.4.2_06\bin\java.exe" };

    /// <summary>Quick look: the most important files by content, all others by size. While copying, every file is compared by content.</summary>
    public static GameFolder Look(string root) {
      var g = new GameFolder { Root = root };
      if (!File.Exists(Path.Combine(root, Key[0]))) return g;
      Dictionary<string, Entry> all = List.ToDictionary(delegate(Entry e) { return e.Rel; }, StringComparer.OrdinalIgnoreCase);
      try {
        string dll = Files.Hash(Path.Combine(root, Key[0]));
        if (dll == Patches.EngineAfter || Directory.Exists(Path.Combine(root, @"util\mod")) || File.Exists(Path.Combine(root, @"util\sources\facade\Sounds\.mod-owned"))) { g.State = GameState.Modded; return g; }
        if (dll != all[Key[0]].Sha) { g.State = dll.StartsWith(OldEngine) ? GameState.Older : GameState.Unknown; return g; }
        string first = Path.Combine(root, @"util\sources\facade\Sounds\grace\01"); if (Directory.Exists(first) && Directory.EnumerateFiles(first, "*.spk").Any()) { g.State = GameState.Unfinished; return g; }
        foreach (string k in Key) { string f = Path.Combine(root, k); if (!File.Exists(f) || Files.Hash(f) != all[k].Sha) g.Wrong.Add(Path.GetFileName(k)); }
        foreach (var dir in List.GroupBy(delegate(Entry e) { return Path.GetDirectoryName(e.Rel); })) {
          var have = new Dictionary<string, long>(StringComparer.OrdinalIgnoreCase); var di = new DirectoryInfo(Path.Combine(root, dir.Key));
          if (di.Exists) foreach (FileInfo f in di.GetFiles()) have[f.Name] = f.Length;
          foreach (Entry e in dir) { long n; if (!have.TryGetValue(Path.GetFileName(e.Rel), out n) || !e.Length(n)) g.Wrong.Add(e.Rel); }
        }
      } catch (UnauthorizedAccessException e) { Log.Write("game: " + e.Message); g.State = GameState.Unreadable; return g; }
      catch (IOException e) { Log.Write("game: " + e.Message); g.State = GameState.Unreadable; return g; }
      g.State = g.Wrong.Count == 0 ? GameState.Ok : GameState.Incomplete;
      return g;
    }

    /// <summary>The player may point at the game folder, at a folder in it, or at one around it.</summary>
    public static string RootNear(string dir) {
      if (string.IsNullOrEmpty(dir)) return null;
      try {
        string d = Path.GetFullPath(dir);
        for (int i = 0; i < 5 && d != null; i++, d = Path.GetDirectoryName(d)) if (File.Exists(Path.Combine(d, Key[0]))) return d;
        var next = new List<string> { Path.GetFullPath(dir) };
        for (int depth = 0; depth < 2; depth++) {
          next = next.SelectMany(delegate(string x) { try { return Directory.GetDirectories(x).Take(200); } catch (Exception) { return Enumerable.Empty<string>(); } }).ToList();
          foreach (string x in next) if (File.Exists(Path.Combine(x, Key[0]))) return x;
        }
      } catch (Exception) { }
      return null;
    }

    public static string FindOverride;       // tests: look only here ("" = nowhere)

    /// <summary>Looks at the usual places, the uninstall list and the shortcuts. The best copy first; never changes anything.</summary>
    public static GameFolder Find() {
      if (FindOverride != null) return FindOverride.Length == 0 ? new GameFolder() : Look(RootNear(FindOverride) ?? FindOverride);
      GameFolder best = new GameFolder(); var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
      foreach (string c in Places()) {
        string r = RootNear(c); if (r == null || !seen.Add(r)) continue;
        GameFolder g = Look(r); Log.Write("game at " + r + ": " + g.State);
        if (g.Ok) return g;
        if (best.State == GameState.Missing) best = g;
      }
      return best;
    }

    // Windows Installer knows where the game's own setup put it (InstallLocation in the list of programs is empty)
    [DllImport("msi.dll", CharSet = CharSet.Unicode)] static extern int MsiGetComponentPathW(string product, string component, StringBuilder path, ref int size);
    static string FromMsi(string product) {
      try { var b = new StringBuilder(1024); int n = b.Capacity; int r = MsiGetComponentPathW(product, "{5F93B582-B6DF-45BF-ADE4-BA55212839D2}", b, ref n); return r == 3 && b.Length > 3 ? Path.GetDirectoryName(b.ToString()) : null; }
      catch (Exception) { return null; }
    }

    static IEnumerable<string> Places() {
      string msi = FromMsi("{24E34264-D483-477C-A9A0-4E53F69834CF}"); if (msi != null) yield return msi;
      var roots = new List<string>();
      foreach (string v in new[] { "ProgramFiles(x86)", "ProgramFiles", "ProgramW6432" }) roots.Add(Environment.GetEnvironmentVariable(v));
      foreach (DriveInfo d in DriveInfo.GetDrives()) { bool ok = false; try { ok = d.DriveType == DriveType.Fixed && d.IsReady; } catch (Exception) { } if (ok) { roots.Add(d.Name); roots.Add(Path.Combine(d.Name, "Games")); roots.Add(Path.Combine(d.Name, "Program Files (x86)")); } }
      foreach (string r in roots) if (!string.IsNullOrEmpty(r)) foreach (string n in new[] { "Facade", "Façade" }) { string p = Path.Combine(r, n); if (Directory.Exists(p)) yield return p; }
      foreach (string p in FromRegistry()) yield return p;
      foreach (string p in FromShortcuts(null)) yield return p;
    }

    static bool Named(string s) { return s != null && (s.IndexOf("Facade", StringComparison.OrdinalIgnoreCase) >= 0 || s.IndexOf("Façade", StringComparison.OrdinalIgnoreCase) >= 0); }

    static List<string> FromRegistry() {
      var l = new List<string>();
      foreach (RegistryHive h in new[] { RegistryHive.LocalMachine, RegistryHive.CurrentUser })
        foreach (RegistryView v in new[] { RegistryView.Registry32, RegistryView.Registry64 }) try {
          using (RegistryKey b = RegistryKey.OpenBaseKey(h, v)) using (RegistryKey u = b.OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")) {
            if (u == null) continue;
            foreach (string n in u.GetSubKeyNames()) using (RegistryKey k = u.OpenSubKey(n)) {
              if (k == null || !Named(n) && !Named(k.GetValue("DisplayName") as string)) continue;
              // the game's own setup leaves InstallLocation empty, and its UninstallString only starts Windows Installer
              string msi = n.StartsWith("{") ? FromMsi(n) : null; if (msi != null) l.Add(msi);
              foreach (string f in new[] { "InstallLocation", "DisplayIcon", "UninstallString" }) { string s = (k.GetValue(f) as string ?? "").Trim('"', ' '); if (s.Length > 3) l.Add(f == "InstallLocation" ? s : Dir(s)); }
            }
          }
        } catch (Exception) { }
      string windows = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
      return l.Where(delegate(string d) { return !string.IsNullOrEmpty(d) && !Files.Under(d + "\\", windows); }).ToList();       // MsiExec.exe, icons in Windows\Installer
    }
    static string Dir(string s) { try { int e = s.IndexOf(".exe", StringComparison.OrdinalIgnoreCase); return Path.GetDirectoryName(e > 0 ? s.Substring(0, e + 4).Trim('"') : s); } catch (Exception) { return null; } }

    /// <summary>only: look in this folder instead (tests).</summary>
    static List<string> FromShortcuts(string only) {
      var l = new List<string>();
      if (only != null) { foreach (string x in Directory.GetFiles(only, "*.lnk")) if (Named(Path.GetFileName(x))) l.Add(Shortcut.Folder(x)); return l; }
      foreach (Environment.SpecialFolder f in new[] { Environment.SpecialFolder.DesktopDirectory, Environment.SpecialFolder.CommonDesktopDirectory, Environment.SpecialFolder.StartMenu, Environment.SpecialFolder.CommonStartMenu })
        try { foreach (string x in Directory.GetFiles(Environment.GetFolderPath(f), "*.lnk", f == Environment.SpecialFolder.DesktopDirectory || f == Environment.SpecialFolder.CommonDesktopDirectory ? SearchOption.TopDirectoryOnly : SearchOption.AllDirectories)) if (Named(Path.GetFileName(x))) { string t = Shortcut.Folder(x); if (t != null) l.Add(t); } } catch (Exception) { }
      return l;
    }

    static readonly ParallelOptions Some = new ParallelOptions { MaxDegreeOfParallelism = Math.Max(2, Math.Min(6, Environment.ProcessorCount)) };
    /// <summary>Does something for many files, several at a time. The first error ends it and is thrown as it was.</summary>
    static void Each(List<Entry> l, CancellationToken ct, Action<Entry> a) {
      Exception first = null;
      Parallel.ForEach(l, Some, delegate(Entry e, ParallelLoopState loop) {
        try { ct.ThrowIfCancellationRequested(); a(e); } catch (Exception x) { lock (l) if (first == null || first is OperationCanceledException) first = x; loop.Stop(); }
      });
      if (first != null) ExceptionDispatchInfo.Capture(first).Throw();
    }

    /// <summary>The files of the game that are missing in an installation or are not what they should be. All are compared by content, also after a stop.</summary>
    public static List<Entry> Todo(Place at, Action<long> fine, CancellationToken ct) {
      var todo = new List<Entry>(); var after = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { Patches.EngineFile.Replace('/', '\\') };
      foreach (string s in Patches.Made.Keys) after.Add(s.Replace('/', '\\'));
      Each(List, ct, delegate(Entry e) { string to = at.P(e.Rel); if (File.Exists(to) && (after.Contains(e.Rel) ? Fine(e, to) : e.Same(to, ct))) fine(e.Size); else lock (todo) todo.Add(e); });
      return todo;
    }
    /// <summary>How many bytes of the game an installation already has, by size only.</summary>
    public static long Present(Place at) {
      if (!Directory.Exists(at.Game)) return 0; long n = 0;
      foreach (var dir in List.GroupBy(delegate(Entry e) { return Path.GetDirectoryName(e.Rel); })) {
        var di = new DirectoryInfo(at.P(dir.Key)); if (!di.Exists) continue;
        var have = new HashSet<string>(di.EnumerateFiles().Select(delegate(FileInfo f) { return f.Name; }), StringComparer.OrdinalIgnoreCase);
        n += dir.Where(delegate(Entry e) { return have.Contains(Path.GetFileName(e.Rel)); }).Sum(delegate(Entry e) { return e.Size; });
      }
      return n;
    }

    /// <summary>Copies these files and compares every one with the list on the way.</summary>
    public void CopyTo(Place at, List<Entry> todo, Action<long, string> done, CancellationToken ct) {
      foreach (string d in todo.Select(delegate(Entry e) { return Path.GetDirectoryName(at.P(e.Rel)); }).Distinct(StringComparer.OrdinalIgnoreCase)) Directory.CreateDirectory(d);
      copied = 0; Each(todo, ct, delegate(Entry e) { CopyOne(e, at.P(e.Rel)); done(e.Size, e.Rel); });
    }
    public static long FullAfter = -1; long copied;        // tests: --full-after BYTES, then every write fails the way Windows says "the disk is full"
    static bool Fine(Entry e, string file) {
      string h = Files.Hash(file), want; if (h == e.Sha) return true;
      if (string.Equals(e.Rel, Patches.EngineFile.Replace('/', '\\'), StringComparison.OrdinalIgnoreCase)) return h == Patches.EngineAfter;
      return Patches.Made.TryGetValue(e.Rel.Replace('\\', '/'), out want) && h == want;
    }

    [DllImport("kernel32.dll", SetLastError = true)] static extern bool SetFileTime(SafeFileHandle h, IntPtr created, IntPtr read, ref long written);
    [ThreadStatic] static byte[] buffer;
    void CopyOne(Entry e, string to) {
      string from = Path.Combine(Root, e.Rel), tmp = to + ".fr-new"; byte[] b = buffer ?? (buffer = new byte[1 << 18]); long all = 0; bool sound = false;
      using (HashAlgorithm h = Files.Sha()) {
        using (var i = new FileStream(from, FileMode.Open, FileAccess.Read, FileShare.ReadWrite, 1, FileOptions.SequentialScan)) {
          FileStream o = null; if (File.Exists(tmp)) Files.Unlock(tmp); Files.Patient(delegate { o = new FileStream(tmp, FileMode.Create, FileAccess.Write, FileShare.None, 1); });
          using (o) {
            int n; while ((n = i.Read(b, 0, b.Length)) > 0) {
              if (all == 0) sound = n > 3 && b[0] == 'R' && b[1] == 'I' && b[2] == 'F' && b[3] == 'F';
              if (FullAfter >= 0 && Interlocked.Add(ref copied, n) > FullAfter) throw new IOException("There is not enough space on the disk.", unchecked((int)0x80070070));
              h.TransformBlock(b, 0, n, null, 0); o.Write(b, 0, n); all += n;
            }
            long time = File.GetLastWriteTimeUtc(from).ToFileTimeUtc(); SetFileTime(o.SafeFileHandle, IntPtr.Zero, IntPtr.Zero, ref time);
          }
        }
        h.TransformFinalBlock(b, 0, 0);
        if (e.Speech ? !sound || !e.Length(all) : Files.Hex(h.Hash) != e.Sha) { Files.Delete(tmp); throw new SetupException(SetupException.WrongGame, "A file of the game is damaged", e.Rel + " is not what it should be. Install the original game again, then come back. Nothing in it was changed."); }
      }
      Files.Swap(tmp, to);
    }
  }

  /// <summary>Windows shortcuts, with names and folders in any alphabet.</summary>
  public static class Shortcut {
    [ComImport, Guid("00021401-0000-0000-C000-000000000046")] class ShellLink { }
    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")]
    interface IShellLinkW {
      void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder f, int n, IntPtr fd, int flags);
      void GetIDList(out IntPtr p); void SetIDList(IntPtr p);
      void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n); void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string s);
      void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n); void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string s);
      void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n); void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string s);
      void GetHotkey(out short k); void SetHotkey(short k); void GetShowCmd(out int c); void SetShowCmd(int c);
      void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int n, out int i); void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string s, int i);
      void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string s, int r); void Resolve(IntPtr h, int f); void SetPath([MarshalAs(UnmanagedType.LPWStr)] string s);
    }

    public static void Make(string file, string exe, string about) {
      var l = (IShellLinkW)new ShellLink(); l.SetPath(exe); l.SetWorkingDirectory(Path.GetDirectoryName(exe)); l.SetDescription(about); l.SetIconLocation(exe, 0);
      Directory.CreateDirectory(Path.GetDirectoryName(file)); ((IPersistFile)l).Save(file, true); Marshal.FinalReleaseComObject(l);
    }
    static List<string> Ours() {
      var l = new List<string>();
      foreach (Environment.SpecialFolder f in new[] { Environment.SpecialFolder.Programs, Environment.SpecialFolder.DesktopDirectory }) try { l.AddRange(Directory.GetFiles(Environment.GetFolderPath(f), "Fa*Remastered*.lnk")); } catch (Exception) { }
      return l;
    }
    /// <summary>The shortcuts in the start menu and on the desktop that lead to this program.</summary>
    public static List<string> To(string exe) { return Ours().Where(delegate(string x) { return string.Equals(Target(x), exe, StringComparison.OrdinalIgnoreCase); }).ToList(); }
    /// <summary>The programs that shortcuts with our name lead to.</summary>
    public static List<string> Targets() { return Ours().Select(Target).Where(delegate(string t) { return !string.IsNullOrEmpty(t) && t.EndsWith(".exe", StringComparison.OrdinalIgnoreCase); }).ToList(); }
    static string Read(string file, bool folder) {
      try {
        var l = (IShellLinkW)new ShellLink(); ((IPersistFile)l).Load(file, 0); var b = new StringBuilder(1024);
        if (folder) l.GetWorkingDirectory(b, b.Capacity); string d = b.ToString(); b.Length = 0; l.GetPath(b, b.Capacity, IntPtr.Zero, 4); Marshal.FinalReleaseComObject(l);
        return folder ? d.Length > 0 ? d : b.Length > 0 ? Path.GetDirectoryName(b.ToString()) : null : b.ToString();
      } catch (Exception) { return null; }
    }
    public static string Folder(string file) { return Read(file, true); }
    public static string Target(string file) { return Read(file, false); }
  }
}
