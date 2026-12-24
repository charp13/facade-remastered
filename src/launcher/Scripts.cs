using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace FacadeLauncher {
  /// <summary>One part of a prompt: a title, a sentence about it, and the text the model gets (notes/settings.md).</summary>
  public sealed class PromptPart { public string Id, Title, About, Text = ""; public bool Fixed; }

  /// <summary>The prompts this version comes with, cut into their parts at the "[[id edit|title|about]]" lines. Never written.</summary>
  public static class Prompts {
    public const string Strong = "lean_system.md", Small = "lean_local.md", Drama = "drama_system.md";
    static readonly Regex Mark = new Regex(@"^\[\[(\w+) (edit|fixed)\|([^|]*)\|(.*)\]\]$");

    public static List<PromptPart> Read(string file) {
      var l = new List<PromptPart>(); StringBuilder b = null;
      foreach (string x in File.ReadAllText(file).Replace("\r\n", "\n").Split('\n')) {
        Match m = Mark.Match(x);
        if (m.Success) {
          if (b != null) l[l.Count - 1].Text = Clean(b.ToString());
          l.Add(new PromptPart { Id = m.Groups[1].Value, Fixed = m.Groups[2].Value == "fixed", Title = m.Groups[3].Value.Trim(), About = m.Groups[4].Value.Trim() });
          b = new StringBuilder();
        } else if (b != null) b.Append(x).Append('\n');
      }
      if (b != null) l[l.Count - 1].Text = Clean(b.ToString());
      return l;
    }

    /// <summary>The parts of one prompt: from the installed AI helper, else from its sources; empty when neither has any.</summary>
    public static List<PromptPart> Of(Paths p, string name) {
      foreach (string d in new[] { p.Llm, p.P(@"src\llm") }) try { List<PromptPart> l = Read(Path.Combine(d, "prompts", name)); if (l.Count > 0) return l; } catch (Exception) { }
      return new List<PromptPart>();
    }

    /// <summary>One kind of line end, nothing at the end: two texts that look the same are the same.</summary>
    public static string Clean(string s) { return (s ?? "").Replace("\r\n", "\n").Replace('\r', '\n').Trim('\n', ' ', '\t'); }
  }

  /// <summary>The player's own version of the prompts: util/mod/scripts/slug.json with the parts that differ from the default.</summary>
  public sealed class Script {
    public string Slug = "", Name = "";
    public bool Broken;                 // the file cannot be read; it is left alone and the game uses the default
    public readonly Dictionary<string, string> Parts = new Dictionary<string, string>();
  }

  /// <summary>All scripts, what is being written in them, and the defaults behind them. Used on the window's thread only.</summary>
  public sealed class ScriptBook {
    public const int Max = 6000;                  // characters of one part (notes/settings.md)
    public const int LongHere = 900, AllLongHere = 2600;      // from here on models on this PC tend to lose the thread
    public Paths Paths { get { return paths; } }
    readonly Paths paths; readonly HashSet<Script> waiting = new HashSet<Script>();
    public List<Script> All = new List<Script>();
    public List<PromptPart> Strong = new List<PromptPart>(), Small = new List<PromptPart>(), Drama = new List<PromptPart>();
    public string Error = "";
    public bool Demo;                             // review images: nothing is written

    public ScriptBook(Paths p) { paths = p; Reload(); }
    public string Folder { get { return paths.P(@"util\mod\scripts"); } }
    public bool Waiting { get { return waiting.Count > 0; } }
    public bool Ready { get { return Strong.Count > 0 && Small.Count > 0 && Drama.Count > 0; } }

    /// <summary>Reads everything again; not while something still has to be written.</summary>
    public void Reload() {
      if (Demo || Waiting) return;
      Strong = Prompts.Of(paths, Prompts.Strong); Small = Prompts.Of(paths, Prompts.Small); Drama = Prompts.Of(paths, Prompts.Drama);
      var l = new List<Script>();
      try { if (Directory.Exists(Folder)) foreach (string f in Directory.GetFiles(Folder, "*.json")) l.Add(Read(f)); } catch (Exception e) { Error = "Your scripts could not be read: " + e.Message; }
      All = l.OrderBy(delegate(Script s) { return s.Name; }, StringComparer.CurrentCultureIgnoreCase).ThenBy(delegate(Script s) { return s.Slug; }, StringComparer.Ordinal).ToList();
    }

    public static Script Read(string file) {
      var s = new Script { Slug = Path.GetFileNameWithoutExtension(file) }; s.Name = s.Slug;
      try {
        object o = Json.Parse(File.ReadAllText(file)); var parts = Json.Obj(Json.Get(o, "parts"));
        if (Json.Obj(o) == null || parts == null) { s.Broken = true; return s; }
        string n = OneLine(Json.Str(o, "name")); if (n.Length > 0) s.Name = n;
        foreach (var kv in parts) { var t = kv.Value as string; if (t != null) s.Parts[kv.Key] = Prompts.Clean(t); }
      } catch (Exception) { s.Broken = true; s.Parts.Clear(); }
      return s;
    }

    /// <summary>null = the default, also when the chosen one is not there any more.</summary>
    public Script Find(string slug) { return All.FirstOrDefault(delegate(Script s) { return string.Equals(s.Slug, slug, StringComparison.OrdinalIgnoreCase); }); }

    // ---------------------------------------------------------------- parts

    /// <summary>The parts of tonight in the order they are sent. small = the writer is a model on this PC.</summary>
    public List<PromptPart> Of(bool drama, bool small) { return drama ? Drama : small ? Small : Strong; }
    /// <summary>One part by its id, from the prompt of the chosen kind of writer or from the drama manager's.</summary>
    public PromptPart Part(string id, bool small) { return Of(false, small).Concat(Drama).FirstOrDefault(delegate(PromptPart x) { return x.Id == id; }); }

    public static bool Changed(Script s, string id) { return s != null && !s.Broken && s.Parts.ContainsKey(id); }
    public static string Text(Script s, PromptPart part) { string t; return !part.Fixed && s != null && !s.Broken && s.Parts.TryGetValue(part.Id, out t) ? t : part.Text; }

    /// <summary>Takes a text over; written by Flush(). A text that is the default again is not kept.</summary>
    public void Write(Script s, PromptPart part, string text) {
      if (s == null || s.Broken || part.Fixed) return;
      text = Prompts.Clean(text); if (text.Length > Max) text = text.Substring(0, Max);
      string was; bool had = s.Parts.TryGetValue(part.Id, out was);
      if (text == part.Text) { if (!had) return; s.Parts.Remove(part.Id); }
      else { if (had && was == text) return; s.Parts[part.Id] = text; }
      waiting.Add(s);
    }

    /// <summary>Changed texts that a model on this PC gets, altogether.</summary>
    public int Length(Script s, bool small) { return Of(false, small).Where(delegate(PromptPart x) { return !x.Fixed; }).Sum(delegate(PromptPart x) { return Text(s, x).Length; }); }

    /// <summary>"Trip, Grace and 2 more changed."</summary>
    public string About(Script s) {
      if (s == null) return "The Grace and Trip this version comes with.";
      if (s.Broken) return "This file cannot be read, so the game uses the default.";
      List<string> n = Strong.Concat(Small).Concat(Drama).Where(delegate(PromptPart x) { return !x.Fixed && s.Parts.ContainsKey(x.Id); }).Select(delegate(PromptPart x) { return x.Title; }).Distinct().ToList();
      return n.Count == 0 ? "Still the same as the default." : "Changed: " + (n.Count <= 2 ? string.Join(" and ", n.ToArray()) : n[0] + ", " + n[1] + " and " + (n.Count - 2) + " more") + ".";
    }

    public List<Option> Options(string chosen) {
      var l = new List<Option> { new Option("", "Default", About(null)) };
      foreach (Script s in All) {
        int same = All.TakeWhile(delegate(Script x) { return x != s; }).Count(delegate(Script x) { return string.Equals(x.Name, s.Name, StringComparison.CurrentCultureIgnoreCase); });
        l.Add(new Option(s.Slug, same == 0 ? s.Name : s.Name + " (" + (same + 1) + ")", About(s)));
      }
      if (chosen.Length > 0 && Find(chosen) == null) l.Add(new Option(chosen, chosen, "This script is not there any more, so the game uses the default."));
      return l;
    }

    // ---------------------------------------------------------------- files

    public string Error_(string what, Exception e) { Error = what + e.Message; Program.Log("scripts: " + Error); return Error; }

    /// <summary>Writes what is waiting. false = it could not be written; it stays in memory and is tried again.</summary>
    public bool Flush() {
      if (!Waiting) return true;
      if (Demo) { waiting.Clear(); return true; }
      foreach (Script s in waiting.ToList()) try { Save(s); waiting.Remove(s); } catch (Exception e) { Error_("Your text could not be saved yet: ", e); }
      if (!Waiting) Error = "";
      return !Waiting;
    }

    void Save(Script s) {
      Directory.CreateDirectory(Folder);
      string f = Path.Combine(Folder, s.Slug + ".json"), tmp = f + ".tmp";
      File.WriteAllText(tmp, ToJson(s), new UTF8Encoding(false));
      if (!File.Exists(f)) { File.Move(tmp, f); return; }
      try { File.Replace(tmp, f, null); } catch (IOException) { File.Copy(tmp, f, true); File.Delete(tmp); }
    }

    /// <summary>A copy of another script (null = of the default) under a name of its own.</summary>
    public Script Create(string name, Script from) {
      name = OneLine(name); if (name.Length == 0) name = "My version";
      string n = name; for (int i = 2; Named(n, null); i++) n = name + " " + i;
      string slug = Slug(n), x = slug; for (int i = 2; All.Any(delegate(Script y) { return string.Equals(y.Slug, x, StringComparison.OrdinalIgnoreCase); }) || !Demo && File.Exists(Path.Combine(Folder, x + ".json")); i++) x = slug + "-" + i;
      var s = new Script { Slug = x, Name = n };
      if (from != null && !from.Broken) foreach (var kv in from.Parts) s.Parts[kv.Key] = kv.Value;
      All.Add(s); waiting.Add(s); Flush(); Sort();
      return s;
    }

    /// <summary>null on success, else a sentence. The file keeps its name, so the settings still find it.</summary>
    public string Rename(Script s, string name) {
      name = OneLine(name);
      if (name.Length == 0) return "A script needs a name.";
      if (Named(name, s)) return "There is already a script with this name.";
      s.Name = name; waiting.Add(s); Flush(); Sort();
      return null;
    }

    public string Delete(Script s) {
      try { if (!Demo) File.Delete(Path.Combine(Folder, s.Slug + ".json")); } catch (Exception e) { return Error_("The script could not be deleted: ", e); }
      waiting.Remove(s); All.Remove(s);
      return null;
    }

    bool Named(string n, Script but) { return string.Equals(n, "Default", StringComparison.CurrentCultureIgnoreCase) || All.Any(delegate(Script s) { return s != but && string.Equals(s.Name, n, StringComparison.CurrentCultureIgnoreCase); }); }
    void Sort() { All = All.OrderBy(delegate(Script s) { return s.Name; }, StringComparer.CurrentCultureIgnoreCase).ToList(); }
    static string OneLine(string s) { s = Regex.Replace(s ?? "", @"\s+", " ").Trim(); return s.Length > 60 ? s.Substring(0, 60).Trim() : s; }

    /// <summary>"Grace &amp; Trip: müde" -> "grace-trip-muede": a file name on every PC, and a value for ai.script.</summary>
    public static string Slug(string name) {
      var b = new StringBuilder(); string s = name.ToLowerInvariant().Replace("ä", "ae").Replace("ö", "oe").Replace("ü", "ue").Replace("ß", "ss").Replace("æ", "ae").Replace("ø", "o");
      foreach (char c in s.Normalize(NormalizationForm.FormD)) {
        if (CharUnicodeInfo.GetUnicodeCategory(c) == UnicodeCategory.NonSpacingMark || c == '\'' || c == '\u2019') continue;
        if (c >= 'a' && c <= 'z' || c >= '0' && c <= '9') b.Append(c); else if (b.Length > 0 && b[b.Length - 1] != '-') b.Append('-');
      }
      string r = b.ToString().Trim('-'); if (r.Length > 40) r = r.Substring(0, 40).Trim('-');
      return r.Length == 0 ? "script" : Regex.IsMatch(r, "^(con|prn|aux|nul|com\\d|lpt\\d)$") ? "script-" + r : r;
    }

    public static string ToJson(Script s) {
      var b = new StringBuilder("{\n  \"name\": ").Append(Quote(s.Name)).Append(",\n  \"parts\": {"); int n = 0;
      foreach (var kv in s.Parts.OrderBy(delegate(KeyValuePair<string, string> x) { return x.Key; }, StringComparer.Ordinal)) b.Append(n++ > 0 ? "," : "").Append("\n    ").Append(Quote(kv.Key)).Append(": ").Append(Quote(kv.Value));
      return b.Append(n > 0 ? "\n  }\n}\n" : "}\n}\n").ToString();
    }
    static string Quote(string s) {
      var b = new StringBuilder("\"");
      foreach (char c in s) if (c == '"' || c == '\\') b.Append('\\').Append(c); else if (c == '\n') b.Append("\\n"); else if (c == '\t') b.Append("\\t"); else if (c < ' ' || c == '\u2028' || c == '\u2029') b.Append("\\u").Append(((int)c).ToString("x4")); else b.Append(c);
      return b.Append('"').ToString();
    }
  }

  /// <summary>What a model was sent, or will be sent, cut into labelled pieces.</summary>
  public sealed class SentBlock { public string Id = "", Title = "", Text = ""; public bool Later; }       // Later: an explanation, filled during the evening

  public sealed class SentText {
    public string When = "", Title = "", Writer = "", Drama = "";
    public List<SentBlock> WriterBlocks = new List<SentBlock>(), DramaBlocks = new List<SentBlock>();

    /// <summary>logs/last_context.json, which the AI helper writes after every turn; null when there is none. A record to read: nothing of it is used again.</summary>
    public static SentText Last(Paths p) {
      try {
        object o = Json.Parse(File.ReadAllText(Path.Combine(p.Logs, "last_context.json")));
        var s = new SentText { When = Json.Str(o, "when"), Title = Json.Str(o, "title"), Writer = Json.Str(Json.Get(o, "writer"), "name"), Drama = Json.Str(Json.Get(o, "drama"), "name") };
        s.WriterBlocks = Blocks(Json.Get(o, "writer")); s.DramaBlocks = Blocks(Json.Get(o, "drama"));
        DateTime d; if (DateTime.TryParseExact(s.When, "yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture, DateTimeStyles.None, out d)) s.When = d.ToString("d MMMM, HH:mm", CultureInfo.InvariantCulture);
        return s.WriterBlocks.Count > 0 ? s : null;
      } catch (Exception) { return null; }
    }
    static List<SentBlock> Blocks(object o) {
      return Json.Arr(o, "blocks").Select(delegate(object b) { return new SentBlock { Id = Json.Str(b, "id"), Title = Json.Str(b, "title"), Text = Prompts.Clean(Json.Str(b, "text")) }; })
        .Where(delegate(SentBlock b) { return b.Text.Length > 0; }).ToList();
    }

    /// <summary>What the models will read next evening. story: the plain text of the chosen story, or nothing = keep it a secret.</summary>
    public static SentText Preview(ScriptBook book, LauncherSettings s, string story) {
      Script mine = book.Find(s.Script); bool small = s.WriterId.StartsWith("local:");
      var t = new SentText { Writer = Names.Writer(s.WriterId), Drama = s.Drama == "cards" ? "" : Names.Writer(s.DramaId.Length > 0 ? s.DramaId : s.WriterId) };
      foreach (PromptPart x in book.Of(false, small)) {
        string text = ScriptBook.Text(mine, x); if (text.Length == 0) continue;
        if (x.Id == "tonight") t.WriterBlocks.Add(!string.IsNullOrEmpty(story) ? new SentBlock { Id = x.Id, Title = x.Title, Text = text.Replace("{tonight}", story) } : Soon(x.Id, x.Title, "What is going on, what Grace and Trip each want, what they say when they want to hide it, and their secrets. Hidden here so that your evening is not spoiled."));
        else t.WriterBlocks.Add(new SentBlock { Id = x.Id, Title = x.Title, Text = text });
      }
      if (t.WriterBlocks.Count == 0) return t;
      t.WriterBlocks.Add(Soon("script", "The evening so far", "Everything that was said and done, as one long script. It starts empty, grows with every line, and all of it is read again before every answer: that is how they know what you said ten minutes ago."));
      SentBlock now = Soon("now", "What just happened", "Your last line, or what you did: a kiss, a knock, a long silence."),
        facts = Soon("facts", "Facts", "Where everybody stands, who has a glass, what time it is. This keeps them from talking about drinks that nobody has."),
        idea = Soon("idea", "One idea", small ? "One plain step from the drama manager: what happens now, or that the evening ends." : "At most one idea from the drama manager: what could happen next, what has been said often enough, which ending is near. The writer may ignore it.");
      if (small) t.WriterBlocks.AddRange(new[] { Soon("examples", "How it should sound", "Three short made-up examples that fit what you just did. Small models need to hear the tone."), facts, idea, now }); else t.WriterBlocks.AddRange(new[] { now, facts, idea });
      if (s.Drama == "cards") return t;
      if (s.DramaId.StartsWith("local:") ? !Verdicts.Directs(book.Paths, s.DramaId.Substring(6)) : s.DramaId.Length == 0 && small) {      // scene.py: only then a drama manager of its own
        t.DramaBlocks.Add(Soon("question", "One question now and then", "The story card leads this evening step by step. Every few turns " + t.Drama + " reads the writer's texts and the evening so far, and answers one question: what are you after? That helps to choose the ending."));
        return t;
      }
      foreach (PromptPart x in book.Drama) {
        string text = ScriptBook.Text(mine, x); if (text.Length > 0) t.DramaBlocks.Add(new SentBlock { Id = x.Id, Title = x.Title, Text = text });
        if (x.Id == "drama_setting") foreach (string id in new[] { "trip", "grace", "past" }) if (ScriptBook.Changed(mine, id)) t.DramaBlocks.Add(new SentBlock { Id = id, Title = book.Part(id, small).Title, Text = mine.Parts[id] });
      }
      t.DramaBlocks.Add(!string.IsNullOrEmpty(story) ? new SentBlock { Id = "situation", Title = "Tonight's story", Text = story } : Soon("situation", "Tonight's story", "The same story the writer gets, with all secrets."));
      t.DramaBlocks.Add(Soon("plan", "Its own plan", "Made while the game loads: what the evening is about, five things that can happen and four ways it can end. It drops whatever you make pointless."));
      t.DramaBlocks.Add(Soon("script", "The evening so far", "The same script the writer gets."));
      t.DramaBlocks.Add(Soon("question", "The question", "Asked every few turns: what are you after, what should happen next, what is worn out, and which ending is this evening honestly heading for?"));
      return t;
    }
    static SentBlock Soon(string id, string title, string text) { return new SentBlock { Id = id, Title = title, Text = text, Later = true }; }

    /// <summary>The secrets of a chosen story in plain sentences, as the writer gets them. Only read when the player asks for it.</summary>
    public static string Story(Paths p, string id) {
      try {
        object c = Json.Parse(File.ReadAllText(Path.Combine(p.Cards, id + ".json"))), g = Json.Get(c, "grace"), t = Json.Get(c, "trip");
        var l = new List<string> { Json.Str(c, "occasion"), Json.Str(c, "truth"), "Your part in it: " + Json.Str(c, "guest"), "Grace wants " + Json.Str(g, "wants").TrimEnd('.') + ". Trip wants " + Json.Str(t, "wants").TrimEnd('.') + ".",
          "When they want to hide it: Grace: " + Json.Str(g, "lie") + " Trip: " + Json.Str(t, "lie"), "Secrets: " + string.Join(" ", Json.Arr(c, "secrets").Select(delegate(object s) { return Json.Str(s, "truth"); }).ToArray()) };
        return string.Join("\n", l.Where(delegate(string x) { return x.Trim().Length > 0; }).ToArray());
      } catch (Exception) { return null; }
    }

    public string Copy(bool drama) { return string.Join("\r\n\r\n", (drama ? DramaBlocks : WriterBlocks).Select(delegate(SentBlock b) { return "[" + b.Title + (b.Later ? ": filled while you play" : "") + "]\r\n" + b.Text.Replace("\n", "\r\n"); }).ToArray()); }
  }
}
