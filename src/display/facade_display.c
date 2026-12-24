/* Facade Remastered - display layer.
 *
 * Built as DINPUT8.dll (32-bit) and placed next to animEngineStarter.exe. The engine imports exactly one function from
 * DINPUT8.dll (DirectInput8Create), which is passed on to the real Windows DLL. While loading, this DLL redirects a few
 * entries in the import table of animEngineDLL.dll IN MEMORY; no game file is changed.
 *
 * What the engine does by itself: it always draws a 1016 x 741 picture, glViewport(0, 0, 1016, 1016) with
 * glOrtho(-100, 100, -100, 100, 0, 2000), whatever the size of the window, and takes the mouse position from WM_MOUSEMOVE
 * in the same 1016 x 741 pixels. So: scale the viewport, line widths and glyphs up, and translate the mouse back down.
 *
 * Settings (util\mod\facademod.properties): see notes\display.md.
 */
#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <windowsx.h>
#include <GL/gl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <math.h>

#define VW 1016              /* the engine's picture, in its own pixels */
#define VH 741
#define GL_MULTISAMPLE_ 0x809D
#define GL_SAMPLES_     0x80A9

enum { MODE_ORIGINAL, MODE_WINDOW, MODE_BORDERLESS };

/* ------------------------------------------------------------------ state */
static int  s_mode = MODE_BORDERLESS, s_msaa = 8, s_wide = 1, s_monitor = 0, s_vsync = -1;
static int  s_w = 0, s_h = 0;          /* wanted client size of the window; 0 = automatic */
static BOOL s_on = FALSE;              /* hooks active */
static HWND g_wnd;                     /* the game window */
static WNDPROC g_engineProc;
static BOOL g_borderless;
static int  g_msaaGot;
static HMODULE g_engine;               /* animEngineDLL.dll */
static int *g_mouseX, *g_mouseY;       /* the engine's mouse position; NULL when the DLL is another build */
static char g_dir[MAX_PATH];           /* folder of this DLL */
static char g_log[MAX_PATH], g_marker[MAX_PATH];

/* picture inside the window: client pixels, y from the top */
static struct { int cw, ch, x, y, w, h; double s; } P = { VW, VH, 0, 0, VW, VH, 1.0 };

/* ------------------------------------------------------------------ helpers */
static void logf_(const char *fmt, ...)
{
    FILE *f = NULL; va_list a; SYSTEMTIME t;
    if (!g_log[0] || fopen_s(&f, g_log, "a") || !f) return;
    GetLocalTime(&t);
    fprintf(f, "%04d-%02d-%02d %02d:%02d:%02d ", t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond);
    va_start(a, fmt); vfprintf(f, fmt, a); va_end(a); fputc('\n', f); fclose(f);
}

static void setting(char *k)                               /* "display.<key>=<value>"; changes the text */
{
    char *v, *e;
    while (*k == ' ' || *k == '\t') k++;
    if (strncmp(k, "display.", 8)) return;
    k += 8; v = strpbrk(k, "=:"); if (!v) return;
    *v++ = 0; while (*v == ' ' || *v == '\t') v++;
    e = v + strlen(v); while (e > v && (unsigned char)e[-1] <= ' ') *--e = 0;
    e = k + strlen(k); while (e > k && (unsigned char)e[-1] <= ' ') *--e = 0;
    if (!*v) return;
    if (!strcmp(k, "mode")) {
        if (!_stricmp(v, "window")) s_mode = MODE_WINDOW;
        else if (!_stricmp(v, "original") || !_stricmp(v, "off")) s_mode = MODE_ORIGINAL;
        else s_mode = MODE_BORDERLESS;
    } else if (!strcmp(k, "size")) {
        int w = 0, h = 0;
        if (sscanf_s(v, "%dx%d", &w, &h) == 2 && w >= 320 && h >= 240 && w <= 16384 && h <= 16384) { s_w = w; s_h = h; }
    } else if (!strcmp(k, "msaa")) { if (*v >= '0' && *v <= '9') s_msaa = atoi(v); }
    else if (!strcmp(k, "view")) s_wide = _stricmp(v, "original") != 0;
    else if (!strcmp(k, "monitor")) s_monitor = atoi(v);
    else if (!strcmp(k, "vsync")) s_vsync = !_stricmp(v, "true") || !strcmp(v, "1") ? 1 : !_stricmp(v, "false") || !strcmp(v, "0") ? 0 : -1;   /* -1: the driver decides */
}

static void readSettings(void)
{
    char path[MAX_PATH], line[2048], *p, *next = NULL; FILE *f = NULL; DWORD n;
    snprintf(path, sizeof path, "%s..\\..\\mod\\facademod.properties", g_dir);
    if (!fopen_s(&f, path, "r") && f) { while (fgets(line, sizeof line, f)) setting(line); fclose(f); }
    n = GetEnvironmentVariableA("FACADE_DISPLAY", line, sizeof line);      /* for tests: display.mode=window;display.msaa=0 */
    if (n && n < sizeof line) for (p = strtok_s(line, ";", &next); p; p = strtok_s(NULL, ";", &next)) setting(p);
    if (s_msaa < 0) s_msaa = 0;
    if (s_msaa > 16) s_msaa = 16;
}

/* The marker counts starts that never reached a steady picture. 1 failure: no anti-aliasing. 2 or more: original picture. */
static int markerRead(void)
{
    FILE *f = NULL; int n = 0;
    if (!fopen_s(&f, g_marker, "r") && f) { if (fscanf_s(f, "%d", &n) != 1) n = 1; fclose(f); }
    return n;
}
static void markerWrite(int n)
{
    FILE *f = NULL;
    if (!fopen_s(&f, g_marker, "w") && f) { fprintf(f, "%d\n", n); fclose(f); }
}

static void cursorRefresh(void);

/* ------------------------------------------------------------------ geometry */
static void layout(int cw, int ch)
{
    double sx, sy, s; int uh = g_borderless ? ch - 1 : ch;  /* see place(): the last row is below the screen */
    if (cw < 16 || ch < 16) return;                        /* minimised */
    if (cw == P.cw && ch == P.ch) return;
    sx = cw / (double)VW; sy = uh / (double)VH;
    P.cw = cw; P.ch = ch;
    s = s_wide ? sy : min(sx, sy);
    if (s_wide && sx < sy) s = sx;                         /* narrower than the original: bars above and below */
    P.s = s; P.h = (int)(VH * s + 0.5); P.w = (s_wide && sx >= sy) ? cw : (int)(VW * s + 0.5);
    if (P.w > cw) P.w = cw;
    if (P.h > uh) P.h = uh;
    P.x = (cw - P.w) / 2; P.y = (uh - P.h) / 2;
    if (g_wnd) {                                           /* for the overlay helper: the picture inside the client area, +1 */
        SetPropW(g_wnd, L"FacadePicX", (HANDLE)(INT_PTR)(P.x + 1)); SetPropW(g_wnd, L"FacadePicY", (HANDLE)(INT_PTR)(P.y + 1));
        SetPropW(g_wnd, L"FacadePicW", (HANDLE)(INT_PTR)(P.w + 1)); SetPropW(g_wnd, L"FacadePicH", (HANDLE)(INT_PTR)(P.h + 1));
    }
    cursorRefresh();
    logf_("window %dx%d, picture %dx%d at %d,%d, scale %.3f", cw, ch, P.w, P.h, P.x, P.y, P.s);
}

/* client pixel -> the engine's pixel; FALSE when outside the picture */
static BOOL toEngine(int x, int y, int *ex, int *ey)
{
    double half = P.w / 2.0;
    double vx = (x + 0.5 - P.x - half) / P.s + VW / 2.0, vy = (y + 0.5 - P.y) / P.s;
    double x0 = VW / 2.0 - half / P.s, x1 = VW / 2.0 + half / P.s - 1;
    BOOL in = x >= P.x && x < P.x + P.w && y >= P.y && y < P.y + P.h;
    if (vx < x0) vx = x0;
    if (vx > x1) vx = x1;
    if (vy < 0) vy = 0;
    if (vy > VH - 1) vy = VH - 1;
    *ex = (int)(vx < 0 ? vx - 0.5 : vx); *ey = (int)vy;
    return in;
}

static BOOL CALLBACK findMonitor(HMONITOR m, HDC dc, LPRECT r, LPARAM l)
{
    MONITORINFOEXA mi; const char *p; (void)dc; (void)r;
    mi.cbSize = sizeof mi;
    if (GetMonitorInfoA(m, (MONITORINFO *)&mi) && (p = strstr(mi.szDevice, "DISPLAY")) != NULL && atoi(p + 7) == s_monitor) { *(HMONITOR *)l = m; return FALSE; }
    return TRUE;
}

static HMONITOR startMonitor(void)
{
    POINT z = { 0, 0 }; HMONITOR m = NULL;
    if (s_monitor > 0) EnumDisplayMonitors(NULL, NULL, findMonitor, (LPARAM)&m);
    return m ? m : MonitorFromPoint(z, MONITOR_DEFAULTTOPRIMARY);
}

#define STYLE_FULL (WS_POPUP | WS_CLIPSIBLINGS | WS_CLIPCHILDREN)
#define STYLE_WIN  (WS_OVERLAPPEDWINDOW | WS_CLIPSIBLINGS | WS_CLIPCHILDREN)

/* Window rectangle for a mode on a monitor. */
static RECT place(BOOL full, HMONITOR m)
{
    MONITORINFO mi; RECT r, z = { 0, 0, 0, 0 }; int w = s_w, h = s_h, aw, ah, fw, fh;
    mi.cbSize = sizeof mi; GetMonitorInfoW(m, &mi);
    if (full) {
        r = mi.rcMonitor;
        /* One extra row below the screen: a window that covers the screen exactly is taken over by the graphics driver
           (exclusive presentation), and then the subtitles and the mod menu flicker or vanish. */
        r.bottom += 1;
        return r;
    }
    AdjustWindowRectEx(&z, STYLE_WIN, FALSE, 0); fw = z.right - z.left; fh = z.bottom - z.top;
    aw = mi.rcWork.right - mi.rcWork.left; ah = mi.rcWork.bottom - mi.rcWork.top;
    if (!w || !h) { h = (int)((ah - fh) * 0.86); w = s_wide ? MulDiv(h, mi.rcMonitor.right - mi.rcMonitor.left, mi.rcMonitor.bottom - mi.rcMonitor.top) : MulDiv(h, VW, VH);
        if (s_wide && w > (aw - fw) * 9 / 10) { h = MulDiv(h, (aw - fw) * 9 / 10, w); w = (aw - fw) * 9 / 10; } }
    else if (!s_wide && MulDiv(h, VW, VH) < w) w = MulDiv(h, VW, VH);       /* the original view: a window without black bars */
    else if (!s_wide) h = MulDiv(w, VH, VW);
    if (w > aw - fw) { h = MulDiv(h, aw - fw, w); w = aw - fw; }
    if (h > ah - fh) { w = MulDiv(w, ah - fh, h); h = ah - fh; }
    r.left = mi.rcWork.left + (aw - w - fw) / 2; r.top = mi.rcWork.top + (ah - h - fh) / 2;
    r.right = r.left + w + fw; r.bottom = r.top + h + fh;
    return r;
}

static void toggleMode(HWND h)
{
    RECT r; g_borderless = !g_borderless;
    r = place(g_borderless, MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST));
    SetWindowLongW(h, GWL_STYLE, (LONG)((g_borderless ? STYLE_FULL : STYLE_WIN) | WS_VISIBLE));
    SetWindowPos(h, HWND_TOP, r.left, r.top, r.right - r.left, r.bottom - r.top, SWP_FRAMECHANGED);
    logf_("switched to %s", g_borderless ? "borderless" : "window");
}

/* ------------------------------------------------------------------ window */
static void mouseTo(HWND h, WPARAM w, int ex, int ey)
{
    int cx = ex < 0 ? 0 : ex;
    CallWindowProcA(g_engineProc, h, WM_MOUSEMOVE, w, MAKELPARAM(cx, ey));
    if (g_mouseX && ex < 0) { *g_mouseX = ex; *g_mouseY = ey; }  /* left of the original picture: only in the wide view */
}

static LRESULT CALLBACK wndProc(HWND h, UINT m, WPARAM w, LPARAM l)
{
    int ex, ey;
    if (!s_on || !g_wnd || h != g_wnd) return CallWindowProcA(g_engineProc, h, m, w, l);
    switch (m) {
    case WM_MOUSEMOVE:
        toEngine(GET_X_LPARAM(l), GET_Y_LPARAM(l), &ex, &ey); mouseTo(h, w, ex, ey); return 0;
    case WM_LBUTTONDOWN: case WM_LBUTTONDBLCLK:
        if (!toEngine(GET_X_LPARAM(l), GET_Y_LPARAM(l), &ex, &ey)) return 0;       /* a click on the black bars */
        mouseTo(h, w, ex, ey);
        return CallWindowProcA(g_engineProc, h, WM_LBUTTONDOWN, w, MAKELPARAM(ex < 0 ? 0 : ex, ey));
    case WM_KEYDOWN:
        if (w == VK_F11 && !(l & 0x40000000)) { toggleMode(h); return 0; }
        break;
    case WM_SYSCOMMAND:
        if ((w & 0xFFF0) == SC_KEYMENU && l != ' ') return 0;                      /* a tap on Alt would freeze the game in menu mode */
        break;
    case WM_ERASEBKGND: return 1;
    case WM_SIZING:                                                                /* keep the proportions while dragging */
        if (!g_borderless && !s_wide) {
            RECT *r = (RECT *)l, z = { 0, 0, 0, 0 }; int fw, fh, cw, ch;
            AdjustWindowRectEx(&z, STYLE_WIN, FALSE, 0); fw = z.right - z.left; fh = z.bottom - z.top;
            cw = max(320, r->right - r->left - fw); ch = max(233, r->bottom - r->top - fh);
            if (w == WMSZ_TOP || w == WMSZ_BOTTOM) cw = MulDiv(ch, VW, VH); else ch = MulDiv(cw, VH, VW);
            if (w == WMSZ_LEFT || w == WMSZ_TOPLEFT || w == WMSZ_BOTTOMLEFT) r->left = r->right - cw - fw; else r->right = r->left + cw + fw;
            if (w == WMSZ_TOP || w == WMSZ_TOPLEFT || w == WMSZ_TOPRIGHT) r->top = r->bottom - ch - fh; else r->bottom = r->top + ch + fh;
            return TRUE;
        }
        break;
    }
    return CallWindowProcA(g_engineProc, h, m, w, l);
}

static ATOM WINAPI hRegisterClassA(const WNDCLASSA *c)
{
    WNDCLASSA d = *c;
    if (s_on && !g_engineProc) { g_engineProc = c->lpfnWndProc; d.lpfnWndProc = wndProc; }
    return RegisterClassA(&d);
}

static HWND WINAPI hCreateWindowExA(DWORD ex, LPCSTR cls, LPCSTR title, DWORD style, int x, int y, int w, int h, HWND parent, HMENU menu, HINSTANCE inst, LPVOID p)
{
    HWND r; RECT q;
    if (!s_on || !g_engineProc || w != 1024 || h != 768) return CreateWindowExA(ex, cls, title, style, x, y, w, h, parent, menu, inst, p);
    q = place(g_borderless, startMonitor());
    r = CreateWindowExA(ex, cls, title, g_borderless ? STYLE_FULL : STYLE_WIN, q.left, q.top, q.right - q.left, q.bottom - q.top, parent, menu, inst, p);
    if (!r) {                                            /* back to exactly what the engine asked for */
        logf_("window failed (%lu), original picture", GetLastError()); s_on = FALSE;
        return CreateWindowExA(ex, cls, title, style, x, y, w, h, parent, menu, inst, p);
    }
    g_wnd = r; P.cw = 0;
    GetClientRect(r, &q); layout(q.right, q.bottom);
    return r;
}

/* ------------------------------------------------------------------ pixel format with anti-aliasing */
typedef BOOL (WINAPI *PFN_CHOOSE)(HDC, const int *, const FLOAT *, UINT, int *, UINT *);
typedef BOOL (WINAPI *PFN_INTERVAL)(int);

static int msaaFormat(HDC dc)
{
    HWND t; HDC d; HGLRC rc; PIXELFORMATDESCRIPTOR pfd = { sizeof pfd, 1, PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER, PFD_TYPE_RGBA, 24 };
    PFN_CHOOSE choose; int found = 0, samples;
    pfd.cDepthBits = 24;
    t = CreateWindowExA(0, "STATIC", "", WS_POPUP, 0, 0, 8, 8, NULL, NULL, GetModuleHandleA(NULL), NULL);
    if (!t) return 0;
    d = GetDC(t);
    if (SetPixelFormat(d, ChoosePixelFormat(d, &pfd), &pfd) && (rc = wglCreateContext(d)) != NULL) {
        wglMakeCurrent(d, rc);
        choose = (PFN_CHOOSE)wglGetProcAddress("wglChoosePixelFormatARB");
        for (samples = s_msaa; choose && samples >= 2 && !found; samples /= 2) {
            int a[] = { 0x2001, 1, 0x2010, 1, 0x2011, 1, 0x2003, 0x2027, 0x2013, 0x202B, 0x2014, 24, 0x2022, 24, 0x2041, 1, 0x2042, samples, 0 };
            int f = 0; UINT n = 0;
            if (choose(dc, a, NULL, 1, &f, &n) && n > 0) { found = f; g_msaaGot = samples; }
        }
        wglMakeCurrent(NULL, NULL); wglDeleteContext(rc);
    }
    ReleaseDC(t, d); DestroyWindow(t);
    return found;
}

static int g_format;
static int WINAPI hChoosePixelFormat(HDC dc, const PIXELFORMATDESCRIPTOR *p)
{
    if (s_on && s_msaa >= 2) {
        __try { g_format = msaaFormat(dc); } __except (EXCEPTION_EXECUTE_HANDLER) { g_format = 0; }
        if (g_format) return g_format;
        logf_("no anti-aliased pixel format"); g_msaaGot = 0;
    }
    return ChoosePixelFormat(dc, p);
}

static BOOL WINAPI hSetPixelFormat(HDC dc, int f, const PIXELFORMATDESCRIPTOR *p)
{
    PIXELFORMATDESCRIPTOR q;
    if (g_format && f == g_format) {
        DescribePixelFormat(dc, f, sizeof q, &q);
        if (SetPixelFormat(dc, f, &q)) return TRUE;
        logf_("anti-aliased pixel format refused (%lu)", GetLastError()); g_msaaGot = 0; g_format = 0;
        f = ChoosePixelFormat(dc, p);
    }
    return SetPixelFormat(dc, f, p);
}

static GLfloat g_maxLine = 10, g_maxPoint = 63;
static BOOL WINAPI hMakeCurrent(HDC dc, HGLRC rc)
{
    static BOOL done; BOOL ok = wglMakeCurrent(dc, rc);
    if (ok && rc && s_on && !done) {
        GLfloat r[2] = { 1, 10 }; GLint n = 0; PFN_INTERVAL iv;
        done = TRUE;
        glGetFloatv(0x0B22, r); if (r[1] >= 1) g_maxLine = r[1];                    /* GL_LINE_WIDTH_RANGE */
        glGetFloatv(0x0B12, r); if (r[1] >= 1) g_maxPoint = r[1];                   /* GL_POINT_SIZE_RANGE */
        glGetIntegerv(GL_SAMPLES_, &n); g_msaaGot = n;
        if (n > 1) glEnable(GL_MULTISAMPLE_);
        if (s_vsync >= 0 && (iv = (PFN_INTERVAL)wglGetProcAddress("wglSwapIntervalEXT")) != NULL) iv(s_vsync);
        logf_("%s, OpenGL %s, anti-aliasing %dx, widest line %.0f", glGetString(GL_RENDERER), glGetString(GL_VERSION), n, g_maxLine);
    }
    return ok;
}

/* ------------------------------------------------------------------ drawing */
static GLfloat c_clear[4], g_alpha = 1, g_line = 1;

static void WINAPI hViewport(GLint x, GLint y, GLsizei w, GLsizei h)
{
    RECT r; int side;
    if (!s_on || w != h) { glViewport(x, y, w, h); return; }
    if (g_wnd && GetClientRect(g_wnd, &r)) layout(r.right, r.bottom);
    side = (int)(VW * P.s + 0.5);
    glViewport(P.x, P.ch - P.y - P.h, s_wide ? P.w : side, side);
    glScissor(P.x, P.ch - P.y - P.h, P.w, P.h); glEnable(GL_SCISSOR_TEST);
}

static double wideFactor(void) { return s_wide ? P.w / (VW * P.s) : 1.0; }

static void WINAPI hOrtho(GLdouble l, GLdouble r, GLdouble b, GLdouble t, GLdouble n, GLdouble f)
{
    double k = s_on ? wideFactor() : 1.0;
    glOrtho(l * k, r * k, b, t, n, f);
}

static void WINAPI hGetIntegerv(GLenum e, GLint *v)
{
    if (s_on && e == GL_VIEWPORT) { v[0] = v[1] = 0; v[2] = v[3] = VW; return; }   /* the engine measures in its own pixels */
    glGetIntegerv(e, v);
}

static void WINAPI hGetDoublev(GLenum e, GLdouble *v)
{
    glGetDoublev(e, v);
    if (s_on && s_wide && e == GL_PROJECTION_MATRIX) v[0] *= wideFactor();
}

static void WINAPI hGetFloatv(GLenum e, GLfloat *v)
{
    glGetFloatv(e, v);
    if (s_on && e == GL_CURRENT_RASTER_POSITION) {
        double left = P.x + P.w / 2.0 - VW / 2.0 * P.s;
        v[0] = (GLfloat)((v[0] - left) / P.s); v[1] = (GLfloat)((v[1] - (P.ch - P.y - P.h)) / P.s);
    }
}

static void WINAPI hClearColor(GLclampf r, GLclampf g, GLclampf b, GLclampf a)
{
    c_clear[0] = r; c_clear[1] = g; c_clear[2] = b; c_clear[3] = a; glClearColor(r, g, b, a);
}

static void WINAPI hClear(GLbitfield m)
{
    if (s_on && (P.w < P.cw || P.h < P.ch)) {                                      /* black bars */
        glDisable(GL_SCISSOR_TEST); glClearColor(0, 0, 0, 0); glClear(GL_COLOR_BUFFER_BIT);
        glClearColor(c_clear[0], c_clear[1], c_clear[2], c_clear[3]); glEnable(GL_SCISSOR_TEST);
    }
    glClear(m);
}

static void WINAPI hLineWidth(GLfloat w)
{
    g_line = w;
    if (s_on) { w = (GLfloat)(w * P.s); if (w > g_maxLine) w = g_maxLine; }
    glLineWidth(w);
}

static void WINAPI hColor4f(GLfloat r, GLfloat g, GLfloat b, GLfloat a) { g_alpha = a; glColor4f(r, g, b, a); }

/* Lines: curves get finer steps, and every line gets round ends and joints (the points below), so that thick outlines have
   no notches at the corners. Only opaque lines: a point over a see-through line would show as a darker dot. */
#define MAXV 4096
static struct { GLfloat x, y, z; BOOL eval; } g_v[MAXV];
static int g_nv; static BOOL g_rec; static GLenum g_prim; static GLfloat g_u; static BOOL g_hasU;

static void rec(GLfloat x, GLfloat y, GLfloat z, BOOL eval)
{
    if (g_nv < MAXV) { g_v[g_nv].x = x; g_v[g_nv].y = y; g_v[g_nv].z = z; g_v[g_nv].eval = eval; g_nv++; }
}

static void WINAPI hBegin(GLenum mode)
{
    g_prim = mode; g_nv = 0; g_hasU = FALSE;
    g_rec = s_on && (mode == GL_LINES || mode == GL_LINE_STRIP || mode == GL_LINE_LOOP);
    glBegin(mode);
}

/* The curtain (0x1008DDA0) is one rectangle, 200 x 150 units at (-100, -100, -8): the old picture and a little more. In the wide view
   it is enlarged around the middle of the picture, so that it reaches both sides; its folds keep their proportions. */
static BOOL g_curtain;
static void WINAPI hTranslatef(GLfloat x, GLfloat y, GLfloat z) { g_curtain = x == -100 && y == -100 && z == -8; glTranslatef(x, y, z); }

static void WINAPI hVertex3f(GLfloat x, GLfloat y, GLfloat z)
{
    if (g_curtain && s_on && s_wide && g_prim == GL_QUADS && (x == 0 || x == 200) && (y == 0 || y == 150)) {
        double k = wideFactor(), mid = VH * 100.0 / VW;                            /* middle of the visible height */
        glVertex3f((GLfloat)(100 + (x - 100) * k), (GLfloat)(mid + (y - mid) * k), z); return;
    }
    if (g_rec) rec(x, y, z, FALSE);
    glVertex3f(x, y, z);
}
static void WINAPI hVertex2f(GLfloat x, GLfloat y) { if (g_rec) rec(x, y, 0, FALSE); glVertex2f(x, y); }

static void WINAPI hEvalCoord1f(GLfloat u)
{
    if (g_rec && g_prim == GL_LINE_STRIP && g_hasU) {
        int i, n = P.s > 1.2 ? 4 : 2;
        for (i = 1; i < n; i++) { GLfloat t = g_u + (u - g_u) * i / n; rec(t, 0, 0, TRUE); glEvalCoord1f(t); }
    }
    if (g_rec) rec(u, 0, 0, TRUE);
    g_u = u; g_hasU = TRUE; glEvalCoord1f(u);
}

static void WINAPI hEnd(void)
{
    int i; double w = g_line * P.s;
    glEnd();
    if (!g_rec) return;
    g_rec = FALSE;
    if (g_nv < 2 || g_alpha < 0.99f || w < 1.6 || g_msaaGot < 2) return;
    if (w > g_maxLine) w = g_maxLine;
    if (w > g_maxPoint) w = g_maxPoint;
    glPointSize((GLfloat)w);
    glBegin(GL_POINTS);
    for (i = 0; i < g_nv; i++) if (g_v[i].eval) glEvalCoord1f(g_v[i].x); else glVertex3f(g_v[i].x, g_v[i].y, g_v[i].z);
    glEnd();
}

/* The engine builds its letters as outlines from a 12-pixel font, i.e. with the rounding of a 12-pixel font: fine at 1:1, lumpy
   when large. Outlines are stored per em, so a larger font gives the same size with true shapes. */
static HFONT WINAPI hCreateFontA(int h, int w, int esc, int ori, int wt, DWORD it, DWORD ul, DWORD so, DWORD cs, DWORD op, DWORD cp, DWORD q, DWORD pf, LPCSTR face)
{
    if (s_on && h == -12) h = -192;
    return CreateFontA(h, w, esc, ori, wt, it, ul, so, cs, op, cp, q, pf, face);
}

static LONG frames;
static BOOL WINAPI hSwapBuffers(HDC dc)
{
    static DWORD t0, tl; static LONG fl; BOOL ok = SwapBuffers(dc); DWORD t;
    if (!s_on) return ok;
    t = GetTickCount();
    if (++frames == 1) { t0 = tl = t; fl = 1; }
    if (frames == 60) DeleteFileA(g_marker);                                       /* it runs */
    if (t - tl >= 30000 && t - t0 < 200000) { logf_("%.1f frames per second", (frames - fl) * 1000.0 / (t - tl)); tl = t; fl = frames; }
    return ok;
}

/* ------------------------------------------------------------------ the hand */
/* The mouse pointer is one of 21 icons of 48 x 48 pixels (hands, "knock", "hug", lips ...) with the hot spot in the middle; the
   finger tip is 20 pixels higher and points at what gets clicked. It must grow with the picture, or it points beside things.
   Smooth enlargement of flat pixel art: each of 4 x 4 samples per pixel takes the colour that weighs most around it. */
#define CUR 48
#define CURSORS 32
static struct { UINT id; int size; HCURSOR c; } g_cur[CURSORS];
static HINSTANCE g_curInst; static UINT g_curId;

static HCURSOR bigCursor(HICON small, int n)
{
    static DWORD in[CUR * CUR], mask[CUR * CUR]; DWORD *out = NULL, seen[9]; int kinds = 0, i, x, y, sx, sy; double *w = NULL;
    ICONINFO ii, q; BITMAPINFO bi; HDC dc = GetDC(NULL); HBITMAP dib = NULL, mono = NULL; HCURSOR c = NULL; BOOL ok; BITMAPV5HEADER v5;
    if (!GetIconInfo(small, &ii)) { ReleaseDC(NULL, dc); return NULL; }
    ZeroMemory(&bi, sizeof bi); bi.bmiHeader.biSize = sizeof bi.bmiHeader; bi.bmiHeader.biWidth = CUR; bi.bmiHeader.biHeight = -CUR;
    bi.bmiHeader.biPlanes = 1; bi.bmiHeader.biBitCount = 32;
    ok = ii.hbmColor && GetDIBits(dc, ii.hbmColor, 0, CUR, in, &bi, DIB_RGB_COLORS) == CUR && GetDIBits(dc, ii.hbmMask, 0, CUR, mask, &bi, DIB_RGB_COLORS) == CUR;
    for (i = 0; ok && i < CUR * CUR; i++) {                                        /* 0 = see-through, else 0xFFrrggbb */
        int k; in[i] = (mask[i] & 0xFFFFFF) ? 0 : 0xFF000000 | in[i];
        for (k = 0; k < kinds && seen[k] != in[i]; k++) ;
        if (k == kinds && kinds < 9) seen[kinds++] = in[i];
    }
    ZeroMemory(&v5, sizeof v5); v5.bV5Size = sizeof v5; v5.bV5Width = n; v5.bV5Height = -n; v5.bV5Planes = 1; v5.bV5BitCount = 32; v5.bV5Compression = BI_BITFIELDS;
    v5.bV5RedMask = 0xFF0000; v5.bV5GreenMask = 0xFF00; v5.bV5BlueMask = 0xFF; v5.bV5AlphaMask = 0xFF000000;
    if (ok) dib = CreateDIBSection(dc, (BITMAPINFO *)&v5, DIB_RGB_COLORS, (void **)&out, NULL, 0);
    /* the weights of a row are those of a column, and each is needed thousands of times */
    if (dib && out) w = (double *)HeapAlloc(GetProcessHeap(), 0, n * 4 * 6 * sizeof(double));
    if (w) for (x = 0; x < n * 4; x++) {
        double f = (x / 4 + (x % 4 + .5) / 4) * CUR / n - .5; int a;
        for (a = 0; a < 6; a++) w[x * 6 + a] = exp(-(f - ((int)floor(f) - 2) - a) * (f - ((int)floor(f) - 2) - a) / .5);
    }
    if (w) for (y = 0; y < n; y++) for (x = 0; x < n; x++) {
        double sum[4] = { 0, 0, 0, 0 };
        for (sy = 0; sy < 4; sy++) for (sx = 0; sx < 4; sx++) {
            double fx = (x + (sx + .5) / 4) * CUR / n - .5, fy = (y + (sy + .5) / 4) * CUR / n - .5, best = 0, vote[9] = { 0 }, all = 0, op = 0, c3[3] = { 0, 0, 0 };
            int ix = (int)floor(fx) - 2, iy = (int)floor(fy) - 2, k, b = 0, a, e; DWORD col;
            for (e = 0; e < 6; e++) for (a = 0; a < 6; a++) {
                double g = w[(x * 4 + sx) * 6 + a] * w[(y * 4 + sy) * 6 + e];
                DWORD p = ix + a >= 0 && ix + a < CUR && iy + e >= 0 && iy + e < CUR ? in[(iy + e) * CUR + ix + a] : 0;
                all += g;
                if (p) { op += g; c3[0] += g * ((p >> 16) & 255); c3[1] += g * ((p >> 8) & 255); c3[2] += g * (p & 255); }
                if (p && ((p >> 16) & 255) + ((p >> 8) & 255) + (p & 255) < 160) g *= 1.3;    /* thin dark outlines must survive */
                if (kinds < 9) for (k = 0; k < kinds; k++) if (seen[k] == p) vote[k] += g;
            }
            if (kinds < 9) { for (k = 0; k < kinds; k++) if (vote[k] > best) { best = vote[k]; b = k; } col = seen[b]; if (!col) continue;
                sum[0] += (col >> 16) & 255; sum[1] += (col >> 8) & 255; sum[2] += col & 255; sum[3]++; }
            else if (op * 2 > all) { for (k = 0; k < 3; k++) sum[k] += c3[k] / op; sum[3]++; }    /* the lips: many colours */
        }
        out[y * n + x] = sum[3] ? (DWORD)(sum[3] * 255 / 16) << 24 | (DWORD)(sum[0] / sum[3]) << 16 | (DWORD)(sum[1] / sum[3]) << 8 | (DWORD)(sum[2] / sum[3]) : 0;
    }
    if (w && (mono = CreateBitmap(n, n, 1, 1, NULL)) != NULL) {
        q.fIcon = FALSE; q.xHotspot = q.yHotspot = n / 2; q.hbmMask = mono; q.hbmColor = dib; c = (HCURSOR)CreateIconIndirect(&q);
    }
    if (w) HeapFree(GetProcessHeap(), 0, w);
    if (mono) DeleteObject(mono);
    if (dib) DeleteObject(dib);
    if (ii.hbmColor) DeleteObject(ii.hbmColor);
    DeleteObject(ii.hbmMask); ReleaseDC(NULL, dc);
    return c;
}

static HCURSOR cursorFor(UINT id)
{
    int n = (int)(CUR * P.s + .5), i, slot = -1; HICON small; HCURSOR c;
    n = max(32, min(n, 256));
    for (i = 0; i < CURSORS; i++) {
        if (g_cur[i].c && g_cur[i].id == id && g_cur[i].size == n) return g_cur[i].c;
        if (slot < 0 && (!g_cur[i].c || g_cur[i].size != n)) slot = i;             /* free, or of an old window size */
    }
    small = (HICON)LoadImageA(g_curInst, MAKEINTRESOURCEA(id), IMAGE_ICON, CUR, CUR, 0);
    if (!small || n == CUR || slot < 0) return (HCURSOR)small;
    c = bigCursor(small, n);
    if (!c) return (HCURSOR)small;
    DestroyIcon(small);
    if (g_cur[slot].c && GetCursor() != g_cur[slot].c) DestroyIcon((HICON)g_cur[slot].c);
    g_cur[slot].id = id; g_cur[slot].size = n; g_cur[slot].c = c;
    return c;
}

static HANDLE WINAPI hLoadImageA(HINSTANCE inst, LPCSTR name, UINT type, int cx, int cy, UINT fl)
{
    if (!s_on || !IS_INTRESOURCE(name) || type != IMAGE_ICON || cx != CUR || cy != CUR || fl) return LoadImageA(inst, name, type, cx, cy, fl);
    g_curInst = inst; g_curId = (UINT)(ULONG_PTR)name;
    return cursorFor(g_curId);
}

/* the size of the picture has changed: the engine only loads a pointer when it changes to another one */
static void cursorRefresh(void)
{
    HCURSOR c, now;
    if (!g_wnd || !g_curId || (c = cursorFor(g_curId)) == NULL) return;
    now = (HCURSOR)(ULONG_PTR)GetClassLongA(g_wnd, GCL_HCURSOR);
    if (c == now) return;
    SetClassLongA(g_wnd, GCL_HCURSOR, (LONG)(ULONG_PTR)c);
    if (GetCursor() == now) SetCursor(c);
}

/* ------------------------------------------------------------------ installation */
static const struct { const char *name; void *fn; } HOOKS[] = {
    { "RegisterClassA", hRegisterClassA }, { "CreateWindowExA", hCreateWindowExA },
    { "ChoosePixelFormat", hChoosePixelFormat }, { "SetPixelFormat", hSetPixelFormat }, { "SwapBuffers", hSwapBuffers },
    { "CreateFontA", hCreateFontA }, { "LoadImageA", hLoadImageA }, { "wglMakeCurrent", hMakeCurrent },
    { "glViewport", hViewport }, { "glOrtho", hOrtho }, { "glGetIntegerv", hGetIntegerv }, { "glGetDoublev", hGetDoublev },
    { "glGetFloatv", hGetFloatv }, { "glClearColor", hClearColor }, { "glClear", hClear }, { "glLineWidth", hLineWidth },
    { "glColor4f", hColor4f }, { "glBegin", hBegin }, { "glEnd", hEnd }, { "glVertex3f", hVertex3f }, { "glVertex2f", hVertex2f }, { "glTranslatef", hTranslatef },
    { "glEvalCoord1f", hEvalCoord1f },
};
#define NHOOKS (int)(sizeof HOOKS / sizeof HOOKS[0])

/* write = FALSE: only count the entries, so that nothing is patched unless everything is there */
static int patchImports(BYTE *b, BOOL write)
{
    IMAGE_NT_HEADERS *nt = (IMAGE_NT_HEADERS *)(b + ((IMAGE_DOS_HEADER *)b)->e_lfanew); int n = 0, i;
    IMAGE_DATA_DIRECTORY *dir = &nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    IMAGE_IMPORT_DESCRIPTOR *d = (IMAGE_IMPORT_DESCRIPTOR *)(b + dir->VirtualAddress);
    for (; dir->Size && d->Name; d++) {
        IMAGE_THUNK_DATA *o = (IMAGE_THUNK_DATA *)(b + d->OriginalFirstThunk), *t = (IMAGE_THUNK_DATA *)(b + d->FirstThunk);
        if (!d->OriginalFirstThunk) continue;
        for (; o->u1.AddressOfData; o++, t++) {
            const char *nm; DWORD old;
            if (IMAGE_SNAP_BY_ORDINAL(o->u1.Ordinal)) continue;
            nm = (const char *)((IMAGE_IMPORT_BY_NAME *)(b + o->u1.AddressOfData))->Name;
            for (i = 0; i < NHOOKS; i++) if (!strcmp(nm, HOOKS[i].name)) {
                n++;
                if (write && VirtualProtect(&t->u1.Function, sizeof(void *), PAGE_READWRITE, &old)) {
                    t->u1.Function = (DWORD_PTR)HOOKS[i].fn; VirtualProtect(&t->u1.Function, sizeof(void *), old, &old);
                }
            }
        }
    }
    return n;
}

static void install(void)
{
    IMAGE_NT_HEADERS *nt; int fails, n;
    char *p; GetModuleFileNameA(NULL, g_dir, sizeof g_dir); p = strrchr(g_dir, '\\'); if (p) p[1] = 0;
    g_engine = GetModuleHandleA("animEngineDLL.dll");
    if (!g_engine) return;                                                         /* some other program: only pass on DirectInput */
    snprintf(g_log, sizeof g_log, "%s..\\..\\..\\logs\\display.log", g_dir);
    snprintf(g_marker, sizeof g_marker, "%s..\\..\\mod\\display.starting", g_dir);
    DeleteFileA(g_log);
    readSettings();
    fails = markerRead();
    if (fails == 1) { logf_("the last start did not finish: without anti-aliasing this time"); s_msaa = 0; }
    if (fails >= 2) { logf_("%d starts did not finish: original picture this time", fails); s_mode = MODE_ORIGINAL; DeleteFileA(g_marker); }
    if (s_mode == MODE_ORIGINAL) { logf_("original picture"); DeleteFileA(g_marker); return; }
    n = patchImports((BYTE *)g_engine, FALSE);
    if (n != NHOOKS) { logf_("unknown engine build (%d of %d functions): original picture", n, NHOOKS); return; }
    nt = (IMAGE_NT_HEADERS *)((BYTE *)g_engine + ((IMAGE_DOS_HEADER *)g_engine)->e_lfanew);
    if (nt->FileHeader.TimeDateStamp == 0x43E95084 && nt->OptionalHeader.SizeOfImage == 0x9D0000) {
        g_mouseX = (int *)((BYTE *)g_engine + 0x83F5E8); g_mouseY = (int *)((BYTE *)g_engine + 0x83F5EC);
    }
    markerWrite(fails + 1);
    g_borderless = s_mode == MODE_BORDERLESS;
    {   /* real pixels instead of a picture blown up by Windows on screens with 125 % and more */
        typedef BOOL (WINAPI *PFN_CTX)(HANDLE);
        PFN_CTX ctx = (PFN_CTX)GetProcAddress(GetModuleHandleA("user32.dll"), "SetProcessDpiAwarenessContext");
        if (!ctx || !ctx((HANDLE)-4)) SetProcessDPIAware();
    }
    patchImports((BYTE *)g_engine, TRUE);
    s_on = TRUE;
    logf_("mode %s, size %dx%d, msaa %d, view %s, monitor %d, vsync %s", g_borderless ? "borderless" : "window", s_w, s_h, s_msaa, s_wide ? "wide" : "original", s_monitor, s_vsync < 0 ? "auto" : s_vsync ? "on" : "off");
}

/* ------------------------------------------------------------------ DINPUT8.dll */
typedef HRESULT (WINAPI *PFN_DI8)(HINSTANCE, DWORD, const void *, void **, void *);
HRESULT WINAPI Proxy_DirectInput8Create(HINSTANCE inst, DWORD ver, const void *iid, void **out, void *outer)
{
    static PFN_DI8 real;
    if (!real) {
        char path[MAX_PATH]; UINT n = GetSystemDirectoryA(path, sizeof path - 16); HMODULE m;
        if (!n) return E_FAIL;
        strcpy_s(path + n, sizeof path - n, "\\dinput8.dll");
        m = LoadLibraryA(path); if (m) real = (PFN_DI8)GetProcAddress(m, "DirectInput8Create");
        if (!real) return E_FAIL;
    }
    return real(inst, ver, iid, out, outer);
}

BOOL WINAPI DllMain(HINSTANCE inst, DWORD why, LPVOID r)
{
    (void)r;
    if (why == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(inst);
        __try { install(); } __except (EXCEPTION_EXECUTE_HANDLER) { s_on = FALSE; }
    }
    if (why == DLL_PROCESS_DETACH && s_on && frames > 0) DeleteFileA(g_marker);    /* closed by the player, not crashed */
    return TRUE;
}
