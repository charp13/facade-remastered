using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;

namespace FacadeLauncher {
  /// <summary>
  /// Logs are posted in bug reports, and the README promises that they contain no names: the folders and the name of the Windows user, the name
  /// of the computer, e-mail addresses and keys are taken out before a line is written.
  /// </summary>
  public sealed class Private {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern int GetShortPathName(string path, StringBuilder b, int size);

    readonly List<KeyValuePair<string, string>> swaps = new List<KeyValuePair<string, string>>();       // every spelling of a folder -> what stands there instead, the longest first
    readonly Regex user, computer;
    static readonly Regex Others = new Regex(@"(\b[a-z]:[\\/]{1,2}Users[\\/]{1,2})(?!Public[\\/]|Default[\\/]|<)[^\\/:*?""<>|\r\n]+(?=[\\/])", RegexOptions.IgnoreCase),      // somebody else's folder
      Mail = new Regex(@"[\w.+-]+@[\w-]+(\.[\w-]+)+"), Key = new Regex(@"\bsk[-_][A-Za-z0-9_-]{12,}");

    public Private(string profile, string local, string roaming, string userName, string machine) {
      foreach (var f in new[] { Tuple.Create(local, "%LOCALAPPDATA%"), Tuple.Create(roaming, "%APPDATA%"), Tuple.Create(profile, "%USERPROFILE%") }) {
        string p = (f.Item1 ?? "").TrimEnd('\\'); if (p.Length <= 3) continue;
        foreach (string x in new[] { p, Short(p) }.Distinct())
          foreach (string y in new[] { x, x.Replace("\\", "\\\\"), x.Replace('\\', '/') }) swaps.Add(new KeyValuePair<string, string>(y, f.Item2));
      }
      swaps = swaps.OrderByDescending(delegate(KeyValuePair<string, string> k) { return k.Key.Length; }).ToList();
      if ((userName ?? "").Length > 0) user = new Regex(@"([\\/])" + Regex.Escape(userName) + @"(?![\w-])", RegexOptions.IgnoreCase);
      if ((machine ?? "").Length > 2) computer = new Regex(@"(?<![\w-])" + Regex.Escape(machine) + @"(?![\w-])", RegexOptions.IgnoreCase);
    }

    static string Short(string path) {
      try { var b = new StringBuilder(1024); int n = GetShortPathName(path, b, b.Capacity); return n > 0 && n < b.Capacity ? b.ToString() : path; } catch (Exception) { return path; }
    }

    public string Clean(string s) {
      if (string.IsNullOrEmpty(s)) return s ?? "";
      foreach (var k in swaps) for (int i = 0; (i = s.IndexOf(k.Key, i, StringComparison.OrdinalIgnoreCase)) >= 0; ) {
        int end = i + k.Key.Length;
        if (end < s.Length && (char.IsLetterOrDigit(s[end]) || s[end] == '-' || s[end] == '_')) { i = end; continue; }       // "Alex" is not "Alexander"
        s = s.Substring(0, i) + k.Value + s.Substring(end); i += k.Value.Length;
      }
      s = Others.Replace(s, "$1<user>");
      if (user != null) s = user.Replace(s, "$1<user>");
      if (computer != null) s = computer.Replace(s, "<computer>");
      return Key.Replace(Mail.Replace(s, "<e-mail>"), "<key>");
    }

    static readonly Private here = new Private(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
      Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), Environment.UserName, Environment.MachineName);
    /// <summary>For this computer and its user.</summary>
    public static string Text(string s) { return here.Clean(s); }
  }
}
