/* Stand-in for animEngineDLL.dll: the same window, projection and drawing calls as the real engine, in a window that is
 * never shown. Checks the display layer without the game. Built and run by util\test\display_test.ps1. */
#include <windows.h>
#include <GL/gl.h>
#include <GL/glu.h>
#include <stdio.h>
#include <math.h>

HRESULT WINAPI DirectInput8Create(HINSTANCE, DWORD, const void *, void **, void *);
static int mx = -1, my = -1, clicks, bad;
static HDC dc; static GLYPHMETRICSFLOAT gm[256]; static GLuint lists;

static void check(const char *what, double got, double want, double tol)
{
    BOOL ok = fabs(got - want) <= tol; if (!ok) bad++;
    printf("%s %-46s got %.2f want %.2f\n", ok ? "ok  " : "FAIL", what, got, want);
}
static LRESULT CALLBACK proc(HWND h, UINT m, WPARAM w, LPARAM l)
{
    if (m == WM_CREATE) {
        PIXELFORMATDESCRIPTOR p = { sizeof p, 1, PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER, PFD_TYPE_RGBA, 24 };
        p.cDepthBits = 32; dc = GetDC(h); SetPixelFormat(dc, ChoosePixelFormat(dc, &p), &p); wglMakeCurrent(dc, wglCreateContext(dc)); return 0;
    }
    if (m == WM_MOUSEMOVE) { mx = LOWORD(l); my = HIWORD(l); return 0; }
    if (m == WM_LBUTTONDOWN) { clicks++; return 0; }
    return DefWindowProcA(h, m, w, l);
}
static void reshape(void)
{
    glViewport(0, 0, 1016, 1016); glMatrixMode(GL_PROJECTION); glLoadIdentity(); glOrtho(-100, 100, -100, 100, 0, 2000);
    glMatrixMode(GL_MODELVIEW); glLoadIdentity();
}
static void curve(float w, float x0, float y0, float cx, float cy, float x1, float y1, float z)
{
    float p[9]; int i; p[0] = x0; p[1] = y0; p[2] = z; p[3] = cx; p[4] = cy; p[5] = z; p[6] = x1; p[7] = y1; p[8] = z;
    glLineWidth(w); glMap1f(GL_MAP1_VERTEX_3, 0, 10, 3, 3, p); glEnable(GL_MAP1_VERTEX_3);
    glBegin(GL_LINE_STRIP); for (i = 0; i <= 10; i++) glEvalCoord1f((float)i); glEnd();
}
static void text(const char *s, float x, float y, float size)
{
    glPushMatrix(); glTranslatef(x, y, -5); glScalef(size, size, size); glPushAttrib(GL_LIST_BIT); glListBase(lists);
    glCallLists((int)strlen(s), GL_UNSIGNED_BYTE, s); glPopAttrib(); glPopMatrix();
}
static void draw(void)
{
    int i; reshape(); glClearColor(.55f, .55f, .60f, 0); glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
    glEnable(GL_DEPTH_TEST);
    glColor4f(.83f, .78f, .70f, 1); glBegin(GL_QUADS); glVertex3f(-160, -20, -900); glVertex3f(160, -20, -900); glVertex3f(160, 60, -900); glVertex3f(-160, 60, -900); glEnd();
    glColor4f(.95f, .80f, .68f, 1); glBegin(GL_TRIANGLE_FAN); for (i = 0; i <= 60; i++) glVertex3f(-40 + 20 * cosf(i * .10472f), -20 + 26 * sinf(i * .10472f), -300); glEnd();
    glColor4f(0, 0, 0, 1);
    curve(4, -60, -20, -60, 6, -40, 6, -290); curve(4, -40, 6, -20, 6, -20, -20, -290); curve(4, -20, -20, -20, -46, -40, -46, -290); curve(4, -40, -46, -60, -46, -60, -20, -290);
    curve(2, -50, -30, -40, -40, -30, -30, -280); curve(1, -52, -10, -48, -6, -44, -10, -280); curve(1, -36, -10, -32, -6, -28, -10, -280);
    glLineWidth(4); glBegin(GL_LINE_STRIP); glVertex3f(10, -50, -290); glVertex3f(10, 20, -290); glVertex3f(50, 32, -290); glVertex3f(50, -62, -290); glVertex3f(10, -50, -290); glEnd();
    glLineWidth(1); glBegin(GL_LINES); glVertex2f(60, -60); glVertex2f(95, 30); glVertex3f(-99, -99, -290); glVertex3f(99, -99, -290); glEnd();
    glColor4f(1, 1, 1, 1); text("Fa\xE7" "ade: come in, Brian!", -90, -75, 9);
    glFlush();
}
static void savePicture(HWND h, const char *file)
{
    RECT r; BITMAPFILEHEADER f = { 0x4D42 }; BITMAPINFOHEADER b = { sizeof b }; int st; BYTE *p; FILE *o;
    GetClientRect(h, &r); st = (r.right * 3 + 3) & ~3; p = malloc(st * r.bottom);
    glPixelStorei(GL_PACK_ALIGNMENT, 4); glReadBuffer(GL_BACK); glReadPixels(0, 0, r.right, r.bottom, 0x80E0, GL_UNSIGNED_BYTE, p);
    b.biWidth = r.right; b.biHeight = r.bottom; b.biPlanes = 1; b.biBitCount = 24; b.biSizeImage = st * r.bottom;
    f.bfOffBits = sizeof f + sizeof b; f.bfSize = f.bfOffBits + b.biSizeImage;
    if (!fopen_s(&o, file, "wb") && o) { fwrite(&f, sizeof f, 1, o); fwrite(&b, sizeof b, 1, o); fwrite(p, st, r.bottom, o); fclose(o); }
    free(p);
}
/* the engine's way to find where a point lands in its own pixels */
static void project(double x, double y, double *sx, double *sy)
{
    GLint vp[4]; GLdouble mv[16], pr[16], z; glGetIntegerv(GL_VIEWPORT, vp); glGetDoublev(GL_PROJECTION_MATRIX, pr); glGetDoublev(GL_MODELVIEW_MATRIX, mv);
    gluProject(x, y, -100, mv, pr, vp, sx, sy, &z);
}
__declspec(dllexport) int engine_main(const char *file)
{
    WNDCLASSA c = { 0 }; HWND h; RECT r; GLfloat rp[4]; GLint real[4]; double sx, sy, s; int i, ox, oy, H; HFONT fo; LARGE_INTEGER q, t0, t1; void *di = NULL;
    static const GUID nobody = { 1, 2, 3, { 4, 5, 6, 7, 8, 9, 10, 11 } };
    BOOL wide = getenv("TEST_WIDE") != NULL;
    setvbuf(stdout, NULL, _IONBF, 0);
    c.style = CS_OWNDC | CS_HREDRAW | CS_VREDRAW; c.lpfnWndProc = proc; c.hInstance = GetModuleHandleA(NULL); c.lpszClassName = "Fa\xE7" "ade";
    RegisterClassA(&c);
    h = CreateWindowExA(0, "Fa\xE7" "ade", "Fa\xE7" "ade", 0x06CC0000, 0, 0, 1024, 768, NULL, NULL, c.hInstance, NULL);
    if (!h) { puts("FAIL no window"); return 1; }
    lists = glGenLists(256); fo = CreateFontA(-12, 0, 0, 0, 700, 0, 0, 0, 0, 4, 0, 4, 0, "Comic Sans MS"); SelectObject(dc, fo);
    if (!wglUseFontOutlinesA(dc, 0, 255, lists, 0, 0, WGL_FONT_POLYGONS, gm)) puts("FAIL font");
    glEnable(GL_BLEND); glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA);
    LoadImageA(c.hInstance, MAKEINTRESOURCEA(1400), IMAGE_ICON, 48, 48, 0);
    GetClientRect(h, &r); if (getenv("TEST_CRASH")) TerminateProcess(GetCurrentProcess(), 9);
    for (i = 0; i < 62; i++) { draw(); SwapBuffers(dc); }
    draw(); savePicture(h, file);
    H = r.bottom == GetSystemMetrics(SM_CYSCREEN) + 1 ? r.bottom - 1 : r.bottom;   /* full screen: one spare row */
    s = min(r.right / 1016.0, H / 741.0); if (wide) s = H / 741.0;
    if (getenv("TEST_ORIGINAL")) s = 1;   /* passed through: the engine's own 1:1 picture, no translation */
    ox = (int)((r.right - 1016 * s) / 2); oy = (int)((H - 741 * s) / 2); if (getenv("TEST_ORIGINAL")) ox = oy = 0;
    printf("client %ldx%ld scale %.3f offset %d,%d\n", r.right, r.bottom, s, ox, oy);
    /* positions the engine computes: must be its own 1016 x 1016 pixels at every window size */
    reshape(); project(0, 0, &sx, &sy); check("project centre x", sx, 508, .6); check("project centre y", sy, 508, .6);
    project(-80, -80, &sx, &sy); check("project -80 x", sx, 101.6, .6); check("project -80 y", sy, 101.6, .6);
    glRasterPos2i(-50, -80); glGetFloatv(GL_CURRENT_RASTER_POSITION, rp); check("raster x", rp[0], 254, .8); check("raster y", rp[1], 101.6, .8);
    /* the mouse: a point drawn at engine pixel (x, y) is under the client pixel offset + s * (x, y) */
    for (i = 0; i <= 10; i++) { int ex = i * 100, ey = i * 73; char n[64];
        SendMessageA(h, WM_MOUSEMOVE, 0, MAKELPARAM((int)(ox + s * (ex + .5)), (int)(oy + s * (ey + .5))));
        sprintf_s(n, 64, "mouse %d,%d x", ex, ey); check(n, mx, ex, 1); sprintf_s(n, 64, "mouse %d,%d y", ex, ey); check(n, my, ey, 1); }
    SendMessageA(h, WM_LBUTTONDOWN, 0, MAKELPARAM(r.right / 2, r.bottom / 2)); check("click in the picture", clicks, 1, 0);
    if (!wide && ox > 8) { SendMessageA(h, WM_LBUTTONDOWN, 0, MAKELPARAM(3, r.bottom / 2)); check("click on the black bar ignored", clicks, 1, 0); }
    if (ox > 8 && !wide) { BYTE px[3]; draw(); glReadBuffer(GL_BACK); glReadPixels(3, r.bottom / 2, 1, 1, GL_RGB, GL_UNSIGNED_BYTE, px); check("bar is black", px[0] + px[1] + px[2], 0, 0); }
    glDisable(GL_SCISSOR_TEST); glGetIntegerv(0x80A9, real); check("samples", real[0], getenv("TEST_SAMPLES") ? atoi(getenv("TEST_SAMPLES")) : 8, 0);
    QueryPerformanceFrequency(&q); QueryPerformanceCounter(&t0); for (i = 0; i < 50; i++) { draw(); glFinish(); } QueryPerformanceCounter(&t1);
    printf("draw time %.2f ms per picture\n", (t1.QuadPart - t0.QuadPart) * 1000.0 / q.QuadPart / 50);
    check("DirectInput passed on (error for a bad request)", DirectInput8Create(GetModuleHandleA(NULL), 0x800, &nobody, &di, NULL) != 0, 1, 0);
    DestroyWindow(h); printf("%s\n", bad ? "FAILED" : "all ok"); return bad ? 1 : 0;
}
