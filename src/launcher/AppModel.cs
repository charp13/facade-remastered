using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Threading;

namespace FacadeLauncher {
  public enum Phase { Idle, Launching, Playing, Blocked, Problem, Ended }

  /// <summary>State behind the window. Changed fires on the UI thread.</summary>
  public sealed class AppModel {
    public readonly Paths Paths;
    public LauncherSettings Set;
    public Report Report;               // null until the first round of checks is done
    public List<StoryCard> Cards = new List<StoryCard>();
    public VoiceEngine Voice = new VoiceEngine();
    public Phase Phase = Phase.Idle;
    public LaunchFlow Flow;
    public LaunchResult Result;
    public List<Trouble> Asks = new List<Trouble>();      // Phase.Blocked: what the player has to decide first; empty = something else is missing
    public bool GoingOn;                // everything is decided: the choices are checked once more, then the game starts
    public bool Checking;
    public string SaveError;
    public readonly Dictionary<string, string> Fixing = new Dictionary<string, string>();   // check id -> progress text
    public readonly Dictionary<string, string> FixErrors = new Dictionary<string, string>();
    public event Action Changed;
    public readonly Samples Samples;
    public readonly ScriptBook Book;    // the player's own prompts
    public bool Demo;                   // review images: nothing runs, nothing is saved

    readonly Dispatcher ui;
    readonly Checker checker; readonly Fixer fixer;
    CancellationTokenSource launchCts;
    readonly CancellationTokenSource fixCts = new CancellationTokenSource();
    bool again, unsaved;

    public AppModel(Paths p) {
      Samples = new Samples(this); Book = new ScriptBook(p); Plays = new Stageplays(p); OllamaStarter.Remember(p);
      Paths = p; ui = Dispatcher.CurrentDispatcher; checker = new Checker(p); fixer = new Fixer(p);
      try { Set = LauncherSettings.From(PropsFile.Load(p.Settings), p.DefaultModel()); } catch (Exception e) { Set = new LauncherSettings(); SaveError = "The settings could not be read: " + e.Message; }
    }

    public void Raise() { if (Changed != null) Changed(); }
    public void OnUi(Action a) { ui.BeginInvoke(a); }

    /// <summary>The last checks were made for other choices; new ones are on their way.</summary>
    public bool Outdated { get { return Report != null && Report.Key.Length > 0 && Set.Mode != Modes.Classic && Report.Key != Set.CheckKey; } }

    public Readiness Ready { get { return Report == null || Outdated ? new Readiness { Mode = Set.Mode, State = CheckState.Busy, Text = "Checking whether everything is ready…" } : Readiness.For(Set.Mode, Report); } }
    public bool GameUp { get { return Phase == Phase.Playing || (Report != null && Report.GameRunning); } }

    /// <summary>Saves right away, or after the evening while the game itself owns the file.</summary>
    public void Save() {
      if (Demo) return;
      if (GameUp) { unsaved = true; Raise(); return; }
      try { Set.SaveTo(Paths.Settings); SaveError = null; unsaved = false; }
      catch (Exception e) { SaveError = "The settings could not be saved: " + e.Message; }
      Raise();
    }
    public bool Unsaved { get { return unsaved; } }

    DispatcherTimer soon; bool soonSettings;
    /// <summary>For sliders and typing: saves once the hand rests. Whatever is left is written by SaveNow().</summary>
    public void SaveSoon(bool settings) {
      if (Demo) return;
      if (soon == null) { soon = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(500) }; soon.Tick += delegate { SaveNow(); }; }
      soonSettings |= settings; soon.Stop(); soon.Start();
    }
    public void SaveNow() {
      if (soon != null) soon.Stop();
      bool scripts = Book.Waiting, all = Book.Flush();
      if (soonSettings) { soonSettings = false; Save(); } else if (scripts) Raise();
      if (!all) SaveSoon(false);        // a virus scanner or an editor holds the file: again in a moment
    }

    /// <summary>Everything as at first. The player's own scripts stay in the list.</summary>
    public void ResetDefaults() {
      Set = new LauncherSettings { ModelOpen = true };
      Save(); Refresh(); Keep();
    }

    public void Refresh() {
      if (Demo) return;
      if (Checking) { again = true; return; }
      Checking = true;
      LauncherSettings s = Set.Clone();
      if (Eleven.HasKey() && s.Mode != Modes.Classic) Task.Run(delegate { if (Eleven.Update(fixCts.Token)) OnUi(Refresh); });   // never holds the checks up
      Task.Run(delegate {
        Report r = null; List<StoryCard> cards = null; VoiceEngine v = null;
        try { r = checker.Run(s); cards = StoryCard.Load(Paths.Cards); v = VoiceEngine.Find(Paths); }
        catch (Exception e) { Program.Log("checks: " + e); r = Checker.Broken(s, e); }       // one check that fails must not lock the launcher: PLAY looks for itself
        OnUi(delegate {
          Checking = false;
          if (r != null) {
            if (Set.ModelOpen) Set.Model = r.Suggested.Length > 0 ? r.Suggested : LauncherSettings.DefaultModel;       // only a suggestion; what the player chose is never touched
            Report = r; Cards = cards ?? Cards; Voice = v ?? Voice;
            if (s.Mode != Modes.Classic) Task.Run(delegate { if (ModelNeeds.Update(Paths, r.Models)) OnUi(Refresh); });     // how much each model needs: asked once
          }
          if (r != null && r.GameRunning && (Phase == Phase.Idle || Phase == Phase.Ended)) Attach();
          if (unsaved && !GameUp) Save();
          Book.Reload();
          Raise();
          if (again) { again = false; Refresh(); }
          else if (GoingOn && !Outdated) { GoingOn = false; Phase = Phase.Idle; Play(false); }
        });
      });
    }

    /// <summary>"Check again": forget what is only asked now and then.</summary>
    public void CheckAgain() { FixErrors.Clear(); ClaudeCode.Stale(); Eleven.Stale(); Refresh(); Raise(); }

    public void Fix(string id) { Fix(id, null); }
    public void Fix(string id, Action after) {
      if (id == "model") { GetModel(after); return; }
      string part = id == "voice" && Kit.Here(Paths) && !Demo ? Checker.VoicePart(Paths, Set, Report, VoiceEngine.Find(Paths)) : null; if (part != null) { GetVoices(part, id, after); return; }
      LauncherSettings s = Set.Clone(); Work(id, delegate(Action<string> say, CancellationToken ct) { return fixer.Run(id, s, say, ct); }, after);
    }

    void Work(string id, Func<Action<string>, CancellationToken, string> work, Action after) {
      if (Demo || Fixing.ContainsKey(id)) return;
      Fixing[id] = "Working on it…"; FixErrors.Remove(id); Raise();
      Task.Run(delegate {
        string err; try { err = work(delegate(string t) { OnUi(delegate { if (Fixing.ContainsKey(id)) { Fixing[id] = t; Raise(); } }); }, fixCts.Token); } catch (OperationCanceledException) { err = "Stopped."; } catch (Exception e) { err = e.Message; }
        OnUi(delegate { Fixing.Remove(id); if (err != null) FixErrors[id] = err; if (after != null) after(); Raise(); Refresh(); });
      });
    }

    /// <summary>
    /// The model this mod was tested with most, for a player who wants it: asks first, with the size, then Ollama downloads it. It writes afterwards, unless somebody
    /// else was chosen meanwhile. Nothing else in the launcher downloads a model.
    /// </summary>
    public void GetModel(Action after) {
      if (Demo || Fixing.ContainsKey("model")) return;
      string name = ModelInfo.Short(LauncherSettings.DefaultModel), was = Set.WriterId; bool open = Set.ModelOpen;
      if (!Ui2.Ask("A model for Ollama", "Get " + name + "?", "Ollama downloads about " + LauncherSettings.DefaultModelSize + " and keeps the model with your others. This mod was tested with it the most. You do not need it: every model you already have can write, and so can Claude and DeepSeek.",
        "Download " + LauncherSettings.DefaultModelSize, "Not now")) { Raise(); return; }
      LauncherSettings s = Set.Clone();
      Work("model", delegate(Action<string> say, CancellationToken ct) { return fixer.Run("model", s, say, ct); }, delegate {
        if (!FixErrors.ContainsKey("model") && (Set.WriterId == was || open && Set.ModelOpen)) { Set.Write("local:" + LauncherSettings.DefaultModel); Save(); }
        if (after != null) after();
      });
    }

    // ---------------------------------------------------------------- better voices

    /// <summary>Opens the installer with this voice model. When it is closed and there is a new one, the player is asked once whether Grace and Trip should speak with it.</summary>
    public void GetVoices(string part) { GetVoices(part, "get", null); }
    void GetVoices(string part, string id, Action after) {
      VoiceEngine before = VoiceEngine.Find(Paths);
      Work(id, delegate(Action<string> say, CancellationToken ct) { return Kit.Add(Paths, part, say, ct); }, delegate {
        Voice = VoiceEngine.Find(Paths);
        string got = Kit.Voices.FirstOrDefault(delegate(string x) { string m = Kit.ModelOf(Paths, x); return Voice.Has(m) && !before.Has(m) && Kit.Ready(Paths, x); });
        if (got != null) OfferVoices(Kit.ModelOf(Paths, got));
        if (after != null) after();
      });
    }

    void OfferVoices(string model) {
      LauncherSettings n = Set.Clone();
      foreach (string w in Speaker.Both) {
        string v = w == "grace" ? n.VoiceGrace : n.VoiceTrip; VoiceChoice c = Voice.Voices.Find(delegate(VoiceChoice x) { return x.Id == v; });
        n.Speak(w, new Speaker(model, c != null && c.For == w ? v : w == "grace" ? LauncherSettings.GraceHere : LauncherSettings.TripHere), null);
      }
      if (Speaker.Both.Any(delegate(string w) { return Set.Of(w).Model == model; })) return;        // chosen before it was there: now it works
      string name = Speaker.ModelName(model); bool tight = n.Mode != Modes.Classic && Report != null && !Fit.Fits(n, Report, Paths);
      if (!Ui2.Ask("New voices", char.ToUpperInvariant(name[0]) + name.Substring(1) + (name.StartsWith("the ") ? " are here" : " is here"), "Should " + Names.Voice(Paths, n, "grace") + " speak for Grace and " + Names.Voice(Paths, n, "trip") + " for Trip from now on? You can change that at any time."
        + (tight ? " Next to " + Names.Writer(n.WriterId) + " they are too much for your graphics card, so PLAY will ask you to choose something smaller for one of them." : ""), "Yes, let them speak", "Not now")) return;
      foreach (string w in Speaker.Both) { Set.Speak(w, n.Of(w), null); Samples.Forget(w); }
      Save();
    }

    // ---------------------------------------------------------------- the saved evenings

    public readonly Stageplays Plays;
    public List<Play> Shelf;            // newest first; null = not read yet
    public Kept Kept;                   // null = not looked yet
    public bool Keeping, Fetching; public string Fetched = "";
    bool keepAgain; DispatcherTimer keepLater;

    /// <summary>Reads the list and copies what is new into the player's folder. An evening that is still being written is waited for.</summary>
    public void Keep() {
      if (Demo) return; if (Keeping) { keepAgain = true; return; }
      if (keepLater != null) keepLater.Stop();
      Keeping = true; LauncherSettings s = Set.Clone(); Raise();
      Task.Run(delegate {
        List<Play> l = null; Kept k = null;
        try { k = Plays.Keep(s, fixCts.Token); l = Plays.List(); } catch (OperationCanceledException) { } catch (Exception e) { Program.Log("stageplays: " + e); }
        OnUi(delegate {
          Keeping = false; if (k != null && k.Moved && Set.CopyDir.Length == 0 && Set.CopyHome.Length == 0) { Set.CopyHome = "new"; Save(); }       // Windows protects Documents: remembered, and said once on the page
          Kept = k ?? new Kept { On = Plays.On(s), Dir = Stageplays.Dir(s), Error = "The saved evenings could not be read. Try again in a moment." }; if (l != null) { Shelf = l; Newest(); }
          if (keepAgain) { keepAgain = false; Keep(); return; }
          if (Kept.Waiting > 0) {
            if (keepLater == null) { keepLater = new DispatcherTimer { Interval = TimeSpan.FromSeconds(1) }; keepLater.Tick += delegate { Keep(); }; }
            keepLater.Start();
          }
          Raise();
        });
      });
    }

    /// <summary>The evening on the card may lie in another file by now.</summary>
    void Newest() {
      if (Phase != Phase.Ended || Result == null || Flow == null) return;
      DateTime since = Result.Evening != null ? Result.Evening.Written.AddSeconds(-1) : Flow.Game.Since; double min = Result.Evening != null ? Result.Evening.Minutes : 0;
      Play p = Shelf.Where(delegate(Play x) { return x.Written >= since; }).OrderByDescending(delegate(Play x) { return x.Written; }).FirstOrDefault(); if (p == null) return;
      if (min > 0) { p.Text.Minutes = min; Task.Run(delegate { Plays.Remember(p.Name, min); }); }
      Result.Evening = p.Text;
    }

    /// <summary>Brings the stageplays of the original game here.</summary>
    public void FetchPlays() {
      if (Demo || Fetching) return; Fetching = true; Fetched = ""; Raise();
      Task.Run(delegate {
        string t; bool bad; try { t = Plays.Fetch(fixCts.Token, out bad); } catch (OperationCanceledException) { t = ""; } catch (Exception e) { Program.Log("older stageplays: " + e); t = "That did not work: " + e.Message; }
        OnUi(delegate { Fetching = false; Fetched = t; Keep(); });
      });
    }

    public void Play(bool killFirst) {
      if (Demo || Phase == Phase.Launching || Phase == Phase.Playing) return;
      SaveNow();
      if (Report != null && !killFirst) {
        Readiness r = Ready;
        if (r.Reasons.Count > 0) { Asks = r.Choice ? Trouble.From(Report, Set, Paths, Voice) : new List<Trouble>(); Phase = Phase.Blocked; Raise(); return; }
      }
      Begin(new LaunchFlow(Paths, Set.Clone()) { KillFirst = killFirst }, delegate(LaunchFlow f, CancellationToken ct) { return f.Run(ct); }, Phase.Launching);
    }

    /// <summary>One of the buttons on the page after PLAY. When nothing is left to decide, the evening goes on.</summary>
    public void Choose(Trouble t, Offer o) {
      if (o.Set != null) { o.Set(Set); t.Done = o.Done; Save(); }
      GoOn();
    }
    /// <summary>A repair from that page ("Change key", "Sign in"): afterwards everything is asked again.</summary>
    public void Repair(Trouble t) {
      Fix(t.FixId, delegate { if (Phase == Phase.Blocked && !FixErrors.ContainsKey(t.FixId)) { t.Done = "Asking again."; GoOn(); } });
    }
    void GoOn() {
      if (Asks.TrueForAll(delegate(Trouble x) { return x.Done != null; })) { GoingOn = true; Refresh(); }
      Raise();
    }

    public void PlayAs(Modes m) { Set.Mode = m; Save(); Phase = Phase.Idle; Play(false); }

    void Attach() {
      var f = new LaunchFlow(Paths, Set.Clone());
      DateTime t0 = new GameProcs(Paths).EngineStart();
      Begin(f, delegate(LaunchFlow x, CancellationToken ct) { return x.Follow(true, t0, ct); }, Phase.Playing);
    }

    void Begin(LaunchFlow f, Func<LaunchFlow, CancellationToken, LaunchResult> run, Phase start) {
      Flow = f; Result = null; Phase = start;
      launchCts = new CancellationTokenSource();
      CancellationToken ct = launchCts.Token;
      bool over = false;
      f.Changed = delegate { OnUi(delegate { if (f.Game.Over != over) { over = f.Game.Over; if (over) Keep(); } Raise(); }); };       // the game's end menu may stay open for hours
      f.Playing = delegate { OnUi(delegate { if (Phase == Phase.Launching) { Phase = Phase.Playing; if (WentPlaying != null) WentPlaying(); } Raise(); }); };
      Raise();
      Task.Run(delegate {
        LaunchResult r = run(f, ct);
        Program.Log("launch: " + r.Outcome + " " + r.Code + " " + (r.ForLog ?? r.Message));
        OnUi(delegate {
          bool wasPlaying = Phase == Phase.Playing;
          Result = r;
          Asks = r.Troubles ?? new List<Trouble>();
          Phase = r.Troubles != null ? Phase.Blocked : r.Outcome == Outcome.Played ? Phase.Ended : r.Outcome == Outcome.Problem ? Phase.Problem : Phase.Idle;
          Eleven.Stale();      // the evening has used credits
          if (Report != null && r.Outcome != Outcome.Problem) Report.GameRunning = false;
          // the game may have changed the file meanwhile: read it back, or write what was changed here during the evening
          if (unsaved) Save();
          else try { Set = LauncherSettings.From(PropsFile.Load(Paths.Settings), Paths.DefaultModel()); } catch (Exception) { }
          if (r.Outcome != Outcome.Cancelled && Returned != null) Returned(wasPlaying);
          Raise(); Refresh(); if (r.Outcome != Outcome.Cancelled) Keep();
        });
      });
    }

    public event Action WentPlaying;            // time to minimise
    public event Action<bool> Returned;         // time to come back

    public void Cancel() { if (launchCts != null) launchCts.Cancel(); }
    public void Dismiss() { Phase = Phase.Idle; Result = null; GoingOn = false; Raise(); Refresh(); }

    public void CloseGame() {
      Task.Run(delegate { new GameProcs(Paths).KillLeftovers(); OnUi(Dismiss); });
    }

    /// <summary>Closes the game from its end menu; the launch flow notices and shows the last evening.</summary>
    public void EndGame() { Task.Run(delegate { new GameProcs(Paths).KillLeftovers(); }); }

    public void ShowGame() {
      var e = new GameProcs(Paths).OurEngines();
      if (e.Count > 0) Native.BringToFront(Native.VisibleWindow(e[0]));
    }

    public void OpenFolder(string dir) {
      try { Directory.CreateDirectory(dir); System.Diagnostics.Process.Start("explorer.exe", "\"" + dir + "\""); } catch (Exception e) { Program.Log("open: " + e.Message); }
    }
    public void OpenFile(string f) {
      try { System.Diagnostics.Process.Start(f); }
      catch (Exception e) { Program.Log("open: " + e.Message); try { System.Diagnostics.Process.Start("notepad.exe", "\"" + f + "\""); } catch (Exception x) { Program.Log("notepad: " + x.Message); } }
    }
    /// <summary>Opens the Explorer with this file marked.</summary>
    public void ShowFile(string f) {
      try { System.Diagnostics.Process.Start("explorer.exe", File.Exists(f) ? "/select,\"" + f + "\"" : "\"" + Path.GetDirectoryName(f) + "\""); } catch (Exception e) { Program.Log("open: " + e.Message); }
    }

    /// <summary>Closing the window stops a launch that is still loading, but never an evening that is under way.</summary>
    public void Shutdown() {
      SaveNow(); if (Book.Waiting) { Thread.Sleep(400); Book.Flush(); }
      fixCts.Cancel();
      if (OllamaStarter.Ours) Program.Log(OllamaStarter.Finish(new OllamaClient(Set.Url), Phase != Phase.Launching && new GameProcs(Paths).OurEngines().Count > 0, new[] { Set.Model }.Concat(Set.LocalModels()).ToList()));
      if (Phase == Phase.Launching) { Cancel(); for (int i = 0; i < 40 && new GameProcs(Paths).OurEngines().Count > 0; i++) Thread.Sleep(100); }
    }
  }
}
