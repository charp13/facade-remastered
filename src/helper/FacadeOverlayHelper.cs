// FacadeOverlayHelper - native companion for the Facade mod menu (Java 1.4 Swing).
//
// Started by the mod's JVM via Runtime.exec. Talks line-based ASCII over
// stdin (commands) / stdout (events). See notes/overlay_helper.md.
//
// Threads:
//   main    : worker - executes commands, tracks game window / liveness (250 ms tick)
//   stdin   : reads command lines -> cmdQ
//   hotkey  : WH_KEYBOARD_LL hook + GetAsyncKeyState poll (30 ms), message loop
//   writer  : drains outQ -> stdout, flushes after every line
//
// Build: util/build_helper.ps1 (csc.exe, .NET Framework 4, C# 5, /target:winexe).

using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace FacadeMod
{
    internal static class OverlayHelper
    {
        const string Version = "1";

        // ---------------------------------------------------------------- config
        static int hotkeyVk = 0x2D; // VK_INSERT
        static string badKey;
        static int SubtitleKey { get { return hotkeyVk == 0x24 ? 0x2D : 0x24; } }   // Home, or Insert when Home opens the menu
        static bool anyForeground, allowModifiers, debug, stayAfterGame;
        static bool useHook = true, usePoll = true;
        static int parentPidArg, gamePidArg;
        static string gameExe = "animEngineStarter";
        static string gameClass;
        static int trackMs = 250;

        // ---------------------------------------------------------------- state
        static volatile int parentPid;
        static volatile int gamePid;
        static IntPtr parentHandle = IntPtr.Zero;
        static IntPtr gameHandle = IntPtr.Zero;
        static IntPtr gameHwnd = IntPtr.Zero;
        static readonly int selfPid = Process.GetCurrentProcess().Id;

        static readonly BlockingCollection<string> outQ = new BlockingCollection<string>();
        static readonly BlockingCollection<string> cmdQ = new BlockingCollection<string>();
        static readonly Stopwatch clock = Stopwatch.StartNew();
        static Thread writerThread;
        static int exiting;

        const string EofMarker = "\u0000EOF";

        static long Now { get { return clock.ElapsedMilliseconds; } }

        // ======================================================================
        [STAThread]
        static int Main(string[] args)
        {
            if (args.Length > 5 && args[0] == "--render")   // <picture> <out.png> <width> <height> <kind who text>...: see Subtitles.Render
            {
                string[] what = new string[args.Length - 5]; Array.Copy(args, 5, what, 0, what.Length);
                Subtitles.Render(args[1], args[2], int.Parse(args[3]), int.Parse(args[4]), what); return 0;
            }
            try { ParseArgs(args); }
            catch (Exception e) { StartWriter(); Emit("ERR ARGS " + Clean(e.Message)); return Shutdown("bad-args", 2); }

            StartWriter();
            InitParent();
            Subtitles.Init(delegate { return gameHwnd; }, delegate { return ClassifyForeground() != "other" && gameHwnd != IntPtr.Zero && !IsIconic(gameHwnd); },
                delegate { return Now; }, delegate(string e) { Emit("ERR SUBTITLE " + Clean(e)); });
            GameAudio.Init(delegate { return gamePid; }, Emit);

            Thread stdin = new Thread(StdinLoop);
            stdin.IsBackground = true; stdin.Name = "stdin";
            stdin.Start();

            if (useHook || usePoll)
            {
                Thread hk = new Thread(HotkeyThread);
                hk.IsBackground = true; hk.Name = "hotkey";
                hk.Start();
            }

            Emit("READY " + Version + " helper=" + selfPid + " parent=" + parentPid +
                 " key=0x" + hotkeyVk.ToString("X2"));
            if (badKey != null) Emit("ERR ARGS unknown key " + Clean(badKey) + ", using Insert");
            return WorkerLoop();
        }

        static void ParseArgs(string[] a)
        {
            for (int i = 0; i < a.Length; i++)
            {
                string s = a[i].ToLowerInvariant();
                switch (s)
                {
                    case "--parent": parentPidArg = ParseInt(Need(a, ref i)); break;
                    case "--game": gamePidArg = ParseInt(Need(a, ref i)); break;
                    case "--game-exe":
                        gameExe = Need(a, ref i);
                        if (gameExe.EndsWith(".exe", StringComparison.OrdinalIgnoreCase))
                            gameExe = gameExe.Substring(0, gameExe.Length - 4);
                        break;
                    case "--game-class": gameClass = Need(a, ref i); break;
                    case "--key": { string k = Need(a, ref i); try { hotkeyVk = ParseKey(k); } catch (Exception) { badKey = k; } break; }    // an unknown key must not cost the subtitles
                    case "--track-ms": trackMs = Math.Max(50, ParseInt(Need(a, ref i))); break;
                    case "--any-foreground": anyForeground = true; break;
                    case "--allow-modifiers": allowModifiers = true; break;
                    case "--no-hook": useHook = false; break;
                    case "--no-poll": usePoll = false; break;
                    case "--stay-after-game": stayAfterGame = true; break;
                    case "--debug": debug = true; break;
                    default: throw new ArgumentException("unknown argument " + a[i]);
                }
            }
        }

        static string Need(string[] a, ref int i)
        {
            if (i + 1 >= a.Length) throw new ArgumentException("missing value for " + a[i]);
            return a[++i];
        }

        static int ParseInt(string s)
        {
            s = s.Trim();
            if (s.StartsWith("0x", StringComparison.OrdinalIgnoreCase))
                return int.Parse(s.Substring(2), NumberStyles.HexNumber, CultureInfo.InvariantCulture);
            return int.Parse(s, CultureInfo.InvariantCulture);
        }

        static int ParseKey(string s)
        {
            int vk;
            try { vk = ParseInt(s); }
            catch (FormatException)
            {
                switch (s.ToUpperInvariant())
                {
                    case "INSERT": case "INS": vk = 0x2D; break;
                    case "HOME": vk = 0x24; break;
                    case "END": vk = 0x23; break;
                    case "PAUSE": vk = 0x13; break;
                    case "SCROLL": case "SCROLLLOCK": vk = 0x91; break;
                    case "DELETE": case "DEL": vk = 0x2E; break;
                    case "PAGEUP": vk = 0x21; break;
                    case "PAGEDOWN": vk = 0x22; break;
                    case "TILDE": case "GRAVE": case "OEM3": vk = (int)MapVirtualKeyW(0x29, 1); if (vk == 0) vk = 0xC0; break;   // the key left of 1, whatever the keyboard writes on it
                    default:
                        if (s.Length >= 2 && (s[0] == 'F' || s[0] == 'f'))
                        {
                            int n = int.Parse(s.Substring(1), CultureInfo.InvariantCulture);
                            if (n >= 1 && n <= 24) { vk = 0x70 + n - 1; break; }
                        }
                        throw new ArgumentException("unknown key " + s);
                }
            }
            if (vk <= 0 || vk > 0xFE) throw new ArgumentException("key out of range " + s);
            return vk;
        }

        // ---------------------------------------------------------------- output
        static void StartWriter()
        {
            if (writerThread != null) return;
            writerThread = new Thread(WriterLoop);
            writerThread.IsBackground = true; writerThread.Name = "writer";
            writerThread.Start();
        }

        static void WriterLoop()
        {
            Stream s;
            try { s = Console.OpenStandardOutput(); } catch { s = Stream.Null; }
            Encoding enc = Encoding.Default; // matches Java 1.4 default charset on Windows
            foreach (string line in outQ.GetConsumingEnumerable())
            {
                byte[] b = enc.GetBytes(line + "\n");
                try { s.Write(b, 0, b.Length); s.Flush(); }
                catch { Environment.Exit(3); } // reader gone (pipe broken) -> nobody to talk to
            }
        }

        static void Emit(string line)
        {
            try { outQ.Add(line); } catch (InvalidOperationException) { }
        }

        static void Log(string msg) { if (debug) Emit("LOG " + msg); }

        static string Clean(string s)
        {
            return s == null ? "" : s.Replace('\r', ' ').Replace('\n', ' ');
        }

        static int Shutdown(string reason, int code)
        {
            if (Interlocked.Exchange(ref exiting, 1) != 0) return code;
            GameAudio.Stop();
            Emit("BYE " + reason);
            outQ.CompleteAdding();
            if (writerThread != null) writerThread.Join(1500);
            return code;
        }

        // ---------------------------------------------------------------- stdin
        static void StdinLoop()
        {
            try
            {
                StreamReader r = new StreamReader(Console.OpenStandardInput(), Encoding.Default, false);
                string line;
                while ((line = r.ReadLine()) != null)
                {
                    line = line.TrimEnd('\r', '\n');
                    if (line.Trim().Length == 0) continue;
                    cmdQ.Add(line);
                }
            }
            catch { }
            try { cmdQ.Add(EofMarker); } catch { }
        }

        // ---------------------------------------------------------------- worker
        static int WorkerLoop()
        {
            MSG m;
            PeekMessage(out m, IntPtr.Zero, 0, 0, PM_NOREMOVE); // create a message queue (AttachThreadInput needs one)

            long nextTick = 0;
            while (true)
            {
                while (PeekMessage(out m, IntPtr.Zero, 0, 0, PM_REMOVE)) { }

                if (Now >= nextTick)
                {
                    string reason = Tick();
                    if (reason != null) return Shutdown(reason, 0);
                    nextTick = Now + trackMs;
                }
                string cmd;
                int wait = (int)Math.Max(1, nextTick - Now);
                if (cmdQ.TryTake(out cmd, wait))
                {
                    string reason = HandleCommand(cmd);
                    if (reason != null) return Shutdown(reason, 0);
                }
            }
        }

        // last emitted state (null/-1 = force re-emit)
        static string lastRect, lastFg, lastWin;
        static int lastMin = -1;
        static int lastGameAnnounced;
        static long nextGameSearch;

        static void ResetEmitted()
        {
            lastRect = null; lastFg = null; lastWin = null; lastMin = -1; lastGameAnnounced = 0;
        }

        // Returns non-null exit reason to stop.
        static string Tick()
        {
            // parent (JVM) liveness
            if (parentHandle != IntPtr.Zero && WaitForSingleObject(parentHandle, 0) == WAIT_OBJECT_0)
                return "parent-exit";

            // game process
            if (gamePid != 0)
            {
                if (gameHandle != IntPtr.Zero && WaitForSingleObject(gameHandle, 0) == WAIT_OBJECT_0)
                {
                    Emit("GAMEGONE");
                    GameAudio.Stop();
                    CloseHandle(gameHandle); gameHandle = IntPtr.Zero;
                    gamePid = 0; gameHwnd = IntPtr.Zero;
                    ResetEmitted();
                    if (!stayAfterGame) return "game-exit";
                    nextGameSearch = Now + 1000;
                }
            }
            if (gamePid == 0 && Now >= nextGameSearch)
            {
                FindGame();
                nextGameSearch = Now + 1000;
            }
            if (gamePid != 0 && lastGameAnnounced != gamePid)
            {
                Emit("GAME " + gamePid);
                lastGameAnnounced = gamePid;
            }

            // game window
            if (gamePid != 0)
            {
                IntPtr h = FindGameWindow();
                gameHwnd = h;
                if (h != IntPtr.Zero)
                {
                    string win = "0x" + h.ToInt64().ToString("X") + " " + ClassOf(h) + " " + TitleOf(h);
                    if (win != lastWin) { Emit("GAMEWIN " + win); lastWin = win; }

                    int min = IsIconic(h) ? 1 : 0;
                    if (min != lastMin) { Emit("GAMEMIN " + min); lastMin = min; }

                    if (min == 0)
                    {
                        RECT rc; POINT p = new POINT();
                        if (GetClientRect(h, out rc) && ClientToScreen(h, ref p))
                        {
                            string r = p.X + " " + p.Y + " " + (rc.Right - rc.Left) + " " + (rc.Bottom - rc.Top);
                            if (r != lastRect) { Emit("GAMERECT " + r); lastRect = r; }
                        }
                    }
                }
            }

            // foreground classification
            string fg = ClassifyForeground();
            string fgLine = (fg == "other" ? "0 " : "1 ") + fg;
            if (fgLine != lastFg) { Emit("GAMEFG " + fgLine); lastFg = fgLine; }
            return null;
        }

        static string ClassifyForeground()
        {
            IntPtr fw = GetForegroundWindow();
            if (fw == IntPtr.Zero) return "other";
            uint pid;
            GetWindowThreadProcessId(fw, out pid);
            int gp = gamePid, pp = parentPid;
            if (gp != 0 && pid == (uint)gp) return "game";
            if (pp != 0 && pid == (uint)pp) return "overlay";
            return "other";
        }

        // Returns non-null exit reason to stop.
        static string HandleCommand(string line)
        {
            if (line == EofMarker) return "stdin-eof";

            string kw, rest;
            int sp = line.IndexOf(' ');
            if (sp < 0) { kw = line.Trim(); rest = ""; }
            else { kw = line.Substring(0, sp).Trim(); rest = line.Substring(sp + 1); }
            string up = kw.ToUpperInvariant();

            try
            {
                switch (up)
                {
                    case "PING": Emit("PONG"); return null;
                    case "QUIT": return "quit";
                    case "STATUS":
                        ResetEmitted();
                        string r = Tick();
                        Emit("OK STATUS");
                        return r;
                    case "TOPMOST":
                    case "NOTOPMOST":
                        {
                            if (rest.Length == 0) { Emit("ERR " + up + " bad-args"); return null; }
                            IntPtr h = FindOverlay(rest, false);
                            if (h == IntPtr.Zero) { Emit("ERR " + up + " not-found"); return null; }
                            bool on = up == "TOPMOST";
                            if (!Stack(h, on))
                            { Emit("ERR " + up + " failed " + Marshal.GetLastWin32Error()); return null; }
                            bool isTop = (GetWindowLongPtr(h, GWL_EXSTYLE).ToInt64() & WS_EX_TOPMOST) != 0;
                            Emit(isTop == on ? "OK " + up : "ERR " + up + " not-applied");
                            return null;
                        }
                    case "ALPHA":
                        {
                            int ls = rest.LastIndexOf(' ');
                            int a;
                            if (ls <= 0 || !int.TryParse(rest.Substring(ls + 1), NumberStyles.Integer, CultureInfo.InvariantCulture, out a) || a < 0 || a > 255)
                            { Emit("ERR ALPHA bad-args"); return null; }
                            IntPtr h = FindOverlay(rest.Substring(0, ls), false);
                            if (h == IntPtr.Zero) { Emit("ERR ALPHA not-found"); return null; }
                            long ex = GetWindowLongPtr(h, GWL_EXSTYLE).ToInt64();
                            if (a >= 255)
                            {
                                if ((ex & WS_EX_LAYERED) != 0)
                                {
                                    SetWindowLongPtr(h, GWL_EXSTYLE, new IntPtr(ex & ~WS_EX_LAYERED));
                                    RedrawWindow(h, IntPtr.Zero, IntPtr.Zero, RDW_ERASE | RDW_INVALIDATE | RDW_FRAME | RDW_ALLCHILDREN);
                                }
                                Emit("OK ALPHA");
                                return null;
                            }
                            if ((ex & WS_EX_LAYERED) == 0)
                                SetWindowLongPtr(h, GWL_EXSTYLE, new IntPtr(ex | WS_EX_LAYERED));
                            if (!SetLayeredWindowAttributes(h, 0, (byte)a, LWA_ALPHA))
                            { Emit("ERR ALPHA failed " + Marshal.GetLastWin32Error()); return null; }
                            RedrawWindow(h, IntPtr.Zero, IntPtr.Zero, RDW_ERASE | RDW_INVALIDATE | RDW_FRAME | RDW_ALLCHILDREN);
                            Emit("OK ALPHA");
                            return null;
                        }
                    case "FOCUS":
                        {
                            if (rest.Length == 0) { Emit("ERR FOCUS bad-args"); return null; }
                            IntPtr h = FindOverlay(rest, true);
                            if (h == IntPtr.Zero) { Emit("ERR FOCUS not-found"); return null; }
                            Emit(ForceForeground(h) ? "OK FOCUS" : "ERR FOCUS denied");
                            return null;
                        }
                    case "SUBTITLE": // SUBTITLE <ms> <G|T|P|N> <text>
                        {
                            string[] f = rest.Split(new[] { ' ' }, 3);
                            int ms;
                            if (f.Length < 3 || f[1].Length != 1 || !int.TryParse(f[0], NumberStyles.Integer, CultureInfo.InvariantCulture, out ms))
                            { Emit("ERR SUBTITLE bad-args"); return null; }
                            Subtitles.Show(ms, char.ToUpperInvariant(f[1][0]), f[2]);
                            return null;
                        }
                    case "SUBSTYLE": // SUBSTYLE <size in percent> <names 0|1> <dark band 0|1>
                        {
                            string[] f = rest.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries); int size;
                            if (f.Length != 3 || !int.TryParse(f[0], NumberStyles.Integer, CultureInfo.InvariantCulture, out size)) { Emit("ERR SUBSTYLE bad-args"); return null; }
                            Subtitles.Style(size, f[1] != "0", f[2] != "0");
                            return null;
                        }
                    case "GAMEVOLUME": // GAMEVOLUME <0-100>: the game's own music and sounds
                        {
                            int p;
                            if (!int.TryParse(rest.Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out p)) { Emit("ERR GAMEVOLUME bad-args"); return null; }
                            GameAudio.Volume(p);
                            return null;
                        }
                    case "SUBCLEAR":
                        Subtitles.Clear();
                        return null;
                    case "TITLE": case "EPILOGUE": case "NOTICE": // <ms, 0 = automatic> <text>; formats in Subtitles.cs
                        {
                            string[] f = rest.Split(new[] { ' ' }, 2);
                            int ms;
                            if (!int.TryParse(f[0], NumberStyles.Integer, CultureInfo.InvariantCulture, out ms)) { Emit("ERR " + kw.ToUpperInvariant() + " bad-args"); return null; }
                            Subtitles.Card(char.ToUpperInvariant(kw[0]), ms, f.Length > 1 ? f[1] : "");
                            return null;
                        }
                    case "ASK": // ASK <statement|1 option|2 option>, or nothing: the question is over
                        Subtitles.Ask(rest);
                        return null;
                    case "CARDCLEAR":
                        Subtitles.ClearCards();
                        return null;
                    case "FOCUSGAME":
                        {
                            if (gamePid == 0) FindGame();
                            IntPtr h = gamePid != 0 ? FindGameWindow() : IntPtr.Zero;
                            if (h == IntPtr.Zero) { Emit("ERR FOCUSGAME no-game"); return null; }
                            Emit(ForceForeground(h) ? "OK FOCUSGAME" : "ERR FOCUSGAME denied");
                            return null;
                        }
                    default:
                        Emit("ERR " + (kw.Length == 0 ? "?" : kw) + " unknown-command");
                        return null;
                }
            }
            catch (Exception e)
            {
                Emit("ERR " + up + " exception " + Clean(e.GetType().Name + ": " + e.Message));
                return null;
            }
        }

        // ---------------------------------------------------------------- processes
        static void InitParent()
        {
            int pp = parentPidArg != 0 ? parentPidArg : GetParentPid(GetCurrentProcess());
            if (pp <= 0) { Log("parent-unknown"); return; }
            IntPtr h = OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, false, pp);
            if (h == IntPtr.Zero) { Log("parent-open-failed " + Marshal.GetLastWin32Error()); parentPid = pp; return; }
            // Guard against PID reuse: an inferred parent must be older than us.
            if (parentPidArg == 0 && CreationTime(h) > CreationTime(GetCurrentProcess()))
            {
                Log("parent-pid-reused");
                CloseHandle(h);
                parentPid = 0;
                parentHandle = IntPtr.Zero;
                cmdQ.Add("QUIT"); // our real parent is already gone
                return;
            }
            parentPid = pp;
            parentHandle = h;
        }

        static void FindGame()
        {
            int pid = 0;
            if (gamePidArg != 0) pid = gamePidArg;
            else
            {
                // 1) the JVM's parent (the engine ShellExecutes java.exe)
                if (parentHandle != IntPtr.Zero)
                {
                    int gp = GetParentPid(parentHandle);
                    if (gp > 0 && NameMatches(gp)) pid = gp;
                }
                // 2) any process with the game's exe name (newest wins)
                if (pid == 0)
                {
                    DateTime best = DateTime.MinValue;
                    Process[] ps = Process.GetProcessesByName(gameExe);
                    foreach (Process p in ps)
                    {
                        try
                        {
                            DateTime st = DateTime.MinValue;
                            try { st = p.StartTime; } catch { }
                            if (pid == 0 || st > best) { pid = p.Id; best = st; }
                        }
                        finally { p.Dispose(); }
                    }
                }
            }
            // 3) the game's window (works even when process names cannot be read)
            if (pid == 0 && gameExe == "animEngineStarter")
            {
                IntPtr w = FindWindowW("Fa\u00E7ade", null);
                uint wp;
                if (w != IntPtr.Zero && GetWindowThreadProcessId(w, out wp) != 0) pid = (int)wp;
            }
            if (pid == 0) return;
            IntPtr h = OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, false, pid);
            if (h == IntPtr.Zero) { Log("game-open-failed " + pid + " " + Marshal.GetLastWin32Error()); return; }
            if (WaitForSingleObject(h, 0) == WAIT_OBJECT_0) { CloseHandle(h); return; }
            gameHandle = h;
            gamePid = pid;
        }

        static bool NameMatches(int pid)
        {
            try
            {
                using (Process p = Process.GetProcessById(pid))
                    return string.Equals(p.ProcessName, gameExe, StringComparison.OrdinalIgnoreCase);
            }
            catch { return false; }
        }

        static int GetParentPid(IntPtr hProcess)
        {
            PROCESS_BASIC_INFORMATION pbi;
            int len;
            int st = NtQueryInformationProcess(hProcess, 0, out pbi, Marshal.SizeOf(typeof(PROCESS_BASIC_INFORMATION)), out len);
            return st == 0 ? (int)pbi.InheritedFromUniqueProcessId.ToInt64() : 0;
        }

        static long CreationTime(IntPtr h)
        {
            long c, e, k, u;
            return GetProcessTimes(h, out c, out e, out k, out u) ? c : 0;
        }

        // ---------------------------------------------------------------- windows
        static IntPtr FindGameWindow()
        {
            int gp = gamePid;
            if (gp == 0) return IntPtr.Zero;
            IntPtr best = IntPtr.Zero;
            long bestArea = -1;
            EnumWindows(delegate(IntPtr h, IntPtr l)
            {
                uint pid;
                GetWindowThreadProcessId(h, out pid);
                if (pid != (uint)gp || !IsWindowVisible(h)) return true;
                if ((GetWindowLongPtr(h, GWL_EXSTYLE).ToInt64() & WS_EX_TOOLWINDOW) != 0) return true;
                if (gameClass != null && ClassOf(h) != gameClass) return true;
                RECT r;
                GetWindowRect(h, out r);
                long area = IsIconic(h) ? 0 : (long)(r.Right - r.Left) * (r.Bottom - r.Top);
                if (area > bestArea) { bestArea = area; best = h; }
                return true;
            }, IntPtr.Zero);
            return best;
        }

        // Find a top-level window with this exact title owned by the parent (JVM).
        // Retries briefly because Java may still be creating/showing the window.
        static IntPtr FindOverlay(string title, bool mustBeVisible)
        {
            long deadline = Now + 500;
            while (true)
            {
                IntPtr h = FindOverlayOnce(title, mustBeVisible);
                if (h != IntPtr.Zero || Now >= deadline) return h;
                Thread.Sleep(50);
            }
        }

        static IntPtr FindOverlayOnce(string title, bool mustBeVisible)
        {
            int pp = parentPid;
            IntPtr found = IntPtr.Zero, hiddenFound = IntPtr.Zero;
            EnumWindows(delegate(IntPtr h, IntPtr l)
            {
                uint pid;
                GetWindowThreadProcessId(h, out pid);
                if (pp != 0 && pid != (uint)pp) return true;
                if (TitleOf(h) != title) return true;
                if (IsWindowVisible(h)) { found = h; return false; }
                if (hiddenFound == IntPtr.Zero) hiddenFound = h;
                return true;
            }, IntPtr.Zero);
            if (found != IntPtr.Zero) return found;
            return mustBeVisible ? IntPtr.Zero : hiddenFound;
        }

        // The menu belongs to the game. on: above everything, as long as one of the two is in front. Off: directly above the game's
        // window and below whatever covers that; HWND_NOTOPMOST alone would leave the menu in front of the program the player just
        // turned to. What the menu has opened itself (a question, a list) goes along and stays in front of it.
        static bool Stack(IntPtr menu, bool on)
        {
            List<IntPtr> all = new List<IntPtr>(); // front to back, the menu last
            EnumWindows(delegate(IntPtr h, IntPtr l)
            {
                if (h != menu && GetWindow(h, GW_OWNER) == menu && IsWindowVisible(h)) all.Add(h);
                return true;
            }, IntPtr.Zero);
            all.Add(menu);
            IntPtr after = IntPtr.Zero, game = gameHwnd;
            if (!on && game != IntPtr.Zero && !IsIconic(game))
            {
                after = GetWindow(game, GW_HWNDPREV);
                while (after != IntPtr.Zero && all.Contains(after)) after = GetWindow(after, GW_HWNDPREV);
                if (after != IntPtr.Zero && (GetWindowLongPtr(after, GWL_EXSTYLE).ToInt64() & WS_EX_TOPMOST) != 0) after = IntPtr.Zero;
            }
            bool ok = true;
            if (after != IntPtr.Zero) // behind a normal window: that alone ends "always on top"
                foreach (IntPtr h in all) { ok = SetWindowPos(h, after, 0, 0, 0, 0, SwpStack); after = h; }
            else // the game is the frontmost normal window, or nothing is known about it
                for (int i = all.Count - 1; i >= 0; i--)
                {
                    bool set = SetWindowPos(all[i], on ? HWND_TOPMOST : HWND_NOTOPMOST, 0, 0, 0, 0, SwpStack);
                    if (all[i] == menu) ok = set;
                }
            return ok;
        }

        static string TitleOf(IntPtr h)
        {
            // InternalGetWindowText does not send WM_GETTEXT, so a hung target can't block us.
            StringBuilder sb = new StringBuilder(512);
            InternalGetWindowText(h, sb, sb.Capacity);
            return sb.ToString();
        }

        static string ClassOf(IntPtr h)
        {
            StringBuilder sb = new StringBuilder(256);
            GetClassName(h, sb, sb.Capacity);
            return sb.ToString();
        }

        static bool WaitForeground(IntPtr h, int ms)
        {
            long end = Now + ms;
            while (true)
            {
                if (GetForegroundWindow() == h) return true;
                if (Now >= end) return false;
                Thread.Sleep(10);
            }
        }

        // Bring h to the foreground despite the foreground lock.
        static bool ForceForeground(IntPtr h)
        {
            if (IsIconic(h)) ShowWindow(h, SW_RESTORE);
            if (GetForegroundWindow() == h) return true;

            // 1) plain attempt
            if (SetForegroundWindow(h) && WaitForeground(h, 60)) return true;

            // 2) an (empty) injected input makes us the "last input" process, which
            //    lifts the foreground lock for this call (same trick PowerToys uses).
            INPUT[] inp = new INPUT[1];
            inp[0].type = INPUT_MOUSE;
            SendInput(1, inp, Marshal.SizeOf(typeof(INPUT)));
            if (SetForegroundWindow(h) && WaitForeground(h, 80)) return true;

            // 3) share input state with the current foreground thread
            IntPtr fg = GetForegroundWindow();
            uint dummy;
            uint fgThread = fg != IntPtr.Zero ? GetWindowThreadProcessId(fg, out dummy) : 0;
            uint me = GetCurrentThreadId();
            bool attached = fgThread != 0 && fgThread != me && AttachThreadInput(me, fgThread, true);
            try
            {
                BringWindowToTop(h);
                SetForegroundWindow(h);
                SetActiveWindow(h);
                SetFocus(h);
            }
            finally
            {
                if (attached) AttachThreadInput(me, fgThread, false);
            }
            if (WaitForeground(h, 120)) return true;

            // 4) last resort: Alt tap (clears the lock on all Windows versions)
            keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY, UIntPtr.Zero);
            keybd_event(VK_MENU, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, UIntPtr.Zero);
            SetForegroundWindow(h);
            return WaitForeground(h, 150);
        }

        // ---------------------------------------------------------------- hotkey
        static LowLevelKeyboardProc hookProc; // keep delegate alive
        static IntPtr hookHandle = IntPtr.Zero;
        static bool hookDown, homeDown, pollPrev, homePrev;
        static long hookLastEvent = -100000, homeLastEvent = -100000, lastFire = -100000;
        const int RepeatMs = 1200; // a held key repeats at least this often; later it is a new press whose release Windows did not report

        [DllImport("user32.dll")] static extern uint MapVirtualKeyW(uint code, uint type);

        static void HotkeyThread()
        {
            MSG m;
            PeekMessage(out m, IntPtr.Zero, 0, 0, PM_NOREMOVE);
            if (useHook)
            {
                hookProc = HookCallback;
                hookHandle = SetWindowsHookEx(WH_KEYBOARD_LL, hookProc, GetModuleHandle(null), 0);
                if (hookHandle == IntPtr.Zero) Log("hook-failed " + Marshal.GetLastWin32Error() + " (polling only)");
            }
            if (usePoll)
            {
                // prime: discard a stale "pressed since last call" bit and an already-held key
                pollPrev = (GetAsyncKeyState(hotkeyVk) & 0x8000) != 0;
                homePrev = (GetAsyncKeyState(SubtitleKey) & 0x8000) != 0;
                SetTimer(IntPtr.Zero, IntPtr.Zero, 30, IntPtr.Zero);
            }

            while (GetMessage(out m, IntPtr.Zero, 0, 0) > 0)
            {
                if (m.message == WM_TIMER && m.hwnd == IntPtr.Zero) { Poll(); continue; }
                TranslateMessage(ref m);
                DispatchMessage(ref m);
            }
        }

        static IntPtr HookCallback(int nCode, IntPtr wParam, IntPtr lParam)
        {
            if (nCode >= 0)
            {
                int vk = Marshal.ReadInt32(lParam);
                if (vk == hotkeyVk)
                {
                    int flags = Marshal.ReadInt32(lParam, 8);
                    if (Now - hookLastEvent > RepeatMs) hookDown = false;
                    hookLastEvent = Now;
                    if ((flags & LLKHF_UP) == 0)
                    {
                        if (!hookDown) { hookDown = true; OnHotkey("hook"); }
                    }
                    else hookDown = false;
                }
                else if (vk == SubtitleKey) // in the game only: subtitles on / off
                {
                    bool up = (Marshal.ReadInt32(lParam, 8) & LLKHF_UP) != 0;
                    if (Now - homeLastEvent > RepeatMs) homeDown = false;
                    homeLastEvent = Now;
                    if (!up && !homeDown) OnSubtitles();
                    homeDown = !up;
                }
            }
            return CallNextHookEx(hookHandle, nCode, wParam, lParam); // never swallow the key
        }

        static void Poll()
        {
            // 0x8000 = down now; 0x0001 = pressed since the previous call (catches taps
            // shorter than the poll interval).
            bool cur = (GetAsyncKeyState(hotkeyVk) & 0x8001) != 0;
            // Fallback only: if the hook saw this key recently it already handled it.
            if (cur && !pollPrev && Now - hookLastEvent > 250) OnHotkey("poll");
            pollPrev = cur;
            cur = (GetAsyncKeyState(SubtitleKey) & 0x8001) != 0;
            if (cur && !homePrev && Now - homeLastEvent > 250) OnSubtitles();
            homePrev = cur;
        }

        static void OnSubtitles()
        {
            if (ClassifyForeground() == "game" && !ModifiersDown()) Emit("SUBTITLES");
        }

        static void OnHotkey(string source)
        {
            long now = Now;
            if (now - lastFire < 150) { Log("hotkey-ignored debounce"); return; }
            if (!allowModifiers && ModifiersDown()) { Log("hotkey-ignored modifiers"); return; }
            if (!anyForeground)
            {
                string fg = ClassifyForeground();
                if (fg == "other") { Log("hotkey-ignored foreground"); return; }
            }
            lastFire = now;
            Emit("TOGGLE");
            Log("hotkey " + source);
        }

        static bool ModifiersDown()
        {
            return (GetAsyncKeyState(0x10) & 0x8000) != 0   // shift (Shift+Ins = paste)
                || (GetAsyncKeyState(0x11) & 0x8000) != 0   // ctrl  (Ctrl+Ins = copy)
                || (GetAsyncKeyState(0x12) & 0x8000) != 0   // alt
                || (GetAsyncKeyState(0x5B) & 0x8000) != 0   // lwin
                || (GetAsyncKeyState(0x5C) & 0x8000) != 0;  // rwin
        }

        // ================================================================ Win32
        const uint PM_NOREMOVE = 0, PM_REMOVE = 1;
        const uint WM_TIMER = 0x0113;
        const int WH_KEYBOARD_LL = 13;
        const int LLKHF_UP = 0x80;
        const int GWL_EXSTYLE = -20;
        const long WS_EX_TOPMOST = 0x8, WS_EX_TOOLWINDOW = 0x80, WS_EX_LAYERED = 0x80000;
        const uint LWA_ALPHA = 0x2;
        const uint SwpStack = 0x1 | 0x2 | 0x10 | 0x200; // NOSIZE, NOMOVE, NOACTIVATE, NOOWNERZORDER
        const uint GW_HWNDPREV = 3, GW_OWNER = 4;
        static readonly IntPtr HWND_TOPMOST = new IntPtr(-1), HWND_NOTOPMOST = new IntPtr(-2);
        const uint RDW_INVALIDATE = 0x1, RDW_ERASE = 0x4, RDW_ALLCHILDREN = 0x80, RDW_FRAME = 0x400;
        const int SW_RESTORE = 9;
        const uint INPUT_MOUSE = 0;
        const byte VK_MENU = 0x12;
        const uint KEYEVENTF_EXTENDEDKEY = 0x1, KEYEVENTF_KEYUP = 0x2;
        const uint SYNCHRONIZE = 0x00100000, PROCESS_QUERY_LIMITED_INFORMATION = 0x1000;
        const uint WAIT_OBJECT_0 = 0;

        [StructLayout(LayoutKind.Sequential)]
        struct POINT { public int X, Y; }

        [StructLayout(LayoutKind.Sequential)]
        struct RECT { public int Left, Top, Right, Bottom; }

        [StructLayout(LayoutKind.Sequential)]
        struct MSG
        {
            public IntPtr hwnd; public uint message; public IntPtr wParam; public IntPtr lParam;
            public uint time; public POINT pt;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct MOUSEINPUT
        {
            public int dx, dy; public uint mouseData, dwFlags, time; public IntPtr dwExtraInfo;
        }

        [StructLayout(LayoutKind.Sequential)]
        struct INPUT
        {
            public uint type; public MOUSEINPUT mi; // mouse is the largest union member
        }

        [StructLayout(LayoutKind.Sequential)]
        struct PROCESS_BASIC_INFORMATION
        {
            public IntPtr ExitStatus, PebBaseAddress, AffinityMask, BasePriority, UniqueProcessId, InheritedFromUniqueProcessId;
        }

        delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
        delegate IntPtr LowLevelKeyboardProc(int nCode, IntPtr wParam, IntPtr lParam);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern IntPtr FindWindowW(string cls, string title);
        [DllImport("user32.dll")] static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lParam);
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
        [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
        [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int InternalGetWindowText(IntPtr h, StringBuilder s, int n);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
        [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
        [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h, out RECT r);
        [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr h, ref POINT p);
        [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr h, uint which);
        [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
        [DllImport("user32.dll")] static extern bool BringWindowToTop(IntPtr h);
        [DllImport("user32.dll")] static extern IntPtr SetActiveWindow(IntPtr h);
        [DllImport("user32.dll")] static extern IntPtr SetFocus(IntPtr h);
        [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
        [DllImport("user32.dll")] static extern bool AttachThreadInput(uint a, uint b, bool attach);
        [DllImport("user32.dll", SetLastError = true)] static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
        [DllImport("user32.dll", SetLastError = true)] static extern bool SetLayeredWindowAttributes(IntPtr h, uint key, byte alpha, uint flags);
        [DllImport("user32.dll")] static extern bool RedrawWindow(IntPtr h, IntPtr rc, IntPtr rgn, uint flags);
        [DllImport("user32.dll")] static extern uint SendInput(uint n, INPUT[] inputs, int size);
        [DllImport("user32.dll")] static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
        [DllImport("user32.dll")] static extern short GetAsyncKeyState(int vk);
        [DllImport("user32.dll", SetLastError = true)] static extern IntPtr SetWindowsHookEx(int id, LowLevelKeyboardProc fn, IntPtr mod, uint thread);
        [DllImport("user32.dll")] static extern IntPtr CallNextHookEx(IntPtr hook, int code, IntPtr w, IntPtr l);
        [DllImport("user32.dll")] static extern UIntPtr SetTimer(IntPtr h, IntPtr id, uint ms, IntPtr fn);
        [DllImport("user32.dll")] static extern int GetMessage(out MSG m, IntPtr h, uint min, uint max);
        [DllImport("user32.dll")] static extern bool PeekMessage(out MSG m, IntPtr h, uint min, uint max, uint remove);
        [DllImport("user32.dll")] static extern bool TranslateMessage(ref MSG m);
        [DllImport("user32.dll")] static extern IntPtr DispatchMessage(ref MSG m);

        [DllImport("user32.dll", EntryPoint = "GetWindowLong")] static extern int GetWindowLong32(IntPtr h, int i);
        [DllImport("user32.dll", EntryPoint = "GetWindowLongPtr")] static extern IntPtr GetWindowLongPtr64(IntPtr h, int i);
        [DllImport("user32.dll", EntryPoint = "SetWindowLong")] static extern int SetWindowLong32(IntPtr h, int i, int v);
        [DllImport("user32.dll", EntryPoint = "SetWindowLongPtr")] static extern IntPtr SetWindowLongPtr64(IntPtr h, int i, IntPtr v);

        static IntPtr GetWindowLongPtr(IntPtr h, int i)
        {
            return IntPtr.Size == 8 ? GetWindowLongPtr64(h, i) : new IntPtr(GetWindowLong32(h, i));
        }

        static IntPtr SetWindowLongPtr(IntPtr h, int i, IntPtr v)
        {
            return IntPtr.Size == 8 ? SetWindowLongPtr64(h, i, v) : new IntPtr(SetWindowLong32(h, i, v.ToInt32()));
        }

        [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
        [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr GetModuleHandle(string name);
        [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
        [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
        [DllImport("kernel32.dll")] static extern uint WaitForSingleObject(IntPtr h, uint ms);
        [DllImport("kernel32.dll")] static extern bool GetProcessTimes(IntPtr h, out long creation, out long exit, out long kernel, out long user);
        [DllImport("ntdll.dll")] static extern int NtQueryInformationProcess(IntPtr h, int cls, out PROCESS_BASIC_INFORMATION pbi, int size, out int ret);
    }
}
