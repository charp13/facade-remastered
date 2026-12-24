using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using FacadeLauncher;

namespace FacadeSetup {
  /// <summary>The progress bar.</summary>
  public sealed class Bar : FrameworkElement {
    double v; public double Value { get { return v; } set { value = Math.Max(0, Math.Min(1, value)); if (Math.Abs(value - v) > 0.0005) { v = value; InvalidateVisual(); AutomationProperties.SetName(this, Math.Round(v * 100) + " percent"); } } }
    public Bar() { Height = 10; }
    protected override void OnRender(DrawingContext d) {
      double w = ActualWidth, h = ActualHeight, r = h / 2; if (w < 4) return;
      d.DrawRoundedRectangle(Pal.B(Pal.Raised), null, new Rect(0, 0, w, h), r, r); if (v > 0) d.DrawRoundedRectangle(Pal.B(Pal.Accent), null, new Rect(0, 0, Math.Max(h, w * v), h), r, r);
    }
  }

  public static class Folder {
    [ComImport, Guid("DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7")] class Dialog { }
    [ComImport, Guid("42f85136-db7e-439c-85f1-e4075d135fc8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IFileDialog {
      [PreserveSig] int Show(IntPtr owner); void SetFileTypes(uint n, IntPtr t); void SetFileTypeIndex(uint i); void GetFileTypeIndex(out uint i); void Advise(IntPtr e, out uint c); void Unadvise(uint c);
      void SetOptions(uint o); void GetOptions(out uint o); void SetDefaultFolder(IShellItem i); void SetFolder(IShellItem i); void GetFolder(out IShellItem i); void GetCurrentSelection(out IShellItem i);
      void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string s); void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string s); void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string s); void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string s); void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string s); void GetResult(out IShellItem i);
    }
    [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellItem { void BindToHandler(IntPtr b, ref Guid h, ref Guid i, out IntPtr p); void GetParent(out IShellItem i); void GetDisplayName(uint kind, [MarshalAs(UnmanagedType.LPWStr)] out string s); }
    /// <summary>Windows' own folder window; null when cancelled.</summary>
    public static string Answer;       // tests: --pick DIR
    public static string Ask(Window owner, string title) {
      if (Answer != null) return Answer;
      var d = (IFileDialog)new Dialog(); d.SetOptions(0x20 | 0x40 | 0x800); d.SetTitle(title);       // folders only, real folders, must exist
      if (d.Show(owner == null ? IntPtr.Zero : new WindowInteropHelper(owner).Handle) != 0) return null;
      IShellItem i; d.GetResult(out i); string s; i.GetDisplayName(0x80058000, out s); return s;
    }
  }

  public sealed class SetupWindow : Window {
    public readonly Wizard W;
    public static void LoadTheme(Application a) { using (var r = new StringReader(Res.Text("theme.xaml").Replace("assembly=Facade Remastered\"", "assembly=" + Assembly.GetExecutingAssembly().GetName().Name + "\""))) using (var x = System.Xml.XmlReader.Create(r)) a.Resources.MergedDictionaries.Add((ResourceDictionary)XamlReader.Load(x)); }

    public const string Name_ = "Mod Setup (fan mod)"; public static bool OutOfSight;      // tests
    SetupWindow() {
      Title = Name_; Background = Pal.B(Pal.Bg); TaskbarItemInfo = new System.Windows.Shell.TaskbarItemInfo();
      using (Stream s = Res.Open("app.ico")) { var ms = new MemoryStream(); s.CopyTo(ms); ms.Position = 0; Icon = BitmapDecoder.Create(ms, BitmapCreateOptions.None, BitmapCacheOption.OnLoad).Frames[0]; }
      Rect wa = SystemParameters.WorkArea; Width = Math.Min(760, wa.Width); Height = Math.Min(740, wa.Height); MinWidth = Math.Min(600, wa.Width); MinHeight = Math.Min(480, wa.Height);
      WindowStartupLocation = WindowStartupLocation.CenterScreen; if (OutOfSight) { WindowStartupLocation = WindowStartupLocation.Manual; Left = Top = -32000; ShowActivated = ShowInTaskbar = false; }
      W = new Wizard { Owner = this }; Content = W;
      SourceInitialized += delegate { try { IntPtr h = new WindowInteropHelper(this).Handle; int on = 1, bg = 0x1b1b1b, fg = 0xeaf3f5; Native.DwmSetWindowAttribute(h, 20, ref on, 4); Native.DwmSetWindowAttribute(h, 35, ref bg, 4); Native.DwmSetWindowAttribute(h, 36, ref fg, 4); } catch (Exception) { } };
    }
    /// <summary>installed: the folder to look after, or null. chosen: the player named this folder, so a new installation goes there.</summary>
    public SetupWindow(string installed, bool chosen, bool remove, string add, bool repair, string game, bool plain) : this() {
      W.NoLinks = plain; if (chosen) W.Aim = installed;
      Loaded += delegate { W.Start(installed, remove, add, repair, game); };
      Closing += delegate(object s, System.ComponentModel.CancelEventArgs e) { if (!W.MayClose()) e.Cancel = true; };
      Activated += delegate { W.Back(); };
    }
    /// <summary>Only a message.</summary>
    public SetupWindow(string head, string text) : this() { Loaded += delegate { W.Say(head, text); }; }
  }

  /// <summary>The pages of the installer, one at a time.</summary>
  public sealed class Wizard : Grid {
    public Window Owner; public bool Demo, Typed;            // Demo: made-up data for the review pictures; Typed: with the keyboard focus as in real use
    public GameFolder Game; public Machine Pc = new Machine(); public State Have = new State(); public Place At; public List<string> Want = new List<string>();
    public bool Desktop = true, Agreed, NoLinks; public string Aim, FromBefore = ""; public Installer Work; public List<string> Others = new List<string>();        // Others: more installations on this computer
    readonly DockPanel page = new DockPanel(); CancellationTokenSource cancel; bool chosen;
    public const string GamePage = "https://www.playablstudios.com/facade";

    public Wizard() {
      Background = Pal.B(Pal.Bg); UseLayoutRounding = true;
      System.Windows.Documents.TextElement.SetFontFamily(this, Pal.Ui); System.Windows.Documents.TextElement.SetFontSize(this, 14); System.Windows.Documents.TextElement.SetForeground(this, Pal.B(Pal.Text));
      Children.Add(page);
      // a key that is still held down from the page before must not press the button of the next one
      PreviewKeyDown += delegate(object s, KeyEventArgs e) { if (e.IsRepeat && (e.Key == Key.Enter || e.Key == Key.Space || e.Key == Key.Escape)) e.Handled = true; };
    }

    // ------------------------------------------------------------------------------------------------ layout helpers
    /// <summary>A switch that also tells when it is not a click that moves it: a screen reader, for example.</summary>
    static CheckBox Switch(string text, bool on, Action<bool> change) { CheckBox c = Ui.Toggle(text, on, delegate { }); c.Checked += delegate { change(true); }; c.Unchecked += delegate { change(false); }; return c; }
    static Button B(string text, bool main, Action click) { return Ui.Btn(text, main ? "Main" : null, click); }
    /// <summary>Easy to find, and easy to tell from the others: it takes something away.</summary>
    static Button Away(string text, Action click) { Button b = B(text, false, click); b.Foreground = Pal.B(Pal.Rose); return b; }
    /// <summary>top: room above it. A link has room for its focus frame on the left, so it starts a little further left.</summary>
    static Button Link(string text, double top, Action click) { Button b = Ui.Btn(text, "Link", click); b.HorizontalAlignment = HorizontalAlignment.Left; b.Margin = new Thickness(-5, top, 0, 0); return b; }
    static FrameworkElement Card(FrameworkElement inner) { inner.Margin = new Thickness(16, 13, 16, 14); return new Box { Fill = Pal.B(Pal.Panel), Child = inner }; }
    static TextBlock T(string s) { return Ui.Text(s, 14, Pal.Text); }
    static TextBlock Soft(string s) { return Ui.Text(s, 14, Pal.Muted); }
    static FrameworkElement Row(string glyph, params UIElement[] right) {
      var g = new Grid(); g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(36) }); g.ColumnDefinitions.Add(new ColumnDefinition());
      var m = new Glyph { Kind = glyph, HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Top }; StackPanel s = Ui.Stack(right); SetColumn(s, 1); g.Children.Add(m); g.Children.Add(s); return g;
    }
    FrameworkElement pinned;        // for the next page: stands above the buttons and does not scroll
    string shown = ""; ScrollViewer view; Grid question; WrapPanel foot; bool waiting;
    /// <summary>
    /// The first button is what most people want: Enter presses it from anywhere on the page. Esc presses Back, Cancel, Keep it or Close.
    /// When a page is only drawn again, the keyboard focus and the place in the text stay where they were.
    /// </summary>
    void Show(string head, FrameworkElement content, params Button[] buttons) {
      bool again = head == shown; double at = again && view != null ? view.VerticalOffset : 0; var had = again ? Keyboard.FocusedElement as DependencyObject : null; string focus = had == null ? "" : NameOf(had);
      Answer(); shown = head; waiting = false; page.Children.Clear(); bar = null; now = null; stepRows.Clear();
      List<Button> l = buttons.Where(delegate(Button b) { return b != null; }).ToList();
      foot = new WrapPanel { Margin = new Thickness(28, 14, 18, 14) }; foreach (Button b in l) foot.Children.Add(Ui.M(b, 0, 0, 10, 6));
      TextBlock h = Ui.Head(head, 24); AutomationProperties.SetHeadingLevel(h, AutomationHeadingLevel.Level1);
      StackPanel all = Ui.Stack(Ui.M(h, 0, 0, 0, 12), content); all.Margin = new Thickness(28, 24, 28, 14); view = Ui.Scroll(all); view.Focusable = false;
      // the text comes before the buttons, also for a screen reader and the Tab key
      var g = new Grid(); foreach (GridLength r in new[] { new GridLength(1, GridUnitType.Star), GridLength.Auto, GridLength.Auto, GridLength.Auto }) g.RowDefinitions.Add(new RowDefinition { Height = r });
      var line = new Border { Height = 1, Background = Pal.B(Pal.Edge) }; Grid.SetRow(line, 1); Grid.SetRow(foot, 3); g.Children.Add(view); g.Children.Add(line);
      if (pinned != null) { pinned.Margin = new Thickness(28, 12, 28, 0); Grid.SetRow(pinned, 2); g.Children.Add(pinned); foot.Margin = new Thickness(28, 10, 18, 14); pinned = null; }
      g.Children.Add(foot); page.Children.Add(g);
      if (again) view.ScrollToVerticalOffset(at);
      Keys(l); if (Demo && !Typed) return;
      Button first = l.FirstOrDefault(delegate(Button b) { return b.IsEnabled && !Harsh(b); }) ?? l.FirstOrDefault(delegate(Button b) { return b.IsEnabled; }); FrameworkElement v = view;
      Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(delegate { if (question != null || view != v) return; FrameworkElement same = focus.Length > 0 ? Find(page, focus) : null; if (same != null) same.Focus(); else if (first != null) first.Focus(); }));
    }
    static readonly string[] Leave = { "Back", "Cancel", "Keep it", "Go on working", "Close" };
    static bool Harsh(Button b) { string t = b.Content as string; return t.StartsWith("Remove") || t == "Stop" || t == "Go on removing"; }
    static void Keys(List<Button> l) {
      if (l.Count > 0 && !Harsh(l[0])) l[0].IsDefault = true;
      Button esc = Leave.Select(delegate(string n) { return l.FirstOrDefault(delegate(Button b) { return (b.Content as string) == n; }); }).FirstOrDefault(delegate(Button b) { return b != null; }); if (esc != null) esc.IsCancel = true;
    }
    static string NameOf(DependencyObject o) { string n = AutomationProperties.GetName(o); var b = o as Button; return n.Length > 0 ? n : b != null ? b.Content as string ?? "" : ""; }
    static FrameworkElement Find(DependencyObject o, string name) {
      for (int i = 0; i < VisualTreeHelper.GetChildrenCount(o); i++) { DependencyObject c = VisualTreeHelper.GetChild(o, i); var f = c as Control; if (f != null && f.Focusable && f.IsEnabled && NameOf(f) == name) return f; FrameworkElement x = Find(c, name); if (x != null) return x; }
      return null;
    }

    /// <summary>A question over the page, which goes on below it.</summary>
    void Ask(string head, string text, string yes, string no, Action then) {
      if (question != null) return; IInputElement before = Keyboard.FocusedElement;
      Button y = B(yes, true, delegate { Answer(); then(); }), n = B(no, false, delegate { Answer(); if (before != null) before.Focus(); });
      StackPanel s = Ui.Stack(Ui.M(Ui.Head(head, 20), 0, 0, 0, 8), T(text), Ui.M(Ui.Row(Ui.M(y, 0, 0, 10, 0), n), 0, 16, 0, 0)); s.Margin = new Thickness(22, 18, 22, 20);
      question = new Grid { Background = new SolidColorBrush(Color.FromArgb(0xb0, 0x12, 0x12, 0x12)) }; question.Children.Add(new Box { Fill = Pal.B(Pal.Panel), Child = s, MaxWidth = 460, Margin = new Thickness(24), VerticalAlignment = VerticalAlignment.Center });
      AutomationProperties.SetName(question, head); System.Windows.Input.KeyboardNavigation.SetTabNavigation(question, KeyboardNavigationMode.Cycle);
      page.IsEnabled = false; foreach (Button b in Buttons()) b.IsCancel = b.IsDefault = false; n.IsCancel = true;
      Children.Add(question); if (!Demo || Typed) Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(delegate { n.Focus(); }));
    }
    void Answer() { if (question == null) return; Children.Remove(question); question = null; page.IsEnabled = true; Keys(Buttons()); }
    List<Button> Buttons() { return foot == null ? new List<Button>() : foot.Children.OfType<Button>().ToList(); }
    /// <summary>An error in the window itself. While the work goes on, it must not be covered.</summary>
    public void Broken(Exception e) { if (cancel == null) try { Say("Something unexpected went wrong", e.GetBaseException().Message.TrimEnd('.') + ". Start this program again; what is done stays done."); } catch (Exception) { } }
    public void Say(string head, string text) { Show(head, T(text), B("Close", true, Close)); }
    static void Open(string what) { try { Process.Start(new ProcessStartInfo(what) { UseShellExecute = true }); } catch (Exception e) { Log.Write("open: " + e.Message); } }
    void Close() { if (Owner != null) Owner.Close(); }

    /// <summary>Goes on in the window when the work is done. An error on the way is shown: otherwise the page would stand still for good.</summary>
    void Then<R>(Task<R> t, Action<Task<R>> go) { t.ContinueWith(delegate(Task<R> x) { try { go(x); } catch (Exception e) { Log.Write("ui: " + e); cancel = null; Broken(e); } }, TaskScheduler.FromCurrentSynchronizationContext()); }

    // ------------------------------------------------------------------------------------------------ start
    public void Start(string installed, bool remove, string add, bool repair, string game) {
      Show("One moment", Card(Row("busy", T("Looking at this computer and for the game."))));
      Then(Task.Factory.StartNew(delegate {
        State s = installed != null ? State.Read(new Place(installed)) : new State(); Machine m = Machine.Look(); GameFolder g = null;
        if (!s.Exists) g = game != null ? GameFolder.Look(GameFolder.RootNear(game) ?? game) : GameFolder.Find(); else if (s.Source.Length > 0 && Directory.Exists(s.Source)) g = GameFolder.Look(s.Source);
        return Tuple.Create(s, m, g, Aim != null ? new List<string>() : Installer.All());
      }), delegate(Task<Tuple<State, Machine, GameFolder, List<string>>> t) {
        if (t.IsFaulted) { Log.Write("start: " + t.Exception); Problem(new SetupException(1, "Something unexpected went wrong", t.Exception.GetBaseException().Message), null); return; }
        Have = t.Result.Item1; Pc = t.Result.Item2; Game = t.Result.Item3; Others = t.Result.Item4;
        if (Have.Exists) { At = new Place(installed); Want = new List<string>(Have.Parts); if (remove) Remove(); else if (add != null) { Offer(add); chosen = true; PartsPage(); } else if (repair) Go(true); else Already(); }
        else if (remove) Show("Nothing to remove", T("There is no installation here."), B("Close", true, Close));
        else { At = new Place(Aim ?? Installer.DefaultPlace()); FindPage(); }
        if (!remove) LookForModels(null);
      });
    }

    // ------------------------------------------------------------------------------------------------ model files that are already here
    /// <summary>In the background; the page with the parts is drawn again when something is found. folder: named by the player, else the usual places.</summary>
    void LookForModels(string folder) {
      Place at = At; Action draw = delegate { Dispatcher.BeginInvoke(new Action(Redraw)); };
      Then(Task.Factory.StartNew(delegate { return Owned.Look(folder, at, draw, CancellationToken.None); }, TaskCreationOptions.LongRunning), delegate(Task<int> t) {
        if (t.IsFaulted) Log.Write("owned: " + t.Exception.GetBaseException()); int n = t.IsFaulted ? 0 : t.Result;
        if (folder != null) notice = n == 0 ? "No model file that fits was found in " + folder + ". The right ones are called " + string.Join(", ", Parts.Voices.Where(delegate(string p) { return Parts.Built(p, Pc); }).SelectMany(delegate(string p) { return Parts.Models(p, Pc); }).Select(delegate(Download d) { return d.Name; })) + "." : (n == 1 ? "One model file" : n + " model files") + " found. " + (n == 1 ? "It is" : "They are") + " used instead of a download and " + (n == 1 ? "stays where it is." : "stay where they are.") + TickFound();
        Redraw();
      });
    }
    /// <summary>Who names a folder with the files of a voice wants that voice. With a voice already chosen, or files for more than one, the choice stays with the player.</summary>
    string TickFound() {
      List<string> l = Parts.Voices.Where(delegate(string p) { List<Download> f = Parts.Models(p, Pc); return f.Count > 0 && f.All(Owned.Has) && Parts.Not(p, Pc).Length == 0; }).ToList(); if (l.Count != 1 || Want.Any(Parts.Voices.Contains)) return "";
      Want = Parts.Clean(Want.Concat(l)); Agreed = false; return " " + About.First(delegate(string[] a) { return a[0] == l[0]; })[1] + " are ticked now.";
    }
    void Redraw() { if (cancel != null || question != null) return; if (shown == PartsHead) PartsPage(); else if (go != null && shown == placeHead) PlacePage(); }
    void HaveModels() { string d = Folder.Ask(Owner, "Where are your model files?"); if (d == null) return; notice = "Looking for model files in " + d + "."; PartsPage(); LookForModels(d); }
    string PartsHead { get { return Have.Exists ? "Add or remove parts" : "What do you want?"; } }
    string placeHead = "-";

    string notice = "";
    /// <summary>The launcher wants this part: ticks it, or says on the page why it is not available.</summary>
    public void Offer(string part) {
      notice = ""; if (Want.Contains(part)) return;
      if (!Parts.All.Contains(part)) { notice = "There is no part called “" + part + "”. These are the ones there are:"; return; }
      string no = Parts.Not(part, Pc); if (no.Length == 0) { Want.Add(part); Want = Parts.Clean(Want); } else notice = About.First(delegate(string[] a) { return a[0] == part; })[1] + " cannot be added here. " + no;
    }

    /// <summary>The player shows where the mod is: after the folder was moved, or when Windows does not list it.</summary>
    void PickInstalled() {
      string d = Folder.Ask(Owner, "Which folder is the mod in?"); if (d == null) return; string at = Installer.Near(d);
      if (at != null) LookAfter(at); else { Lost = "There is no installation of this mod in " + d + ". The right folder contains “Facade Remastered.exe” and the folder “util”."; FindPage(); }
    }
    void LookAfter(string root) { Lost = ""; At = new Place(root); Have = State.Read(At); Want = new List<string>(Have.Parts); chosen = false; if (Have.Source.Length > 0 && Directory.Exists(Have.Source)) Game = GameFolder.Look(Have.Source); Already(); }
    public string Lost = "";

    public void FindPage() {
      GameFolder g = Game ?? (Game = new GameFolder()); bool none = g.State == GameState.Missing;
      StackPanel found = none ? Ui.Stack(T("The game was not found on this computer."), Ui.M(Soft("Façade is free. Get it from its makers' page (the file for Windows is called FacadeInstaller1.1b.exe), install it, let its setup run to the end, then come back. Already installed somewhere else? Choose its folder."), 0, 4, 0, 0))
        : Ui.Stack(T(g.Sentence()), Ui.M(Soft(g.Root), 0, 4, 0, 0));
      Show("Set up the mod", Ui.Stack(
        Ui.M(Ui.Text("A fan mod for the game Façade (2005). The characters answer what you really say, and every evening is new. It needs your own copy of the game.", 15, Pal.Text), 0, 0, 0, 14),
        Card(Row(g.Ok ? "ok" : none ? "info" : "fail", found, Link(none ? "Choose the folder" : "Choose another folder", 6, PickGame))),
        Ui.M(Ui.Stack(Link("Repair or remove the mod", 0, PickInstalled), Lost.Length > 0 ? Ui.Text(Lost, 14, Pal.Rose) : Soft("Is it already on this computer? Show this program its folder.")), 0, 14, 0, 0),
        Look(),
        Ui.M(Soft("Your game stays exactly as it is: the mod gets a copy in a folder of its own, and you can remove it with this program at any time. Nothing is installed before you press “Install”."), 0, 14, 0, 0),
        Ui.M(Soft("This is a free fan mod. Façade is a game by Procedural Arts."), 0, 8, 0, 0)),
        g.Ok ? B("Next", true, delegate { if (!chosen) { Want = Parts.Advice(Pc); chosen = true; } PartsPage(); }) : none ? B("Open the makers' page", true, delegate { Open(GamePage); }) : B("Choose another folder", true, PickGame),
        g.Ok ? null : B("Look again", false, delegate { Start(null, false, null, false, null); }), B("Cancel", false, Close));
      waiting = none && !Demo;
    }
    /// <summary>The player comes back to this window, perhaps from installing the game: looks again without a word.</summary>
    public void Back() {
      if (!waiting) return; waiting = false;
      Then(Task.Factory.StartNew(delegate { return GameFolder.Find(); }), delegate(Task<GameFolder> t) { if (t.IsFaulted || Game == null || Game.State != GameState.Missing || !shown.StartsWith("Set up")) return; if (t.Result.State == GameState.Missing) { waiting = true; return; } Game = t.Result; FindPage(); });
    }
    void PickGame() {
      string d = Folder.Ask(Owner, "Where is the game?"); if (d == null) return;
      Show("One moment", Card(Row("busy", T("Looking at the files of the game."))));
      Then(Task.Factory.StartNew(delegate { return GameFolder.Look(GameFolder.RootNear(d) ?? d); }), delegate(Task<GameFolder> t) { Game = t.IsFaulted ? new GameFolder { Root = d } : t.Result; if (Have.Exists) Go(true); else FindPage(); });
    }

    // ------------------------------------------------------------------------------------------------ parts
    static readonly string[][] About = {
      new[] { Parts.Picture, "Large, sharp picture", "Full screen in the resolution of your monitor instead of the small window of 2005. F11 switches back and forth." },
      new[] { Parts.Ai, "Live evenings", "The program that lets Grace and Trip answer freely. Without it you get the game of 2005 with the mod menu." },
      new[] { Parts.Breeze, "Acting voices", "The best ones: Marlowe and Teddy whisper, laugh and shout. Graphics card needed. Only for non-commercial use." },
      new[] { Parts.Qwen, "Qwen voices", "The same people, plainer. For smaller graphics cards; also runs on the processor, but slowly." },
      new[] { Parts.Kokoro, "Kokoro voices", "Clear, but without feeling. Runs on every computer." } };
    Installer Draft() { return new Installer(At, Game, Want, Pc); }
    /// <summary>What this part adds to the parts above it that are ticked, so that the sizes add up to the total. A voice needs the live evenings; those have their own line.</summary>
    long Costs(string part) {
      List<string> before = Want.Contains(part) ? Want.TakeWhile(delegate(string p) { return p != part; }).ToList() : Want.Where(delegate(string p) { return part != Parts.Ai || !Parts.Voices.Contains(p); }).ToList();
      if (Parts.Voices.Contains(part) && !before.Contains(Parts.Ai)) before.Add(Parts.Ai);
      return new Installer(At, Game, before.Concat(new[] { part }), Pc).ToFetch() - new Installer(At, Game, before, Pc).ToFetch();
    }

    /// <summary>One line with a switch: name, what it is, on the right what it costs.</summary>
    void Choice(StackPanel list, string name, string about, string right, IEnumerable<string> good, bool on, bool can, Action<bool> change) {
      CheckBox c = Switch("", on, change); AutomationProperties.SetName(c, name); AutomationProperties.SetHelpText(c, about + (right.Length > 0 ? " " + right + "." : "")); c.IsEnabled = can; c.VerticalAlignment = VerticalAlignment.Top; c.Margin = new Thickness(0, 1, 0, 0);
      TextBlock n = Ui.Text(name, 15, Pal.Text); n.FontWeight = FontWeights.SemiBold; TextBlock r = Soft(right); r.TextWrapping = TextWrapping.NoWrap; r.HorizontalAlignment = HorizontalAlignment.Right;
      var head = new Grid(); head.ColumnDefinitions.Add(new ColumnDefinition()); head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto }); head.Children.Add(n); SetColumn(r, 1); head.Children.Add(r);
      StackPanel text = Ui.Stack(head, Soft(about)); foreach (string s in good) text.Children.Add(Ui.Text(s, 13.5, Pal.Green));
      var g = new Grid { Margin = new Thickness(0, list.Children.Count == 0 ? 0 : 11, 0, 0) }; g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(60) }); g.ColumnDefinitions.Add(new ColumnDefinition()); g.Children.Add(c); SetColumn(text, 1); g.Children.Add(text); list.Children.Add(g);
    }

    public void PartsPage() {
      StackPanel parts = new StackPanel(), voices = new StackPanel(); string best = Parts.Recommended(Pc); Action redraw = PartsPage;
      Choice(voices, "No voice model now", "Grace and Trip speak with the voices of Windows, or you only read them. You can add a voice at any time.", "no download", new string[0], !Want.Any(Parts.Voices.Contains), true, delegate(bool on) { if (on) Want.RemoveAll(delegate(string p) { return Parts.Voices.Contains(p); }); Agreed = false; redraw(); });
      foreach (string[] a in About) {
        string id = a[0]; bool voice = Parts.Voices.Contains(id), there = Have.Parts.Contains(id); if (!there && !Parts.Built(id, Pc)) continue; string no = there ? "" : Parts.Not(id, Pc); long size = no.Length > 0 ? 0 : Demo ? DemoOwned == id ? 404000000 : DemoSize(id) : Costs(id); var good = new List<string>();
        List<Download> files = no.Length > 0 || there ? new List<Download>() : Parts.Models(id, Pc); bool mine = files.Count > 0 && (Demo ? DemoOwned == id : files.All(Owned.Has));
        if (mine) good.Add("The model is already on this PC and will be used."); else if (!Demo && files.Any(Owned.Checking)) good.Add("Found on this PC; its content is being compared.");
        if (id == best && no.Length == 0) good.Add("Recommended for this computer.");
        Choice(voice ? voices : parts, a[1], no.Length > 0 ? no : a[2], size > 0 ? "download " + Files.Size(size) : there ? "installed" : mine ? "already on this PC" : "", good, Want.Contains(id), no.Length == 0,
          delegate(bool on) { if (on) Want.Add(id); else { Want.Remove(id); if (id == Parts.Ai) Want.RemoveAll(delegate(string p) { return Parts.Voices.Contains(p); }); } Want = Parts.Clean(Want); Agreed = false; redraw(); });
      }
      var warn = new StackPanel(); foreach (string s in (notice.Length > 0 ? new[] { notice } : new string[0]).Concat(Demo ? new List<string>() : Owned.Refused)) warn.Children.Add(Ui.M(Ui.Text(s, 14, Pal.Amber), 0, 0, 0, 8));
      Installer x = Demo ? null : Draft(); long need = Demo ? 6200000000 : x.Need(false), fetch = Demo ? 4100000000L : x.ToFetch(), free = Demo ? 210000000000 : Files.Free(At.Root); bool room = free < 0 || free >= need;
      pinned = Ui.Stack(T("Download: " + (fetch > 0 ? Files.Size(fetch) : "nothing") + ". Room needed: " + Files.Size(need) + (free >= 0 ? ", " + Files.Size(free) + " free on " + Path.GetPathRoot(At.Root).TrimEnd('\\') : "") + "."),
        Pc.Metered && fetch > 0 ? Ui.Text("Windows says that this internet connection is metered: the download counts towards its limit.", 14, Pal.Amber) : null_,
        room ? null_ : Ui.Text("That is not enough. Choose fewer parts" + (Have.Exists ? "" : ", or another drive on the next page") + ".", 14, Pal.Rose));
      Show(PartsHead, Ui.Stack(warn, Card(parts), Ui.M(Ui.Head("Voices", 16), 0, 12, 0, 2), Ui.M(Soft(Pc.Sentence()), 0, 0, 0, 2), Link("I already have model files…", 0, HaveModels), Ui.M(Card(voices), 0, 6, 0, 0),
        Ui.M(Soft("Not sure? Leave it as it is; you can add or remove parts later. Who speaks and who writes is chosen in the launcher; nothing changes there by itself."), 0, 8, 0, 0)),
        B("Next", true, PlacePage), B("Back", false, delegate { if (Have.Exists) Already(); else FindPage(); }));
    }
    public string DemoOwned = ""; public bool Fresh;
    static UIElement null_ { get { return new Border(); } }
    static long DemoSize(string id) { return id == Parts.Ai ? 40000000L : id == Parts.Breeze ? 4000000000L : id == Parts.Qwen ? 2140000000L : id == Parts.Kokoro ? 407000000L : 0L; }

    // ------------------------------------------------------------------------------------------------ place, licences
    public void PlacePage() {
      Installer x = Demo ? null : Draft(); string bad = Demo ? "" : Installer.BadPlace(At, Have.Exists); long need = Demo ? 1 : x.Need(false), free = Demo ? 2 : Files.Free(At.Root); bool room = free < 0 || free >= need;
      var s = new StackPanel();
      List<Licence> terms = Demo ? new List<Licence> { new Licence { Title = "Breeze TTS 2 (acting voices)", Resource = "licence-breeze.txt", Short = "By BreezeBlue (RESONIA, INC.). For research and non-commercial use only. That also covers everything the voices say: no paid use, no videos or streams that earn money." }, new Licence { Title = "NVIDIA CUDA libraries", Resource = "licence-nvidia.txt", Short = "Two files that let the voices run on your graphics card, fetched from NVIDIA. NVIDIA's terms may only be accepted by an adult." } }
        : Want.Where(x.Asks).SelectMany(delegate(string p) { return Licence.Of(p, x); }).GroupBy(delegate(Licence l) { return l.Title; }).Select(delegate(IGrouping<string, Licence> l) { return l.First(); }).ToList();
      if (!Have.Exists) {
        var box = Ui.Stack(T(At.Root), Link("Choose another folder", 6, PickPlace));
        if (bad.Length > 0) box.Children.Insert(1, Ui.Text(bad, 14, Pal.Rose)); else if (!room) box.Children.Insert(1, Ui.Text("Not enough room on this drive: " + Files.Size(need) + " needed, " + Files.Size(free) + " free.", 14, Pal.Rose));
        string kept = Demo ? FromBefore : bad.Length > 0 ? "" : Kept.Of(At); if (kept.Length > 0) box.Children.Insert(1, Ui.M(Ui.Text(kept, 14, Pal.Green), 0, 4, 0, 0));
        if (terms.Count > 0) s.Children.Add(Ui.M(Ui.Head("Where to", 16), 0, 0, 0, 6));
        s.Children.Add(Card(box));
        s.Children.Add(Ui.M(Switch("Shortcut on the desktop (the start menu gets one anyway)", Desktop, delegate(bool on) { Desktop = on; }), 0, 14, 0, 4));
      }
      OfferUnheard(s);
      if (terms.Count > 0) {
        var box = new StackPanel();
        foreach (Licence l in terms) { Licence y = l; TextBlock t = Ui.Text(l.Title, 15, Pal.Text); t.FontWeight = FontWeights.SemiBold; box.Children.Add(Ui.M(Ui.Stack(t, Soft(l.Short), Link("Read the terms", 2, delegate { Terms(y); })), 0, box.Children.Count == 0 ? 0 : 12, 0, 0)); }
        s.Children.Add(Ui.M(Ui.Head("Terms of others", 16), 0, 12, 0, 6)); s.Children.Add(Card(box));
        s.Children.Add(Ui.M(Switch("I am an adult, I have read these terms and I accept them", Agreed, delegate(bool on) { Agreed = on; go.IsEnabled = on && bad.Length == 0 && room; }), 0, 12, 0, 0));
      }
      bool idle = Have.Exists && !Demo && Want.SequenceEqual(Have.Parts) && !x.Unfinished;
      if (Have.Exists) {
        string plus = Names(Want.Except(Have.Parts)), minus = Names(Have.Parts.Except(Want)); long fetch = Demo ? 1 : x.ToFetch();
        s.Children.Insert(0, Ui.M(T(idle ? "You changed nothing, so there is nothing to do." : ((plus.Length > 0 ? "Added: " + plus + ". " : "") + (minus.Length > 0 ? "Removed: " + minus + ". " : "") + (plus.Length + minus.Length == 0 ? "What was not finished is done now. " : "") + "Download: " + (fetch > 0 ? Files.Size(fetch) : "nothing") + ".")), 0, 0, 0, 4));
        if (!room) s.Children.Add(Ui.Text("Not enough room on this drive: " + Files.Size(need) + " needed, " + Files.Size(free) + " free.", 14, Pal.Rose));
      }
      go = B(Have.Exists ? "Do it" : "Install", true, delegate { Go(false); }); go.IsEnabled = bad.Length == 0 && room && !idle && (terms.Count == 0 || Agreed);
      placeHead = Have.Exists ? "Ready?" : terms.Count > 0 ? "Where to, and the terms" : "Where to?"; Show(placeHead, s, go, B("Back", false, PartsPage));
    }
    Button go;
    public List<string> DemoUnheard = new List<string>();
    List<string> Unheard() { return Demo ? DemoUnheard : Installer.Unheard(At, Want); }
    /// <summary>The settings name a voice that is not chosen. It is only said and offered: nothing is ticked, and no setting is changed.</summary>
    void OfferUnheard(StackPanel s) {
      foreach (string p in Unheard()) {
        string part = p, name = Names(new[] { p }), no = Demo ? "" : Parts.Not(p, Pc); long size = no.Length > 0 ? 0 : Demo ? DemoSize(p) : Costs(p);
        var text = Ui.Stack(T("Your settings let the " + name + " speak, but they are not among the parts you chose. Without them, the launcher asks you to choose another voice."));
        if (no.Length > 0) text.Children.Add(Ui.M(Soft("They cannot be added here. " + no), 0, 4, 0, 0));
        else text.Children.Add(Link("Add the " + name + (size > 0 ? " (download " + Files.Size(size) + ")" : ""), 6, delegate { Want.Add(part); Want = Parts.Clean(Want); Agreed = false; PlacePage(); }));
        s.Children.Add(Ui.M(Card(Row("warn", text)), 0, 12, 0, 4));
      }
    }
    static string Names(IEnumerable<string> parts) { string s = string.Join(", ", About.Where(delegate(string[] a) { return parts.Contains(a[0]); }).Select(delegate(string[] a) { return a[0] == Parts.Qwen || a[0] == Parts.Kokoro ? a[1] : char.ToLowerInvariant(a[1][0]) + a[1].Substring(1); })); return s; }
    void PickPlace() {
      string d = Folder.Ask(Owner, "Where should the mod go?"); if (d == null) return;
      State s = State.Read(new Place(d)); if (s.Exists) { At = new Place(d); Have = s; Want = new List<string>(s.Parts); Already(); return; }      // there is one already
      try { if (d.Length < 4 || Directory.EnumerateFileSystemEntries(d).Any() && Installer.BadPlace(new Place(d), false).Length > 0) d = Path.Combine(d, "Facade Remastered"); } catch (Exception e) { Log.Write("place: " + e.Message); }
      At = new Place(d); PlacePage();
    }
    void Terms(Licence l) {
      var box = new TextBox { Text = Res.Text(l.Resource), IsReadOnly = true, Height = 400 }; box.SetResourceReference(StyleProperty, "Paper"); AutomationProperties.SetName(box, l.Title);
      Show(l.Title, box, B("Back", true, PlacePage));
    }

    // ------------------------------------------------------------------------------------------------ working
    Bar bar; TextBlock now; readonly List<Tuple<Step, Glyph, TextBlock>> stepRows = new List<Tuple<Step, Glyph, TextBlock>>(); long lastBytes; DateTime lastAt; double speed; DispatcherTimer timer;

    void Go(bool repair) {
      Work = new Installer(At, Game, Want, Pc); if (!Have.Exists) { Work.Desktop = Desktop; if (NoLinks) Work.Register = false; }
      Installer x = Work; cancel = new CancellationTokenSource(); CancellationToken ct = cancel.Token;
      Busy(repair); bool wasThere = Have.Ready;
      timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(200) }; timer.Tick += delegate { Tick(); }; timer.Start(); lastBytes = 0; lastAt = DateTime.UtcNow; speed = 0;
      Taskbar(true); Then(Task.Factory.StartNew(delegate { x.Run(repair, null, ct); return true; }, TaskCreationOptions.LongRunning), delegate(Task<bool> t) {
        timer.Stop(); cancel = null; Have = State.Read(At); Taskbar(false);
        if (!t.IsFaulted && !t.IsCanceled) { Finished(wasThere, repair); return; }
        Exception e = t.IsCanceled ? new OperationCanceledException() : t.Exception.GetBaseException();
        if (e is OperationCanceledException) Stopped(repair); else Problem(e as SetupException ?? new SetupException(1, "Something unexpected went wrong", e.Message), delegate { Go(repair); });
      });
    }
    public void Busy(bool repair) {
      var rows = new StackPanel(); var list = new List<Tuple<Step, Glyph, TextBlock>>();
      foreach (Step s in Work.Steps) { TextBlock t = Ui.Text(s.Text, 14.5, Pal.Text); t.VerticalAlignment = VerticalAlignment.Center; var g = new Glyph { HorizontalAlignment = HorizontalAlignment.Left }; var r = new Grid { Margin = new Thickness(0, 3, 0, 3) }; r.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(36) }); r.ColumnDefinitions.Add(new ColumnDefinition()); SetColumn(t, 1); r.Children.Add(g); r.Children.Add(t); rows.Children.Add(r); list.Add(Tuple.Create(s, g, t)); }
      var b = new Bar(); TextBlock n = Soft(""); n.MinHeight = 44; n.Margin = new Thickness(0, 8, 0, 0);
      Show(repair ? "Checking and mending" : Have.Ready ? "Making the changes" : "Installing", Ui.Stack(b, n, Card(rows), Ui.M(Soft("You can stop at any time and go on later; what is done stays done."), 0, 12, 0, 0)), B("Stop", false, Halt));
      bar = b; now = n; stepRows.AddRange(list); Tick();
    }
    void Halt() { if (cancel == null) return; cancel.Cancel(); if (now != null) now.Text = "Stopping."; }
    void Taskbar(bool on) { if (Owner != null && Owner.TaskbarItemInfo != null) { Owner.TaskbarItemInfo.ProgressState = on ? System.Windows.Shell.TaskbarItemProgressState.Normal : System.Windows.Shell.TaskbarItemProgressState.None; Owner.TaskbarItemInfo.ProgressValue = 0; } }
    public void Tick() {
      if (bar == null) return; double share = Work.Share; bar.Value = share; if (!Demo && Owner.TaskbarItemInfo != null) Owner.TaskbarItemInfo.ProgressValue = share;
      foreach (var r in stepRows) { StepState st = r.Item1.State; r.Item2.Kind = st == StepState.Active ? "busy" : st == StepState.Done ? "ok" : st == StepState.Failed ? "fail" : "todo"; r.Item3.Foreground = Pal.B(st == StepState.Todo ? Pal.Muted : Pal.Text); }
      double sec = (DateTime.UtcNow - lastAt).TotalSeconds; if (sec > 1) { double v = (Work.Bytes - lastBytes) / sec; speed = speed <= 0 ? v : speed * 0.8 + v * 0.2; lastBytes = Work.Bytes; lastAt = DateTime.UtcNow; }
      if (cancel != null && cancel.IsCancellationRequested) return;
      double left = speed > 100000 ? (Work.Total - Work.Bytes) / speed : 0;
      now.Text = (Work.Now + (Work.Note.Length > 0 ? ". " + Work.Note : "")).TrimEnd('.') + ".\n" + Math.Round(share * 100) + " %" + (left > 5 && Work.Bytes > 50000000 ? left > 90 ? ", about " + Math.Ceiling(left / 60) + " minutes left" : ", less than two minutes left" : "");
    }
    public void AskStop() { Ask(bar == null ? "Stop removing?" : "Stop now?", bar == null ? "Part of it is already gone. You can go on removing later." : "What is done stays done, and you can go on later: start this program again.", "Stop", "Go on working", Halt); }
    public bool MayClose() {
      if (cancel == null) return true;
      if (!cancel.IsCancellationRequested) AskStop();
      return false;
    }

    // ------------------------------------------------------------------------------------------------ results
    public void Finished(bool wasThere, bool repair) {
      var s = new StackPanel();
      if (repair) s.Children.Add(T(Work.Report()));
      else if (!wasThere) s.Children.Add(Ui.M(T("The mod is installed" + (!Demo && !Work.Register ? "." : ". You find it as “Façade Remastered” in the start menu" + ((Demo ? Desktop : Work.Desktop) ? " and on the desktop." : "."))), 0, 0, 0, 10));
      if (repair) { }
      else if (Want.Contains(Parts.Ai) && !wasThere) {
        s.Children.Add(Ui.M(T("Somebody has to write what Grace and Trip say. You choose who in the launcher:"), 0, 0, 0, 10)); var l = new StackPanel();
        Action<bool, string, string> add = delegate(bool ok, string name, string about) { TextBlock t = Ui.Text(name, 15, Pal.Text); t.FontWeight = FontWeights.SemiBold; l.Children.Add(Ui.M(Row(ok ? "ok" : "info", t, Soft(about)), 0, l.Children.Count == 0 ? 0 : 10, 0, 0)); };
        add(Pc.Claude, "Claude Code", Pc.Claude ? "Found on this computer. Uses your own Claude plan." : "The best writer. Needs a paid Claude plan and the free program Claude Code; the launcher takes you there.");
        add(Pc.DeepSeekKey, "DeepSeek", Pc.DeepSeekKey ? "Your key is stored." : "Online, about a cent per evening. Needs a key from DeepSeek.");
        int m = Pc.OllamaModels; string these = m == 1 ? "the model you have in it" : "the " + m + " models you have in it";
        add(Pc.Ollama && m > 0, "A model on this computer", Pc.Ollama ? m > 0 ? "Ollama is installed, and " + these + " can be used as " + (m == 1 ? "it is" : "they are") + ". Choose in the launcher." : "Ollama is installed, but no language model was found in it. The launcher shows which ones fit this computer."
          : m > 0 ? (m == 1 ? "One language model" : m + " language models") + " of Ollama " + (m == 1 ? "is" : "are") + " on this PC, but not the program itself. With Ollama installed, " + (m == 1 ? "it" : "they") + " can be used." : "Free and private. Needs the program Ollama and a graphics card with 12 GB or more.");
        s.Children.Add(Card(l));
        if (!Want.Any(Parts.Voices.Contains) && (Demo ? DemoUnheard.Count == 0 : Installer.Speakers(At).Contains("windows"))) s.Children.Add(Ui.M(Soft("They speak with the voices of Windows. You can add a voice model at any time, here or in the launcher."), 0, 12, 0, 0));
        s.Children.Add(Ui.M(Soft("With the online writers, what you type in the game is sent to them. All answers are made by an AI. Without any of the three, choose “Classic” and play the evening of 2005."), 0, 12, 0, 0));
      } else s.Children.Add(T(wasThere ? "The changes are made." + (Want.Any(Parts.Voices.Contains) ? " Who speaks tonight is still your choice in the launcher." : "") : "The game of 2005 is ready, with the mod menu on the Insert key."));
      if (!repair) foreach (string p in Unheard()) s.Children.Add(Ui.M(Ui.Text("Your settings still name the " + Names(new[] { p }) + ", which are not installed. Choose another voice in the launcher, or add them with this program.", 14, Pal.Amber), 0, 12, 0, 0));
      if (!repair && !wasThere) s.Children.Add(Ui.M(Soft("To change, repair or remove the mod later, start this program again" + (!Demo && !Work.Register ? "." : ", or find it in Windows' list of installed apps.")), 0, 12, 0, 0));
      Show(repair ? Work.Mended.Count > 0 ? "Mended" : "All in order" : wasThere ? "Done" : "Installed", s, B("Open the launcher", true, delegate { try { Process.Start(new ProcessStartInfo(At.Launcher) { UseShellExecute = false, WorkingDirectory = At.Root }); } catch (Exception e) { Log.Write("launcher: " + e.Message); Say("The launcher did not start", e.Message.TrimEnd('.') + ". If its file is gone, look into the quarantine of your virus scanner, then start this program again and choose “Repair”."); return; } Close(); }), B("Close", false, Close));
    }
    public void Stopped(bool repair) {
      Show("Stopped", T(Have.Exists || Demo ? "What is done stays done, also half a download. You can go on now, or start this program again later." : "Nothing was installed yet."), B("Go on", true, delegate { Go(repair); }), Have.Exists ? Away(Have.Ready ? "Remove the mod" : "Remove what is installed so far", Remove) : null, B("Close", false, Close));
    }
    public void Problem(SetupException e, Action again) {
      bool game = e.Code == SetupException.WrongGame;
      Show(e.Title, Ui.Stack(Card(Row("fail", T(e.Message))), Log.FilePath != null ? Link("Show the log", 12, delegate { Open(Log.FilePath); }) : null_),
        again != null ? B("Try again", true, again) : null, game ? B("Choose the game's folder", again == null, PickGame) : null, e.Code == SetupException.NoRoom && !Have.Units.Any() ? B("Back", false, PartsPage) : e.Code == SetupException.BadPlace && !Have.Exists ? B("Back", false, PlacePage) : null, B("Close", false, Close));
    }

    // ------------------------------------------------------------------------------------------------ already installed
    public void Already() {
      if (Have.HalfGone) {
        Show("The mod is only partly here", Ui.Stack(Card(Row("warn", T("The removal was not finished, so the game cannot be played from this folder."), Ui.M(Soft(At.Root), 0, 4, 0, 0))),
          Ui.M(Ui.Stack(Link("Install it again", 0, delegate { Go(false); }), Soft("Puts everything back that was there. Your things stay as they are.")), 0, 16, 0, 0)), Away("Go on removing", Remove), B("Close", false, Close));
        return;
      }
      Version mine, theirs; bool other = Have.Version != Installer.Version, newer = Version.TryParse(Have.Version, out theirs) && Version.TryParse(Installer.Version, out mine) && theirs > mine;
      Installer d = Demo ? null : Draft(); bool moved = d != null && d.Moved, open = d == null ? Have.Check : d.Unfinished, fresh = d != null ? d.OtherFiles : Fresh;
      var s = new StackPanel(); s.Children.Add(Card(Row(Have.Check ? "warn" : open && !other || newer ? "info" : "ok", T(Have.Version.Length > 0 ? "Version " + Have.Version + " is installed." : "It is installed, but the note of what belongs to it was damaged."), Ui.M(Soft(At.Root), 0, 4, 0, 0))));
      if (newer) s.Children.Add(Ui.M(T("This program is older (version " + Installer.Version + "). Use the newer one, also for changes and repairs."), 0, 14, 0, 0));
      else if (other && Have.Version.Length > 0) s.Children.Add(Ui.M(T("This program brings version " + Installer.Version + ". Your settings, keys, stories and stageplays stay."), 0, 14, 0, 0));
      else if (moved) s.Children.Add(Ui.M(T("The folder was moved or has a new name. “Go on” adjusts the paths in it."), 0, 14, 0, 0));
      else if (fresh) s.Children.Add(Ui.M(T("This program brings other files than the ones that are installed. “Update” puts them in. Your settings, keys, stories and stageplays stay."), 0, 14, 0, 0));
      else if (open) s.Children.Add(Ui.M(T(Have.Check ? "“Go on” compares every file once and mends what is wrong." : "The last installation was not finished."), 0, 14, 0, 0));
      if (!newer) s.Children.Add(Ui.M(Ui.Stack(Link("Repair", 0, delegate { Go(true); }), Soft("Compares every file and mends what is broken. Your things stay as they are.")), 0, 16, 0, 0));
      s.Children.Add(Ui.M(Soft("“Remove the mod” takes the mod and its copy of the game off this computer. It asks first what to do with your stageplays and settings. The game you installed it from is not touched."), 0, 14, 0, 0));
      List<string> more = Others.Where(delegate(string o) { return !o.Equals(At.Root, StringComparison.OrdinalIgnoreCase) && (Demo || State.Read(new Place(o)).Exists); }).ToList();
      if (more.Count > 0) { StackPanel m = Ui.Stack(T("The mod is on this computer more than once. Look after another one:")); foreach (string o in more) { string y = o; m.Children.Add(Link(o, 2, delegate { LookAfter(y); })); } s.Children.Add(Ui.M(m, 0, 14, 0, 0)); }
      s.Children.Add(Look());
      bool main = !newer && (other || open || fresh);
      Show("The mod is installed here", s, main ? B(other && Have.Version.Length > 0 || fresh && !moved ? "Update" : "Go on", true, delegate { Go(false); }) : null, newer ? B("Close", true, Close) : B("Add or remove parts", !main, delegate { chosen = true; PartsPage(); }), Away("Remove the mod", Remove), newer ? null : B("Close", false, Close));
    }

    // ------------------------------------------------------------------------------------------------ a newer version
    FrameworkElement Look() { return Ui.M(Ui.Stack(Link("Look for a newer version", 0, Ask), Soft("Asks GitHub for the number of the latest version.")), 0, 14, 0, 0); }
    void Ask() {
      Show("One moment", Card(Row("busy", T("Asking GitHub for the latest version."))));
      Then(Task.Factory.StartNew(delegate { return Installer.Newest(); }), delegate(Task<string> t) { if (t.IsFaulted) Log.Write("newest: " + t.Exception.GetBaseException().Message); Latest(t.IsFaulted ? null : t.Result); });
    }
    /// <summary>number: what GitHub said; null = it did not answer.</summary>
    public void Latest(string number) {
      Version there, mine; bool newer = number != null && Version.TryParse(number, out there) && Version.TryParse(Installer.Version, out mine) && there > mine;
      Button back = B("Back", number != null && !newer, delegate { if (Have.Exists) Already(); else FindPage(); }), page = B("Open the page", true, delegate { Open(Installer.Page); });
      if (number == null) Show("GitHub did not answer", T("Check your internet connection and try again, or look at the page yourself."), B("Try again", true, Ask), B("Open the page", false, delegate { Open(Installer.Page); }), back);
      else if (newer) Show("There is a newer version", Ui.Stack(Card(Row("info", T("Version " + number + " is there."), Ui.M(Soft("This program brings version " + Installer.Version + "."), 0, 4, 0, 0))),
        Ui.M(T("Download Facade-Remastered-Setup.exe from the page and start it." + (Have.Exists ? " It updates your installation; settings, keys, stories and stageplays stay." : "")), 0, 14, 0, 0)), page, back);
      else Show("You have the newest version", Card(Row("ok", T("There is nothing newer than version " + Installer.Version + "."))), back);
    }

    bool own, keys, original;
    bool OriginalThere() { try { return Have.Source.Length > 0 && File.Exists(Path.Combine(Have.Source, @"util\sources\facade\animEngineDLL.dll")); } catch (Exception) { return false; } }
    public void Remove() {
      if (!Demo && Program.HandOver(At)) { Close(); return; }
      own = keys = false; List<Tuple<string, int>> mine = Demo ? new List<Tuple<string, int>> { Tuple.Create("stageplays", 12), Tuple.Create(@"util\mod\facademod.properties", 1) } : new Uninstaller(At).Personal();
      original = Demo || OriginalThere();
      var s = Ui.Stack(T("This removes the mod and its copy of the game." + (original ? " The original game is not touched." : "")));
      if (!original) s.Children.Add(Ui.M(Ui.Text("The original game was not found on this computer any more. The copy in this folder may be the only one you have.", 14, Pal.Amber), 0, 10, 0, 0));
      if (mine.Count > 0) {
        s.Children.Add(Ui.M(Switch("Also remove what is yours: " + string.Join(", ", mine.Select(delegate(Tuple<string, int> m) { return (m.Item2 > 1 ? m.Item2 + " " : "") + Uninstaller.Names[m.Item1]; })), false, delegate(bool on) { own = on; }), 0, 16, 0, 0));
        s.Children.Add(Ui.M(Soft("If you leave this off, they stay in " + At.Root + "."), 58, 2, 0, 0));
      }
      if (Demo || Uninstaller.HasKeys) { s.Children.Add(Ui.M(Switch("Also remove the stored DeepSeek and ElevenLabs keys", false, delegate(bool on) { keys = on; }), 0, 16, 0, 0)); s.Children.Add(Ui.M(Soft("Every installation on this computer uses the same keys."), 58, 2, 0, 0)); }
      Show("Remove the mod?", s, Away("Remove", DoRemove), B("Keep it", false, delegate { if (Have.Units.Count > 0) Already(); else Close(); }));
    }
    void DoRemove() {
      var b = new Bar(); TextBlock n = Soft("Looking at the files."); n.Margin = new Thickness(0, 8, 0, 0); Show("Removing", Ui.Stack(b, n), B("Stop", false, Halt)); now = n; cancel = new CancellationTokenSource(); CancellationToken ct = cancel.Token; 
      Then(Task.Factory.StartNew(delegate { return new Uninstaller(At).Run(own, keys, delegate(double p, string f) { Dispatcher.BeginInvoke(new Action(delegate { b.Value = p; if (!ct.IsCancellationRequested) n.Text = Math.Round(p * 100) + " %"; })); }, ct); }, TaskCreationOptions.LongRunning), delegate(Task<List<string>> t) {
        cancel = null; Exception e = t.IsFaulted ? t.Exception.GetBaseException() : null;
        if (t.IsCanceled || e is OperationCanceledException) { Show("Stopped", T("Only part of it was removed, so the game cannot be played from this folder now."), Away("Go on removing", DoRemove), B("Close", false, Close)); return; }
        if (e != null) { Problem(e as SetupException ?? new SetupException(1, "It could not be removed completely", e.Message), DoRemove); return; }
        Gone(t.Result);
      });
    }
    public void Gone(List<string> left) {
      Show("Removed", Ui.Stack(T("The mod has been removed." + (!Demo && original ? " Your original game is still there." : "")), left.Count > 0 ? Ui.M(Soft("These stay in " + At.Root + ": " + string.Join(", ", left.Take(6)) + (left.Count > 6 ? " and " + (left.Count - 6) + " more" : "") + "."), 0, 10, 0, 0) : null_), B("Close", true, Close));
    }
  }
}
