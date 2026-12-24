using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace FacadeLauncher {
  /// <summary>
  /// The DeepSeek key. The AI helper asks DeepSeek (facadellm/cloud.py: check_key, a free call), in the same way as it will during the evening; the launcher
  /// stores the key where the helper reads it. It is never in a settings file, on a command line or in a log.
  /// </summary>
  public static class Cloud {
    public static string KeyFile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"FacadeRemastered\deepseek.key");   // only tests change these two
    /// <summary>On a busy computer Python alone can need half a minute to start.</summary>
    public static int LimitMs = 90000;
    const string EnvName = "DEEPSEEK_API_KEY", Page = "platform.deepseek.com";

    public static bool HasKey() { return File.Exists(KeyFile) || !string.IsNullOrEmpty(Environment.GetEnvironmentVariable(EnvName)); }

    /// <summary>The part of the AI helper that talks to DeepSeek is there.</summary>
    public static bool HelperHere(Paths p) { return File.Exists(p.VenvPython) && File.Exists(Path.Combine(p.Llm, @"facadellm\cloud.py")); }

    /// <summary>null when the stored key works. A worker thread.</summary>
    public static KeyTrouble Check(Paths paths, CancellationToken ct) {
      KeyTrouble x = Ask(paths, null, ct);
      if (x != null && x.Fault == KeyFault.Refused) x = new KeyTrouble(x.Fault, "DeepSeek does not accept the stored key", x.Advice);
      return x;
    }

    // Says "up" once it runs, then one line of JSON. The key comes from the standard input, or from where the game reads it.
    const string Code = "import sys,json\nsys.path.insert(0,sys.argv[1])\nfrom facadellm import cloud\nprint('up',flush=True)\nk=cloud.load_key() if sys.argv[2]=='stored' else sys.stdin.buffer.read().decode('ascii','ignore').strip()\n"
      + "r=cloud.check_key(k) if k else (False,'')\nprint(json.dumps({'ok':bool(r[0]),'why':str(r[1]),'none':not k}))";

    static KeyTrouble Broken(Paths p, string more) {
      Program.Log("DeepSeek key: the AI helper: " + more);
      return new KeyTrouble(KeyFault.Helper, "the AI helper, which asks DeepSeek, " + (HelperHere(p) ? "does not start" : "is not complete"), Kit.Here(p) ? "The repair puts it right." : "util\\build_llm.ps1 builds it again.");
    }

    static KeyTrouble Ask(Paths paths, string key, CancellationToken ct) {
      if (!HelperHere(paths)) return Broken(paths, "files are missing");
      Process p; var o = new StringBuilder(); var e = new StringBuilder();
      try { p = Process.Start(Tool.Hidden(paths.VenvPython, "-c \"" + Code + "\" \"" + paths.Llm + "\" " + (key == null ? "stored" : "typed"), null)); } catch (Exception x) { return Broken(paths, x.Message); }
      using (p) {
        p.OutputDataReceived += delegate(object s, DataReceivedEventArgs a) { if (a.Data != null) lock (o) o.AppendLine(a.Data); };
        p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs a) { if (a.Data != null) lock (e) e.AppendLine(a.Data); };
        p.BeginOutputReadLine(); p.BeginErrorReadLine();
        // as bytes: a StreamWriter may put a byte order mark before the key
        try { if (key != null) { byte[] b = Encoding.ASCII.GetBytes(key + "\n"); p.StandardInput.BaseStream.Write(b, 0, b.Length); p.StandardInput.BaseStream.Flush(); } p.StandardInput.Close(); } catch (IOException) { }
        var sw = Stopwatch.StartNew(); bool late = false;
        while (!p.WaitForExit(100)) {
          if (!ct.IsCancellationRequested && !(late = sw.ElapsedMilliseconds > LimitMs)) continue;
          Tool.KillTree(p.Id); ct.ThrowIfCancellationRequested();
          bool up; lock (o) up = o.ToString().Contains("up");
          return new KeyTrouble(KeyFault.Slow, up ? "DeepSeek did not answer in time" : "the AI helper, which asks DeepSeek, did not start in time", up ? "Try again in a moment." : "This computer is very busy. Try again in a moment.");
        }
        p.WaitForExit();
      }
      string said, err; lock (o) said = o.ToString(); lock (e) err = e.ToString().Trim();
      Match m = Regex.Match(said, @"^\{.*\}", RegexOptions.Multiline); object r = null; if (m.Success) try { r = Json.Parse(m.Value); } catch (Exception) { }
      if (r == null) return Broken(paths, "ended without an answer: " + (err.Length > 300 ? err.Substring(err.Length - 300) : err));
      if (Json.Get(r, "ok") is bool && (bool)Json.Get(r, "ok")) return null;
      if (Json.Get(r, "none") is bool && (bool)Json.Get(r, "none"))
        return HasKey() ? new KeyTrouble(KeyFault.Lost, "the stored DeepSeek key cannot be read any more", "Windows encrypted it for another account or another PC. Enter it once more.") : new KeyTrouble(KeyFault.Lost, "no DeepSeek key is stored");
      return Plain(Json.Str(r, "why"), key);
    }

    /// <summary>The sentences of cloud.py (explain, check_key) with what to do about them.</summary>
    public static KeyTrouble Plain(string why, string key) {
      if (why.Contains("API key") || why.Contains("refused access"))
        return new KeyTrouble(KeyFault.Refused, "DeepSeek does not accept this key", (key != null && !key.StartsWith("sk-") ? "The keys of DeepSeek begin with “sk-”. " : "") + "Copy it once more, or make a new one at " + Page + ": it is shown there only once.");
      if (why.Contains("no credit")) return new KeyTrouble(KeyFault.Credit, "the key is right, but the DeepSeek account has no credit left", "Add some at " + Page + "; an evening costs about a cent.");
      if (why.Contains("could not be reached")) {
        string kind = Regex.Match(why, @"\((\w+)\)").Groups[1].Value;
        return kind.Contains("SSL") ? new KeyTrouble(KeyFault.Offline, "the connection to DeepSeek" + Net.Unsafe) : kind.ToLowerInvariant().Contains("timeout") ? new KeyTrouble(KeyFault.Slow, "DeepSeek did not answer in time", "Try again in a moment.") : Net.Offline("DeepSeek");
      }
      return new KeyTrouble(KeyFault.Busy, why.Length > 0 ? why : "DeepSeek gave no answer", "Try again in a moment.");
    }

    public static KeyTexts Texts(Paths paths) {
      return new KeyTexts { Service = "DeepSeek", Page = "https://platform.deepseek.com/api_keys", About = "An evening costs about a cent. The account needs a little credit first.", Variable = EnvName,
        Check = delegate(string key, Action<string> say, CancellationToken ct) { return Ask(paths, key, ct); }, Store = delegate(string key) { Secret.Save(KeyFile, key); }, Forget = delegate { Secret.Forget(KeyFile); },
        Mend = Kit.Here(paths) ? delegate(Action<string> say, CancellationToken ct) { return Kit.Mend(paths, "ai", say, ct); } : (Func<Action<string>, CancellationToken, string>)null };
    }

    /// <summary>Asks for a key in a small window, which checks and stores it. Called from a worker thread; what goes wrong is said in the window.</summary>
    public static string AskAndStore(Paths paths) { KeyDialog.Show(Texts(paths), HasKey()); return null; }
  }
}
