using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace FacadeLauncher {
  public enum ClaudeState { Ok, Missing, SignedOut, Unknown }

  public sealed class ClaudeInfo {
    public ClaudeState State; public string Exe = "", Plan = "";
    /// <summary>Unknown = installed, but this version does not say; the question at PLAY finds out.</summary>
    public bool Usable { get { return State == ClaudeState.Ok || State == ClaudeState.Unknown; } }
    /// <summary>What is wrong, without a full stop.</summary>
    public string Why { get { return State == ClaudeState.Missing ? "Claude Code is not installed" : State == ClaudeState.SignedOut ? "Claude Code is not signed in" : ""; } }
  }

  /// <summary>
  /// The Claude Code program the user is signed in to (facadellm/claude_cli.py runs it during the evening). The checks only
  /// ask "claude auth status": reads local files, needs no network, sends no prompt. The answer holds the user's e-mail
  /// address, so it is never logged or shown. PLAY really asks the chosen model for one word (Probe).
  /// </summary>
  public static class ClaudeCode {
    public static string Override;          // tests: use this program, "" = none installed
    static readonly object gate = new object();
    static ClaudeInfo last; static DateTime at;

    /// <summary>Same search as claude_cli.find(): PATH, then the folder of the official installer.</summary>
    public static string Find() {
      if (Override != null) return Override.Length > 0 ? Override : null;
      string[] ext = (Environment.GetEnvironmentVariable("PATHEXT") ?? ".COM;.EXE;.BAT;.CMD").Split(';');
      foreach (string d in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';')) {
        string dir = d.Trim().Trim('"'); if (dir.Length == 0) continue;
        foreach (string e in ext) try { string f = Path.Combine(dir, "claude" + e.Trim().ToLowerInvariant()); if (File.Exists(f)) return f; } catch (ArgumentException) { }
      }
      string home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), @".local\bin\claude.exe");
      return File.Exists(home) ? home : null;
    }

    /// <summary>Forget the last answer ("Check again").</summary>
    public static void Stale() { lock (gate) last = null; }

    public static ClaudeInfo Check(bool fresh, CancellationToken ct) {
      lock (gate) {
        if (!fresh && last != null && (DateTime.UtcNow - at).TotalSeconds < (last.State == ClaudeState.Ok ? 300 : 10)) return last;
        last = Ask(ct); at = DateTime.UtcNow;
        return last;
      }
    }

    static readonly Regex Session = new Regex("^(CLAUDECODE|CLAUDE_CODE_(ENTRYPOINT|SESSION.*|SSE_PORT|CHILD.*|AGENT.*)|CLAUDE_AGENT_.*|CLAUDE_PROJECT_DIR)$", RegexOptions.IgnoreCase);
    /// <summary>The player has set an API key for Claude: then Claude Code uses that instead of the plan.</summary>
    public static bool OwnKey { get { return !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("ANTHROPIC_API_KEY")) || !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("ANTHROPIC_AUTH_TOKEN")); } }

    static ProcessStartInfo Info(string exe, string args, bool window) {
      var i = new ProcessStartInfo(exe, args) { UseShellExecute = false, CreateNoWindow = !window, WorkingDirectory = Path.GetTempPath() };
      // Like the game (claude_cli.py): how Claude Code signs in is the player's business, also with a key of their own. Only what belongs to a surrounding session is left out.
      foreach (string k in i.EnvironmentVariables.Keys.Cast<string>().ToList()) if (Session.IsMatch(k)) i.EnvironmentVariables.Remove(k);
      return i;
    }

    static ClaudeInfo Ask(CancellationToken ct) {
      var r = new ClaudeInfo { Exe = Find() ?? "", State = ClaudeState.Unknown };
      if (r.Exe.Length == 0) { r.State = ClaudeState.Missing; return r; }
      try {
        ProcessStartInfo i = Info(r.Exe, "auth status --json", false);
        i.RedirectStandardInput = i.RedirectStandardOutput = i.RedirectStandardError = true; i.StandardOutputEncoding = Encoding.UTF8;
        i.EnvironmentVariables["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1";
        using (Process p = Process.Start(i)) {
          p.StandardInput.Close();
          var o = new StringBuilder();
          p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) lock (o) o.AppendLine(e.Data); };
          p.ErrorDataReceived += delegate { };
          p.BeginOutputReadLine(); p.BeginErrorReadLine();
          var sw = Stopwatch.StartNew();
          while (!p.WaitForExit(50)) if (ct.IsCancellationRequested || sw.ElapsedMilliseconds > 8000) { Tool.KillTree(p.Id); return r; }
          p.WaitForExit();
          object j; lock (o) j = Json.Parse(o.ToString());      // exit code 1 = signed out, the JSON is there all the same
          object on = Json.Get(j, "loggedIn");
          if (on is bool) r.State = (bool)on ? ClaudeState.Ok : ClaudeState.SignedOut;
          string plan = Json.Str(j, "subscriptionType");
          if (plan.Length > 0) r.Plan = char.ToUpperInvariant(plan[0]) + plan.Substring(1);
        }
      } catch (Exception e) { Program.Log("claude auth status: " + e.GetType().Name); }
      return r;
    }

    /// <summary>Asks a model for one word, started like the game starts it (claude_cli.py). null = it answers, else a plain sentence without a full stop.</summary>
    public static string Probe(string model, CancellationToken ct) {
      string exe = Find(); if (exe == null) return "Claude Code is not installed";
      if (!Regex.IsMatch(model, "^[\\w.:\\[\\]-]+$")) return "Claude does not know the model " + model;
      string dir = Path.Combine(Path.GetTempPath(), "facade-claude-" + Guid.NewGuid().ToString("n").Substring(0, 8));       // empty: nothing to read there
      Directory.CreateDirectory(dir);
      try {
        ProcessStartInfo i = Info(exe, "-p --input-format stream-json --output-format stream-json --verbose --tools \"\" --strict-mcp-config --setting-sources \"\" --disable-slash-commands"
          + " --no-session-persistence --system-prompt \"You answer with one word.\" --model " + model + " --effort low", false);
        i.WorkingDirectory = dir; i.RedirectStandardInput = i.RedirectStandardOutput = i.RedirectStandardError = true; i.StandardOutputEncoding = Encoding.UTF8;
        i.EnvironmentVariables["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1";
        using (Process p = Process.Start(i)) {
          string result = null; bool bad = true; var got = new ManualResetEvent(false);
          p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) {
            if (e.Data == null) { got.Set(); return; }
            if (e.Data.IndexOf("\"result\"", StringComparison.Ordinal) < 0) return;
            try { object d = Json.Parse(e.Data); if (Json.Str(d, "type") != "result") return; bad = !(Json.Get(d, "is_error") is bool) || (bool)Json.Get(d, "is_error"); result = Json.Str(d, "result"); got.Set(); } catch (Exception) { }
          };
          p.ErrorDataReceived += delegate { };
          p.BeginOutputReadLine(); p.BeginErrorReadLine();
          p.StandardInput.WriteLine("{\"type\":\"user\",\"message\":{\"role\":\"user\",\"content\":[{\"type\":\"text\",\"text\":\"Say ready.\"}]}}"); p.StandardInput.Flush();
          int which = WaitHandle.WaitAny(new[] { got, ct.WaitHandle }, 25000);
          Tool.KillTree(p.Id);
          ct.ThrowIfCancellationRequested();
          return which != 0 ? "Claude did not answer within 25 seconds" : result == null ? "Claude Code stopped without an answer" : bad ? Plain(result, model) : null;
        }
      } catch (IOException) { return "Claude Code stopped without an answer"; }
      catch (System.ComponentModel.Win32Exception) { return "Claude Code could not be started"; }
      finally { try { Directory.Delete(dir, true); } catch (Exception) { } }
    }

    /// <summary>Claude Code's own error text in plain words.</summary>
    public static string Plain(string t, string model) {
      t = (t ?? "").Split('\n')[0].Trim();
      Match m = Regex.Match(t, "(?:hit|reached) your (?:([\\w -]+?) )?(?:usage )?limit|(?:usage|session|weekly) limit reached", RegexOptions.IgnoreCase), back = Regex.Match(t, "resets? (?:at |on )?([^\u00b7|()]+)", RegexOptions.IgnoreCase);
      if (m.Success) {
        string kind = m.Groups[1].Value.Trim(); bool named = Regex.IsMatch(kind, "opus|sonnet|haiku|fable", RegexOptions.IgnoreCase);
        return "the " + (kind.Length > 0 ? (named ? char.ToUpperInvariant(kind[0]) + kind.Substring(1).ToLowerInvariant() : kind.ToLowerInvariant()) + " " : "") + "limit of your Claude plan is reached" + (back.Success ? "; it starts again " + (char.IsDigit(back.Groups[1].Value.Trim()[0]) ? "at " : "on ") + back.Groups[1].Value.Trim().TrimEnd('.') : "");
      }
      if (Regex.IsMatch(t, "out of extra usage|credit balance|usage credits", RegexOptions.IgnoreCase)) return "your Claude account has no usage left";
      if (Regex.IsMatch(t, "/login|authenticat|API key|expired", RegexOptions.IgnoreCase)) return "Claude Code has to sign in again";
      if (Regex.IsMatch(t, "selected model|not have access|model_not_found|model .*not", RegexOptions.IgnoreCase)) return "your account cannot use " + Names.Writer("claude:" + model);
      if (Regex.IsMatch(t, "overloaded|529|5\\d\\d", RegexOptions.IgnoreCase)) return "Claude is overloaded right now";
      if (Regex.IsMatch(t, "connect|network|ENOTFOUND|timed? ?out", RegexOptions.IgnoreCase)) return "Claude could not be reached";
      return t.Length == 0 ? "Claude did not answer" : "Claude says: " + (t.Length > 140 ? t.Substring(0, 140) + "\u2026" : t.TrimEnd('.'));
    }

    /// <summary>The button: opens the installation page, or Claude Code's own sign-in in a console window.</summary>
    public static string Repair(Action<string> say, CancellationToken ct) {
      ClaudeInfo now = Check(true, ct);
      if (now.State == ClaudeState.Ok) return null;
      if (now.State == ClaudeState.Missing) { Process.Start(new ProcessStartInfo("https://code.claude.com/docs/en/setup") { UseShellExecute = true }); return null; }
      say("Finish signing in in your browser");
      using (Process p = Process.Start(Info(now.Exe, "auth login", true)))
        while (!p.WaitForExit(200)) if (ct.IsCancellationRequested) { Tool.KillTree(p.Id); return "Stopped."; }
      return Check(true, ct).Usable ? null : "Claude Code is still not signed in.";
    }
  }
}
