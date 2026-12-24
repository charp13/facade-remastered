using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Interop;

namespace FacadeLauncher {
  /// <summary>The saved evenings: read them, find them, and keep a copy in a folder of one's own. Nothing can be deleted here.</summary>
  public sealed class PlaysPage : DockPanel {
    readonly AppModel m; readonly Action<string> go;
    readonly TextBlock summary = Ui.Text("", 14.5, Pal.Muted), state = Ui.Text("", 13.5, Pal.Muted), moved = Ui.Text("", 14, Pal.Text), none = Ui.Text("", 14.5, Pal.Text), off = Ui.Text("", 14, Pal.Text);
    readonly StackPanel list = new StackPanel(); readonly Box box, quiet, told; readonly Button again, instead, more; readonly CheckBox keep;
    readonly SettingRow copyRow, folderRow, olderRow; const int Step = 25; int shown = Step; string shape;

    public Button Fetch, Change, OpenCopies, Again, Understood; public Button Instead { get { return instead; } } public bool Told { get { return told.IsVisible; } }
    public CheckBox Copy { get { return keep; } }
    public string State { get { return state.Text; } }

    public PlaysPage(AppModel model, Action<string> navigate) {
      m = model; go = navigate;
      var head = new Grid { Margin = new Thickness(28, 6, 28, 8) }; head.ColumnDefinitions.Add(new ColumnDefinition()); head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      head.Children.Add(Ui.Stack(Ui.Head("Stageplays", 21), Ui.M(summary, 0, 2, 16, 0)));
      Button folder = Ui.Btn("Open the folder", null, delegate { m.OpenFolder(m.Paths.Stageplays); }); folder.VerticalAlignment = VerticalAlignment.Top; Grid.SetColumn(folder, 1); head.Children.Add(folder);
      SetDock(head, Dock.Top); Children.Add(head);

      keep = Ui.Toggle("On", false, delegate(bool yes) { m.Set.KeepCopy = yes ? "true" : "false"; m.Save(); m.Keep(); }); AutomationProperties.SetName(keep, "Also keep a copy"); var word = (TextBlock)keep.Content;
      copyRow = new SettingRow("Also keep a copy", delegate { return m.Plays.On(m.Set) ? "Every evening is also saved in a folder of yours. It stays there, whatever happens to the game." : "Saves every evening in a folder of yours as well."; }, keep,
        delegate { return m.Set.Transcripts ? null : "New evenings are not saved at the moment, so there is nothing to copy."; }, delegate { keep.IsChecked = m.Plays.On(m.Set); word.Text = keep.IsChecked == true ? "On" : "Off"; });
      Change = Ui.Btn("Choose a folder", null, Pick); OpenCopies = Ui.Btn("Open", null, delegate { string d = Stageplays.Dir(m.Set); if (Directory.Exists(d)) m.OpenFolder(d); else m.Keep(); });
      folderRow = new SettingRow("Folder for the copies", delegate { return Stageplays.Nice(Stageplays.Dir(m.Set)); }, Ui.Row(Change, Ui.M(OpenCopies, 8, 0, 0, 0)), null, delegate { folderRow.ToolTip = Stageplays.Dir(m.Set); });
      Again = again = Ui.Btn("Make it again", "Link", delegate { string d = Stageplays.Dir(m.Set); if (m.Kept != null && m.Kept.Gone) m.Plays.Forget(d); m.Keep(); }); again.HorizontalAlignment = HorizontalAlignment.Left; again.Margin = new Thickness(-5, 0, 0, 0);
      instead = Ui.Btn("Use your own user folder", "Link", delegate { Use(Stageplays.HomeDir); }); instead.HorizontalAlignment = HorizontalAlignment.Left; instead.Margin = new Thickness(6, 0, 0, 0);
      StackPanel how = Ui.Stack(state, Ui.Row(again, instead)); how.Margin = new Thickness(16, 0, 16, 11);
      Fetch = Ui.Btn("Fetch them", null, delegate { m.FetchPlays(); }); Fetch.HorizontalAlignment = HorizontalAlignment.Left;
      olderRow = new SettingRow("Older stageplays", delegate { return m.Fetched.Length > 0 ? m.Fetched : "Fetches what the original game has saved on this PC, also what Windows hides from you. The originals stay where they are."; }, Fetch, delegate { return m.Fetching ? "Looking for them…" : null; }, delegate { });
      var top = new StackPanel { Margin = new Thickness(0, 4, 0, 4) }; foreach (UIElement e in new UIElement[] { copyRow, folderRow, how, Thin(), olderRow }) top.Children.Add(e);

      Button back = Ui.Btn("Save them again", null, delegate { m.Set.Transcripts = true; m.Save(); m.Keep(); }); back.HorizontalAlignment = HorizontalAlignment.Left;
      StackPanel q = Ui.Stack(off, Ui.M(back, 0, 8, 0, 0)); q.Margin = new Thickness(16, 12, 16, 14); quiet = Ui.Panel(q); quiet.Margin = new Thickness(0, 0, 0, 12);
      off.Text = "“Keep transcripts” is switched off under Settings, “Advanced”. New evenings are not saved as scripts; only the old game's own short record of what you typed is left here.";

      Understood = Ui.Btn("All right", null, delegate { m.Set.CopyHome = "true"; m.Save(); }); Understood.HorizontalAlignment = HorizontalAlignment.Left;
      StackPanel tell = Ui.Stack(moved, Ui.M(Understood, 0, 8, 0, 0)); tell.Margin = new Thickness(16, 12, 16, 14); told = Ui.Panel(tell); told.Margin = new Thickness(0, 0, 0, 12);

      box = Ui.Panel(list); more = Ui.Btn("Show more", null, delegate { shown += Step; Update(); }); more.HorizontalAlignment = HorizontalAlignment.Left; more.Margin = new Thickness(0, 12, 0, 0);
      StackPanel all = Ui.Stack(quiet, told, Ui.Panel(top), Ui.M(Ui.Head("Your evenings", 16), 0, 16, 0, 6), none, box, more); all.Margin = new Thickness(28, 2, 28, 24);
      Children.Add(Ui.Scroll(all));
      Update();
    }

    static Border Thin() { return new Border { Height = 1, Background = Pal.B(Pal.Edge), Margin = new Thickness(16, 0, 16, 0) }; }

    void Pick() {
      string d = FolderDialog.Ask(Window.GetWindow(this), "Where should the copies go?", Stageplays.Dir(m.Set)); if (d == null) return;
      Use(d);
    }
    /// <summary>The player chose this folder: everything is copied there, the old one stays as it is. From now on it is never replaced.</summary>
    public void Use(string dir) { m.Set.CopyDir = dir; m.Set.KeepCopy = "true"; m.Save(); m.Keep(); }

    public void Update() {
      List<Play> l = m.Shelf; Kept k = m.Kept; bool on = m.Plays.On(m.Set) && m.Set.Transcripts;
      summary.Text = l == null ? "Looking…" : (l.Count == 0 ? "" : l.Count == 1 ? "One evening is saved. " : l.Count.ToString("N0", CultureInfo.InvariantCulture) + " evenings are saved. ") + "Every script is always kept in the game's own folder, whatever you choose below: " + m.Paths.Stageplays + ". This launcher never deletes one.";
      quiet.Visibility = m.Set.Transcripts ? Visibility.Collapsed : Visibility.Visible;
      told.Visibility = on && m.Set.CopyDir.Length == 0 && m.Set.CopyHome == "new" ? Visibility.Visible : Visibility.Collapsed;
      moved.Text = "Windows protects your Documents folder from programs it does not know, so the copies are in your own user folder: " + Stageplays.HomeDir + ". You can choose another folder at any time.";
      copyRow.Update(); folderRow.Update(); olderRow.Update(); folderRow.Visibility = on ? Visibility.Visible : Visibility.Collapsed;

      bool fits = k != null && on && k.On && string.Equals(k.Dir, Stageplays.Dir(m.Set), StringComparison.OrdinalIgnoreCase), bad = fits && k.Error != null && !m.Keeping; int n = fits ? k.Files.Count : 0;
      state.Text = !on ? "" : m.Keeping || !fits ? "Copying…" : bad ? k.Error + " The evenings themselves are safe in the game's own folder." : (n == 0 ? "The folder is made with the first evening." : n == 1 ? "One evening is there." : n.ToString("N0", CultureInfo.InvariantCulture) + " evenings are there.") + (k.Waiting > 0 ? " The last one is just being written." : "");
      state.Foreground = Pal.B(bad ? Pal.Rose : Pal.Muted); state.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
      instead.Visibility = bad && k.Refused && !string.Equals(k.Dir, Stageplays.HomeDir, StringComparison.OrdinalIgnoreCase) ? Visibility.Visible : Visibility.Collapsed;
      again.Visibility = bad ? Visibility.Visible : Visibility.Collapsed; again.Content = bad && k.Gone ? "Make it again" : "Try again";

      none.Text = l == null ? "" : "There is none yet. Spend an evening with Grace and Trip, and its script is here when you close the game."; none.Visibility = l != null && l.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
      box.Visibility = l != null && l.Count > 0 ? Visibility.Visible : Visibility.Collapsed; if (l == null) return;
      List<Play> page = l.Take(shown).ToList(); string s = string.Join("|", page.Select(delegate(Play p) { return p.Key + p.Text.Minutes; }).ToArray()); if (s == shape) return; shape = s;
      list.Children.Clear(); foreach (Play p in page) { if (list.Children.Count > 0) list.Children.Add(Thin()); list.Children.Add(Row(p)); }
      more.Visibility = l.Count > shown ? Visibility.Visible : Visibility.Collapsed; more.Content = "Show " + Math.Min(Step, Math.Max(1, l.Count - shown)) + " more";
    }

    public static string Title(Evening e) { return e.Title.Length > 0 ? e.Title : e.Lines == 0 ? "A silent evening" : "An evening with Grace and Trip"; }

    FrameworkElement Row(Play p) {
      Evening e = p.Text; string title = Title(e);
      TextBlock t = Ui.Text(title, 14.5, Pal.Text); t.FontWeight = FontWeights.SemiBold;
      var facts = new List<string> { p.Date.ToString("dddd d MMMM yyyy, HH:mm", CultureInfo.GetCultureInfo("en-GB")) }; facts.AddRange(LaunchPage.Facts(e));
      StackPanel left = Ui.Stack(t, Ui.Text(string.Join("  ·  ", facts.ToArray()), 13.5, Pal.Muted)); if (e.Ending.Length > 0) left.Children.Add(Ui.M(Ui.Text(e.Ending.EndsWith(".") ? e.Ending : e.Ending + ".", 13.5, Pal.Text), 0, 2, 0, 0));
      left.VerticalAlignment = VerticalAlignment.Center; left.Margin = new Thickness(0, 0, 16, 0);
      Button read = Ui.Btn("Read", null, delegate { m.OpenFile(p.File); }), show = Ui.Btn("Show in Explorer", null, delegate { m.ShowFile(p.File); });
      string which = title + ", " + facts[0]; AutomationProperties.SetName(read, "Read " + which); AutomationProperties.SetName(show, "Show in Explorer: " + which);
      StackPanel right = Ui.Row(read, Ui.M(show, 8, 0, 0, 0)); right.VerticalAlignment = VerticalAlignment.Center; Grid.SetColumn(right, 1);
      var g = new Grid { Margin = new Thickness(16, 10, 14, 11) }; g.ColumnDefinitions.Add(new ColumnDefinition()); g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto }); g.Children.Add(left); g.Children.Add(right);
      return g;
    }
  }

  /// <summary>Windows' own window for choosing a folder.</summary>
  public static class FolderDialog {
    [ComImport, Guid("DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7")] class Dialog { }
    [ComImport, Guid("42f85136-db7e-439c-85f1-e4075d135fc8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IFileDialog {
      [PreserveSig] int Show(IntPtr owner); void SetFileTypes(uint n, IntPtr t); void SetFileTypeIndex(uint i); void GetFileTypeIndex(out uint i); void Advise(IntPtr e, out uint c); void Unadvise(uint c);
      void SetOptions(uint o); void GetOptions(out uint o); void SetDefaultFolder(IShellItem i); void SetFolder(IShellItem i); void GetFolder(out IShellItem i); void GetCurrentSelection(out IShellItem i);
      void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string s); void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string s); void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string s); void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string s); void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string s); void GetResult(out IShellItem i);
    }
    [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellItem { void BindToHandler(IntPtr b, ref Guid h, ref Guid i, out IntPtr p); void GetParent(out IShellItem i); void GetDisplayName(uint kind, [MarshalAs(UnmanagedType.LPWStr)] out string s); }
    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)] static extern void SHCreateItemFromParsingName(string path, IntPtr b, ref Guid id, [MarshalAs(UnmanagedType.Interface)] out IShellItem i);

    /// <summary>null when cancelled.</summary>
    public static string Ask(Window owner, string title, string start) {
      try {
        var d = (IFileDialog)new Dialog(); d.SetOptions(0x20 | 0x40 | 0x800); d.SetTitle(title);       // folders only, real folders, must exist
        try { while (start != null && !Directory.Exists(start)) start = Path.GetDirectoryName(start); if (start != null) { Guid id = typeof(IShellItem).GUID; IShellItem at; SHCreateItemFromParsingName(start, IntPtr.Zero, ref id, out at); d.SetFolder(at); } } catch (Exception) { }
        if (d.Show(owner == null ? IntPtr.Zero : new WindowInteropHelper(owner).Handle) != 0) return null;
        IShellItem i; d.GetResult(out i); string s; i.GetDisplayName(0x80058000, out s); return s;
      } catch (COMException e) { Program.Log("folder window: " + e.Message); return null; }
    }
  }
}
