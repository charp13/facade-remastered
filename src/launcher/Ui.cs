using System;
using System.Collections.Generic;
using System.Globalization;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Input;
using System.Windows.Media;

namespace FacadeLauncher {
  public sealed class Option {
    public string Id { get; set; }
    public string Title { get; set; }
    public string Note { get; set; }
    public string Group { get; set; }      // heading above it in the list, see Ui.Grouped
    public Visibility NoteVisible { get { return string.IsNullOrEmpty(Note) ? Visibility.Collapsed : Visibility.Visible; } }
    public string Small { get; set; }      // exact name in small letters
    public Visibility SmallVisible { get { return string.IsNullOrEmpty(Small) ? Visibility.Collapsed : Visibility.Visible; } }
    public bool Enabled { get; set; }      // false: only says why it cannot be chosen
    public Option(string id, string title, string note) { Id = id; Title = title; Note = note; Enabled = true; }
    public override string ToString() { return Title; }
  }

  public static class Ui {
    public static TextBlock Text(string s, double size, Color c) {
      return new TextBlock { Text = s, FontSize = size, Foreground = Pal.B(c), TextWrapping = TextWrapping.Wrap, LineHeight = Math.Round(size * 1.42), LineStackingStrategy = LineStackingStrategy.BlockLineHeight };
    }
    public static TextBlock Head(string s, double size) {
      return new TextBlock { Text = s, FontSize = size, FontFamily = Pal.Heads, FontWeight = FontWeights.Bold, Foreground = Pal.B(Pal.Text), TextWrapping = TextWrapping.Wrap };
    }
    public static Button Btn(string text, string style, Action click) {
      var b = new Button { Content = text };
      if (style != null) b.SetResourceReference(FrameworkElement.StyleProperty, style);
      if (click != null) b.Click += delegate { click(); };
      return b;
    }
    public static RadioButton Radio(object content, string style, string group, string name, Action check) {
      var r = new RadioButton { Content = content, GroupName = group };
      r.SetResourceReference(FrameworkElement.StyleProperty, style);
      AutomationProperties.SetName(r, name);
      r.Checked += delegate { check(); };
      return r;
    }
    public static CheckBox Toggle(string text, bool on, Action<bool> change) {
      var c = new CheckBox { Content = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap }, IsChecked = on, HorizontalAlignment = HorizontalAlignment.Left };
      AutomationProperties.SetName(c, text);
      c.Click += delegate { change(c.IsChecked == true); };
      return c;
    }

    public static ComboBox Combo(string name) {
      var c = new ComboBox();
      AutomationProperties.SetName(c, name);
      var sp = new FrameworkElementFactory(typeof(StackPanel));
      var t = new FrameworkElementFactory(typeof(TextBlock));
      t.SetBinding(TextBlock.TextProperty, new Binding("Title"));
      t.SetValue(TextBlock.TextWrappingProperty, TextWrapping.Wrap);
      t.SetValue(TextBlock.FontWeightProperty, FontWeights.SemiBold);
      var n = new FrameworkElementFactory(typeof(TextBlock));
      n.SetBinding(TextBlock.TextProperty, new Binding("Note"));
      n.SetBinding(UIElement.VisibilityProperty, new Binding("NoteVisible"));
      n.SetValue(TextBlock.TextWrappingProperty, TextWrapping.Wrap);
      n.SetValue(TextBlock.FontSizeProperty, 13.0);
      n.SetValue(UIElement.OpacityProperty, 0.82);
      n.SetValue(FrameworkElement.MarginProperty, new Thickness(0, 2, 0, 0));
      sp.AppendChild(t); sp.AppendChild(n);
      var x = new FrameworkElementFactory(typeof(TextBlock));
      x.SetBinding(TextBlock.TextProperty, new Binding("Small")); x.SetBinding(UIElement.VisibilityProperty, new Binding("SmallVisible"));
      x.SetValue(TextBlock.TextWrappingProperty, TextWrapping.Wrap); x.SetValue(TextBlock.FontSizeProperty, 12.0); x.SetValue(UIElement.OpacityProperty, 0.7);
      x.SetValue(FrameworkElement.MarginProperty, new Thickness(0, 1, 0, 0)); sp.AppendChild(x);
      c.ItemTemplate = new DataTemplate { VisualTree = sp };
      // the wheel scrolls the page; it must not silently change a closed drop-down
      c.PreviewMouseWheel += delegate(object s, MouseWheelEventArgs e) {
        if (c.IsDropDownOpen) return;
        e.Handled = true;
        var up = VisualTreeHelper.GetParent(c) as UIElement;
        if (up != null) up.RaiseEvent(new MouseWheelEventArgs(e.MouseDevice, e.Timestamp, e.Delta) { RoutedEvent = UIElement.MouseWheelEvent, Source = c });
      };
      return c;
    }

    /// <summary>Shows Option.Group as a heading above the entries that share it.</summary>
    public static ComboBox Grouped(ComboBox c) {
      var t = new FrameworkElementFactory(typeof(TextBlock));
      t.SetBinding(TextBlock.TextProperty, new Binding("Name"));
      t.SetValue(TextBlock.FontFamilyProperty, Pal.Heads); t.SetValue(TextBlock.FontWeightProperty, FontWeights.Bold); t.SetValue(TextBlock.FontSizeProperty, 14.0);
      t.SetValue(TextBlock.ForegroundProperty, Pal.B(Pal.Accent)); t.SetValue(TextBlock.TextWrappingProperty, TextWrapping.Wrap);
      t.SetValue(FrameworkElement.MarginProperty, new Thickness(10, 9, 10, 4));
      c.GroupStyle.Add(new GroupStyle { HeaderTemplate = new DataTemplate { VisualTree = t } });
      return c;
    }

    public static void Fill(ComboBox c, List<Option> items, string selected) {
      bool same = c.Items.Count == items.Count;
      for (int i = 0; same && i < items.Count; i++) {
        var o = (Option)c.Items[i];
        same = o.Id == items[i].Id && o.Title == items[i].Title && o.Note == items[i].Note && o.Group == items[i].Group && o.Small == items[i].Small && o.Enabled == items[i].Enabled;
      }
      if (!same) {
        if (c.IsDropDownOpen) return;
        if (c.GroupStyle.Count > 0) {
          var v = new ListCollectionView(new List<Option>(items));
          v.GroupDescriptions.Add(new PropertyGroupDescription("Group"));
          c.ItemsSource = v;
        } else {
          c.Items.Clear();
          foreach (Option o in items) c.Items.Add(o);
        }
      }
      foreach (Option o in c.Items) if (o.Id == selected) { if (c.SelectedItem != o) c.SelectedItem = o; return; }
      if (c.Items.Count > 0 && c.SelectedItem == null) c.SelectedIndex = 0;
    }

    /// <summary>A heading with a panel below it.</summary>
    public static FrameworkElement Section(string title, params UIElement[] kids) {
      StackPanel s = Stack(kids); s.Margin = new Thickness(16, 14, 16, 14);
      return Stack(M(Head(title, 16), 0, 12, 0, 6), Panel(s));
    }
    public static Box Panel(FrameworkElement inside) { return new Box { Fill = Pal.B(Pal.Panel), Child = inside }; }

    public static StackPanel Stack(params UIElement[] kids) { var s = new StackPanel(); foreach (UIElement k in kids) s.Children.Add(k); return s; }
    public static StackPanel Row(params UIElement[] kids) { var s = Stack(kids); s.Orientation = Orientation.Horizontal; return s; }
    public static T M<T>(T e, double l, double t, double r, double b) where T : FrameworkElement { e.Margin = new Thickness(l, t, r, b); return e; }

    /// <summary>Two or three columns: fixed label, stretching control, optional button.</summary>
    public static Grid Field(string label, UIElement control, UIElement extra) { return Field(label, control, extra, false); }
    public static Grid Field(string label, UIElement control, UIElement extra, bool top) {
      var g = new Grid { Margin = new Thickness(0, 0, 0, 10) };
      g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(118) });
      g.ColumnDefinitions.Add(new ColumnDefinition());
      g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
      TextBlock t = Text(label, 14, Pal.Text); t.VerticalAlignment = top ? VerticalAlignment.Top : VerticalAlignment.Center; t.Margin = new Thickness(0, top ? 9 : 0, 12, 0);
      g.Children.Add(t);
      Grid.SetColumn(control, 1); g.Children.Add(control);
      if (extra != null) { Grid.SetColumn(extra, 2); ((FrameworkElement)extra).Margin = new Thickness(10, 0, 0, 0); g.Children.Add(extra); }
      return g;
    }

    public static ScrollViewer Scroll(FrameworkElement content) {
      return new ScrollViewer { Content = content, VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
    }
  }

  /// <summary>
  /// The one place every window of this program goes through, last of all before it is shown. Switched on by tests, review pictures and --unseen: then a window lies far away from
  /// every monitor and stays there (Windows moves a dialog back to a screen when it is centred over an owner), is transparent, never active and not in the taskbar.
  /// </summary>
  public static class Unseen {
    public static bool On;
    [System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential)] struct Pos { public IntPtr h, after; public int x, y, w, t; public uint flags; }

    public static Window Prepare(Window w) {
      if (!On) return w;
      w.WindowStartupLocation = WindowStartupLocation.Manual; w.Left = w.Top = Backstage.Far; w.ShowActivated = false; w.ShowInTaskbar = false;
      w.SourceInitialized += delegate {
        IntPtr h = new System.Windows.Interop.WindowInteropHelper(w).Handle; Backstage.Vanish(h);
        System.Windows.Interop.HwndSource.FromHwnd(h).AddHook(delegate(IntPtr a, int msg, IntPtr b, IntPtr l, ref bool done) {
          if (msg != 0x46) return IntPtr.Zero;          // about to be moved, by whomever
          var p = (Pos)System.Runtime.InteropServices.Marshal.PtrToStructure(l, typeof(Pos)); if ((p.flags & 2) != 0) return IntPtr.Zero;
          p.x = p.y = Backstage.Far; System.Runtime.InteropServices.Marshal.StructureToPtr(p, l, false); return IntPtr.Zero;
        });
      };
      return w;
    }
  }
}
