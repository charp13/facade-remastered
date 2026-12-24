// Everything the mod writes on the game picture: subtitles, the title card, the epilogue and short notices. Each is a
// layered, click-through, never-activated window of its own, drawn with GDI+ and per-pixel alpha, faded as a whole.
// Commands (handled in FacadeOverlayHelper.HandleCommand; text with \uXXXX escapes, ms includes the fades):
//   SUBTITLE <ms> <G|T|P|N> <text>   a spoken line above the typing line; a new one replaces the old one. N = NOTICE.
//   TITLE <ms> <text>                title card, upper half; ms 0 = 3000
//   EPILOGUE <ms> <text>             centred on the picture; ms 0 = 60 per character, at least 6000
//   NOTICE <ms> <text>               small, top centre; ms 0 = 60 per character, at least 3000
//   SUBSTYLE <percent> <0|1> <0|1>   size of the spoken lines, the name before them, the dark band behind them
//   an empty text takes that one away; SUBCLEAR takes the subtitle away, CARDCLEAR title, epilogue and notice
//   ASK <text>                       a question, upper left corner: "statement|1 option|2 option". Stays until ASK comes without text.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace FacadeMod
{
    internal static class Subtitles
    {
        sealed class Item { public char Who; public string Text; public long From, Until; public int In, Out; public float Start; }

        sealed class Layer
        {
            public readonly char Kind;      // S subtitle, T title, E epilogue, N notice, A question
            public Item Now;                // guarded by Lock
            public IntPtr Wnd, Mem, Bits, Old;
            public int X, Y, W, H, Alpha = -1;
            public string Drawn; public bool Visible;
            public Layer(char kind) { Kind = kind; }
            public void Free() { if (Mem != IntPtr.Zero) { SelectObject(Mem, Old); DeleteObject(Bits); DeleteDC(Mem); Mem = IntPtr.Zero; } }
        }

        static readonly object Lock = new object();
        static readonly Layer[] layers = { new Layer('E'), new Layer('T'), new Layer('S'), new Layer('N'), new Layer('A') };
        static Thread thread;
        static Func<IntPtr> gameWindow;
        static Func<bool> mayShow;
        static Func<long> now;
        static Action<string> report;
        static int errors;
        static WndProc proc; // keeps the delegate alive

        public static void Init(Func<IntPtr> game, Func<bool> show, Func<long> clock, Action<string> onError) { gameWindow = game; mayShow = show; now = clock; report = onError; }

        static void Fail(Exception e) { if (errors++ < 5) report(e.GetType().Name + ": " + e.Message); }

        static Layer Get(char kind) { foreach (Layer l in layers) if (l.Kind == kind) return l; return null; }

        static float Alpha(Item i, long t)
        {
            float a = Math.Min(i.Start + (t - i.From) / (float)i.In, (i.Until - t) / (float)i.Out);
            return a < 0 ? 0 : a > 1 ? 1 : a;
        }

        public static void Show(int ms, char who, string escaped)
        {
            if (who == 'N') { Card('N', ms, escaped); return; }
            Put('S', ms, who, Unescape(escaped).Trim(), 130, 200);
        }

        public static void Card(char kind, int ms, string escaped)
        {
            string text = Unescape(escaped).Trim();
            int read = 60 * text.Length;
            if (ms <= 0) ms = kind == 'T' ? 3000 : Math.Max(kind == 'E' ? 6000 : 3000, read);
            Put(kind, ms, kind, text, kind == 'N' ? 250 : 900, kind == 'N' ? 400 : 900);
        }

        public static void Ask(string escaped) { Put('A', Forever, 'A', Unescape(escaped).Trim(), 250, 250); }

        const int Forever = int.MaxValue;

        static void Put(char kind, int ms, char who, string text, int fadeIn, int fadeOut)
        {
            lock (Lock)
            {
                Layer l = Get(kind); long t = now();
                if (text.Length == 0) { Leave(l, who, t); return; }
                if (ms != Forever) ms = Math.Max(300, Math.Min(ms, 120000));
                Item i = new Item { Who = who, Text = text, From = t, Until = ms == Forever ? long.MaxValue / 2 : t + ms, In = Math.Min(fadeIn, ms / 3), Out = Math.Min(fadeOut, ms / 3) };
                // a line that follows another one does not blink: it starts where the old one was
                if (l.Now != null && l.Now.Until > t) i.Start = Alpha(l.Now, t) * 0.6f;
                l.Now = i;
                if (thread == null)
                {
                    thread = new Thread(Loop); thread.IsBackground = true; thread.Name = "subtitles";
                    thread.SetApartmentState(ApartmentState.STA); thread.Start();
                }
            }
        }

        static void Leave(Layer l, char who, long t)
        {
            if (l.Now != null && (l.Kind != 'S' || l.Now.Who == who || who == '*')) l.Now.Until = Math.Min(l.Now.Until, t + (long)(l.Now.Out * Alpha(l.Now, t)));
        }

        static volatile int size = 100, styled; static volatile bool names = true, plate = true;

        /// <summary>How the spoken lines look; a line on the picture changes at once.</summary>
        public static void Style(int percent, bool withNames, bool withPlate) { size = Math.Max(60, Math.Min(200, percent)); names = withNames; plate = withPlate; styled++; }

        public static void Clear() { lock (Lock) Leave(Get('S'), '*', now()); }
        public static void ClearCards() { lock (Lock) foreach (Layer l in layers) if (l.Kind != 'S' && l.Kind != 'A') Leave(l, '*', now()); }

        static string Unescape(string s)
        {
            StringBuilder b = new StringBuilder(s.Length);
            for (int i = 0; i < s.Length; i++)
            {
                int v;
                if (s[i] == '\\' && i + 5 < s.Length && s[i + 1] == 'u' && int.TryParse(s.Substring(i + 2, 4), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out v))
                { b.Append((char)v); i += 5; }
                else b.Append(s[i]);
            }
            return b.ToString();
        }

        static void Loop()
        {
            try
            {
                // Windows must not stretch what we draw: this thread works in real pixels whatever the display scaling is. Only
                // this thread, because Java (which knows nothing about scaling) uses the coordinates the other threads report.
                try { SetThreadDpiAwarenessContext(new IntPtr(-4)); } catch (EntryPointNotFoundException) { }
                proc = DefWindowProcW;
                foreach (Layer l in layers)
                {
                    string cls = l.Kind == 'S' ? "FacadeModSubtitles" : "FacadeModCard" + l.Kind;
                    WNDCLASS wc = new WNDCLASS(); wc.lpszClassName = cls; wc.lpfnWndProc = proc; wc.hInstance = GetModuleHandleW(null);
                    RegisterClassW(ref wc);
                    l.Wnd = CreateWindowExW(0x00080000 | 0x20 | 0x80 | 0x8 | 0x08000000 /* LAYERED|TRANSPARENT|TOOLWINDOW|TOPMOST|NOACTIVATE */,
                        cls, "Facade subtitles", 0x80000000, 0, 0, 10, 10, IntPtr.Zero, IntPtr.Zero, wc.hInstance, IntPtr.Zero);
                    if (l.Wnd == IntPtr.Zero) { report("no window " + Marshal.GetLastWin32Error()); return; }
                    l.Drawn = null; l.Visible = false; l.Alpha = -1;
                }
                long raise = 0;
                while (true)
                try
                {
                    MSG m;
                    while (PeekMessageW(out m, IntPtr.Zero, 0, 0, 1)) { TranslateMessage(ref m); DispatchMessageW(ref m); }
                    IntPtr g = gameWindow(); RECT rc = new RECT(); POINT p = new POINT();
                    bool ok = g != IntPtr.Zero && mayShow() && GetClientRect(g, out rc) && ClientToScreen(g, ref p) && rc.Right > 100 && rc.Bottom > 100;
                    if (ok) Picture(g, ref rc, ref p);
                    bool any = false, fading = false, top = now() >= raise;
                    Layer ask = Get('A'); int taken = 0;        // a notice makes room for the question in the corner
                    lock (Lock) if (ask.Now != null && ok) taken = Width(ask.Now.Text, rc.Right, rc.Bottom);
                    foreach (Layer l in layers)
                    {
                        Item i; long t = now();
                        lock (Lock) { if (l.Now != null && l.Now.Until <= t) l.Now = null; i = l.Now; }
                        if (i != null) any = true;
                        if (i == null || !ok) { if (l.Visible) { ShowWindow(l.Wnd, 0); l.Visible = false; } if (i == null) { l.Free(); l.Drawn = null; } continue; }
                        int left = l.Kind == 'N' ? taken : 0;
                        string key = rc.Right + "," + rc.Bottom + "," + left + "," + (l.Kind == 'S' ? styled : 0) + "|" + i.Who + i.Text;
                        int a = (int)(255 * Alpha(i, t)); if (a < 255) fading = true;
                        bool drew = key != l.Drawn;
                        if (drew) { Prepare(l, i, rc.Right, rc.Bottom, left); l.Drawn = key; }
                        int x = p.X + l.X, y = p.Y + l.Y;
                        if (drew || a != l.Alpha || !l.Visible || Moved(l, x, y)) { Push(l, x, y, (byte)a); l.Alpha = a; }
                        if (!l.Visible) { ShowWindow(l.Wnd, 8 /* SW_SHOWNA */); l.Visible = true; }
                        if (top || drew) SetWindowPos(l.Wnd, new IntPtr(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010);
                    }
                    if (top) raise = now() + 200;
                    Thread.Sleep(fading ? 12 : any ? 30 : 80);
                }
                catch (Exception e) { Fail(e); foreach (Layer l in layers) l.Drawn = null; Thread.Sleep(300); }
            }
            catch (Exception e) { Fail(e); }
            finally { lock (Lock) thread = null; }      // no window this time: the next line tries again
        }

        static bool Moved(Layer l, int x, int y) { RECT r; return GetWindowRect(l.Wnd, out r) && (r.Left != x || r.Top != y); }

        static void Prepare(Layer l, Item i, int gw, int gh, int left)
        {
            using (Bitmap bmp = Paint(l.Kind, i.Who, i.Text, gw, gh, left, out l.X, out l.Y))
            {
                l.Free(); l.W = bmp.Width; l.H = bmp.Height;
                IntPtr screen = GetDC(IntPtr.Zero);
                l.Mem = CreateCompatibleDC(screen); l.Bits = bmp.GetHbitmap(Color.FromArgb(0)); l.Old = SelectObject(l.Mem, l.Bits);
                ReleaseDC(IntPtr.Zero, screen);
            }
        }

        static void Push(Layer l, int x, int y, byte alpha)
        {
            IntPtr screen = GetDC(IntPtr.Zero);
            POINT dst = new POINT { X = x, Y = y }, src = new POINT(); SIZE sz = new SIZE { W = l.W, H = l.H };
            BLENDFUNCTION bf = new BLENDFUNCTION { Op = 0, Flags = 0, Alpha = alpha, Format = 1 };
            UpdateLayeredWindow(l.Wnd, screen, ref dst, ref sz, l.Mem, ref src, 0, ref bf, 2);
            ReleaseDC(IntPtr.Zero, screen);
        }

        // ------------------------------------------------------------------------------------------------ drawing
        static readonly Color White = Color.FromArgb(241, 243, 245);

        /// <summary>The bitmap of one layer and its place inside a picture of gw x gh pixels. All sizes follow the height.
        /// left: so much of the upper edge is taken by a question.</summary>
        static Bitmap Paint(char kind, char who, string text, int gw, int gh, int left, out int x, out int y)
        {
            float unit = Math.Min(gh, gw * 0.75f);      // a very narrow window counts by its width
            if (kind == 'A') { x = y = (int)(gh * 0.03f); return Question(text, gw, gh, unit); }
            if (kind == 'S')
            {
                string name = !names ? "" : who == 'G' ? "Grace:  " : who == 'T' ? "Trip:  " : who == 'P' ? "You:  " : "";
                Color c = who == 'G' ? Color.FromArgb(190, 215, 255) : who == 'T' ? Color.FromArgb(196, 224, 186) : Color.FromArgb(255, 236, 170);
                float f = Subtitles.size / 100f, more = Math.Max(0, f - 1), size = Math.Max(f < 1 ? 11f : 13f, unit * 0.036f * f);
                // larger letters use more of the width before they use more of the height
                float wide = Math.Min(gw * (0.84f + Math.Min(0.1f, more * 0.2f)), unit * (1.3f + more * 0.8f)), high = gh * (0.23f + Math.Min(0.05f, more * 0.1f));
                bool back = plate;
                Bitmap b = null;
                // a very long line gets smaller letters instead of covering the faces
                for (int k = 0; k < (f > 1 ? 6 : 4); k++, size *= 0.88f)
                {
                    if (b != null) b.Dispose();
                    b = Block(new[] { new Part(name + text, size, FontStyle.Bold, c) }, wide, back ? 120 : 0, size * (back ? 0.2f : 0.26f));
                    if (b.Height <= high || size < 13f) break;
                }
                x = (gw - b.Width) / 2; y = (int)(gh * 0.775f) - b.Height;      // above the line where the player types (77-85 % of the height)
                return b;
            }
            if (kind == 'N')
            {
                float size = Math.Max(12f, unit * 0.027f);
                float edge = gh * 0.03f, room = left > 0 ? gw - left - 3 * edge : gw * 0.8f;
                Bitmap b = Block(new[] { new Part(text, size, FontStyle.Regular, White) }, Math.Min(room, unit * 0.95f), 175, 0);
                x = left > 0 ? (int)(gw - edge) - b.Width : (gw - b.Width) / 2; y = (int)edge; return b;
            }
            if (kind == 'T')
            {
                float big = unit * (text.Length > 26 ? 0.062f : 0.085f);
                Bitmap b = Block(new[] { new Part(text, big, FontStyle.Bold, White) }, gw * 0.86f, 0, 0);
                using (b) { Bitmap band = Band(b, gw, gh, unit * 0.075f, 165); x = 0; y = Math.Max(0, (int)(gh * 0.30f) - band.Height / 2); return band; }
            }
            else
            {
                float size = Math.Max(14f, unit * 0.045f);
                using (Bitmap words = Block(new[] { new Part(text, size, FontStyle.Regular, White) }, Math.Min(gw * 0.76f, unit * 1.05f), 0, 0))
                {
                    Bitmap band = Band(words, gw, gh, size * 2.2f, 185); x = 0; y = (gh - band.Height) / 2; return band;
                }
            }
        }

        static string askText; static int askW, askH, askTaken;

        /// <summary>How far a question reaches into the picture from the left.</summary>
        static int Width(string text, int gw, int gh)
        {
            if (text != askText || gw != askW || gh != askH)
            {
                int x, y;
                using (Bitmap b = Paint('A', 'A', text, gw, gh, 0, out x, out y)) askTaken = x + b.Width;
                askText = text; askW = gw; askH = gh;
            }
            return askTaken;
        }

        /// <summary>"statement|1 option|2 option": the statement, each option behind its number as on a key, and what to do.
        /// In the upper left corner, never more than 30 % high: faces are lower or further to the right.</summary>
        static Bitmap Question(string text, int gw, int gh, float unit)
        {
            string[] p = text.Split('|');
            float size = Math.Max(12.5f, unit * 0.0265f);
            for (int k = 0; ; k++, size *= 0.93f)
            {
                Bitmap b = Question(p, size, Math.Min(gw * 0.42f, unit * 0.72f));
                if (b.Height <= gh * 0.30f || size < 12f || k > 5) return b;
                b.Dispose();
            }
        }

        static Bitmap Question(string[] p, float size, float width)
        {
            float pad = size * 0.8f, inner = width - 2 * pad, key = size * 1.32f, indent = key + size * 0.55f, small = Math.Max(11f, size * 0.8f);
            using (FontFamily fam = Family())
            using (Font bold = new Font(fam, size, FontStyle.Bold, GraphicsUnit.Pixel)) using (Font plain = new Font(fam, size, FontStyle.Regular, GraphicsUnit.Pixel))
            using (Font hint = new Font(fam, small, FontStyle.Regular, GraphicsUnit.Pixel)) using (Font digit = new Font(fam, size * 0.95f, FontStyle.Bold, GraphicsUnit.Pixel))
            using (StringFormat sf = new StringFormat(StringFormat.GenericTypographic)) using (StringFormat mid = new StringFormat(StringFormat.GenericTypographic))
            {
                sf.FormatFlags = 0; mid.Alignment = mid.LineAlignment = StringAlignment.Center;
                // measure first: the card is as wide as its longest line
                List<string> no = new List<string>(), say = new List<string>(); List<SizeF> dim = new List<SizeF>(); SizeF head, last = SizeF.Empty;
                using (Bitmap one = new Bitmap(1, 1)) using (Graphics g = Graphics.FromImage(one))
                {
                    g.TextRenderingHint = TextRenderingHint.AntiAlias;
                    head = Fit(g, p[0].Trim(), bold, inner, sf);
                    for (int i = 1; i < p.Length; i++)
                    {
                        string s = p[i].Trim(); int n = 0; while (n < s.Length && char.IsDigit(s[n])) n++;
                        no.Add(n > 0 ? s.Substring(0, n) : i.ToString(CultureInfo.InvariantCulture)); say.Add(s.Substring(n).Trim());
                        dim.Add(Fit(g, say[i - 1], plain, inner - indent, sf));
                    }
                    if (no.Count > 0) last = Fit(g, Hint, hint, inner, sf);
                }
                float w = Math.Max(head.Width, last.Width), h = head.Height, gap = size * 0.42f;
                foreach (SizeF d in dim) { w = Math.Max(w, indent + d.Width); h += gap + Math.Max(key, d.Height); }
                if (no.Count > 0) h += gap * 1.5f + last.Height;
                Bitmap b = new Bitmap((int)Math.Ceiling(w + 2 * pad) + 2, (int)Math.Ceiling(h + 1.6f * pad) + 2, PixelFormat.Format32bppPArgb);
                using (Graphics g = Graphics.FromImage(b))
                using (Brush cream = new SolidBrush(White)) using (Brush white = new SolidBrush(White)) using (Brush dark = new SolidBrush(Color.FromArgb(20, 20, 20))) using (Brush grey = new SolidBrush(Color.FromArgb(188, 186, 176)))
                {
                    g.SmoothingMode = SmoothingMode.AntiAlias; g.TextRenderingHint = TextRenderingHint.AntiAlias;
                    float line = Math.Max(1.2f, size * 0.07f);
                    using (GraphicsPath r = Round(new RectangleF(line, line, b.Width - 2 * line - 1, b.Height - 2 * line - 1), size * 0.5f))
                    using (Brush plate = new SolidBrush(Color.FromArgb(225, 14, 14, 14))) using (Pen edge = new Pen(Color.FromArgb(255, White), line)) { g.FillPath(plate, r); g.DrawPath(edge, r); }
                    float y = 1 + pad * 0.8f, x = 1 + pad;
                    g.DrawString(p[0].Trim(), bold, cream, new RectangleF(x, y, head.Width, head.Height + size), sf); y += head.Height;
                    for (int i = 0; i < no.Count; i++)
                    {
                        y += gap; float row = Math.Max(key, dim[i].Height), one = dim[i].Height > key * 1.3f ? 0 : (row - dim[i].Height) / 2;
                        RectangleF cap = new RectangleF(x, y, key, key);
                        using (GraphicsPath r = Round(cap, size * 0.28f)) g.FillPath(cream, r);
                        g.DrawString(no[i], digit, dark, cap, mid);
                        g.DrawString(say[i], plain, white, new RectangleF(x + indent, y + one, dim[i].Width, dim[i].Height + size), sf); y += row;
                    }
                    if (no.Count > 0) g.DrawString(Hint, hint, grey, new RectangleF(x, y + gap * 1.5f, last.Width, last.Height + size), sf);
                }
                return b;
            }
        }

        const string Hint = "Type the number and press Enter.";

        /// <summary>The block a text needs: as narrow as possible without another line, so no single word is left over.</summary>
        static SizeF Fit(Graphics g, string s, Font f, float width, StringFormat sf)
        {
            float tall = g.MeasureString(s, f, new SizeF(width, 100000), sf).Height, use = width;
            for (float w = width * 0.97f; w > width * 0.3f; w -= width * 0.03f)
            {
                SizeF d = g.MeasureString(s, f, new SizeF(w, 100000), sf);
                if (d.Height > tall + 1 || d.Width > w) break;
                use = w;
            }
            return new SizeF((float)Math.Ceiling(use) + 1, tall);
        }

        /// <summary>A soft dark band across the picture, so that the words are readable on whatever is behind them.</summary>
        static Bitmap Band(Bitmap words, int gw, int gh, float air, int dark)
        {
            int h = Math.Min(gh, words.Height + 2 * (int)air);
            Bitmap b = new Bitmap(gw, h, PixelFormat.Format32bppPArgb);
            using (Graphics g = Graphics.FromImage(b)) using (LinearGradientBrush br = new LinearGradientBrush(new Rectangle(0, -1, gw, h + 2), Color.Black, Color.Black, 90f))
            {
                ColorBlend cb = new ColorBlend(); cb.Positions = new[] { 0f, 0.28f, 0.72f, 1f };
                cb.Colors = new[] { Color.FromArgb(0, 0, 0, 0), Color.FromArgb(dark, 0, 0, 0), Color.FromArgb(dark, 0, 0, 0), Color.FromArgb(0, 0, 0, 0) };
                br.InterpolationColors = cb; g.FillRectangle(br, 0, 0, gw, h);
                g.DrawImageUnscaled(words, (gw - words.Width) / 2, (h - words.Height) / 2);
            }
            return b;
        }

        sealed class Part { public string Text; public float Size; public FontStyle Style; public Color Color; public Part(string t, float s, FontStyle f, Color c) { Text = t; Size = s; Style = f; Color = c; } }

        /// <summary>Centred text: with a dark outline, so that it is readable on any picture, or (ink 0) on a dark plate or band only.</summary>
        static Bitmap Block(Part[] parts, float width, int plate, float ink)
        {
            List<GraphicsPath> paths = new List<GraphicsPath>();
            try
            {
                RectangleF all = RectangleF.Empty; float at = 0, pad = parts[0].Size * 0.5f + ink;
                using (FontFamily fam = Family()) using (StringFormat sf = new StringFormat(StringFormat.GenericTypographic))
                {
                    sf.Alignment = StringAlignment.Center; sf.FormatFlags = 0;
                    foreach (Part p in parts)
                    {
                        // even lines: as narrow as possible without needing another one, so no single word is left over
                        float tall = Tall(p, fam, sf, width), use = width;
                        for (float w = width * 0.96f; w > width * 0.4f && Tall(p, fam, sf, w) < tall + p.Size * 0.5f; w -= width * 0.04f) use = w;
                        GraphicsPath g = new GraphicsPath(); paths.Add(g);
                        g.AddString(p.Text, fam, (int)p.Style, p.Size, new RectangleF((width - use) / 2, at, use, 100000), sf);
                        RectangleF b = g.GetBounds(); all = all.IsEmpty ? b : RectangleF.Union(all, b);
                        at = b.Bottom + p.Size * 0.12f;
                    }
                }
                RectangleF box = all; box.Inflate(pad * 1.25f, pad * 0.75f);
                Bitmap bmp = new Bitmap(Math.Max(4, (int)Math.Ceiling(box.Width) + 2), Math.Max(4, (int)Math.Ceiling(box.Height) + 2), PixelFormat.Format32bppPArgb);
                using (Graphics g = Graphics.FromImage(bmp))
                {
                    g.SmoothingMode = SmoothingMode.AntiAlias; g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                    g.TranslateTransform(1 - box.X, 1 - box.Y);
                    if (plate > 0) using (GraphicsPath r = Round(box, pad)) using (Brush br = new SolidBrush(Color.FromArgb(plate, 0, 0, 0))) g.FillPath(br, r);
                    for (int i = 0; i < parts.Length; i++)
                    {
                        float w = ink * (0.45f + 0.55f * parts[i].Size / parts[0].Size);
                        if (ink > 0) using (Pen pen = new Pen(Color.FromArgb(235, 0, 0, 0), Math.Max(2.5f, w))) { pen.LineJoin = LineJoin.Round; g.DrawPath(pen, paths[i]); }
                        using (Brush br = new SolidBrush(parts[i].Color)) g.FillPath(br, paths[i]);
                    }
                }
                return bmp;
            }
            finally { foreach (GraphicsPath p in paths) p.Dispose(); }
        }

        static float Tall(Part p, FontFamily fam, StringFormat sf, float width)
        {
            using (GraphicsPath g = new GraphicsPath()) { g.AddString(p.Text, fam, (int)p.Style, p.Size, new RectangleF(0, 0, width, 100000), sf); RectangleF b = g.GetBounds(); return b.Width > width + 1 ? float.MaxValue / 2 : b.Height; }
        }

        /// <summary>--render: the layers on a picture, for looking at them without the game.</summary>
        public static void Render(string picture, string outFile, int w, int h, string[] what)
        {
            using (Bitmap back = new Bitmap(w, h)) using (Graphics g = Graphics.FromImage(back))
            {
                int left = 0;
                if (what.Length > 0 && what[0].StartsWith("*")) { string[] f = what[0].Substring(1).Split(','); Style(int.Parse(f[0]), f[1] != "0", f[2] != "0"); what[0] = "S "; }   // "*125,1,0": the style
                foreach (string s in what) if (s[0] == 'A') left = Width(Unescape(s.Substring(2)), w, h);
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                using (Image im = Image.FromFile(picture)) g.DrawImage(im, 0, 0, w, h);
                foreach (string s in what) // kind, who, text
                {
                    if (s.Length < 3) continue;
                    int x, y;
                    using (Bitmap b = Paint(s[0], s[1], Unescape(s.Substring(2)), w, h, s[0] == 'N' ? left : 0, out x, out y)) { b.SetResolution(back.HorizontalResolution, back.VerticalResolution); g.DrawImageUnscaled(b, x, y); }
                }
                back.Save(outFile, ImageFormat.Png);
            }
        }

        static FontFamily Family()
        {
            foreach (string n in new[] { "Comic Sans MS", "Segoe UI", "Arial" }) { try { return new FontFamily(n); } catch (ArgumentException) { } }
            return new FontFamily(GenericFontFamilies.SansSerif);
        }

        static GraphicsPath Round(RectangleF r, float d)
        {
            GraphicsPath p = new GraphicsPath(); d = Math.Min(d * 2, Math.Min(r.Width, r.Height));
            p.AddArc(r.X, r.Y, d, d, 180, 90); p.AddArc(r.Right - d, r.Y, d, d, 270, 90);
            p.AddArc(r.Right - d, r.Bottom - d, d, d, 0, 90); p.AddArc(r.X, r.Bottom - d, d, d, 90, 90); p.CloseFigure(); return p;
        }

        delegate IntPtr WndProc(IntPtr h, uint m, IntPtr w, IntPtr l);
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)] struct WNDCLASS { public uint style; public WndProc lpfnWndProc; public int a, b; public IntPtr hInstance, hIcon, hCursor, hbr; public string lpszMenuName, lpszClassName; }
        [StructLayout(LayoutKind.Sequential)] struct RECT { public int Left, Top, Right, Bottom; }
        [StructLayout(LayoutKind.Sequential)] struct POINT { public int X, Y; }
        [StructLayout(LayoutKind.Sequential)] struct SIZE { public int W, H; }
        [StructLayout(LayoutKind.Sequential, Pack = 1)] struct BLENDFUNCTION { public byte Op, Flags, Alpha, Format; }
        [StructLayout(LayoutKind.Sequential)] struct MSG { public IntPtr h; public uint m; public IntPtr w, l; public uint t; public int x, y; }
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern ushort RegisterClassW(ref WNDCLASS c);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateWindowExW(uint ex, string cls, string title, uint style, int x, int y, int w, int h, IntPtr p, IntPtr m, IntPtr i, IntPtr l);
        [DllImport("user32.dll")] static extern IntPtr DefWindowProcW(IntPtr h, uint m, IntPtr w, IntPtr l);
        [DllImport("user32.dll")] static extern bool PeekMessageW(out MSG m, IntPtr h, uint a, uint b, uint r);
        [DllImport("user32.dll")] static extern bool TranslateMessage(ref MSG m);
        [DllImport("user32.dll")] static extern IntPtr DispatchMessageW(ref MSG m);
        [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int c);
        [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h, IntPtr a, int x, int y, int w, int t, uint f);
        /// <summary>The display layer (src/display) may show the picture with black bars: narrows the client area to the picture.</summary>
        static void Picture(IntPtr g, ref RECT rc, ref POINT p)
        {
            int x = (int)GetPropW(g, "FacadePicX") - 1, y = (int)GetPropW(g, "FacadePicY") - 1, w = (int)GetPropW(g, "FacadePicW") - 1, h = (int)GetPropW(g, "FacadePicH") - 1;
            if (x < 0 || y < 0 || w <= 100 || h <= 100 || x + w > rc.Right || y + h > rc.Bottom) return;   // no display layer: the whole window
            p.X += x; p.Y += y; rc.Right = w; rc.Bottom = h;
        }
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr GetPropW(IntPtr h, string name);
        [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h, out RECT r);
        [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr h, ref POINT p);
        [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
        [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr c);
        [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h);
        [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr h, IntPtr d);
        [DllImport("user32.dll")] static extern bool UpdateLayeredWindow(IntPtr h, IntPtr d, ref POINT p, ref SIZE s, IntPtr sd, ref POINT sp, uint key, ref BLENDFUNCTION b, uint f);
        [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr d);
        [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr d);
        [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr d, IntPtr o);
        [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr o);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr GetModuleHandleW(string n);
    }
}
