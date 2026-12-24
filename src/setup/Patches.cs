using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace FacadeSetup {
  /// <summary>
  /// The changes to the player's own copy of the game (patches.json). Each has a SHA-256 before and after; anything else is refused.
  /// The same rules in Python: util/patch_classes.py.
  /// </summary>
  public static class Patches {
    static object spec;
    static object Spec { get { return spec ?? (spec = Json.Parse(Res.Text("patches.json"))); } }
    public static string EngineBefore { get { return Json.Str(Json.Get(Spec, "engine"), "before"); } }
    public static string EngineAfter { get { return Json.Str(Json.Get(Spec, "engine"), "after"); } }
    public static string EngineFile { get { return Json.Str(Json.Get(Spec, "engine"), "file"); } }
    /// <summary>Files made on the player's computer that always come out the same: path -> SHA-256.</summary>
    public static Dictionary<string, string> Made { get { return ((Dictionary<string, object>)Json.Get(Spec, "made")).ToDictionary(delegate(KeyValuePair<string, object> k) { return k.Key; }, delegate(KeyValuePair<string, object> k) { return (string)k.Value; }); } }
    public static IEnumerable<string> Outputs { get { return Json.Arr(Spec, "classes").Select(delegate(object c) { return Json.Str(c, "out"); }); } }
    public static string Stamp { get { return Files.Hash(Encoding.UTF8.GetBytes(Res.Text("patches.json"))).Substring(0, 16); } }

    static Exception Odd(string file, string why) { return new SetupException(SetupException.Failed, "The game could not be prepared", Path.GetFileName(file) + " " + why + ". Nothing was changed. Use “Repair”, or take a fresh copy of the game."); }

    public static byte[] Engine(byte[] data) {
      string h = Files.Hash(data); if (h == EngineAfter) return data;
      if (h != EngineBefore) throw Odd(EngineFile, "is not the file this mod was made for");
      var o = (byte[])data.Clone();
      foreach (object[] p in Json.Arr(Json.Get(Spec, "engine"), "put")) { byte[] b = Bytes((string)p[1]); Array.Copy(b, 0, o, Convert.ToInt32(p[0]), b.Length); }
      if (Files.Hash(o) != EngineAfter) throw Odd(EngineFile, "did not come out as expected");
      return o;
    }
    static byte[] Bytes(string hex) { var b = new byte[hex.Length / 2]; for (int i = 0; i < b.Length; i++) b[i] = Convert.ToByte(hex.Substring(2 * i, 2), 16); return b; }

    /// <summary>Writes every changed class of the game to util/mod. The originals in util/classes stay as they are.</summary>
    public static void Classes(Place at) {
      foreach (object c in Json.Arr(Spec, "classes")) {
        string from = at.P(Json.Str(c, "in")), to = at.P(Json.Str(c, "out"));
        byte[] d = File.ReadAllBytes(from);
        if (Files.Hash(d) != Json.Str(c, "before")) throw Odd(from, "is not the original file");
        byte[] r = Class(d, Json.Strs(c, "class"), Json.Strs(c, "call"));
        if (Files.Hash(r) != Json.Str(c, "after")) throw Odd(from, "did not come out as expected");
        Files.Write(to, r);
      }
    }
    public static List<string> ClassesWrong(Place at) {
      return Json.Arr(Spec, "classes").Where(delegate(object c) { string f = at.P(Json.Str(c, "out")); return !File.Exists(f) || Files.Hash(f) != Json.Str(c, "after"); }).Select(delegate(object c) { return Json.Str(c, "out"); }).ToList();
    }
    public static bool ClassesOk(Place at) { return ClassesWrong(at).Count == 0; }

    struct Entry { public int Tag, At, A, B; public string S; }
    static int U2(byte[] d, int p) { return d[p] << 8 | d[p + 1]; }
    static void Put2(byte[] d, int p, int v) { d[p] = (byte)(v >> 8); d[p + 1] = (byte)v; }

    /// <summary>cls = {old, new}: the constant naming class old names new. call = {class, method, type, new}: the one call to class.method goes to new.method.</summary>
    static byte[] Class(byte[] d, string[] cls, string[] call) {
      if (d.Length < 10 || U2(d, 0) != 0xcafe || U2(d, 2) != 0xbabe) throw new InvalidDataException("not a class file");
      int n = U2(d, 8), p = 10; var e = new Entry[n];
      for (int i = 1; i < n; i++) {
        int t = d[p]; e[i] = new Entry { Tag = t, At = p };
        if (t == 1) { int k = U2(d, p + 1); e[i].S = Encoding.UTF8.GetString(d, p + 3, k); p += 3 + k; }
        else if (t == 7 || t == 8) { e[i].A = U2(d, p + 1); p += 3; }
        else if (t == 3 || t == 4 || t >= 9 && t <= 12) { e[i].A = U2(d, p + 1); e[i].B = U2(d, p + 3); p += 5; }
        else if (t == 5 || t == 6) { p += 9; i++; }
        else throw new InvalidDataException("unknown constant " + t);
      }
      var add = new MemoryStream(); int hit = -1, hits = 0, more; string name;
      if (cls.Length > 0) { for (int i = 1; i < n; i++) if (e[i].Tag == 7 && e[e[i].A].S == cls[0]) { hit = i; hits++; } name = cls[1]; more = 1; }
      else {
        for (int i = 1; i < n; i++) if (e[i].Tag == 10 && e[e[e[i].A].A].S == call[0] && e[e[e[i].B].A].S == call[1] && e[e[e[i].B].B].S == call[2]) { hit = i; hits++; }
        name = call[3]; more = 2;
      }
      if (hits != 1) throw new InvalidDataException(hits + " places instead of one");
      byte[] s = Encoding.ASCII.GetBytes(name);
      add.WriteByte(1); add.WriteByte((byte)(s.Length >> 8)); add.WriteByte((byte)s.Length); add.Write(s, 0, s.Length);
      if (more == 2) { add.WriteByte(7); add.WriteByte((byte)(n >> 8)); add.WriteByte((byte)n); }
      byte[] a = add.ToArray(); var o = new byte[d.Length + a.Length];
      Array.Copy(d, 0, o, 0, p); Array.Copy(a, 0, o, p, a.Length); Array.Copy(d, p, o, p + a.Length, d.Length - p);
      Put2(o, 8, n + more); Put2(o, e[hit].At + 1, n + more - 1);
      return o;
    }
  }
}
