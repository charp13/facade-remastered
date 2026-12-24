using System;
using System.ComponentModel;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;

namespace FacadeLauncher {
  public static class Pal {
    public static readonly Color Bg = C(0x1f, 0x22, 0x26), Panel = C(0x29, 0x2d, 0x33), Raised = C(0x3a, 0x40, 0x49), Edge = C(0x49, 0x51, 0x5c), Well = C(0x16, 0x18, 0x1b),
      Text = C(0xf1, 0xf3, 0xf5), Muted = C(0xb6, 0xbd, 0xc7), Accent = C(0x86, 0xb6, 0xf6), Blue = C(0xc5, 0xdc, 0xff),
      Green = C(0x86, 0xcf, 0x92), Amber = C(0xec, 0xcb, 0x4e), Rose = C(0xff, 0x9a, 0x94);
    static Color C(byte r, byte g, byte b) { return Color.FromRgb(r, g, b); }
    public static SolidColorBrush B(Color c) { var b = new SolidColorBrush(c); b.Freeze(); return b; }
    public static SolidColorBrush B(byte r, byte g, byte b) { return B(C(r, g, b)); }
    public static Color State(CheckState s) { return s == CheckState.Ok ? Green : s == CheckState.Warn ? Amber : s == CheckState.Fail ? Rose : Blue; }
    public static readonly FontFamily Heads = new FontFamily("Comic Sans MS, Segoe Print, Segoe UI");      // fonts of Windows, none is part of the program
    public static readonly FontFamily Ui = new FontFamily("Segoe UI");
    public static bool Motion { get { return SystemParameters.ClientAreaAnimation && !Fx.Still; } }
  }

  /// <summary>
  /// One computed visual state for every custom control, so hover, focus and pressed look the same everywhere (and can be
  /// forced for the review sheet).
  /// </summary>
  public static class Fx {
    public static bool Still;   // no animations: used while rendering review images

    public static readonly DependencyProperty StateProperty = DependencyProperty.RegisterAttached("State", typeof(string), typeof(Fx), new PropertyMetadata("normal"));
    public static string GetState(DependencyObject o) { return (string)o.GetValue(StateProperty); }
    public static void SetState(DependencyObject o, string v) { o.SetValue(StateProperty, v); }

    public static readonly DependencyProperty FocusProperty = DependencyProperty.RegisterAttached("Focus", typeof(bool), typeof(Fx), new PropertyMetadata(false));
    public static bool GetFocus(DependencyObject o) { return (bool)o.GetValue(FocusProperty); }
    public static void SetFocus(DependencyObject o, bool v) { o.SetValue(FocusProperty, v); }

    public static readonly DependencyProperty ForceProperty = DependencyProperty.RegisterAttached("Force", typeof(string), typeof(Fx),
      new PropertyMetadata("", delegate(DependencyObject o, DependencyPropertyChangedEventArgs e) { Update(o as Control); }));
    public static string GetForce(DependencyObject o) { return (string)o.GetValue(ForceProperty); }
    public static void SetForce(DependencyObject o, string v) { o.SetValue(ForceProperty, v); }

    public static readonly DependencyProperty TrackProperty = DependencyProperty.RegisterAttached("Track", typeof(bool), typeof(Fx), new PropertyMetadata(false, OnTrack));
    public static bool GetTrack(DependencyObject o) { return (bool)o.GetValue(TrackProperty); }
    public static void SetTrack(DependencyObject o, bool v) { o.SetValue(TrackProperty, v); }

    static void OnTrack(DependencyObject o, DependencyPropertyChangedEventArgs e) {
      var c = o as Control;
      if (c == null || !(bool)e.NewValue) return;
      c.MouseEnter += delegate { Update(c); };
      c.MouseLeave += delegate { Update(c); };
      c.IsEnabledChanged += delegate { Update(c); };
      c.IsKeyboardFocusWithinChanged += delegate { Update(c); };
      c.PreviewKeyDown += delegate { c.Dispatcher.BeginInvoke(new Action(delegate { Update(c); })); };
      if (c is ButtonBase) DependencyPropertyDescriptor.FromProperty(ButtonBase.IsPressedProperty, typeof(ButtonBase)).AddValueChanged(c, delegate { Update(c); });
      Update(c);
    }

    static void Update(Control c) {
      if (c == null) return;
      string f = GetForce(c), s;
      var b = c as ButtonBase;
      if (f == "hover" || f == "pressed" || f == "disabled") s = f;
      else if (!c.IsEnabled) s = "disabled";
      else if (b != null && b.IsPressed) s = "pressed";
      else s = c.IsMouseOver ? "hover" : "normal";
      SetState(c, s);
      SetFocus(c, f == "focus" || (c.IsKeyboardFocusWithin && InputManager.Current.MostRecentInputDevice is KeyboardDevice));
    }
  }

  /// <summary>A plain panel with round corners, a thin edge and, for the keyboard focus, a ring around it.</summary>
  public class Box : Decorator {
    static DependencyProperty Reg(string n, Type t, object def) {
      return DependencyProperty.Register(n, t, typeof(Box), new FrameworkPropertyMetadata(def, FrameworkPropertyMetadataOptions.AffectsRender | FrameworkPropertyMetadataOptions.AffectsMeasure));
    }
    public static readonly DependencyProperty FillProperty = Reg("Fill", typeof(Brush), null);
    public static readonly DependencyProperty EdgeProperty = Reg("Edge", typeof(Brush), Pal.B(Pal.Edge));
    public static readonly DependencyProperty RingProperty = Reg("Ring", typeof(Brush), null);
    public static readonly DependencyProperty ThicknessProperty = Reg("Thickness", typeof(double), 1.0);
    public static readonly DependencyProperty RadiusProperty = Reg("Radius", typeof(double), 6.0);
    public static readonly DependencyProperty PaddingProperty = Reg("Padding", typeof(Thickness), new Thickness(0));
    public Brush Fill { get { return (Brush)GetValue(FillProperty); } set { SetValue(FillProperty, value); } }
    public Brush Edge { get { return (Brush)GetValue(EdgeProperty); } set { SetValue(EdgeProperty, value); } }
    public Brush Ring { get { return (Brush)GetValue(RingProperty); } set { SetValue(RingProperty, value); } }
    public double Thickness { get { return (double)GetValue(ThicknessProperty); } set { SetValue(ThicknessProperty, value); } }
    public double Radius { get { return (double)GetValue(RadiusProperty); } set { SetValue(RadiusProperty, value); } }
    public Thickness Padding { get { return (Thickness)GetValue(PaddingProperty); } set { SetValue(PaddingProperty, value); } }

    protected override Size MeasureOverride(Size a) {
      Thickness p = Padding;
      double w = p.Left + p.Right, h = p.Top + p.Bottom;
      if (Child == null) return new Size(w, h);
      Child.Measure(new Size(Math.Max(0, a.Width - w), Math.Max(0, a.Height - h)));
      return new Size(Child.DesiredSize.Width + w, Child.DesiredSize.Height + h);
    }
    protected override Size ArrangeOverride(Size s) {
      Thickness p = Padding;
      if (Child != null) Child.Arrange(new Rect(p.Left, p.Top, Math.Max(0, s.Width - p.Left - p.Right), Math.Max(0, s.Height - p.Top - p.Bottom)));
      return s;
    }

    protected override void OnRender(DrawingContext d) {
      double w = ActualWidth, h = ActualHeight, t = Thickness / 2, r = Math.Min(Radius, Math.Min(w, h) / 2);
      if (w < 1 || h < 1) return;
      if (Ring != null) d.DrawRoundedRectangle(null, new Pen(Ring, 2), new Rect(-2, -2, w + 4, h + 4), r + 2, r + 2);
      d.DrawRoundedRectangle(Fill, Edge != null && Thickness > 0 ? new Pen(Edge, Thickness) : null, new Rect(t, t, Math.Max(0, w - 2 * t), Math.Max(0, h - 2 * t)), r, r);
    }
  }

  /// <summary>State mark: tick, exclamation mark, cross, dot, or a turning arc while busy.</summary>
  public sealed class Glyph : FrameworkElement {
    public static readonly DependencyProperty KindProperty = DependencyProperty.Register("Kind", typeof(string), typeof(Glyph),
      new FrameworkPropertyMetadata("todo", FrameworkPropertyMetadataOptions.AffectsRender, delegate(DependencyObject o, DependencyPropertyChangedEventArgs e) { ((Glyph)o).Spin(); }));
    static readonly DependencyProperty AngleProperty = DependencyProperty.Register("Angle", typeof(double), typeof(Glyph), new FrameworkPropertyMetadata(0.0, FrameworkPropertyMetadataOptions.AffectsRender));
    public string Kind { get { return (string)GetValue(KindProperty); } set { SetValue(KindProperty, value); } }
    public Glyph() { Width = Height = 22; IsVisibleChanged += delegate { Spin(); }; }
    void Spin() {
      if (Kind == "busy" && IsVisible && Pal.Motion) BeginAnimation(AngleProperty, new DoubleAnimation(0, 360, TimeSpan.FromSeconds(1.1)) { RepeatBehavior = RepeatBehavior.Forever });
      else BeginAnimation(AngleProperty, null);
    }
    public static string For(CheckState s) { return s == CheckState.Ok ? "ok" : s == CheckState.Warn ? "warn" : s == CheckState.Fail ? "fail" : s == CheckState.Busy ? "busy" : "info"; }

    protected override void OnRender(DrawingContext d) {
      double k = ActualWidth / 22;
      d.PushTransform(new ScaleTransform(k, k));
      string t = Kind;
      Color c = t == "ok" ? Pal.Green : t == "warn" ? Pal.Amber : t == "fail" ? Pal.Rose : t == "todo" ? Color.FromRgb(0x8e, 0x95, 0x9e) : Pal.Blue;
      var pen = new Pen(Pal.B(c), 2.4) { StartLineCap = PenLineCap.Round, EndLineCap = PenLineCap.Round, LineJoin = PenLineJoin.Round };
      Geometry g = null;
      if (t == "ok") g = Geometry.Parse("M4,11.5 L9,16.5 L18,6");
      else if (t == "fail") g = Geometry.Parse("M5.5,5.5 L16.5,16.5 M16.5,5.5 L5.5,16.5");
      else if (t == "warn") g = Geometry.Parse("M11,4 L11,12.5 M11,17.5 L11,17.6");
      else if (t == "info") g = Geometry.Parse("M11,10 L11,17.5 M11,5 L11,5.1");
      if (g != null) d.DrawGeometry(null, pen, g);
      else if (t == "busy") {
        d.PushTransform(new RotateTransform((double)GetValue(AngleProperty), 11, 11));
        Geometry a = Geometry.Parse("M11,3.5 A7.5,7.5 0 1 1 3.8,9");
        d.DrawGeometry(null, pen, a);
        d.Pop();
      } else d.DrawEllipse(null, new Pen(Pal.B(c), 2), new Point(11, 11), 5, 5);
      d.Pop();
    }
  }
}
