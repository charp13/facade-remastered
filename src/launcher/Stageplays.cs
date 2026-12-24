using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace FacadeLauncher {
  /// <summary>One saved evening.</summary>
  public sealed class Play {
    public string File, Name;
    public DateTime Date, Written;      // when the evening ended (from its name; local), when the file was written (UTC)
    public long Size;
    public Evening Text;
    /// <summary>The AI helper's own file, before it was merged into the one of the engine.</summary>
    public bool Ours { get { return Name.StartsWith("Facade Remastered", StringComparison.OrdinalIgnoreCase); } }
    public string Key { get { return Name + "|" + Size; } }
  }

  /// <summary>How the copies in the player's own folder stand.</summary>
  public sealed class Kept {
    public bool On, Gone;               // Gone: the folder was used before and is not there any more
    public bool Refused, Moved;         // Refused: Windows lets nobody it does not know write there; Moved: that was Documents, and the copies are in the user's own folder now
    public string Dir = "", Error;      // Error: a full sentence
    public int New, Waiting;            // Waiting: evenings that are still being written
    public Dictionary<string, string> Files = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);      // name of the evening's file -> its copy
  }

  /// <summary>
  /// The saved evenings (stageplays\*.txt) and their copies in a folder of the player's. Nothing is ever deleted or overwritten here.
  /// An evening of Remastered is written twice: the AI helper writes "Facade Remastered DATE.txt", and as soon as the engine has written its own short
  /// "Facade Stageplay DATE.txt", the text is moved in there (src/llm/facadellm/page.py). Until then the evening is not finished.
  /// </summary>
  public sealed class Stageplays {
    // only tests change these
    public static string Documents = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), LocalData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), Home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
    public static Action<string> Make = delegate(string dir) { Directory.CreateDirectory(dir); };
    /// <summary>Where the original game usually is.</summary>
    public static string[] Homes = new[] { "ProgramFiles(x86)", "ProgramFiles" }.Select(Environment.GetEnvironmentVariable).Where(delegate(string d) { return !string.IsNullOrEmpty(d); }).Select(delegate(string d) { return Path.Combine(d, "Facade"); }).Distinct().ToArray();
    /// <summary>Seconds that page.py waits for the engine's file; how long the merging itself may take; how long after the engine's file ours may still come.</summary>
    public static double WaitS = 245, MergeS = 30, LateS = 8;

    readonly Paths paths; readonly object gate = new object();
    readonly Dictionary<string, Play> read = new Dictionary<string, Play>(StringComparer.OrdinalIgnoreCase);       // files do not change once they are finished
    public Stageplays(Paths p) { paths = p; }

    // ---------------------------------------------------------------- the settings

    public static string DefaultDir { get { return Documents.Length > 0 ? Path.Combine(Documents, "Facade Stageplays") : HomeDir; } }
    /// <summary>Where the copies go when Windows protects Documents ("Controlled folder access"): the user's own folder is not among the protected ones.</summary>
    public static string HomeDir { get { return Path.Combine(Home, "Facade Stageplays"); } }
    public static string Dir(LauncherSettings s) { return s.CopyDir.Length > 0 ? s.CopyDir : s.CopyHome.Length > 0 ? HomeDir : DefaultDir; }
    /// <summary>On by default in an installation, off in the project folder of the developers.</summary>
    public bool On(LauncherSettings s) { return s.KeepCopy.Length > 0 ? s.KeepCopy == "true" : Kit.Here(paths); }

    /// <summary>"Documents\Facade Stageplays" instead of the whole path.</summary>
    public static string Nice(string dir) {
      return Documents.Length > 3 && dir.StartsWith(Documents.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase) ? "Documents" + dir.Substring(Documents.TrimEnd('\\').Length) : dir;
    }

    // ---------------------------------------------------------------- the list

    static readonly Regex Stamp = new Regex(@"\b([A-Z][a-z]{2}) (\d{1,2}) (\d\d) (\d\d) (\d\d) (\d{4})\b");
    static DateTime DateOf(string name, DateTime other) {
      Match m = Stamp.Match(name); DateTime d;
      return m.Success && DateTime.TryParseExact(m.Value, "MMM d HH mm ss yyyy", CultureInfo.InvariantCulture, DateTimeStyles.None, out d) ? d : other;
    }

    /// <summary>Every file, the two of one evening as well.</summary>
    List<Play> Raw() {
      var l = new List<Play>(); var d = new DirectoryInfo(paths.Stageplays); if (!d.Exists) return l;
      foreach (FileInfo f in d.GetFiles("*.txt")) {
        Play p; try {
          if (!read.TryGetValue(f.Name, out p) || p.Size != f.Length || p.Written != f.LastWriteTimeUtc) {
            p = new Play { File = f.FullName, Name = f.Name, Size = f.Length, Written = f.LastWriteTimeUtc, Date = DateOf(f.Name, f.LastWriteTime), Text = Evening.Read(f) };
            read[f.Name] = p;
          }
        } catch (IOException) { continue; }       // merged at this moment
        if (p.Text.Is) l.Add(p);
      }
      return l;
    }

    /// <summary>One per evening, newest first: of two files for the same evening the one with everything that was said.</summary>
    static List<Play> Evenings(List<Play> raw) {
      var gone = new HashSet<Play>();
      foreach (Play x in raw.Where(delegate(Play p) { return p.Ours; }).OrderBy(delegate(Play p) { return p.Date; })) {
        Play ours = x;
        Play twin = raw.Where(delegate(Play p) { double s = (p.Date - ours.Date).TotalSeconds; return !p.Ours && !gone.Contains(p) && s >= -30 && s <= WaitS; }).OrderBy(delegate(Play p) { return Math.Abs((p.Date - ours.Date).TotalSeconds); }).FirstOrDefault();
        if (twin == null) continue;
        if (!twin.Text.Full) gone.Add(twin); else if (twin.Text.Title == ours.Text.Title && twin.Text.Lines == ours.Text.Lines) gone.Add(ours);
      }
      return raw.Where(delegate(Play p) { return !gone.Contains(p); }).OrderByDescending(delegate(Play p) { return p.Date; }).ThenByDescending(delegate(Play p) { return p.Written; }).ToList();
    }

    public List<Play> List() {
      lock (gate) {
        List<Play> l = Evenings(Raw()); Notes n = Notes.Load(paths); bool fresh = false;
        List<KeyValuePair<DateTime, double>> ends = null;
        foreach (Play p in l) {
          double min; if (n.Minutes.TryGetValue(p.Name, out min)) { p.Text.Minutes = min; continue; }
          if (ends == null) ends = Ends();
          foreach (var e in ends) if (Math.Abs((p.Date - e.Key).TotalSeconds) <= 300) { p.Text.Minutes = n.Minutes[p.Name] = e.Value; fresh = true; }
        }
        if (fresh) n.Save(paths);
        return l;
      }
    }

    /// <summary>The launcher has measured this evening; the AI helper's logs are only kept for a while.</summary>
    public void Remember(string name, double minutes) { lock (gate) { Notes n = Notes.Load(paths); if (minutes <= 0 || n.Minutes.ContainsKey(name)) return; n.Minutes[name] = Math.Round(minutes, 1); n.Save(paths); } }

    /// <summary>When evenings ended and after how many minutes, from the logs of the AI helper (an older one kept them beside itself).</summary>
    List<KeyValuePair<DateTime, double>> Ends() {
      var l = new List<KeyValuePair<DateTime, double>>();
      foreach (string dir in new[] { paths.Logs, Path.Combine(paths.Llm, "logs") }) {
        if (!Directory.Exists(dir)) continue;
        foreach (string f in Directory.GetFiles(dir, "facade-llm-*.log")) {
          DateTime begun; Match n = Regex.Match(Path.GetFileName(f), @"(\d{8}-\d{6})");
          if (!n.Success || !DateTime.TryParseExact(n.Value, "yyyyMMdd-HHmmss", CultureInfo.InvariantCulture, DateTimeStyles.None, out begun)) continue;
          try {
            using (var r = new StreamReader(new FileStream(f, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))) {
              string line; while ((line = r.ReadLine()) != null) {
                Match m = Regex.Match(line, @"^(\d\d:\d\d:\d\d)\S* .*scene: ending \w+ after (\d+(?:\.\d+)?) min"); if (!m.Success) continue;
                DateTime end = begun.Date + TimeSpan.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture); if (end < begun) end = end.AddDays(1);
                l.Add(new KeyValuePair<DateTime, double>(end, double.Parse(m.Groups[2].Value, CultureInfo.InvariantCulture)));
              }
            }
          } catch (IOException) { }
        }
      }
      return l;
    }

    // ---------------------------------------------------------------- the copies

    /// <summary>Is this file still being written, or about to be merged with another one?</summary>
    static bool Pending(Play p, List<Play> raw, bool running) {
      DateTime now = DateTime.UtcNow; double age = (now - p.Written).TotalSeconds;
      if (age < -5) return false;                                         // the clock was put back
      if (age < (p.Ours || p.Text.Full ? 1.5 : LateS)) return true;
      if (p.Ours) return age < WaitS && raw.Any(delegate(Play q) { return !q.Ours && q.Written >= p.Written.AddSeconds(-1) && (now - q.Written).TotalSeconds < MergeS; })
        || age < WaitS && running && !raw.Any(delegate(Play q) { return !q.Ours && q.Written >= p.Written.AddSeconds(-1); });
      return age < MergeS && raw.Any(delegate(Play q) { return q.Ours && p.Written >= q.Written.AddSeconds(-1) && (p.Written - q.Written).TotalSeconds < WaitS; });
    }

    /// <summary>
    /// Copies every finished evening that is not in the player's folder yet. Each one is copied once: a copy that the player deletes stays deleted.
    /// When nobody has chosen a folder and Windows protects Documents, the copies go to HomeDir (Moved). A folder the player chose is never replaced.
    /// </summary>
    public Kept Keep(LauncherSettings s, CancellationToken ct) {
      Kept k = Keep(s, Dir(s), ct);
      if (!k.Refused || s.CopyDir.Length > 0 || Same(k.Dir, HomeDir)) return k;
      Kept home = Keep(s, HomeDir, ct); if (home.Error != null) return k;
      Program.Log("copies of the stageplays: Windows protects the documents, they are in the user's own folder now"); home.Moved = true; return home;
    }

    Kept Keep(LauncherSettings s, string dir, CancellationToken ct) {
      lock (gate) {
        var k = new Kept { On = On(s), Dir = dir };
        List<Play> raw = Raw(), all = Evenings(raw); bool running = all.Count > 0 && new GameProcs(paths).OurEngines().Count > 0;
        var writing = new HashSet<Play>(all.Where(delegate(Play p) { return Pending(p, raw, running); })); k.Waiting = writing.Count;
        if (!k.On || !s.Transcripts) return k;
        if (Same(k.Dir, paths.Stageplays)) { k.Error = "The evenings are in this folder already. Choose another one for the copies."; return k; }
        Notes n = Notes.Load(paths); Dictionary<string, string> done = n.Of(k.Dir);
        try {
          if (!Directory.Exists(k.Dir)) {
            if (done.Count > 0) { k.Gone = true; k.Error = Lost(k.Dir); return k; }
            if (all.Count == 0) return k;                                 // it is made with the first evening
            Make(k.Dir);
          }
          foreach (Play p in Enumerable.Reverse(all)) {
            ct.ThrowIfCancellationRequested();
            if (done.ContainsKey(p.Key)) continue;
            if (writing.Contains(p)) continue;
            byte[] text; try { text = File.ReadAllBytes(p.File); } catch (IOException) { k.Waiting++; continue; }       // merged at this moment, or somebody holds it
            bool fresh; done[p.Key] = Path.GetFileName(Copy(text, p.Name, p.Written, k.Dir, out fresh)); if (fresh) k.New++;
          }
        } catch (OperationCanceledException) { throw; }
        catch (Exception e) { k.Error = Why(e, k.Dir); k.Refused = Protected(e, k.Dir); Program.Log("copies of the stageplays: " + e.GetType().Name + " " + e.Message); }
        finally { n.Save(paths); }
        foreach (Play p in all) { string f; if (done.TryGetValue(p.Key, out f)) k.Files[p.Name] = Path.Combine(k.Dir, f); }
        return k;
      }
    }

    /// <summary>The player wants the folder back that has disappeared: everything is copied again.</summary>
    public void Forget(string dir) { lock (gate) { Notes n = Notes.Load(paths); n.Of(dir).Clear(); n.Save(paths); } }

    static bool Same(string a, string b) { try { return string.Equals(Path.GetFullPath(a).TrimEnd('\\'), Path.GetFullPath(b).TrimEnd('\\'), StringComparison.OrdinalIgnoreCase); } catch (Exception) { return false; } }

    /// <summary>Copies a file in one step, under its own name or, when a different file has it, as "name (2)". fresh = false: the same file was there already.</summary>
    static string Copy(byte[] b, string name, DateTime written, string dir, out bool fresh) {
      string stem = Path.GetFileNameWithoutExtension(name), ext = Path.GetExtension(name);
      for (int i = 1; i < 1000; i++) {
        string to = Path.Combine(dir, stem + (i > 1 ? " (" + i + ")" : "") + ext);
        if (File.Exists(to)) { if (!Holds(to, b)) continue; fresh = false; return to; }
        string part = Path.Combine(dir, stem + "." + Guid.NewGuid().ToString("n").Substring(0, 8) + ".part");
        try {
          File.WriteAllBytes(part, b); File.SetLastWriteTimeUtc(part, written);
          try { File.Move(part, to); } catch (IOException) { if (!File.Exists(to)) throw; File.Delete(part); continue; }      // somebody was quicker
          fresh = true; return to;
        } catch (Exception) { try { File.Delete(part); } catch (Exception) { } throw; }
      }
      throw new IOException("There are too many files called " + stem + ".");
    }

    static bool Holds(string file, byte[] b) {
      if (new FileInfo(file).Length != b.Length) return false;
      try { return File.ReadAllBytes(file).SequenceEqual(b); } catch (IOException e) { if (Cloudy(e)) return true; throw; }        // OneDrive has it online only: same name and size
    }
    static int Code(Exception e) { uint h = unchecked((uint)e.HResult); return (h & 0xffff0000u) == 0x80070000u ? (int)(h & 0xffff) : 0; }
    static bool Cloudy(Exception e) { int c = Code(e); return c >= 358 && c <= 404; }

    /// <summary>Windows does not let this program write there. "Controlled folder access" also answers "not found" for a folder or a file that was to be made, although the place is there.</summary>
    public static bool Protected(Exception e, string dir) {
      int c = Code(e); if (e is UnauthorizedAccessException || c == 5) return true;
      if (!(e is FileNotFoundException || e is DirectoryNotFoundException || c == 2 || c == 3)) return false;
      try { return Directory.Exists(dir) || Directory.Exists(Path.GetDirectoryName(dir.TrimEnd('\\'))); } catch (Exception) { return false; }
    }
    static string Lost(string dir) {
      string drive = Path.GetPathRoot(dir); bool here = false; try { here = Directory.Exists(drive); } catch (Exception) { }
      return "The folder “" + Nice(dir) + "”" + (here ? " is not there any more. Choose another one, or make it again." : " cannot be reached. Is drive " + drive.TrimEnd('\\') + " connected?");
    }

    /// <summary>Why nothing could be written there, in a full sentence.</summary>
    public static string Why(Exception e, string dir) {
      int c = Code(e); string where = "“" + Nice(dir) + "”", drive = ""; try { drive = Path.GetPathRoot(dir).TrimEnd('\\'); } catch (ArgumentException) { }
      if (c == 112 || c == 39) return "There is no room left on drive " + drive + ". Make some room, or choose a folder on another drive.";
      if (Cloudy(e)) return "OneDrive does not answer, so nothing can be saved in " + where + ". Start OneDrive, or choose a folder that is only on this PC.";
      if (c == 19) return "Drive " + drive + " is write-protected. Choose another folder.";
      if (e is PathTooLongException || c == 206) return "The path of this folder is too long. Choose a shorter one.";
      if (Protected(e, dir)) return "Windows protects " + where + " from programs it does not know, so nothing can be saved there. Choose another folder.";
      if (e is DirectoryNotFoundException || e is DriveNotFoundException || new[] { 2, 3, 15, 21, 53, 55, 59, 64, 67, 121, 1167, 1231 }.Contains(c)) return Lost(dir);
      if (e is ArgumentException || e is NotSupportedException || c == 123) return "This is not the name of a folder. Choose another one.";
      return "Nothing could be saved in " + where + ": " + e.Message;
    }

    // ---------------------------------------------------------------- older ones

    /// <summary>Folders with stageplays of the original game: its own, and the one where Windows hides what old programs write into "Program Files".</summary>
    public List<string> Sources() {
      var l = new List<string>();
      foreach (string home in new[] { paths.Original, Kit.Source(paths) }.Concat(Homes)) {
        if (string.IsNullOrEmpty(home)) continue;
        try { foreach (string d in new[] { Path.Combine(LocalData, "VirtualStore", Path.GetFullPath(home).Substring(Path.GetPathRoot(home).Length), "stageplays"), Path.Combine(home, "stageplays") })
          if (Directory.Exists(d) && !Same(d, paths.Stageplays) && !l.Any(delegate(string x) { return Same(x, d); })) l.Add(d); } catch (ArgumentException) { }
      }
      return l;
    }

    static string Sum(byte[] b) { int skip = b.Length > 2 && b[0] == 0xef && b[1] == 0xbb && b[2] == 0xbf ? 3 : 0; using (var h = new SHA256Cng()) return Convert.ToBase64String(h.ComputeHash(b, skip, b.Length - skip)); }

    /// <summary>Copies the older stageplays here, each once; the originals stay where they are. Returns what happened in a sentence; bad = it did not work.</summary>
    public string Fetch(CancellationToken ct, out bool bad) {
      lock (gate) {
        bad = false; int news = 0, known = 0; List<string> from = Sources();
        try {
          Directory.CreateDirectory(paths.Stageplays);
          var have = new HashSet<string>(Directory.GetFiles(paths.Stageplays, "*.txt").Select(delegate(string f) { return Sum(File.ReadAllBytes(f)); }));
          foreach (string d in from) foreach (string f in Directory.GetFiles(d, "*.txt")) {
            ct.ThrowIfCancellationRequested();
            if (!Evening.Read(new FileInfo(f)).Is) continue;
            if (!have.Add(Sum(File.ReadAllBytes(f)))) { known++; continue; }
            bool fresh; Copy(File.ReadAllBytes(f), Path.GetFileName(f), File.GetLastWriteTimeUtc(f), paths.Stageplays, out fresh); news++;
          }
        } catch (OperationCanceledException) { throw; }
        catch (Exception e) { bad = true; Program.Log("older stageplays: " + e.GetType().Name + " " + e.Message); return (news > 0 ? Count(news) + " fetched, then it stopped. " : "") + Why(e, paths.Stageplays); }
        if (news > 0) return Count(news) + " fetched." + (known > 0 ? " The others were here already." : "");
        return known > 0 ? "Nothing new: all of them are here already." : "The original game has left none on this PC.";
      }
    }
    static string Count(int n) { return n == 1 ? "One older stageplay was" : n.ToString("N0", CultureInfo.InvariantCulture) + " older stageplays were"; }

    /// <summary>logs/stageplays.json: what was copied where, and how long the evenings were. When it is lost, files that are already there are recognised by their text.</summary>
    sealed class Notes {
      public readonly Dictionary<string, double> Minutes = new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase);
      readonly Dictionary<string, Dictionary<string, string>> copied = new Dictionary<string, Dictionary<string, string>>();
      string was = "";

      /// <summary>The folder only as a checksum: its path contains the player's name.</summary>
      public Dictionary<string, string> Of(string dir) {
        string id = Sum(Encoding.UTF8.GetBytes(dir.TrimEnd('\\').ToLowerInvariant())).Substring(0, 16); Dictionary<string, string> d;
        if (!copied.TryGetValue(id, out d)) copied[id] = d = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        return d;
      }
      static string At(Paths p) { return Path.Combine(p.Logs, "stageplays.json"); }
      public static Notes Load(Paths p) {
        var n = new Notes();
        try {
          if (!File.Exists(At(p))) return n;
          object o = Json.Parse(n.was = File.ReadAllText(At(p), Encoding.UTF8));
          foreach (var kv in Json.Obj(Json.Get(o, "minutes")) ?? new Dictionary<string, object>()) n.Minutes[kv.Key] = Convert.ToDouble(kv.Value, CultureInfo.InvariantCulture);
          foreach (var kv in Json.Obj(Json.Get(o, "copied")) ?? new Dictionary<string, object>()) {
            var d = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase); foreach (var x in Json.Obj(kv.Value) ?? new Dictionary<string, object>()) d[x.Key] = Convert.ToString(x.Value);
            n.copied[kv.Key] = d;
          }
        } catch (Exception e) { Program.Log("stageplays.json: " + e.GetType().Name); }
        return n;
      }
      public void Save(Paths p) {
        string t = Json.Write(new Dictionary<string, object> { { "minutes", Minutes }, { "copied", copied.Where(delegate(KeyValuePair<string, Dictionary<string, string>> k) { return k.Value.Count > 0; }).ToDictionary(delegate(KeyValuePair<string, Dictionary<string, string>> k) { return k.Key; }, delegate(KeyValuePair<string, Dictionary<string, string>> k) { return k.Value; }) } });
        if (t == was || was.Length == 0 && Minutes.Count == 0 && copied.All(delegate(KeyValuePair<string, Dictionary<string, string>> k) { return k.Value.Count == 0; })) return;
        try { Directory.CreateDirectory(p.Logs); string f = At(p), tmp = f + ".tmp"; File.WriteAllText(tmp, t, new UTF8Encoding(false)); if (File.Exists(f)) File.Replace(tmp, f, null); else File.Move(tmp, f); was = t; }
        catch (Exception e) { Program.Log("stageplays.json: " + e.GetType().Name + " " + e.Message); }
      }
    }
  }
}
