using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading;
using Microsoft.Win32;

namespace FacadeSetup {
  /// <summary>
  /// Model files that the player already has: from Hugging Face, from another installation of this mod, in the Downloads folder, or in a folder they name.
  /// A file counts when its name (or, in the Hugging Face cache, its checksum as a name), its size and then its SHA-256 are right. The player's file is
  /// only read. It is never moved, changed or deleted: the installation gets a hard link to it, or a copy.
  /// </summary>
  public static class Owned {
    public static string Override;           // tests: look only in this folder ("" = nowhere)
    public static readonly string[] Groups = { "kokoro", "qwen", "qwenLarge", "breeze" };
    sealed class Spot { public string Path; public DateTime Time; }
    static readonly object gate = new object();
    static readonly Dictionary<string, Spot> have = new Dictionary<string, Spot>();           // SHA-256 -> the player's file, checked
    static readonly HashSet<string> looking = new HashSet<string>(); static readonly HashSet<string> refused = new HashSet<string>(StringComparer.OrdinalIgnoreCase); static readonly List<string> said = new List<string>();

    public static bool Has(Download d) { lock (gate) return have.ContainsKey(d.Sha); }
    /// <summary>A file with the right name and size was found and its content is being compared.</summary>
    public static bool Checking(Download d) { lock (gate) return looking.Contains(d.Sha); }
    /// <summary>Files that look right but are not, one sentence each.</summary>
    public static List<string> Refused { get { lock (gate) return said.ToList(); } }
    public static string Where(Download d) { lock (gate) { Spot s; return have.TryGetValue(d.Sha, out s) ? s.Path : null; } }
    public static void Forget() { lock (gate) { have.Clear(); looking.Clear(); refused.Clear(); said.Clear(); } }

    // ------------------------------------------------------------------------------------------------ where to look
    static string Env(string n) { string v = Environment.GetEnvironmentVariable(n); return string.IsNullOrEmpty(v) ? null : Environment.ExpandEnvironmentVariables(v.Trim('"', ' ')); }
    /// <summary>The cache of Hugging Face, as its own programs find it.</summary>
    public static string Hub() {
      string home = Env("HF_HOME") ?? (Env("XDG_CACHE_HOME") != null ? Path.Combine(Env("XDG_CACHE_HOME"), "huggingface") : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), @".cache\huggingface"));
      return Env("HF_HUB_CACHE") ?? Env("HUGGINGFACE_HUB_CACHE") ?? Path.Combine(home, "hub");
    }
    [DllImport("shell32.dll")] static extern int SHGetKnownFolderPath([MarshalAs(UnmanagedType.LPStruct)] Guid id, uint flags, IntPtr token, out IntPtr path);
    static string Downloads() { IntPtr p; if (SHGetKnownFolderPath(new Guid("374DE290-123F-4565-9164-39C4925E467B"), 0, IntPtr.Zero, out p) != 0) return null; try { return Marshal.PtrToStringUni(p); } finally { Marshal.FreeCoTaskMem(p); } }
    static IEnumerable<string> Installations() {
      var l = new List<string>();
      try {
        using (RegistryKey u = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall")) if (u != null)
          foreach (string n in u.GetSubKeyNames()) if (n.StartsWith("FacadeRemastered-")) using (RegistryKey k = u.OpenSubKey(n)) { string d = k.GetValue("InstallLocation") as string; if (!string.IsNullOrEmpty(d)) l.Add(Path.Combine(new Place(d).Voice, "models")); }
      } catch (Exception) { }
      return l;
    }
    /// <summary>The usual places, and how many folders deep to look there.</summary>
    static IEnumerable<Tuple<string, int>> Usual() {
      if (Override != null) { if (Override.Length > 0) yield return Tuple.Create(Override, 6); yield break; }
      foreach (string i in Installations()) yield return Tuple.Create(i, 0);
      string d = Downloads(); if (d != null) yield return Tuple.Create(d, 0);
      yield return Tuple.Create(Hub(), 6);
    }

    /// <summary>Files below a folder. Links to other folders are not followed.</summary>
    static IEnumerable<string> Walk(string dir, int deep) {
      string[] files = new string[0], dirs = files; try { files = Directory.GetFiles(dir); if (deep > 0) dirs = Directory.GetDirectories(dir); } catch (Exception) { }
      foreach (string f in files) yield return f;
      foreach (string x in dirs) if (!Files.IsLink(x)) foreach (string f in Walk(x, deep - 1)) yield return f;
    }
    /// <summary>The length of what is really there: through a link to a file; -1 when it is only a placeholder of a cloud service, or cannot be read.</summary>
    static long Length(string f) {
      try {
        if (((int)File.GetAttributes(f) & 0x441000) != 0) return -1;       // offline, or fetched when it is opened
        if (!Files.IsLink(f)) return new FileInfo(f).Length; using (var s = new FileStream(f, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete)) return s.Length;
      } catch (Exception) { return -1; }
    }

    // ------------------------------------------------------------------------------------------------ looking and checking
    /// <summary>
    /// Looks for every model file of this mod. only: a folder that the player named, instead of the usual places. except: this installation itself.
    /// changed: called when something new is known. Returns how many files were found and are right.
    /// </summary>
    public static int Look(string only, Place except, Action changed, CancellationToken ct) {
      List<Download> want = Groups.SelectMany(Fetch.Group).Where(delegate(Download d) { return !Has(d); }).ToList(); var spots = new List<Tuple<Download, string>>(); string mine = except == null ? null : Path.Combine(except.Voice, "models");
      foreach (var place in !string.IsNullOrEmpty(only) ? new[] { Tuple.Create(only, 6) } : Usual()) foreach (string f in Walk(place.Item1, place.Item2)) {
        ct.ThrowIfCancellationRequested(); if (mine != null && Files.Under(f, mine)) continue;
        string n = Path.GetFileName(f); foreach (Download d in want) if ((n.Equals(d.Name, StringComparison.OrdinalIgnoreCase) || n.Equals(d.Sha, StringComparison.OrdinalIgnoreCase)) && Length(f) == d.Size) spots.Add(Tuple.Create(d, f));
      }
      var marks = new List<string>(); lock (gate) foreach (var s in spots) if (!refused.Contains(s.Item2) && looking.Add(s.Item1.Sha)) marks.Add(s.Item1.Sha);       // another search may be going on
      if (spots.Count > 0) changed(); int good = 0;
      try {
        foreach (var g in spots.GroupBy(delegate(Tuple<Download, string> s) { return s.Item1.Sha; }).OrderBy(delegate(IGrouping<string, Tuple<Download, string>> x) { return x.First().Item1.Size; })) {
          foreach (var s in g) {
            lock (gate) if (refused.Contains(s.Item2)) continue;
            bool right = false; DateTime t = DateTime.MinValue;
            try { t = File.GetLastWriteTimeUtc(s.Item2); right = Files.Hash(s.Item2, null, ct) == s.Item1.Sha; } catch (IOException e) { Log.Write("owned: " + e.Message); } catch (UnauthorizedAccessException e) { Log.Write("owned: " + e.Message); }
            if (right) { lock (gate) have[s.Item1.Sha] = new Spot { Path = s.Item2, Time = t }; good++; Log.Write(s.Item1.Name + " is already on this PC: " + s.Item2); break; }
            Refuse(s.Item1, s.Item2);
          }
          lock (gate) looking.Remove(g.Key); changed();
        }
      } finally { lock (gate) foreach (string m in marks) looking.Remove(m); }
      return good;
    }
    static void Refuse(Download d, string f) { lock (gate) if (refused.Add(f)) said.Add(d.Name + " in " + Path.GetDirectoryName(f) + " has other content than the one that is needed, so it is not used. It stays as it is."); Log.Write("not used, wrong content: " + f); }

    // ------------------------------------------------------------------------------------------------ taking
    static bool SameDrive(string a, string b) { return string.Equals(Path.GetPathRoot(Path.GetFullPath(a)), Path.GetPathRoot(Path.GetFullPath(b)), StringComparison.OrdinalIgnoreCase); }
    /// <summary>
    /// May this file get a second name in the installation? It then takes no room, but both names stand for one file: so not when it is write-protected
    /// (removing would have to take that off), a link itself, or looked after by a cloud service.
    /// </summary>
    public static bool MayLink(string f, string to) { try { return SameDrive(f, to) && (File.GetAttributes(f) & FileAttributes.ReadOnly) == 0 && !Files.IsLink(f) && !Files.IsCloud(f); } catch (Exception) { return false; } }
    /// <summary>Will it need room on the disk?</summary>
    public static bool Links(Download d, string to) { string f = Where(d); return f != null && MayLink(f, to); }

    /// <summary>Gives the installation the player's file. False when there is none, or it is no longer the same; then it is fetched.</summary>
    public static bool Take(Download d, string to, Action<long> got, Action<string> note, CancellationToken ct) {
      while (Checking(d)) { note("Checking " + d.Name + ", which is already on this PC"); if (ct.WaitHandle.WaitOne(300)) ct.ThrowIfCancellationRequested(); }
      Spot s; lock (gate) if (!have.TryGetValue(d.Sha, out s)) return false;
      long done = 0; string tmp = to + ".fr-new";
      try {
        if (Length(s.Path) != d.Size) throw new IOException("it is no longer there");
        bool untouched = File.GetLastWriteTimeUtc(s.Path) == s.Time;
        if (untouched && MayLink(s.Path, to) && Files.HardLink(to, s.Path)) { got(d.Size); Log.Write(d.Name + ": linked to " + s.Path); note(""); return true; }
        note("Copying " + d.Name + " from your files"); string sum;
        using (HashAlgorithm h = Files.Sha()) {
          using (var i = new FileStream(s.Path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete, 1, FileOptions.SequentialScan)) using (var o = new FileStream(tmp, FileMode.Create, FileAccess.Write, FileShare.None, 1)) {
            var b = new byte[1 << 20]; int n; while ((n = i.Read(b, 0, b.Length)) > 0) { ct.ThrowIfCancellationRequested(); h.TransformBlock(b, 0, n, null, 0); o.Write(b, 0, n); done += n; got(n); }
          }
          h.TransformFinalBlock(new byte[0], 0, 0); sum = Files.Hex(h.Hash);
        }
        if (sum != d.Sha) { Refuse(d, s.Path); throw new IOException("its content has changed"); }
        Files.Swap(tmp, to); Log.Write(d.Name + ": copied from " + s.Path); note(""); return true;
      } catch (Exception e) {
        try { Files.Delete(tmp); } catch (Exception) { } got(-done);
        if (e is OperationCanceledException || Files.Full(e)) throw;
        lock (gate) have.Remove(d.Sha); Log.Write(d.Name + " cannot be taken from " + s.Path + ": " + e.Message); note(""); return false;
      }
    }

    // ------------------------------------------------------------------------------------------------ Ollama
    /// <summary>The language models in Ollama's folder, only by reading its lists: Ollama is not started. The same rules as in the launcher (Ollama.cs): no cloud models, no embedders.</summary>
    public static int OllamaModels() {
      string root = Env("OLLAMA_MODELS") ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), @".ollama\models"), lists = Path.Combine(root, "manifests"); int n = 0;
      if (!Directory.Exists(lists)) return 0;
      foreach (string f in Walk(lists, 6)) try {
        object m = Json.Parse(File.ReadAllText(f)); long size = 0; bool weights = false;
        foreach (object l in Json.Arr(m, "layers")) { size += Convert.ToInt64(Json.Get(l, "size")); weights |= Json.Str(l, "mediaType").EndsWith("image.model"); }
        if (!weights || size < 100000000) continue;
        object c = null; try { c = Json.Parse(File.ReadAllText(Path.Combine(root, "blobs", Json.Str(Json.Get(m, "config"), "digest").Replace(':', '-')))); } catch (Exception) { }
        if (Json.Str(c, "remote_host").Length == 0 && !Json.Str(c, "model_family").Contains("bert")) n++;
      } catch (Exception) { }
      return n;
    }
  }
}
