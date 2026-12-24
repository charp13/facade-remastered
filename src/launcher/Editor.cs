using System;
using System.Collections.Generic;
using System.Linq;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace FacadeLauncher {
  /// <summary>
  /// "Characters and prompts": the player's own scripts, the editor for their parts, and a look at everything a model gets. The default is
  /// only shown; whoever starts typing in it is offered a copy. "Look inside" shows what the models read next evening, and what they read in
  /// the last one: a record to read, never sent again. Texts are saved as they are typed (AppModel.SaveSoon, ScriptBook.Flush).
  /// </summary>
  public sealed class ScriptPage : Grid {
    // groups of the list on the left; unknown parts of a later version go to the last one
    static readonly string[] Heads = { "The two of them", "The evening", "Set by the game" };
    static readonly string[][] Order = { new[] { "trip", "grace", "past" }, new[] { "wishes", "setting", "rules", "rules_local", "drama" }, new[] { "tonight", "format", "drama_setting", "drama_stage" } };

    readonly AppModel m; ScriptBook Book { get { return m.Book; } }
    readonly ComboBox which = Ui.Combo("Script");
    readonly Button fresh, rename, delete, nameOk, copyMine, undo, copyText, spoil;
    readonly TextBox name = new TextBox();
    readonly StackPanel barChoose, barName, barDelete; readonly TextBlock sure = Ui.Text("", 14, Pal.Text), nameNote = Ui.Text("", 13, Pal.Rose);
    readonly Segs view, time, whose;
    readonly Grid edit = new Grid(), gets = new Grid();
    readonly StackPanel parts = new StackPanel(), blocks = new StackPanel();
    readonly Dictionary<string, RadioButton> entries = new Dictionary<string, RadioButton>(); readonly Dictionary<string, FrameworkElement> marks = new Dictionary<string, FrameworkElement>();
    readonly TextBlock head = Ui.Head("", 16), about = Ui.Text("", 13.5, Pal.Muted), count = Ui.Text("", 13, Pal.Muted), offerText = Ui.Text("", 13.5, Pal.Text), sent = Ui.Text("", 13.5, Pal.Muted), zero = Ui.Text("Every evening starts from zero. Nothing from an earlier evening is sent to the models; only the names of the last stories and endings are remembered, so that the next evening is different.", 13.5, Pal.Text), missing = Ui.Text("", 14, Pal.Muted);
    readonly Box offer; readonly TextBox text = new TextBox(); readonly ScrollViewer list;
    string part = "trip", shown = "", listed = "", blocksOf = "", typed = "", undoText; bool filling, record, drama, secrets;

    public ScriptPage(AppModel model) {
      m = model;
      // ---- which script
      which.MinWidth = 210; which.Tag = 330.0; which.SelectionChanged += delegate { if (!filling && which.SelectedItem != null) Choose(((Option)which.SelectedItem).Id); };
      fresh = Ui.Btn("New", null, delegate { New(); }); rename = Ui.Btn("Rename", null, delegate { Naming(true); }); delete = Ui.Btn("Delete", null, delegate { Bar(barDelete); });
      fresh.ToolTip = "A copy of the script on the left, for you to change."; 
      barChoose = Ui.Row(which, Ui.M(fresh, 8, 0, 0, 0), Ui.M(rename, 8, 0, 0, 0), Ui.M(delete, 8, 0, 0, 0));
      name.Width = 250; name.MaxLength = 60; AutomationProperties.SetName(name, "Name of the script"); nameNote.Margin = new Thickness(2, 5, 0, 0);
      name.KeyDown += delegate(object s, KeyEventArgs e) { if (e.Key == Key.Enter) { Named(); e.Handled = true; } else if (e.Key == Key.Escape) { Bar(barChoose); e.Handled = true; } };
      nameOk = Ui.Btn("Save the name", "Main", Named);
      barName = Ui.Stack(Ui.Row(name, Ui.M(nameOk, 8, 0, 0, 0), Ui.M(Ui.Btn("Cancel", null, delegate { Bar(barChoose); }), 8, 0, 0, 0)), nameNote);
      sure.VerticalAlignment = VerticalAlignment.Center;
      barDelete = Ui.Row(sure, Ui.M(Ui.Btn("Keep it", "Main", delegate { Bar(barChoose); }), 14, 0, 0, 0), Ui.M(Ui.Btn("Delete", null, Remove), 8, 0, 0, 0));
      var bars = new Grid { MinHeight = 38, Margin = new Thickness(0, 0, 0, 12) }; bars.Children.Add(barChoose); bars.Children.Add(barName); bars.Children.Add(barDelete);
      view = new Segs("View", delegate(string id) { Leave(); record = false; edit.Visibility = id == "edit" ? Visibility.Visible : Visibility.Collapsed; gets.Visibility = id == "edit" ? Visibility.Collapsed : Visibility.Visible; blocksOf = ""; Update(); }, "edit", "Texts", "gets", "Look inside");
      view.Value = "edit"; view.VerticalAlignment = VerticalAlignment.Top; view.HorizontalAlignment = HorizontalAlignment.Right;

      // ---- the editor
      list = new ScrollViewer { Content = parts, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
      text.SetResourceReference(StyleProperty, "Paper"); text.MaxLength = ScriptBook.Max;
      text.TextChanged += delegate { if (!filling) Typed(); };
      text.PreviewTextInput += delegate(object s, TextCompositionEventArgs e) { if (text.IsReadOnly && e.Text.Length > 0 && e.Text[0] >= ' ') { typed = e.Text; Offer(true); e.Handled = true; } };
      text.PreviewKeyDown += delegate(object s, KeyEventArgs e) {
        if (!text.IsReadOnly) return;
        bool ctrl = (Keyboard.Modifiers & ModifierKeys.Control) != 0;
        if (e.Key == Key.Back || e.Key == Key.Delete || e.Key == Key.Enter || ctrl && (e.Key == Key.V || e.Key == Key.X)) { typed = ""; Offer(true); }
      };
      copyMine = Ui.Btn("Make my own copy", "Main", delegate { Mine(); });
      var g = new Grid(); g.ColumnDefinitions.Add(new ColumnDefinition()); g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      offerText.VerticalAlignment = VerticalAlignment.Center; Grid.SetColumn(copyMine, 1); g.Children.Add(offerText); g.Children.Add(copyMine); copyMine.Margin = new Thickness(12, 0, 0, 0);
      offer = Ui.Panel(Ui.M(g, 14, 8, 10, 9)); offer.Margin = new Thickness(0, 0, 0, 9);
      undo = Ui.Btn("Back to default", "Link", delegate { Default(); }); undo.VerticalAlignment = VerticalAlignment.Top; undo.Margin = new Thickness(12, 0, -4, 0);
      var foot = new Grid { Margin = new Thickness(2, 5, 0, 14), MinHeight = 27 }; foot.ColumnDefinitions.Add(new ColumnDefinition()); foot.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      Grid.SetColumn(undo, 1); count.Margin = new Thickness(0, 4, 0, 0); foot.Children.Add(count); foot.Children.Add(undo);
      var paper = new Grid();
      foreach (GridLength h in new[] { GridLength.Auto, GridLength.Auto, GridLength.Auto, new GridLength(1, GridUnitType.Star), GridLength.Auto }) paper.RowDefinitions.Add(new RowDefinition { Height = h });
      about.Margin = new Thickness(0, 1, 0, 9); int n = 0; foreach (FrameworkElement x in new FrameworkElement[] { head, about, offer, text, foot }) { SetRow(x, n++); paper.Children.Add(x); }
      edit.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(188) }); edit.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(18) }); edit.ColumnDefinitions.Add(new ColumnDefinition());
      ScrollViewer room = Tall(paper, 330); paper.Margin = parts.Margin = new Thickness(4, 0, 4, 0); room.Margin = list.Margin = new Thickness(-4, 0, -4, 0);      // room for the blue ring of the keyboard focus
      SetColumn(room, 2); edit.Children.Add(list); edit.Children.Add(room);

      // ---- look inside
      time = new Segs("From", delegate(string id) { record = id == "last"; blocksOf = ""; Update(); }, "tonight", "Next evening", "last", "Last evening (only for you to read)");
      whose = new Segs("For", delegate(string id) { drama = id == "drama"; blocksOf = ""; Update(); }, "writer", "The writer", "drama", "The drama manager");
      copyText = Ui.Btn("Copy", null, delegate { Copy(); }); copyText.HorizontalAlignment = HorizontalAlignment.Right;
      spoil = Ui.Btn("Show the secrets of this story anyway", "Link", delegate { secrets = true; blocksOf = ""; Update(); }); spoil.HorizontalAlignment = HorizontalAlignment.Left; spoil.Margin = new Thickness(-3, 0, 0, 0);
      var top = new Grid(); top.ColumnDefinitions.Add(new ColumnDefinition()); top.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      var choose = new WrapPanel(); choose.Children.Add(Ui.M(time, 0, 0, 16, 6)); choose.Children.Add(Ui.M(whose, 0, 0, 0, 6)); SetColumn(copyText, 1); copyText.VerticalAlignment = VerticalAlignment.Top; top.Children.Add(choose); top.Children.Add(copyText);
      sent.Margin = new Thickness(0, 2, 0, 4); zero.Margin = new Thickness(0, 0, 0, 9); blocks.Margin = new Thickness(0, 4, 8, 20);
      var dock = new DockPanel(); foreach (FrameworkElement x in new FrameworkElement[] { zero, top, sent, spoil }) { DockPanel.SetDock(x, Dock.Top); dock.Children.Add(x); }
      dock.Children.Add(Ui.Scroll(blocks)); gets.Children.Add(dock); gets.Visibility = Visibility.Collapsed;

      RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto }); RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto }); RowDefinitions.Add(new RowDefinition());
      SetRow(edit, 2); SetRow(gets, 2); SetRow(missing, 2);
      Children.Add(bars); Children.Add(view); Children.Add(edit); Children.Add(gets); Children.Add(missing);
      SizeChanged += delegate { bool narrow = ActualWidth < 690;        // the smallest window: one below the other
        edit.ColumnDefinitions[0].Width = new GridLength(narrow ? 138 : 188); which.MinWidth = narrow ? 150 : 210; which.MaxWidth = narrow ? 230 : 262;
        SetRow(view, narrow ? 1 : 0); view.HorizontalAlignment = narrow ? HorizontalAlignment.Left : HorizontalAlignment.Right; view.Margin = new Thickness(0, 0, 0, narrow ? 12 : 0);
        sure.MaxWidth = Math.Max(120, ActualWidth - 200); };
      Bar(barChoose);
      IsVisibleChanged += delegate { if (!IsVisible) Leave(); };
    }

    /// <summary>Fills the room there is, and scrolls when that is less than it needs.</summary>
    static ScrollViewer Tall(FrameworkElement e, double least) {
      var s = new ScrollViewer { Content = e, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
      s.SizeChanged += delegate { e.Height = Math.Max(least, s.ActualHeight); };
      return s;
    }

    bool Small { get { return m.Set.WriterId.StartsWith("local:"); } }
    Script Now { get { return Book.Find(m.Set.Script); } }
    bool Mine_ { get { return Now != null && !Now.Broken; } }
    PromptPart Part { get { return Book.Part(part, Small); } }

    // for tests and review images; Time: "tonight" = next evening, "last" = the record
    public TextBox Text { get { return text; } }
    public ComboBox Which { get { return which; } }
    public Segs View { get { return view; } }
    public Segs Time { get { return time; } }
    public Segs Whose { get { return whose; } }
    public void Open(string id) { Go(id); Update(); }
    public Button Undo { get { return undo; } }
    public Button DeleteButton { get { return delete; } }
    public Button Spoil { get { return spoil; } }
    public Box OfferBox { get { return offer; } }
    public string Shown { get { return string.Join("\n", blocks.Children.OfType<FrameworkElement>().Select(delegate(FrameworkElement x) { return x.Tag as string; }).ToArray()); } }

    // ---------------------------------------------------------------- scripts

    void Bar(StackPanel b) {
      foreach (StackPanel x in new[] { barChoose, barName, barDelete }) x.Visibility = x == b ? Visibility.Visible : Visibility.Collapsed;
      if (b == barDelete) sure.Text = "Delete “" + (Now == null ? m.Set.Script : Now.Name) + "” for good?";
      Note(""); view.Visibility = b == barChoose && Book.Ready ? Visibility.Visible : Visibility.Collapsed;
    }
    void Note(string s) { nameNote.Text = s; nameNote.Visibility = s.Length > 0 ? Visibility.Visible : Visibility.Collapsed; }

    void Choose(string slug) {
      Leave(); m.Set.Script = slug; m.Save(); Bar(barChoose); Update();
    }

    public void New() {
      Leave(); Script s = Book.Create(Now == null || Now.Broken ? "My version" : Now.Name, Now);
      m.Set.Script = s.Slug; m.Save(); Update(); Naming(true);
    }

    /// <summary>The first change in the default: a copy with this change in it, and the caret where it was.</summary>
    public void Mine() {
      int at = text.SelectionStart, cut = text.SelectionLength; string t = typed; typed = "";
      New(); Bar(barChoose);
      if (part.Length == 0 || text.IsReadOnly) return;
      text.Select(Math.Min(at, text.Text.Length), Math.Min(cut, text.Text.Length - Math.Min(at, text.Text.Length)));
      if (t.Length > 0) { text.SelectedText = t; text.Select(at + t.Length, 0); }
      if (!m.Demo) text.Focus();
    }

    void Naming(bool on) { Bar(barName); name.Text = Now == null ? "" : Now.Name; if (!m.Demo && IsVisible) { Dispatcher.BeginInvoke(new Action(delegate { name.Focus(); name.SelectAll(); }), System.Windows.Threading.DispatcherPriority.Input); } }
    void Named() {
      Script s = Now; if (s == null) { Bar(barChoose); return; }
      string no = s.Name == name.Text.Trim() ? null : Book.Rename(s, name.Text);
      Note(no ?? ""); if (no != null) return;
      Bar(barChoose); m.Raise(); Update();
    }
    public string Rename(string to) { Naming(true); name.Text = to; Named(); return nameNote.Text; }

    public void Remove() {
      Script s = Now; string no = s == null ? null : Book.Delete(s);
      if (no == null) { m.Set.Script = ""; m.Save(); }
      Bar(barChoose); m.Raise(); Update();
    }

    // ---------------------------------------------------------------- one text

    void Go(string id) { if (id == part) return; Leave(); part = id; }
    /// <summary>What was typed is written before anything else is shown.</summary>
    void Leave() { undoText = null; typed = ""; m.SaveNow(); }

    void Typed() {
      if (!Mine_ || Part == null) return;
      Book.Write(Now, Part, text.Text); undoText = null; Below(); m.SaveSoon(false);
    }

    /// <summary>"Back to default" for this text, and back again as long as nothing else happened.</summary>
    void Default() {
      PromptPart p = Part; if (!Mine_ || p == null) return;
      string keep = undoText; undoText = keep == null ? ScriptBook.Text(Now, p) : null;
      Book.Write(Now, p, keep ?? p.Text); shown = ""; Update(); m.SaveSoon(false);
    }

    void Offer(bool urgent) {
      offer.Edge = Pal.B(urgent ? Pal.Accent : Pal.Edge);
      if (urgent) offerText.Text = "The default can't be changed. Make a copy, and your change goes in there.";
    }

    void Below() {
      PromptPart p = Part; Script s = Now; if (p == null) return;
      int n = Prompts.Clean(text.Text).Length, all = Small ? Book.Length(s, true) : 0;
      string c = n == 0 ? "Empty" : n.ToString("N0", System.Globalization.CultureInfo.InvariantCulture) + (n == 1 ? " character" : " characters"), warn = "";
      if (!p.Fixed && n >= ScriptBook.Max) warn = "This is as long as a text can be.";
      else if (!p.Fixed && Small && Mine_ && p.Id != "drama") warn = n > ScriptBook.LongHere ? "Long for a model on this PC: it may lose the thread." : all > ScriptBook.AllLongHere ? "All texts together are long for a model on this PC." : "";
      count.Text = c + (p.Fixed ? "" : " of " + ScriptBook.Max.ToString("N0", System.Globalization.CultureInfo.InvariantCulture)) + (warn.Length > 0 ? ". " + warn : "");
      count.Foreground = Pal.B(warn.Length > 0 ? Pal.Amber : Pal.Muted);
      bool changed = ScriptBook.Changed(s, p.Id);
      undo.Visibility = !p.Fixed && (changed || undoText != null) ? Visibility.Visible : Visibility.Collapsed;
      undo.Content = undoText != null ? "Bring my text back" : "Back to default"; AutomationProperties.SetName(undo, (string)undo.Content);
      foreach (var kv in marks) kv.Value.Visibility = ScriptBook.Changed(s, kv.Key) ? Visibility.Visible : Visibility.Collapsed;
    }

    /// <summary>The list on the left: which parts there are depends on the kind of writer.</summary>
    void Entries() {
      List<PromptPart> all = Book.Of(false, Small).Concat(Book.Drama).GroupBy(delegate(PromptPart x) { return x.Id; }).Select(delegate(IGrouping<string, PromptPart> x) { return x.First(); }).ToList();
      string key = string.Join("|", all.Select(delegate(PromptPart x) { return x.Id + x.Title + x.Fixed; }).ToArray());
      if (key != listed) {
        listed = key; parts.Children.Clear(); entries.Clear(); marks.Clear();
        for (int i = 0; i < Heads.Length; i++) {
          List<PromptPart> here = Order[i].Select(delegate(string id) { return all.FirstOrDefault(delegate(PromptPart x) { return x.Id == id; }); }).Where(delegate(PromptPart x) { return x != null; }).ToList();
          if (i == Heads.Length - 1) here.AddRange(all.Where(delegate(PromptPart x) { return !Order.Any(delegate(string[] o) { return o.Contains(x.Id); }); }));
          if (here.Count == 0) continue;
          TextBlock h = Ui.Text(Heads[i], 12.5, Pal.Muted); h.Margin = new Thickness(12, i == 0 ? 0 : 9, 0, 3); parts.Children.Add(h);
          foreach (PromptPart x in here) {
            string id = x.Id; var t = new TextBlock { Text = x.Title, TextWrapping = TextWrapping.Wrap }; var dot = new System.Windows.Shapes.Ellipse { Width = 7, Height = 7, Fill = Pal.B(Pal.Accent), ToolTip = "You changed this one.", VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(7, 1, 0, 0) };
            var g = new DockPanel(); DockPanel.SetDock(dot, Dock.Right); g.Children.Add(dot); g.Children.Add(t); if (x.Fixed) t.Foreground = Pal.B(Pal.Muted);
            RadioButton r = Ui.Radio(g, "Side", "part" + GetHashCode(), "Text: " + x.Title, delegate { if (!filling) { Go(id); Update(); if (!m.Demo && !text.IsReadOnly) text.Focus(); } });
            entries[id] = r; marks[id] = dot; parts.Children.Add(r);
          }
        }
      }
      if (part == "rules" && !entries.ContainsKey(part)) part = "rules_local"; else if (part == "rules_local" && !entries.ContainsKey(part)) part = "rules";
      if (!entries.ContainsKey(part)) part = entries.ContainsKey("trip") ? "trip" : entries.Keys.FirstOrDefault() ?? "";
      foreach (var kv in entries) kv.Value.IsChecked = kv.Key == part;
    }

    // ---------------------------------------------------------------- look inside

    void Blocks() {
      SentText last = SentText.Last(m.Paths); bool tonight = !record || last == null, any = m.Cards.Any(delegate(StoryCard c) { return c.Id == m.Set.Story; }) || m.Set.Story == "original";
      time.Visibility = last == null ? Visibility.Collapsed : Visibility.Visible; time.Value = tonight ? "tonight" : "last"; whose.Value = drama ? "drama" : "writer";
      string story = tonight && secrets && any ? SentText.Story(m.Paths, m.Set.Story) : null;
      SentText t = tonight ? SentText.Preview(Book, m.Set, story) : last;
      if (tonight && t.Drama.Length == 0 && drama) t.DramaBlocks.Clear();
      List<SentBlock> l = drama ? t.DramaBlocks : t.WriterBlocks;
      sent.Text = l.Count == 0 ? (tonight ? "The story card runs the drama step by step, without AI. So nothing is sent." : "Nothing was sent: no AI ran the drama.")
        : tonight ? "What " + (drama ? t.Drama + " reads each time it thinks about where the evening is going" : t.Writer + " reads before every answer") + ", in this order. The blue parts are filled while you play."
        : "A record of " + (t.Title.Length > 0 ? "“" + t.Title + "”" : "your last evening") + (t.When.Length > 0 ? ", " + t.When : "") + ": what " + (drama ? (t.Drama.Length > 0 ? t.Drama : "the drama manager") : t.Writer) + " read last. It stays on this PC and is never sent again.";
      copyText.Visibility = l.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
      spoil.Visibility = tonight && any && !secrets && l.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
      string key = (tonight ? "t" : "l") + drama + "|" + string.Join("|", l.Select(delegate(SentBlock b) { return b.Id + b.Title + b.Text; }).ToArray());
      if (key == blocksOf) return;
      blocksOf = key; blocks.Children.Clear(); int n = 0;
      foreach (SentBlock b in l) {
        TextBlock no = Ui.Head((++n) + ".", 14), h = Ui.Head(b.Title, 14); no.Foreground = Pal.B(Pal.Muted); no.Margin = new Thickness(0, 0, 7, 0); h.Foreground = Pal.B(b.Later ? Pal.Blue : Pal.Accent);
        FrameworkElement words;
        if (b.Later) { TextBlock e = Ui.Text(b.Text, 13.5, Pal.Muted); e.FontStyle = FontStyles.Italic; words = e; }
        else { var e = new TextBox { Text = b.Text.Replace("\n", "\r\n") }; e.SetResourceReference(StyleProperty, "Plain"); AutomationProperties.SetName(e, b.Title); words = e; }
        TextBlock soon = Ui.Text("filled while you play", 12.5, Pal.Muted); soon.Margin = new Thickness(10, 0, 0, 0); soon.VerticalAlignment = VerticalAlignment.Center; soon.Visibility = b.Later ? Visibility.Visible : Visibility.Collapsed;
        StackPanel s = Ui.Stack(Ui.M(Ui.Row(no, h, soon), 0, 0, 0, 4), words); s.Margin = new Thickness(14, 9, 12, 11);
        Box p = Ui.Panel(s); p.Margin = new Thickness(0, 0, 0, 8); p.Tag = b.Id; if (b.Later) p.Fill = Pal.B(Pal.Bg); blocks.Children.Add(p);
      }
    }

    void Copy() {
      SentText last = SentText.Last(m.Paths); bool tonight = !record || last == null;
      try { Clipboard.SetText((tonight ? SentText.Preview(Book, m.Set, secrets ? SentText.Story(m.Paths, m.Set.Story) : null) : last).Copy(drama)); copyText.Content = "Copied"; } catch (Exception) { copyText.Content = "Try again"; }
      var t = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(1.6) }; t.Tick += delegate { t.Stop(); copyText.Content = "Copy"; }; t.Start();
    }

    // ---------------------------------------------------------------- everything

    string lastStory = "";
    public void Update() {
      filling = true;
      if (lastStory != m.Set.Story) { lastStory = m.Set.Story; secrets = false; }
      Script s = Now; bool ready = Book.Ready;
      Ui.Fill(which, Book.Options(m.Set.Script), m.Set.Script); which.ToolTip = s == null ? null : s.Name;       // a long name is cut in the box
      rename.IsEnabled = Mine_; delete.IsEnabled = m.Set.Script.Length > 0;
      if (barDelete.Visibility == Visibility.Visible && m.Set.Script.Length == 0) Bar(barChoose);
      bool showing = gets.Visibility == Visibility.Visible; view.Value = showing ? "gets" : "edit";
      view.Visibility = barChoose.Visibility == Visibility.Visible && ready ? Visibility.Visible : Visibility.Collapsed; missing.Visibility = ready ? Visibility.Collapsed : Visibility.Visible;
      missing.Text = "The texts of the installed AI helper cannot be read. Under Status, install the AI helper again.";
      if (!ready) { edit.Visibility = gets.Visibility = Visibility.Collapsed; filling = false; return; }
      if (!showing) edit.Visibility = Visibility.Visible;
      if (showing) { Blocks(); filling = false; return; }

      Entries(); PromptPart p = Part;
      if (p != null) {
        head.Text = p.Title; head.Foreground = Pal.B(p.Fixed ? Pal.Muted : Pal.Text);
        about.Text = p.About + (p.Fixed ? " It can't be changed." : p.Id == "rules" || p.Id == "rules_local" ? " Three lines always come back: the short typing line, only this room, no slurs or explicit sex." : p.Id == "wishes" ? " The writer and the drama manager both read it." : p.Id == "trip" || p.Id == "grace" || p.Id == "past" ? " The drama manager reads your version too." : "");
        string want = ScriptBook.Text(s, p), key = m.Set.Script + "|" + p.Id + "|" + Small;
        if (key != shown || Prompts.Clean(text.Text) != want) {
          bool same = key == shown; int at = text.CaretIndex; shown = key;
          text.Text = want.Replace("\n", "\r\n"); if (same) text.CaretIndex = Math.Min(at, text.Text.Length); else { text.CaretIndex = 0; text.ScrollToHome(); }
        }
        text.IsReadOnly = p.Fixed || !Mine_; text.Foreground = Pal.B(p.Fixed ? Pal.Muted : Pal.Text); AutomationProperties.SetName(text, p.Title);
        offer.Visibility = !p.Fixed && !Mine_ ? Visibility.Visible : Visibility.Collapsed;
        if (typed.Length == 0) { Offer(false); offerText.Text = s != null && s.Broken ? "This file cannot be read, so the game uses the default. The file is left alone." : m.Set.Script.Length > 0 && s == null ? "This script is not there any more. The game uses the default." : "This is the default. To change it, make your own copy."; }
        Below();
      }
      filling = false;
    }
  }

  /// <summary>"Characters" on the first page: which script tonight, and the way to the editor.</summary>
  public sealed class ScriptPicker : StackPanel {
    readonly AppModel m; readonly TextBlock note = Ui.Text("", 13.5, Pal.Muted); readonly Button edit; bool filling;
    public readonly ComboBox Box = Ui.Combo("Characters");
    public ScriptPicker(AppModel model, Action<string> go) {
      m = model; Box.Tag = 350.0;
      Box.SelectionChanged += delegate { if (filling || Box.SelectedItem == null) return; m.Set.Script = ((Option)Box.SelectedItem).Id; m.Save(); Update(); };
      edit = Ui.Btn("Edit", null, delegate { go("settings:characters"); }); edit.MinWidth = 78; edit.Margin = new Thickness(8, 0, 0, 0); AutomationProperties.SetName(edit, "See and change what the AI is told");
      var g = new Grid(); g.ColumnDefinitions.Add(new ColumnDefinition()); g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto }); Grid.SetColumn(edit, 1); g.Children.Add(Box); g.Children.Add(edit);
      note.Margin = new Thickness(2, 5, 0, 0); note.MinHeight = 19; Children.Add(g); Children.Add(note);
    }
    public Button EditButton { get { return edit; } }
    public void Update() {
      filling = true; bool on = m.Set.Mode == Modes.Remaster;
      Ui.Fill(Box, m.Book.Options(m.Set.Script), m.Set.Script); Box.IsEnabled = on; Script s = m.Book.Find(m.Set.Script); Box.ToolTip = s == null ? null : s.Name;
      var o = Box.SelectedItem as Option; note.Text = !on ? "Only Remastered can change them." : o == null ? "" : o.Note;
      filling = false;
    }
  }
}
