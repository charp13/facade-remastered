using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace FacadeLauncher {
  /// <summary>
  /// java.util.Properties file that keeps everything it does not change: comments, order, unknown keys and their exact
  /// spelling. Values are written with the escaping of Properties.store, so the game (Java 1.4) reads them back unchanged.
  /// </summary>
  public sealed class PropsFile {
    sealed class Line { public string Raw; public string Key; public string Value; public string End; }   // End: its own line ending, null = the usual one

    static readonly Encoding Latin1 = Encoding.GetEncoding(28591);
    readonly List<Line> lines = new List<Line>();
    string eol = "\r\n";

    public static PropsFile Load(string path) {
      var p = new PropsFile();
      if (File.Exists(path)) {
        using (var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
        using (var r = new StreamReader(fs, Latin1, false)) p.Parse(r.ReadToEnd());
      }
      return p;
    }

    public static PropsFile FromText(string text) { var p = new PropsFile(); p.Parse(text); return p; }

    void Parse(string text) {
      if (text.Length == 0) return;
      eol = text.Contains("\r\n") ? "\r\n" : "\n";
      var phys = new List<string>(); var ends = new List<string>();
      for (int a = 0; a < text.Length; ) {
        int b = text.IndexOfAny(new[] { '\r', '\n' }, a);
        if (b < 0) { phys.Add(text.Substring(a)); ends.Add(""); break; }
        int n = text[b] == '\r' && b + 1 < text.Length && text[b + 1] == '\n' ? 2 : 1;
        phys.Add(text.Substring(a, b - a)); ends.Add(text.Substring(b, n)); a = b + n;
      }
      for (int i = 0; i < phys.Count; i++) {
        string s = phys[i], t = TrimLead(s);
        if (t.Length == 0 || t[0] == '#' || t[0] == '!') { lines.Add(new Line { Raw = s, End = ends[i] }); continue; }
        var raw = new StringBuilder(s);
        string logical = t;
        while (OddBackslashes(logical) && i + 1 < phys.Count) {
          raw.Append(ends[i]); i++;
          raw.Append(phys[i]);
          logical = logical.Substring(0, logical.Length - 1) + TrimLead(phys[i]);
        }
        var l = new Line { Raw = raw.ToString(), End = ends[i] };
        Split(logical, l);
        lines.Add(l);
      }
    }

    static bool IsWs(char c) { return c == ' ' || c == '\t' || c == '\f'; }
    static string TrimLead(string s) { int i = 0; while (i < s.Length && IsWs(s[i])) i++; return s.Substring(i); }
    static bool OddBackslashes(string s) { int n = 0; for (int i = s.Length - 1; i >= 0 && s[i] == '\\'; i--) n++; return n % 2 == 1; }

    static void Split(string s, Line l) {
      int i = 0;
      while (i < s.Length) {
        char c = s[i];
        if (c == '\\') { i += 2; continue; }
        if (c == '=' || c == ':' || IsWs(c)) break;
        i++;
      }
      if (i > s.Length) i = s.Length;
      l.Key = Unescape(s.Substring(0, i));
      while (i < s.Length && IsWs(s[i])) i++;
      if (i < s.Length && (s[i] == '=' || s[i] == ':')) i++;
      while (i < s.Length && IsWs(s[i])) i++;
      l.Value = Unescape(s.Substring(i));
    }

    static string Unescape(string s) {
      if (s.IndexOf('\\') < 0) return s;
      var b = new StringBuilder();
      for (int i = 0; i < s.Length; i++) {
        char c = s[i];
        if (c != '\\' || i + 1 >= s.Length) { if (c != '\\') b.Append(c); continue; }
        c = s[++i];
        int code;
        if (c == 'u' && i + 4 < s.Length + 0 && int.TryParse(s.Substring(i + 1, 4), System.Globalization.NumberStyles.HexNumber, null, out code)) {
          b.Append((char)code); i += 4;
        } else if (c == 't') b.Append('\t');
        else if (c == 'n') b.Append('\n');
        else if (c == 'r') b.Append('\r');
        else if (c == 'f') b.Append('\f');
        else b.Append(c);
      }
      return b.ToString();
    }

    public static string Escape(string s, bool key) {
      var b = new StringBuilder();
      for (int i = 0; i < s.Length; i++) {
        char c = s[i];
        switch (c) {
          case ' ': if (key || i == 0) b.Append('\\'); b.Append(' '); break;
          case '\\': b.Append("\\\\"); break;
          case '\t': b.Append("\\t"); break;
          case '\n': b.Append("\\n"); break;
          case '\r': b.Append("\\r"); break;
          case '\f': b.Append("\\f"); break;
          case '=': case ':': case '#': case '!': b.Append('\\').Append(c); break;
          default:
            if (c < 0x20 || c > 0x7e) b.Append("\\u").Append(((int)c).ToString("X4")); else b.Append(c);
            break;
        }
      }
      return b.ToString();
    }

    public string Get(string key, string def) {
      for (int i = lines.Count - 1; i >= 0; i--) if (lines[i].Key == key) return lines[i].Value;
      return def;
    }

    public IEnumerable<string> Keys { get { foreach (var l in lines) if (l.Key != null) yield return l.Key; } }

    /// <summary>Changes a value; a line whose value is already right keeps its exact text. Returns true when changed.</summary>
    public bool Set(string key, string value) {
      if (Get(key, null) == value) return false;
      string raw = Escape(key, true) + "=" + Escape(value, false);
      for (int i = lines.Count - 1; i >= 0; i--) {
        if (lines[i].Key == key) { lines[i] = new Line { Raw = raw, Key = key, Value = value, End = lines[i].End }; return true; }
      }
      lines.Add(new Line { Raw = raw, Key = key, Value = value });
      return true;
    }

    public override string ToString() {
      var b = new StringBuilder();
      for (int i = 0; i < lines.Count; i++) b.Append(lines[i].Raw).Append(string.IsNullOrEmpty(lines[i].End) && (lines[i].End == null || i < lines.Count - 1) ? eol : lines[i].End);
      return b.ToString();
    }

    public void Save(string path) {
      Directory.CreateDirectory(Path.GetDirectoryName(path));
      string tmp = path + ".launcher.tmp";
      File.WriteAllBytes(tmp, Latin1.GetBytes(ToString()));
      if (!File.Exists(path)) { File.Move(tmp, path); return; }
      try { File.Replace(tmp, path, null); }
      catch (Exception) {
        File.Copy(tmp, path, true);
        File.Delete(tmp);
      }
    }

    /// <summary>Re-reads the file, applies only these keys, and writes it only when something changed.</summary>
    public static void Update(string path, IDictionary<string, string> values) { UpdateQuietly(path, values, null); }
    /// <summary>unsaid: a key that is not in the file yet and has this value is left out.</summary>
    public static void UpdateQuietly(string path, IDictionary<string, string> values, IDictionary<string, string> unsaid) {
      PropsFile p = Load(path);
      bool changed = !File.Exists(path);
      if (changed) p.lines.Add(new Line { Raw = "#Facade mod settings" });
      string def;
      foreach (var kv in values) if (kv.Value != null && !(unsaid != null && unsaid.TryGetValue(kv.Key, out def) && def == kv.Value && p.Get(kv.Key, null) == null)) changed |= p.Set(kv.Key, kv.Value);
      if (changed) p.Save(path);
    }
  }
}
