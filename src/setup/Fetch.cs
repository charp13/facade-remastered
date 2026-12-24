using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Runtime.ExceptionServices;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;

namespace FacadeSetup {
  public sealed class Download {
    public string Url, Sha; public long Size;
    public string Name { get { return Uri.UnescapeDataString(Url.Substring(Url.LastIndexOf('/') + 1)); } }
    public string Host { get { return new Uri(Url).Host; } }
  }

  /// <summary>
  /// The list of everything that is fetched (downloads.json): fixed versions, each with its size and SHA-256. A file only gets its final name when
  /// both are right. A stopped download goes on where it was.
  /// </summary>
  public static class Fetch {
    static object all;
    static object All { get { return all ?? (all = Json.Parse(Res.Text("downloads.json"))); } }
    public static List<Download> Group(string id) { return Json.Arr(All, id).Select(delegate(object o) { return new Download { Url = Json.Str(o, "url"), Sha = Json.Str(o, "sha256"), Size = Convert.ToInt64(Json.Get(o, "size")) }; }).ToList(); }

    /// <summary>Tests: another list, with small files.</summary>
    public static void UseList(string json) { all = Json.Parse(json); }
    public static string Mirror;           // tests: http://127.0.0.1:port/ instead of the real addresses
    public static string Local;            // a folder with files that were downloaded before
    public static int Patience = 8, FirstWait = 2;      // tries in a row without a single new byte; seconds before the second one

    /// <summary>The proxy that is set in Windows is used anyway; in a company it may ask who is there.</summary>
    static Fetch() { try { IWebProxy p = WebRequest.DefaultWebProxy; if (p != null) p.Credentials = CredentialCache.DefaultNetworkCredentials; } catch (Exception) { } }

    /// <summary>
    /// got: new bytes since the last call (negative when a damaged file starts again); note: what is going on, or "" when all is well.
    /// </summary>
    public static void Get(Download d, string file, Action<long> got, Action<string> note, CancellationToken ct) {
      if (File.Exists(file)) {        // from last time, or something is wrong with it
        if (new FileInfo(file).Length == d.Size) { note("Checking " + d.Name); long read = 0; if (Files.Hash(file, delegate(long n) { read += n; got(n); }, ct) == d.Sha) { note(""); return; } got(-read); }
        Log.Write(d.Name + " is damaged, fetching it again"); Files.Delete(file);
      }
      Directory.CreateDirectory(Path.GetDirectoryName(file));
      string part = file + ".part";
      if (Local != null) {
        string have = Path.Combine(Local, d.Name);
        if (File.Exists(have) && new FileInfo(have).Length == d.Size) {
          note("Checking " + d.Name);
          if (Files.Hash(have, got, ct) == d.Sha) {
            note(""); if (Owned.MayLink(have, file) && Files.HardLink(file, have)) return;
            Files.Delete(part); File.Copy(have, part, true); Files.Swap(part, file); return;
          }
          got(-d.Size); Log.Write(d.Name + " in the local folder is another version");
        }
      }
      if (Owned.Take(d, file, got, note, ct)) { Files.Delete(part); return; }
      for (int round = 0; ; round++) {
        Pull(d, part, got, note, ct);
        note("Checking " + d.Name);
        if (Files.Hash(part, null, ct) == d.Sha) { note(""); Files.Swap(part, file); return; }
        Log.Write("checksum mismatch: " + d.Url); Files.Delete(part); got(-d.Size);
        if (round == 1) throw new SetupException(SetupException.Failed, "A download arrived damaged twice", d.Name + " from " + d.Host + " does not have the expected content. Try again later. Nothing of it was used.");
      }
    }

    static void Pull(Download d, string part, Action<long> got, Action<string> note, CancellationToken ct) {
      long have = File.Exists(part) ? new FileInfo(part).Length : 0;
      if (have > d.Size) { Files.Delete(part); have = 0; }
      if (have > 0) got(have);
      int bad = 0; Exception last = null;
      while (have < d.Size) {
        ct.ThrowIfCancellationRequested();
        if (bad > 0) {
          if (bad >= Patience) throw new SetupException(SetupException.Failed, "The download stopped", d.Name + " could not be fetched from " + d.Host + " (" + Reason(last) + "). What is already here is kept: “Try again” goes on from there.");
          int wait = Math.Min(30, FirstWait << Math.Min(bad - 1, 4));
          for (int s = wait; s > 0; s--) { note("No connection to " + d.Host + ", next try in " + s + " s"); if (ct.WaitHandle.WaitOne(1000)) ct.ThrowIfCancellationRequested(); }
        }
        long before = have;
        try {
          HttpWebRequest q = (HttpWebRequest)WebRequest.Create(Mirror == null ? d.Url : Mirror.TrimEnd('/') + "/" + Uri.EscapeDataString(d.Name));
          q.UserAgent = "facade-remastered-setup"; q.Timeout = 30000; q.ReadWriteTimeout = 30000; q.AllowAutoRedirect = true; q.MaximumAutomaticRedirections = 10;
          if (have > 0) q.AddRange(have);
          using (ct.Register(q.Abort)) using (var r = (HttpWebResponse)q.GetResponse()) {
            // the page of a hotel's network or of a filter comes with "200 OK" as well: only a file of the right size is let in
            long whole = r.StatusCode == HttpStatusCode.PartialContent ? Whole(r.Headers["Content-Range"]) : r.ContentLength;
            if (whole >= 0 ? whole != d.Size : (r.ContentType ?? "").StartsWith("text/html", StringComparison.OrdinalIgnoreCase)) throw new IOException("something else came instead of the file; a network that wants a login first, or a filter, can do that");
            if (have > 0 && r.StatusCode != HttpStatusCode.PartialContent) { got(-have); have = before = 0; }     // the server starts at the beginning
            using (Stream i = r.GetResponseStream()) using (var o = new FileStream(part, have > 0 ? FileMode.Append : FileMode.Create, FileAccess.Write, FileShare.Read, 1 << 16)) {
              note(""); var b = new byte[1 << 17]; int n;
              while (have < d.Size && (n = i.Read(b, 0, (int)Math.Min(b.Length, d.Size - have))) > 0) { o.Write(b, 0, n); have += n; got(n); bad = 0; ct.ThrowIfCancellationRequested(); }
            }
          }
          if (have == before) { bad++; last = new IOException("the connection was closed"); }
        } catch (OperationCanceledException) { throw; }
        catch (Exception e) {
          ct.ThrowIfCancellationRequested(); if (Files.Full(e)) throw;
          var w = e as WebException; var h = w == null ? null : w.Response as HttpWebResponse;
          if (h != null) {
            int c = (int)h.StatusCode; h.Close();
            if (c == 416) { Files.Delete(part); got(-have); have = 0; }
            else if (c == 404 || c == 410) throw new SetupException(SetupException.Failed, "A download is no longer there", d.Name + " cannot be fetched from " + d.Host + " (error " + c + "). Look for a newer version of this installer.");
            else if (c == 401 || c == 403 || c == 407) throw new SetupException(SetupException.Failed, "A download was refused", (c == 407 ? "The proxy of this network" : d.Host + ", or a filter in this network,") + " did not let " + d.Name + " through (error " + c + "). Try again later or from another network. What is done stays done.");
          }
          last = e; bad++; Log.Write("download " + d.Name + " at " + have + ": " + e.Message);
        }
      }
    }
    static long Whole(string range) { long n; int i = range == null ? -1 : range.LastIndexOf('/'); return i >= 0 && long.TryParse(range.Substring(i + 1), out n) ? n : -1; }
    static string Reason(Exception e) { var w = e as WebException; return e == null ? "no answer" : w != null && w.Status == WebExceptionStatus.NameResolutionFailure ? "no internet connection" : w != null && w.Status == WebExceptionStatus.Timeout ? "no answer" : e.Message.TrimEnd('.'); }
  }

  public static class Unpack {
    /// <summary>
    /// map: name in the archive -> path below dir, or null to leave it out. Nothing can land outside dir. Returns the SHA-256 and the path below dir of
    /// every file. Several files at a time: what takes long is Windows' virus scanner, which looks at each new file.
    /// </summary>
    public static List<Tuple<string, string>> Zip(string zip, string dir, Func<string, string> map, CancellationToken ct) { return Zip(delegate { return File.OpenRead(zip); }, dir, map, ct); }
    public static List<Tuple<string, string>> Zip(Func<Stream> open, string dir, Func<string, string> map, CancellationToken ct) {
      string root = Path.GetFullPath(dir).TrimEnd('\\') + "\\"; var todo = new List<Tuple<int, string>>();
      using (var z = new ZipArchive(open(), ZipArchiveMode.Read)) for (int i = 0; i < z.Entries.Count; i++) {
        string name = z.Entries[i].FullName, rel = name.EndsWith("/") ? null : map(name); if (rel == null) continue;
        string to = Path.GetFullPath(Path.Combine(root, rel.Replace('/', '\\')));
        if (!to.StartsWith(root, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("bad path in an archive: " + rel);
        todo.Add(Tuple.Create(i, to));
      }
      foreach (string d in todo.Select(delegate(Tuple<int, string> t) { return Path.GetDirectoryName(t.Item2); }).Distinct(StringComparer.OrdinalIgnoreCase)) Directory.CreateDirectory(d);
      var done = new Tuple<string, string>[todo.Count]; int next = -1; Exception first = null; object gate = new object();
      Action work = delegate {
        try {
          using (var z = new ZipArchive(open(), ZipArchiveMode.Read)) using (HashAlgorithm h = Files.Sha()) {
            var b = new byte[1 << 16];
            for (int k; (k = Interlocked.Increment(ref next)) < todo.Count; ) {
              ct.ThrowIfCancellationRequested(); lock (gate) if (first != null) return;
              string to = todo[k].Item2, at = File.Exists(to) ? to + ".fr-new" : to; h.Initialize();       // a file that is there may be in use: it is exchanged in one step
              using (Stream i = z.Entries[todo[k].Item1].Open()) using (FileStream o = Create(at)) { int n; while ((n = i.Read(b, 0, b.Length)) > 0) { ct.ThrowIfCancellationRequested(); h.TransformBlock(b, 0, n, null, 0); o.Write(b, 0, n); } }
              h.TransformFinalBlock(b, 0, 0); if (at != to) Files.Swap(at, to);
              done[k] = Tuple.Create(Files.Hex(h.Hash), to.Substring(root.Length));
            }
          }
        } catch (Exception e) { lock (gate) if (first == null || first is OperationCanceledException) first = e; }
      };
      Parallel.Invoke(Enumerable.Repeat(work, Math.Max(1, Math.Min(Math.Min(8, Environment.ProcessorCount), todo.Count / 12))).ToArray());
      if (first != null) ExceptionDispatchInfo.Capture(first).Throw();
      return done.ToList();
    }
    static FileStream Create(string file) { FileStream o = null; Files.Unlock(file); Files.Patient(delegate { o = new FileStream(file, FileMode.Create, FileAccess.Write, FileShare.Read); }); return o; }

    /// <summary>Where a file of a Python package goes, or null when it is not needed. Python lies in the folder itself, packages in Lib\site-packages.</summary>
    public static string Wheel(string name) {
      int i = name.IndexOf(".data/", StringComparison.Ordinal);
      if (i >= 0 && name.IndexOf('/') > i) {
        string rest = name.Substring(i + 6); int s = rest.IndexOf('/'); string kind = rest.Substring(0, s); name = rest.Substring(s + 1);
        if (kind != "purelib" && kind != "platlib") return null;      // command line helpers and manuals
      }
      return Needed(name) ? "Lib/site-packages/" + name : null;
    }
    static readonly HashSet<string> NoFolder = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { "test", "tests", "demos", "demo", "docs", "html", "_examples", "include" };
    static readonly HashSet<string> NoKind = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { ".pyi", ".pyx", ".pxd", ".h", ".hpp", ".c", ".cpp", ".f", ".f90", ".lib", ".chm", ".pdb" };
    static readonly string[] NoPart = { "pythonwin/", "isapi/", "adodbapi/", "win32comext/", "win32/scripts/", "win32/libs/", "win32com/libs/", "win32com/makegw/", "numpy/f2py/", "onnxruntime/transformers/", "onnxruntime/tools/", "onnxruntime/quantization/", "onnxruntime/datasets/" };
    /// <summary>Tests, manuals, C headers and whole tools inside the packages stay out: about 2,000 files. Every licence comes along.</summary>
    static bool Needed(string name) {
      string[] p = name.Split('/'); string file = p[p.Length - 1].ToLowerInvariant();
      if (p[0].EndsWith(".dist-info") || new[] { "licen", "copying", "notice", "copyright", "authors" }.Any(file.Contains)) return true;
      return !p.Take(p.Length - 1).Any(NoFolder.Contains) && !NoKind.Contains(Path.GetExtension(file)) && !NoPart.Any(delegate(string x) { return name.StartsWith(x, StringComparison.OrdinalIgnoreCase); });
    }
  }
}
