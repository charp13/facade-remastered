using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;

namespace FacadeLauncher {
  /// <summary>
  /// The installer that made this installation (util/setup/setup.exe). It brings every part ready-made and can mend each of them, so nothing has to be
  /// compiled on the player's computer. In the project folder of the developers there is none; there the build scripts in util do the same work.
  /// </summary>
  public static class Kit {
    static string Exe(Paths p) { return p.P(@"util\setup\setup.exe"); }
    public static bool Here(Paths p) { return File.Exists(Exe(p)); }

    /// <summary>Was this part chosen at the installation? picture, ai, breeze, qwen, kokoro.</summary>
    public static bool Has(Paths p, string part) {
      try { return Json.Arr(Json.Parse(File.ReadAllText(p.P(@"util\setup\installed.json"))), "parts").Contains(part); } catch (Exception) { return false; }
    }

    static string Installed(Paths p, string key) { try { return Json.Str(Json.Parse(File.ReadAllText(p.P(@"util\setup\installed.json"))), key); } catch (Exception) { return ""; } }
    /// <summary>The folder of the original game this installation was made from, or "".</summary>
    public static string Source(Paths p) { return Here(p) ? Installed(p, "source") : ""; }

    // what the voice models need: the same limits as in src/setup/Machine.cs and Parts (Install.cs); a test compares them
    public const double MinCuda = 7.5; public const int MinDriver = 580, BreezeMB = 5900, QwenMB = 3900;

    /// <summary>Why the graphics card cannot run a voice model, in full sentences, or "". none: Windows has no NVIDIA driver; without it g = null means "did not answer", and then the installer finds out.</summary>
    public static string Not(string part, GpuInfo g, bool none) {
      if (part == "kokoro") return "";
      string gb = part == "breeze" ? "6 GB" : "4 GB";
      if (g == null) return none ? "They need an NVIDIA graphics card with " + gb + " or more, and this PC has none." : "";
      if (g.Cuda > 0 && g.Cuda < MinCuda) return "They need a GeForce GTX 16, RTX 20 or newer. The " + g.Name + " in this PC is too old.";
      if (g.TotalMB < (part == "breeze" ? BreezeMB : QwenMB)) return "They need a graphics card with " + gb + " or more. The " + g.Name + " in this PC has " + Math.Round(g.TotalMB / 1024.0).ToString("0", System.Globalization.CultureInfo.InvariantCulture) + " GB.";
      if (g.Driver > 0 && g.Driver < MinDriver) return "They need a newer driver for the " + g.Name + ": " + MinDriver + " or later from nvidia.com. This PC has " + g.Driver + ".";
      return "";
    }
    /// <summary>
    /// The parts whose programs this installation's setup.exe contains: installed.json, "offers" (Parts.Built in src/setup/Install.cs; "qwen" = the variant for this computer).
    /// What is not on the list, or no list at all, is "not in this version"; only Kokoro needs nothing from the installer itself and is always there.
    /// </summary>
    public static bool Built(Paths p, string part) {
      try { object o = Json.Get(Json.Parse(File.ReadAllText(p.P(@"util\setup\installed.json"))), "offers"); return o == null ? part == "kokoro" : ((object[])o).Contains(part); } catch (Exception) { return part == "kokoro"; }
    }
    /// <summary>The card runs voices; a silent one counts as good, the installer finds out. Otherwise Qwen would run on the processor.</summary>
    public static bool Fast(GpuInfo g, bool none) { return g == null ? !none : !(g.Cuda > 0 && g.Cuda < MinCuda) && !(g.Driver > 0 && g.Driver < MinDriver); }
    [System.Runtime.InteropServices.DllImport("kernel32.dll")] static extern bool IsProcessorFeaturePresent(int f);

    public const string NotInVersion = "This version of the installer does not have them.";
    /// <summary>Why a voice part cannot be added here, in full sentences; "" = it can. Qwen without a suitable card runs on the processor.</summary>
    public static string Why(Paths p, string part, Report r) {
      if (r == null) return "";
      if (part == "qwen" && !Fast(r.Gpu, r.NoCard)) return Built(p, part) && IsProcessorFeaturePresent(40) ? "" : Not(part, r.Gpu, r.NoCard);
      string no = Not(part, r.Gpu, r.NoCard);
      return no.Length > 0 ? no : Built(p, part) ? "" : NotInVersion;
    }
    /// <summary>The best part that is missing and can be added here; Qwen on the processor comes last. null = there is nothing more.</summary>
    public static string Next(Paths p, Report r, Func<string, bool> has) {
      bool fast = r == null || Fast(r.Gpu, r.NoCard);
      return (fast ? Voices : new[] { "breeze", "kokoro", "qwen" }).FirstOrDefault(delegate(string x) { return !has(x) && Why(p, x, r).Length == 0; });
    }
    public static string Name(string part) { return part == "breeze" ? "The acting voices" : part == "qwen" ? "The Qwen3 voices" : "The Kokoro voices"; }

    /// <summary>What a voice part costs. The installer also takes model files that are on the PC already (Hugging Face's folder, or one the player chooses).</summary>
    public static string Cost(string part) { return "A download of " + Size(part) + ", or files you already have."; }
    public const string RepairAi = "Repair (up to 40 MB)";       // its Python may have to be fetched again

    public static string Size(string part) { return part == "breeze" ? "about 4 GB" : part == "qwen" ? "about 2 GB" : "about 400 MB"; }
    /// <summary>The voice model of a part, as in the launcher's menus. An installation without NVIDIA's libraries runs Qwen on the processor.</summary>
    public static string ModelOf(Paths p, string part) { return part == "qwen" ? Installed(p, "engine") == "cpu" ? "qwen3-cpu" : "qwen3" : part; }
    /// <summary>The best one first.</summary>
    public static readonly string[] Voices = { "breeze", "qwen", "kokoro" };

    /// <summary>A voice part is complete; what was only begun does not count.</summary>
    public static bool Ready(Paths p, string part) {
      try { object o = Json.Parse(File.ReadAllText(p.P(@"util\setup\installed.json"))), u = Json.Get(o, "units"); return Json.Get(u, part) != null && (part != "qwen" || Json.Str(o, "engine") != "cuda" || Json.Get(u, "qwenLarge") != null); } catch (Exception) { return false; }
    }

    /// <summary>Mends quietly and reports what it does. null on success.</summary>
    public static string Mend(Paths p, string what, Action<string> say, CancellationToken ct) {
      string last = "";
      int code = Tool.Run(Exe(p), "--silent --accept-licences --repair " + what, p.Root, 3 * 3600000, delegate(string l) { l = l.Trim(); if (l.Length == 0) return; last = l; say(l); }, ct);
      return code == 0 ? null : code == -3 || code == 2 ? "Stopped." : last.Length > 0 ? last : "The installer ended with error " + code + ". See logs\\setup.log.";
    }

    /// <summary>Opens the installer's window with this part ticked: sizes, room and terms are shown there. Returns when it is closed.</summary>
    public static string Add(Paths p, string part, Action<string> say, CancellationToken ct) {
      say("Continue in the installer's window");
      using (Process x = Process.Start(new ProcessStartInfo(Exe(p), part.Length > 0 ? "--add " + part : "") { UseShellExecute = false, WorkingDirectory = p.Root }))
        while (!x.WaitForExit(200)) ct.ThrowIfCancellationRequested();
      return null;
    }

    /// <summary>A part that was installed is mended, one that was not is offered.</summary>
    public static string MendOrAdd(Paths p, string part, string what, Action<string> say, CancellationToken ct) { return Has(p, part) ? Mend(p, what, say, ct) : Add(p, part, say, ct); }

    /// <summary>The part that brings a voice model of the launcher's menus.</summary>
    public static string PartOf(string voiceModel) { return voiceModel.StartsWith("qwen3") ? "qwen" : voiceModel; }
  }
}
