using System;
using System.Collections.Generic;
using System.Linq;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace FacadeLauncher {
  /// <summary>A row of buttons of which one is chosen.</summary>
  public sealed class Segs : WrapPanel {
    readonly Dictionary<string, RadioButton> all = new Dictionary<string, RadioButton>(); bool filling;
    /// <summary>options: id, label, id, label, ...</summary>
    public Segs(string name, Action<string> pick, params string[] options) {
      string group = Guid.NewGuid().ToString("n");
      for (int i = 0; i + 1 < options.Length; i += 2) {
        string id = options[i];
        RadioButton r = Ui.Radio(options[i + 1], "Seg", group, name + ": " + options[i + 1], delegate { if (!filling) pick(id); });
        all[id] = r; Children.Add(r);
      }
    }
    public string Value { set { filling = true; foreach (var kv in all) kv.Value.IsChecked = kv.Key == value; filling = false; } }
    public void Press(string id) { all[id].IsChecked = true; }
  }

  /// <summary>
  /// One setting: its name, one sentence about what it changes, and its control. When it changes nothing tonight it is switched off and
  /// the sentence says why ("" = the page says it for all of them).
  /// </summary>
  public sealed class SettingRow : Grid {
    readonly TextBlock name, note; readonly FrameworkElement control; readonly Func<string> about, off; readonly Action show;
    public const double Right = 334;

    public SettingRow(string title, Func<string> says, FrameworkElement c, Func<string> offBecause, Action fill) {
      about = says; control = c; off = offBecause; show = fill;
      name = Ui.Text(title, 14, Pal.Text); name.FontWeight = FontWeights.SemiBold; note = Ui.Text("", 13, Pal.Muted);
      StackPanel t = Ui.Stack(name, note); t.VerticalAlignment = VerticalAlignment.Center;
      ColumnDefinitions.Add(new ColumnDefinition()); ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(Right) });
      RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto }); RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
      control.VerticalAlignment = VerticalAlignment.Center; Grid.SetColumn(control, 1);
      Children.Add(t); Children.Add(control);
      t.Margin = new Thickness(0, 0, 20, 0); Margin = new Thickness(16, 9, 16, 10);
      SizeChanged += delegate {       // the smallest window: the control moves below the text
        bool narrow = ActualWidth < Right + 190; if (narrow == (Grid.GetRow(control) == 1)) return;
        Grid.SetRow(control, narrow ? 1 : 0); Grid.SetColumn(control, narrow ? 0 : 1); Grid.SetColumnSpan(control, narrow ? 2 : 1); Grid.SetColumnSpan(t, narrow ? 2 : 1);
        ColumnDefinitions[1].Width = new GridLength(narrow ? 0 : Right); control.Margin = new Thickness(0, narrow ? 7 : 0, 0, 0);
      };
    }

    public void Update() {
      show();
      string why = off == null ? null : off();
      note.Text = string.IsNullOrEmpty(why) ? about() : why; note.Visibility = note.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
      control.IsEnabled = why == null; name.Foreground = Pal.B(why == null ? Pal.Text : Pal.Muted);
    }
  }

  /// <summary>
  /// Settings: the categories on the left, the chosen one on the right. Each setting is one SettingRow; "Back to default" belongs to the
  /// category, "Reset everything" is under Advanced.
  /// </summary>
  public sealed class SettingsPage : Grid {
    sealed class Category {
      public string Id, Title; public Func<string> About; public RadioButton Nav; public FrameworkElement Body;
      public Action<LauncherSettings, LauncherSettings> Default;      // (settings, defaults): puts this category back
    }

    readonly AppModel m; readonly Action<string> go;
    readonly List<Category> all = new List<Category>(); Category now;
    readonly List<SettingRow> rows = new List<SettingRow>();
    readonly WriterPicker writer; readonly DramaPicker drama; readonly VoicePicker grace, trip; readonly StoryPicker story;
    readonly TextBlock title = Ui.Head("", 21), about = Ui.Text("", 14, Pal.Muted), saved = Ui.Text("", 13, Pal.Muted);
    readonly TextBlock castNote = Ui.Text("", 13.5, Pal.Muted), idNote = Ui.Text("", 13.5, Pal.Muted);
    readonly TextBox ig = new TextBox(), it = new TextBox(); readonly Grid dramaRow, idGrace, idTrip;
    readonly Account claude, deepseek, eleven;
    readonly Button back, reset, resetYes, resetNo; readonly StackPanel resetAsk;
    readonly Border room = new Border(); readonly ComboBox screen = Ui.Combo("Screen"), size = Ui.Combo("Window size"), key = Ui.Combo("Key of the mod menu");
    public readonly ScriptPage Scripts;
    bool filling; string idError = "";

    /// <summary>A row for a sign-in or a key: how it stands, and the button that changes it.</summary>
    sealed class Account {
      public readonly Grid Row; readonly TextBlock text = Ui.Text("", 14, Pal.Text); readonly Button button; readonly AppModel m; readonly string id;
      public Account(AppModel model, string name, string fixId) {
        m = model; id = fixId; text.VerticalAlignment = VerticalAlignment.Center;
        button = Ui.Btn("", null, delegate { m.Fix(id); }); button.MinWidth = 104;
        Row = Ui.Field(name, text, button);
      }
      public void Show(string state, Color color, string label) {
        string busy, err; m.Fixing.TryGetValue(id, out busy); m.FixErrors.TryGetValue(id, out err);
        text.Text = busy ?? err ?? state; text.Foreground = Pal.B(busy != null ? Pal.Muted : err != null ? Pal.Rose : color);
        button.Content = label ?? ""; button.Visibility = label == null ? Visibility.Collapsed : Visibility.Visible;
        button.IsEnabled = busy == null && !m.GameUp; AutomationProperties.SetName(button, label + ": " + id);
      }
    }

    LauncherSettings S { get { return m.Set; } }

    public SettingsPage(AppModel model, Action<string> navigate) {
      m = model; go = navigate; Margin = new Thickness(28, 6, 28, 0);
      writer = new WriterPicker(m, navigate) { Accounts = true }; drama = new DramaPicker(m, navigate) { Accounts = true };
      grace = new VoicePicker(m, navigate, "grace") { Accounts = true }; trip = new VoicePicker(m, navigate, "trip") { Accounts = true };
      story = new StoryPicker(m, 5); Scripts = new ScriptPage(m);
      claude = new Account(m, "Claude", "claude"); deepseek = new Account(m, "DeepSeek", "cloud"); eleven = new Account(m, "ElevenLabs", "eleven");

      // ---- who does what
      ig.TextChanged += delegate { TypeId("grace", ig); }; it.TextChanged += delegate { TypeId("trip", it); };
      AutomationProperties.SetName(ig, "Voice id for Grace"); AutomationProperties.SetName(it, "Voice id for Trip");
      idGrace = Ui.Field("Grace's id", ig, null); idTrip = Ui.Field("Trip's id", it, null);
      Add("who", "Who does what", "Who writes, who runs the drama, and who speaks. The same choices as on Tonight.", delegate(LauncherSettings s, LauncherSettings d) {
          s.Write(d.WriterId); s.Drama = d.Drama; foreach (string w in Speaker.Both) { s.Speak(w, d.Of(w), null); m.Samples.Forget(w); } s.Volume = d.Volume; s.Rate = d.Rate; },
        Pad(Ui.Field("Who writes", writer, null, true), dramaRow = Ui.Field("Drama", drama, null, true), Ui.M(castNote, 118, 0, 0, 2)),
        Pad(Ui.Field("Grace", grace, null, true), Ui.Field("Trip", trip, null, true), idGrace, idTrip, Ui.M(idNote, 118, -4, 0, 4)),
        Rows(VoiceVolume(),
          Slide("Pace", delegate { return "How fast they talk. Only for voices of this PC."; }, -10, 10, 1, delegate { return S.Rate; }, delegate(int v) { S.Rate = v; },
            delegate(int v) { return v == 0 ? "Normal" : v > 0 ? "+" + v : "−" + -v; }, delegate { return Mute() ?? (S.Speakers().TrueForAll(delegate(Speaker x) { return x.Model == "elevenlabs" || x.Model == "none"; }) ? "ElevenLabs finds its own pace." : null); })));

      // ---- characters and prompts
      Add("characters", "Characters and prompts", "What the AI is told about Grace, Trip and the evening. The default is always there to come back to.", null, Scripts);

      // ---- the evening
      Add("evening", "The evening", "How tonight begins, how it feels and how it can end.", delegate(LauncherSettings s, LauncherSettings d) {
          s.Story = d.Story; s.Length = d.Length; s.Mood = d.Mood; s.Content = d.Content; s.Patience = d.Patience; s.Quiet = d.Quiet; s.Door = d.Door; s.Period = d.Period; s.NewEndings = d.NewEndings; },
        Rows(Row("Tonight's story", delegate { return "What lies under the evening, and what they hide from you."; }, story, Ours, story.Update),
          Seg("How long", delegate { return S.Length == "short" ? "About 5 minutes, then it heads for its end." : S.Length == "long" ? "About 18 minutes, then it heads for its end." : S.Length == "endless" ? "No end of its own. It goes on until you leave." : "About 9 minutes, then it heads for its end."; },
            delegate { return S.Length; }, delegate(string v) { S.Length = v; }, Ours, "short", "Short", "normal", "Normal", "long", "Long", "endless", "Endless"),
          Seg("Mood", delegate { return S.Mood.Length == 0 ? "Whatever you bring into the room." : "Which way it leans. You can still turn it around."; }, delegate { return S.Mood; }, delegate(string v) { S.Mood = v; }, Ours, "", "As it comes", "funny", "Funnier", "dark", "Darker", "warm", "Warmer")),
        Rows(Seg("Language", delegate { return S.Content == "tv" ? "Nothing stronger than damn or hell." : "They swear when they mean it."; }, delegate { return S.Content; }, delegate(string v) { S.Content = v; }, Ours, "mature", "For adults", "tv", "As on television"),
          Seg("Patience", delegate { return "How soon they throw you out when you go too far."; }, delegate { return S.Patience; }, delegate(string v) { S.Patience = v; }, Ours, "patient", "Patient", "normal", "Normal", "strict", "Strict"),
          Seg("When you say nothing", delegate { return "How soon they go on talking by themselves."; }, delegate { return S.Quiet; }, delegate(string v) { S.Quiet = v; }, Ours, "slow", "Later", "normal", "Normal", "lively", "Sooner"),
          Seg("The front door", delegate { return S.Door == "0" ? "It stays closed until you knock." : "Knock, or Trip opens it after " + S.Door + " seconds."; }, delegate { return S.Door; }, delegate(string v) { S.Door = v; }, Ours, "10", "10 s", "20", "20 s", "45", "45 s", "0", "Only when I knock"),
          Switch("It stays 2005", delegate { return "Words for things that came later are taken out of their lines."; }, delegate { return S.Period; }, delegate(bool v) { S.Period = v; }, Ours),
          Switch("New endings first", delegate { return "Avoid how the last evenings ended."; }, delegate { return S.NewEndings; }, delegate(bool v) { S.NewEndings = v; }, Ours)));

      // ---- subtitles and sound
      Func<string> subs = delegate { return S.Subtitles ? null : "Subtitles are switched off."; };
      Add("sound", "Subtitles and sound", "What you read and what you hear.", delegate(LauncherSettings s, LauncherSettings d) {
          s.Subtitles = d.Subtitles; s.SubSize = d.SubSize; s.SubNames = d.SubNames; s.SubBand = d.SubBand; s.Volume = d.Volume; s.GameVolume = d.GameVolume; s.GameVolume2005 = d.GameVolume2005; },
        Rows(Switch("Subtitles", delegate { return "Everything Grace and Trip say, above the typing line."; }, delegate { return S.Subtitles; }, delegate(bool v) { S.Subtitles = v; m.Refresh(); }, null),
          Seg("Size", delegate { return "How large the letters are."; }, delegate { return S.SubSize; }, delegate(string v) { S.SubSize = v; }, subs, "small", "Small", "normal", "Normal", "large", "Large", "huge", "Huge"),
          Switch("Names", delegate { return "Shows who is speaking before each line."; }, delegate { return S.SubNames; }, delegate(bool v) { S.SubNames = v; }, subs),
          Switch("Dark band", delegate { return "A band behind the words, so they are easy to read."; }, delegate { return S.SubBand; }, delegate(bool v) { S.SubBand = v; }, subs)),
        Rows(VoiceVolume(),
          Slide("Music and sounds", delegate { return S.Mode == Modes.Remaster ? "Everything in the game that is not a voice." : "The whole sound of the game, also the voices recorded in 2005."; }, 0, 100, 5,
            delegate { return S.Mode == Modes.Remaster ? S.GameVolume : S.GameVolume2005; }, delegate(int v) { if (S.Mode == Modes.Remaster) S.GameVolume = v; else S.GameVolume2005 = v; }, Percent, null)),
        Kit.Here(m.Paths) ? Rows(VoiceModel("breeze", "Acting voices", "Marlowe and Teddy act every line."), Kit.Built(m.Paths, "qwen") || HasVoices("qwen") ? VoiceModel("qwen", "Qwen3 voices", "The same people, plainer, on a smaller model.") : null, VoiceModel("kokoro", "Kokoro voices", "Clear, but without emotions. They run on every PC."), MoreVoices()) : null);

      // ---- picture
      Func<string> old = delegate { return S.Picture == "original" ? "Not for the original picture." : null; };
      screen.SelectionChanged += delegate { Pick(screen, delegate(string id) { S.Monitor = int.Parse(id); }); };
      size.SelectionChanged += delegate { Pick(size, delegate(string id) { S.WindowSize = id; }); };
      SettingRow screenRow = Row("Screen", delegate { return "Where the game opens."; }, screen, old, delegate { Ui.Fill(screen, m.Demo ? new List<Option> { new Option("0", "Main screen   1920 × 1080", null), new Option("2", "Screen 2   1920 × 1080", null) } : Screens(S.Monitor), S.Monitor.ToString()); });
      Add("picture", "Picture", "The game window. Changes count from the next start of the game.", delegate(LauncherSettings s, LauncherSettings d) {
          s.Picture = d.Picture; s.Monitor = d.Monitor; s.WindowSize = d.WindowSize; s.View = d.View; s.Edges = d.Edges; s.VSync = d.VSync; },
        Rows(Seg("Size", delegate { return m.Report != null && !m.Report.LargePicture ? "The large picture is not installed, so the game has its old small window. See Status." : S.Picture == "original" ? "The untouched small picture of 2005." : "F11 switches between both during the game."; },
            delegate { return S.Picture; }, delegate(string v) { S.Picture = v; m.Refresh(); }, null, "borderless", "Full screen", "window", "Window", "original", "Original"),
          screenRow,
          Row("Window size", delegate { return S.Picture == "window" ? "How large the window opens." : "For the window that F11 gives you."; }, size, old, delegate { Ui.Fill(size, Sizes(S.WindowSize, m.Demo), S.WindowSize); }),
          Seg("View", delegate { return S.View == "wide" ? "Fills the window, so you see more of the room." : "The 4:3 view of 2005, with black bars."; }, delegate { return S.View; }, delegate(string v) { S.View = v; }, old, "wide", "Wide", "original", "As in 2005")),
        Rows(Seg("Smooth edges", delegate { return "How finely lines are drawn. Less is easier on the graphics card."; }, delegate { return S.Edges >= 8 ? "8" : S.Edges >= 4 ? "4" : S.Edges >= 2 ? "2" : "0"; }, delegate(string v) { S.Edges = int.Parse(v); }, old, "0", "Off", "2", "2×", "4", "4×", "8", "8×"),
          Seg("Wait for the screen", delegate { return "On prevents torn pictures, but can cost a little smoothness."; }, delegate { return S.VSync; }, delegate(string v) { S.VSync = v; }, old, "auto", "Automatic", "true", "On", "false", "Off")));

      // ---- accounts
      Add("accounts", "Accounts", "Only needed for what you chose under “Who does what”.", null, Pad(claude.Row, deepseek.Row, eleven.Row),
        Ui.M(Ui.Text("Claude and DeepSeek get what you type in the game. ElevenLabs gets the lines of Grace and Trip. Your keys are stored on this PC, encrypted for your Windows account.", 13.5, Pal.Muted), 2, 10, 0, 0));

      // ---- advanced
      key.SelectionChanged += delegate { Pick(key, delegate(string id) { S.Hotkey = id; }); };
      Func<string, bool> uses = delegate(string brain) { return S.WriterId.StartsWith(brain) || S.DramaId.StartsWith(brain); };
      var folders = new WrapPanel();
      foreach (var x in new[] { Tuple.Create("Stageplays", m.Paths.Stageplays), Tuple.Create("My scripts", m.Book.Folder), Tuple.Create("Logs", m.Paths.Logs) }) { string dir = x.Item2; folders.Children.Add(Ui.M(Ui.Btn(x.Item1, null, delegate { m.OpenFolder(dir); }), 0, 3, 8, 3)); }
      reset = Ui.Btn("Reset everything", null, delegate { Ask(true); }); reset.HorizontalAlignment = HorizontalAlignment.Left;
      resetYes = Ui.Btn("Reset", null, delegate { Ask(false); m.ResetDefaults(); reset.Focus(); });
      resetNo = Ui.Btn("Keep my settings", "Main", delegate { Ask(false); reset.Focus(); });
      resetAsk = Ui.Stack(Ui.M(Ui.Text("Really put everything back?", 14, Pal.Text), 0, 0, 0, 6), Ui.Row(resetNo, Ui.M(resetYes, 10, 0, 0, 0)));
      Add("advanced", "Advanced", "Rarely needed.", delegate(LauncherSettings s, LauncherSettings d) {
          s.StandIn = d.StandIn; s.Looks = d.Looks; s.Think = d.Think; s.Creativity = d.Creativity; s.Transcripts = d.Transcripts; s.Hotkey = d.Hotkey; s.UnloadAfter = d.UnloadAfter; s.Hints = d.Hints; },
        Rows(Seg("If something stops working", delegate { return S.Auto ? "Somebody else takes over at once, and a notice says so." : "Nothing changes by itself: this launcher or a card in the game asks you."; }, delegate { return S.StandIn; }, delegate(string v) { S.StandIn = v; m.Refresh(); }, Mute, "ask", "Ask me", "auto", "Let the next best take over"),
          Switch("Claude thinks first", delegate { return "Deeper answers, but each one takes 2 to 4 seconds longer."; }, delegate { return S.Think; }, delegate(bool v) { S.Think = v; }, delegate { return Remastered() ?? (S.WriterId.StartsWith("claude:") ? null : "Only when Claude writes."); }),
          Seg("Creativity", delegate { return "How daring the words are. High can get confused."; }, delegate { return S.Creativity; }, delegate(string v) { S.Creativity = v; }, delegate { return Remastered() ?? (uses("deepseek:") || uses("local:") ? null : "Claude has no such setting."); }, "low", "Low", "normal", "Normal", "high", "High"),
          Seg("The drama manager looks", delegate { return "How often it thinks about where the evening is going."; }, delegate { return S.Looks; }, delegate(string v) { S.Looks = v; }, delegate { return Remastered() ?? (S.Drama == "cards" ? "The story card runs the drama, without AI." : null); }, "rare", "Rarely", "normal", "Normal", "often", "Often"),
          Switch("Keep transcripts", delegate { return S.Transcripts ? "Every evening is saved as a script you can read afterwards." : "Only the old game's own short record is saved."; }, delegate { return S.Transcripts; }, delegate(bool v) { S.Transcripts = v; }, Remastered)),
        Rows(Row("Key of the mod menu", delegate { return "Opens and closes the menu during the game."; }, key, null, delegate { Ui.Fill(key, Keys(S.Hotkey), S.Hotkey); }),
          Switch("Free the graphics card", delegate { return "Unloads the language model after the evening."; }, delegate { return S.UnloadAfter; }, delegate(bool v) { S.UnloadAfter = v; }, delegate { return S.Mode == Modes.Enhanced ? null : "Only for Enhanced. Remastered always does."; }),
          Switch("Show the controls", delegate { return "On this launcher, while the game loads."; }, delegate { return S.Hints; }, delegate(bool v) { S.Hints = v; }, null),
          Row("Open a folder", delegate { return "Where this mod keeps your files."; }, folders, null, delegate { }),
          Row("Start over", delegate { return "Puts every setting back. Your own scripts and your keys stay."; }, Ui.Stack(reset, resetAsk), null, delegate { })));
      Ask(false);

      // the frame around it
      ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(196) }); ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(24) }); ColumnDefinitions.Add(new ColumnDefinition());
      StackPanel side = Ui.Stack(Ui.M(Ui.Head("Settings", 21), 12, 0, 0, 10));
      foreach (Category c in all) side.Children.Add(c.Nav);
      side.Children.Add(Ui.M(saved, 12, 14, 0, 0));
      side.Margin = new Thickness(4, 0, 4, 0);
      Children.Add(new ScrollViewer { Content = side, VerticalScrollBarVisibility = ScrollBarVisibility.Auto, Margin = new Thickness(-16, 0, -4, 12) });
      back = Ui.Btn("Back to default", "Link", delegate { Restore(); }); back.VerticalAlignment = VerticalAlignment.Top; back.Margin = new Thickness(12, 3, 0, 0);
      var head = new Grid { Margin = new Thickness(0, 0, 0, 10) }; head.ColumnDefinitions.Add(new ColumnDefinition()); head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      Grid.SetColumn(back, 1); head.Children.Add(Ui.Stack(title, Ui.M(about, 0, 2, 0, 0))); head.Children.Add(back);
      var right = new DockPanel(); DockPanel.SetDock(head, Dock.Top); right.Children.Add(head); right.Children.Add(room);
      Grid.SetColumn(right, 2); Children.Add(right);
      SizeChanged += delegate { bool small = ActualWidth < 760; ColumnDefinitions[0].Width = new GridLength(small ? 150 : 196); ColumnDefinitions[1].Width = new GridLength(small ? 14 : 24); about.Visibility = ActualHeight < 460 ? Visibility.Collapsed : Visibility.Visible; };
      Open("who");
      Update();
    }

    // ---------------------------------------------------------------- building blocks

    void Add(string id, string name, string says, Action<LauncherSettings, LauncherSettings> def, params FrameworkElement[] body) {
      var c = new Category { Id = id, Title = name, Default = def };
      string other = id == "evening" ? "Only for Remastered. " + "Enhanced and Classic keep the evening of 2005." : "Read by Remastered. Enhanced and Classic have the words of 2005.";
      c.About = delegate { return (id == "evening" || id == "characters") && S.Mode != Modes.Remaster ? other : says; };
      TextBlock t = new TextBlock { Text = name, TextWrapping = TextWrapping.Wrap };
      c.Nav = Ui.Radio(t, "Side", "settings", "Settings: " + name, delegate { Open(id); });
      if (body.Length == 1 && body[0] is ScriptPage) c.Body = body[0];
      else {
        var p = new StackPanel { Margin = new Thickness(0, 2, 8, 24) };
        body = body.Where(delegate(FrameworkElement e) { return e != null; }).ToArray();
        for (int i = 0; i < body.Length; i++) { if (i > 0 && body[i] is Box) body[i].Margin = new Thickness(0, 12, 0, 0); p.Children.Add(body[i]); }
        c.Body = Ui.Scroll(p);
      }
      all.Add(c);
    }
    static Box Pad(params UIElement[] kids) { StackPanel s = Ui.Stack(kids); s.Margin = new Thickness(16, 14, 16, 6); return Ui.Panel(s); }
    Box Rows(params SettingRow[] r) {
      var s = new StackPanel { Margin = new Thickness(0, 4, 0, 4) };
      foreach (SettingRow x in r) { if (x == null) continue; if (s.Children.Count > 0) s.Children.Add(new Border { Height = 1, Background = Pal.B(Pal.Edge), Margin = new Thickness(16, 0, 16, 0) }); s.Children.Add(x); }
      return Ui.Panel(s);
    }
    SettingRow Row(string t, Func<string> says, FrameworkElement c, Func<string> off, Action show) { var r = new SettingRow(t, says, c, off, show); rows.Add(r); return r; }

    readonly Dictionary<string, Segs> segs = new Dictionary<string, Segs>();
    public Segs Seg(string name) { return segs[name]; }
    SettingRow Seg(string t, Func<string> says, Func<string> get, Action<string> set, Func<string> off, params string[] options) {
      var g = new Segs(t, delegate(string id) { set(id); m.Save(); Update(); }, options); segs[t] = g;
      return Row(t, says, g, off, delegate { g.Value = get(); });
    }
    SettingRow Switch(string t, Func<string> says, Func<bool> get, Action<bool> set, Func<string> off) {
      CheckBox c = null; c = Ui.Toggle("On", get(), delegate(bool on) { set(on); m.Save(); Update(); });
      AutomationProperties.SetName(c, t); var word = (TextBlock)c.Content;
      return Row(t, says, c, off, delegate { c.IsChecked = get(); word.Text = get() ? "On" : "Off"; });
    }
    static string Percent(int v) { return v + " %"; }
    SettingRow Slide(string t, Func<string> says, int min, int max, int step, Func<int> get, Action<int> set, Func<int, string> words, Func<string> off) {
      var sl = new Slider { Minimum = min, Maximum = max, SmallChange = step, LargeChange = step * 2, IsSnapToTickEnabled = step == 1, TickFrequency = step }; AutomationProperties.SetName(sl, t);
      TextBlock num = Ui.Text("", 14, Pal.Text); num.MinWidth = 62; num.VerticalAlignment = VerticalAlignment.Center; num.Margin = new Thickness(12, 0, 0, 0);
      sl.ValueChanged += delegate { if (filling) return; set((int)Math.Round(sl.Value)); num.Text = words(get()); m.SaveSoon(true); };
      var g = new Grid(); g.ColumnDefinitions.Add(new ColumnDefinition()); g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto }); Grid.SetColumn(num, 1); g.Children.Add(sl); g.Children.Add(num);
      return Row(t, says, g, off, delegate { bool was = filling; filling = true; sl.Value = get(); filling = was; num.Text = words(get()); });
    }
    SettingRow VoiceVolume() {
      return Slide("Voices", delegate { return "How loud Grace and Trip are."; }, 0, 100, 5, delegate { return S.Volume; }, delegate(int v) { S.Volume = v; }, Percent, delegate { return Mute() ?? (S.Speakers().TrueForAll(delegate(Speaker x) { return x.Model == "none"; }) ? "Both are silent tonight." : null); });
    }

    // ---- the voice models of an installation; in the project folder of the developers there is no installer to fetch them
    /// <summary>Qwen would run here, but only on the processor.</summary>
    bool Slow(string part) { return part == "qwen" && m.Report != null && !Kit.Fast(m.Report.Gpu, m.Report.NoCard); }
    bool HasVoices(string part) { return m.Voice.Has(Kit.ModelOf(m.Paths, part)); }
    SettingRow VoiceModel(string part, string name, string about) {
      TextBlock state = Ui.Text("", 14, Pal.Muted); state.HorizontalAlignment = HorizontalAlignment.Left;
      return Row(name, delegate {
          string no = Kit.Why(m.Paths, part, m.Report);
          return HasVoices(part) ? about : no.Length > 0 ? no : (Slow(part) ? "They would run on the processor of this PC, so every answer takes longer." : about) + " " + Size(part);
        }, state, null, delegate {
          bool here = HasVoices(part); string why = here ? "" : Kit.Why(m.Paths, part, m.Report); bool no = why.Length > 0 && why != Kit.NotInVersion;
          state.Text = here ? "Installed" : no ? "Cannot run here" : why.Length > 0 ? "Not in this version" : "Not installed"; state.Foreground = Pal.B(here ? Pal.Green : no ? Pal.Amber : Pal.Muted);
        });
    }
    static string Size(string part) { return Kit.Cost(part); }
    public Button MoreVoicesButton;
    SettingRow MoreVoices() {
      MoreVoicesButton = Ui.Btn("Get more voices", null, delegate { string next = Kit.Next(m.Paths, m.Report, HasVoices); if (next != null) m.GetVoices(next); }); MoreVoicesButton.HorizontalAlignment = HorizontalAlignment.Left;
      return Row("More voices", delegate { string err; return m.FixErrors.TryGetValue("get", out err) ? err : "Opens the installer. It shows the size and the terms of each one, and can use model files you already have instead of downloading them."; }, MoreVoicesButton,
        delegate { string busy; return m.Fixing.TryGetValue("get", out busy) ? busy + "." : m.GameUp ? "Not while the game is open." : Kit.Voices.All(HasVoices) ? "All of them are installed." : m.Report != null && Kit.Next(m.Paths, m.Report, HasVoices) == null ? "There is nothing more for this PC in this version." : null; }, delegate { });
    }

    string Mute() { return S.Mode == Modes.Classic ? "Classic has no AI." : null; }
    string Ours() { return S.Mode == Modes.Remaster ? null : ""; }
    string Remastered() { return S.Mode == Modes.Remaster ? null : "Only Remastered can change this."; }

    void Pick(ComboBox c, Action<string> set) {
      if (filling || c.SelectedItem == null) return;
      set(((Option)c.SelectedItem).Id); m.Save();
    }

    /// <summary>The connected screens; the numbers are those of Windows' device names, as the display layer counts them.</summary>
    static List<Option> Screens(int chosen) {
      var l = new List<Option>();
      foreach (System.Windows.Forms.Screen x in System.Windows.Forms.Screen.AllScreens) {
        string n = new string(x.DeviceName.SkipWhile(delegate(char c) { return !char.IsDigit(c); }).ToArray()), px = x.Bounds.Width + " × " + x.Bounds.Height;
        if (x.Primary) l.Insert(0, new Option("0", "Main screen   " + px, null)); else l.Add(new Option(n, "Screen " + n + "   " + px, null));
      }
      if (!l.Any(delegate(Option o) { return o.Id == chosen.ToString(); })) l.Add(new Option(chosen.ToString(), "Screen " + chosen, "Not connected, or the main screen under its number."));
      return l;
    }

    /// <summary>The sizes of notes/display.md that fit on the largest screen; a size from the settings file stays.</summary>
    static List<Option> Sizes(string chosen, bool demo) {
      int w = 1920, h = 1040; if (!demo) foreach (System.Windows.Forms.Screen x in System.Windows.Forms.Screen.AllScreens) { w = Math.Max(w, x.WorkingArea.Width); h = Math.Max(h, x.WorkingArea.Height); }
      var l = new List<Option> { new Option("auto", "Fits the screen", null) };
      foreach (string s in new[] { "1016x741", "1280x720", "1600x900", "1920x1080", "2560x1440" }) { string[] p = s.Split('x'); if (s == chosen || int.Parse(p[0]) < w && int.Parse(p[1]) < h) l.Add(new Option(s, p[0] + " × " + p[1], s == "1016x741" ? "As large as in 2005." : null)); }
      if (!l.Any(delegate(Option o) { return o.Id == chosen; })) l.Add(new Option(chosen, chosen.Replace("x", " × "), "From the settings file."));
      return l;
    }

    static List<Option> Keys(string chosen) {
      var l = new List<Option> { new Option("INSERT", "Insert", null), new Option("HOME", "Home", null), new Option("END", "End", null), new Option("PAGEUP", "Page up", null), new Option("PAGEDOWN", "Page down", null), new Option("DELETE", "Delete", null), new Option("PAUSE", "Pause", null), new Option("TILDE", "The key left of 1", null) };
      if (!l.Any(delegate(Option o) { return o.Id == chosen; })) l.Add(new Option(chosen, chosen, "From the settings file."));
      return l;
    }
    public static string KeyName(string id) { return Keys(id).First(delegate(Option o) { return o.Id == id; }).Title; }

    // ---------------------------------------------------------------- what can be done

    /// <summary>Opens a category by its id ("who", "characters", "evening", "sound", "picture", "accounts", "advanced").</summary>
    public void Open(string id) {
      Category c = all.FirstOrDefault(delegate(Category x) { return x.Id == id; }); if (c == null || c == now) return;
      m.SaveNow(); now = c; c.Nav.IsChecked = true; room.Child = c.Body; title.Text = c.Title;
      Ask(false); Update();
    }
    public string Opened { get { return now.Id; } }

    void Restore() { if (now.Default == null) return; now.Default(S, Fresh()); m.Save(); Update(); m.Refresh(); }
    LauncherSettings Fresh() { return new LauncherSettings(); }
    bool Differs(Category c) {
      if (c.Default == null) return false;
      LauncherSettings s = S.Clone(); c.Default(s, Fresh());
      Dictionary<string, string> a = s.ToKeys(), b = S.ToKeys();
      return a.Any(delegate(KeyValuePair<string, string> kv) { return !kv.Key.StartsWith("launcher.voice") && !kv.Key.StartsWith("ai.voice") && b[kv.Key] != kv.Value; });
    }
    public Button BackButton { get { return back; } }

    public void Ask(bool on) {
      resetAsk.Visibility = on ? Visibility.Visible : Visibility.Collapsed; reset.Visibility = on ? Visibility.Collapsed : Visibility.Visible;
      if (on && IsLoaded && !m.Demo) { resetNo.Focus(); resetAsk.BringIntoView(); }
    }

    public ComboBox ModelBox { get { return writer.Box; } }
    public ComboBox DramaBox { get { return drama.Box; } }
    public ComboBox VoiceBox(string who) { return (who == "grace" ? grace : trip).Box; }

    /// <summary>Any ElevenLabs voice by its id, for keys that may not list the voices.</summary>
    void TypeId(string who, TextBox t) {
      if (filling) return;
      string id = t.Text.Trim(); idError = "";
      if (id == S.Of(who).Voice) { Update(); return; }
      if (!Eleven.IsId(id)) { idError = "A voice id is about 20 letters and digits. You find it in the voice's menu at elevenlabs.io."; Update(); return; }
      ElevenVoice v = Eleven.Known(m.Paths, id);
      S.Speak(who, new Speaker("elevenlabs", id), v == null ? "" : v.Name); m.Samples.Forget(who); m.SaveSoon(true); m.Raise();
    }

    public void Update() {
      filling = true;
      Report r = m.Report; bool classic = S.Mode == Modes.Classic, enhanced = S.Mode == Modes.Enhanced;
      writer.Update(); drama.Update(); grace.Update(); trip.Update();
      dramaRow.Visibility = enhanced ? Visibility.Collapsed : Visibility.Visible;
      castNote.Text = classic ? "For Remastered. Classic has no AI." : enhanced ? "Enhanced writes with a model on this PC and keeps the drama manager of 2005." : ""; castNote.Visibility = castNote.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
      foreach (string who in Speaker.Both) {
        bool el = S.Of(who).Model == "elevenlabs"; TextBox t = who == "grace" ? ig : it;
        (who == "grace" ? idGrace : idTrip).Visibility = el ? Visibility.Visible : Visibility.Collapsed;
        if (el && !t.IsKeyboardFocused && idError.Length == 0) t.Text = S.Of(who).Voice;
      }
      idNote.Visibility = S.Of("grace").Model == "elevenlabs" || S.Of("trip").Model == "elevenlabs" ? Visibility.Visible : Visibility.Collapsed;
      idNote.Text = idError.Length > 0 ? idError : "Paste the id of any other ElevenLabs voice to use it."; idNote.Foreground = Pal.B(idError.Length > 0 ? Pal.Rose : Pal.Muted);

      ClaudeInfo ci = r == null ? null : r.Claude;
      claude.Show(ci == null ? (r == null || !classic && !enhanced ? "Looking for Claude Code…" : "Only used by Remastered.") : ci.State == ClaudeState.Ok ? "Signed in" + (ci.Plan.Length > 0 ? " with your " + ci.Plan + " plan." : ".") : ci.State == ClaudeState.Unknown ? "Installed. Whether it is signed in shows when you play." : ci.Why + ".",
        ci != null && !ci.Usable ? Pal.Amber : Pal.Text, ci == null || ci.Usable ? null : ci.State == ClaudeState.Missing ? "Get Claude" : "Sign in");
      bool dk = r != null && r.DeepSeekKey, ek = r != null && r.ElevenKey; ElevenInfo ei = r == null ? null : r.Eleven;
      deepseek.Show(dk ? "Your key is stored." : "No key is stored.", dk ? Pal.Text : Pal.Muted, dk ? "Change key" : "Add key");
      string how = !ek ? "No key is stored." : ei == null ? "Your key is stored." : ei.Bad ? "ElevenLabs does not accept the stored key." : ei.Trouble.Length > 0 ? "Your key is stored. " + ei.Trouble + " just now."
        : ei.Left < 0 ? "Your key is stored. It does not show your remaining credits." : ei.Credits;
      eleven.Show(how, ek && ei != null && ei.Why.Length > 0 ? Pal.Amber : ek ? Pal.Text : Pal.Muted, ek ? "Change key" : "Add key");

      foreach (SettingRow x in rows) x.Update();
      back.Visibility = Differs(now) ? Visibility.Visible : Visibility.Collapsed;
      about.Text = now.About(); about.Foreground = Pal.B(about.Text.StartsWith("Only for") ? Pal.Amber : Pal.Muted);
      if (now.Id == "characters") Scripts.Update();
      bool bad = m.SaveError != null || m.Book.Error.Length > 0;
      saved.Text = m.SaveError ?? (m.Book.Error.Length > 0 ? m.Book.Error : m.GameUp ? "The game is running. Changes are saved when you close it." : "Changes are saved as you make them.");
      saved.Foreground = Pal.B(bad ? Pal.Rose : Pal.Muted);
      filling = false;
    }
  }

  /// <summary>Tonight's story: the list, what is known about the chosen one, and the field for an idea of one's own.</summary>
  public sealed class StoryPicker : StackPanel {
    readonly AppModel m; readonly TextBlock teaser = Ui.Text("", 13.5, Pal.Muted); readonly TextBox idea = new TextBox(); readonly TextBlock hint = Ui.Text("What should happen? One sentence.", 14, Pal.Muted); readonly Grid field = new Grid();
    bool filling;
    public readonly ComboBox Box = Ui.Combo("Tonight's story");
    public TextBox IdeaBox { get { return idea; } }

    public StoryPicker(AppModel model, int lines) {
      m = model; Box.Tag = 350.0; idea.MaxHeight = lines * 18.7 + 20;
      Box.SelectionChanged += delegate {
        if (filling || Box.SelectedItem == null) return;
        m.Set.Story = ((Option)Box.SelectedItem).Id; m.Save(); Update();
        if (m.Set.Story == "idea" && !m.Demo && IsVisible) idea.Focus();
      };
      idea.MaxLength = LauncherSettings.IdeaMax; idea.TextWrapping = TextWrapping.Wrap; idea.VerticalScrollBarVisibility = ScrollBarVisibility.Auto; AutomationProperties.SetName(idea, "Your idea for tonight's story");
      idea.TextChanged += delegate { Hint(); if (filling) return; m.Set.Idea = idea.Text; m.SaveSoon(true); };
      hint.Margin = new Thickness(13, 9, 8, 0); hint.IsHitTestVisible = false; hint.VerticalAlignment = VerticalAlignment.Top; hint.TextWrapping = TextWrapping.NoWrap; hint.TextTrimming = TextTrimming.CharacterEllipsis;
      field.Children.Add(idea); field.Children.Add(hint); field.Margin = new Thickness(0, 6, 0, 0);
      teaser.Margin = new Thickness(2, 5, 0, 0); teaser.MinHeight = 19;
      Children.Add(Box); Children.Add(field); Children.Add(teaser);
    }
    void Hint() { hint.Visibility = idea.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed; }

    public void Update() {
      filling = true;
      var items = new List<Option> {
        new Option("random", "Surprise me", "A different story each time. You will not be told which."),
        new Option("fresh", "A brand-new story", "The writer invents one while the game loads, so that takes longer."),
        new Option("idea", "Your own idea", "Becomes a story while the game loads."),
        new Option("original", "Original secrets", "The Grace and Trip you know, with the truths of 2005.") };
      foreach (StoryCard c in m.Cards) items.Add(new Option(c.Id, c.Title, c.Teaser.Length > 0 ? c.Teaser : "No preview. This one keeps its secrets."));
      if (!items.Any(delegate(Option o) { return o.Id == m.Set.Story; })) {
        if (m.Report == null) items.Add(new Option(m.Set.Story, m.Set.Story, "")); else m.Set.Story = "random";
      }
      Ui.Fill(Box, items, m.Set.Story);
      bool on = m.Set.Mode == Modes.Remaster, own = on && m.Set.Story == "idea"; var sel = Box.SelectedItem as Option;
      if (!idea.IsKeyboardFocused && idea.Text != m.Set.Idea) idea.Text = m.Set.Idea;
      Hint(); field.Visibility = own ? Visibility.Visible : Visibility.Collapsed;
      teaser.Text = !on ? "Only Remastered has other stories." : own && m.Set.Idea.Trim().Length == 0 ? "Without an idea the writer invents one." : sel == null ? "" : sel.Note;
      filling = false;
    }
  }
}
