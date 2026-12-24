using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using FacadeLauncher;
using Microsoft.Win32;

namespace FacadeSetup {
  /// <summary>What this computer can do. Everything degrades to "not there".</summary>
  public sealed class Machine {
    public string Card = "", OtherCard = ""; public int CardMB, Driver; public double Cuda;      // Card: the strongest NVIDIA card; Cuda 7.5 = GTX 16 / RTX 20
    public int Cores, MemoryMB; public bool Avx2, X64, Windows10;
    public bool Claude, Ollama, DeepSeekKey, ElevenKey, Metered; public int OllamaModels;        // language models in Ollama's folder; they can be there without the program

    /// <summary>CUDA 13, which the voice engines are built with, needs a card from 2018 or later and a driver from August 2025 or later.</summary>
    public const double MinCuda = 7.5; public const int MinDriver = 580;
    public bool Nvidia { get { return Card.Length > 0; } }
    public bool OldCard { get { return Nvidia && Cuda > 0 && Cuda < MinCuda; } }
    public bool OldDriver { get { return Nvidia && !OldCard && Driver > 0 && Driver < MinDriver; } }
    public bool Fast { get { return Nvidia && !OldCard && !OldDriver && X64; } }

    public const int BreezeMB = 5300, QwenMB = 2900;       // graphics memory of the voices (4250 and 1900) + game and desktop

    [DllImport("kernel32.dll")] static extern bool IsProcessorFeaturePresent(int f);
    [StructLayout(LayoutKind.Sequential)] sealed class Mem { public int Length = 64; public int Load; public ulong Total, Avail, TotalPage, AvailPage, TotalVirtual, AvailVirtual, Ext; }
    [DllImport("kernel32.dll")] static extern bool GlobalMemoryStatusEx([In, Out] Mem m);

    public static Machine Fake;           // tests: --machine "nvidia 12288 580 12.0" and so on

    public static Machine Look() {
      if (Fake != null) return Fake;
      var m = new Machine { Cores = Environment.ProcessorCount, X64 = Environment.Is64BitOperatingSystem, Avx2 = IsProcessorFeaturePresent(40), Windows10 = Environment.OSVersion.Version.Major >= 10 };
      var mem = new Mem(); if (GlobalMemoryStatusEx(mem)) m.MemoryMB = (int)(mem.Total / 1048576);
      try { m.AskNvidia(); } catch (Exception) { }
      try { m.OtherCard = OtherCards(); } catch (Exception) { }
      m.Claude = Has("claude", @".local\bin\claude.exe");
      string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
      m.Ollama = File.Exists(Path.Combine(local, @"Programs\Ollama\ollama.exe")) || Has("ollama", null);
      try { m.OllamaModels = Owned.OllamaModels(); } catch (Exception) { }
      m.DeepSeekKey = File.Exists(Path.Combine(local, @"FacadeRemastered\deepseek.key")); m.ElevenKey = File.Exists(Path.Combine(local, @"FacadeRemastered\elevenlabs.key"));      // only whether there is one
      try { uint cost; ((INetworkCostManager)new NetworkListManager()).GetCost(out cost, IntPtr.Zero); m.Metered = (cost & 0x50006) != 0; } catch (Exception) { }       // limited, paid by use, over the limit, or roaming
      return m;
    }
    [ComImport, Guid("DCB00C01-570F-4A9B-8D69-199FDBA5723B")] class NetworkListManager { }
    [ComImport, Guid("DCB00008-570F-4A9B-8D69-199FDBA5723B"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)] interface INetworkCostManager { void GetCost(out uint cost, IntPtr address); }

    /// <summary>"none", "amd", or "nvidia MB driver cuda"; add "noavx2", "claude", "ollama", "models3", "metered", "windows8".</summary>
    public static Machine Parse(string s) {
      var m = new Machine { Cores = 8, MemoryMB = 16384, X64 = true, Avx2 = true, Windows10 = true }; string[] p = s.ToLowerInvariant().Split(' ');
      if (p[0] == "nvidia") { m.Card = "GeForce test card"; m.CardMB = int.Parse(p[1]); m.Driver = int.Parse(p[2]); m.Cuda = double.Parse(p[3], CultureInfo.InvariantCulture); }
      else if (p[0] == "amd") m.OtherCard = "AMD Radeon test card";
      m.Avx2 = !p.Contains("noavx2"); m.Claude = p.Contains("claude"); m.Ollama = p.Contains("ollama"); m.Metered = p.Contains("metered"); foreach (string x in p) if (x.StartsWith("models")) m.OllamaModels = int.Parse(x.Substring(6)); m.Windows10 = !p.Contains("windows8");
      return m;
    }

    static bool Has(string exe, string home) {
      foreach (string d in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
        foreach (string e in new[] { ".exe", ".cmd" }) try { if (d.Trim().Length > 0 && File.Exists(Path.Combine(d.Trim().Trim('"'), exe + e))) return true; } catch (ArgumentException) { }
      return home != null && File.Exists(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), home));
    }

    void AskNvidia() {
      string exe = Path.Combine(Environment.SystemDirectory, "nvidia-smi.exe"); if (!File.Exists(exe)) return;
      int code; string o = Tool.Capture(exe, "--query-gpu=name,memory.total,driver_version,compute_cap --format=csv,noheader,nounits", 8000, out code);
      if (code != 0) return;
      foreach (string line in o.Split('\n')) {
        string[] p = line.Split(','); int mb; if (p.Length < 4 || !int.TryParse(p[1].Trim(), out mb) || mb <= CardMB) continue;
        double cap; double.TryParse(p[3].Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out cap);
        int drv; int.TryParse(p[2].Trim().Split('.')[0], out drv);
        Card = p[0].Trim().Replace("NVIDIA ", ""); CardMB = mb; Driver = drv; Cuda = cap;
      }
    }

    static string OtherCards() {
      using (RegistryKey k = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64).OpenSubKey(@"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}")) {
        var l = new List<string>(); if (k == null) return "";
        foreach (string n in k.GetSubKeyNames()) {
          int x; if (!int.TryParse(n, out x)) continue;
          using (RegistryKey c = k.OpenSubKey(n)) { string d = c == null ? null : c.GetValue("DriverDesc") as string; if (d != null && (d.Contains("AMD") || d.Contains("Radeon") || d.Contains("Intel")) && !l.Contains(d)) l.Add(d); }
        }
        return string.Join(", ", l);
      }
    }

    /// <summary>One line about the graphics card for the page with the parts.</summary>
    public string Sentence() {
      if (Nvidia) {
        string gb = Math.Round(CardMB / 1024.0).ToString("0", CultureInfo.InvariantCulture) + " GB";
        if (OldCard) return Card + " (" + gb + "): too old for the voice programs, which need a GeForce GTX 16 or RTX. Voices can run on the processor.";
        if (OldDriver) return Card + " (" + gb + "), but its driver " + Driver + " is too old: the voices need " + MinDriver + " or newer from nvidia.com. Until then they can run on the processor.";
        return Card + " with " + gb + " of memory.";
      }
      return OtherCard.Length > 0 ? OtherCard + ". The acting voices need an NVIDIA card; Kokoro runs on every processor." : "No NVIDIA graphics card. Voices can run on the processor.";
    }
  }
}
