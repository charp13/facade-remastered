using System;
using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace FacadeLauncher {
  /// <summary>Everything inside the window: the navigation and the current page.</summary>
  public sealed class Shell : Grid {
    public readonly AppModel M;
    public readonly HomePage Home; public readonly StatusPage Status; public readonly SettingsPage Settings; public readonly PlaysPage Plays; public readonly LaunchPage Launch; public readonly HelpPage Help = new HelpPage();
    readonly RadioButton navHome, navStatus, navSettings, navPlays, navHelp;
    readonly StackPanel nav;
    readonly Ellipsis dot = new Ellipsis();
    public string Page = "home";
    Phase lastPhase = Phase.Idle;

    sealed class Ellipsis : FrameworkElement {   // small state dot beside "Status"
      public Color? C;
      public Ellipsis() { Width = 10; Height = 10; Margin = new Thickness(-6, 0, 4, 0); VerticalAlignment = VerticalAlignment.Center; }
      protected override void OnRender(DrawingContext d) { if (C != null) d.DrawEllipse(Pal.B(C.Value), null, new Point(5, 5), 4.2, 4.2); }
    }

    public Shell(AppModel m) {
      M = m;
      Background = Pal.B(Pal.Bg);
      TextElement_Setup();
      navHome = Ui.Radio("Tonight", "Nav", "nav", "Tonight", delegate { Go("home"); });
      navStatus = Ui.Radio("Status", "Nav", "nav", "Status and repairs", delegate { Go("status"); });
      navSettings = Ui.Radio("Settings", "Nav", "nav", "Settings", delegate { Go("settings"); });
      navPlays = Ui.Radio("Stageplays", "Nav", "nav", "Stageplays", delegate { Go("plays"); });
      navHelp = Ui.Radio("How to play", "Nav", "nav", "How to play", delegate { Go("help"); });
      nav = Ui.Row(navHome, navStatus, dot, navSettings, navPlays, navHelp);
      nav.Margin = new Thickness(16, 12, 16, 8); nav.HorizontalAlignment = HorizontalAlignment.Left;

      Home = new HomePage(m, Show); Status = new StatusPage(m, Show); Settings = new SettingsPage(m, Show); Plays = new PlaysPage(m, Show); Launch = new LaunchPage(m, Show);
      var host = new Grid();
      foreach (UIElement p in new UIElement[] { Home, Status, Settings, Plays, Help, Launch }) host.Children.Add(p);
      var col = new DockPanel(); DockPanel.SetDock(nav, Dock.Top); col.Children.Add(nav); col.Children.Add(host);
      Children.Add(col);
      navHome.IsChecked = true;
      m.Changed += Update;
      Update();
    }

    void TextElement_Setup() {
      System.Windows.Documents.TextElement.SetFontFamily(this, Pal.Ui);
      System.Windows.Documents.TextElement.SetFontSize(this, 14);
      System.Windows.Documents.TextElement.SetForeground(this, Pal.B(Pal.Text));
      UseLayoutRounding = true;
      TextOptions.SetTextFormattingMode(this, TextFormattingMode.Ideal);
    }

    /// <summary>"home", "status", "settings", "settings:characters", "plays", "help".</summary>
    public void Show(string page) {
      int c = page.IndexOf(':'); if (c > 0) { Settings.Open(page.Substring(c + 1)); page = page.Substring(0, c); }
      (page == "status" ? navStatus : page == "settings" ? navSettings : page == "plays" ? navPlays : page == "help" ? navHelp : navHome).IsChecked = true; Go(page);
    }
    void Go(string page) { if (Page == page) return; M.SaveNow(); Page = page; Update(); if (page != "home") M.Refresh(); if (page == "plays") M.Keep(); }

    public void Update() {
      if (Launch == null) return;
      bool flow = M.Phase != Phase.Idle;
      nav.Visibility = flow ? Visibility.Collapsed : Visibility.Visible;
      Home.Visibility = !flow && Page == "home" ? Visibility.Visible : Visibility.Collapsed;
      Status.Visibility = !flow && Page == "status" ? Visibility.Visible : Visibility.Collapsed;
      Settings.Visibility = !flow && Page == "settings" ? Visibility.Visible : Visibility.Collapsed;
      Plays.Visibility = !flow && Page == "plays" ? Visibility.Visible : Visibility.Collapsed;
      Help.Visibility = !flow && Page == "help" ? Visibility.Visible : Visibility.Collapsed;
      Launch.Visibility = flow ? Visibility.Visible : Visibility.Collapsed;

      Help.Update(M.Report != null && M.Report.LargePicture, M.Set.Hotkey);
      Home.Update(); Status.Update(); Settings.Update(); Plays.Update(); Launch.Update();

      Readiness r = M.Ready;
      Color? c = M.Report == null || M.GameUp ? (Color?)null : Pal.State(r.State == CheckState.Info ? CheckState.Ok : r.State);
      if (dot.C != c) { dot.C = c; dot.InvalidateVisual(); }

      if (M.Phase != lastPhase) {
        lastPhase = M.Phase;
        if (!M.Demo) Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(delegate {
          Button b = M.Phase == Phase.Idle ? (Page == "home" ? Home.PlayButton : null) : Launch.First;
          if (b != null) b.Focus();
        }));
      }
    }
  }

  public sealed class MainWindow : Window {
    readonly AppModel m;
    readonly DispatcherTimer timer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(5) };

    public static void LoadTheme(Application a) {
      using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("theme.xaml")) a.Resources.MergedDictionaries.Add((ResourceDictionary)XamlReader.Load(s));
    }

    public MainWindow(AppModel model) {
      m = model;
      Title = "Façade Remastered (fan mod)";
      using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("app.ico"))
        if (s != null) { var ms = new MemoryStream(); s.CopyTo(ms); ms.Position = 0; Icon = BitmapDecoder.Create(ms, BitmapCreateOptions.None, BitmapCacheOption.OnLoad).Frames[0]; }
      Background = Pal.B(Pal.Bg);
      Rect wa = SystemParameters.WorkArea;
      Width = Math.Min(1000, wa.Width); Height = Math.Min(760, wa.Height);
      MinWidth = Math.Min(780, wa.Width); MinHeight = Math.Min(520, wa.Height);
      WindowStartupLocation = WindowStartupLocation.CenterScreen;
      var shell = new Shell(m);
      Content = shell;
      SourceInitialized += delegate { TintCaption(this); };
      Loaded += delegate { shell.Home.PlayButton.Focus(); m.Refresh(); m.Keep(); };        // evenings from while the launcher was closed are copied now
      m.WentPlaying += delegate { WindowState = WindowState.Minimized; };
      m.Returned += delegate { if (WindowState == WindowState.Minimized) WindowState = WindowState.Normal; Activate(); };
      timer.Tick += delegate {
        if (WindowState == WindowState.Minimized || m.Phase != Phase.Idle) return;
        m.Refresh();
      };
      timer.Start();
      Closing += delegate { m.Shutdown(); };
      Unseen.Prepare(this);
    }

    public static void TintCaption(Window w) {
      try {
        IntPtr h = new WindowInteropHelper(w).Handle;
        int on = 1, bg = 0x1b1b1b, fg = 0xeaf3f5;   // COLORREF is BGR
        Native.DwmSetWindowAttribute(h, 20, ref on, 4);
        Native.DwmSetWindowAttribute(h, 35, ref bg, 4);
        Native.DwmSetWindowAttribute(h, 36, ref fg, 4);
      } catch (Exception) { }
    }

    public void ComeForward() { if (WindowState == WindowState.Minimized) WindowState = WindowState.Normal; Activate(); }
  }
}
