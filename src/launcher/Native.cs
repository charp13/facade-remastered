using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

namespace FacadeLauncher {
  public static class Native {
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode)]
    static extern uint GetNamedSecurityInfo(string name, int type, uint info, IntPtr o, IntPtr g, IntPtr d, IntPtr s, out IntPtr sd);
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool ConvertSecurityDescriptorToStringSecurityDescriptor(IntPtr sd, uint rev, uint info, out IntPtr str, IntPtr len);
    [DllImport("kernel32.dll")] static extern IntPtr LocalFree(IntPtr p);
    [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool QueryFullProcessImageName(IntPtr h, int flags, StringBuilder b, ref int size);
    [DllImport("advapi32.dll", SetLastError = true)] static extern bool OpenProcessToken(IntPtr p, uint access, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError = true)] static extern bool GetTokenInformation(IntPtr t, int cls, IntPtr buf, int len, out int ret);
    [DllImport("advapi32.dll")] static extern IntPtr GetSidSubAuthority(IntPtr sid, uint n);
    [DllImport("advapi32.dll")] static extern IntPtr GetSidSubAuthorityCount(IntPtr sid);
    [DllImport("kernel32.dll")] public static extern bool AttachConsole(int pid);
    [DllImport("kernel32.dll")] public static extern IntPtr GetStdHandle(int n);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr h, out int pid);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr l);
    [DllImport("dwmapi.dll")] public static extern int DwmSetWindowAttribute(IntPtr h, int attr, ref int val, int size);
    delegate bool EnumProc(IntPtr h, IntPtr l);

    public const int Low = 0x1000, Medium = 0x2000, High = 0x3000;

    /// <summary>Mandatory integrity level of a file; no label means Medium (Windows' default). -1 = unreadable.</summary>
    public static int FileLevel(string path) {
      IntPtr sd, str;
      if (GetNamedSecurityInfo(path, 1, 0x10, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, out sd) != 0) return -1;
      try {
        if (!ConvertSecurityDescriptorToStringSecurityDescriptor(sd, 1, 0x10, out str, IntPtr.Zero)) return -1;
        string s = Marshal.PtrToStringUni(str) ?? "";
        LocalFree(str);
        if (s.IndexOf(";LW)", StringComparison.Ordinal) >= 0 || s.IndexOf("S-1-16-4096", StringComparison.Ordinal) >= 0) return Low;
        if (s.IndexOf(";HI)", StringComparison.Ordinal) >= 0) return High;
        if (s.IndexOf("S-1-16-0)", StringComparison.Ordinal) >= 0) return 0;
        return Medium;
      } finally { LocalFree(sd); }
    }

    public static int ProcessLevel() {
      IntPtr t;
      if (!OpenProcessToken(Process.GetCurrentProcess().Handle, 8, out t)) return Medium;
      try {
        int len; GetTokenInformation(t, 25, IntPtr.Zero, 0, out len);
        IntPtr b = Marshal.AllocHGlobal(len);
        try {
          if (!GetTokenInformation(t, 25, b, len, out len)) return Medium;
          IntPtr sid = Marshal.ReadIntPtr(b);
          byte n = Marshal.ReadByte(GetSidSubAuthorityCount(sid));
          return Marshal.ReadInt32(GetSidSubAuthority(sid, (uint)(n - 1)));
        } finally { Marshal.FreeHGlobal(b); }
      } finally { CloseHandle(t); }
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr sa, uint how, uint flags, IntPtr template);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern int GetFinalPathNameByHandleW(IntPtr h, StringBuilder b, int n, uint flags);
    /// <summary>The place of a file or folder with all links on the way followed; the path itself when Windows does not say.</summary>
    public static string RealPath(string path) {
      IntPtr h = CreateFileW(path, 0, 7, IntPtr.Zero, 3, 0x02000000, IntPtr.Zero); if (h == new IntPtr(-1)) return path;
      try {
        var b = new StringBuilder(1024); int n = GetFinalPathNameByHandleW(h, b, b.Capacity, 0); if (n <= 0 || n >= b.Capacity) return path;
        string s = b.ToString(); return s.StartsWith(@"\\?\UNC\") ? @"\\" + s.Substring(8) : s.StartsWith(@"\\?\") ? s.Substring(4) : s;
      } finally { CloseHandle(h); }
    }
    public static string ImagePath(int pid) {
      IntPtr h = OpenProcess(0x1000, false, pid);
      if (h == IntPtr.Zero) return "";
      try {
        var b = new StringBuilder(1024); int n = b.Capacity;
        return QueryFullProcessImageName(h, 0, b, ref n) ? b.ToString() : "";
      } finally { CloseHandle(h); }
    }

    public static IntPtr VisibleWindow(int pid) {
      IntPtr found = IntPtr.Zero;
      EnumWindows(delegate(IntPtr h, IntPtr l) {
        int p; GetWindowThreadProcessId(h, out p);
        if (p == pid && IsWindowVisible(h)) { found = h; return false; }
        return true;
      }, IntPtr.Zero);
      return found;
    }

    public static void BringToFront(IntPtr h) {
      if (h == IntPtr.Zero) return;
      if (IsIconic(h)) ShowWindow(h, 9);
      SetForegroundWindow(h);
    }
  }

  /// <summary>
  /// A desktop of Windows that is never shown. Tests and review pictures run there, with every program they start: their windows, dialogs and drop-down lists cannot
  /// appear on the user's screen or take the keyboard, whatever goes wrong. When it cannot be made, nothing is run at all. Everything ends together with the caller.
  /// </summary>
  public static class Backstage {
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern IntPtr CreateDesktopW(string name, IntPtr device, IntPtr mode, int flags, uint access, IntPtr sa);
    [DllImport("user32.dll")] static extern IntPtr GetThreadDesktop(int thread);
    [DllImport("user32.dll")] static extern IntPtr GetProcessWindowStation();
    [DllImport("kernel32.dll")] static extern int GetCurrentThreadId();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern bool GetUserObjectInformationW(IntPtr h, int index, StringBuilder b, int size, out int need);
    [DllImport("kernel32.dll")] static extern bool SetHandleInformation(IntPtr h, int mask, int flags);
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)] struct Startup { public int cb; public string reserved, desktop, title; public int x, y, w, h, cw, ch, fill, flags; public short show, cb2; public IntPtr r2, stdin, stdout, stderr; }
    [StructLayout(LayoutKind.Sequential)] struct Started { public IntPtr process, thread; public int pid, tid; }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool CreateProcessW(string app, StringBuilder line, IntPtr a, IntPtr b, bool inherit, uint flags, IntPtr env, string dir, ref Startup s, out Started p);
    [DllImport("kernel32.dll")] static extern int ResumeThread(IntPtr t);
    [DllImport("kernel32.dll")] static extern int WaitForSingleObject(IntPtr h, int ms);
    [DllImport("kernel32.dll")] static extern bool GetExitCodeProcess(IntPtr h, out int code);
    [DllImport("kernel32.dll")] static extern bool TerminateProcess(IntPtr h, int code);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateJobObjectW(IntPtr sa, string name);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr p);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job, int cls, byte[] info, int size);
    [DllImport("user32.dll")] static extern bool EnumWindows(Each cb, IntPtr l);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr h, out int pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowTextW(IntPtr h, StringBuilder b, int n);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassNameW(IntPtr h, StringBuilder b, int n);
    [StructLayout(LayoutKind.Sequential)] struct Box { public int l, t, r, b; }
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out Box r);
    [DllImport("user32.dll")] static extern IntPtr MonitorFromRect(ref Box r, int flags);
    [DllImport("user32.dll")] static extern int GetWindowLongW(IntPtr h, int i);
    [DllImport("user32.dll")] static extern int SetWindowLongW(IntPtr h, int i, int v);
    [DllImport("user32.dll")] static extern bool SetLayeredWindowAttributes(IntPtr h, uint key, byte alpha, uint flags);
    delegate bool Each(IntPtr h, IntPtr l);

    const string Mark = "facade-backstage-";
    static string NameOf(IntPtr h) { var b = new StringBuilder(256); int n; return GetUserObjectInformationW(h, 2, b, 512, out n) ? b.ToString() : ""; }
    /// <summary>The desktop this program runs on; "Default" is the user's.</summary>
    public static string Name { get { return NameOf(GetThreadDesktop(GetCurrentThreadId())); } }
    public static bool Here { get { return Name.StartsWith(Mark, StringComparison.Ordinal); } }

    /// <summary>Runs a command line on the invisible desktop and returns its exit code. It writes where this program writes. Throws when there is no such desktop: then nothing was started.</summary>
    public static int Run(string line, string dir) {
      string name = Mark + Process.GetCurrentProcess().Id;
      if (CreateDesktopW(name, IntPtr.Zero, IntPtr.Zero, 0, 0x10000000, IntPtr.Zero) == IntPtr.Zero) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
      var s = new Startup { desktop = NameOf(GetProcessWindowStation()) + "\\" + name, flags = 0x100, stdin = Native.GetStdHandle(-10), stdout = Native.GetStdHandle(-11), stderr = Native.GetStdHandle(-12) }; s.cb = Marshal.SizeOf(typeof(Startup));
      foreach (IntPtr h in new[] { s.stdin, s.stdout, s.stderr }) SetHandleInformation(h, 1, 1);
      IntPtr job = CreateJobObjectW(IntPtr.Zero, null); var limits = new byte[IntPtr.Size == 8 ? 144 : 112]; limits[16] = 0; BitConverter.GetBytes(0x2000).CopyTo(limits, 16); SetInformationJobObject(job, 9, limits, limits.Length);      // ends with us
      Started p; if (!CreateProcessW(null, new StringBuilder(line), IntPtr.Zero, IntPtr.Zero, true, 0x08000000 | 0x4, IntPtr.Zero, dir, ref s, out p)) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
      if (!AssignProcessToJobObject(job, p.process)) { TerminateProcess(p.process, 1); throw new InvalidOperationException("The program could not be tied to this one."); }
      ResumeThread(p.thread); WaitForSingleObject(p.process, -1); int code; GetExitCodeProcess(p.process, out code); GC.KeepAlive(name); return code;
    }

    // ---------------------------------------------------------------- the second safeguard: windows far away and transparent, and somebody who looks

    public const int Far = -20000;
    /// <summary>Fully transparent, never active, not in the taskbar.</summary>
    public static void Vanish(IntPtr h) { SetWindowLongW(h, -20, GetWindowLongW(h, -20) | 0x80000 | 0x08000000 | 0x80); SetLayeredWindowAttributes(h, 0, 0, 2); }

    static readonly List<string> seen = new List<string>(); static System.Threading.Timer watch;
    /// <summary>From now on every window on this desktop is looked at. On the user's own desktop only those of this program.</summary>
    public static void Watch() { if (watch == null) watch = new System.Threading.Timer(delegate { Look(); }, null, 0, 40); }
    /// <summary>Visible windows that touched a monitor, each once.</summary>
    public static string[] Seen { get { Look(); lock (seen) return seen.ToArray(); } }
    static void Look() {
      bool all = Here; int me = Process.GetCurrentProcess().Id;
      EnumWindows(delegate(IntPtr h, IntPtr l) {
        Box r; int pid; GetWindowThreadProcessId(h, out pid);
        if (!all && pid != me || !IsWindowVisible(h) || !GetWindowRect(h, out r) || r.r - r.l < 1 || r.b - r.t < 1 || MonitorFromRect(ref r, 0) == IntPtr.Zero) return true;
        var t = new StringBuilder(200); GetWindowTextW(h, t, 200); var c = new StringBuilder(200); GetClassNameW(h, c, 200);
        if (c.ToString().StartsWith("UAC", StringComparison.Ordinal)) return true;        // Windows puts its own keyboard indicator on every desktop
        string x = "\"" + t + "\" (" + System.Text.RegularExpressions.Regex.Replace(c.ToString(), "\\[.*", "") + ") at " + r.l + "," + r.t + " " + (r.r - r.l) + "x" + (r.b - r.t); lock (seen) if (!seen.Contains(x)) seen.Add(x);
        return true;
      }, IntPtr.Zero);
    }
  }

  /// <summary>Hidden console tools (icacls, nvidia-smi, powershell) with captured output.</summary>
  public static class Tool {
    public static ProcessStartInfo Hidden(string exe, string args, string cwd) {
      return new ProcessStartInfo(exe, args) {
        UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
        RedirectStandardInput = true, WorkingDirectory = cwd ?? Environment.SystemDirectory
      };
    }

    /// <summary>Runs to the end; returns the exit code (-1 = could not start, -2 = timeout, -3 = cancelled).</summary>
    public static int Run(string exe, string args, string cwd, int timeoutMs, Action<string> line, System.Threading.CancellationToken ct) {
      Process p;
      try { p = Process.Start(Hidden(exe, args, cwd)); } catch (Exception e) { if (line != null) line(e.Message); return -1; }
      using (p) {
        p.StandardInput.Close();
        DataReceivedEventHandler h = delegate(object s, DataReceivedEventArgs e) { if (e.Data != null && line != null) line(e.Data); };
        p.OutputDataReceived += h; p.ErrorDataReceived += h;
        p.BeginOutputReadLine(); p.BeginErrorReadLine();
        var sw = Stopwatch.StartNew();
        while (!p.WaitForExit(100)) {
          if (ct.IsCancellationRequested) { KillTree(p.Id); return -3; }
          if (sw.ElapsedMilliseconds > timeoutMs) { KillTree(p.Id); return -2; }
        }
        p.WaitForExit();
        return p.ExitCode;
      }
    }

    public static string Capture(string exe, string args, int timeoutMs, out int code) {
      var b = new StringBuilder();
      code = Run(exe, args, null, timeoutMs, delegate(string s) { lock (b) b.AppendLine(s); }, System.Threading.CancellationToken.None);
      lock (b) return b.ToString();
    }

    public static void KillTree(int pid) {
      try {
        var i = Hidden(Path.Combine(Environment.SystemDirectory, "taskkill.exe"), "/T /F /PID " + pid, null);
        using (var p = Process.Start(i)) p.WaitForExit(5000);
      } catch (Exception) { }
    }
  }
}
