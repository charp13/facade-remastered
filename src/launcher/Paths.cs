using System;
using System.Collections.Generic;
using System.IO;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace FacadeLauncher {
  /// <summary>
  /// Every place the launcher looks at, relative to the project root (found from the exe's own folder, never the current
  /// directory). Optional overrides: util/mod/launcher.properties (see notes/launcher.md).
  /// </summary>
  public sealed class Paths {
    public readonly string Root;
    readonly PropsFile over;

    public Paths(string root) {
      Root = Path.GetFullPath(root).TrimEnd('\\');
      try { over = PropsFile.Load(P(@"util\mod\launcher.properties")); } catch (Exception) { over = PropsFile.FromText(""); }
    }

    public static string FindRoot(string start) {
      string d = Path.GetFullPath(start);
      for (int i = 0; i < 5 && d != null; i++) {
        if (Directory.Exists(Path.Combine(d, @"util\sources\facade")) || Directory.Exists(Path.Combine(d, @"util\mod"))) return d;
        d = Path.GetDirectoryName(d);
      }
      return start;
    }

    public string P(string rel) { return Path.Combine(Root, rel); }

    string Over(string key, string def) {
      string v = over.Get(key, "");
      if (v.Trim().Length == 0) return def;
      v = Environment.ExpandEnvironmentVariables(v.Trim());
      return Path.IsPathRooted(v) ? v : P(v);
    }

    public string Settings { get { return P(@"util\mod\facademod.properties"); } }
    public string GameDir { get { return P(@"util\sources\facade"); } }
    public string Engine { get { return P(@"util\sources\facade\animEngineStarter.exe"); } }
    public string EngineDll { get { return P(@"util\sources\facade\animEngineDLL.dll"); } }
    public string DisplayDll { get { return P(@"util\sources\facade\DINPUT8.dll"); } }
    public string DisplayBuild { get { return P(@"util\build_display.ps1"); } }
    public string Jre { get { return P(@"util\j2re1.4.2_06"); } }
    public string Java { get { return P(@"util\j2re1.4.2_06\bin\java.exe"); } }
    public string Javaw { get { return P(@"util\j2re1.4.2_06\bin\javaw.exe"); } }
    public string ModClasses { get { return P(@"util\mod\facade"); } }
    public string OverlayHelper { get { return P(@"util\mod\FacadeOverlayHelper.exe"); } }
    public string SafeMode { get { return P(@"util\mod\facademod.safe-mode"); } }
    public string Llm { get { return P(@"util\mod\llm"); } }
    public string VenvPython { get { return P(@"util\mod\llm\venv\Scripts\python.exe"); } }
    public string VenvPythonw { get { return P(@"util\mod\llm\venv\Scripts\pythonw.exe"); } }
    public string LlmConfig { get { return P(@"util\mod\llm\facadellm\config.py"); } }
    public string Slots { get { return Over("slots.file", P(@"util\mod\llm\data\slots.json")); } }
    public string Cards { get { return Over("cards.dir", P(@"util\mod\llm\data\story_cards")); } }
    public string VoiceDir { get { return Over("voice.dir", P(@"util\mod\llm\voice")); } }
    public string VoiceBuild { get { return Over("voice.build", P(@"util\build_voice.ps1")); } }
    public string OllamaOverride { get { return Over("ollama.dir", ""); } }
    public string Original { get { return Over("original.dir", OriginalDefault()); } }
    public string Stageplays { get { return P("stageplays"); } }
    public string Logs { get { return P("logs"); } }

    static string OriginalDefault() {
      string pf = Environment.GetEnvironmentVariable("ProgramFiles(x86)") ?? @"C:\Program Files (x86)";
      return Path.Combine(pf, "Facade");
    }

    /// <summary>The model the AI helper was tuned for (its own default), used until another one is chosen.</summary>
    public string DefaultModel() {
      try {
        Match m = Regex.Match(File.ReadAllText(LlmConfig), "[\"']ollama[\"']\\s*:\\s*\\{[^}]*?[\"']model[\"']\\s*:\\s*[\"']([^\"']+)[\"']");
        if (m.Success) return m.Groups[1].Value;
      } catch (Exception) { }
      return LauncherSettings.DefaultModel;
    }

    /// <summary>num_ctx as the sidecar uses it; a different value would make Ollama load the model twice.</summary>
    public int NumCtx() {
      foreach (string f in new[] { LlmConfig, P(@"src\llm\facadellm\config.py") }) {
        try {
          Match m = Regex.Match(File.ReadAllText(f), "[\"']num_ctx[\"']\\s*:\\s*(\\d+)");
          if (m.Success) return int.Parse(m.Groups[1].Value);
        } catch (Exception) { }
      }
      return 8192;
    }
  }

  public static class Json {
    public static object Parse(string s) { return new JavaScriptSerializer { MaxJsonLength = int.MaxValue }.DeserializeObject(s); }
    public static string Write(object o) { return new JavaScriptSerializer { MaxJsonLength = int.MaxValue }.Serialize(o); }
    public static Dictionary<string, object> Obj(object o) { return o as Dictionary<string, object>; }
    public static object Get(object o, string key) {
      var d = o as Dictionary<string, object>; object v;
      return d != null && d.TryGetValue(key, out v) ? v : null;
    }
    public static string Str(object o, string key) { object v = Get(o, key); return v == null ? "" : Convert.ToString(v, System.Globalization.CultureInfo.InvariantCulture); }
    public static long Long(object o, string key) { try { return Convert.ToInt64(Get(o, key)); } catch (Exception) { return 0; } }
    public static object[] Arr(object o, string key) { return Get(o, key) as object[] ?? new object[0]; }
  }

  public sealed class StoryCard {
    public string Id, Title, Teaser;

    /// <summary>Reads only id, title and teaser: everything else in a card is a spoiler and is never kept.</summary>
    public static List<StoryCard> Load(string dir) {
      var list = new List<StoryCard>();
      if (!Directory.Exists(dir)) return list;
      foreach (string f in Directory.GetFiles(dir, "*.json")) {
        string stem = Path.GetFileNameWithoutExtension(f);
        if (stem.StartsWith("_") || stem.StartsWith(".")) continue;
        try {
          object o = Json.Parse(File.ReadAllText(f));
          if (Json.Obj(o) == null) continue;
          string id = Json.Str(o, "id"); if (id.Length == 0) id = stem;
          if (id == "original" || id == "random") continue;
          string title = Json.Str(o, "title"); if (title.Length == 0) continue;
          list.Add(new StoryCard { Id = id, Title = title.Trim(), Teaser = Json.Str(o, "teaser").Trim() });
        } catch (Exception) { }
      }
      list.Sort(delegate(StoryCard a, StoryCard b) { return string.Compare(a.Title, b.Title, StringComparison.CurrentCultureIgnoreCase); });
      return list;
    }
  }
}
