using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace FacadeLauncher {
  /// <summary>Home: tonight's choices. The status line and PLAY live in the footer, which never scrolls away.</summary>
  public sealed class HomePage : DockPanel {
    readonly AppModel m;
    readonly Action<string> go;
    readonly Dictionary<Modes, RadioButton> modes = new Dictionary<Modes, RadioButton>();
    readonly Dictionary<string, RadioButton> lengths = new Dictionary<string, RadioButton>();
    readonly CheckBox subs;
    readonly StoryPicker story; readonly ScriptPicker script; readonly FrameworkElement lengthRow; readonly WrapPanel lengthBox = new WrapPanel();
    readonly WriterPicker writer; readonly DramaPicker drama; readonly VoicePicker grace, trip;
    readonly Grid cast = new Grid(), evening = new Grid();
    readonly TextBlock about = Ui.Text("", 14, Pal.Muted);
    readonly Glyph glyph = new Glyph();
    readonly TextBlock status = Ui.Text("", 14.5, Pal.Text);
    readonly Button more, play;
    bool filling;

    public HomePage(AppModel model, Action<string> navigate) {
      m = model; go = navigate;
      LastChildFill = true;

      // footer
      more = Ui.Btn("See what is missing", "Link", delegate { go("status"); });
      more.HorizontalAlignment = HorizontalAlignment.Left; more.Margin = new Thickness(-5, 2, 0, 0);
      play = Ui.Btn("PLAY", "Play", delegate { if (m.GameUp) m.ShowGame(); else m.Play(false); });
      play.VerticalAlignment = VerticalAlignment.Center;
      play.IsDefault = true;
      var foot = new Grid { Margin = new Thickness(28, 14, 28, 22) };
      foot.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      foot.ColumnDefinitions.Add(new ColumnDefinition());
      foot.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      glyph.VerticalAlignment = VerticalAlignment.Center; glyph.Margin = new Thickness(0, 0, 12, 0);
      foot.Children.Add(glyph);
      StackPanel st = Ui.Stack(status, more); st.VerticalAlignment = VerticalAlignment.Center; st.Margin = new Thickness(0, 0, 20, 0);
      Grid.SetColumn(st, 1); foot.Children.Add(st);
      Grid.SetColumn(play, 2); foot.Children.Add(play);
      SetDock(foot, Dock.Bottom);
      Border line = Line(); SetDock(line, Dock.Bottom);

      // choices
      var body = new StackPanel { Margin = new Thickness(28, 6, 28, 8) };
      body.Children.Add(Ui.M(Ui.Head("How should tonight go?", 21), 0, 0, 0, 10));
      var three = new Grid();
      foreach (Modes x in new[] { Modes.Remaster, Modes.Enhanced, Modes.Classic }) AddMode(three, x);
      body.Children.Add(three);
      body.Children.Add(Ui.M(about, 2, 8, 0, 0));

      writer = new WriterPicker(m, navigate); drama = new DramaPicker(m, navigate); grace = new VoicePicker(m, navigate, "grace"); trip = new VoicePicker(m, navigate, "trip");
      Pair(cast, 0, "Who writes", writer, "Who runs the drama", drama);
      Pair(cast, 1, "Grace's voice", grace, "Trip's voice", trip);
      body.Children.Add(cast);

      story = new StoryPicker(m, 2); script = new ScriptPicker(m, navigate);
      Pair(evening, 0, "Tonight's story", story, "Characters", script);
      body.Children.Add(evening);
      foreach (string l in LauncherSettings.Lengths) {
        string key = l;
        RadioButton r = Ui.Radio(char.ToUpper(l[0]) + l.Substring(1), "Seg", "length", "Length: " + l, delegate { if (!filling) { m.Set.Length = key; m.Save(); } });
        lengths[l] = r; lengthBox.Children.Add(r);
      }
      subs = Ui.Toggle("Subtitles", m.Set.Subtitles, delegate(bool on) { m.Set.Subtitles = on; m.Save(); m.Refresh(); });
      TextBlock longh = Ui.Head("How long", 16); longh.VerticalAlignment = VerticalAlignment.Center; longh.Margin = new Thickness(0, 0, 14, 0); lengthRow = Ui.Row(longh, lengthBox);
      subs.VerticalAlignment = VerticalAlignment.Center;
      var last = new WrapPanel { Margin = new Thickness(0, 14, 0, 4) }; last.Children.Add(Ui.M(lengthRow, 0, 0, 30, 6)); last.Children.Add(Ui.M(subs, 0, 5, 0, 6));
      body.Children.Add(last);

      Children.Add(foot); Children.Add(line);
      ScrollViewer sc = Ui.Scroll(body);
      Children.Add(sc);
      // docked last-to-first, but the Tab key should reach the choices before PLAY
      foreach (FrameworkElement e in new FrameworkElement[] { sc, foot }) { KeyboardNavigation.SetTabNavigation(e, KeyboardNavigationMode.Local); KeyboardNavigation.SetTabIndex(e, e == sc ? 1 : 2); }
      Update();
    }

    static readonly Dictionary<Modes, string> About = new Dictionary<Modes, string> {
      { Modes.Remaster, "A new evening every time. They answer anything you say." }, { Modes.Enhanced, "The original story, but they understand you better." }, { Modes.Classic, "The untouched game from 2005. No AI." } };

    void AddMode(Grid g, Modes mode) {
      string title = LauncherSettings.ModeName(mode);
      TextBlock h = Ui.Head(title, 17); h.TextWrapping = TextWrapping.NoWrap;
      RadioButton r = Ui.Radio(h, "Card", "mode", title + ". " + About[mode], delegate { if (filling) return; m.Set.Mode = mode; m.Save(); m.Refresh(); });
      int n = g.Children.Count; if (n > 0) g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(9) });
      g.ColumnDefinitions.Add(new ColumnDefinition()); Grid.SetColumn(r, 2 * n);
      modes[mode] = r; g.Children.Add(r);
    }

    /// <summary>Two choices side by side, each under its heading.</summary>
    static void Pair(Grid g, int row, string a, UIElement left, string b, UIElement right) {
      if (g.ColumnDefinitions.Count == 0) { g.ColumnDefinitions.Add(new ColumnDefinition()); g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(18) }); g.ColumnDefinitions.Add(new ColumnDefinition()); }
      g.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
      StackPanel l = Ui.Stack(Ui.M(Ui.Head(a, 16), 0, 0, 0, 6), left), r = Ui.Stack(Ui.M(Ui.Head(b, 16), 0, 0, 0, 6), right);
      l.Margin = r.Margin = new Thickness(0, 16, 0, 0); Grid.SetRow(l, row); Grid.SetRow(r, row); Grid.SetColumn(r, 2);
      g.Children.Add(l); g.Children.Add(r);
    }

    /// <summary>Quiet line above a footer, so scrolled content does not run into the buttons.</summary>
    public static Border Line() { return new Border { Height = 1, Background = Pal.B(Pal.Edge), Margin = new Thickness(28, 0, 28, 0) }; }

    public Button PlayButton { get { return play; } }
    public ComboBox StoryBox { get { return story.Box; } }
    public StoryPicker Story { get { return story; } }
    public ScriptPicker Script { get { return script; } }
    public WriterPicker Writer { get { return writer; } }
    public DramaPicker Drama { get { return drama; } }
    public VoicePicker Voice(string who) { return who == "grace" ? grace : trip; }

    public void Update() {
      filling = true;
      foreach (var kv in modes) kv.Value.IsChecked = kv.Key == m.Set.Mode;
      foreach (var kv in lengths) kv.Value.IsChecked = kv.Key == m.Set.Length;
      subs.IsChecked = m.Set.Subtitles;
      story.Update(); script.Update();
      bool own = m.Set.Mode == Modes.Remaster;      // only Remastered has a story, characters and a length to choose
      story.Box.IsEnabled = lengthBox.IsEnabled = own; lengthRow.Opacity = own ? 1 : 0.6;
      evening.Visibility = lengthRow.Visibility = m.Set.Mode == Modes.Classic ? Visibility.Collapsed : Visibility.Visible;
      about.Text = About[m.Set.Mode];
      cast.Visibility = m.Set.Mode == Modes.Classic ? Visibility.Collapsed : Visibility.Visible;
      if (m.Set.Mode != Modes.Classic) { writer.Update(); drama.Update(); grace.Update(); trip.Update(); }
      filling = false;

      Readiness r = m.Ready;
      status.Text = m.SaveError ?? r.Text;
      glyph.Kind = m.SaveError != null ? "warn" : Glyph.For(r.State);
      more.Visibility = r.State == CheckState.Fail && r.Reasons.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
      play.Content = m.GameUp ? "SHOW" : "PLAY";
      AutomationProperties.SetName(play, m.GameUp ? "Show the running game" : "Play " + LauncherSettings.ModeName(m.Set.Mode));
      play.IsEnabled = m.Report != null && !m.Report.OtherGame && (!m.Outdated || m.GameUp);
    }
  }

  /// <summary>The list of live checks with one-click repairs.</summary>
  public sealed class StatusPage : DockPanel {
    sealed class Row { public Glyph Glyph; public TextBlock Title, Detail; public Button Fix; public string Id; }

    readonly AppModel m; readonly Action<string> go;
    readonly StackPanel list = new StackPanel { Margin = new Thickness(28, 0, 28, 20) };
    readonly List<Row> rows = new List<Row>();
    readonly TextBlock summary = Ui.Text("", 14.5, Pal.Muted);
    readonly Button again;
    string shape = "";

    public StatusPage(AppModel model, Action<string> navigate) {
      m = model; go = navigate;
      var head = new Grid { Margin = new Thickness(28, 6, 28, 6) };
      head.ColumnDefinitions.Add(new ColumnDefinition()); head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      head.Children.Add(Ui.Stack(Ui.Head("Is everything in place?", 21), Ui.M(summary, 0, 2, 16, 0)));
      again = Ui.Btn("Check again", null, m.CheckAgain);
      again.VerticalAlignment = VerticalAlignment.Top; Grid.SetColumn(again, 1); head.Children.Add(again);
      SetDock(head, Dock.Top);
      Children.Add(head); Children.Add(Ui.Scroll(list));
      Update();
    }

    void Build(Report r) {
      list.Children.Clear(); rows.Clear();
      foreach (var g in r.Items.GroupBy(delegate(CheckItem i) { return i.Group; })) {
        list.Children.Add(Ui.M(Ui.Head(g.Key, 16), 0, 12, 0, 6));
        var box = new StackPanel();
        foreach (CheckItem it in g) {
          var row = new Row { Id = it.Id, Glyph = new Glyph(), Title = Ui.Text("", 14.5, Pal.Text), Detail = Ui.Text("", 13.5, Pal.Muted) };
          row.Title.FontWeight = FontWeights.SemiBold;
          string id = it.Id;
          row.Fix = Ui.Btn("", null, delegate { if (m.Report != null && m.Report.Items.Any(delegate(CheckItem i) { return i.Id == id && i.FixLabel == "Pick another"; })) go("settings:who"); else m.Fix(id); });
          row.Fix.VerticalAlignment = VerticalAlignment.Center; row.Fix.Margin = new Thickness(14, 0, 0, 0); row.Fix.MinWidth = 104;
          var gr = new Grid { Margin = new Thickness(14, 9, 12, 9), MinHeight = 38 };
          gr.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(36) }); gr.ColumnDefinitions.Add(new ColumnDefinition()); gr.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
          row.Glyph.HorizontalAlignment = HorizontalAlignment.Left; row.Glyph.VerticalAlignment = VerticalAlignment.Center;
          StackPanel t = Ui.Stack(row.Title, row.Detail); t.VerticalAlignment = VerticalAlignment.Center;
          Grid.SetColumn(t, 1); Grid.SetColumn(row.Fix, 2);
          gr.Children.Add(row.Glyph); gr.Children.Add(t); gr.Children.Add(row.Fix);
          if (box.Children.Count > 0) box.Children.Add(new Border { Height = 1, Background = Pal.B(Pal.Edge), Margin = new Thickness(14, 0, 12, 0) });
          box.Children.Add(gr); rows.Add(row);
        }
        list.Children.Add(new Box { Fill = Pal.B(Pal.Panel), Child = box });
      }
    }

    public void Update() {
      Report r = m.Report;
      again.IsEnabled = !m.Checking;
      if (r == null) { summary.Text = "Checking…"; return; }
      string s = string.Join("|", r.Items.Select(delegate(CheckItem i) { return i.Id; }));
      if (s != shape) { Build(r); shape = s; }
      int bad = 0, warn = 0;
      for (int n = 0; n < rows.Count; n++) {
        Row row = rows[n]; CheckItem it = r.Items[n];
        string busy, err;
        m.Fixing.TryGetValue(it.Id, out busy); m.FixErrors.TryGetValue(it.Id, out err);
        CheckState st = busy != null ? CheckState.Busy : it.State;
        if (it.State == CheckState.Fail) bad++; else if (it.State == CheckState.Warn && !it.PlayFixes) warn++;
        row.Glyph.Kind = Glyph.For(st);
        row.Title.Text = it.Title;
        row.Detail.Text = busy ?? (err != null ? err : it.Detail);
        row.Detail.Foreground = Pal.B(busy == null && err != null ? Pal.Rose : Pal.Muted);
        string word = st == CheckState.Ok ? "fine" : st == CheckState.Warn ? "needs attention" : st == CheckState.Fail ? "missing" : st == CheckState.Busy ? "working" : "note";
        AutomationProperties.SetName(row.Glyph, word);
        row.Fix.Visibility = it.FixLabel == null ? Visibility.Collapsed : Visibility.Visible;
        row.Fix.Content = busy != null ? "Working…" : it.FixLabel;
        row.Fix.ToolTip = it.FixNote;
        AutomationProperties.SetName(row.Fix, it.FixLabel + ": " + it.Title);
        row.Fix.IsEnabled = busy == null && (!m.GameUp || it.Id == "game");
      }
      summary.Text = bad == 0 && warn == 0 ? "Everything that matters is in place."
        : bad == 0 ? Count(warn, "thing deserves", "things deserve") + " a look, but you can play."
        : Readiness.For(m.Set.Mode, r).Choice ? Count(bad, "thing", "things") + " to decide. PLAY shows what you can do."
        : Count(bad, "thing is", "things are") + " missing. " + Playable(r);
    }

    static string Count(int n, string one, string many) { return n == 1 ? "One " + one : n + " " + many; }
    static string Playable(Report r) {
      var ok = new[] { Modes.Remaster, Modes.Enhanced, Modes.Classic }.Where(delegate(Modes x) { return Readiness.For(x, r).Reasons.Count == 0; }).Select(LauncherSettings.ModeName).ToList();
      return ok.Count == 0 ? "The game cannot start until that is fixed." : string.Join(" and ", ok) + (ok.Count == 1 ? " works" : " work") + " already.";
    }
  }

  /// <summary>How to play and what is new. The controls were checked against the engine and the mod.</summary>
  public sealed class HelpPage : DockPanel {
    bool f11; string key = "INSERT";
    public HelpPage() { Build(); }
    public void Update(bool largePicture, string menuKey) { if (largePicture != f11 || menuKey != key) { f11 = largePicture; key = menuKey; Children.Clear(); Build(); } }

    void Build() {
      FrameworkElement head = Ui.M(Ui.Head("How to play", 21), 28, 6, 28, 0); SetDock(head, Dock.Top); Children.Add(head);
      var p = new StackPanel { Margin = new Thickness(28, 0, 28, 24) };
      p.Children.Add(new Box { Fill = Pal.B(Pal.Panel), Margin = new Thickness(0, 10, 0, 0), Child = Ui.M(Tips(f11, key), 16, 14, 16, 12) });
      p.Children.Add(Ui.Section("The evening",
        Rows("Arrive", "You stand in the corridor in front of Grace and Trip's door. Knock, or listen for a moment.",
          "Take part", "Say what you like and do what you like. Everything you say counts, and some of it has consequences.",
          "The end", "When it is over, the game shows its own menu: read the script, play again or leave.")));
      p.Children.Add(Ui.Section("What is new since 2005",
        Rows("They listen", "Grace and Trip answer what you really say.", "New stories", "Different secrets, turns and endings from evening to evening.",
          "New voices", "They act every new line, with subtitles.", f11 ? "The picture" : "The script", f11 ? "Full screen, sharp and with smooth edges. Every evening is saved as a script with an epilogue." : "Every evening is saved with its title and an epilogue.",
          "The original", "Enhanced and Classic keep the story of 2005.")));
      p.Children.Add(Ui.M(Ui.Text("This is a fan mod for Façade, the game by Procedural Arts.", 13.5, Pal.Muted), 0, 16, 0, 0));
      Children.Add(Ui.Scroll(p));
    }

    static StackPanel Rows(params string[] t) {
      var s = new StackPanel();
      for (int i = 0; i + 1 < t.Length; i += 2) {
        var g = new Grid { Margin = new Thickness(0, 0, 0, 4) };
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(104) }); g.ColumnDefinitions.Add(new ColumnDefinition());
        TextBlock a = Ui.Text(t[i], 14, Pal.Accent), b = Ui.Text(t[i + 1], 14, Pal.Text);
        a.FontWeight = FontWeights.SemiBold; Grid.SetColumn(b, 1); g.Children.Add(a); g.Children.Add(b); s.Children.Add(g);
      }
      return s;
    }

    /// <summary>The controls of the game, also shown while it loads.</summary>
    public static StackPanel Tips(bool f11, string key) {
      StackPanel s = Rows("Walk", "Arrow keys.", "Knock", "Click the front door.",
        "Talk", "Type up to about 36 characters and press Enter. Interrupting is allowed.",
        "Touch", "Click Grace or Trip to comfort, hug or kiss them. Click things to take them.",
        "Mod menu", SettingsPage.KeyName(key) + " opens and closes it.");
      if (f11) foreach (UIElement e in Rows("Picture", "F11 switches between full screen and window.").Children.Cast<UIElement>().ToList()) { ((Panel)LogicalTreeHelper.GetParent(e)).Children.Remove(e); s.Children.Add(e); }
      return s;
    }
  }

  /// <summary>What replaces the pages from PLAY until the evening is over: progress, problems, and the last evening.</summary>
  public sealed class LaunchPage : DockPanel {
    readonly AppModel m; readonly Action<string> go;
    string shape = "";
    readonly List<Tuple<Stage, Glyph, TextBlock>> stages = new List<Tuple<Stage, Glyph, TextBlock>>();
    TextBlock now, saved; readonly List<Tuple<Trouble, Button, TextBlock>> repairs = new List<Tuple<Trouble, Button, TextBlock>>();
    public Button First;    // gets the keyboard focus when the content changes

    public LaunchPage(AppModel model, Action<string> navigate) { m = model; go = navigate; }

    void Set(FrameworkElement content, params Button[] buttons) {
      Children.Clear();
      var foot = new WrapPanel { Margin = new Thickness(28, 14, 18, 16) };
      foreach (Button b in buttons) foot.Children.Add(Ui.M(b, 0, 0, 10, 8));
      SetDock(foot, Dock.Bottom);
      Children.Add(foot);
      Border line = HomePage.Line(); SetDock(line, Dock.Bottom); Children.Add(line);
      content.Margin = new Thickness(28, 26, 28, 8);
      Children.Add(Ui.Scroll(content));
      First = buttons.Length > 0 ? buttons[0] : null;
    }

    static FrameworkElement Card(FrameworkElement inner) { inner.Margin = new Thickness(16, 13, 16, 14); return new Box { Fill = Pal.B(Pal.Panel), Child = inner }; }

    public void Update() {
      string s = m.Phase.ToString() + (m.Phase == Phase.Problem ? m.Result.Code : "") + (m.Phase == Phase.Ended && m.Result.Evening != null ? m.Result.Evening.File + m.Result.Evening.Lines : "") + (m.Flow == null ? "" : m.Flow.GetHashCode() + "|" + m.Flow.Stages.Count + "|" + m.Flow.Game.Over + m.Flow.Game.Evenings) + (m.Phase == Phase.Blocked ? "|" + m.GoingOn + string.Join("|", m.Asks.Select(delegate(Trouble t) { return t.Title + t.Done; }).ToArray()) : "");
      if (s != shape) { shape = s; bool focus = m.Phase == Phase.Ended && First != null && First.IsKeyboardFocused; Build(); if (focus && First != null) First.Focus(); }
      if (saved != null) { bool bad; saved.Text = SavedWhere(m.Result.Evening, out bad); saved.Foreground = Pal.B(bad ? Pal.Rose : Pal.Muted); }
      if (m.Flow != null) foreach (var t in stages) {
        StageState st = t.Item1.State;
        t.Item2.Kind = st == StageState.Active ? "busy" : st == StageState.Done ? "ok" : st == StageState.Failed ? "fail" : st == StageState.Skipped ? "warn" : "todo";
        t.Item3.Text = t.Item1.Text;
        t.Item3.Foreground = Pal.B(st == StageState.Todo ? Pal.Muted : Pal.Text);
        t.Item3.FontWeight = st == StageState.Active ? FontWeights.SemiBold : FontWeights.Normal;
      }
      foreach (var x in repairs) {
        string busy, err; m.Fixing.TryGetValue(x.Item1.FixId, out busy); m.FixErrors.TryGetValue(x.Item1.FixId, out err);
        x.Item2.IsEnabled = busy == null; x.Item3.Text = busy ?? err ?? ""; x.Item3.Foreground = Pal.B(busy != null ? Pal.Muted : Pal.Rose); x.Item3.Visibility = x.Item3.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
      }
      if (now != null && m.Flow != null) now.Text = m.Flow.Now.Length > 0 && !m.Flow.Now.EndsWith(".") ? m.Flow.Now + "…" : m.Flow.Now;
    }

    StackPanel StageList() {
      var p = new StackPanel(); stages.Clear();
      foreach (Stage s in m.Flow.Stages) {
        var g = new Glyph(); TextBlock t = Ui.Text(s.Text, 15, Pal.Text); t.VerticalAlignment = VerticalAlignment.Center;
        var row = new Grid { Margin = new Thickness(0, 4, 0, 4) };
        row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(36) }); row.ColumnDefinitions.Add(new ColumnDefinition());
        g.HorizontalAlignment = HorizontalAlignment.Left; Grid.SetColumn(t, 1); row.Children.Add(g); row.Children.Add(t);
        p.Children.Add(row); stages.Add(Tuple.Create(s, g, t));
      }
      return p;
    }

    void Build() {
      stages.Clear(); now = saved = null; repairs.Clear();
      switch (m.Phase) {
        case Phase.Launching: {
          now = Ui.Text("", 14, Pal.Muted); now.MinHeight = 40; now.Margin = new Thickness(0, 10, 0, 6);
          StackPanel p = Ui.Stack(Ui.M(Ui.Head("Getting the evening ready", 23), 0, 0, 0, 12), Card(StageList()), now);
          if (m.Set.Hints) { p.Children.Add(Ui.M(Ui.Head("While you wait", 16), 0, 4, 0, 6)); p.Children.Add(Card(HelpPage.Tips(m.Report != null && m.Report.LargePicture, m.Set.Hotkey))); }
          Set(p, Ui.Btn("Cancel", null, m.Cancel));
          break;
        }
        case Phase.Playing: {
          bool over = m.Flow.Game.Over, again = m.Flow.Game.Evenings > 1;
          var b = new List<Button> { Ui.Btn("Show the game", "Main", m.ShowGame) };
          if (over) b.Add(Ui.Btn("Close the game", null, m.EndGame));
          Set(Ui.Stack(Ui.M(Ui.Head(over ? "The evening is over" : again ? "Another evening has begun" : "The evening is under way", 23), 0, 0, 0, 10),
            Ui.Text(over ? "The game shows its own menu: read the script, play again or leave. If it stays on the red curtain after “Replay”, close the game and start again from here."
              : "Grace and Trip are waiting in the game window. This launcher comes back when you close the game.", 15, Pal.Muted)), b.ToArray());
          break;
        }
        case Phase.Blocked: {
          if (m.Asks.Count > 0) { Ask(); break; }
          Readiness r = Readiness.For(m.Set.Mode, m.Report);
          var list = new StackPanel();
          foreach (string why in r.Reasons) {
            var row = new Grid { Margin = new Thickness(0, 4, 0, 4) };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(36) }); row.ColumnDefinitions.Add(new ColumnDefinition());
            var g = new Glyph { Kind = "fail", HorizontalAlignment = HorizontalAlignment.Left }; TextBlock t = Ui.Text(char.ToUpper(why[0]) + why.Substring(1) + ".", 15, Pal.Text);
            t.VerticalAlignment = VerticalAlignment.Center; Grid.SetColumn(t, 1); row.Children.Add(g); row.Children.Add(t); list.Children.Add(row);
          }
          var b = new List<Button>();
          foreach (Modes x in new[] { Modes.Remaster, Modes.Enhanced, Modes.Classic }) {
            Modes mode = x;
            if ((r.Alternatives & x) != 0) b.Add(Ui.Btn("Play " + LauncherSettings.ModeName(x) + " tonight", b.Count == 0 ? "Main" : null, delegate { m.PlayAs(mode); }));
          }
          b.Add(Ui.Btn("Fix it", b.Count == 0 ? "Main" : null, delegate { m.Dismiss(); go("status"); }));
          b.Add(Ui.Btn("Back", null, m.Dismiss));
          Set(Ui.Stack(Ui.M(Ui.Head(LauncherSettings.ModeName(m.Set.Mode) + " can't start yet", 23), 0, 0, 0, 12), Card(list),
            Ui.M(Ui.Text(r.Alternatives != Modes.None ? "You can fix this now, or spend tonight with the version that works." : "This has to be fixed before the game can start.", 15, Pal.Muted), 0, 12, 0, 0)), b.ToArray());
          break;
        }
        case Phase.Problem: {
          LaunchResult r = m.Result; var b = new List<Button>();
          bool begun = m.Flow.Stages.Any(delegate(Stage x) { return x.State != StageState.Todo; });
          if (r.OfferClose) b.Add(Ui.Btn("Show the game", "Main", m.ShowGame));
          if (r.Retry) b.Add(Ui.Btn("Try again", b.Count == 0 ? "Main" : null, delegate { m.Phase = Phase.Idle; m.Play(r.KillFirst); }));
          if (r.OfferClassic) b.Add(Ui.Btn("Play Classic tonight", null, delegate { m.PlayAs(Modes.Classic); }));
          if (r.OfferStatus) b.Add(Ui.Btn("Open the checklist", null, delegate { m.Dismiss(); go("status"); }));
          b.Add(Ui.Btn(r.KillFirst ? "Close the game" : "Back", null, delegate { if (r.KillFirst) m.CloseGame(); else m.Dismiss(); }));
          Set(Ui.Stack(Ui.M(Ui.Head(r.Title, 23), 0, 0, 0, 8), Ui.M(Ui.Text(r.Message, 15, Pal.Text), 0, 0, 0, 14), begun ? Card(StageList()) : new Grid()), b.ToArray());
          break;
        }
        case Phase.Ended: {
          Evening e = m.Result.Evening; var b = new List<Button>();
          b.Add(Ui.Btn("Another evening", "Main", m.Dismiss));
          var card = new StackPanel();
          if (e == null) card.Children.Add(Ui.Text("No script was saved this time. The game only writes one when it is closed normally.", 15, Pal.Text));
          else {
            if (e.Title.Length > 0) card.Children.Add(Ui.M(Lettered(e.Title, 26, FontWeights.Bold), 0, 0, 0, 4));
            if (e.Ending.Length > 0) card.Children.Add(Ui.Text(e.Ending.EndsWith(".") ? e.Ending : e.Ending + ".", 15, Pal.Text));
            if (e.Epilogue.Length > 0) card.Children.Add(Ui.M(Lettered(e.Epilogue, 17, FontWeights.Normal), 0, 12, 0, 0));
            else if (e.Lines > 0 && e.Title.Length == 0) {
              card.Children.Add(Ui.M(Ui.Text("The last word was " + Proper(e.Speaker) + "’s:", 14, Pal.Muted), 0, 0, 0, 2));
              card.Children.Add(Lettered("“" + (e.LastLine.Length > 180 ? e.LastLine.Substring(0, 180).TrimEnd() + "…" : e.LastLine) + "”", 17, FontWeights.Normal));
            }
            var facts = new List<string> { e.When }; facts.AddRange(Facts(e));
            card.Children.Add(Ui.M(Ui.Text(string.Join("  ·  ", facts), 13.5, Pal.Muted), 0, card.Children.Count > 0 ? 14 : 0, 0, 0));
            card.Children.Add(Ui.M(saved = Ui.Text(" ", 13.5, Pal.Muted), 0, 3, 0, 0));
            b.Add(Ui.Btn("Read the script", null, delegate { m.OpenFile(e.File); }));
            b.Add(Ui.Btn("Show in Explorer", null, delegate { string copy; m.ShowFile(m.Kept != null && m.Kept.Files.TryGetValue(System.IO.Path.GetFileName(e.File), out copy) && System.IO.File.Exists(copy) ? copy : e.File); }));
          }
          b.Add(Ui.Btn("All stageplays", null, delegate { m.Dismiss(); go("plays"); }));
          Set(Ui.Stack(Ui.M(Ui.Head("Last evening", 23), 0, 0, 0, 12), Card(card)), b.ToArray());
          break;
        }
      }
    }

    /// <summary>How long it was and how much was said.</summary>
    public static List<string> Facts(Evening e) {
      var l = new List<string>(); if (e.Minutes > 0) { int n = Math.Max(1, (int)Math.Round(e.Minutes)); l.Add(n == 1 ? "one minute" : n + " minutes"); }
      l.Add(e.Lines == 0 ? "nobody said a word" : e.Lines == 1 ? "one line" : e.Lines + " lines"); return l;
    }

    /// <summary>Where the script of the evening lies, or why there is no copy of it.</summary>
    string SavedWhere(Evening e, out bool bad) {
      Kept k = m.Kept; bad = false; string own = Stageplays.Nice(m.Paths.Stageplays);
      if (k == null || m.Keeping || k.Waiting > 0) return "Saving the script…";
      if (!m.Set.Transcripts && !e.Full) return "“Keep transcripts” is switched off, so this is only the old game's own short record.";
      if (k.Error != null) { bad = true; return "Saved in " + own + ", but not in your own folder. " + k.Error; }
      return k.Files.ContainsKey(System.IO.Path.GetFileName(e.File)) ? "Saved, with a copy in " + Stageplays.Nice(k.Dir) + "." : "Saved in " + own + ".";
    }

    /// <summary>What cannot work tonight, and what the player can do about it. Every button is a decision; nothing is changed without one.</summary>
    void Ask() {
      var p = new StackPanel(); int open = m.Asks.Count(delegate(Trouble t) { return t.Done == null; }); Button first = null;
      p.Children.Add(Ui.M(Ui.Head(m.GoingOn ? "Here we go" : m.Asks.Count == 1 ? "One thing to decide" : "A few things to decide", 23), 0, 0, 0, 4));
      p.Children.Add(Ui.M(Ui.Text(m.GoingOn ? "Checking once more…" : "Nothing is changed unless you choose it.", 14.5, Pal.Muted), 0, 0, 0, 12));
      foreach (Trouble x in m.Asks) {
        Trouble t = x; bool done = t.Done != null;
        var g = new Grid(); g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(36) }); g.ColumnDefinitions.Add(new ColumnDefinition());
        g.Children.Add(new Glyph { Kind = done ? "ok" : "warn", HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Top, Margin = new Thickness(0, 1, 0, 0) });
        StackPanel right = Ui.Stack(Ui.Head(done ? t.Done : t.Title, 17)); Grid.SetColumn(right, 1); g.Children.Add(right);
        if (!done) {
          right.Children.Add(Ui.M(Ui.Text(t.Why, 14.5, Pal.Text), 0, 3, 0, 10));
          var row = new WrapPanel { Margin = new Thickness(0, 0, -10, -8) };
          foreach (Offer y in t.Offers) { Offer o = y; Button b = Ui.Btn(o.Label, o == t.Offers[0] ? "Main" : null, delegate { m.Choose(t, o); }); if (first == null) first = b; row.Children.Add(Ui.M(b, 0, 0, 10, 8)); }
          if (t.FixId != null) {
            Button b = Ui.Btn(t.FixLabel, t.Offers.Count == 0 ? "Main" : null, delegate { m.Repair(t); }); if (first == null) first = b; row.Children.Add(Ui.M(b, 0, 0, 10, 8));
            TextBlock says = Ui.Text("", 13.5, Pal.Muted); says.Margin = new Thickness(0, 10, 0, 0); repairs.Add(Tuple.Create(t, b, says)); right.Children.Add(row); right.Children.Add(says);
          } else right.Children.Add(row);
        }
        p.Children.Add(Ui.M(Card(g), 0, 0, 0, 10));
      }
      var foot = new List<Button>(); 
      if (!m.GoingOn && open == m.Asks.Count) foot.Add(Ui.Btn("Try again", null, delegate { m.Phase = Phase.Idle; m.Play(false); }));
      foot.Add(Ui.Btn("Back", null, m.Dismiss));
      Set(p, foot.ToArray());
      if (first != null) First = first;
    }

    static TextBlock Lettered(string s, double size, FontWeight w) { TextBlock t = Ui.Text(s, size, Pal.Accent); t.FontFamily = Pal.Heads; t.FontWeight = w; return t; }
    static string Proper(string s) { return s.Length < 2 ? s : s.Substring(0, 1) + s.Substring(1).ToLowerInvariant(); }
  }
}
