using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using FacadeLauncher;

namespace FacadeSetup {
  /// <summary>--screens DIR: every page with made-up data at 100 and 150 %, and a list of all texts that get less room than they need.</summary>
  public static class Shots {
    static string dir; static readonly StringBuilder bad = new StringBuilder(); static int texts, files;

    public static int Render(string to) {
      dir = Path.GetFullPath(to); Directory.CreateDirectory(dir); Fx.Still = Payload.Pretend = true;
      var app = new Application { ShutdownMode = ShutdownMode.OnExplicitShutdown }; SetupWindow.LoadTheme(app);
      Machine strong = Machine.Parse("nvidia 12288 591 12.0 claude"), weak = Machine.Parse("nvidia 4096 591 7.5"), old = Machine.Parse("nvidia 8192 560 6.1"), amd = Machine.Parse("amd ollama models3");
      var good = new GameFolder { Root = @"C:\Program Files (x86)\Facade", State = GameState.Ok };
      Shot("find-ok", strong, delegate(Wizard w) { w.Game = good; w.FindPage(); });
      Shot("find-none", strong, delegate(Wizard w) { w.Game = new GameFolder(); w.FindPage(); });
      Shot("find-lost", strong, delegate(Wizard w) { w.Game = good; w.Lost = @"There is no installation of this mod in D:\Games. The right folder contains “Facade Remastered.exe” and the folder “util”."; w.FindPage(); });
      Shot("find-modded", strong, delegate(Wizard w) { w.Game = new GameFolder { Root = good.Root, State = GameState.Modded }; w.FindPage(); });
      Shot("find-damaged", strong, delegate(Wizard w) { w.Game = new GameFolder { Root = good.Root, State = GameState.Incomplete, Wrong = new List<string> { @"util\sources\facade\Sounds\grace\01\00017.wav", "b" } }; w.FindPage(); });
      foreach (var m in new[] { Tuple.Create("strong", strong), Tuple.Create("small", weak), Tuple.Create("old", old), Tuple.Create("amd", amd) }) Shot("parts-" + m.Item1, m.Item2, delegate(Wizard w) { w.Want = Parts.Advice(m.Item2); w.PartsPage(); });
      Shot("parts-owned", strong, delegate(Wizard w) { w.Want = Parts.Clean(Parts.Advice(strong).Concat(new[] { Parts.Breeze })); w.DemoOwned = Parts.Breeze; w.PartsPage(); });
      Shot("place", strong, delegate(Wizard w) { w.Want = Parts.Advice(strong); w.PlacePage(); });
      Shot("place-kept", amd, delegate(Wizard w) { w.Want = Parts.Advice(amd); w.FromBefore = "Your stageplays and settings from before are still here and will be used."; w.PlacePage(); });
      Shot("place-unheard", amd, delegate(Wizard w) { w.Want = Parts.Advice(amd); w.DemoUnheard.Add(Parts.Kokoro); w.FromBefore = "Your stageplays and settings from before are still here and will be used."; w.PlacePage(); });
      Shot("done-unheard", amd, delegate(Wizard w) { w.Want = Parts.Advice(amd); w.DemoUnheard.Add(Parts.Kokoro); w.Finished(false, false); });
      Shot("busy", strong, delegate(Wizard w) { Working(w); });
      Shot("done", strong, delegate(Wizard w) { w.Want = Parts.Advice(strong); w.Finished(false, false); });
      Shot("done-amd", amd, delegate(Wizard w) { w.Want = Parts.Advice(amd); w.Finished(false, false); });
      Shot("done-classic", amd, delegate(Wizard w) { w.Want = new List<string> { Parts.Picture }; w.Finished(false, false); });
      Shot("stopped", strong, delegate(Wizard w) { w.Stopped(false); });
      Shot("problem", strong, delegate(Wizard w) { w.Problem(new SetupException(1, "The download stopped", "breeze-tts-2-q8_0.gguf could not be fetched from huggingface.co (no internet connection). What is already here is kept: “Try again” goes on from there."), delegate { }); });
      Shot("already", strong, delegate(Wizard w) { w.Have = new State { Exists = true, Version = Installer.Version }; w.Already(); });
      Shot("already-twice", strong, delegate(Wizard w) { w.Have = new State { Exists = true, Version = Installer.Version }; w.Others.Add(@"C:\Users\Alex\AppData\Local\Programs\Facade Remastered"); w.Others.Add(@"D:\Games\Facade Remastered"); w.Already(); });
      Shot("update", strong, delegate(Wizard w) { w.Have = new State { Exists = true, Version = "0.9.0" }; w.Already(); });
      Shot("update-same", strong, delegate(Wizard w) { w.Have = new State { Exists = true, Version = Installer.Version }; w.Fresh = true; w.Already(); });
      Shot("older", strong, delegate(Wizard w) { w.Have = new State { Exists = true, Version = "99.0.0" }; w.Already(); });
      Shot("damaged", strong, delegate(Wizard w) { w.Have = new State { Exists = true, Check = true }; w.Already(); });
      Shot("change", strong, delegate(Wizard w) { w.Have = new State { Exists = true, Version = Installer.Version, Parts = new List<string> { Parts.Picture, Parts.Ai, Parts.Kokoro } }; w.Want = new List<string> { Parts.Picture, Parts.Ai, Parts.Breeze }; w.PlacePage(); });
      Shot("ask", strong, delegate(Wizard w) { Working(w); w.AskStop(); });
      Shot("parts-metered", Machine.Parse("nvidia 12288 591 12.0 metered"), delegate(Wizard w) { w.Want = Parts.Advice(strong); w.PartsPage(); });
      Shot("parts-refused", amd, delegate(Wizard w) { w.Have = new State { Exists = true, Version = Installer.Version, Parts = new List<string> { Parts.Picture, Parts.Ai } }; w.Want = new List<string>(w.Have.Parts); w.Offer(Parts.Breeze); w.PartsPage(); });
      foreach (int n in new[] { 0, 3 }) Shot("repaired-" + n, strong, delegate(Wizard w) { Working(w); for (int i = 0; i < n; i++) w.Work.Mended.Add("file " + i); w.Finished(true, true); });
      Shot("newer-there", strong, delegate(Wizard w) { w.Have = new State { Exists = true, Version = Installer.Version }; w.Latest("9.1.0"); });
      Shot("newest", strong, delegate(Wizard w) { w.Latest(Installer.Version); });
      Shot("no-answer", strong, delegate(Wizard w) { w.Latest(null); });
      Shot("message", strong, delegate(Wizard w) { w.Say("The installer is already open", "Look for its window, perhaps behind the others or in the taskbar."); });
      Shot("half-gone", strong, delegate(Wizard w) { w.Have = new State { Exists = true, Version = Installer.Version }; w.Have.Units[State.Leaving] = "1"; w.Already(); });
      Shot("remove", strong, delegate(Wizard w) { w.Remove(); });
      Shot("gone", strong, delegate(Wizard w) { w.Gone(new List<string> { @"stageplays\Facade Remastered Wed Dec 23.txt", @"util\mod\facademod.properties" }); });
      try { Keyboard_(strong, amd, good); } catch (Exception e) { bad.AppendLine("keyboard: " + e); }
      File.WriteAllText(Path.Combine(dir, "layout.txt"), bad.Length == 0 ? "No cropped text in " + files + " pictures (" + texts + " texts measured).\r\n" : bad.ToString());
      return bad.Length == 0 ? 0 : 1;
    }

    // ------------------------------------------------------------------------------------------------ the keyboard, from inside and without a key being pressed
    static void Settle() { Dispatcher.CurrentDispatcher.Invoke(new Action(delegate { }), DispatcherPriority.ApplicationIdle); }
    static string Name(object o) { var d = o as DependencyObject; if (d == null) return "-"; string n = System.Windows.Automation.AutomationProperties.GetName(d); var c = o as ContentControl; return n.Length > 0 ? n : c != null ? c.Content as string ?? "?" : o.GetType().Name; }
    /// <summary>Where the focus is at first, where Tab leads, and what Enter and Esc press, as "first | order | Enter | Esc".</summary>
    static string Way(Wizard w) {
      Settle(); object first = Keyboard.FocusedElement; var order = new List<string>(); var all = new List<Control>();
      Each(w, delegate(DependencyObject o) { var c = o as Control; if (c != null && c.IsVisible && c.IsEnabled && c.Focusable && c.IsTabStop && (c is Button || c is CheckBox || c is TextBox)) all.Add(c); });
      object at = first; for (int i = 0; i <= all.Count + 2 && at is UIElement; i++) { order.Add(Name(at)); ((UIElement)at).MoveFocus(new TraversalRequest(FocusNavigationDirection.Next)); at = Keyboard.FocusedElement; if (at == first) break; }
      foreach (Control c in all) if (!order.Contains(Name(c))) order.Add("NOT REACHED: " + Name(c));
      if (first is UIElement) ((UIElement)first).Focus();
      Func<Func<Button, bool>, string> who = delegate(Func<Button, bool> f) { return string.Join("+", all.OfType<Button>().Where(f).Select(delegate(Button b) { return Name(b); })); };
      return Name(first) + " | " + string.Join(", ", order) + " | " + who(delegate(Button b) { return b.IsDefault; }) + " | " + who(delegate(Button b) { return b.IsCancel; });
    }
    static void Press(Wizard w, string key) { AccessKeyManager.ProcessKey(PresentationSource.FromVisual(w), key, false); Settle(); }
    static void Keyboard_(Machine strong, Machine amd, GameFolder good) {
      var said = new StringBuilder(); var w = new Wizard { Demo = true, Typed = true, Pc = amd, Game = good, At = new Place(@"C:\Users\Alex\AppData\Local\Programs\Facade Remastered") };
      var win = new Window { Content = w, WindowStyle = WindowStyle.None, ShowInTaskbar = false, ShowActivated = false, Left = -9000, Top = -9000, Width = 744, Height = 701 }; win.Show(); Settle();
      Action<string, string> expect = delegate(string page, string want) { string got = Way(w); said.AppendLine(page + ": " + got); if (got != want) bad.AppendLine("keyboard, " + page + ": " + got + "\r\n    instead of " + want); };
      w.FindPage(); expect("find", "Next | Next, Cancel, Choose another folder, Repair or remove the mod, Look for a newer version | Next | Cancel");
      Press(w, "\r"); expect("parts, after Enter", "Next | Next, Back, Large, sharp picture, Live evenings, I already have model files…, No voice model now, Qwen voices, Kokoro voices | Next | Back");
      CheckBox box = null; Each(w, delegate(DependencyObject o) { var c = o as CheckBox; if (c != null && Name(c) == "Kokoro voices") box = c; });
      box.Focus(); box.IsChecked = true; Settle(); if (Name(Keyboard.FocusedElement) != "Kokoro voices" || !w.Want.Contains(Parts.Kokoro)) bad.AppendLine("keyboard: after switching a part on the focus is on " + Name(Keyboard.FocusedElement));
      Press(w, "\x001B"); expect("find, after Esc", "Next | Next, Cancel, Choose another folder, Repair or remove the mod, Look for a newer version | Next | Cancel");
      w.Pc = strong; w.Want = Parts.Advice(strong); w.PlacePage(); expect("place with terms", "Back | Back, Choose another folder, Shortcut on the desktop (the start menu gets one anyway), Read the terms, Read the terms, I am an adult, I have read these terms and I accept them |  | Back");
      Working(w); expect("busy", "Stop | Stop |  | ");
      w.AskStop(); expect("question", "Go on working | Go on working, Stop |  | Go on working");
      Press(w, "\x001B"); expect("busy, after Esc in the question", "Stop | Stop |  | ");
      w.Have = new State { Exists = true, Version = Installer.Version }; w.Already(); expect("already", "Add or remove parts | Add or remove parts, Remove the mod, Close, Repair, Look for a newer version | Add or remove parts | Close");
      w.Have.Version = "99.0.0"; w.Already(); expect("already, a newer one", "Close | Close, Remove the mod, Look for a newer version | Close | Close"); w.Have.Version = Installer.Version;
      w.Latest("9.1.0"); expect("a newer version", "Open the page | Open the page, Back | Open the page | Back"); w.Latest(Installer.Version); expect("the newest version", "Back | Back | Back | Back");
      w.Have.Units[State.Leaving] = "1"; w.Already(); expect("half gone", "Close | Close, Install it again, Go on removing |  | Close"); w.Have.Units.Clear();
      w.Remove(); expect("remove", "Keep it | Keep it, Also remove what is yours: 12 stageplays, settings, Also remove the stored DeepSeek and ElevenLabs keys, Remove |  | Keep it");
      w.Gone(new List<string>()); expect("gone", "Close | Close | Close | Close");
      win.Close(); File.WriteAllText(Path.Combine(dir, "keyboard.txt"), said.ToString());
    }

    static void Working(Wizard w) {
      w.Want = new List<string> { Parts.Picture, Parts.Ai, Parts.Kokoro }; w.Work = new Installer(w.At, w.Game ?? new GameFolder(), w.Want, w.Pc); w.Work.Now = "Fetch the acting voices"; w.Work.Note = "No connection to huggingface.co, next try in 4 s";
      for (int i = 0; i < w.Work.Steps.Count; i++) w.Work.Steps[i].State = i < 5 ? StepState.Done : i == 5 ? StepState.Active : StepState.Todo;
      w.Busy(false);
    }

    static void Shot(string name, Machine pc, Action<Wizard> prepare) {
      foreach (Size size in new[] { new Size(744, 701), new Size(584, 441) }) {
        if (size.Width < 700 && !new[] { "place", "parts-strong", "find-ok", "find-none", "done", "already", "remove", "ask", "busy" }.Contains(name)) continue;
        var w = new Wizard { Demo = true, Pc = pc, At = new Place(@"C:\Users\Alex\AppData\Local\Programs\Facade Remastered") }; prepare(w);
        var win = new Window { Content = w, WindowStyle = WindowStyle.None, ResizeMode = ResizeMode.NoResize, ShowInTaskbar = false, ShowActivated = false, Left = -9000, Top = -9000, Width = size.Width, Height = size.Height };
        win.Show(); Dispatcher.CurrentDispatcher.Invoke(new Action(delegate { }), DispatcherPriority.ApplicationIdle);
        string n = name + (size.Width < 700 ? "-smallest" : ""); Each(w, delegate(DependencyObject o) { Measure(n, o); });
        foreach (int pct in new[] { 100, 150 }) {
          var bmp = new RenderTargetBitmap((int)(w.ActualWidth * pct / 100), (int)(w.ActualHeight * pct / 100), 96.0 * pct / 100, 96.0 * pct / 100, PixelFormats.Pbgra32); bmp.Render(w);
          var enc = new PngBitmapEncoder(); enc.Frames.Add(BitmapFrame.Create(bmp)); using (FileStream f = File.Create(Path.Combine(dir, n + "@" + pct + ".png"))) enc.Save(f); files++;
        }
        win.Close();
      }
    }
    static void Each(DependencyObject o, Action<DependencyObject> a) { a(o); for (int i = 0; i < VisualTreeHelper.GetChildrenCount(o); i++) Each(VisualTreeHelper.GetChild(o, i), a); }
    static void Measure(string name, DependencyObject o) {
      var t = o as TextBlock; if (t == null || !t.IsVisible || t.Text.Length == 0) return; texts++;
      var c = new TextBlock { Text = t.Text, FontFamily = t.FontFamily, FontSize = t.FontSize, FontWeight = t.FontWeight, TextWrapping = t.TextWrapping, LineHeight = t.LineHeight, LineStackingStrategy = t.LineStackingStrategy };
      c.Measure(new Size(t.TextWrapping == TextWrapping.NoWrap ? double.PositiveInfinity : t.ActualWidth + 0.5, double.PositiveInfinity)); Geometry clip = System.Windows.Controls.Primitives.LayoutInformation.GetLayoutClip(t);
      if (c.DesiredSize.Width > t.ActualWidth + 1.5 || c.DesiredSize.Height > t.ActualHeight + 1.5 || clip != null && (clip.Bounds.Width < t.ActualWidth - 1 || clip.Bounds.Height < t.ActualHeight - 1)) bad.AppendLine(name + ": \"" + t.Text + "\" needs " + c.DesiredSize + ", has " + t.ActualWidth + "," + t.ActualHeight);
    }
  }
}
