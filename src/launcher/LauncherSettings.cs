using System;
using System.Collections.Generic;
using System.Globalization;

namespace FacadeLauncher {
  [Flags]
  public enum Modes { None = 0, Remaster = 1, Enhanced = 2, Classic = 4, Ai = 3, All = 7 }

  public sealed class LauncherSettings {
    public const string DefaultModel = "gemma4:12b"; public const int DefaultModelMB = 7800;       // tested most with this mod, offered but never required. Graphics memory (brain.least_mb), known before it is installed
    public const string DefaultModelSize = "8 GB";                                     // its download
    public const string DefaultUrl = "http://localhost:11434";
    public const string GraceHere = "marlowe", TripHere = "teddy";
    public const string ElaraId = "WQP7cQUF5aAS6Axh5yaa", EddieId = "l7kNoIfnJKPg7779LI2t";     // DEFAULT in eleven.py

    public Modes Mode = Modes.Remaster;
    /// <summary>"random", "original", the id of a card, "fresh" = invented tonight, "idea" = invented tonight around the player's idea.</summary>
    public string Story = "random", Idea = "";
    public const int IdeaMax = 300;
    public string Length = "normal";
    public bool Subtitles = true;
    public string Model = DefaultModel;
    /// <summary>Nobody has chosen a model of this PC yet (ai.ollama.model is missing or empty). Then Model is a suggestion from the player's own ones (OwnModels.Best) and is written down when they press PLAY.</summary>
    public bool ModelOpen;
    public string Url = DefaultUrl;
    /// <summary>The last voices of this PC and the last Windows voices: offered again when they are needed.</summary>
    public string VoiceEngine = "breeze", VoiceGrace = GraceHere, VoiceTrip = TripHere;
    public string WinGrace = "Microsoft Zira Desktop", WinTrip = "Microsoft David Desktop";
    public int Volume = 100, Rate = 0;
    public bool Hints = true;
    public bool UnloadAfter = true;

    public static readonly string[] Lengths = { "short", "normal", "long", "endless" };

    public static string ModeKey(Modes m) { return m == Modes.Remaster ? "remaster" : m == Modes.Enhanced ? "enhanced" : "classic"; }
    public static string ModeName(Modes m) { return m == Modes.Remaster ? "Remastered" : m == Modes.Enhanced ? "Enhanced" : "Classic"; }

    public LauncherSettings Clone() { return (LauncherSettings)MemberwiseClone(); }

    static bool B(string v, bool def) {
      if (v == null) return def;
      v = v.Trim().ToLowerInvariant();
      return v == "true" || v == "1" || v == "yes";
    }
    static int I(string v, int def, int lo, int hi) {
      int n; if (v == null || !int.TryParse(v.Trim(), out n)) return def;
      return Math.Max(lo, Math.Min(hi, n));
    }

    /// <summary>Who writes the Remastered evening: "claude", "deepseek", or anything else = a model on this PC ("auto").</summary>
    public string Brain = "claude";
    public string ClaudeModel = "claude-opus-5-6", DeepSeekModel = "deepseek-flash";
    public bool Online { get { return Mode == Modes.Remaster && (Brain == "claude" || Brain == "deepseek"); } }

    /// <summary>The writer as in the menus: "claude:claude-opus-5-6", "local:gemma4:12b". Enhanced always has a model on this PC.</summary>
    public string WriterId { get { return Online ? Brain == "claude" ? "claude:" + ClaudeModel : "deepseek:" + DeepSeekModel : "local:" + Model; } }

    /// <summary>Chooses the writer. In Enhanced only the model on this PC; the writer of Remastered stays.</summary>
    public void Write(string id) {
      string model = id.Substring(id.IndexOf(':') + 1);
      if (id.StartsWith("claude:")) { Brain = "claude"; ClaudeModel = model; }
      else if (id.StartsWith("deepseek:")) { Brain = "deepseek"; DeepSeekModel = model; }
      else { if (Mode != Modes.Enhanced) Brain = "auto"; Model = model; ModelOpen = false; }
    }

    /// <summary>The drama manager of Remastered: "same" (as the writer), "cards" (no AI), or like WriterId.</summary>
    public string Drama = "same";
    /// <summary>The drama manager's own model like WriterId, or "" when there is none beside the writer's.</summary>
    public string DramaId { get { return Mode != Modes.Remaster || Drama == "same" || Drama == "cards" || Same(Drama, WriterId) ? "" : Drama; } }
    static bool Same(string a, string b) { return a.StartsWith("local:") && b.StartsWith("local:") ? ModelInfo.Same(a.Substring(6), b.Substring(6)) : a == b; }

    /// <summary>Models of this PC that run tonight, each once.</summary>
    public List<string> LocalModels() {
      var l = new List<string>(); if (Mode == Modes.Classic) return l;
      foreach (string id in new[] { WriterId, DramaId }) if (id.StartsWith("local:")) l.Add(id.Substring(6));
      return l;
    }

    // who speaks, see Speaker
    public string SpeakerGrace = "breeze:" + GraceHere, SpeakerTrip = "breeze:" + TripHere;
    public Speaker Of(string who) { return Speaker.Parse(who == "grace" ? SpeakerGrace : SpeakerTrip) ?? new Speaker("breeze", who == "grace" ? GraceHere : TripHere); }
    public List<Speaker> Speakers() { var l = new List<Speaker>(); if (Mode != Modes.Classic) foreach (string w in Speaker.Both) l.Add(Of(w)); return l; }

    /// <summary>Chooses a voice and remembers it as the last one of its kind. name: only for ElevenLabs.</summary>
    public void Speak(string who, Speaker x, string name) {
      bool g = who == "grace";
      if (g) SpeakerGrace = x.ToString(); else SpeakerTrip = x.ToString();
      if (x.Neural) { VoiceEngine = x.Model; if (g) VoiceGrace = x.Voice; else VoiceTrip = x.Voice; }
      else if (x.Model == "windows") { if (g) WinGrace = x.Voice; else WinTrip = x.Voice; }
      else if (x.Model == "elevenlabs") { if (g) { ElevenGrace = x.Voice; ElevenGraceName = name ?? ""; } else { ElevenTrip = x.Voice; ElevenTripName = name ?? ""; } }
    }
    public bool Uses(string voiceModel) { return Speakers().Exists(delegate(Speaker x) { return x.Model == voiceModel; }); }

    /// <summary>What happens when a chosen part stops working: "ask" the player, or "auto" = the next best one takes over.</summary>
    public string StandIn = "ask";
    public bool Auto { get { return StandIn == "auto"; } }

    public string ElevenGrace = ElaraId, ElevenTrip = EddieId, ElevenGraceName = "Elara", ElevenTripName = "Eddie";   // the last ones chosen

    // notes/settings.md; the first value of each is the default
    public string Script = "";                 // the player's own prompts: util/mod/scripts/slug.json, "" = the default
    public string Mood = "", Content = "mature", Patience = "normal", Quiet = "normal", Door = "20", Looks = "normal", Creativity = "normal";
    public bool Period = true, NewEndings = true, Think = false, Transcripts = true;
    public string SubSize = "normal", Hotkey = "INSERT"; public bool SubNames = true, SubBand = true; public int GameVolume = 100, GameVolume2005 = 100;        // music and sounds in Remastered; the whole sound of the game, voices and all, in Enhanced and Classic

    /// <summary>Copies of the evenings in a folder of the player's (Stageplays.cs): "true", "false", "" = on in an installation, off in the project folder. CopyDir "" = Documents\Facade Stageplays.
    /// CopyHome: Windows protects Documents, so that folder lies in the user's own folder instead; "new" = the player has not been told yet, "true" = told.</summary>
    public string KeepCopy = "", CopyDir = "", CopyHome = "";

    // the picture (notes/display.md)
    public string Picture = "borderless";      // borderless = full screen, window, original
    public string View = "wide", WindowSize = "auto", VSync = "auto";
    public int Edges = 8, Monitor = 0;         // samples for smooth edges; 0 = main screen, else the n of \\.\DISPLAYn

    /// <summary>What the checks depend on; a report made for another key is out of date.</summary>
    public string CheckKey { get { return string.Join("|", Mode, WriterId, Drama, SpeakerGrace, SpeakerTrip, StandIn, Subtitles); } }

    public static LauncherSettings From(PropsFile p, string defaultModel) {
      var s = new LauncherSettings { Model = defaultModel };
      string m = p.Get("ai.mode", "").Trim();
      s.Mode = m == "enhanced" ? Modes.Enhanced : m == "classic" ? Modes.Classic : Modes.Remaster;
      s.Story = NonEmpty(p.Get("ai.story", null), s.Story);
      string idea = NonEmpty(p.Get("ai.story.idea", null), ""); s.Idea = OneLine(NonEmpty(idea, p.Get("launcher.story.idea", "")));
      if (s.Story == "fresh" && (idea.Length > 0 || B(p.Get("launcher.story.own", null), false))) s.Story = "idea";
      s.Length = NonEmpty(p.Get("ai.length", null), s.Length);
      if (Array.IndexOf(Lengths, s.Length) < 0) s.Length = "normal";
      s.Subtitles = B(p.Get("ui.subtitles", null), true);
      s.Model = NonEmpty(p.Get("ai.ollama.model", null), defaultModel); s.ModelOpen = NonEmpty(p.Get("ai.ollama.model", null), "").Length == 0;
      s.Brain = NonEmpty(p.Get("ai.brain", null), s.Brain).ToLowerInvariant();      // unknown values stay as they are
      s.ClaudeModel = NonEmpty(p.Get("ai.claude.model", null), s.ClaudeModel);
      s.DeepSeekModel = NonEmpty(p.Get("ai.brain.model", null), s.DeepSeekModel);
      s.Drama = Drama_(p.Get("ai.drama", null));
      s.StandIn = p.Get("ai.standin", "").Trim().ToLowerInvariant() == "auto" ? "auto" : "ask";
      string eg = p.Get("ai.eleven.grace", "").Trim(), et = p.Get("ai.eleven.trip", "").Trim();
      if (eg.Length > 0) { s.ElevenGrace = eg; s.ElevenGraceName = p.Get("ai.eleven.graceName", "").Trim(); }
      if (et.Length > 0) { s.ElevenTrip = et; s.ElevenTripName = p.Get("ai.eleven.tripName", "").Trim(); }
      s.Url = NonEmpty(p.Get("ai.ollama.url", null), DefaultUrl);
      string engine = NonEmpty(p.Get("ai.voice.engine", null), "auto").ToLowerInvariant();
      s.VoiceEngine = Speaker.IsNeural(engine) ? engine : "breeze";       // "auto" of older versions = the acting voices
      s.VoiceGrace = NonEmpty(p.Get("ai.voice.grace", null), NonEmpty(p.Get("launcher.voice.grace", null), s.VoiceGrace)).ToLowerInvariant();
      s.VoiceTrip = NonEmpty(p.Get("ai.voice.trip", null), NonEmpty(p.Get("launcher.voice.trip", null), s.VoiceTrip)).ToLowerInvariant();
      s.WinGrace = NonEmpty(p.Get("ai.tts.grace", null), s.WinGrace);
      s.WinTrip = NonEmpty(p.Get("ai.tts.trip", null), s.WinTrip);
      // settings from before ai.speaker.*: ElevenLabs for both, or one engine for both
      bool online = p.Get("ai.voices", "").Trim().ToLowerInvariant() == "elevenlabs";
      Func<string, string, string, string, string> old = delegate(string who, string el, string here, string win) {
        Speaker x = Speaker.Parse(p.Get("ai.speaker." + who, ""));
        return x != null ? x.ToString() : online ? "elevenlabs:" + el : engine == "sapi" ? "windows:" + win : s.VoiceEngine + ":" + here;
      };
      s.SpeakerGrace = old("grace", s.ElevenGrace, s.VoiceGrace, s.WinGrace); s.SpeakerTrip = old("trip", s.ElevenTrip, s.VoiceTrip, s.WinTrip);
      s.Volume = I(p.Get("ai.tts.volume", null), 100, 0, 100);
      s.Rate = I(p.Get("ai.tts.rate", null), 0, -10, 10);
      s.Picture = NonEmpty(p.Get("display.mode", null), s.Picture).ToLowerInvariant();
      s.View = One(p.Get("display.view", null), "wide", "original"); s.VSync = One(p.Get("display.vsync", null), "auto", "true", "false");
      string size = p.Get("display.size", "").Trim().ToLowerInvariant(); s.WindowSize = System.Text.RegularExpressions.Regex.IsMatch(size, "^\\d{3,5}x\\d{3,5}$") ? size : "auto";
      s.Edges = I(p.Get("display.msaa", null), 8, 0, 16); s.Monitor = I(p.Get("display.monitor", null), 0, 0, 99);
      s.Hints = B(p.Get("launcher.hints", null), true);
      s.UnloadAfter = B(p.Get("launcher.unloadAfter", null), true);
      s.Script = p.Get("ai.script", "").Trim();
      s.Mood = One(p.Get("ai.opt.mood", null), "", "funny", "dark", "warm"); s.Content = One(p.Get("ai.content", null), "mature", "tv");
      s.Patience = One(p.Get("ai.opt.patience", null), "normal", "patient", "strict"); s.Quiet = One(p.Get("ai.opt.quiet", null), "normal", "slow", "lively"); s.Door = One(p.Get("ai.opt.door", null), "20", "10", "45", "0");
      s.Period = B(p.Get("ai.opt.period", null), true); s.NewEndings = B(p.Get("ai.opt.newEndings", null), true); s.Looks = One(p.Get("ai.opt.looks", null), "normal", "often", "rare");
      s.Think = B(p.Get("ai.opt.think", null), false); s.Creativity = One(p.Get("ai.opt.creativity", null), "normal", "low", "high"); s.Transcripts = B(p.Get("ai.opt.transcripts", null), true);
      s.SubSize = One(p.Get("ui.subtitles.size", null), "normal", "small", "large", "huge"); s.SubNames = B(p.Get("ui.subtitles.names", null), true); s.SubBand = B(p.Get("ui.subtitles.band", null), true);
      s.GameVolume = I(p.Get("audio.game", null), 100, 0, 100);
      s.GameVolume2005 = I(p.Get("audio.game.2005", null) ?? (s.Mode == Modes.Remaster ? null : p.Get("audio.game", null)), 100, 0, 100);        // up to 1.0.1 there was one number for all
      s.Hotkey = NonEmpty(p.Get("overlay.hotkey", null), "INSERT").ToUpperInvariant();
      s.KeepCopy = One(p.Get("launcher.stageplays.copy", null), "", "true", "false"); s.CopyDir = p.Get("launcher.stageplays.dir", "").Trim(); s.CopyHome = One(p.Get("launcher.stageplays.home", null), "", "new", "true");
      return s;
    }

    /// <summary>A value that is one of these, else the first one.</summary>
    static string One(string v, params string[] of) { v = (v ?? "").Trim().ToLowerInvariant(); return Array.IndexOf(of, v) >= 0 ? v : of[0]; }
    static string OneLine(string v) { v = System.Text.RegularExpressions.Regex.Replace(v ?? "", "\\s+", " ").Trim(); return v.Length > IdeaMax ? v.Substring(0, IdeaMax).Trim() : v; }

    /// <summary>Keys that are only written once they differ from the default (missing = default, notes/settings.md).</summary>
    static readonly Dictionary<string, string> Unsaid = New(new LauncherSettings(), new Dictionary<string, string> { { "ai.ollama.model", "" } });

    public void SaveTo(string file) { PropsFile.UpdateQuietly(file, ToKeys(), Unsaid); }

    static string Yes(bool b) { return b ? "true" : "false"; }
    static Dictionary<string, string> New(LauncherSettings s, Dictionary<string, string> d) {
      bool own = s.Story == "idea"; string idea = OneLine(s.Idea);
      d["ai.story.idea"] = own ? idea : ""; d["launcher.story.idea"] = idea; d["launcher.story.own"] = Yes(own);
      d["ai.script"] = s.Script; d["ai.opt.mood"] = s.Mood; d["ai.content"] = s.Content; d["ai.opt.patience"] = s.Patience; d["ai.opt.quiet"] = s.Quiet; d["ai.opt.door"] = s.Door;
      d["ai.opt.period"] = Yes(s.Period); d["ai.opt.newEndings"] = Yes(s.NewEndings); d["ai.opt.looks"] = s.Looks; d["ai.opt.think"] = Yes(s.Think); d["ai.opt.creativity"] = s.Creativity; d["ai.opt.transcripts"] = Yes(s.Transcripts);
      d["ui.subtitles.size"] = s.SubSize; d["ui.subtitles.names"] = Yes(s.SubNames); d["ui.subtitles.band"] = Yes(s.SubBand);
      d["audio.game"] = s.GameVolume.ToString(CultureInfo.InvariantCulture); d["audio.game.2005"] = s.GameVolume2005.ToString(CultureInfo.InvariantCulture); d["overlay.hotkey"] = s.Hotkey;
      d["launcher.stageplays.copy"] = s.KeepCopy; d["launcher.stageplays.dir"] = s.CopyDir; d["launcher.stageplays.home"] = s.CopyHome;
      d["display.view"] = s.View; d["display.size"] = s.WindowSize; d["display.vsync"] = s.VSync;
      return d;
    }

    static string Drama_(string v) {
      v = (v ?? "").Trim(); int c = v.IndexOf(':');
      if (v.ToLowerInvariant() == "cards") return "cards";
      return c > 0 && c < v.Length - 1 && Array.IndexOf(new[] { "claude", "deepseek", "local" }, v.Substring(0, c).ToLowerInvariant()) >= 0 ? v.Substring(0, c).ToLowerInvariant() + v.Substring(c) : "same";
    }

    static string NonEmpty(string v, string def) { return v == null || v.Trim().Length == 0 ? def : v.Trim(); }

    /// <summary>The keys the launcher owns. Everything else in the file is left alone.</summary>
    public Dictionary<string, string> ToKeys() {
      var d = new Dictionary<string, string>();
      bool ai = Mode != Modes.Classic;
      d["ai.mode"] = ModeKey(Mode);
      d["ai.enabled"] = ai ? "true" : "false";
      if (ai) {
        d["ai.provider"] = "ollama";
        d["ai.ollama.url"] = Url;
        d["ai.ollama.model"] = ModelOpen ? "" : Model;
      }
      if (Mode == Modes.Enhanced) {
        d["ai.understanding"] = "assist";
        d["ai.answers"] = "generated";
        d["ai.director"] = "on";
      }
      d["ai.brain"] = Brain;
      d["ai.claude.model"] = ClaudeModel; d["ai.brain.model"] = DeepSeekModel;
      d["ai.drama"] = Drama; d["ai.standin"] = StandIn;
      d["ai.speaker.grace"] = Of("grace").ToString(); d["ai.speaker.trip"] = Of("trip").ToString();
      // the older keys: read by older versions, and the game offers these voices when one of the chosen ones stops
      bool el = Of("grace").Model == "elevenlabs" || Of("trip").Model == "elevenlabs", win = Of("grace").Model == "windows" && Of("trip").Model == "windows";
      d["ai.voices"] = el ? "elevenlabs" : "local";
      d["ai.eleven.grace"] = ElevenGrace; d["ai.eleven.graceName"] = ElevenGraceName;
      d["ai.eleven.trip"] = ElevenTrip; d["ai.eleven.tripName"] = ElevenTripName;
      d["ai.story"] = Story == "idea" ? "fresh" : Story;
      d["ai.length"] = Length;
      d["ui.subtitles"] = Subtitles ? "true" : "false";
      d["ai.voice.engine"] = win ? "sapi" : VoiceEngine;
      // the game prefers ai.voice.* over the Windows voices, so they are empty while only those are chosen; launcher.voice.* remembers them
      d["ai.voice.grace"] = win ? "" : VoiceGrace; d["ai.voice.trip"] = win ? "" : VoiceTrip;
      d["launcher.voice.grace"] = VoiceGrace; d["launcher.voice.trip"] = VoiceTrip;
      d["ai.tts.grace"] = WinGrace;
      d["ai.tts.trip"] = WinTrip;
      d["ai.tts.volume"] = Volume.ToString(CultureInfo.InvariantCulture);
      d["ai.tts.rate"] = Rate.ToString(CultureInfo.InvariantCulture);
      d["display.mode"] = Picture;
      d["display.msaa"] = Edges.ToString(CultureInfo.InvariantCulture); d["display.monitor"] = Monitor.ToString(CultureInfo.InvariantCulture);
      d["launcher.hints"] = Hints ? "true" : "false";
      d["launcher.unloadAfter"] = UnloadAfter ? "true" : "false";
      return New(this, d);
    }
  }
}
