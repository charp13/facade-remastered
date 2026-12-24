using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;

namespace FacadeLauncher {
  public enum CheckState { Ok, Info, Warn, Fail, Busy }

  public sealed class CheckItem {
    public string Id, Group, Title, Detail = "", FixLabel, FixNote;
    public string Short;            // "the voice engine is not installed": used in the one-line status
    public CheckState State = CheckState.Ok;
    public Modes Blocks;            // modes that cannot start while State == Fail
    public bool PlayFixes;          // PLAY does this by itself (start Ollama, load the model)
    public string[] Parts;          // the chosen parts that need this: writer, drama, grace, trip, fit; the page after PLAY offers somebody else (Choose.cs)
  }

  /// <summary>The strongest NVIDIA card. Driver, Cuda (7.5 = GTX 16, RTX 20): 0 = not said.</summary>
  public sealed class GpuInfo { public string Name; public int TotalMB, FreeMB, Driver; public double Cuda; }

  /// <summary>Everything one round of checks found out.</summary>
  public sealed class Report {
    public List<CheckItem> Items = new List<CheckItem>();
    public List<ModelInfo> Models = new List<ModelInfo>();
    public GpuInfo Gpu; public bool NoCard;     // NoCard: Windows has no NVIDIA driver, so there is no card to ask
    public bool OllamaUp, OllamaInstalled, GameRunning, OtherGame, VoiceReady, LargePicture;
    public string Key = "";                     // LauncherSettings.CheckKey of the settings that were checked
    public string Suggested = "";               // the player's own model that is suggested while they have not chosen one
    public string Writer = "local";             // who will really write: claude, deepseek or local; only differs from the choice with "the next best one takes over"
    public string WriterNote = "", VoiceNote = "";   // full sentences when somebody else takes over tonight
    public ClaudeInfo Claude;                   // null = not asked
    public bool DeepSeekKey, ElevenKey, SilentLines, Short;      // Short: other programs hold the graphics memory
    public ElevenInfo Eleven;                   // null = ElevenLabs has not answered (yet)
    public List<CheckItem> Quiet = new List<CheckItem>();   // only matter for a mode that is not chosen; not shown in the list

    /// <summary>What is wrong with a chosen part (writer, drama, grace, trip), or null.</summary>
    public CheckItem Trouble(string part) {
      return Items.FirstOrDefault(delegate(CheckItem i) { return i.Parts != null && i.Parts.Contains(part) && (i.State == CheckState.Fail || i.State == CheckState.Warn && !i.PlayFixes); });
    }
    public bool Any(string id, CheckState s) { return Items.Any(delegate(CheckItem i) { return i.Id == id && i.State == s; }); }
  }

  public sealed class Readiness {
    public Modes Mode, Alternatives;
    public bool CanPlay;
    public CheckState State;
    public string Text = "";
    public List<string> Reasons = new List<string>();
    public bool Choice;             // everything that is missing is a chosen part: the player can choose somebody else

    public static Readiness For(Modes mode, Report r) {
      var x = new Readiness { Mode = mode, State = CheckState.Ok, CanPlay = true };
      x.Reasons = Blockers(mode, r);
      foreach (Modes m in new[] { Modes.Remaster, Modes.Enhanced, Modes.Classic }) if (m != mode && Blockers(m, r).Count == 0) x.Alternatives |= m;
      if (r.GameRunning) { x.State = CheckState.Info; x.CanPlay = false; x.Text = "The evening is already under way in the game window."; return x; }
      if (r.OtherGame) { x.State = CheckState.Fail; x.CanPlay = false; x.Text = "Another copy of Façade is running. Close it first."; return x; }
      string name = LauncherSettings.ModeName(mode);
      if (x.Reasons.Count > 0) {
        x.State = CheckState.Fail; x.CanPlay = false;
        x.Choice = r.Items.All(delegate(CheckItem i) { return i.State != CheckState.Fail || (i.Blocks & mode) == 0 || i.Parts != null; });
        if (x.Choice) {
          x.State = CheckState.Warn;
          x.Text = char.ToUpperInvariant(x.Reasons[0][0]) + x.Reasons[0].Substring(1) + (x.Reasons.Count > 1 ? ", and " + (x.Reasons.Count - 1) + " more" : "") + ". PLAY shows what you can do.";
          return x;
        }
        x.Text = name + " can't start yet: " + x.Reasons[0] + (x.Reasons.Count > 1 ? ", and " + (x.Reasons.Count - 1) + " more." : ".");
        return x;
      }
      if (mode == Modes.Remaster && (r.WriterNote.Length > 0 || r.VoiceNote.Length > 0)) {
        x.State = CheckState.Warn; x.Text = "You can play. " + (r.WriterNote + " " + r.VoiceNote).Trim(); return x;
      }
      if (mode != Modes.Classic && r.Short) { x.State = CheckState.Warn; x.Text = "You can play, but other programs use the graphics card. Close games and video apps first."; return x; }
      if (r.SilentLines) { x.State = CheckState.Warn; x.Text = "You can play, but somebody has no voice and the subtitles are off."; return x; }
      if (mode == Modes.Remaster && !r.Items.Any(delegate(CheckItem i) { return i.Id == "running"; })) { x.Text = "Everything is ready. Grace and Trip are expecting you."; return x; }
      if (mode == Modes.Classic) { x.Text = "Ready. No AI tonight, just the 2005 game."; return x; }
      bool down = !r.OllamaUp, cold = r.Items.Any(delegate(CheckItem i) { return i.Id == "loaded" && i.State != CheckState.Ok; });
      if (down) { x.State = CheckState.Info; x.Text = "Ready. Ollama is not running yet; PLAY starts it and loads the model."; }
      else if (cold) { x.State = CheckState.Info; x.Text = "Ready. PLAY loads the AI model first, which can take a minute."; }
      else x.Text = "Everything is ready. Grace and Trip are expecting you.";
      return x;
    }

    static List<string> Blockers(Modes m, Report r) {
      return r.Items.Concat(r.Quiet).Where(delegate(CheckItem i) { return i.State == CheckState.Fail && (i.Blocks & m) != 0; })
        .Select(delegate(CheckItem i) { return i.Short ?? i.Title; }).ToList();
    }
  }

  public sealed class Checker {
    readonly Paths paths;
    GpuInfo gpu; DateTime gpuAt;
    List<ModelInfo> lastModels = new List<ModelInfo>();
    public Checker(Paths p) { paths = p; }

    public const string G1 = "The game", G2 = "The AI parts", G3 = "Who writes and who leads", G5 = "Who speaks", G4 = "This PC";
    static readonly string[] Links = { "animation", "cursors", "nlu", "Sounds", "textures" };

    public Report Run(LauncherSettings s) {
      Report r = Look(s); if (s.Mode != Modes.Classic) return r;
      // Classic plays without any AI: what is missing there is a note. It still tells that the other two versions cannot start
      foreach (CheckItem i in r.Items.Where(delegate(CheckItem x) { return x.Group == G3 && x.State != CheckState.Ok || x.State == CheckState.Fail && x.Blocks != Modes.None && (x.Blocks & Modes.Classic) == 0; })) {
        if (i.State == CheckState.Fail) r.Quiet.Add(new CheckItem { Id = i.Id, State = i.State, Blocks = i.Blocks, Title = i.Title, Short = i.Short });
        i.State = CheckState.Info; i.Detail = (i.Id == "running" ? "Not running." : i.Detail) + " Classic does not need it.";
      }
      return r;
    }

    /// <summary>When the checks themselves fail: says so, and leaves every version playable.</summary>
    public static Report Broken(LauncherSettings s, Exception e) {
      var r = new Report { Key = s.CheckKey };
      r.Items.Add(new CheckItem { Id = "checks", Group = G1, Title = "The checks", State = CheckState.Warn, Short = "the checks did not work", Detail = "One of the checks did not work (" + e.GetBaseException().Message.TrimEnd('.') + "). You can press PLAY anyway. If this stays, please report it with logs\\launcher.log." });
      return r;
    }

    Report Look(LauncherSettings s) {
      var r = new Report { Key = s.CheckKey, DeepSeekKey = Cloud.HasKey(), ElevenKey = Eleven.HasKey(), Eleven = Eleven.HasKey() ? Eleven.Last : null };
      Action<CheckItem> add = r.Items.Add;
      var procs = new GameProcs(paths);
      int engines = procs.OurEngines().Count, javas = procs.OurJava().Count;
      r.GameRunning = engines > 0;
      r.OtherGame = !r.GameRunning && procs.OtherEngines().Count > 0;

      add(Files());
      add(LinksCheck());
      add(Labels());
      add(ModBuilt());
      add(Display(s, r));
      add(Running(engines, javas, r.OtherGame));
      add(Helper(s));
      add(Overlay());
      add(Scene());
      add(SlotsCheck());
      add(Cards());
      r.NoCard = NoNvidia;

      var starter = new OllamaStarter(paths.OllamaOverride);
      r.OllamaInstalled = starter.Dir != null;
      r.Gpu = Gpu();
      if (s.ModelOpen && s.Mode != Modes.Classic) {      // nobody has chosen a model of this PC yet: suggest one that is there
        s = s.Clone(); s.Model = LauncherSettings.DefaultModel; ReadModels(s, r, null);
        r.Suggested = OwnModels.Best(s, r, paths) ?? ""; if (r.Suggested.Length > 0) s.Model = r.Suggested; r.Key = s.CheckKey;
      }
      bool ai = s.Mode != Modes.Classic, remaster = s.Mode == Modes.Remaster;
      string writer = s.WriterId, drama = s.DramaId;
      Func<string, string[]> parts = delegate(string brain) { return new[] { writer.StartsWith(brain) ? "writer" : "", drama.StartsWith(brain) ? "drama" : "" }.Where(delegate(string x) { return x.Length > 0; }).ToArray(); };
      string[] pc = parts("claude:"), pd = parts("deepseek:"), pl = parts("local:");
      r.Writer = writer.Substring(0, writer.IndexOf(':'));
      if (remaster) r.Claude = ClaudeCode.Check(false, CancellationToken.None);
      CheckItem claude = null;
      if (pc.Length > 0) add(claude = ClaudeCheck(s, r, pc));
      if (pd.Length > 0 || s.Auto && r.Writer == "claude") add(DeepSeekCheck(s, r, pd));
      if (s.Auto && remaster) {        // the player wants somebody to take over: say who
        string bad = r.Writer == "claude" && !r.Claude.Usable ? r.Claude.Why : r.Writer == "deepseek" && !r.DeepSeekKey ? "No DeepSeek key is stored" : "";
        if (bad.Length > 0) {
          r.Writer = r.Writer == "claude" && r.DeepSeekKey ? "deepseek" : "local";
          r.WriterNote = bad + ", so " + (r.Writer == "deepseek" ? "DeepSeek" : ModelInfo.Short(s.Model) + " on this PC") + " writes tonight.";
          if (r.Writer == "local") pl = new[] { "writer" }.Concat(pl).Distinct().ToArray();
        }
      }
      if (pl.Length == 0 && remaster) {
        if (!r.OllamaInstalled) r.Quiet.Add(new CheckItem { Id = "ollama", State = CheckState.Fail, Blocks = Modes.Enhanced, Short = "Ollama is not installed" });
        ReadModels(s, r, null);
        Speakers(s, r);
        add(MemoryCheck(s, r, false)); add(VramCheck(s, r, r.OllamaUp ? Held(new OllamaClient(s.Url)) : 0)); add(Disk());
        return r;
      }

      var client = new OllamaClient(s.Url);
      add(new CheckItem { Id = "ollama", Group = G3, Title = "Ollama installed", State = starter.Dir != null ? CheckState.Ok : CheckState.Fail, Parts = pl,
        Detail = starter.Dir ?? "Ollama runs the language model on this PC. It is a free, separate program.", Short = "Ollama is not installed",
        FixLabel = starter.Dir != null ? null : "Get Ollama", FixNote = "Opens ollama.com in your browser.", Blocks = Modes.Ai });
      if (!client.Local) {
        add(new CheckItem { Id = "url", Group = G3, Title = "AI stays on this PC", State = CheckState.Fail, Short = "the AI address points to another computer",
          Detail = "The settings point to " + s.Url + ". This launcher only talks to Ollama on this PC.", FixLabel = "Use this PC", Blocks = Modes.Ai });
      }
      string ver = client.Local ? client.Version() : null;
      r.OllamaUp = ver != null; bool there = !r.OllamaUp && client.Local && OllamaStarter.Somebody(client.Base);
      add(new CheckItem { Id = "running", Group = G3, Title = "Ollama running", State = r.OllamaUp ? CheckState.Ok : CheckState.Warn,
        Detail = r.OllamaUp ? "Version " + ver + " answers at " + s.Url + (OllamaStarter.Ours ? ". This launcher started it and closes it again." : "") : there ? "It is there but does not answer yet, because this computer is very busy. PLAY waits for it." : "Not running. PLAY starts it for you.",
        FixLabel = r.OllamaUp || there || starter.Dir == null ? null : "Start now", PlayFixes = true });
      ModelInfo chosen = null; LoadedModel loaded = null; bool any = false;
      ReadModels(s, r, client);
      if (r.OllamaUp) try { foreach (LoadedModel l in client.Loaded()) { any = true; if (ModelInfo.Same(l.Name, s.Model)) loaded = l; } } catch (OllamaException) { }
      foreach (ModelInfo m in r.Models) if (ModelInfo.Same(m.Name, s.Model)) chosen = m;
      bool local = r.Writer == "local";
      if (local) add(ModelCheck(s, r, chosen, s.Model, "writer"));
      if (drama.StartsWith("local:")) add(ModelCheck(s, r, r.Models.FirstOrDefault(delegate(ModelInfo m) { return ModelInfo.Same(m.Name, drama.Substring(6)); }), drama.Substring(6), "drama"));
      if (local || !remaster) add(LoadedCheck(s, r, chosen, loaded));
      // neither Claude nor DeepSeek nor a model here: say so in the first place
      if (claude != null && claude.State == CheckState.Warn && r.Items.Any(delegate(CheckItem i) { return i.Group == G3 && i != claude && i.State == CheckState.Fail; })) claude.State = CheckState.Fail;
      Speakers(s, r);
      add(MemoryCheck(s, r, !any));
      if (ai && r.Gpu != null) {
        Fit f = Fit.Of(s, r, paths);
        if (!f.Ok && f.Sure) add(Crowded(s, r, f));
      }
      add(VramCheck(s, r, r.OllamaUp ? Held(client) : 0));
      add(Disk());
      return r;
    }

    /// <summary>More than the empty graphics card holds.</summary>
    CheckItem Crowded(LauncherSettings s, Report r, Fit f) {
      var i = new CheckItem { Id = "fit", Group = G4, Title = "Room on the graphics card", State = CheckState.Fail, Blocks = s.Mode, Parts = new[] { "fit" }, Short = "tonight's choices are too much for the graphics card", Detail = f.Text(r) };
      if (!s.Auto || s.Mode != Modes.Remaster || !s.Uses("breeze")) return i;
      string v = Fit.Instead(s, r, paths); if (v == null) return i;
      i.State = CheckState.Warn; i.Detail += " " + char.ToUpperInvariant(Speaker.ModelName(v)[0]) + Speaker.ModelName(v).Substring(1) + (v == "kokoro" ? " takes over." : " take over."); r.VoiceNote = "The acting voices do not fit next to the model, so " + (v == "kokoro" ? "the Kokoro voices" : "the smaller Qwen3 voices") + " speak tonight.";
      return i;
    }

    /// <summary>Installed models: from Ollama while it runs, else from its folder on the disk.</summary>
    void ReadModels(LauncherSettings s, Report r, OllamaClient client) {
      if (client == null) { client = new OllamaClient(s.Url); r.OllamaUp = r.OllamaInstalled && client.Local && client.Version() != null; }
      if (r.OllamaUp) try { r.Models = lastModels = client.Models(); return; } catch (OllamaException) { }
      r.Models = lastModels.Count > 0 || !r.OllamaInstalled ? lastModels : OllamaDisk.Models();
    }

    static string Does(LauncherSettings s, string[] parts) { return parts.Length == 2 || s.Drama == "same" && parts.Contains("writer") ? "writes the dialogue and runs the drama" : parts.Contains("drama") ? "runs the drama" : "writes the dialogue"; }

    CheckItem ClaudeCheck(LauncherSettings s, Report r, string[] parts) {
      ClaudeInfo c = r.Claude;
      var i = new CheckItem { Id = "claude", Group = G3, Title = "Claude " + Does(s, parts), Blocks = Modes.Remaster, Parts = parts };
      if (ClaudeCode.OwnKey && c.State != ClaudeState.Missing) { i.State = CheckState.Info; i.Detail = "An API key for Claude is set on this computer, and Claude Code uses it: that is billed by use, not by your plan. What you type in the game is sent to Claude."; return i; }
      if (c.State == ClaudeState.Ok) { i.Detail = "Claude Code is signed in" + (c.Plan.Length > 0 ? " (" + c.Plan + " plan)" : "") + ". What you type in the game is sent to Claude."; return i; }
      if (c.State == ClaudeState.Unknown) { i.State = CheckState.Info; i.Detail = "Claude Code is installed but does not say whether it is signed in. PLAY finds out."; return i; }
      i.State = s.Auto ? CheckState.Warn : CheckState.Fail; i.Short = c.Why; i.Detail = c.Why + ".";
      if (s.Auto) i.Detail += !parts.Contains("writer") ? " Until then tonight's story card leads." : r.DeepSeekKey ? " Until then DeepSeek writes." : " Until then a model on this PC writes, if there is one.";
      i.FixLabel = c.State == ClaudeState.Missing ? "Get Claude" : "Sign in";
      i.FixNote = c.State == ClaudeState.Missing ? "Opens the installation page in your browser." : "Opens Claude Code's own sign-in.";
      return i;
    }

    CheckItem DeepSeekCheck(LauncherSettings s, Report r, string[] parts) {
      var i = new CheckItem { Id = "cloud", Group = G3, FixLabel = r.DeepSeekKey ? "Change key" : "Add key", Parts = parts };
      if (parts.Length == 0) {
        i.Title = "DeepSeek can take over"; i.State = r.DeepSeekKey ? CheckState.Ok : CheckState.Info;
        i.Detail = r.DeepSeekKey ? "Used only when Claude cannot answer; then what you type is sent to DeepSeek." : "Optional: with a DeepSeek key it can take over when Claude cannot answer.";
        return i;
      }
      i.Title = "DeepSeek " + Does(s, parts); i.Blocks = Modes.Remaster; i.Short = "no DeepSeek key is stored"; i.State = r.DeepSeekKey ? CheckState.Ok : s.Auto ? CheckState.Warn : CheckState.Fail;
      i.Detail = r.DeepSeekKey ? "Your key is stored, encrypted for your Windows account. What you type in the game is sent to DeepSeek." : "DeepSeek needs an API key from platform.deepseek.com.";
      return i;
    }

    /// <summary>One entry per kind of voice that is chosen.</summary>
    void Speakers(LauncherSettings s, Report r) {
      VoiceEngine v = VoiceEngine.Find(paths); r.VoiceReady = v.Installed;
      if (s.Mode == Modes.Classic) return;
      Func<Func<Speaker, bool>, List<string>> who = delegate(Func<Speaker, bool> f) { return Speaker.Both.Where(delegate(string w) { return f(s.Of(w)); }).ToList(); };
      List<string> el = who(delegate(Speaker x) { return x.Model == "elevenlabs"; }), here = who(delegate(Speaker x) { return x.Neural; }), win = who(delegate(Speaker x) { return x.Model == "windows"; }), none = who(delegate(Speaker x) { return x.Model == "none"; });
      r.SilentLines = none.Count > 0 && !s.Subtitles;
      if (el.Count > 0) {
        var i = new CheckItem { Id = "eleven", Group = G5, Title = "ElevenLabs speaks for " + Names.People(el), FixLabel = r.ElevenKey ? "Change key" : "Add key", Parts = el.ToArray(), Blocks = Modes.Ai };
        string why = r.ElevenKey ? (r.Eleven == null ? "" : r.Eleven.Why) : "no ElevenLabs key is stored";
        if (why.Length > 0) {
          i.State = CheckState.Fail; i.Short = why; i.Detail = char.ToUpper(why[0]) + why.Substring(1) + ".";
          if (s.Auto && v.Installed) { i.State = CheckState.Warn; i.Detail += " Until then the voices of this PC speak."; r.VoiceNote = char.ToUpper(why[0]) + why.Substring(1) + ", so the voices of this PC speak tonight."; }
        } else {
          string more = r.Eleven == null ? "" : r.Eleven.Trouble.Length > 0 ? " " + char.ToUpper(r.Eleven.Trouble[0]) + r.Eleven.Trouble.Substring(1) + " just now." : r.Eleven.Left >= 0 ? " " + r.Eleven.Credits : " This key does not show the remaining credits; PLAY tries it out.";
          i.Detail = "The lines of " + Names.People(el) + " are sent to ElevenLabs." + more;
        }
        r.Items.Add(i);
      }
      if (here.Count > 0) {
        var i = new CheckItem { Id = "voice", Group = G5, Title = "Voices on this PC", Blocks = Modes.Ai, Parts = here.ToArray() };
        List<string> gone = here.Where(delegate(string w) { return !v.Has(s.Of(w).Model); }).ToList(), odd = here.Where(delegate(string w) { return !v.Can(s.Of(w).Model, s.Of(w).Voice); }).ToList();
        i.Detail = string.Join(" ", here.Select(delegate(string w) { return Names.Voice(paths, s, w) + " speaks for " + Speaker.Person(w) + "."; }).ToArray());
        if (!v.Installed) { i.State = CheckState.Fail; i.Short = "the realistic voices are not installed"; i.Detail = v.Detail; }
        else if (gone.Count > 0) { string m = Speaker.ModelName(s.Of(gone[0]).Model); i.State = CheckState.Fail; i.Parts = gone.ToArray(); i.Short = m + (m == "Kokoro" ? " is" : " are") + " not installed"; i.Detail = char.ToUpper(m[0]) + m.Substring(1) + (m == "Kokoro" ? " is" : " are") + " missing. Installing downloads several gigabytes."; }
        else if (odd.Count > 0) { i.State = CheckState.Fail; i.Parts = odd.ToArray(); i.Short = "there is no voice called " + Names.Voice(paths, s, odd[0]); i.Detail = "There is no voice called " + Names.Voice(paths, s, odd[0]) + "."; }
        if (gone.Count > 0 && Kit.Here(paths)) Offered(i, gone, s, r, v);
        else if ((!v.Installed || gone.Count > 0) && File.Exists(paths.VoiceBuild)) i.FixLabel = "Install";
        r.Items.Add(i);
      }
      if (win.Count > 0) {
        List<string> gone = win.Where(delegate(string w) { return !WindowsVoices.Names().Contains(s.Of(w).Voice); }).ToList();
        var i = new CheckItem { Id = "winvoice", Group = G5, Title = "Windows voices", Blocks = Modes.Ai, Parts = win.ToArray(), Detail = string.Join(" ", win.Select(delegate(string w) { return Names.Voice(paths, s, w) + " speaks for " + Speaker.Person(w) + "."; }).ToArray()) };
        if (gone.Count > 0) { i.State = CheckState.Fail; i.Parts = gone.ToArray(); i.Short = "Windows has no voice called " + Names.Voice(paths, s, gone[0]); i.Detail = i.Short + "."; }
        r.Items.Add(i);
      }
      if (none.Count > 0) r.Items.Add(new CheckItem { Id = "silent", Group = G5, Title = Names.People(none) + (none.Count == 1 ? " has" : " have") + " no voice", State = r.SilentLines ? CheckState.Warn : CheckState.Info,
        Detail = r.SilentLines ? "The subtitles are off too, so you will miss what is said." : "You chose subtitles only." });
    }

    /// <summary>The part the installer opens with for voices that are missing: the chosen one, or the best one that can run here instead. null = nothing to add: what is there has to be mended.</summary>
    public static string VoicePart(Paths p, LauncherSettings s, Report r, VoiceEngine v) {
      string part = Speaker.Both.Select(delegate(string w) { return s.Of(w); }).Where(delegate(Speaker x) { return x.Neural && !v.Has(x.Model); }).Select(delegate(Speaker x) { return Kit.PartOf(x.Model); }).FirstOrDefault();
      if (part == null || Kit.Has(p, part)) return null;
      return Kit.Why(p, part, r).Length == 0 ? part : Kit.Next(p, r, delegate(string x) { return v.Has(Kit.ModelOf(p, x)); });
    }

    /// <summary>In an installation: what is missing, what that costs, and what could speak instead when it cannot run here.</summary>
    void Offered(CheckItem i, List<string> gone, LauncherSettings s, Report r, VoiceEngine v) {
      string want = Kit.PartOf(s.Of(gone[0]).Model), part = VoicePart(paths, s, r, v), no = Kit.Why(paths, want, r);
      i.Parts = gone.ToArray(); i.Short = Kit.Name(want).Replace("The ", "the ") + " are not installed";
      if (Kit.Has(paths, want)) { i.Short = Kit.Name(want).Replace("The ", "the ") + " are not complete"; i.Detail = Kit.Name(want) + " are installed, but some of their files are missing."; i.FixLabel = "Repair (up to " + Kit.Size(want).Replace("about ", "") + ")"; return; }
      i.Detail = Kit.Name(want) + " are not installed." + (part == want ? " " + Kit.Cost(want) : " " + no + (part != null ? " " + Kit.Name(part) + " can speak instead. " + Kit.Cost(part) : ""));
      if (part != null) i.FixLabel = part == want ? "Install" : part == "breeze" ? "Get the acting voices" : part == "qwen" ? "Get Qwen3" : "Get Kokoro";
    }

    CheckItem Overlay() {
      var i = new CheckItem { Id = "overlay", Group = G2, Title = "Subtitles and mod menu", Detail = "The helper that draws over the game is in place." };
      if (File.Exists(paths.OverlayHelper)) return i;
      i.State = CheckState.Warn; i.Detail = Path.GetFileName(paths.OverlayHelper) + " is missing. Without it there are no subtitles and the Insert key does nothing.";
      if (Kit.Here(paths)) i.FixLabel = "Repair"; else if (File.Exists(paths.P(@"util\build_helper.ps1"))) i.FixLabel = "Build";
      return i;
    }

    CheckItem Files() {
      var miss = new List<string>();
      foreach (string f in new[] { paths.Engine, paths.EngineDll, paths.Java, Path.Combine(paths.Jre, @"lib\rt.jar") }) if (!File.Exists(f)) miss.Add(Path.GetFileName(f));
      return new CheckItem { Id = "files", Group = G1, Title = "Game files", State = miss.Count == 0 ? CheckState.Ok : CheckState.Fail, Blocks = Modes.All, FixLabel = miss.Count > 0 && Kit.Here(paths) ? "Repair" : null,
        Short = "game files are missing", Detail = miss.Count == 0 ? "The game engine and its Java are in place." : "Missing: " + string.Join(", ", miss) + (Kit.Here(paths) ? ". The repair takes them from your original game. If this comes back, a virus scanner may be removing them." : ". Copy them back from a backup of this folder.") };
    }

    CheckItem LinksCheck() {
      var miss = new List<string>(); var borrowed = new List<string>();
      foreach (string n in Links) {
        string d = Path.Combine(paths.GameDir, n);
        bool ok = false;
        try { ok = Directory.Exists(d) && Directory.EnumerateFileSystemEntries(d).Any(); } catch (Exception) { }
        if (!ok) miss.Add(n);
        else if ((n == "Sounds" || n == "animation") && !File.Exists(Path.Combine(d, ".mod-owned"))) borrowed.Add(n);
      }
      var i = new CheckItem { Id = "links", Group = G1, Title = "Pictures, sounds and animations" };
      if (miss.Count > 0) {
        i.State = CheckState.Fail; i.Blocks = Modes.All; i.Short = "some game folders are missing";
        bool orig = Directory.Exists(Path.Combine(paths.Original, @"util\sources\facade"));
        i.Detail = "Not found: " + string.Join(", ", miss) + (orig ? "." : ". The original Façade is not at " + paths.Original + "; install it there first.");
        if (Kit.Here(paths)) { i.Detail = "Not found: " + string.Join(", ", miss) + "."; i.FixLabel = "Repair"; } else if (orig) i.FixLabel = "Reconnect";
      } else if (borrowed.Count > 0) {
        i.State = CheckState.Fail; i.Blocks = Modes.Remaster; i.Short = "the mod needs its own copy of the sounds";
        i.Detail = "The " + string.Join(" and ", borrowed) + (borrowed.Count == 1 ? " folder still belongs" : " folders still belong") + " to the original game. Remastered writes new voices, so it needs its own copy (about 950 MB).";
        i.FixLabel = "Make a copy";
      } else i.Detail = "All five folders are there.";
      return i;
    }

    public IEnumerable<string> LabelFiles() { return new[] { paths.Engine, paths.Java, paths.Javaw, paths.OverlayHelper, paths.VenvPython, paths.VenvPythonw, Path.Combine(paths.VoiceDir, @"venv\Scripts\python.exe") }.Where(File.Exists); }

    CheckItem Labels() {
      var i = new CheckItem { Id = "labels", Group = G1, Title = "Windows permissions", Detail = "The game, its Java, the mod menu and the AI helper run at the same level." };
      if (Native.ProcessLevel() < Native.Medium) {
        i.State = CheckState.Fail; i.Blocks = Modes.Ai; i.Short = "the launcher runs with too few rights";
        i.Detail = "This launcher was started by a sandboxed program, so the game would be too. Start it from Explorer or the desktop.";
        return i;
      }
      var low = LabelFiles().Where(delegate(string f) { return Native.FileLevel(f) != Native.Medium; }).ToList();
      if (low.Count == 1 && low[0] == paths.OverlayHelper) {
        i.State = CheckState.Warn; i.Detail = "Windows runs " + Path.GetFileName(low[0]) + " at a lower level than the game, so the Insert key cannot open the mod menu."; i.FixLabel = "Fix";
      } else if (low.Count > 0) {
        bool game = low.Any(delegate(string f) { return f == paths.Engine || f == paths.Java || f == paths.Javaw; });
        i.State = CheckState.Fail; i.Blocks = game ? Modes.All : Modes.Ai; i.Short = "Windows runs parts of the game at different levels";
        i.Detail = "Marked as untrusted by Windows: " + string.Join(", ", low.Select(Path.GetFileName)) + ". The game would hang while loading, or the voices would stay silent.";
        i.FixLabel = "Fix";
      }
      return i;
    }

    CheckItem ModBuilt() {
      bool ok = File.Exists(Path.Combine(paths.ModClasses, "Main.class")) && File.Exists(Path.Combine(paths.ModClasses, "ModBackend.class"));
      var i = new CheckItem { Id = "mod", Group = G1, Title = "The mod inside the game", Blocks = Modes.Ai };
      if (!ok) { i.State = CheckState.Fail; i.Short = "the mod is not built"; i.Detail = Kit.Here(paths) ? "Some of the mod's files are missing." : "The mod's Java files have not been built yet. Building needs the Java 17 JDK."; i.FixLabel = Kit.Here(paths) ? "Repair" : "Build"; return i; }
      if (File.Exists(paths.SafeMode)) {
        i.State = CheckState.Fail; i.Short = "safe mode is on"; i.Detail = "Safe mode is on, so the game starts without the mod."; i.FixLabel = "Turn it off"; i.Id = "safemode"; return i;
      }
      i.Detail = "Built " + File.GetLastWriteTime(Path.Combine(paths.ModClasses, "Main.class")).ToString("d MMMM, HH:mm", System.Globalization.CultureInfo.InvariantCulture) + ".";
      return i;
    }

    /// <summary>The display layer (notes/display.md). Never blocks: without it the game has its old small window.</summary>
    CheckItem Display(LauncherSettings s, Report r) {
      var i = new CheckItem { Id = "display", Group = G1, Title = "Large, sharp picture" };
      string name = null;
      try { if (File.Exists(paths.DisplayDll)) name = FileVersionInfo.GetVersionInfo(paths.DisplayDll).ProductName ?? ""; } catch (Exception) { }
      r.LargePicture = name == "Facade Remastered display";
      if (r.LargePicture) { i.Detail = s.Picture == "original" ? "Installed, but switched off in Settings." : "Installed. F11 switches between full screen and window during the game."; return i; }
      i.State = CheckState.Info;
      if (name != null) { i.Detail = "Another DINPUT8.dll lies in the game folder, so the game runs in its old small window."; return i; }
      i.Detail = "Not installed. The game runs in its old small window.";
      if (Kit.Here(paths)) i.FixLabel = Kit.Has(paths, "picture") ? "Repair" : "Install";
      else if (File.Exists(paths.DisplayBuild)) { i.FixLabel = "Build"; i.FixNote = "Needs Visual Studio with the C++ tools, unless it was built before."; }
      return i;
    }

    CheckItem Running(int engines, int javas, bool other) {
      var i = new CheckItem { Id = "game", Group = G1, Title = "No other copy running", Detail = "Nothing is in the way." };
      if (engines > 0) { i.State = CheckState.Info; i.Title = "Façade is running"; i.Detail = "The launcher waits until you close the game."; if (javas == 0) { i.State = CheckState.Warn; i.Detail = "The game window is open but no evening is running: either its end menu, or it is stuck."; i.FixLabel = "Close the game"; } }
      else if (javas > 0) { i.State = CheckState.Warn; i.Title = "Leftovers of the last evening"; i.Detail = "The game is closed but its Java is still running."; i.FixLabel = "Close them"; }
      else if (other) { i.State = CheckState.Fail; i.Blocks = Modes.All; i.Short = "another copy of Façade is running"; i.Title = "Another copy of Façade is running"; i.Detail = "Two running copies disturb each other. Close the other one first."; }
      return i;
    }

    CheckItem Helper(LauncherSettings s) {
      bool py = File.Exists(paths.VenvPythonw), script = File.Exists(Path.Combine(paths.Llm, "facade_llm.py"));
      var i = new CheckItem { Id = "helper", Group = G2, Title = "AI helper", Blocks = Modes.Ai, Detail = "Installed in util\\mod\\llm." };
      if (!py || !script) {
        i.State = CheckState.Fail; i.Short = "the AI helper is not installed"; i.Detail = "The program that connects the game to the language model is not installed. " + (Kit.Here(paths) ? "Installing downloads about 40 MB." : "Installing needs Python and downloads a few packages.");
        i.FixLabel = Kit.Here(paths) ? "Install (40 MB)" : "Install";
        return i;
      }
      if ((s.WriterId.StartsWith("deepseek:") || s.DramaId.StartsWith("deepseek:")) && !Cloud.HelperHere(paths)) {
        i.State = CheckState.Fail; i.Short = "a part of the AI helper is missing"; i.Detail = "The part that talks to DeepSeek is missing."; i.FixLabel = Kit.Here(paths) ? Kit.RepairAi : "Install";
        return i;
      }
      string other = "";
      try { other = PropsFile.Load(paths.Settings).Get("ai.helper.cmd", "").Trim(); } catch (Exception) { }
      if (other.Length > 0) {
        i.Id = "helpercmd"; i.State = CheckState.Warn; i.Detail = "A stand-in from testing is set instead of the real AI helper (" + Path.GetFileName(other.Split('|').Last()) + "), so the answers are not real.";
        i.FixLabel = "Use the real one";
      }
      return i;
    }

    CheckItem Scene() {
      bool java = File.Exists(Path.Combine(paths.ModClasses, "ModScene.class"));
      bool py = false;
      try {
        string d = Path.Combine(paths.Llm, "facadellm");
        py = Directory.Exists(d) && (Directory.EnumerateFileSystemEntries(d, "scene*").Any() || Directory.EnumerateFileSystemEntries(d, "brain*").Any());
      } catch (Exception) { }
      var i = new CheckItem { Id = "scene", Group = G2, Title = "Live story engine", Blocks = Modes.Remaster, Detail = "Writes the evening while you play." };
      if (java && py) return i;
      i.State = CheckState.Fail; i.Short = "the live story engine is not built";
      bool srcJava = File.Exists(paths.P(@"src\facade\ModScene.java"));
      bool srcPy = false;
      try { srcPy = Directory.EnumerateFileSystemEntries(paths.P(@"src\llm\facadellm"), "scene*").Any() || Directory.EnumerateFileSystemEntries(paths.P(@"src\llm\facadellm"), "brain*").Any(); } catch (Exception) { }
      if (Kit.Here(paths)) { i.Detail = "Some of its files are missing."; i.FixLabel = "Repair"; }
      else if ((java || srcJava) && (py || srcPy)) { i.Detail = "Its files are here but not built into the game yet."; i.FixLabel = "Build"; }
      else i.Detail = "This version of the mod does not contain it yet. Enhanced and Classic work without it.";
      return i;
    }

    CheckItem SlotsCheck() {
      var i = new CheckItem { Id = "slots", Group = G2, Title = "Voice slots", Blocks = Modes.Remaster };
      string why = null;
      try {
        if (!File.Exists(paths.Slots)) why = "The list of places for new voice lines has not been made yet.";
        else {
          object o = Json.Parse(File.ReadAllText(paths.Slots));
          int g = Json.Arr(o, "grace").Length, t = Json.Arr(o, "trip").Length;
          string dir = Json.Str(o, "soundsDir").Replace('/', '\\').TrimEnd('\\');
          if (g == 0 || t == 0) why = "The list of places for new voice lines is empty.";
          else if (!string.Equals(dir, Path.Combine(paths.GameDir, "Sounds"), StringComparison.OrdinalIgnoreCase)) why = "The voice slots belong to another folder (" + dir + "). This happens after moving the mod.";
          else i.Detail = g + " for Grace, " + t + " for Trip.";
        }
      } catch (Exception e) { why = "The list of voice slots cannot be read: " + e.Message; }
      if (why != null) {
        i.State = CheckState.Fail; i.Short = "the voice slots are missing"; i.Detail = why;
        if ((Kit.Here(paths) || File.Exists(paths.P(@"util\build_slots.py"))) && File.Exists(paths.VenvPython)) i.FixLabel = "Prepare";
      }
      return i;
    }

    CheckItem Cards() {
      int n = StoryCard.Load(paths.Cards).Count;
      return new CheckItem { Id = "cards", Group = G2, Title = "Story cards", State = n > 0 ? CheckState.Ok : CheckState.Info,
        Detail = n > 0 ? n + (n == 1 ? " extra story" : " extra stories") + " to pick from." : "No extra stories yet. The original secrets and “Surprise me” are still there." };
    }

    CheckItem ModelCheck(LauncherSettings s, Report r, ModelInfo chosen, string name, string part) {
      var i = new CheckItem { Id = part == "drama" ? "dramamodel" : "model", Group = G3, Title = part == "drama" ? "Model that runs the drama" : "Model that writes", Blocks = Modes.Ai, Parts = new[] { part } };
      bool open = part == "writer" && s.ModelOpen;
      if (chosen != null) {
        i.Detail = ModelInfo.Short(chosen.Name) + (chosen.OnDisk ? " is installed." : ", " + chosen.GB.ToString("0.0", System.Globalization.CultureInfo.InvariantCulture) + " GB.") + (open ? " Suggested from your own models." : "") + (Verdicts.Rank(paths, chosen.Name) == Verdicts.Unknown ? " " + Verdicts.Untested : "");
        return i;
      }
      if (!r.OllamaUp && r.Models.Count == 0) { i.State = CheckState.Info; i.Detail = open ? "Your models show when Ollama runs. PLAY starts it." : ModelInfo.Short(name) + " is chosen. Ollama has to run before this can be checked."; return i; }
      i.State = CheckState.Fail; i.FixLabel = "Pick another"; string big = TooBig(name, r);
      if (open) { i.Short = r.Models.Count == 0 ? "there are no models in Ollama yet" : "no model on this PC fits the graphics card"; i.Detail = OwnModels.NoneText(r) + (big.Length > 0 ? " Claude or DeepSeek write better on this PC." : " Choose Claude or DeepSeek, or put a model into Ollama."); }
      else { i.Short = ModelInfo.Short(name) + " is not installed in Ollama"; i.Detail = name + " is not installed in Ollama." + (big.Length > 0 ? " " + big : ""); }
      // the only model that is ever downloaded from here, and never without a question that names the size
      if (part == "writer" && OwnModels.CanGet(r) && (open || ModelInfo.Same(name, LauncherSettings.DefaultModel))) { i.FixLabel = OwnModels.GetLabel; i.FixNote = "Asks once more before it downloads."; }
      return i;
    }

    /// <summary>The recommended model needs a card with 10 GB or more; said before anybody downloads it. "" = it fits, or nobody knows.</summary>
    public static string TooBig(string model, Report r) {
      if (r == null || r.Gpu == null || !ModelInfo.Same(model, LauncherSettings.DefaultModel) || LauncherSettings.DefaultModelMB <= r.Gpu.TotalMB - Fit.Desktop) return "";
      return "It needs " + GB(LauncherSettings.DefaultModelMB) + " of graphics memory, and the " + r.Gpu.Name + " can give " + GB(r.Gpu.TotalMB - Fit.Desktop) + ". Claude or DeepSeek write better on this PC.";
    }

    CheckItem LoadedCheck(LauncherSettings s, Report r, ModelInfo chosen, LoadedModel l) {
      var i = new CheckItem { Id = "loaded", Group = G3, Title = "Model in the graphics card", PlayFixes = true, State = CheckState.Info };
      if (s.Mode != Modes.Enhanced) { i.State = CheckState.Ok; i.Title = "Loading the model"; i.Detail = "The game loads it by itself while the curtain is closed."; return i; }
      if (l == null) { i.Detail = "Not loaded. PLAY loads it for you."; if (chosen != null && !r.GameRunning) i.FixLabel = "Load now"; return i; }
      int ctx = paths.NumCtx();
      if (l.Ctx > 0 && l.Ctx != ctx) { i.Detail = "Loaded with a different memory length (" + l.Ctx + " instead of " + ctx + "). PLAY reloads it."; i.FixLabel = "Reload"; return i; }
      if (l.Size > 0 && l.Vram < l.Size * 0.97) {
        i.State = CheckState.Warn;
        i.Detail = string.Format("Only {0:0} % fits in the graphics card, so answers will be slow. Close other programs or pick a smaller model.", 100.0 * l.Vram / l.Size);
        return i;
      }
      i.State = CheckState.Ok; i.Detail = "Loaded, " + GB(l.Vram / 1048576) + " in use."; return i;
    }

    public static string GB(long mib) { return (mib / 1024.0).ToString("0.0", System.Globalization.CultureInfo.InvariantCulture) + " GB"; }

    /// <summary>MB that Ollama's own loaded models take; they make room before the evening.</summary>
    static int Held(OllamaClient c) { try { return (int)(c.Loaded().Sum(delegate(LoadedModel l) { return l.Vram; }) / 1048576); } catch (OllamaException) { return 0; } }

    /// <summary>What is free right now. More than the whole card is the business of Crowded().</summary>
    CheckItem VramCheck(LauncherSettings s, Report r, int held) {
      var i = new CheckItem { Id = "vram", Group = G4, Title = "Graphics memory" };
      if (r.Gpu == null) { i.State = CheckState.Info; i.Detail = "Could not be measured (no NVIDIA tool found). The AI may still work, only slower."; return i; }
      i.Detail = GB(r.Gpu.FreeMB) + " free of " + GB(r.Gpu.TotalMB) + " on the " + r.Gpu.Name + ".";
      Fit f = Fit.Of(s, r, paths); int need = f.Need;
      if (!r.GameRunning && need > r.Gpu.FreeMB + held && (f.Ok || !f.Sure)) {
        i.State = CheckState.Warn; r.Short = true; i.Detail += " The evening needs about " + GB(need) + ", so close other games and video apps, or choose something smaller.";
      }
      return i;
    }

    /// <summary>strict: nothing in Ollama can make room any more, so too little is too little.</summary>
    CheckItem MemoryCheck(LauncherSettings s, Report r, bool strict) {
      var i = new CheckItem { Id = "memory", Group = G4, Title = "Memory" };
      long total, ram = SysMemory.FreeRamMB(out total), free = SysMemory.FreeCommitMB();
      if (free <= 0 || total <= 0) { i.State = CheckState.Info; i.Detail = "Could not be measured."; return i; }
      i.Detail = GB(ram) + " free of " + GB(total) + ".";
      bool here = s.Mode == Modes.Remaster ? r.Writer == "local" || s.LocalModels().Count > 0 : s.Mode == Modes.Enhanced;
      string who = s.LocalModels().Count > 0 ? s.LocalModels()[0] : s.Model;
      long need = (here ? LaunchFlow.NeedFreeMB : 0) + 3000;
      if (s.Mode != Modes.Classic && !r.GameRunning && free < need) {
        i.State = CheckState.Warn; i.Detail += " Windows can give programs only " + GB(free) + " more, page file included, and an evening needs about " + GB(need) + ". The biggest programs right now: " + SysMemory.Biggest(3) + ".";
        if (here && strict && s.Mode == Modes.Remaster && free < LaunchFlow.NeedFreeMB) { i.State = CheckState.Fail; i.Blocks = Modes.Remaster; i.Short = "there is not enough free memory for " + ModelInfo.Short(who); i.Parts = new[] { s.WriterId.StartsWith("local:") || s.DramaId.Length == 0 ? "writer" : "drama" }; }
      }
      return i;
    }

    CheckItem Disk() {
      var i = new CheckItem { Id = "disk", Group = G4, Title = "Disk space" };
      try {
        var d = new DriveInfo(Path.GetPathRoot(paths.Root));
        long mb = d.AvailableFreeSpace / 1048576;
        i.Detail = GB(mb) + " free on drive " + d.Name.TrimEnd('\\') + ".";
        if (mb < 500) { i.State = CheckState.Fail; i.Blocks = Modes.Ai; i.Short = "the disk is full"; i.Detail += " New voice lines need some room."; }
        else if (mb < 3000) { i.State = CheckState.Warn; i.Detail += " That is tight; free up a few gigabytes."; }
      } catch (Exception) { i.State = CheckState.Info; i.Detail = "Could not be measured."; }
      return i;
    }

    GpuInfo Gpu() {
      if ((DateTime.UtcNow - gpuAt).TotalSeconds >= 6) { gpu = ReadGpu(); gpuAt = DateTime.UtcNow; }
      return gpu;
    }

    public static GpuInfo GpuOverride;       // tests
    static readonly string Smi = Path.Combine(Environment.SystemDirectory, "nvidia-smi.exe");
    static bool NoNvidia { get { return GpuOverride == null && !File.Exists(Smi); } }
    public static GpuInfo ReadGpu() {
      if (GpuOverride != null) return GpuOverride;
      GpuInfo gpu = null;
      if (!File.Exists(Smi)) return null;
      int code; string o = Tool.Capture(Smi, "--query-gpu=name,memory.total,memory.free,driver_version,compute_cap --format=csv,noheader,nounits", 5000, out code);
      if (code != 0) return null;
      foreach (string line in o.Split('\n')) {
        string[] p = line.Split(','); int t, f;
        if (p.Length < 3 || !int.TryParse(p[1].Trim(), out t) || !int.TryParse(p[2].Trim(), out f)) continue;
        int driver = 0; double cuda = 0;
        if (p.Length > 4) { int.TryParse(p[3].Trim().Split('.')[0], out driver); double.TryParse(p[4].Trim(), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out cuda); }
        if (gpu == null || t > gpu.TotalMB) gpu = new GpuInfo { Name = p[0].Trim().Replace("NVIDIA GeForce ", ""), TotalMB = t, FreeMB = f, Driver = driver, Cuda = cuda };
      }
      return gpu;
    }

    /// <summary>One line about how a model fits beside the rest of tonight's choices, or "" when it does. set: what choosing it means.</summary>
    public static string FitNote(ModelInfo m, LauncherSettings s, Report r, Paths p, Action<LauncherSettings> set) {
      if (r.Gpu == null) return "";
      if (ModelNeeds.Of(m) > r.Gpu.TotalMB - Fit.Desktop) return "Too big for this graphics card.";
      LauncherSettings n = s.Clone(); set(n); Fit f = Fit.Of(n, r, p);
      return f.Partly ? "Thinks partly on the processor: slower, but the answers do not wait for it." : f.Ok ? "" : n.LocalModels().Count > 1 ? "Does not fit next to the other model" + (n.Uses("breeze") || n.Uses("qwen3") ? " and the voices." : ".") : "Does not fit next to " + (n.Uses("breeze") ? "the acting voices." : "the voices.");
    }
  }

  /// <summary>The one-click repairs. Each returns null on success or a plain sentence about what went wrong.</summary>
  public sealed class Fixer {
    readonly Paths paths;
    public Fixer(Paths p) { paths = p; }

    public string Run(string id, LauncherSettings s, Action<string> say, CancellationToken ct) {
      try {
        switch (id) {
          case "files": return Kit.Mend(paths, "game", say, ct);
          case "links": {
            if (Kit.Here(paths)) return Kit.Mend(paths, "game,slots", say, ct);
            var report = new Checker(paths).Run(s);
            CheckItem it = report.Items.First(delegate(CheckItem c) { return c.Id == "links"; });
            return it.Blocks == Modes.Remaster ? Script(@"util\own_sounds.ps1", "", say, ct) : Reconnect();
          }
          case "labels": return FixLabels();
          case "mod": return Kit.Here(paths) ? Kit.Mend(paths, "mod", say, ct) : Script(@"util\build_mod.ps1", "", say, ct);
          case "scene": return Kit.Here(paths) ? Kit.Mend(paths, "mod", say, ct) : Script(@"util\build_mod.ps1", "", say, ct) ?? Script(@"util\build_llm.ps1", "", say, ct);
          case "safemode": File.Move(paths.SafeMode, paths.SafeMode + ".off-" + DateTime.Now.ToString("yyyyMMdd-HHmmss")); return null;
          case "game": new GameProcs(paths).KillLeftovers(); return null;
          case "helper": return Kit.Here(paths) ? Kit.MendOrAdd(paths, "ai", "ai", say, ct) : Script(@"util\build_llm.ps1", "", say, ct);
          case "helpercmd": PropsFile.Update(paths.Settings, new Dictionary<string, string> { { "ai.helper.cmd", "" } }); return null;
          case "voice": return Kit.Here(paths) ? Kit.Mend(paths, "voice", say, ct) : Script(paths.VoiceBuild, "", say, ct);        // what was never installed is fetched by AppModel.GetVoices
          case "slots": return Kit.Here(paths) ? Kit.Mend(paths, "slots", say, ct) : Logged("slots", paths.VenvPython, "\"" + paths.P(@"util\build_slots.py") + "\"", say, ct);
          case "overlay": return Kit.Here(paths) ? Kit.Mend(paths, "mod", say, ct) : Script(@"util\build_helper.ps1", "", say, ct);
          case "display": return Kit.Here(paths) ? Kit.MendOrAdd(paths, "picture", "picture", say, ct) : Script(paths.DisplayBuild, "", say, ct);
          case "claude": return ClaudeCode.Repair(say, ct);
          case "eleven": return Eleven.AskAndStore();
          case "cloud": return Cloud.AskAndStore(paths);
          case "ollama": Process.Start(new ProcessStartInfo("https://ollama.com/download") { UseShellExecute = true }); return null;
          case "running": new OllamaStarter(paths.OllamaOverride).EnsureRunning(new OllamaClient(s.Url), s.Model, say, ct); return null;
          case "loaded": say("Loading the model"); new OllamaClient(s.Url).Warm(s.Model, paths.NumCtx(), ct); return null;
          case "model": new OllamaStarter(paths.OllamaOverride).EnsureRunning(new OllamaClient(s.Url), null, say, ct); new OllamaClient(s.Url).Pull(LauncherSettings.DefaultModel, say, ct); return null;        // after AppModel.GetModel has asked
        }
        return "There is no automatic repair for this.";
      } catch (OperationCanceledException) { return "Stopped."; }
      catch (Exception e) { return e.Message; }
    }

    string FixLabels() {
      string bad = "";
      foreach (string f in new Checker(paths).LabelFiles()) {
        if (Native.FileLevel(f) == Native.Medium) continue;
        int code; Tool.Capture(Path.Combine(Environment.SystemDirectory, "icacls.exe"), "\"" + f + "\" /setintegritylevel M", 10000, out code);
        if (code != 0 || Native.FileLevel(f) != Native.Medium) bad += (bad.Length > 0 ? ", " : "") + Path.GetFileName(f);
      }
      return bad.Length == 0 ? null : "Windows refused to change " + bad + ".";
    }

    string Reconnect() {
      foreach (string n in new[] { "animation", "cursors", "nlu", "Sounds", "textures" }) {
        string link = Path.Combine(paths.GameDir, n), target = Path.Combine(paths.Original, @"util\sources\facade\" + n);
        bool ok = false;
        try { ok = Directory.Exists(link) && Directory.EnumerateFileSystemEntries(link).Any(); } catch (Exception) { }
        if (ok) continue;
        if (!Directory.Exists(target)) return "The original folder is missing: " + target;
        var di = new DirectoryInfo(link);
        if (di.Exists || (int)di.Attributes != -1) {
          // only ever removes a dead link or an empty folder, never files
          try { Directory.Delete(link, false); } catch (Exception e) { return n + ": " + e.Message; }
        }
        int code; string o = Tool.Capture(Path.Combine(Environment.SystemDirectory, "cmd.exe"), "/d /c mklink /J \"" + link + "\" \"" + target + "\"", 10000, out code);
        if (code != 0) return n + ": " + o.Trim();
      }
      return null;
    }

    string Script(string file, string args, Action<string> say, CancellationToken ct) {
      string full = Path.IsPathRooted(file) ? file : paths.P(file);
      if (!File.Exists(full)) return "Not found: " + full;
      string ps = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe");
      return Logged(Path.GetFileNameWithoutExtension(full), ps, "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" + full + "\" " + args, say, ct);
    }

    string Logged(string name, string exe, string args, Action<string> say, CancellationToken ct) {
      Directory.CreateDirectory(paths.Logs);
      string log = Path.Combine(paths.Logs, "launcher-" + name + ".log"), last = "";
      using (var w = new StreamWriter(log, false, new UTF8Encoding(false)) { AutoFlush = true }) {
        int code = Tool.Run(exe, args, paths.Root, 3600000, delegate(string l) {
          lock (w) w.WriteLine(Private.Text(l));        // these logs are posted as well
          l = l.Trim();
          if (l.Length > 0) { last = l; say(l.Length > 140 ? l.Substring(0, 140) : l); }
        }, ct);
        if (code == 0) return null;
        if (code == -3) return "Stopped.";
        return "That did not work (see logs\\launcher-" + name + ".log). Last message: " + (last.Length > 160 ? last.Substring(0, 160) + "…" : last);
      }
    }
  }
}
