using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

namespace FacadeLauncher {
  public enum CheckState { Ok, Info, Warn, Fail, Busy }     // the shared controls (Controls.cs) colour by this
}

namespace FacadeSetup {
  /// <summary>Something the player can understand and act on. Code = exit code of the silent mode.</summary>
  public sealed class SetupException : Exception {
    public readonly int Code; public readonly string Title;
    public SetupException(int code, string title, string message) : base(message) { Code = code; Title = title; }
    public const int Failed = 1, Cancelled = 2, WrongGame = 3, NoRoom = 4, Running = 5, BadPlace = 6;
  }

  public static class Json {
    public static object Parse(string s) { return new JavaScriptSerializer { MaxJsonLength = int.MaxValue }.DeserializeObject(s); }
    public static string Write(object o) { return new JavaScriptSerializer { MaxJsonLength = int.MaxValue }.Serialize(o); }
    public static object Get(object o, string key) { var d = o as Dictionary<string, object>; object v; return d != null && d.TryGetValue(key, out v) ? v : null; }
    public static string Str(object o, string key) { object v = Get(o, key); return v == null ? "" : Convert.ToString(v, CultureInfo.InvariantCulture); }
    public static object[] Arr(object o, string key) { return Get(o, key) as object[] ?? new object[0]; }
    public static string[] Strs(object o, string key) { return Arr(o, key).Select(delegate(object x) { return Convert.ToString(x, CultureInfo.InvariantCulture); }).ToArray(); }
  }

  public static class Res {
    public static Stream Open(string name) {
      Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
      if (s == null) throw new InvalidOperationException("Part of this program is missing: " + name);
      return s;
    }
    public static string Text(string name) { using (var r = new StreamReader(Open(name), Encoding.UTF8)) return r.ReadToEnd(); }
  }

  public static class Log {
    static readonly object gate = new object(); static string file; static readonly StringBuilder early = new StringBuilder();
    public static string FilePath { get { return file; } }
    /// <summary>Lines from before the folder was known are kept and written now.</summary>
    public static void To(string path) {
      lock (gate) {
        if (file == path) return;
        try { Directory.CreateDirectory(Path.GetDirectoryName(path)); File.AppendAllText(path, early.ToString(), new UTF8Encoding(false)); file = path; early.Length = 0; } catch (Exception) { }
      }
    }
    public static void Write(string s) {
      string line = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ", CultureInfo.InvariantCulture) + Clean(s) + Environment.NewLine;
      lock (gate) {
        if (file == null) { early.Append(line); return; }
        try { File.AppendAllText(file, line, new UTF8Encoding(false)); } catch (Exception) { }
      }
    }
    /// <summary>
    /// The log can be posted in a bug report: the names of the Windows user and of the computer are taken out, also where a path is written with double
    /// backslashes (Python), with slashes, or in its short form (PROGRA~1).
    /// </summary>
    public static string Clean(string s) {
      if (hide == null) hide = Hidden(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), Environment.UserName, Environment.MachineName);
      return Clean(s, hide);
    }
    public static string Clean(string s, List<Tuple<string, string>> hidden) { foreach (var h in hidden) s = Swap(s, h.Item1, h.Item2); return s; }
    static List<Tuple<string, string>> hide;
    /// <summary>What is replaced by what, the longest first.</summary>
    public static List<Tuple<string, string>> Hidden(string local, string roaming, string profile, string user, string computer) {
      var l = new List<Tuple<string, string>>();
      foreach (var f in new[] { Tuple.Create(local, "%LOCALAPPDATA%"), Tuple.Create(roaming, "%APPDATA%"), Tuple.Create(profile, "%USERPROFILE%") }) {
        if (f.Item1.Length <= 3) continue;
        foreach (string p in new[] { f.Item1, Files.Short(f.Item1) }.Distinct()) foreach (string w in new[] { p, p.Replace("\\", "\\\\"), p.Replace('\\', '/') }) l.Add(Tuple.Create(w, f.Item2));
      }
      // the folder of the profile keeps its old name when the account is renamed
      foreach (string n in new[] { user, Path.GetFileName(profile), Path.GetFileName(Files.Short(profile)) }.Distinct()) if (n.Length > 2) { l.Add(Tuple.Create("\\" + n, "\\<user>")); l.Add(Tuple.Create("/" + n, "/<user>")); }
      if (computer.Length > 3) l.Add(Tuple.Create(computer, "<computer>"));
      return l.OrderByDescending(delegate(Tuple<string, string> t) { return t.Item1.Length; }).ToList();
    }
    static string Swap(string s, string what, string by) {
      for (int i = 0; (i = s.IndexOf(what, i, StringComparison.OrdinalIgnoreCase)) >= 0; i += by.Length) s = s.Substring(0, i) + by + s.Substring(i + what.Length);
      return s;
    }
  }

  public static class Files {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool MoveFileEx(string a, string b, int flags);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool CreateHardLink(string link, string target, IntPtr sa);

    public static string Hex(byte[] b) { var s = new StringBuilder(b.Length * 2); foreach (byte x in b) s.Append(x.ToString("x2")); return s.ToString(); }
    public static HashAlgorithm Sha() { return new SHA256Cng(); }       // Windows' own, several times faster than the managed one
    public static string Hash(byte[] b) { using (var h = Sha()) return Hex(h.ComputeHash(b)); }
    public static string Hash(string file) { return Hash(file, null, System.Threading.CancellationToken.None); }
    public static string Hash(string file, Action<long> read, System.Threading.CancellationToken ct) {
      FileStream f = null; Patient(delegate { f = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete, 1, FileOptions.SequentialScan); });
      using (f) using (var h = Sha()) {
        var b = new byte[(int)Math.Max(4096, Math.Min(1 << 20, f.Length))]; int n;       // thousands of small files: no large buffer for each
        while ((n = f.Read(b, 0, b.Length)) > 0) { ct.ThrowIfCancellationRequested(); h.TransformBlock(b, 0, n, null, 0); if (read != null) read(n); }
        h.TransformFinalBlock(b, 0, 0); return Hex(h.Hash);
      }
    }

    /// <summary>Virus scanners and search programs hold a new file for a moment: tries again for about four seconds.</summary>
    public static void Patient(Action a) {
      for (int i = 0; ; i++) try { a(); return; } catch (Exception e) { if (i == 9 || !Held(e)) throw; System.Threading.Thread.Sleep(40 << Math.Min(i, 4)); }
    }
    static bool Held(Exception e) { int c = Marshal.GetHRForException(e) & 0xffff; return (e is IOException || e is UnauthorizedAccessException) && (c == 5 || c == 32 || c == 33 || c == 145); }      // no access, in use, locked, folder not empty (yet)

    /// <summary>Puts a finished file in place in one step; the old one is there until the new one is.</summary>
    public static void Swap(string ready, string final) { Swap(ready, final, false); }
    /// <summary>through: only return when it is really on the disk (slow: only for the few files that say what is installed).</summary>
    static void Swap(string ready, string final, bool through) {
      Unlock(final);
      Patient(delegate {
        if (MoveFileEx(ready, final, through ? 1 | 2 | 8 : 1 | 2)) return;
        int c = Marshal.GetLastWin32Error(); throw new IOException(new System.ComponentModel.Win32Exception(c).Message + " (" + final + ")", unchecked((int)0x80070000) | c);
      });
    }
    /// <summary>Takes the write protection off.</summary>
    public static void Unlock(string f) { uint a = GetFileAttributes(f); if (a != 0xffffffff && (a & 1) != 0) try { File.SetAttributes(f, (FileAttributes)a & ~FileAttributes.ReadOnly); } catch (Exception) { } }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern uint GetFileAttributes(string f);
    public static void Write(string file, byte[] data) {
      Directory.CreateDirectory(Path.GetDirectoryName(file)); string t = file + ".fr-new"; Unlock(t);
      Patient(delegate { using (var o = new FileStream(t, FileMode.Create, FileAccess.Write)) { o.Write(data, 0, data.Length); o.Flush(true); } });      // a power cut must not leave a file of zeros
      Swap(t, file, true);
    }
    public static void Write(string file, string text) { Write(file, new UTF8Encoding(false).GetBytes(text)); }
    public static bool HardLink(string link, string target) { return CreateHardLink(link, target, IntPtr.Zero); }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode, Pack = 4)]
    struct FindData { public uint Attributes; public long A, B, C; public uint SizeHigh, SizeLow, Tag, D; [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string Name; [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 14)] public string Dos; }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern IntPtr FindFirstFile(string name, out FindData d);
    [DllImport("kernel32.dll")] static extern bool FindClose(IntPtr h);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern int GetShortPathName(string path, StringBuilder b, int n);
    /// <summary>What kind of special folder or file this is, 0 = an ordinary one.</summary>
    static uint Tag(string path) {
      FindData d; IntPtr h = FindFirstFile(path.TrimEnd('\\'), out d); if (h == new IntPtr(-1)) return 0;
      FindClose(h); return (d.Attributes & 0x400) != 0 ? d.Tag : 0;
    }
    public static bool LinkTag(uint t) { return t == 0xA0000003 || t == 0xA000000C; }
    public static bool CloudTag(uint t) { return (t & 0xFFFF0FFF) == 0x9000001A; }
    /// <summary>A junction or a symbolic link. Folders of OneDrive carry the same attribute, but they are real folders.</summary>
    public static bool IsLink(string path) { return LinkTag(Tag(path)); }
    /// <summary>A folder or file that OneDrive or a similar service looks after.</summary>
    public static bool IsCloud(string path) { return CloudTag(Tag(path)); }
    /// <summary>The short form of a path (C:\PROGRA~1), or the path itself.</summary>
    public static string Short(string path) { var b = new StringBuilder(1024); int n = GetShortPathName(path, b, b.Capacity); return n > 0 && n < b.Capacity ? b.ToString() : path; }

    /// <summary>Deletes a folder of ours with everything in it. A link to another place is removed as a link; what it points to is never touched.</summary>
    public static void DeleteTree(string dir) {
      if (!Directory.Exists(dir)) return;
      if (!IsLink(dir)) {
        foreach (string f in Directory.GetFiles(dir)) Delete(f);
        foreach (string d in Directory.GetDirectories(dir)) DeleteTree(d);
      }
      Unlock(dir); Patient(delegate { Directory.Delete(dir, false); });
    }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern Microsoft.Win32.SafeHandles.SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr sa, uint how, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)] static extern bool SetFileInformationByHandle(Microsoft.Win32.SafeHandles.SafeFileHandle h, int kind, ref uint info, int size);
    /// <summary>
    /// Deletes a write-protected file without taking the protection off (Windows 10 1809 or newer). It may be a second name of a file of the player's,
    /// and the protection belongs to both names.
    /// </summary>
    static bool DeleteName(string f) { using (var h = CreateFile(f, 0x10000, 7, IntPtr.Zero, 3, 0x00200000, IntPtr.Zero)) { uint how = 1 | 2 | 16; return !h.IsInvalid && SetFileInformationByHandle(h, 21, ref how, 4); } }
    public static void Delete(string f) { Delete(f, true); }
    public static void Delete(string f, bool patient) { if (!File.Exists(f) || (GetFileAttributes(f) & 1) != 0 && DeleteName(f)) return; Unlock(f); if (patient) Patient(delegate { File.Delete(f); }); else File.Delete(f); }
    public static bool Under(string file, string dir) { return file.StartsWith(dir.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase); }
    public static long FreeOverride = -1;       // tests: --free BYTES
    public static long Free(string path) { if (FreeOverride >= 0) return FreeOverride; try { return new DriveInfo(Path.GetPathRoot(Path.GetFullPath(path))).AvailableFreeSpace; } catch (Exception) { return -1; } }

    /// <summary>Is a full disk (or a used-up quota) behind this error?</summary>
    public static bool Full(Exception e) {
      for (; e != null; e = e.InnerException) { int c = Marshal.GetHRForException(e) & 0xffff; if (e is IOException && (c == 112 || c == 39 || c == 1295)) return true; }
      return false;
    }

    public static string Size(long bytes) {
      if (bytes < 1000000) return "less than 1 MB";
      double mb = bytes / 1e6;
      return mb < 1000 ? mb.ToString(mb < 10 ? "0.0" : "0", CultureInfo.InvariantCulture) + " MB" : (mb / 1000).ToString("0.0", CultureInfo.InvariantCulture) + " GB";
    }
  }

  /// <summary>Where everything lies in an installation. The layout is the one the game and the launcher expect.</summary>
  public sealed class Place {
    public readonly string Root;
    public Place(string root) { Root = Path.GetFullPath(root).TrimEnd('\\'); if (Root.EndsWith(":")) Root += "\\"; }      // "C:" alone would mean the current folder of that drive
    public string P(string rel) { return Path.Combine(Root, rel.Replace('/', '\\')); }
    public string Setup { get { return P(@"util\setup"); } }
    public string Exe { get { return P(@"util\setup\setup.exe"); } }
    public string State { get { return P(@"util\setup\installed.json"); } }
    public string StateCopy { get { return P(@"util\setup\installed.copy.json"); } }
    public string Cache { get { return P(@"util\setup\downloads"); } }
    public string Launcher { get { return P("Facade Remastered.exe"); } }
    public string Game { get { return P(@"util\sources\facade"); } }
    public string Settings { get { return P(@"util\mod\facademod.properties"); } }
    public string Llm { get { return P(@"util\mod\llm"); } }
    public string Voice { get { return P(@"util\mod\llm\voice"); } }
    public string AiPython { get { return P(@"util\mod\llm\venv\Scripts"); } }          // the paths the game (ModLlmBridge) and the launcher look at
    public string VoicePython { get { return P(@"util\mod\llm\voice\venv\Scripts"); } }
    /// <summary>What belongs to the player. Never changed by an update, and only removed when they say so.</summary>
    public static readonly string[] Personal = { @"stageplays", @"util\mod\scripts", @"util\mod\llm\data\story_cards_written", @"util\mod\facademod.properties", @"util\mod\launcher.properties" };
  }
}
