using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;

namespace FacadeLauncher {
  /// <summary>
  /// A drop-down for one of tonight's parts, with a sentence about the choice below it, and the way out when the choice cannot work.
  /// Used on the first page and in Settings; both show the same settings.
  /// </summary>
  public abstract class Picker : StackPanel {
    protected readonly AppModel m; protected readonly Action<string> go;
    protected readonly TextBlock note = Ui.Text("", 13.5, Pal.Muted);
    readonly Button fix;
    protected bool filling; string fixId = "";
    public bool Accounts;       // the page has its own rows for sign-in and keys
    public readonly ComboBox Box;

    protected Picker(AppModel model, Action<string> navigate, string name) {
      m = model; go = navigate;
      Box = Ui.Grouped(Ui.Combo(name));
      Box.Tag = 350.0;       // the list may be wider than its box (theme.xaml)
      Box.MaxDropDownHeight = 430;
      Box.SelectionChanged += delegate { if (!filling && Box.SelectedItem != null) Choose(((Option)Box.SelectedItem).Id); };
      var st = new Style(typeof(ComboBoxItem), Application.Current == null ? null : Application.Current.TryFindResource(typeof(ComboBoxItem)) as Style); st.Setters.Add(new Setter(IsEnabledProperty, new System.Windows.Data.Binding("Enabled")));
      var no = new Trigger { Property = IsEnabledProperty, Value = false }; no.Setters.Add(new Setter(Control.ForegroundProperty, Pal.B(Pal.Muted))); st.Triggers.Add(no);
      var lit = new MultiTrigger(); lit.Conditions.Add(new Condition(IsEnabledProperty, false)); lit.Conditions.Add(new Condition(ComboBoxItem.IsHighlightedProperty, true)); lit.Setters.Add(new Setter(Control.ForegroundProperty, Pal.B(0x14, 0x14, 0x14))); st.Triggers.Add(lit);       // dark on the light bar
      Box.ItemContainerStyle = st;       // an entry that only says why it cannot be chosen
      note.Margin = new Thickness(2, 5, 0, 0); note.MinHeight = 19;
      fix = Ui.Btn("", "Link", delegate { m.Fix(fixId); }); fix.HorizontalAlignment = HorizontalAlignment.Left; fix.Margin = new Thickness(-3, 0, 0, 0);
      Children.Add(Row()); Children.Add(note); Children.Add(fix);
    }

    protected virtual FrameworkElement Row() { return Box; }
    protected abstract List<Option> List(ref string selected);
    protected abstract void Choose(string id);
    protected abstract CheckItem Trouble(Report r);
    protected abstract string[] Repairs { get; }
    protected virtual string Below(Option o) { return !string.IsNullOrEmpty(o.Note) ? o.Note : o.Small ?? ""; }
    protected virtual string Busy { get { return null; } }
    protected virtual string Error { get { return null; } }

    public virtual void Update() {
      filling = true;
      string sel = ""; Report r = m.Report;
      List<Option> l = List(ref sel);
      Ui.Fill(Box, l, sel);
      filling = false;
      Box.IsEnabled = !Repairs.Any(delegate(string id) { return m.Fixing.ContainsKey(id) && id != "claude" && id != "ollama"; });

      var o = Box.SelectedItem as Option;
      Box.ToolTip = o != null && o.Id.StartsWith("local:") && o.Id.IndexOf('?') < 0 ? o.Title : null;       // names of the player's own models can be longer than the box
      string text = o == null ? "" : Below(o), busy = Busy, err = Error;
      foreach (string id in Repairs) {
        if (Accounts && (id == "claude" || id == "cloud" || id == "eleven")) continue;
        if (busy == null) m.Fixing.TryGetValue(id, out busy); if (err == null) m.FixErrors.TryGetValue(id, out err);
      }
      CheckItem bad = r == null || m.Outdated ? null : Trouble(r);
      if (bad != null && bad.Id == "fit") text = "Too much for the graphics card.";
      else if (bad != null && bad.Short != null) text = char.ToUpper(bad.Short[0]) + bad.Short.Substring(1) + ".";
      note.Text = busy ?? err ?? text;
      note.Foreground = Pal.B(busy != null ? Pal.Muted : err != null ? Pal.Rose : bad != null ? Pal.Amber : Pal.Muted);
      bool offer = busy == null && bad != null && bad.FixLabel != null && bad.FixLabel != "Pick another" && !(Accounts && (bad.Id == "claude" || bad.Id == "cloud" || bad.Id == "eleven"));
      fix.Visibility = offer ? Visibility.Visible : Visibility.Collapsed;
      if (offer) { fixId = bad.Id; fix.Content = bad.FixLabel; fix.ToolTip = bad.FixNote; AutomationProperties.SetName(fix, bad.FixLabel); }
    }

    /// <summary>The fit is everybody's business who sits on the graphics card.</summary>
    protected CheckItem Crowded(Report r, bool here) { return here ? r.Trouble("fit") : null; }
  }

  /// <summary>
  /// "Who writes": everybody who can. Entries are "brain:model" (claude:claude-opus-5-6, deepseek:deepseek-flash, local:gemma4:12b).
  /// </summary>
  public class WriterPicker : Picker {
    protected const string Online1 = "Claude: online, uses your Claude plan", Online2 = "DeepSeek: online, about a cent per evening", Here = "On this PC: free and private, but weaker";
    const string Download = "local:?download", Install = "local:?install", Big = "local:?big", Nobody = "local:?none";
    public static readonly string[,] Known = {
      { "claude:claude-opus-5-6", "Claude Opus 5.6", "The smartest." }, { "claude:claude-sonnet-5-6", "Claude Sonnet 5.6", "Uses less of your plan." }, { "claude:claude-haiku-5-5", "Claude Haiku 5.5", "The quickest, but simpler." },
      { "deepseek:deepseek-flash", "DeepSeek Flash", "Quick and good." }, { "deepseek:deepseek-v4-pro", "DeepSeek V4 Pro", "Slower than Flash." } };

    public WriterPicker(AppModel model, Action<string> navigate) : base(model, navigate, "Who writes") { }

    /// <summary>The online models; a chosen one that this launcher does not know stays in the list.</summary>
    protected static void Online(List<Option> l, string sel, Report r) {
      foreach (string brain in new[] { "claude:", "deepseek:" }) {
        string g = brain == "claude:" ? Online1 : Online2;
        for (int i = 0; i < Known.GetLength(0); i++) if (Known[i, 0].StartsWith(brain)) l.Add(new Option(Known[i, 0], Known[i, 1], Known[i, 2]) { Group = g });
        if (sel.StartsWith(brain) && !l.Any(delegate(Option o) { return o.Id == sel; })) l.Add(new Option(sel, sel.Substring(brain.Length), "From the settings file.") { Group = g });
      }
      if (r != null && !r.DeepSeekKey) foreach (Option o in l) if (o.Id.StartsWith("deepseek:")) o.Note += " Asks for your key.";
    }

    protected static List<Option> Local(LauncherSettings s, Report r, Paths paths, Func<string, string> says, Func<string, Action<LauncherSettings>> set) {
      return r.Models.Select(delegate(ModelInfo x) {
        string id = "local:" + x.Name;
        return new Option(id, ModelInfo.Nice(x.Name, x.Params) + "   " + x.GB.ToString("0.0", CultureInfo.InvariantCulture) + " GB", (says(x.Name) + " " + Checker.FitNote(x, s, r, paths, set(id))).Trim()) { Group = Here, Small = x.Name };
      }).OrderBy(delegate(Option o) { return o.Note.EndsWith("graphics card.") ? 2 : o.Note.Contains("Does not fit") ? 1 : 0; }).ThenBy(delegate(Option o) { return Verdicts.Rank(paths, o.Small); }).ThenBy(delegate(Option o) { return o.Title; }, StringComparer.OrdinalIgnoreCase).ToList();
    }

    /// <summary>What can be chosen. selected may move to a stand-in entry when the chosen local model is not there.</summary>
    public static List<Option> Choices(LauncherSettings s, Report r, Paths paths, ref string selected) {
      string sel = selected = s.WriterId;
      var l = new List<Option>();
      if (s.Mode != Modes.Enhanced) Online(l, sel, r);
      if (r != null) {
        List<Option> here = Local(s, r, paths, delegate(string n) { return Verdicts.For(paths, n); }, delegate(string id) { return delegate(LauncherSettings n) { n.Write(id); }; });
        foreach (Option o in here) if (sel.StartsWith("local:") && ModelInfo.Same(o.Id.Substring(6), sel.Substring(6))) sel = o.Id;
        l.AddRange(here);
        string std = ModelInfo.Short(LauncherSettings.DefaultModel), big = Checker.TooBig(LauncherSettings.DefaultModel, r); bool unresolved = sel.StartsWith("local:") && !l.Any(delegate(Option o) { return o.Id == sel; });
        if (s.ModelOpen && r.Suggested.Length > 0) foreach (Option o in here) if (ModelInfo.Same(o.Small, r.Suggested)) o.Note = "Suggested from your own models. " + o.Note;
        if (unresolved && s.ModelOpen && r.OllamaInstalled) { l.Insert(l.Count - here.Count, new Option(Nobody, "Choose who writes", OwnModels.NoneText(r)) { Group = Here, Enabled = false }); sel = Nobody; }
        // an offer, never a condition: whoever has models of their own needs no other
        if (OwnModels.CanGet(r)) l.Add(new Option(Download, OwnModels.GetLabel, "Tested the most with this mod. Asks before it downloads anything.") { Group = Here });
        else if (here.Count == 0 && r.OllamaInstalled && big.Length > 0) l.Add(new Option(Big, "Not enough graphics memory", std + " is the model for this. " + big) { Group = Here, Enabled = false });
        else if (!r.OllamaInstalled && here.Count == 0) { l.Add(new Option(Install, "Ollama is not installed", "It runs models on this PC. The checklist shows how to get it.") { Group = Here }); if (sel.StartsWith("local:")) sel = Install; }
      }
      if (!l.Any(delegate(Option o) { return o.Id == sel; })) l.Add(new Option(sel, ModelInfo.Short(sel.Substring(6)), r == null ? null : "Not installed in Ollama.") { Group = Here, Small = sel.Substring(6) });
      selected = sel;
      return l;
    }

    protected override List<Option> List(ref string selected) { return Choices(m.Set, m.Report, m.Paths, ref selected); }
    protected override string[] Repairs { get { return new[] { "claude", "cloud", "model", "ollama" }; } }
    protected override CheckItem Trouble(Report r) {
      CheckItem i = r.Trouble("writer");
      var o = Box.SelectedItem as Option;
      if (i != null && o != null && (o.Id == Install || o.Id == Nobody)) return null;      // the entry itself says it
      return i ?? Crowded(r, m.Set.WriterId.StartsWith("local:"));
    }

    protected override void Choose(string id) {
      LauncherSettings s = m.Set;
      if (id == Big || id == Nobody) { m.Raise(); return; }
      if (id == Download) { m.OnUi(delegate { m.GetModel(null); }); m.Raise(); return; }       // asks first; the choice stays until the model is there
      if (id == Install) { s.Write("local:" + s.Model); m.Save(); m.Refresh(); go("status"); return; }
      string was = s.WriterId; s.Write(id);
      if (id.StartsWith("deepseek:") && !m.Demo && !Cloud.HasKey()) {     // no key, no change
        m.Fix("cloud", delegate { if (!Cloud.HasKey() && s == m.Set) s.Write(was); m.Save(); });
        return;
      }
      m.Save(); m.Raise(); m.Refresh();
    }
  }

  /// <summary>"Who runs the drama": decides what happens next and how the evening can end.</summary>
  public sealed class DramaPicker : WriterPicker {
    const string None = "Without a model of its own", Old = "?2005";

    public DramaPicker(AppModel model, Action<string> navigate) : base(model, navigate) { AutomationProperties.SetName(Box, "Who runs the drama"); }

    public static List<Option> Drama(LauncherSettings s, Report r, Paths paths, ref string selected) {
      if (s.Mode == Modes.Enhanced) { selected = Old; return new List<Option> { new Option(Old, "The game of 2005", "Enhanced keeps the original drama manager.") }; }
      string sel = selected = s.Drama; bool small = s.WriterId.StartsWith("local:");
      var l = new List<Option> {
        new Option("same", "Same as the writer", small ? "The story card leads, and the model helps." : "One model does both.") { Group = None },
        new Option("cards", "Story card, no AI", "Follows tonight's story step by step.") { Group = None } };
      Online(l, sel, r);
      if (r != null) {
        List<Option> here = Local(s, r, paths, delegate(string n) { string v = Verdicts.Drama(paths, n); return v.Length > 0 ? v : Verdicts.Untested; }, delegate(string id) { return delegate(LauncherSettings n) { n.Drama = id; }; });
        foreach (Option o in here) if (sel.StartsWith("local:") && ModelInfo.Same(o.Id.Substring(6), sel.Substring(6))) sel = o.Id;
        l.AddRange(here);
      }
      if (!l.Any(delegate(Option o) { return o.Id == sel; })) l.Add(new Option(sel, ModelInfo.Short(sel.Substring(6)), r == null ? null : "Not installed in Ollama.") { Group = Here, Small = sel.Substring(6) });
      selected = sel;
      return l;
    }

    protected override List<Option> List(ref string selected) { return Drama(m.Set, m.Report, m.Paths, ref selected); }
    protected override string[] Repairs { get { return new[] { "claude", "cloud" }; } }
    protected override CheckItem Trouble(Report r) { return m.Set.DramaId.Length == 0 ? null : r.Trouble("drama") ?? Crowded(r, m.Set.DramaId.StartsWith("local:")); }
    public override void Update() { base.Update(); if (m.Set.Mode == Modes.Enhanced) Box.IsEnabled = false; }

    protected override void Choose(string id) {
      LauncherSettings s = m.Set; if (id == Old) return;
      string was = s.Drama; s.Drama = id;
      if (id.StartsWith("deepseek:") && !m.Demo && !Cloud.HasKey()) {
        m.Fix("cloud", delegate { if (!Cloud.HasKey() && s == m.Set) s.Drama = was; m.Save(); });
        return;
      }
      m.Save(); m.Raise(); m.Refresh();
    }
  }

  /// <summary>"Grace's voice", "Trip's voice": the voice model and the voice in one list, and a button to hear it.</summary>
  public sealed class VoicePicker : Picker {
    readonly string who; Button listen;
    const string Install = "?install", GetIt = "?get:", CannotRun = "?no:";

    public VoicePicker(AppModel model, Action<string> navigate, string person) : base(model, navigate, Speaker.Person(person) + "'s voice") {
      who = person;
      // the list opens at the chosen voice, which would hide what the installer has to offer further up
      Box.DropDownOpened += delegate {
        if (Box.Items.Cast<Option>().Any(delegate(Option o) { return o.Id.StartsWith(GetIt); })) Dispatcher.BeginInvoke(System.Windows.Threading.DispatcherPriority.ContextIdle, new Action(delegate {
          var pop = Box.Template.FindName("PART_Popup", Box) as System.Windows.Controls.Primitives.Popup; ScrollViewer v = pop == null ? null : Scroller(pop.Child); if (v != null) v.ScrollToTop();
        }));
      };
    }

    protected override FrameworkElement Row() {
      listen = Ui.Btn("Listen", null, delegate { m.Samples.Toggle(who); }); listen.MinWidth = 78; listen.Margin = new Thickness(8, 0, 0, 0);
      var g = new Grid(); g.ColumnDefinitions.Add(new ColumnDefinition()); g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      Grid.SetColumn(listen, 1); g.Children.Add(Box); g.Children.Add(listen);
      return g;
    }
    public Button ListenButton { get { return listen; } }

    static ScrollViewer Scroller(DependencyObject o) {
      if (o == null || o is ScrollViewer) return o as ScrollViewer;
      for (int i = 0; i < System.Windows.Media.VisualTreeHelper.GetChildrenCount(o); i++) { ScrollViewer v = Scroller(System.Windows.Media.VisualTreeHelper.GetChild(o, i)); if (v != null) return v; }
      return null;
    }

    static string Group(string model, Report r) {
      return model == "breeze" ? "Acting voices: on this PC, free" : model == "elevenlabs" ? "ElevenLabs: online, uses your credits" + (r != null && !r.ElevenKey ? ", asks for your key" : "") : model == "qwen3" ? "Qwen3: on this PC, a smaller model"
        : model == "qwen3-cpu" ? "Qwen3 on the processor: slower to answer" : model == "kokoro" ? "Kokoro: light, but without emotions" : model == "windows" ? "Windows: the old computer voices" : "No voice";
    }
    static string Cap(string s) { return s.Length == 0 ? s : char.ToUpperInvariant(s[0]) + s.Substring(1); }

    public static List<Option> Choices(string who, LauncherSettings s, Report r, Paths p, VoiceEngine v, ref string selected) {
      Speaker x = s.Of(who); selected = x.ToString(); string sel = selected;
      var l = new List<Option>();
      foreach (string model in Speaker.Models) {
        string g = Group(model, r), pre = model + ":"; int before = l.Count;
        if (Speaker.IsNeural(model)) {
          if (v.Has(model)) foreach (VoiceChoice c in v.Voices) if (c.For == who) l.Add(new Option(pre + c.Id, c.Name, model == "kokoro" ? "Plainer than the acting voice of this name, and without emotions." : Cap(c.About) + ".") { Group = g });
          if (Kit.Here(p)) Offer(l, model, r, p, v, g);
          else if (model == "breeze" && !v.Installed && r != null) l.Add(new Option(Install, "Install the realistic voices", "They act every line. Several gigabytes.") { Group = g });
        } else if (model == "elevenlabs") {
          ElevenInfo e = r == null ? null : r.Eleven; bool own = e != null && e.CanList && e.Voices.Count > 0;
          foreach (ElevenVoice c in (own ? e.Voices.OrderBy(delegate(ElevenVoice y) { return y.Name; }, StringComparer.CurrentCultureIgnoreCase).ToList() : Eleven.Standard(p)))
            if (c.For.Length == 0 || c.For == who) l.Add(new Option(pre + c.Id, c.Name, c.About.Length > 0 ? Cap(c.About) + "." : null) { Group = g });
        } else if (model == "windows") foreach (string n in WindowsVoices.Names()) l.Add(new Option(pre + n, WindowsVoices.Short(n), null) { Group = g });
        else l.Add(new Option("none:", "Subtitles only", Speaker.Person(who) + " stays silent.") { Group = g });
        if (x.Model == model && !l.Any(delegate(Option o) { return o.Id == sel; }))
          l.Insert(before, new Option(sel, Cap(Names.Voice(p, s, who).Replace("an ElevenLabs voice", "Your own choice")), model == "elevenlabs" ? "Chosen by its voice id." : r == null ? null : "Not installed.") { Group = g });
      }
      return l;
    }

    /// <summary>What the installer can add. The acting voices are always named, if only to say why this PC cannot run them; the others where nothing better is here.</summary>
    static void Offer(List<Option> l, string model, Report r, Paths p, VoiceEngine v, string group) {
      if (r == null || v.Has(model) || v.Has("breeze") || model == "qwen3-cpu") return;
      string part = Kit.PartOf(model), no = Kit.Why(p, part, r), size = " " + Kit.Cost(part);
      if (model == "breeze") l.Add(no.Length > 0 ? new Option(CannotRun + part, no == Kit.NotInVersion ? "Not in this version" : "They cannot run here", no) { Group = group, Enabled = false } : new Option(GetIt + part, "Get the acting voices", "Marlowe and Teddy act every line." + size) { Group = group });
      else if (model == "qwen3" && no.Length == 0 && Kit.Fast(r.Gpu, r.NoCard)) l.Add(new Option(GetIt + part, "Get the Qwen3 voices", "The same people, plainer, and easier on the graphics card." + size) { Group = group });
      else if (model == "kokoro" && !v.Installed) l.Add(new Option(GetIt + part, "Get the Kokoro voices", "Clear, but without emotions. They run on every PC." + size) { Group = group });
    }

    protected override List<Option> List(ref string selected) { return Choices(who, m.Set, m.Report, m.Paths, m.Voice, ref selected); }
    protected override string[] Repairs { get { return m.Set.Of(who).Model == "elevenlabs" ? new[] { "get", "eleven" } : new[] { "get", "voice" }; } }
    protected override CheckItem Trouble(Report r) { Speaker x = m.Set.Of(who); return r.Trouble(who) ?? Crowded(r, VoiceEngine.NeedMB(x.Model, m.Paths) > 0); }
    protected override string Busy { get { return m.Samples.Waiting(who); } }
    protected override string Error { get { return m.Samples.Error(who); } }
    protected override string Below(Option o) {
      string k = m.Set.Of(who).Model, n = o.Note ?? "";
      string how = k == "breeze" ? "Acting voice" : k == "elevenlabs" ? "ElevenLabs" : k == "qwen3" ? "Qwen3" : k == "qwen3-cpu" ? "Qwen3, processor" : k == "kokoro" ? "Kokoro" : k == "windows" ? "Old computer voice" : "";
      return how.Length == 0 ? n : n.Length == 0 ? how + "." : how + ": " + char.ToLowerInvariant(n[0]) + n.Substring(1);
    }

    public override void Update() {
      base.Update();
      Speaker x = m.Set.Of(who); Report r = m.Report; bool mine = m.Samples.Now == who;
      listen.Content = mine ? "Stop" : "Listen";
      AutomationProperties.SetName(listen, mine ? "Stop the sample" : "Listen to " + Speaker.Person(who) + "'s voice");
      listen.ToolTip = x.Model == "elevenlabs" ? "Uses about 50 of your credits, once per voice." : null;
      listen.IsEnabled = mine || m.Samples.Now == null && (x.Model == "windows" || x.Model == "elevenlabs" && r != null && r.ElevenKey || x.Neural && !m.GameUp && m.Voice.Can(x.Model, x.Voice));
    }

    protected override void Choose(string id) {
      LauncherSettings s = m.Set;
      if (id == Install) { m.Fix("voice"); m.Raise(); return; }
      if (id.StartsWith(GetIt)) { m.GetVoices(id.Substring(GetIt.Length)); m.Raise(); return; }      // the choice itself stays as it is
      if (id.StartsWith(CannotRun)) { m.Raise(); return; }
      Speaker was = s.Of(who); string name = who == "grace" ? s.ElevenGraceName : s.ElevenTripName;
      s.Speak(who, Speaker.Parse(id), ((Option)Box.SelectedItem).Title);
      m.Samples.Forget(who);
      if (id.StartsWith("elevenlabs:") && !m.Demo && !Eleven.HasKey()) {
        m.Fix("eleven", delegate { if (!Eleven.HasKey() && s == m.Set) s.Speak(who, was, name); m.Save(); });
        return;
      }
      m.Save(); m.Raise(); m.Refresh();
    }
  }

  /// <summary>The "Listen" buttons: one sample at a time, the same state on every page.</summary>
  public sealed class Samples {
    readonly AppModel m; CancellationTokenSource cts; bool sounds;
    readonly Dictionary<string, string> errors = new Dictionary<string, string>();
    public string Now;          // whose voice is being heard
    public Samples(AppModel model) { m = model; }

    public string Error(string who) { string e; return errors.TryGetValue(who, out e) ? e : null; }
    public void Forget(string who) { errors.Remove(who); if (Now == who && cts != null) cts.Cancel(); }
    public string Waiting(string who) { return Now == who && !sounds ? "One moment, the voice is warming up." : null; }

    public void Toggle(string who) {
      if (Now != null) { cts.Cancel(); return; }
      if (m.Demo) return;
      Speaker x = m.Set.Of(who); int vol = m.Set.Volume, pace = m.Set.Rate; VoiceEngine v = m.Voice; Paths p = m.Paths;
      Now = who; sounds = !x.Neural; errors.Remove(who); cts = new CancellationTokenSource(); CancellationToken ct = cts.Token;
      Action begins = delegate { m.OnUi(delegate { sounds = true; m.Raise(); }); };
      m.Raise();
      Task.Run(delegate {
        string err;
        try { err = x.Model == "elevenlabs" ? Eleven.Listen(p, who, x.Voice, vol, ct) : x.Model == "windows" ? WindowsVoices.Listen(who, x.Voice, vol, pace, ct) : v.Listen(who, x.Voice, x.Model, vol, pace, ct, begins); }
        catch (OperationCanceledException) { err = null; } catch (Exception e) { err = e.Message; }
        m.OnUi(delegate { Now = null; if (err != null && !ct.IsCancellationRequested) errors[who] = err; m.Raise(); if (x.Model == "elevenlabs") m.Refresh(); });
      });
    }
  }
}
