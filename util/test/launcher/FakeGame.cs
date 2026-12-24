// Stand-in for animEngineStarter.exe and java.exe in launcher tests. The file name decides the role; the mode comes from
// fake-mode.txt in the engine's working directory: normal | nojava | javadies | closes | menu (the evening ends, the end menu stays open)
// short (menu, nobody spoke) | replay (a second evening from the end menu) | replaydead (its Java dies) | endmenu (window without Java) | window
using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Windows.Forms;

/// <summary>Never takes the foreground: somebody may be playing or testing the real game.</summary>
sealed class QuietForm : Form {
  protected override bool ShowWithoutActivation { get { return true; } }
  protected override CreateParams CreateParams { get { CreateParams p = base.CreateParams; p.ExStyle |= 0x08000000; return p; } }   // WS_EX_NOACTIVATE
}

static class FakeGame {
  static void Save() { File.WriteAllText(@"..\..\..\stageplays\Facade Stageplay fake.txt", "FACADE STAGEPLAY\nTue Dec 22 23 00 00 2026\n\nTRIP\nHey! There you are.\n\nGRACE\nOh, hi!\n\n(Josh waves.)\n"); }

  static void Later(int ms, Action a) { var t = new System.Windows.Forms.Timer { Interval = ms }; t.Tick += delegate { t.Stop(); a(); }; t.Start(); }
  static Process Java(int ms) { return Process.Start(new ProcessStartInfo(Path.GetFullPath(@"..\..\j2re1.4.2_06\bin\java.exe"), ms.ToString()) { UseShellExecute = false, CreateNoWindow = true }); }

  [STAThread]
  static int Main(string[] a) {
    string me = Process.GetCurrentProcess().MainModule.FileName;
    if (Path.GetFileName(me).ToLowerInvariant().StartsWith("java")) { Thread.Sleep(int.Parse(a[0])); return 0; }
    string mode = File.Exists("fake-mode.txt") ? File.ReadAllText("fake-mode.txt").Trim() : "normal";   // relative on purpose: proves the working directory
    int life = 9000;
    if (mode == "closes") return 0;
    Process java = null;
    bool window = mode == "window", bare = window || mode == "endmenu";
    int first = mode == "short" || mode.StartsWith("replay") ? 3000 : 0;
    if (first > 0) java = Java(first);
    else if (mode != "nojava" && !bare) java = Process.Start(new ProcessStartInfo(Path.GetFullPath(@"..\..\j2re1.4.2_06\bin\java.exe"), mode == "javadies" ? "1500" : mode == "menu" ? "4000" : "60000") { UseShellExecute = false, CreateNoWindow = true });
    if (mode != "normal") life = 60000;
    if (mode == "menu") {
      life = 11000;
      var w = new System.Windows.Forms.Timer { Interval = 4300 };
      w.Tick += delegate { w.Stop(); Save(); };
      w.Start();
    }
    if (mode == "endmenu") life = 7000;
    if (mode == "short") { life = 8000; Later(3300, delegate { File.WriteAllText(@"..\..\..\stageplays\Facade Stageplay fake.txt", "\nFACADE STAGEPLAY\nTue Dec 22 23 00 00 2026\n\n"); }); }
    if (mode.StartsWith("replay")) { Later(3300, Save); Later(6500, delegate { java = Java(mode == "replay" ? 3000 : 800); }); }
    if (mode == "replay") { life = 13000; Later(9900, delegate { File.WriteAllText(@"..\..\..\stageplays\Facade Stageplay fake.txt", "FACADE STAGEPLAY\nTue Dec 22 23 30 00 2026\n\nTRIP\nYou again?\n"); }); }
    var f = new QuietForm { Text = "Fake Facade (" + mode + ")", Width = window ? 660 : 320, Height = window ? 520 : 120, ShowInTaskbar = false, StartPosition = FormStartPosition.Manual, Left = -20000, Top = -20000 };       // never on a monitor
    var t = new System.Windows.Forms.Timer { Interval = life };
    t.Tick += delegate { f.Close(); };
    t.Start();
    Application.Run(f);
    if (java != null) try { java.Kill(); } catch (Exception) { }
    if (mode == "normal") Save();
    return 0;
  }
}
