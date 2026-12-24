// fake-models.txt beside the exe, if there is one: the installed models, one "name|bytes" per line. /api/pull adds the model to it.
// Stand-in for ollama.exe: "serve" answers the few API calls the launcher uses, on OLLAMA_HOST. Writes requests to
// fake-requests.txt beside the exe. fake-mode.txt beside the exe: normal | dead (never listens) | nothink | oom | slow (loading takes 20 s)
// busy (listens at once, but answers nothing in its first 20 s, like the real one on a PC at full load). OLLAMA_HOST 0.0.0.0:port listens on all addresses
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;

static class FakeOllama {
  static string dir, loaded = ""; static int ctx;
  static int Main(string[] a) {
    dir = AppDomain.CurrentDomain.BaseDirectory;
    string mode = File.Exists(dir + "fake-mode.txt") ? File.ReadAllText(dir + "fake-mode.txt").Trim() : "normal";
    if (a.Length < 1 || a[0] != "serve") return 2;
    if (mode == "dead") { Thread.Sleep(60000); return 1; }
    DateTime begun = DateTime.UtcNow; if (mode != "busy") Thread.Sleep(1200);
    string host = Environment.GetEnvironmentVariable("OLLAMA_HOST");
    var l = new TcpListener(host.StartsWith("0.0.0.0") ? IPAddress.Any : IPAddress.Loopback, int.Parse(host.Substring(host.LastIndexOf(':') + 1)));
    l.Start();
    while (true) { TcpClient c = l.AcceptTcpClient(); ThreadPool.QueueUserWorkItem(delegate { if (mode == "busy") { double wait = 20 - (DateTime.UtcNow - begun).TotalSeconds; if (wait > 0) Thread.Sleep((int)(wait * 1000)); } try { Serve(c, mode); } catch (Exception) { } c.Close(); }); }
  }
  static string Tags() {
    if (!File.Exists(dir + "fake-models.txt")) return null; string l = "";
    foreach (string x in File.ReadAllLines(dir + "fake-models.txt")) { string[] p = x.Split('|'); if (p.Length == 2) l += (l.Length > 0 ? "," : "") + "{\"name\":\"" + p[0] + "\",\"size\":" + p[1] + ",\"capabilities\":[\"completion\"]}"; }
    return "{\"models\":[" + l + "]}";
  }
  static string Name(string body) { int i = body.IndexOf("\"model\":\""); if (i < 0) return "fake:7b"; i += 9; return body.Substring(i, body.IndexOf('"', i) - i).Replace("\\/", "/"); }
  static void Serve(TcpClient c, string mode) {
    NetworkStream s = c.GetStream(); var r = new StreamReader(s, new UTF8Encoding(false));
    string first = r.ReadLine(), h; int len = 0;
    while (!string.IsNullOrEmpty(h = r.ReadLine())) if (h.ToLower().StartsWith("content-length:")) len = int.Parse(h.Substring(15));
    var b = new char[len]; int n = 0; while (n < len) n += r.Read(b, n, len - n);
    string body = new string(b), path = first.Split(' ')[1], o = "{}"; int code = 200;
    if (path != "/api/version") lock (typeof(FakeOllama)) File.AppendAllText(dir + "fake-requests.txt", path + " " + body + "\n");
    if (path == "/api/version") o = "{\"version\":\"fake\"}";
    else if (path == "/api/pull") { File.AppendAllText(dir + "fake-models.txt", Name(body) + "|8021618941\n"); o = "{\"status\":\"pulling manifest\"}\n{\"status\":\"downloading\",\"total\":8000000000,\"completed\":4000000000}\n{\"status\":\"success\"}\n"; }
    else if (path == "/api/tags") o = Tags() ?? "{\"models\":[{\"name\":\"fake:7b\",\"size\":5000000000,\"capabilities\":[\"completion\"]},{\"name\":\"embed:latest\",\"size\":300000000,\"capabilities\":[\"embedding\"]},{\"name\":\"big:cloud\",\"size\":10,\"remote_host\":\"https://ollama.com\"}]}";
    else if (path == "/api/ps") o = loaded == "" ? "{\"models\":[]}" : "{\"models\":[{\"name\":\"" + loaded + "\",\"size\":5400000000,\"size_vram\":5400000000,\"context_length\":" + ctx + "}]}";
    else if (path == "/api/chat") {
      if (mode == "nothink" && body.Contains("\"think\"")) { code = 400; o = "{\"error\":\"\\\"fake:7b\\\" does not support thinking\"}"; }
      else if (mode == "oom") { code = 500; o = "{\"error\":\"model requires more system memory than is available\"}"; }
      else if (body.Contains("\"keep_alive\":0")) { loaded = ""; }
      else { if (mode == "slow") Thread.Sleep(20000); loaded = Name(body); int i = body.IndexOf("\"num_ctx\":") + 10; ctx = int.Parse(body.Substring(i, body.IndexOfAny(new[] { ',', '}' }, i) - i)); o = "{\"done\":true}"; }
    }
    byte[] p = Encoding.UTF8.GetBytes(o), q = Encoding.ASCII.GetBytes("HTTP/1.1 " + code + " X\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: " + p.Length + "\r\n\r\n");
    s.Write(q, 0, q.Length); s.Write(p, 0, p.Length); s.Flush();
  }
}
