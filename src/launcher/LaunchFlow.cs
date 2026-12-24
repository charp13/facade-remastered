using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

namespace FacadeLauncher {
  public enum StageState { Todo, Active, Done, Skipped, Failed }
  public sealed class Stage { public string Id, Text; public StageState State; }

  public enum Outcome { Played, Cancelled, Problem }

  public sealed class LaunchResult {
    public Outcome Outcome;
    public string Code = "", Title = "", Message = "", ForLog;         // ForLog: other words for launcher.log
    public bool Retry, KillFirst, OfferClassic, OfferStatus, OfferClose;
    public Evening Evening;
    public List<Trouble> Troubles;          // Code "choose": the player decides what happens instead
  }

  /// <summary>What PLAY does, in order. Runs on a worker thread; every callback comes from that thread.</summary>
  public sealed class LaunchFlow {
    readonly Paths paths; readonly LauncherSettings set;
    public List<Stage> Stages = new List<Stage>();     // replaced, never changed in place: the window reads it from another thread
    public string Now = "";
    public Action Changed = delegate { };
    public Action Playing = delegate { };
    public GameRun Game;
    public OllamaStarter Starter;
    public bool KillFirst;
    bool weLoaded; KeyTrouble deep;         // deep: what DeepSeek or the way to it had against us

    public LaunchFlow(Paths p, LauncherSettings s) {
      paths = p; set = s; Game = new GameRun(p); Starter = new OllamaStarter(p.OllamaOverride);
      Add("save", "Write down tonight's choices");
      foreach (string x in new[] { "claude", "deepseek", "eleven" }) if (Asks(x)) Add(x, "Say hello to " + Service(x));
      if (set.LocalModels().Count > 0) foreach (Stage x in LocalStages()) Stages.Add(x);
      Add("start", "Start the game"); Add("curtain", "Wait for the curtain");
    }

    static string Service(string id) { return id == "claude" ? "Claude" : id == "deepseek" ? "DeepSeek" : "ElevenLabs"; }
    bool Asks(string id) { return id == "eleven" ? set.Uses("elevenlabs") : Ai && (set.WriterId.StartsWith(id + ":") || set.DramaId.StartsWith(id + ":")); }

    Stage[] LocalStages() {
      List<string> l = set.LocalModels(); if (l.Count == 0) l.Add(set.Model);
      if (set.ModelOpen && ModelInfo.Same(set.Model, LauncherSettings.DefaultModel)) return new[] { new Stage { Id = "ollama", Text = "Wake Ollama up" }, new Stage { Id = "model", Text = "Look for your models" } };
      return new[] { new Stage { Id = "ollama", Text = "Wake Ollama up" }, new Stage { Id = "model", Text = (set.Mode == Modes.Remaster ? "Check " : "Load ") + string.Join(" and ", l.Select(ModelInfo.Short).ToArray()) } };
    }

    bool Ai { get { return set.Mode != Modes.Classic; } }
    void Add(string id, string text) { Stages.Add(new Stage { Id = id, Text = text }); }
    void Mark(string id, StageState st) { foreach (Stage s in Stages) if (s.Id == id) s.State = st; Changed(); }
    void Say(string t) { if (t != Now) { Now = t; Changed(); } }

    LaunchResult Problem(string code, string title, string msg) {
      foreach (Stage s in Stages) if (s.State == StageState.Active) s.State = StageState.Failed;
      Changed();
      return new LaunchResult { Outcome = Outcome.Problem, Code = code, Title = title, Message = msg, Retry = true };
    }

    public LaunchResult Run(CancellationToken ct) {
      try { return RunInner(ct); }
      catch (OperationCanceledException) { return new LaunchResult { Outcome = Outcome.Cancelled }; }
      catch (Exception e) { return Problem("unexpected", "Something unexpected went wrong", e.Message); }
    }

    LaunchResult RunInner(CancellationToken ct) {
      var procs = new GameProcs(paths);
      if (KillFirst) { Say("Closing what is left of the last try"); procs.KillLeftovers(); }
      LaunchResult busy = Busy(procs); if (busy != null) return busy;

      if (set.Auto && set.ModelOpen && !ModelInfo.Same(set.Model, LauncherSettings.DefaultModel)) set.ModelOpen = false;       // the game may need it later in the evening
      Mark("save", StageState.Active);
      try { set.SaveTo(paths.Settings); }
      catch (Exception e) { return Problem("save", "The settings could not be saved", e.Message); }
      Mark("save", StageState.Done);

      bool here = set.LocalModels().Count > 0;
      if (Asks("claude") || Asks("deepseek") || Asks("eleven")) {
        LaunchResult no = AskOnline(ref here, ct);
        if (no != null) return no;
      }
      if (here) {
        LaunchResult no = Models(ct);
        if (no != null) return no;
      }
      return StartGame(procs, ct);
    }

    /// <summary>The model on this PC that writes, runs the drama, or both.</summary>
    LaunchResult Models(CancellationToken ct) {
      var client = new OllamaClient(set.Url) { Patience = 5 };
      Mark("ollama", StageState.Active); Say("Looking for Ollama");
      try { Starter.EnsureRunning(client, set.ModelOpen ? "" : set.Model, Say, ct); }
      catch (OllamaException e) {
        var r = Problem("ollama", "Ollama did not wake up", e.Message + " Without it Grace and Trip have no words of their own.");
        r.OfferClassic = r.OfferStatus = true; return r;
      }
      Mark("ollama", StageState.Done);

      Mark("model", StageState.Active);
      try {
        List<ModelInfo> have = client.Models(); var gone = new List<Trouble>();
        if (set.ModelOpen) {          // the player starts with what was suggested to them: from now on it is their choice
          Report now = State(have); string best = have.Any(delegate(ModelInfo m) { return ModelInfo.Same(m.Name, set.Model); }) ? set.Model : OwnModels.Best(set, now, paths);
          if (best == null) return Choose(new List<Trouble> { Offer(Trouble.Writer(OwnModels.NoneText(now).TrimEnd('.'), set, now, paths, None), now) });
          set.Model = best; set.ModelOpen = false; set.SaveTo(paths.Settings);
        }
        List<string> want = set.LocalModels(); if (want.Count == 0) want.Add(set.Model);
        foreach (string name in want) {
          if (have.Any(delegate(ModelInfo m) { return ModelInfo.Same(m.Name, name); })) continue;
          string why = ModelInfo.Short(name) + " is not installed in Ollama"; Report r = State(have);
          gone.Add(set.DramaId == "local:" + name ? Trouble.Drama_(why, set, r, paths, None) : ModelInfo.Same(name, LauncherSettings.DefaultModel) ? Offer(Trouble.Writer(why, set, r, paths, None), r) : Trouble.Writer(why, set, r, paths, None));
        }
        if (gone.Count > 0) return Choose(gone);
        if (set.Mode == Modes.Remaster) {
          // The game's AI helper loads the model itself (faster than through Ollama). A copy in Ollama would only take the room.
          foreach (LoadedModel l in client.Loaded()) { Say("Making room in the graphics card"); client.Unload(l.Name); }
          LaunchResult tight = Memory() ?? Room(have, ct); if (tight != null) return tight;
          Mark("model", StageState.Done);
          return null;
        }
        LaunchResult full = Room(have, ct); if (full != null) return full;
        int ctx = paths.NumCtx();
        bool warm = client.Loaded().Any(delegate(LoadedModel l) { return ModelInfo.Same(l.Name, set.Model) && (l.Ctx == 0 || l.Ctx == ctx); });
        Say(warm ? "The model is already loaded" : "Loading the model into the graphics card. The first time takes up to a minute.");
        client.Warm(set.Model, ctx, ct);
        weLoaded = !warm;
      } catch (OllamaException e) {
        ct.ThrowIfCancellationRequested();
        var r = Problem("warm", "The model could not be loaded", e.Message + " Closing other games and video apps often helps.");
        r.OfferClassic = r.OfferStatus = true; return r;
      }
      Mark("model", StageState.Done);
      return null;
    }

    static readonly string[] None = new string[0];
    static Trouble Offer(Trouble t, Report r) { if (OwnModels.CanGet(r)) { t.FixId = "model"; t.FixLabel = OwnModels.GetLabel; } return t; }

    /// <summary>What the offers have to know.</summary>
    Report State(List<ModelInfo> models) {
      var r = new Report { Claude = ClaudeCode.Check(false, CancellationToken.None), DeepSeekKey = Cloud.HasKey(), ElevenKey = Eleven.HasKey(), Eleven = Eleven.Last, OllamaInstalled = Starter.Dir != null, Gpu = Checker.ReadGpu() };
      if (models != null) r.Models = models;
      else if (r.OllamaInstalled) try { var c = new OllamaClient(set.Url); r.Models = c.Local && c.Version() != null ? c.Models() : OllamaDisk.Models(); } catch (OllamaException) { }
      return r;
    }

    LaunchResult Choose(List<Trouble> l) {
      var r = Problem("choose", l[0].Title, string.Join(" ", l.Select(delegate(Trouble t) { return t.Title + ": " + t.Why; }).ToArray()));
      r.Troubles = l; r.OfferStatus = true; return r;
    }

    /// <summary>More than the graphics card holds: the AI helper would refuse, so ask now. Not with "take over" when smaller voices are here: the helper then takes those.</summary>
    LaunchResult Room(List<ModelInfo> have, CancellationToken ct) {
      Report r = State(have); if (r.Gpu == null) return null;
      ModelNeeds.Update(paths, have.Where(delegate(ModelInfo m) { return set.LocalModels().Any(delegate(string n) { return ModelInfo.Same(n, m.Name); }); }).ToList());
      ct.ThrowIfCancellationRequested();
      Fit f = Fit.Of(set, r, paths);
      return f.Ok || !f.Sure || set.Auto && set.Mode == Modes.Remaster && set.Uses("breeze") && Fit.Instead(set, r, paths) != null ? null : Choose(new List<Trouble> { Trouble.TooMuch(f, set, r, paths, VoiceEngine.Find(paths)) });
    }

    /// <summary>
    /// Really asks everybody online, side by side: Claude for one word per chosen model, DeepSeek for its balance, ElevenLabs for one
    /// syllable per chosen voice. Whoever cannot, is a question to the player; with "the next best one takes over" the
    /// stage says who does (the AI helper switches in the same order), and here = true when that is a model on this PC.
    /// </summary>
    LaunchResult AskOnline(ref bool here, CancellationToken ct) {
      var asks = new Dictionary<string, Task<string>>();
      foreach (string x in new[] { "claude", "deepseek", "eleven" }) if (Asks(x)) Mark(x, StageState.Active);
      Say("Asking everybody who is online");
      Action<string, Func<string>> ask = delegate(string key, Func<string> f) { if (!asks.ContainsKey(key)) asks[key] = Task.Run(f); };
      foreach (string id in new[] { set.WriterId, set.DramaId }) {
        string model = id.Substring(id.IndexOf(':') + 1);
        if (id.StartsWith("claude:")) ask(id, delegate { ClaudeInfo c = ClaudeCode.Check(true, ct); return c.Usable ? ClaudeCode.Probe(model, ct) : c.Why; });
        if (id.StartsWith("deepseek:")) ask("deepseek", delegate { return Cloud.HasKey() ? Deep(ct) : "no DeepSeek key is stored"; });
      }
      foreach (Speaker x in set.Speakers()) { string v = x.Voice; if (x.Model == "elevenlabs") ask("eleven:" + v, delegate { return Eleven.Probe(paths, v, ct); }); }
      try { Task.WaitAll(asks.Values.ToArray(), ct); } catch (AggregateException e) { ct.ThrowIfCancellationRequested(); throw e.InnerException; }
      ct.ThrowIfCancellationRequested();

      Func<string, string> no = delegate(string id) {
        Task<string> t; return asks.TryGetValue(id.StartsWith("deepseek:") ? "deepseek" : id, out t) ? t.Result : null;
      };
      var dead = new HashSet<string>(); var l = new List<Trouble>();
      foreach (string x in new[] { "claude", "deepseek", "eleven" }) if (Asks(x) && asks.All(delegate(KeyValuePair<string, Task<string>> kv) { return !kv.Key.StartsWith(x) || kv.Value.Result == null; })) Mark(x, StageState.Done);
      foreach (var kv in asks) if (kv.Value.Result != null && !kv.Key.StartsWith("eleven")) dead.Add(kv.Key.Split(':')[0]);
      string writer = no(set.WriterId), drama = set.DramaId.Length == 0 ? null : no(set.DramaId);
      var mute = Speaker.Both.Where(delegate(string w) { return set.Of(w).Model == "elevenlabs" && no("eleven:" + set.Of(w).Voice) != null; }).GroupBy(delegate(string w) { return no("eleven:" + set.Of(w).Voice); }).ToList();
      if (writer == null && drama == null && mute.Count == 0) return null;
      foreach (var g in mute) if (!g.Key.Contains("this voice")) dead.Add("elevenlabs");

      Report now = State(null); VoiceEngine ve = VoiceEngine.Find(paths);
      if (!set.Auto) {
        if (writer != null) l.Add(Repair(Trouble.Writer(writer, set, now, paths, dead), set.WriterId));
        if (drama != null) l.Add(Repair(Trouble.Drama_(drama, set, now, paths, dead), set.DramaId));
        foreach (var g in mute) l.Add(Repair(Trouble.Voices(g.ToList(), g.Key, set, now, paths, ve, dead), "eleven"));
        return Choose(l);
      }
      if (writer != null) {
        string stage = set.WriterId.Split(':')[0], other = null;
        if (stage == "claude" && Cloud.HasKey() && !dead.Contains("deepseek")) { Say("Asking DeepSeek instead"); other = asks.ContainsKey("deepseek") ? null : Deep(ct); ct.ThrowIfCancellationRequested(); if (other == null) other = ""; }
        if (other == "") Step(stage, "DeepSeek writes tonight: " + writer);
        else if (Starter.Dir == null || now.Models.Count == 0) return Choose(new List<Trouble> { Repair(Trouble.Writer(writer, set, now, paths, dead), set.WriterId) });
        else {
          Step(stage, "A model on this PC writes tonight: " + writer);
          if (!Stages.Any(delegate(Stage s) { return s.Id == "ollama"; })) { var n = new List<Stage>(Stages); n.InsertRange(n.FindIndex(delegate(Stage s) { return s.Id == "start"; }), LocalStages()); Stages = n; }
          here = true;
        }
      }
      if (drama != null) Step(set.DramaId.Split(':')[0], "Tonight's story card leads: " + drama);
      if (mute.Count > 0) Step("eleven", (ve.Installed ? "The voices of this PC speak tonight: " : "Only subtitles tonight: ") + mute[0].Key);
      return null;
    }

    void Step(string id, string text) { foreach (Stage s in Stages) if (s.Id == id) s.Text = text; Mark(id, StageState.Skipped); }

    string Deep(CancellationToken ct) { deep = Cloud.Check(paths, ct); return deep == null ? null : deep.Why; }

    /// <summary>The button that repairs the service itself. Another key does not help when only the way there is blocked; "Try again" is on the page anyway.</summary>
    Trouble Repair(Trouble t, string id) {
      if (id.StartsWith("deepseek:") && deep != null) {
        t.Why = deep.Text;
        if (deep.Fault == KeyFault.Helper) { t.FixId = "helper"; t.FixLabel = Kit.Here(paths) ? Kit.RepairAi : "Install"; return t; }
        if (deep.Fault == KeyFault.Offline || deep.Fault == KeyFault.Slow || deep.Fault == KeyFault.Busy) return t;
      }
      if (id == "eleven" && Net.OnTheWay(t.Why)) return t;
      if (id.StartsWith("claude:")) { if (ClaudeCode.Find() == null) { t.FixId = "claude"; t.FixLabel = "Get Claude"; } else if (t.Why.Contains("sign")) { t.FixId = "claude"; t.FixLabel = "Sign in"; } }
      else if (id == "eleven" && !t.Why.Contains("his voice") || id.StartsWith("deepseek:")) { t.FixId = id == "eleven" ? "eleven" : "cloud"; t.FixLabel = (id == "eleven" ? Eleven.HasKey() : Cloud.HasKey()) ? "Change key" : "Add key"; }
      return t;
    }

    /// <summary>MiB of memory (RAM + page file) that must be free for the model alone; the helper refuses below this too.</summary>
    public static int NeedFreeMB = 9800;

    LaunchResult Memory() {
      long free = SysMemory.FreeCommitMB();
      if (free <= 0 || free >= NeedFreeMB) return null;
      var r = Problem("memory", "Not enough free memory", "Grace and Trip need about " + Checker.GB(NeedFreeMB) + ", and Windows can give programs only " + Checker.GB(free)
        + " more, page file included. Close some programs or free some disk space, then try again. The biggest right now: " + SysMemory.Biggest(3) + ".");
      r.ForLog = "Not enough free memory: " + free + " MB";        // people post this log, and it need not say what else runs on their PC
      r.OfferClassic = r.OfferStatus = true; return r;
    }

    LaunchResult StartGame(GameProcs procs, CancellationToken ct) {
      ct.ThrowIfCancellationRequested();
      LaunchResult busy = Busy(procs); if (busy != null) return busy;   // somebody may have started it meanwhile
      Mark("start", StageState.Active); Say("Starting the game");
      DateTime t0 = DateTime.UtcNow.AddSeconds(-2);
      if (!Game.Start()) return Problem("start", "The game could not be started", Game.Error);
      Mark("start", StageState.Done); Mark("curtain", StageState.Active);
      return Follow(false, t0, ct);
    }

    LaunchResult Busy(GameProcs procs) {
      if (procs.OurEngines().Count > 0) {
        var r = Problem("running", "The game is already running", "A second copy would disturb the first one. Close the game window, then try again.");
        r.OfferClose = true; return r;
      }
      if (procs.OtherEngines().Count > 0) return Problem("other", "Another copy of Façade is running", "Close the other game first, then try again.");
      if (procs.OurJava().Count > 0) {
        var r = Problem("leftover", "The last evening has not quite ended", "The game is closed but a part of it is still running in the background.");
        r.KillFirst = true; return r;
      }
      return null;
    }

    /// <summary>Follows a game that is already up (attach) or just started, and tidies up after it.</summary>
    public LaunchResult Follow(bool attach, DateTime sinceUtc, CancellationToken ct) {
      Game.Say = Say;
      Game.Playing = delegate { Mark("curtain", StageState.Done); Say(""); Playing(); };
      Game.Moved = Changed;
      GameEnd end = Game.Watch(attach, ct);
      if (end == GameEnd.Cancelled) {
        if (!attach) new GameProcs(paths).KillLeftovers();
        return new LaunchResult { Outcome = Outcome.Cancelled };
      }
      LaunchResult r = null;
      switch (end) {
        case GameEnd.NoJava:
          r = Problem("nojava", "The game is stuck behind the curtain", "The window opened, but the story part never started. Trying again usually helps."); break;
        case GameEnd.JavaDied:
          r = Problem("javadied", "The game is stuck behind the curtain", (Game.Evenings > 1 ? "The next evening stopped while loading." : "The window is open, but the story part stopped while loading.") + " Trying again usually helps."); break;
        case GameEnd.JavaDiedLater:
          r = Problem("javalater", "The evening stopped halfway", "The game window is still open, but the story part has stopped, so nothing more will happen in it."); break;
        case GameEnd.ClosedAtOnce:
          r = Problem("closed", "The game closed while loading", "It ended before the evening began. If you closed it yourself, that is fine."); break;
      }
      if (r != null) { r.KillFirst = true; r.OfferStatus = true; return r; }
      if (Ai && set.UnloadAfter && weLoaded) { try { new OllamaClient(set.Url).Unload(set.Model); } catch (OllamaException) { } }
      Evening e = Evening.Newest(paths.Stageplays, Game.Since) ?? Evening.Newest(paths.Stageplays, sinceUtc);
      if (e != null) {
        foreach (string logs in new[] { paths.Logs, System.IO.Path.Combine(paths.Llm, "logs") }) if (e.Minutes <= 0) e.Minutes = Evening.LoggedMinutes(logs, attach ? sinceUtc : Game.Since);
        if (e.Minutes <= 0 && !attach && Game.Ended > Game.Since) e.Minutes = (Game.Ended - Game.Since).TotalMinutes;
      }
      return new LaunchResult { Outcome = Outcome.Played, Evening = e };
    }
  }
}
