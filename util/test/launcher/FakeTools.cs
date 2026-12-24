// Stand-ins for launcher tests, chosen by file name; fake-mode.txt beside the exe decides how they behave.
//   claude.exe   "auth status --json": ok | out | old (no JSON) | hang; writes its arguments and leaked variables to fake-calls.txt
//                "-p ...": answers; limit | opus (only Opus has reached its limit) | nomodel | mute (stops without an answer): signed in, but it cannot write
//   python.exe   the AI helper asking DeepSeek about a key: ok | bad (no credit) | refused | offline | unsafe | slow (no answer) | stuck (does not start) | crash | none
//                (no key). Writes how it was called to fake-calls.txt and what came on the standard input to fake-stdin.txt
//   setup.exe    the installer in util\setup: "--add PART" puts a voice model there (mode cancel: nothing), "--repair ai" brings cloud.py back (mode broken: fails)
//   eleven.exe   <port>: a small api.elevenlabs.io. Keys: full-..., speak-... (no user_read, no voices_read), empty-... (no credits), move-... (redirect)
using System;
using System.Collections;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;

static class FakeTools {
  static string dir;
  static int Main(string[] a) {
    string me = Path.GetFileNameWithoutExtension(Process.GetCurrentProcess().MainModule.FileName).ToLowerInvariant();
    dir = AppDomain.CurrentDomain.BaseDirectory;
    string mode = File.Exists(dir + "fake-mode.txt") ? File.ReadAllText(dir + "fake-mode.txt").Trim() : "ok";
    if (me == "claude") {
      string leak = "";
      foreach (DictionaryEntry e in Environment.GetEnvironmentVariables()) { string k = ((string)e.Key).ToUpperInvariant(); if (k == "CLAUDECODE" || k == "CLAUDE_CODE_ENTRYPOINT") leak += " " + k; }
      File.AppendAllText(dir + "fake-calls.txt", string.Join(" ", a) + " | leaked:" + leak + "\n");
      if (mode == "hang") Thread.Sleep(30000);
      if (a.Length > 0 && a[0] == "-p") {
        string ask = Console.In.ReadLine() ?? "", bad = mode == "limit" || mode == "opus" && string.Join(" ", a).Contains("opus") ? "You've hit your " + (mode == "opus" ? "Opus" : "session") + " limit \u00b7 resets 3pm (America/New_York)" : mode == "nomodel" ? "There's an issue with the selected model (x). It may not exist or you may not have access to it." : null;
        if (mode == "mute" || !ask.Contains("\"user\"")) return 1;
        Console.OutputEncoding = new UTF8Encoding(false);
        Console.WriteLine("{\"type\":\"system\",\"subtype\":\"init\"}");
        Console.WriteLine("{\"type\":\"result\",\"subtype\":\"success\",\"is_error\":" + (bad == null ? "false" : "true") + ",\"result\":\"" + (bad ?? "Ready.") + "\"}");
        return bad == null ? 0 : 1;
      }
      if (mode != "out" && mode != "old") mode = "ok";
      if (mode == "old") { Console.WriteLine("error: unknown command 'auth'"); return 1; }
      Console.WriteLine("{\n  \"loggedIn\": " + (mode == "ok" ? "true" : "false") + ",\n  \"email\": \"somebody@example.com\",\n  \"subscriptionType\": " + (mode == "ok" ? "\"pro\"" : "null") + "\n}");
      return mode == "ok" ? 0 : 1;
    }
    if (me == "python") {
      string how = a.Length > 0 ? a[a.Length - 1] : "";
      if (how == "typed") File.WriteAllText(dir + "fake-stdin.txt", Console.In.ReadLine() ?? "");
      File.AppendAllText(dir + "fake-calls.txt", string.Join(" ", a).Replace("\n", " ") + "\n");
      if (mode == "stuck") Thread.Sleep(60000);
      if (mode == "crash") { Console.Error.WriteLine("ModuleNotFoundError: No module named 'facadellm'"); return 1; }
      Console.WriteLine("up"); Console.Out.Flush(); if (mode == "slow") Thread.Sleep(60000);
      string why = mode == "ok" ? "the key works" : mode == "refused" ? "DeepSeek does not accept the API key" : mode == "offline" ? "DeepSeek could not be reached (gaierror)" : mode == "unsafe" ? "DeepSeek could not be reached (SSLCertVerificationError)" : mode == "none" ? "" : "the DeepSeek account has no credit left";
      Console.WriteLine("{\"ok\": " + (mode == "ok" ? "true" : "false") + ", \"why\": \"" + why + "\", \"none\": " + (mode == "none" ? "true" : "false") + "}");
      return 0;
    }
    if (me == "setup") {
      string root = Path.GetFullPath(Path.Combine(dir, @"..\..")), models = Path.Combine(root, @"util\mod\llm\voice\models"), all = string.Join(" ", a); File.AppendAllText(dir + "fake-calls.txt", all + "\n");
      if (mode == "cancel") return 0;
      if (all.Contains("--repair")) {
        Console.WriteLine(" 10 % Put the mod in"); Thread.Sleep(300);
        if (mode == "broken") { Console.WriteLine("Not enough room on the disk."); return 4; }
        File.WriteAllText(Path.Combine(root, @"util\mod\llm\facadellm\cloud.py"), "x"); Console.WriteLine("Done."); return 0;
      }
      string part = a.Length > 1 ? a[1] : ""; Directory.CreateDirectory(models); Thread.Sleep(300);
      File.WriteAllText(Path.Combine(models, part == "breeze" ? "breeze-x.gguf" : part == "qwen" ? "qwen-talker-x.gguf" : "kokoro-x.onnx"), "x");
      File.WriteAllText(dir + "installed.json", "{\"offers\":[\"picture\",\"ai\",\"breeze\",\"qwen\",\"kokoro\"],\"engine\":\"cuda\",\"source\":\"\",\"parts\":[\"ai\",\"" + part + "\"],\"units\":{\"" + part + "\":\"1\"" + (part == "qwen" && mode != "half" ? ",\"qwenLarge\":\"1\"" : "") + "}}");
      return 0;
    }
    var l = new TcpListener(IPAddress.Loopback, int.Parse(a[0])); l.Start();
    while (true) { TcpClient c = l.AcceptTcpClient(); ThreadPool.QueueUserWorkItem(delegate { try { Eleven(c, a[0]); } catch (Exception) { } c.Close(); }); }
  }

  static void Eleven(TcpClient c, string port) {
    NetworkStream s = c.GetStream(); var r = new StreamReader(s, new UTF8Encoding(false));
    string first = r.ReadLine(), h, key = "", extra = ""; int len = 0, code = 200;
    while (!string.IsNullOrEmpty(h = r.ReadLine())) { if (h.ToLower().StartsWith("content-length:")) len = int.Parse(h.Substring(15)); if (h.ToLower().StartsWith("xi-api-key:")) key = h.Substring(11).Trim(); }
    var b = new char[len]; int n = 0; while (n < len) n += r.Read(b, n, len - n);
    string path = first.Split(' ')[1], kind = key.Split('-')[0]; byte[] body = null; string o = "{}";
    lock (typeof(FakeTools)) File.AppendAllText(dir + "fake-requests.txt", kind + " " + path + " " + new string(b) + "\n");
    Func<int, string, string> no = delegate(int st, string word) { code = st; return "{\"detail\":{\"type\":\"x\",\"code\":\"unauthorized\",\"status\":\"" + word + "\"}}"; };
    if (kind == "move") { code = 302; extra = "Location: http://127.0.0.1:" + port + "/stolen\r\n"; }
    else if (kind != "full" && kind != "speak" && kind != "empty") o = no(401, "invalid_api_key");
    else if (path == "/v1/user/subscription") o = kind == "speak" ? no(401, "missing_permissions") : "{\"character_count\":" + (kind == "empty" ? 10000 : 660) + ",\"character_limit\":10000,\"next_character_count_reset_unix\":1800000000}";
    else if (path.StartsWith("/v2/voices")) o = kind == "speak" ? no(401, "missing_permissions")
      : path.Contains("next_page_token=p2") ? "{\"voices\":[{\"voice_id\":\"BBBBBBBBBBBBBBBBBBBB\",\"name\":\"Bruno\",\"labels\":{}}],\"has_more\":false,\"next_page_token\":null}"
      : "{\"voices\":[{\"voice_id\":\"AAAAAAAAAAAAAAAAAAAA\",\"name\":\"Anna\",\"labels\":{\"gender\":\"female\",\"age\":\"middle_aged\"}}],\"has_more\":true,\"next_page_token\":\"p2\"}";
    else if (path.StartsWith("/v1/text-to-speech/")) { if (kind == "empty") o = no(401, "quota_exceeded"); else if (path.Contains("PAID")) o = no(402, "paid_plan_required"); else body = new byte[12000]; }
    else code = 404;
    body = body ?? Encoding.UTF8.GetBytes(o);
    byte[] q = Encoding.ASCII.GetBytes("HTTP/1.1 " + code + " X\r\n" + extra + "Connection: close\r\nContent-Length: " + body.Length + "\r\n\r\n");
    s.Write(q, 0, q.Length); s.Write(body, 0, body.Length); s.Flush();
  }
}
