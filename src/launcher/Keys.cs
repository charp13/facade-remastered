using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.NetworkInformation;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;

namespace FacadeLauncher {
  /// <summary>Keys as files encrypted by Windows for this user (DPAPI), the format the AI helper reads and writes.</summary>
  public static class Secret {
    public static string Load(string file) {
      try { return Encoding.UTF8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(file), null, DataProtectionScope.CurrentUser)).Trim(); }
      catch (Exception) { return ""; }
    }
    public static void Save(string file, string key) {
      Directory.CreateDirectory(Path.GetDirectoryName(file));
      File.WriteAllBytes(file, ProtectedData.Protect(Encoding.UTF8.GetBytes(key), null, DataProtectionScope.CurrentUser));
    }
    public static void Forget(string file) { if (File.Exists(file)) File.Delete(file); }
  }

  /// <summary>What is wrong: with the key itself (Refused, Credit, Lost), on the way (Offline, Slow, Busy), or on this PC (Helper).</summary>
  public enum KeyFault { Form, Refused, Credit, Offline, Slow, Busy, Helper, Lost, None }

  /// <summary>A key that could not be used, and why.</summary>
  public sealed class KeyTrouble {
    public KeyFault Fault; public string Why = "", Advice = "";      // Why: a plain sentence without a full stop, Advice: full sentences
    public KeyTrouble(KeyFault f, string why) { Fault = f; Why = why; }
    public KeyTrouble(KeyFault f, string why, string advice) { Fault = f; Why = why; Advice = advice; }
    /// <summary>The key may be fine; it could only not be asked about.</summary>
    public bool MayStore { get { return Fault != KeyFault.Form && Fault != KeyFault.Refused; } }
    public string Text { get { return char.ToUpperInvariant(Why[0]) + Why.Substring(1) + "." + (Advice.Length > 0 ? " " + Advice : ""); } }
  }

  /// <summary>One service whose key the window asks for.</summary>
  public sealed class KeyTexts {
    public string Service, Page, About, Variable = "";
    /// <summary>null = the key works.</summary>
    public Func<string, Action<string>, CancellationToken, KeyTrouble> Check;
    public Action<string> Store; public Action Forget;
    /// <summary>Puts right what KeyFault.Helper complains about; null on success. No repair here: null.</summary>
    public Func<Action<string>, CancellationToken, string> Mend;
    public bool FromEnvironment { get { return Variable.Length > 0 && (Environment.GetEnvironmentVariable(Variable) ?? "").Trim().Length > 0; } }
  }

  /// <summary>What went wrong on the way to a service, in the same words for all of them.</summary>
  public static class Net {
    public const string Unsafe = " is not safe (a virus scanner, a company network or a wrong clock on this PC can cause that)";
    public static bool Online { get { try { return NetworkInterface.GetIsNetworkAvailable(); } catch (Exception) { return true; } } }
    public static KeyTrouble Offline(string service) { return Online ? new KeyTrouble(KeyFault.Offline, service + " could not be reached", "Is this PC online?") : new KeyTrouble(KeyFault.Offline, "this PC is not connected to the internet"); }
    /// <summary>The service is not to blame, and neither is the key.</summary>
    public static bool OnTheWay(string why) { return new[] { "could not be reached", "in time", "not connected to the internet", Unsafe, "busy right now", "on its side" }.Any(delegate(string x) { return why.Contains(x); }); }
    public static KeyTrouble Why(WebException e, string service) {
      return e.Status == WebExceptionStatus.Timeout ? new KeyTrouble(KeyFault.Slow, service + " did not answer in time", "Try again in a moment.")
        : e.Status == WebExceptionStatus.TrustFailure || e.Status == WebExceptionStatus.SecureChannelFailure ? new KeyTrouble(KeyFault.Offline, "the connection to " + service + Unsafe) : Offline(service);
    }
  }

  /// <summary>
  /// The inside of the window for a key: enter, replace or forget it. The key is never shown. It is checked while the window is open, and when that
  /// fails, what was typed stays there.
  /// </summary>
  public sealed class KeyPanel : StackPanel {
    readonly KeyTexts t; readonly bool stored; readonly TextBlock says = Ui.Text("", 14, Pal.Muted); readonly DispatcherTimer patience = new DispatcherTimer { Interval = TimeSpan.FromSeconds(12) };
    CancellationTokenSource cts; string busy = "";
    public readonly PasswordBox Field = new PasswordBox();
    public readonly Button Ok, No, Site, Forget, Mend, Anyway;
    public Action Close = delegate { };
    public string Message { get { return says.Text; } }
    public bool Working { get { return cts != null; } }

    public KeyPanel(KeyTexts texts, bool hasOne) {
      t = texts; stored = hasOne;
      System.Windows.Automation.AutomationProperties.SetName(Field, t.Service + " API key"); System.Windows.Automation.AutomationProperties.SetLiveSetting(says, System.Windows.Automation.AutomationLiveSetting.Polite);
      Ok = Ui.Btn(stored ? "Replace key" : "Store key", "Main", delegate { Try(); }); No = Ui.Btn("Cancel", null, delegate { Stop(); Close(); });
      Site = Ui.Btn("Get a key", null, delegate { try { Process.Start(new ProcessStartInfo(t.Page) { UseShellExecute = true }); } catch (Exception e) { Say("Your browser did not open: " + e.Message + " The page is " + t.Page, true); } });
      Forget = Ui.Btn("Forget key", null, delegate { try { t.Forget(); Close(); } catch (Exception e) { Say("The key could not be removed: " + e.Message, true); } });
      Mend = Ui.Btn("Repair the AI helper (up to 40 MB)", null, delegate { Repair(); }); Anyway = Ui.Btn("Store it anyway", null, delegate { Put(Clean(Field.Password)); });
      Ok.IsDefault = true; No.IsCancel = true; Ok.IsEnabled = false; Forget.Visibility = stored ? Visibility.Visible : Visibility.Collapsed; Mend.Visibility = Anyway.Visibility = Visibility.Collapsed;
      Field.PasswordChanged += delegate { if (!Working) { Ok.IsEnabled = Clean(Field.Password).Length > 0; Offer(false, false); Say("", false); } };
      DataObject.AddPastingHandler(Field, delegate(object s, DataObjectPastingEventArgs e) {       // a copied line often brings a line end, quotes or its name along
        string x = e.SourceDataObject.GetData(DataFormats.UnicodeText) as string; if (x == null) return;
        e.DataObject = new DataObject(DataFormats.UnicodeText, Clean(x));
      });
      patience.Tick += delegate { patience.Stop(); if (Working) Say(busy + " This takes longer when the computer is busy.", false); };
      var row = new WrapPanel { Margin = new Thickness(0, 14, -10, -8) }; foreach (Button b in new[] { Mend, Ok, Anyway, No, Site, Forget }) row.Children.Add(Ui.M(b, 0, 0, 10, 8));
      Children.Add(Ui.Head("Your " + t.Service + " API key", 19));
      Children.Add(Ui.M(Ui.Text((stored ? "A key is stored. Paste another one to replace it. " : "Paste it here. ") + "It is encrypted for your Windows account and used only by this game.", 14, Pal.Text), 0, 6, 0, 0));
      Children.Add(Ui.M(Ui.Text(t.About, 13.5, Pal.Muted), 0, 6, 0, 0));
      if (t.FromEnvironment) Children.Add(Ui.M(Ui.Text("This PC also has a key in the environment variable " + t.Variable + ", and that one is used as long as it is there.", 13.5, Pal.Amber), 0, 6, 0, 0));
      Children.Add(Ui.M(Field, 0, 12, 0, 0)); says.Margin = new Thickness(2, 10, 0, 0); says.Visibility = Visibility.Collapsed; Children.Add(says); Children.Add(row);
      Margin = new Thickness(24, 20, 24, 22);
    }

    /// <summary>The key alone, whatever was copied with it.</summary>
    public static string Clean(string s) {
      s = (s ?? "").Trim().Trim('\uFEFF', '\u200B').Trim(); if (s.IndexOfAny(new[] { ' ', '\t', '\r', '\n', '=', ':', '"', '\'' }) < 0) return s;
      Match m = Regex.Match(s, @"sk[-_][A-Za-z0-9_-]{12,}"); return m.Success ? m.Value : s.Split('\r', '\n')[0].Trim().Trim('"', '\'').Trim();
    }

    public void Say(string s, bool bad) { says.Text = s; says.Foreground = Pal.B(bad ? Pal.Rose : Pal.Muted); says.Visibility = s.Length > 0 ? Visibility.Visible : Visibility.Collapsed; }
    void Offer(bool mend, bool anyway) { Mend.Visibility = mend ? Visibility.Visible : Visibility.Collapsed; Anyway.Visibility = anyway ? Visibility.Visible : Visibility.Collapsed; Mend.SetResourceReference(StyleProperty, "Main"); Ok.SetResourceReference(StyleProperty, mend ? (object)typeof(Button) : "Main"); }
    void Idle(bool idle) { Field.IsEnabled = Ok.IsEnabled = Forget.IsEnabled = Mend.IsEnabled = Anyway.IsEnabled = idle; }

    /// <summary>What did not work. The key stays in its field.</summary>
    public void Fail(KeyTrouble x) { Idle(true); Offer(x.Fault == KeyFault.Helper && t.Mend != null, x.MayStore); Say(x.Text, true); }
    public void Busy(string s) { Idle(false); Offer(false, false); busy = s.TrimEnd('.', '…') + "."; Say(busy, false); }

    /// <summary>However the window is closed: a check that still runs must not store anything any more.</summary>
    public void Stop() { patience.Stop(); if (cts != null) cts.Cancel(); }

    /// <summary>Runs something beside the window; a closed window hears nothing more of it.</summary>
    void Beside<T>(string what, Func<Action<string>, CancellationToken, T> work, Action<T> then, Func<Exception, T> wrong) {
      cts = new CancellationTokenSource(); CancellationTokenSource mine = cts; Busy(what); patience.Stop(); patience.Start();
      Action<string> say = delegate(string s) { Dispatcher.BeginInvoke(new Action(delegate { if (cts == mine && !mine.IsCancellationRequested) { busy = s.TrimEnd('.', '…') + "."; Say(busy, false); } })); };
      Task.Run(delegate {
        T r; try { r = work(say, mine.Token); } catch (Exception e) { r = wrong(e); }
        Dispatcher.BeginInvoke(new Action(delegate { if (cts != mine) return; cts = null; patience.Stop(); if (!mine.IsCancellationRequested) { Idle(true); then(r); } }));
      });
    }

    public void Try() {
      string key = Clean(Field.Password); if (Working || key.Length == 0) return;
      if (!Regex.IsMatch(key, "^[\\x21-\\x7e]{8,200}$")) { Fail(new KeyTrouble(KeyFault.Form, "this does not look like a key", "Copy it from the page of " + t.Service + " in one piece.")); Field.Focus(); return; }
      Beside("Checking the key with " + t.Service, delegate(Action<string> say, CancellationToken ct) { return t.Check(key, say, ct); }, delegate(KeyTrouble x) { if (x == null) Put(key); else { Fail(x); Field.Focus(); } },
        delegate(Exception e) { return new KeyTrouble(KeyFault.Busy, "the key could not be checked: " + e.Message.TrimEnd('.')); });
    }

    void Put(string key) {
      try { t.Store(key); } catch (Exception e) { Program.Log("key: " + e.GetType().Name); Idle(true); Say("The key could not be saved: " + e.Message, true); return; }
      Close();
    }

    void Repair() {
      if (Working) return;
      Beside("Repairing the AI helper", t.Mend, delegate(string bad) { if (bad == null) Try(); else { Offer(true, true); Say("The repair did not work: " + bad, true); } }, delegate(Exception e) { return e.Message; });
    }
  }

  public static class KeyDialog {
    /// <summary>Shows the window and returns when it is closed. Callable from any thread.</summary>
    public static void Show(KeyTexts t, bool stored) {
      Application.Current.Dispatcher.Invoke(new Action(delegate {
        var p = new KeyPanel(t, stored); Window w = Ui2.Small(t.Service + " key", p); p.Close = w.Close;
        w.Loaded += delegate { p.Field.Focus(); }; w.Closed += delegate { p.Stop(); };
        w.ShowDialog();
      }));
    }
  }

  public static class Ui2 {
    /// <summary>A small window over the launcher.</summary>
    public static Window Small(string title, FrameworkElement body) {
      var w = new Window { Title = title, SizeToContent = SizeToContent.Height, Width = 560, ResizeMode = ResizeMode.NoResize, WindowStartupLocation = WindowStartupLocation.CenterOwner, Background = Pal.B(Pal.Bg), ShowInTaskbar = false, Content = body };
      if (Application.Current.MainWindow != null && Application.Current.MainWindow.IsLoaded) w.Owner = Application.Current.MainWindow;
      System.Windows.Documents.TextElement.SetFontFamily(body, Pal.Ui); System.Windows.Documents.TextElement.SetForeground(body, Pal.B(Pal.Text));
      w.SourceInitialized += delegate { MainWindow.TintCaption(w); };
      return Unseen.Prepare(w);
    }

    /// <summary>One question with two answers; true = the first one.</summary>
    public static bool Ask(string title, string head, string text, string yes, string no) {
      bool r = false; Window w = null;
      w = Small(title, Question(head, text, yes, no, delegate(bool a) { r = a; w.Close(); }));
      w.ShowDialog(); return r;
    }
    public static StackPanel Question(string head, string text, string yes, string no, Action<bool> done) {
      Button a = Ui.Btn(yes, "Main", delegate { done(true); }), b = Ui.Btn(no, null, delegate { done(false); }); b.IsCancel = true;
      var row = new WrapPanel { Margin = new Thickness(0, 16, -10, -8) }; row.Children.Add(Ui.M(a, 0, 0, 10, 8)); row.Children.Add(Ui.M(b, 0, 0, 10, 8));
      return Ui.M(Ui.Stack(Ui.Head(head, 19), Ui.M(Ui.Text(text, 14, Pal.Text), 0, 6, 0, 0), row), 24, 20, 24, 22);
    }
  }
}
