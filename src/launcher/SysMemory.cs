using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Runtime.InteropServices;

namespace FacadeLauncher {
  /// <summary>
  /// Two different numbers. FreeRamMB: what people call free memory. FreeCommitMB: how much Windows can still promise to programs, page file included; loading a
  /// large model fails when that is used up, however much RAM is free. The second one is only for decisions, never shown as "free".
  /// </summary>
  public static class SysMemory {
    [StructLayout(LayoutKind.Sequential)]
    struct MEMORYSTATUSEX { public uint Length, Load; public ulong TotalPhys, AvailPhys, TotalPage, AvailPage, TotalVirt, AvailVirt, AvailExt; }
    [DllImport("kernel32.dll", SetLastError = true)] static extern bool GlobalMemoryStatusEx(ref MEMORYSTATUSEX m);

    public static long FreeRamMB(out long total) {
      var m = new MEMORYSTATUSEX(); m.Length = (uint)Marshal.SizeOf(typeof(MEMORYSTATUSEX)); total = 0;
      if (!GlobalMemoryStatusEx(ref m)) return 0;
      total = (long)(m.TotalPhys / 1048576); return (long)(m.AvailPhys / 1048576);
    }

    /// <summary>Free now, plus what a page file managed by Windows can still grow by (it grows the moment a program asks).</summary>
    public static long FreeCommitMB() {
      var m = new MEMORYSTATUSEX(); m.Length = (uint)Marshal.SizeOf(typeof(MEMORYSTATUSEX));
      return GlobalMemoryStatusEx(ref m) ? (long)(m.AvailPage / 1048576) + Growth() : 0;
    }

    static long Growth() {
      try {
        using (var k = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management")) {
          var files = k == null ? null : k.GetValue("PagingFiles") as string[];
          if (files == null || !files.Any(delegate(string f) { return f.StartsWith("?:", StringComparison.Ordinal) || f.TrimEnd().EndsWith(" 0 0", StringComparison.Ordinal); })) return 0;
        }
        long disk = new System.IO.DriveInfo(System.IO.Path.GetPathRoot(Environment.SystemDirectory)).AvailableFreeSpace / 1048576;
        return Math.Max(0, disk - 3000);   // leave the disk some air
      } catch (Exception) { return 0; }
    }

    /// <summary>"Discord (1.9 GB), python (6.2 GB)": programs summed over all their processes.</summary>
    public static string Biggest(int n) {
      var sum = new Dictionary<string, long>(StringComparer.OrdinalIgnoreCase);
      foreach (Process p in Process.GetProcesses()) {
        try { long v; sum.TryGetValue(p.ProcessName, out v); sum[p.ProcessName] = v + p.PrivateMemorySize64 / 1048576; } catch (Exception) { } finally { p.Dispose(); }
      }
      return string.Join(", ", sum.OrderByDescending(delegate(KeyValuePair<string, long> k) { return k.Value; }).Take(n)
        .Select(delegate(KeyValuePair<string, long> k) { return k.Key + " (" + Checker.GB(k.Value) + ")"; }).ToArray());
    }
  }
}
