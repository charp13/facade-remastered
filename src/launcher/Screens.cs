using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace FacadeLauncher {
  /// <summary>
  /// --screens: every screen and state with made-up data, drawn at 100, 150 and 200 %, plus the smallest window. Also
  /// measures every text block and lists the ones that get less room than they need (layout.txt).
  /// </summary>
  public static class Screens {
    static string dir; static readonly StringBuilder problems = new StringBuilder(); static int files, texts, met;
    public static string[] Only; public static int Part = 1, Parts = 1;
    static bool Wanted(string name) { return (Only == null || Array.Exists(Only, delegate(string x) { return name.Contains(x); })) && met++ % Parts == Part - 1; }

    public static int Render(string outDir, Paths project) {
      real = project;
      dir = Path.GetFullPath(outDir); Directory.CreateDirectory(dir); Fx.Still = true; Unseen.On = true;
      var full = new Size(984, 721); var small = new Size(764, 481);   // client area of the default and the smallest window

      Action<AppModel> eleven = delegate(AppModel m) { m.Set.SpeakerGrace = "elevenlabs:" + LauncherSettings.ElaraId; m.Set.SpeakerTrip = "elevenlabs:" + LauncherSettings.EddieId; };
      Action<AppModel> local = delegate(AppModel m) { m.Set.Write("local:" + Teller); };
      Shot("home-ready", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Set.Story = "card1"; });
      Shot("home-script", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Set.Script = "christmas-eve"; m.Set.Story = "idea"; m.Set.Idea = "Trip has sold the piano that Grace got from her grandmother, and the buyer is coming tonight."; });
      Shot("home-idea-empty", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Set.Story = "idea"; });
      Shot("home-mixed", full, WithEleven(new ElevenInfo { Left = 9340, Limit = 10000 }, true), delegate(AppModel m) { m.Set.Drama = "claude:claude-haiku-5-5"; m.Set.Write("deepseek:deepseek-flash"); m.Set.SpeakerTrip = "elevenlabs:" + LauncherSettings.EddieId; });
      Shot("home-eleven", full, WithEleven(new ElevenInfo(), true), eleven);
      Shot("home-no-credits", full, WithEleven(new ElevenInfo { Left = 0, Limit = 10000 }, true), eleven);
      Shot("home-claude-signed-out", full, WithClaude(ClaudeState.SignedOut), null);
      Shot("home-claude-missing", full, WithClaude(ClaudeState.Missing), null);
      Shot("home-stand-in", full, TakesOver(), delegate(AppModel m) { m.Set.StandIn = "auto"; });
      Shot("home-local", full, Here(), local);
      Shot("home-too-much", full, TooMuch(), delegate(AppModel m) { m.Set.Write("local:gemma4:12b"); });
      Shot("home-no-models", full, NoModels(true), local);
      Shot("home-no-ollama", full, NoModels(false), local);
      Shot("home-download", full, NoModels(true), delegate(AppModel m) { local(m); m.Fixing["model"] = "Downloading: 37 % of 8.0 GB"; });
      Shot("home-start-ollama", full, OllamaOff(), local);
      Shot("home-missing-voice", full, NoVoice(), delegate(AppModel m) { local(m); m.Voice = new VoiceEngine { Detail = "The realistic voices are not installed yet. Installing downloads several gigabytes." }; });
      Shot("home-silent", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Set.SpeakerGrace = m.Set.SpeakerTrip = "none:"; m.Set.Drama = "cards"; m.Set.Subtitles = false; m.Report.SilentLines = true; });
      Shot("home-card-busy", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Report.Short = true; });
      Shot("home-listening", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Samples.Now = "trip"; });
      Shot("home-enhanced", full, Here(), delegate(AppModel m) { local(m); m.Set.Mode = Modes.Enhanced; });
      Shot("home-classic", full, Here(), delegate(AppModel m) { m.Set.Mode = Modes.Classic; });
      Shot("home-checking", full, null, null);
      Shot("home-game-running", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Report.GameRunning = true; });
      Shot("home-save-error", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.SaveError = "The settings could not be saved: Access to the path 'facademod.properties' is denied."; });

      Shot("status-all-good", full, WithClaude(ClaudeState.Ok), null, "status");
      Shot("status-local-end", full, Here(), local, "status-end");
      Shot("status-online-end", full, WithEleven(new ElevenInfo { Left = 9340, Limit = 10000, Reset = new DateTime(2027, 1, 14) }, true), eleven, "status-end");
      Shot("status-online-problems-end", full, WithEleven(null, false), eleven, "status-end");
      Shot("status-problems", full, Broken(), delegate(AppModel m) { m.Fixing["labels"] = "Working on it…"; m.FixErrors["helper"] = "That did not work (see logs\\launcher-build_llm.log). Last message: python not found on PATH (pass -Python C:\\path\\to\\python.exe)"; }, "status");
      Shot("status-problems-end", full, Broken(), null, "status-end");

      Shot("settings-who", full, WithClaude(ClaudeState.Ok), null, "settings:who");
      Shot("settings-who-eleven", full, WithEleven(new ElevenInfo { Left = 9340, Limit = 10000, CanList = true, Voices = Account() }, true), eleven, "settings:who");
      Shot("settings-who-enhanced", full, Here(), delegate(AppModel m) { local(m); m.Set.Mode = Modes.Enhanced; m.Set.Rate = 3; m.Set.Volume = 65; }, "settings:who");
      Shot("settings-evening", full, WithClaude(ClaudeState.Ok), null, "settings:evening");
      Shot("settings-evening-idea", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Set.Story = "idea"; m.Set.Idea = "Trip has sold the piano that Grace got from her grandmother, and the buyer is coming tonight at ten to take it away."; m.Set.Length = "endless"; m.Set.Mood = "funny"; m.Set.Content = "tv"; m.Set.Door = "0"; m.Set.Patience = "strict"; m.Set.Quiet = "lively"; m.Set.Period = false; }, "settings:evening");
      Shot("settings-evening-end", full, WithClaude(ClaudeState.Ok), null, "settings:evening-end");
      Shot("settings-evening-enhanced", full, Here(), delegate(AppModel m) { local(m); m.Set.Mode = Modes.Enhanced; }, "settings:evening");
      Shot("settings-sound", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Set.SubSize = "large"; m.Set.GameVolume = 60; }, "settings:sound");
      Shot("settings-sound-off", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Set.Subtitles = false; m.Set.SpeakerGrace = m.Set.SpeakerTrip = "none:"; }, "settings:sound");
      Shot("settings-picture", full, WithClaude(ClaudeState.Ok), null, "settings:picture");
      Shot("settings-picture-original", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Set.Picture = "original"; }, "settings:picture");
      Shot("settings-accounts", full, WithEleven(new ElevenInfo { Left = 9340, Limit = 10000, Reset = new DateTime(2027, 1, 14) }, true), eleven, "settings:accounts");
      Shot("settings-accounts-missing", full, WithEleven(null, false), null, "settings:accounts");
      Shot("settings-advanced", full, WithClaude(ClaudeState.Ok), null, "settings:advanced");
      Shot("settings-advanced-local-end", full, Here(), delegate(AppModel m) { local(m); m.Set.StandIn = "auto"; m.Set.Creativity = "high"; m.Set.Hotkey = "F8"; }, "settings:advanced-end");
      Shot("settings-save-error", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.SaveError = "The settings could not be saved: Access to the path 'facademod.properties' is denied."; }, "settings:picture");

      Action<AppModel> mine = delegate(AppModel m) { m.Set.Script = "christmas-eve"; };
      Shot("script-default", full, WithClaude(ClaudeState.Ok), null, "settings:characters");
      Shot("script-default-typing", full, WithClaude(ClaudeState.Ok), null, "settings:characters", delegate(Shell s) { s.Settings.Scripts.Text.RaiseEvent(Key(System.Windows.Input.Key.Back, s)); });
      Shot("script-mine", full, WithClaude(ClaudeState.Ok), mine, "settings:characters");
      Shot("script-rules", full, WithClaude(ClaudeState.Ok), mine, "settings:characters", delegate(Shell s) { s.Settings.Scripts.Open("rules"); });
      Shot("script-wishes", full, WithClaude(ClaudeState.Ok), mine, "settings:characters", delegate(Shell s) { s.Settings.Scripts.Open("wishes"); });
      Shot("script-fixed", full, WithClaude(ClaudeState.Ok), mine, "settings:characters", delegate(Shell s) { s.Settings.Scripts.Open("format"); });
      Shot("script-local-long", full, Here(), delegate(AppModel m) { local(m); mine(m); }, "settings:characters", delegate(Shell s) { s.Settings.Scripts.Open("past"); });
      Shot("script-undo", full, WithClaude(ClaudeState.Ok), mine, "settings:characters", delegate(Shell s) { Press(s.Settings.Scripts.Undo); });
      Shot("script-naming", full, WithClaude(ClaudeState.Ok), mine, "settings:characters", delegate(Shell s) { s.Settings.Scripts.Rename("Default"); });
      Shot("script-deleting", full, WithClaude(ClaudeState.Ok), mine, "settings:characters", delegate(Shell s) { Press(s.Settings.Scripts.DeleteButton); });
      Shot("script-broken", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Set.Script = "half-written"; }, "settings:characters");
      Shot("script-error", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { mine(m); m.Book.Error = "Your text could not be saved yet: Access to the path 'christmas-eve.json' is denied."; }, "settings:characters");
      Action<Shell> gets = delegate(Shell s) { s.Settings.Scripts.View.Press("gets"); };
      Shot("gets-preview", full, WithClaude(ClaudeState.Ok), mine, "settings:characters", gets);
      Shot("gets-preview-end", full, WithClaude(ClaudeState.Ok), mine, "settings:characters-end", gets);
      Shot("gets-secrets", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { mine(m); m.Set.Story = "card1"; }, "settings:characters-middle", delegate(Shell s) { gets(s); Press(s.Settings.Scripts.Spoil); });
      Shot("gets-drama", full, WithClaude(ClaudeState.Ok), mine, "settings:characters", delegate(Shell s) { gets(s); s.Settings.Scripts.Whose.Press("drama"); });
      Shot("gets-drama-cards", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { m.Set.Drama = "cards"; }, "settings:characters", delegate(Shell s) { gets(s); s.Settings.Scripts.Whose.Press("drama"); });
      Action<Shell> last = delegate(Shell s) { gets(s); s.Settings.Scripts.Time.Press("last"); };
      Shot("gets-next-evening", full, WithClaude(ClaudeState.Ok), Evening_, "settings:characters", gets);
      Shot("gets-last", full, WithClaude(ClaudeState.Ok), Evening_, "settings:characters", last);
      Shot("gets-last-end", full, WithClaude(ClaudeState.Ok), Evening_, "settings:characters-end", last);

      Shot("ask-credits", full, WithEleven(new ElevenInfo { Left = 0, Limit = 10000 }, true), delegate(AppModel m) { eleven(m); Ask(m); });
      Shot("ask-claude-limit", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Asks(m, Fix(Trouble.Writer("the session limit of your Claude plan is reached; it starts again at 3pm", m.Set, m.Report, m.Paths, new[] { "claude" }), null, null)); });
      Shot("ask-two", full, WithEleven(new ElevenInfo(), true), delegate(AppModel m) { eleven(m); m.Set.Drama = "claude:claude-sonnet-5-6"; m.Set.Write("deepseek:deepseek-flash"); Asks(m,
        Fix(Trouble.Writer("the DeepSeek account has no credit left", m.Set, m.Report, m.Paths, new[] { "deepseek", "elevenlabs" }), "cloud", "Change key"), Fix(Trouble.Voices(new List<string> { "grace", "trip" }, "your ElevenLabs credits are used up", m.Set, m.Report, m.Paths, m.Voice, new[] { "elevenlabs" }), "eleven", "Change key")); });
      Shot("ask-one-done", full, WithEleven(new ElevenInfo(), true), delegate(AppModel m) { eleven(m); Asks(m, Trouble.Drama_("the Opus limit of your Claude plan is reached; it starts again at 3pm", With(m.Set, "claude:claude-opus-5-6"), m.Report, m.Paths, new[] { "claude" }),
        Trouble.Voices(new List<string> { "trip" }, "this voice needs a paid ElevenLabs plan", m.Set, m.Report, m.Paths, m.Voice, new string[0])); m.Asks[0].Done = m.Asks[0].Offers[0].Done; });
      Shot("ask-too-much", full, TooMuch(), delegate(AppModel m) { m.Set.Write("local:gemma4:12b"); Ask(m); });
      Shot("ask-no-voices", full, Silent(WithClaude(ClaudeState.Ok)), delegate(AppModel m) { m.Voice = new VoiceEngine(); Ask(m); });
      Shot("ask-going-on", full, WithEleven(new ElevenInfo { Left = 0, Limit = 10000 }, true), delegate(AppModel m) { eleven(m); Ask(m); m.Asks[0].Done = m.Asks[0].Offers[0].Done; m.GoingOn = true; });

      Shot("launch-online", full, WithEleven(new ElevenInfo(), true), delegate(AppModel m) { eleven(m); Launching(m, 1, "Asking everybody who is online"); m.Flow.Stages[2].State = StageState.Active; });
      Shot("launch-take-over", full, WithClaude(ClaudeState.SignedOut), delegate(AppModel m) { m.Set.StandIn = "auto"; Launching(m, 3, "Waiting for the story part of the game to start"); m.Flow.Stages[1].State = StageState.Skipped; m.Flow.Stages[1].Text = "DeepSeek writes tonight: Claude Code is not signed in"; });
      Shot("launch-model", full, Here(), delegate(AppModel m) { local(m); m.Set.Mode = Modes.Enhanced; Launching(m, 2, "Loading the model into the graphics card. The first time takes up to a minute."); });
      Shot("launch-curtain", full, Here(), delegate(AppModel m) { local(m); Launching(m, 4, "The story part is running, the curtain is going up"); });
      Shot("launch-no-hints", full, Here(), delegate(AppModel m) { local(m); m.Set.Hints = false; Launching(m, 1, "Waking Ollama up"); });
      Shot("playing", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Launching(m, 5, ""); m.Phase = Phase.Playing; });
      Shot("playing-over", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Launching(m, 5, ""); m.Flow.Game.Over = true; m.Phase = Phase.Playing; });
      Shot("playing-again", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Launching(m, 5, ""); m.Flow.Game.Evenings = 2; m.Phase = Phase.Playing; });
      Shot("blocked", full, NoVoice(), delegate(AppModel m) { m.Phase = Phase.Blocked; });
      Shot("problem-stuck", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Problem(m, 3, new LaunchResult { Code = "javadied", Title = "The game is stuck behind the curtain", Message = "The window is open, but the story part stopped while loading. Trying again usually helps.", Retry = true, KillFirst = true, OfferStatus = true }); });
      Shot("problem-ollama", full, OllamaOff(), delegate(AppModel m) { local(m); Problem(m, 1, new LaunchResult { Code = "ollama", Title = "Ollama did not wake up", Message = "Ollama was started but does not answer. Without it Grace and Trip have no words of their own.", Retry = true, OfferClassic = true, OfferStatus = true }); });
      Shot("problem-running", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Problem(m, 0, new LaunchResult { Code = "running", Title = "The game is already running", Message = "A second copy would disturb the first one. Close the game window, then try again.", Retry = true, OfferClose = true }); });
      Shot("last-evening", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Launching(m, 5, ""); m.Phase = Phase.Ended; m.Result = new LaunchResult { Evening = new Evening { File = "x", When = "Friday 11 December, 21:30", Lines = 140, Minutes = 18.2, Title = "Eleven O'Clock", Ending = "They agree that it is over, and are kind about it.", Epilogue = "Trip slept on the couch that night, and for the first time in ten years nobody pretended it was because of his back. Grace kept the paintings." } }; });
      Shot("last-evening-classic", full, Here(), delegate(AppModel m) { m.Set.Mode = Modes.Classic; Launching(m, 3, ""); m.Phase = Phase.Ended; m.Result = new LaunchResult { Evening = new Evening { File = "x", When = "Friday 11 December, 21:30", Lines = 96, Minutes = 21, Speaker = "GRACE", LastLine = "Thank you for coming tonight. Really." } }; });
      Shot("last-evening-none", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Launching(m, 5, ""); m.Phase = Phase.Ended; m.Result = new LaunchResult(); });
      Shot("help", full, WithClaude(ClaudeState.Ok), null, "help");
      foreach (string p in new[] { "home", "status", "settings:who", "settings:evening", "settings:characters", "settings:advanced", "help" }) Shot("small-" + p.Replace(':', '-'), small, NoVoice(), null, p);
      Shot("small-gets", small, NoVoice(), null, "settings:characters", gets);
      Shot("small-ask", small, WithEleven(new ElevenInfo { Left = 0, Limit = 10000 }, true), delegate(AppModel m) { eleven(m); Ask(m); });
      Shot("small-launch", small, Here(), delegate(AppModel m) { local(m); m.Set.Mode = Modes.Enhanced; Launching(m, 2, "Loading the model into the graphics card. The first time takes up to a minute."); });
      Shot("small-blocked", small, NoVoice(), delegate(AppModel m) { m.Phase = Phase.Blocked; });
      // the player's copies, better voices, keys
      Shot("plays", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Shelf(m, 31); }, "plays");
      Shot("plays-end", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Shelf(m, 31); m.Fetched = "12 older stageplays were fetched. The others were here already."; }, "plays-end");
      Shot("plays-first", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Shelf(m, 0); }, "plays");
      Shot("plays-gone", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Shelf(m, 3); m.Set.CopyDir = m.Kept.Dir = @"E:\Backups of my games\Façade\Stageplays with Grace and Trip"; m.Kept.Gone = true; m.Kept.Error = Stageplays.Why(new DriveNotFoundException(), m.Kept.Dir); }, "plays");
      Shot("plays-moved", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Shelf(m, 3); m.Set.CopyHome = "new"; m.Kept.Dir = Stageplays.HomeDir; }, "plays");
      Shot("plays-protected", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Shelf(m, 3); m.Set.CopyDir = m.Kept.Dir = Stageplays.DefaultDir; m.Kept.Refused = true; m.Kept.Error = Stageplays.Why(new UnauthorizedAccessException(), Stageplays.DefaultDir); }, "plays");
      Shot("plays-full", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Shelf(m, 3); m.Kept.Error = Stageplays.Why(new IOException("x", unchecked((int)0x80070070)), Stageplays.DefaultDir); m.Fetching = true; }, "plays");
      Shot("plays-no-copy", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Shelf(m, 3); m.Set.KeepCopy = "false"; m.Fetched = "The original game has left none on this PC."; }, "plays");
      Shot("plays-off", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Shelf(m, 3); m.Set.Transcripts = false; }, "plays");
      Shot("last-evening-saving", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Ended(m); m.Keeping = true; });
      Shot("last-evening-copied", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Ended(m); });
      Shot("last-evening-protected", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Ended(m); m.Kept.Files.Clear(); m.Kept.Error = Stageplays.Why(new UnauthorizedAccessException(), Stageplays.DefaultDir); });
      Shot("last-evening-onedrive", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Ended(m); m.Kept.Files.Clear(); m.Kept.Error = Stageplays.Why(new IOException("x", unchecked((int)0x8007016a)), Stageplays.DefaultDir); });
      Action<AppModel> plain = delegate(AppModel m) { Installed(m); m.Voice.Models = new List<string> { "kokoro" }; m.Set.SpeakerGrace = "kokoro:marlowe"; m.Set.SpeakerTrip = "kokoro:teddy"; };
      Shot("home-voices-to-get", full, WithClaude(ClaudeState.Ok), plain);
      Action<AppModel> openChoice = delegate(AppModel m) { m.Set.Brain = "auto"; m.Set.ModelOpen = true; m.Set.SpeakerGrace = "kokoro:marlowe"; m.Set.SpeakerTrip = "kokoro:teddy"; };
      Shot("home-own-models", full, OwnModel(Here()), delegate(AppModel m) { openChoice(m); m.Set.Model = m.Report.Suggested; });
      Shot("status-own-models-end", full, OwnModel(Here()), delegate(AppModel m) { openChoice(m); m.Set.Model = m.Report.Suggested; }, "status-end");
      Shot("home-own-models-none", full, NoModels(true), delegate(AppModel m) { openChoice(m); Get(m.Report, "model").Short = "there are no models in Ollama yet"; });
      Shot("home-small-card", full, Small(NoModels(true)), delegate(AppModel m) { plain(m); m.Report.Gpu = SmallCard; });
      Shot("home-small-card-local", full, Small(NoModels(true)), delegate(AppModel m) { local(m); plain(m); m.Set.Model = "gemma4:12b"; m.Report.Gpu = SmallCard; });
      Shot("status-small-card-end", full, Small(NoModels(true)), delegate(AppModel m) { local(m); plain(m); m.Set.Model = "gemma4:12b"; m.Report.Gpu = SmallCard; }, "status-end");
      Shot("home-voices-no-card", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { plain(m); m.Report.Gpu = null; m.Report.NoCard = true; });
      Shot("home-voices-installer", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { plain(m); m.Fixing["get"] = "Continue in the installer's window"; });
      Shot("settings-voices-end", full, WithClaude(ClaudeState.Ok), plain, "settings:sound-end");
      Shot("settings-voices-old-card-end", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { plain(m); m.Report.Gpu = new GpuInfo { Name = "GTX 1080", TotalMB = 8192, Cuda = 6.1, Driver = 581 }; }, "settings:sound-end");
      Shot("settings-voices-no-qwen-end", full, WithClaude(ClaudeState.Ok), delegate(AppModel m) { plain(m); File.WriteAllText(m.Paths.P(@"util\setup\installed.json"), "{\"offers\":[\"kokoro\"]}"); }, "settings:sound-end");
      Shot("settings-voices-all-end", full, WithClaude(ClaudeState.Ok), Installed, "settings:sound-end");
      foreach (string p in new[] { "plays", "settings:sound-end" }) Shot("small-" + p.Replace(':', '-'), small, NoVoice(), delegate(AppModel m) { plain(m); Shelf(m, 9); }, p);
      Shot("small-last-evening", small, WithClaude(ClaudeState.Ok), delegate(AppModel m) { Ended(m); });

      Panel_("question-voices", Ui2.Question("The acting voices are here", "Should Marlowe speak for Grace and Teddy for Trip from now on? You can change that at any time. Next to Gemma 4 12B they are too much for your graphics card, so PLAY will ask you to choose something smaller for one of them.", "Yes, let them speak", "Not now", delegate { }));
      Panel_("question-model", Ui2.Question("Get Gemma 4 12B?", "Ollama downloads about 8 GB and keeps the model with your others. This mod was tested with it the most. You do not need it: every model you already have can write, and so can Claude and DeepSeek.", "Download 8 GB", "Not now", delegate { }));
      KeyTexts deep = Cloud.Texts(made); deep.Mend = delegate { return null; };
      KeyShot("key-new", Eleven.Texts(), false, null); KeyShot("key-replace", Eleven.Texts(), true, null); KeyShot("key-deepseek", deep, false, null);
      KeyShot("key-checking", deep, false, delegate(KeyPanel p) { p.Busy("Checking the key with DeepSeek"); });
      KeyShot("key-refused", deep, false, delegate(KeyPanel p) { p.Fail(Cloud.Plain("DeepSeek does not accept the API key", "abc")); });
      KeyShot("key-credit", deep, true, delegate(KeyPanel p) { p.Fail(Cloud.Plain("the DeepSeek account has no credit left", "sk-x")); });
      KeyShot("key-unsafe", deep, false, delegate(KeyPanel p) { p.Fail(Cloud.Plain("DeepSeek could not be reached (SSLCertVerificationError)", "sk-x")); });
      KeyShot("key-helper", deep, true, delegate(KeyPanel p) { p.Fail(new KeyTrouble(KeyFault.Helper, "the AI helper, which asks DeepSeek, is not complete", "The repair puts it right.")); });
      KeyShot("key-slow", Eleven.Texts(), false, delegate(KeyPanel p) { p.Fail(Net.Why(new System.Net.WebException("x", System.Net.WebExceptionStatus.Timeout), "ElevenLabs")); });
      if (Wanted("states")) States();
      try { Directory.Delete(made.Root, true); } catch (IOException) { }
      File.WriteAllText(Path.Combine(dir, "layout.txt"), problems.Length == 0 ? "No cropped text in " + files + " images (" + texts + " text blocks measured).\r\n" : problems.ToString());
      Application.Current.Shutdown();
      return problems.Length == 0 ? 0 : 1;
    }

    static void Panel_(string name, FrameworkElement inside) {
      if (!Wanted(name)) return;
      var body = new Border { Background = Pal.B(Pal.Bg), Child = inside }; TextElement.SetFontFamily(body, Pal.Ui); TextElement.SetForeground(body, Pal.B(Pal.Text));
      Draw(name, body, new Size(544, 0), 0);
    }
    static void KeyShot(string name, KeyTexts t, bool stored, Action<KeyPanel> then) { var p = new KeyPanel(t, stored); if (stored || then != null) p.Field.Password = "made-up-key-for-the-picture"; if (then != null) then(p); Panel_(name, p); }

    // ------------------------------------------------------------------ made-up data

    /// <summary>An installation made by the installer: then the launcher can fetch voices and mend itself.</summary>
    static void Installed(AppModel m) {
      Directory.CreateDirectory(m.Paths.P(@"util\setup")); File.WriteAllText(m.Paths.P(SetupFile), "x"); File.WriteAllText(m.Paths.P(@"util\setup\installed.json"), "{\"engine\":\"cuda\",\"offers\":[\"breeze\",\"qwen\",\"kokoro\"]}");
      m.Report.Gpu.Driver = 591; m.Report.Gpu.Cuda = 12;
    }
    const string SetupFile = @"util\setup\setup.exe";
    static void Shelf(AppModel m, int n) {
      m.Set.KeepCopy = "true"; m.Shelf = new List<Play>(); m.Kept = new Kept { On = true, Dir = Stageplays.DefaultDir };
      for (int i = 0; i < n; i++) {
        Evening e = i == 0 ? Example() : i == 1 ? new Evening { Title = "The Letter from Barcelona, and What Was in It", Lines = 88, Minutes = 9.2, Ending = "Grace packs a bag, and Trip helps her fold the coat", Full = true } : i == 2 ? new Evening { Lines = 0 } : new Evening { Lines = 60 + i, Minutes = i % 3 == 0 ? 0 : 5 + i };
        var p = new Play { Name = "Facade Stageplay " + i + ".txt", File = "x", Size = i, Date = new DateTime(2026, 12, 24, 0, 48, 0).AddHours(-31 * i), Text = e }; m.Shelf.Add(p); m.Kept.Files[p.Name] = "x";
      }
    }
    static Evening Example() { return new Evening { File = "Facade Stageplay 0.txt", When = "Friday 11 December, 21:30", Lines = 140, Minutes = 18.2, Full = true, Title = "Eleven O'Clock", Ending = "They agree that it is over, and are kind about it.", Epilogue = "Trip slept on the couch that night, and for the first time in ten years nobody pretended it was because of his back. Grace kept the paintings." }; }
    static void Ended(AppModel m) { Shelf(m, 1); Launching(m, 5, ""); m.Phase = Phase.Ended; m.Result = new LaunchResult { Evening = Example() }; }

    static CheckItem I(string g, string id, string t, string d) { return new CheckItem { Group = g, Id = id, Title = t, Detail = d }; }
    static CheckItem Bad(CheckItem i, CheckState s, string detail, string fix, string shrt, Modes blocks) { i.State = s; i.Detail = detail; i.FixLabel = fix; i.Short = shrt; i.Blocks = blocks; return i; }

    const string Teller = "storyteller:8b";
    static Paths real;

    static System.Windows.Input.KeyEventArgs Key(System.Windows.Input.Key k, Visual v) { return new System.Windows.Input.KeyEventArgs(System.Windows.Input.Keyboard.PrimaryDevice, PresentationSource.FromVisual(v), 0, k) { RoutedEvent = System.Windows.Input.Keyboard.PreviewKeyDownEvent }; }
    static void Press(Button b) { b.RaiseEvent(new RoutedEventArgs(System.Windows.Controls.Primitives.ButtonBase.ClickEvent)); }

    const string LastFile = @"logs\last_context.json";
    /// <summary>An evening has been played: the text that went to the models, made up from the real prompts.</summary>
    static void Evening_(AppModel m) {
      m.Set.Script = "christmas-eve";
      Func<List<SentBlock>, object[]> of = delegate(List<SentBlock> l) { return l.ConvertAll(delegate(SentBlock b) { return (object)new Dictionary<string, object> { { "id", b.Id }, { "title", b.Title }, { "text", b.Later ? Example(b.Id) : b.Text } }; }).ToArray(); };
      SentText t = SentText.Preview(m.Book, m.Set, "Somebody has written to them, and only one of them has mentioned it.\nGrace wants to be asked. Trip wants to talk about anything else.");
      File.WriteAllText(m.Paths.P(LastFile), Json.Write(new Dictionary<string, object> { { "when", "2026-12-23 13:05" }, { "title", "One New Message" },
        { "writer", new Dictionary<string, object> { { "name", "Claude Opus 5.6" }, { "blocks", of(t.WriterBlocks) } } }, { "drama", new Dictionary<string, object> { { "name", "Claude Opus 5.6" }, { "blocks", of(t.DramaBlocks) } } } }));
    }
    static string Example(string id) {
      if (id != "script") return id == "now" ? "Jane just said that last line, to Trip." : id == "facts" ? "Right now, about 9:40 in the evening: Jane has been here about 3 minutes and stands next to Grace; nobody has a drink." : id == "idea" ? "What Jane seems to be after: the truth about the message. If it fits after answering: Grace says who it was from." : "Something that was made up for this picture.";
      var b = new StringBuilder("THE EVENING SO FAR (they were first heard through the door):"); for (int i = 0; i < 9; i++) b.Append("\nGRACE: You tell her. He was your friend.\nTRIP: I already poured the first drink.\nJANE: is that a tuba behind the couch?");
      return b.ToString();
    }

    /// <summary>A throw-away project folder with what the lists read from files.</summary>
    static Paths MadeUp() {
      string root = Path.Combine(Path.GetTempPath(), "facade-screens-" + System.Diagnostics.Process.GetCurrentProcess().Id), data = Path.Combine(root, @"util\mod\llm\data");
      Directory.CreateDirectory(data);
      File.WriteAllText(Path.Combine(data, "local_models.json"), "{\"gemma4:12b\": {\"verdict\": \"Quick, funny and moving.\", \"first_s\": 1.3, \"drama\": \"Plans well, but takes its time.\"}, \"" + Teller + "\": {\"verdict\": \"Fast and lively, and it goes along with everything.\", \"first_s\": 1.7}, \"gemma4:latest\": {\"verdict\": \"Small and quick. Good banter, but the story stays on the surface.\", \"first_s\": 1.8}}");
      ModelNeeds.CacheFile = Path.Combine(root, "needs.json");
      File.WriteAllText(ModelNeeds.CacheFile, "{\"gemma4:12b|8000000000\": 7799, \"qwen3.5:9b|6500000000\": 6705, \"" + Teller.ToLowerInvariant() + "|4700000000\": 5814, \"gemma4:latest|9600000000\": 3867, \"somebody/chatter-9b:latest|9500000000\": 3867, \"hf.co/somebody/example-27b-gguf:q4_k_m|16400000000\": 16333}");
      Eleven.Use(new List<ElevenVoice> { new ElevenVoice { Id = LauncherSettings.ElaraId, For = "grace", Name = "Laura", About = "bright, quick, a little sarcastic" }, new ElevenVoice { Id = "EXAVITQu4vr4xnSDxMaL", For = "grace", Name = "Sarah", About = "calm, warm, self-assured" },
        new ElevenVoice { Id = LauncherSettings.EddieId, For = "trip", Name = "Eric", About = "smooth, friendly, trustworthy" }, new ElevenVoice { Id = "iP95p4xoKVk53GoZ742B", For = "trip", Name = "Chris", About = "casual, down-to-earth" } });
      // the prompts of this project, two scripts of the player, and one story with secrets
      string prompts = Path.Combine(root, @"util\mod\llm\prompts"), scripts = Path.Combine(root, @"util\mod\scripts"), cards = Path.Combine(data, "story_cards"); var p = new Paths(root);
      foreach (string d in new[] { prompts, scripts, cards, Path.Combine(root, "logs") }) Directory.CreateDirectory(d);
      foreach (string f in Directory.GetFiles(scripts)) File.Delete(f);
      foreach (string n in new[] { Prompts.Strong, Prompts.Small, Prompts.Drama }) {
        string from = null; foreach (string d in new[] { real.Llm, real.P(@"src\llm") }) if (from == null && File.Exists(Path.Combine(d, "prompts", n)) && Prompts.Read(Path.Combine(d, "prompts", n)).Count > 0) from = Path.Combine(d, "prompts", n);
        if (from != null) File.Copy(from, Path.Combine(prompts, n), true);
        else File.WriteAllText(Path.Combine(prompts, n), "[[setting edit|The setting|Where and when.]]\nOne evening.\n[[trip edit|Trip|Who he is.]]\nTRIP, 31.\n[[tonight fixed|Tonight's story|From the card.]]\n{tonight}\n[[wishes edit|Your wishes for tonight|Anything.]]\n[[format fixed|The form of the answer|Read by the game.]]\nJSON.\n");
      }
      var mine = new Script { Slug = "christmas-eve", Name = "Christmas Eve, and nobody bought a tree" };
      mine.Parts["trip"] = "TRIP, 31. Salesman, from a poor family upstate. Tonight he wears a paper crown and will not say why. Warm, loud, wants everybody to have a good time, and falls apart when somebody asks him what he wished for.\n\nWhen he is cornered he sings.";
      mine.Parts["past"] = string.Concat(System.Linq.Enumerable.Repeat("They met in college, at a party that neither of them wanted to go to. ", 15)); mine.Parts["wishes"] = "It is Christmas Eve. There is no tree. Somebody has to say whose fault that is.";
      File.WriteAllText(Path.Combine(scripts, "christmas-eve.json"), ScriptBook.ToJson(mine)); File.WriteAllText(Path.Combine(scripts, "half-written.json"), "{\"name\": \"Half wr");
      File.WriteAllText(Path.Combine(cards, "card1.json"), "{\"id\":\"card1\",\"title\":\"The Letter from Barcelona\",\"occasion\":\"They asked the guest over because something has to be read aloud.\",\"truth\":\"A letter came three weeks ago. Grace has read it, Trip has hidden it.\",\"guest\":\"The guest knows the handwriting.\",\"grace\":{\"wants\":\"to be asked\",\"lie\":\"It was only a bill.\"},\"trip\":{\"wants\":\"to talk about anything else\",\"lie\":\"What letter?\"},\"secrets\":[{\"id\":\"a\",\"truth\":\"Trip answered it.\"},{\"id\":\"b\",\"truth\":\"Grace booked a flight.\"}]}");
      return p;
    }

    /// <summary>Everything but writers and voices, all fine.</summary>
    static Report Base() {
      var r = new Report { OllamaUp = true, OllamaInstalled = true, VoiceReady = true, LargePicture = true, DeepSeekKey = true, Gpu = new GpuInfo { Name = "RTX 5070", TotalMB = 12227, FreeMB = 11690 } };
      r.Models.Add(new ModelInfo { Name = "gemma4:12b", Size = 8000000000 });
      r.Models.Add(new ModelInfo { Name = "qwen3.5:9b", Size = 6500000000 });
      r.Models.Add(new ModelInfo { Name = Teller, Size = 4700000000 });
      r.Models.Add(new ModelInfo { Name = "gemma4:latest", Size = 9600000000, Params = "8.0B" });
      r.Models.Add(new ModelInfo { Name = "somebody/chatter-9b:latest", Size = 9500000000 });
      r.Models.Add(new ModelInfo { Name = "hf.co/somebody/Example-27B-GGUF:Q4_K_M", Size = 16400000000 });
      r.Items.AddRange(new[] {
        I(Checker.G1, "files", "Game files", "The game engine and its Java are in place."), I(Checker.G1, "links", "Pictures, sounds and animations", "All five folders are there."),
        I(Checker.G1, "labels", "Windows permissions", "The game, its Java, the mod menu and the AI helper run at the same level."), I(Checker.G1, "mod", "The mod inside the game", "Built 1 December, 12:00."),
        I(Checker.G1, "display", "Large, sharp picture", "Installed. F11 switches between full screen and window during the game."), I(Checker.G1, "game", "No other copy running", "Nothing is in the way."),
        I(Checker.G2, "helper", "AI helper", "Installed in util\\mod\\llm."), I(Checker.G2, "scene", "Live story engine", "Writes the evening while you play."),
        I(Checker.G2, "overlay", "Subtitles and mod menu", "The helper that draws over the game is in place."), I(Checker.G2, "slots", "Voice slots", "72 for Grace, 72 for Trip."), I(Checker.G2, "cards", "Story cards", "8 extra stories to pick from."),
        P(I(Checker.G5, "voice", "Voices on this PC", "Marlowe speaks for Grace. Teddy speaks for Trip."), "grace", "trip"), I(Checker.G4, "memory", "Memory", "21.4 GB free."), I(Checker.G4, "vram", "Graphics memory", "11.4 GB free of 11.9 GB on the RTX 5070."), I(Checker.G4, "disk", "Disk space", "48.2 GB free on drive C:.") });
      return r;
    }
    static CheckItem P(CheckItem i, params string[] parts) { i.Parts = parts; return i; }
    static void Writers(Report r, params CheckItem[] l) { r.Items.InsertRange(r.Items.FindIndex(delegate(CheckItem i) { return i.Group == Checker.G5; }), l); }

    static Report Here() {
      Report r = Base();
      Writers(r, I(Checker.G3, "ollama", "Ollama installed", @"C:\Users\Josh\AppData\Local\Programs\Ollama"), I(Checker.G3, "running", "Ollama running", "Version 0.32.14 answers at http://localhost:11434"),
        P(I(Checker.G3, "model", "Model that writes", "Storyteller 8B, 4.7 GB."), "writer"), I(Checker.G3, "loaded", "Loading the model", "The game loads it by itself while the curtain is closed."));
      r.Claude = new ClaudeInfo { State = ClaudeState.Ok, Plan = "Max" };
      return r;
    }
    static List<ElevenVoice> Account() {
      return new List<ElevenVoice> { new ElevenVoice { Id = "v1", Name = "Jessica", About = "female, young, american, playful", For = "grace" }, new ElevenVoice { Id = LauncherSettings.ElaraId, Name = "Laura", About = "female, young, american, sassy", For = "grace" }, new ElevenVoice { Id = LauncherSettings.EddieId, Name = "Eric", About = "male, middle aged, american, smooth", For = "trip" }, new ElevenVoice { Id = "v3", Name = "My own Trip", For = "" } };
    }
    static Report WithClaude(ClaudeState st) {
      Report r = Base(); r.Claude = new ClaudeInfo { State = st, Plan = st == ClaudeState.Ok ? "Max" : "" }; r.Writer = "claude";
      CheckItem c = P(I(Checker.G3, "claude", "Claude writes the dialogue and runs the drama", "Claude Code is signed in (Max plan). What you type in the game is sent to Claude."), "writer");
      if (st != ClaudeState.Ok) Bad(c, CheckState.Fail, r.Claude.Why + ".", st == ClaudeState.Missing ? "Get Claude" : "Sign in", r.Claude.Why, Modes.Remaster);
      Writers(r, c);
      return r;
    }
    static Report TakesOver() {
      Report r = WithClaude(ClaudeState.SignedOut); CheckItem c = Get(r, "claude"); c.State = CheckState.Warn; c.Detail += " Until then DeepSeek writes."; r.Writer = "deepseek"; r.WriterNote = r.Claude.Why + ", so DeepSeek writes tonight.";
      return r;
    }
    static Report WithEleven(ElevenInfo e, bool key) {
      Report r = WithClaude(ClaudeState.Ok); r.ElevenKey = key; r.Eleven = e;
      string why = !key ? "no ElevenLabs key is stored" : e.Why;
      CheckItem i = P(I(Checker.G5, "eleven", "ElevenLabs speaks for Grace and Trip", "The lines of Grace and Trip are sent to ElevenLabs. " + (e == null ? "" : e.Credits)), "grace", "trip"); i.FixLabel = key ? "Change key" : "Add key";
      if (why.Length > 0) Bad(i, CheckState.Fail, char.ToUpper(why[0]) + why.Substring(1) + ".", i.FixLabel, why, Modes.Ai);
      r.Items[r.Items.FindIndex(delegate(CheckItem x) { return x.Group == Checker.G5; })] = i;
      return r;
    }
    static Report TooMuch() {
      Report r = Here(); Get(r, "model").Detail = "Gemma 4 12B, 8.0 GB.";
      CheckItem i = P(Bad(I(Checker.G4, "fit", "Room on the graphics card", ""), CheckState.Fail, "Gemma 4 12B (7.6 GB) and the acting voices (4.2 GB) together need more than the RTX 5070 has to give (11.4 GB).", null, "tonight's choices are too much for the graphics card", Modes.Remaster), "fit");
      r.Items.Insert(r.Items.IndexOf(Get(r, "vram")), i);
      return r;
    }
    static Report NoModels(bool installed) {
      Report r = Here(); r.Models.Clear(); r.OllamaInstalled = installed; r.OllamaUp = installed;
      Bad(Get(r, "model"), installed ? CheckState.Fail : CheckState.Info, Teller + " is not installed in Ollama.", installed ? "Download" : null, "Storyteller 8B is not installed in Ollama", Modes.Ai);
      if (!installed) P(Bad(Get(r, "ollama"), CheckState.Fail, "Ollama runs the language model on this PC. It is a free, separate program.", "Get Ollama", "Ollama is not installed", Modes.Ai), "writer");
      return r;
    }
    /// <summary>A player with models of their own that nobody has tried with this mod.</summary>
    static Report OwnModel(Report r) {
      r.Models.Clear(); r.Models.Add(new ModelInfo { Name = "somebody/night-writer-13b:Q4_K_M", Size = 7900000000 }); r.Models.Add(new ModelInfo { Name = "mistral:latest", Size = 4400000000, Params = "7.2B" }); r.Models.Add(new ModelInfo { Name = "my-very-large-one:70b", Size = 40000000000 });
      r.Suggested = "somebody/night-writer-13b:Q4_K_M"; Get(r, "model").Detail = "Somebody Night Writer 13B, 7.9 GB. Suggested from your own models. " + Verdicts.Untested; return r;
    }
    static GpuInfo SmallCard { get { return new GpuInfo { Name = "GTX 1070 Ti", TotalMB = 8192, FreeMB = 7600, Cuda = 6.1, Driver = 581 }; } }
    /// <summary>A typical older PC: 16 GB, a card with 8 GB that is too old for the voices, and the acting voices were chosen.</summary>
    static Report Small(Report r) {
      r.Gpu = SmallCard; Get(r, "memory").Detail = "11.2 GB free of 15.9 GB."; Get(r, "vram").Detail = "7.4 GB free of 8.0 GB on the GTX 1070 Ti.";
      Bad(Get(r, "model"), CheckState.Fail, "gemma4:12b is not installed in Ollama. " + Checker.TooBig("gemma4:12b", r), "Pick another", "Gemma 4 12B is not installed in Ollama", Modes.Ai);
      Bad(Get(r, "voice"), CheckState.Fail, "The acting voices are not installed. " + Kit.Not("breeze", r.Gpu, false) + " The Kokoro voices can speak instead. A download of about 400 MB.", "Get Kokoro", "the acting voices are not installed", Modes.Ai);
      return r;
    }
    static CheckItem Get(Report r, string id) { return r.Items.Find(delegate(CheckItem i) { return i.Id == id; }); }
    static Report OllamaOff() {
      Report r = Here(); r.OllamaUp = false;
      Bad(Get(r, "running"), CheckState.Warn, "Not running. PLAY starts it for you.", "Start now", null, Modes.None).PlayFixes = true;
      Bad(Get(r, "model"), CheckState.Info, "Storyteller 8B is chosen. Ollama has to run before this can be checked.", null, null, Modes.None);
      return r;
    }
    static Report Silent(Report r) {
      r.VoiceReady = false;
      Bad(Get(r, "voice"), CheckState.Fail, "The realistic voices are not installed yet. Installing downloads several gigabytes.", "Install", "the realistic voices are not installed", Modes.Ai);
      return r;
    }
    static Report NoVoice() {
      Report r = Silent(OllamaOff()); r.LargePicture = false;
      Bad(Get(r, "display"), CheckState.Info, "Not installed. The game runs in its old small window.", "Build", null, Modes.None);
      Bad(Get(r, "scene"), CheckState.Fail, "This version of the mod does not contain it yet. Enhanced and Classic work without it.", null, "the live story engine is not built", Modes.Remaster);
      return r;
    }
    static Report Broken() {
      Report r = NoVoice();
      Bad(Get(r, "links"), CheckState.Fail, "Not found: textures, nlu.", "Reconnect", "some game folders are missing", Modes.All);
      Bad(Get(r, "labels"), CheckState.Fail, "Marked as untrusted by Windows: animEngineStarter.exe, java.exe, javaw.exe, python.exe, pythonw.exe. The game would hang while loading, or the voices would stay silent.", "Fix", "x", Modes.All);
      Bad(Get(r, "helper"), CheckState.Fail, "The program that connects the game to the language model is not installed. Installing needs Python and downloads a few packages.", "Install", "x", Modes.Ai);
      Bad(Get(r, "game"), CheckState.Warn, "The game is closed but its Java is still running.", "Close them", null, Modes.None).Title = "Leftovers of the last evening";
      Bad(Get(r, "vram"), CheckState.Warn, "3.1 GB free of 11.9 GB on the RTX 5070. The evening needs about 9.8 GB, so close other games and video apps, or choose something smaller.", null, null, Modes.None);
      Bad(Get(r, "disk"), CheckState.Warn, "1.2 GB free on drive C:. That is tight; free up a few gigabytes.", null, null, Modes.None);
      return r;
    }
    static void Ask(AppModel m) { Asks(m, Trouble.From(m.Report, m.Set, m.Paths, m.Voice).ToArray()); }
    static void Asks(AppModel m, params Trouble[] l) { m.Asks = new List<Trouble>(l); m.Phase = Phase.Blocked; }
    static Trouble Fix(Trouble t, string id, string label) { t.FixId = id; t.FixLabel = label; return t; }
    static LauncherSettings With(LauncherSettings s, string drama) { s.Drama = drama; s.Write("deepseek:deepseek-flash"); return s; }
    static void Launching(AppModel m, int done, string now) {
      m.Flow = new LaunchFlow(m.Paths, m.Set) { Now = now }; m.Phase = Phase.Launching;
      for (int i = 0; i < m.Flow.Stages.Count; i++) m.Flow.Stages[i].State = i < done ? StageState.Done : i == done ? StageState.Active : StageState.Todo;
    }
    static void Problem(AppModel m, int at, LaunchResult r) { Launching(m, at, ""); if (r.Code == "running") foreach (Stage s in m.Flow.Stages) s.State = StageState.Todo; else m.Flow.Stages[at].State = StageState.Failed;
      m.Phase = Phase.Problem; m.Result = r; }

    // ------------------------------------------------------------------ rendering

    static Paths made;
    static void Shot(string name, Size size, Report r, Action<AppModel> prepare) { Shot(name, size, r, prepare, "home"); }
    static void Shot(string name, Size size, Report r, Action<AppModel> prepare, string page) { Shot(name, size, r, prepare, page, null); }
    static void Shot(string name, Size size, Report r, Action<AppModel> prepare, string page, Action<Shell> act) {
      if (made == null) made = MadeUp(); if (!Wanted(name)) return;
      File.Delete(made.P(LastFile)); if (File.Exists(made.P(SetupFile))) File.Delete(made.P(SetupFile));
      var m = new AppModel(made) { Demo = true, Report = r, Set = new LauncherSettings { Model = "gemma4:12b" }, SaveError = null };
      for (int i = 1; i <= 8; i++) m.Cards.Add(new StoryCard { Id = "card" + i, Title = i == 1 ? "The Letter from Barcelona" : "Example story " + i, Teaser = i == 1 ? "Somebody wrote to them. Only one of them has mentioned it." : "A teaser without spoilers." });
      m.Voice = new VoiceEngine { Installed = true, Detail = "Installed with 6 voices.", Models = new List<string> { "breeze", "qwen3", "qwen3-cpu", "kokoro" } };
      foreach (string v in new[] { "marlowe|grace|low, husky, velvety rasp", "sloane|grace|cool, smoky, quick and dry", "june|grace|low, warm, melodic, teasing", "brooks|trip|warm, buoyant, a little hoarse", "teddy|trip|bright, sunny, cracks when upset", "chase|trip|sunny, rough edge, too confident" }) {
        string[] x = v.Split('|'); m.Voice.Voices.Add(new VoiceChoice { Id = x[0], Name = char.ToUpperInvariant(x[0][0]) + x[0].Substring(1), For = x[1], About = x[2] });
      }
      m.Book.Demo = true;
      if (prepare != null) prepare(m);
      var shell = new Shell(m);
      bool end = page.EndsWith("-end"), middle = page.EndsWith("-middle");
      shell.Show(end || middle ? page.Substring(0, page.LastIndexOf('-')) : page);
      if (page == "settings:advanced-end") shell.Settings.Ask(true);
      Draw(name, shell, size, end ? 1 : middle ? 0.55 : 0, act == null ? (Action)null : delegate { act(shell); });
    }

    static void Draw(string name, FrameworkElement root, Size size, double scroll) { Draw(name, root, size, scroll, null); }
    static void Draw(string name, FrameworkElement root, Size size, double scroll, Action act) {
      // a real (off-screen) window, so styles, bindings and visibility work exactly as in the application
      var w = new Window { Content = root, WindowStyle = WindowStyle.None, ResizeMode = ResizeMode.NoResize, ShowInTaskbar = false, ShowActivated = false, Left = -9000, Top = -9000, Width = size.Width, Height = size.Height > 0 ? size.Height : double.NaN, SizeToContent = size.Height > 0 ? SizeToContent.Manual : SizeToContent.Height, Background = Pal.B(Pal.Bg) };
      Unseen.Prepare(w).Show();
      Pump();
      if (act != null) { act(); Pump(); }
      if (scroll > 0) { Each(root, delegate(DependencyObject o) { var s = o as ScrollViewer; if (s != null && s.IsVisible) s.ScrollToVerticalOffset(s.ScrollableHeight * scroll); }); Pump(); }
      Measure(name, root);
      var sh = root as Shell;
      if (name == "home-ready") { Lists("list-stories", sh.Home.StoryBox); Lists("list-writers", sh.Home.Writer.Box); Lists("list-drama", sh.Home.Drama.Box); Lists("list-grace", sh.Home.Voice("grace").Box); }
      if (name == "home-voices-to-get") Lists("list-voices-to-get", sh.Home.Voice("grace").Box);
      if (name == "home-voices-no-card") Lists("list-voices-no-card", sh.Home.Voice("grace").Box);
      if (name == "home-own-models") Lists("list-writers-own-models", sh.Home.Writer.Box);
      if (name == "home-own-models-none") Lists("list-writers-own-none", sh.Home.Writer.Box);
      if (name == "home-small-card") Lists("list-writers-small-card", sh.Home.Writer.Box);
      if (name == "home-eleven") Lists("list-trip", sh.Home.Voice("trip").Box);
      if (name == "home-local") { Lists("list-writers-local", sh.Home.Writer.Box); Lists("list-drama-local", sh.Home.Drama.Box); }
      if (name == "home-enhanced") Lists("list-writers-enhanced", sh.Home.Writer.Box);
      if (name == "home-no-models") Lists("list-writers-download", sh.Home.Writer.Box);
      foreach (int pct in new[] { 100, 150, 200 }) {
        if (pct == 200 && !(name == "home-ready" || name == "states" || name == "settings-who" || name == "settings-evening" || name == "script-mine" || name == "script-rules" || name == "gets-last" || name == "ask-two")) continue;
        Save(name, root, pct);
      }
      w.Close();
    }

    /// <summary>An open drop-down lives in its own window, so it gets its own picture.</summary>
    static void Lists(string name, ComboBox c) {
      c.IsDropDownOpen = true; Pump();
      var pop = (FrameworkElement)((System.Windows.Controls.Primitives.Popup)c.Template.FindName("PART_Popup", c)).Child;
      Measure(name, pop);
      foreach (int pct in new[] { 100, 150 }) Save(name, pop, pct);
      c.IsDropDownOpen = false; Pump();
    }

    static void Save(string name, FrameworkElement e, int pct) {
      var bmp = new RenderTargetBitmap((int)((e.ActualWidth + e.Margin.Left + e.Margin.Right) * pct / 100), (int)((e.ActualHeight + e.Margin.Top + e.Margin.Bottom) * pct / 100), 96.0 * pct / 100, 96.0 * pct / 100, PixelFormats.Pbgra32);
      bmp.Render(e);
      var enc = new PngBitmapEncoder(); enc.Frames.Add(BitmapFrame.Create(bmp));
      using (FileStream f = File.Create(Path.Combine(dir, name + "@" + pct + ".png"))) enc.Save(f);
      files++;
    }

    static void Pump() { Dispatcher.CurrentDispatcher.Invoke(new Action(delegate { }), DispatcherPriority.ApplicationIdle); }

    static void Each(DependencyObject o, Action<DependencyObject> a) { a(o); for (int i = 0; i < VisualTreeHelper.GetChildrenCount(o); i++) Each(VisualTreeHelper.GetChild(o, i), a); }

    static void Measure(string name, FrameworkElement root) {
      Each(root, delegate(DependencyObject o) {
        var t = o as TextBlock;
        if (t == null || !t.IsVisible || t.Text.Length == 0) return;
        var box = t.TemplatedParent as ComboBox; if (box != null && t.Text.Equals(box.ToolTip)) return;      // a name of the player's, given in full by the tooltip
        texts++;
        // the same text without limits: wider than its box (single line) or taller than its box (wrapped) means cropped
        var c = new TextBlock { Text = t.Text, FontFamily = t.FontFamily, FontSize = t.FontSize, FontWeight = t.FontWeight, TextWrapping = t.TextWrapping, LineHeight = t.LineHeight, LineStackingStrategy = t.LineStackingStrategy };
        c.Measure(new Size(t.TextWrapping == TextWrapping.NoWrap ? double.PositiveInfinity : t.ActualWidth + 0.5, double.PositiveInfinity));
        string why = null;
        Geometry clip = System.Windows.Controls.Primitives.LayoutInformation.GetLayoutClip(t);
        if (c.DesiredSize.Width > t.ActualWidth + 1.5) why = "needs " + c.DesiredSize.Width.ToString("0") + " wide, has " + t.ActualWidth.ToString("0");
        else if (clip != null && t.TextTrimming == TextTrimming.None && (clip.Bounds.Width < t.ActualWidth - 1 || clip.Bounds.Height < t.ActualHeight - 1)) why = "is cut off";
        else if (c.DesiredSize.Height > t.ActualHeight + 1.5) why = "needs " + c.DesiredSize.Height.ToString("0") + " high, has " + t.ActualHeight.ToString("0");
        else if (Cut(t, root)) why = "is cut off by what surrounds it";
        else {
          Rect b = t.TransformToAncestor(root).TransformBounds(new Rect(0, 0, t.ActualWidth, t.ActualHeight));
          if (b.Left < -1 || b.Right > root.ActualWidth + 1) why = "leaves the window sideways";
          else if ((b.Bottom > root.ActualHeight + 1 || b.Top < -1) && !InScroll(t)) why = "leaves the window";
        }
        if (why != null) problems.AppendLine(name + ": \"" + t.Text + "\" " + why);
      });
    }
    /// <summary>A panel around the text gives it less room than it takes. What scrolls is only checked sideways.</summary>
    static bool Cut(TextBlock t, FrameworkElement root) {
      bool scrolls = false;
      for (DependencyObject o = VisualTreeHelper.GetParent(t); o != null && o != root; o = VisualTreeHelper.GetParent(o)) {
        if (o is ScrollViewer) scrolls = true;
        var e = o as FrameworkElement; if (e == null) continue;
        Geometry g = System.Windows.Controls.Primitives.LayoutInformation.GetLayoutClip(e); if (g == null || e is ScrollContentPresenter) continue;
        Rect b = t.TransformToAncestor(e).TransformBounds(new Rect(0, 0, t.ActualWidth, t.ActualHeight)), c = g.Bounds;
        if (b.Left < c.Left - 1.5 || b.Right > c.Right + 1.5 || !scrolls && (b.Top < c.Top - 1.5 || b.Bottom > c.Bottom + 1.5)) return true;
      }
      return false;
    }
    static bool InScroll(DependencyObject o) { while (o != null) { if (o is ScrollViewer) return true; o = VisualTreeHelper.GetParent(o); } return false; }

    // ------------------------------------------------------------------ control sheet

    static void States() {
      var g = new Grid { Background = Pal.B(Pal.Bg), Margin = new Thickness(0) };
      TextElement.SetFontFamily(g, Pal.Ui); TextElement.SetFontSize(g, 14); TextElement.SetForeground(g, Pal.B(Pal.Text)); g.UseLayoutRounding = true;
      string[] st = { "", "hover", "focus", "pressed", "disabled" }, names = { "Normal", "Hover", "Focus", "Pressed", "Disabled" };
      for (int c = 0; c < 6; c++) g.ColumnDefinitions.Add(new ColumnDefinition { Width = c == 0 ? new GridLength(92) : new GridLength(1, GridUnitType.Star) });
      int row = 0;
      Action<string, Func<int, FrameworkElement>> add = delegate(string label, Func<int, FrameworkElement> make) {
        g.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        TextBlock l = Ui.Text(label, 13.5, Pal.Muted); l.VerticalAlignment = VerticalAlignment.Center; l.Margin = new Thickness(16, 0, 0, 0); Grid.SetRow(l, row); g.Children.Add(l);
        for (int i = 0; i < 5; i++) {
          FrameworkElement e = make(i); e.Margin = new Thickness(8, 7, 8, 7); e.VerticalAlignment = VerticalAlignment.Center;
          if (e is Control) { Fx.SetForce(e, st[i]); if (st[i] == "disabled") e.IsEnabled = false; }
          Grid.SetRow(e, row); Grid.SetColumn(e, i + 1); g.Children.Add(e);
        }
        row++;
      };
      add("", delegate(int i) { return Ui.Head(names[i], 15); });
      add("Play", delegate(int i) { Button b = Ui.Btn("PLAY", "Play", null); b.HorizontalAlignment = HorizontalAlignment.Left; return b; });
      add("Main", delegate(int i) { Button b = Ui.Btn("Try again", "Main", null); b.HorizontalAlignment = HorizontalAlignment.Left; return b; });
      add("Button", delegate(int i) { Button b = Ui.Btn("Check again", null, null); b.HorizontalAlignment = HorizontalAlignment.Left; return b; });
      add("Link", delegate(int i) { Button b = Ui.Btn("See what is missing", "Link", null); b.HorizontalAlignment = HorizontalAlignment.Left; return b; });
      add("Navigation", delegate(int i) { RadioButton r = Ui.Radio("Tonight", "Nav", "n" + i, "x", delegate { }); r.IsChecked = i == 0; r.HorizontalAlignment = HorizontalAlignment.Left; return r; });
      add("Mode", delegate(int i) { return Ui.Radio(Ui.Head("Enhanced", 16), "Card", "c" + i, "x", delegate { }); });
      add("Chosen", delegate(int i) { RadioButton r = Ui.Radio(Ui.Head("Enhanced", 16), "Card", "d" + i, "x", delegate { }); r.IsChecked = true; return r; });
      add("Length", delegate(int i) { return Ui.Radio("Normal", "Seg", "s" + i, "x", delegate { }); });
      add("Chosen", delegate(int i) { RadioButton r = Ui.Radio("Normal", "Seg", "t" + i, "x", delegate { }); r.IsChecked = true; return r; });
      add("Switch", delegate(int i) { return Ui.Row(Force(Ui.Toggle("Off", false, delegate { }), st[i]), Ui.M(Force(Ui.Toggle("On", true, delegate { }), st[i]), 14, 0, 0, 0)); });
      add("List", delegate(int i) { ComboBox c = Ui.Combo("x"); Ui.Fill(c, new List<Option> { new Option("a", "Surprise me", "") }, "a"); return c; });
      add("Slider", delegate(int i) { return new Slider { Maximum = 100, Value = 60 }; });
      g.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
      StackPanel gl = Ui.Row(); foreach (string k in new[] { "ok", "info", "warn", "fail", "busy", "todo" }) { gl.Children.Add(new Glyph { Kind = k }); gl.Children.Add(Ui.M(Ui.Text(k, 13.5, Pal.Muted), 6, 0, 22, 0)); }
      gl.Margin = new Thickness(8, 10, 0, 16); Grid.SetRow(gl, row); Grid.SetColumn(gl, 1); Grid.SetColumnSpan(gl, 5); g.Children.Add(gl);
      Draw("states", g, new Size(1080, 760), 0);
    }
    static Control Force(Control c, string s) { Fx.SetForce(c, s); if (s == "disabled") c.IsEnabled = false; return c; }
  }
}
