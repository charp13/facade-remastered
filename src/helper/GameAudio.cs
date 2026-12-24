// The volume of the game's own music and sounds (GAMEVOLUME <0-100>), through the entry of the game process in Windows'
// volume mixer. The voices come from another process and are not touched. The number is relative to what the player had
// set there. Windows remembers the volume of a program for good, so the old value is put back when the game ends; until
// then it stands in util\mod\audio.restore, in case this helper is killed. A change made in the mixer itself wins.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace FacadeMod
{
    internal static class GameAudio
    {
        sealed class Entry
        {
            public string Id; public float Old, Set; public bool Hands;     // Hands: the player moved it in the mixer, we keep off
            public Dictionary<string, ISimpleAudioVolume> Live = new Dictionary<string, ISimpleAudioVolume>();
        }

        static readonly Dictionary<string, Entry> entries = new Dictionary<string, Entry>();
        static readonly AutoResetEvent wake = new AutoResetEvent(false);
        static Dictionary<string, float> saved;      // of a start that did not end properly
        static volatile int percent = 100;
        static volatile bool stop;
        static bool said; static int errors;
        static Thread thread; static Func<int> gamePid; static Action<string> emit; static string file;
        static Guid context = new Guid("5b0f7f0e-3c1a-4a55-9a43-0d0f6c9d2a01");

        public static void Init(Func<int> pid, Action<string> say) { gamePid = pid; emit = say; file = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "audio.restore"); }

        public static void Volume(int p)
        {
            percent = Math.Max(0, Math.Min(100, p)); said = false;
            if (thread == null)
            {
                if (percent == 100 && !File.Exists(file)) return;       // nothing to do, and nothing was ever done
                thread = new Thread(Loop); thread.IsBackground = true; thread.Name = "audio"; thread.SetApartmentState(ApartmentState.MTA); thread.Start();
            }
            else { foreach (Entry e in Snapshot()) if (e.Hands) { e.Set = e.Old; e.Hands = false; } wake.Set(); }
        }

        static Entry[] Snapshot() { lock (entries) { Entry[] a = new Entry[entries.Count]; entries.Values.CopyTo(a, 0); return a; } }

        /// <summary>Puts the old volume back. Also works in the moment after the game has gone.</summary>
        public static void Stop()
        {
            if (thread == null) return;
            stop = true; wake.Set(); thread.Join(2000); thread = null; stop = false;
        }

        static void Loop()
        {
            saved = Load();
            while (!stop)
            {
                try { Apply(); }
                catch (Exception e) { if (errors++ < 3) emit("ERR GAMEVOLUME " + e.GetType().Name + " " + e.Message.Replace('\r', ' ').Replace('\n', ' ')); }
                wake.WaitOne(entries.Count > 0 ? 1000 : 250);
            }
            foreach (Entry e in Snapshot())
                if (!e.Hands) foreach (ISimpleAudioVolume v in e.Live.Values) try { v.SetMasterVolume(e.Old, ref context); } catch (Exception) { }
            lock (entries) entries.Clear();
            saved.Clear(); Save();
        }

        static void Apply()
        {
            int pid = gamePid(); if (pid == 0) return;
            foreach (IAudioSessionControl2 c in Sessions(pid))
            {
                string id, one; ISimpleAudioVolume v = (ISimpleAudioVolume)c; float cur;
                if (c.GetSessionIdentifier(out id) != 0 || c.GetSessionInstanceIdentifier(out one) != 0 || v.GetMasterVolume(out cur) != 0) continue;
                Entry e; bool known;
                lock (entries) known = entries.TryGetValue(id, out e);
                if (!known)
                {
                    float was; e = new Entry { Id = id, Old = saved.TryGetValue(id, out was) ? was : cur, Set = cur };
                    lock (entries) entries[id] = e;
                }
                if (!e.Live.ContainsKey(one))
                {
                    // the same program again: Windows gives it the last volume, which is ours; anything else is the player's own
                    if (known && !Near(cur, e.Set) && !Near(cur, e.Old)) e.Old = cur;
                    e.Live[one] = v;
                }
                else if (!e.Hands && !Near(cur, e.Set)) { e.Hands = true; e.Old = cur; Save(); emit("GAMEAUDIO mixer " + Number(cur)); }
                if (e.Hands) continue;
                float want = e.Old * percent / 100f;
                if (!Near(cur, want) || !Near(e.Set, want))
                {
                    e.Set = want; Save();                               // first on the disk, then in the mixer
                    v.SetMasterVolume(want, ref context);
                }
                if (!said) { said = true; emit("GAMEAUDIO " + percent + " " + Number(e.Old) + " " + Number(want)); }
            }
        }

        static bool Near(float a, float b) { return Math.Abs(a - b) < 0.006f; }
        static string Number(float f) { return f.ToString("0.###", CultureInfo.InvariantCulture); }

        static Dictionary<string, float> Load()
        {
            Dictionary<string, float> d = new Dictionary<string, float>();
            try
            {
                if (File.Exists(file)) foreach (string l in File.ReadAllLines(file, Encoding.UTF8))
                {
                    int t = l.IndexOf('\t'); float f;
                    if (t > 0 && float.TryParse(l.Substring(0, t), NumberStyles.Float, CultureInfo.InvariantCulture, out f) && f >= 0 && f <= 1) d[l.Substring(t + 1)] = f;
                }
            }
            catch (Exception) { }
            return d;
        }

        static void Save()
        {
            StringBuilder b = new StringBuilder();
            foreach (KeyValuePair<string, float> s in saved) if (!entries.ContainsKey(s.Key)) b.Append(Number(s.Value)).Append('\t').Append(s.Key).Append("\r\n");
            foreach (Entry e in Snapshot()) if (!e.Hands && !Near(e.Set, e.Old)) b.Append(e.Old.ToString("R", CultureInfo.InvariantCulture)).Append('\t').Append(e.Id).Append("\r\n");
            try { if (b.Length > 0) File.WriteAllText(file, b.ToString(), new UTF8Encoding(false)); else if (File.Exists(file)) File.Delete(file); } catch (Exception) { }
        }

        /// <summary>The mixer entries of a process on every connected output.</summary>
        static List<IAudioSessionControl2> Sessions(int pid)
        {
            List<IAudioSessionControl2> l = new List<IAudioSessionControl2>();
            IMMDeviceEnumerator en = (IMMDeviceEnumerator)new MMDeviceEnumerator(); IMMDeviceCollection all; int n;
            if (en.EnumAudioEndpoints(0, 1, out all) != 0 || all.GetCount(out n) != 0) return l;
            for (int i = 0; i < n; i++)
            {
                IMMDevice d; object o; IAudioSessionEnumerator se; int m; Guid iid = typeof(IAudioSessionManager2).GUID;
                if (all.Item(i, out d) != 0 || d.Activate(ref iid, 23, IntPtr.Zero, out o) != 0) continue;
                if (((IAudioSessionManager2)o).GetSessionEnumerator(out se) != 0 || se.GetCount(out m) != 0) continue;
                for (int k = 0; k < m; k++)
                {
                    IAudioSessionControl c; int p;
                    if (se.GetSession(k, out c) != 0) continue;
                    IAudioSessionControl2 c2 = c as IAudioSessionControl2;
                    if (c2 != null && c2.GetProcessId(out p) >= 0 && p == pid) l.Add(c2);
                }
            }
            return l;
        }

        // ------------------------------------------------------------------------------------------------ Core Audio
        [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumerator { }

        [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IMMDeviceEnumerator { [PreserveSig] int EnumAudioEndpoints(int flow, int states, out IMMDeviceCollection all); }

        [ComImport, Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IMMDeviceCollection { [PreserveSig] int GetCount(out int n); [PreserveSig] int Item(int i, out IMMDevice d); }

        [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IMMDevice { [PreserveSig] int Activate(ref Guid iid, int ctx, IntPtr p, [MarshalAs(UnmanagedType.IUnknown)] out object o); }

        [ComImport, Guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IAudioSessionManager2 { void A(); void B(); [PreserveSig] int GetSessionEnumerator(out IAudioSessionEnumerator e); }

        [ComImport, Guid("E2F5BB11-0570-40CA-ACDD-3AA01277DEE8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IAudioSessionEnumerator { [PreserveSig] int GetCount(out int n); [PreserveSig] int GetSession(int i, out IAudioSessionControl c); }

        [ComImport, Guid("F4B1A599-7266-4319-A8CA-E70ACB11E8CD"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IAudioSessionControl { }

        [ComImport, Guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface IAudioSessionControl2
        {
            void GetState(); void GetDisplayName(); void SetDisplayName(); void GetIconPath(); void SetIconPath(); void GetGrouping(); void SetGrouping(); void Register(); void Unregister();
            [PreserveSig] int GetSessionIdentifier([MarshalAs(UnmanagedType.LPWStr)] out string s);
            [PreserveSig] int GetSessionInstanceIdentifier([MarshalAs(UnmanagedType.LPWStr)] out string s);
            [PreserveSig] int GetProcessId(out int pid);
        }

        [ComImport, Guid("87CE5498-68D6-44E5-9215-6DA47EF883D8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        interface ISimpleAudioVolume { [PreserveSig] int SetMasterVolume(float v, ref Guid context); [PreserveSig] int GetMasterVolume(out float v); }
    }
}
