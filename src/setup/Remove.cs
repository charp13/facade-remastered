using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32;

namespace FacadeSetup {
  /// <summary>
  /// After a removal that left things of the player: where they are, and which folders around it this program had made. A small file next to the stored
  /// keys. The next installation proposes that place again and then deletes the file.
  /// </summary>
  public static class Kept {
    static string Note { get { return Path.Combine(Uninstaller.KeyFolder, "kept-place.txt"); } }
    static string[] Lines() { try { return File.Exists(Note) ? File.ReadAllLines(Note).Where(delegate(string l) { return l.Trim().Length > 0; }).ToArray() : new string[0]; } catch (Exception) { return new string[0]; } }
    public static void Write(Place at, IEnumerable<string> made) { try { Files.Write(Note, string.Join("\r\n", new[] { at.Root }.Concat(made)) + "\r\n"); } catch (Exception e) { Log.Write("kept: " + e.Message); } }
    /// <summary>The place from before, when it still holds only what was left there; else null.</summary>
    public static string Root() { string[] l = Lines(); try { return l.Length > 0 && Of(new Place(l[0])).Length > 0 && Installer.BadPlace(new Place(l[0]), false).Length == 0 ? l[0] : null; } catch (Exception) { return null; } }
    public static List<string> Made(Place at) { string[] l = Lines(); return l.Length > 0 && l[0].Equals(at.Root, StringComparison.OrdinalIgnoreCase) ? l.Skip(1).ToList() : new List<string>(); }
    public static void Forget(Place at) {
      string[] l = Lines(); if (l.Length == 0 || !l[0].Equals(at.Root, StringComparison.OrdinalIgnoreCase)) return;
      try { Files.Delete(Note); if (!Directory.EnumerateFileSystemEntries(Uninstaller.KeyFolder).Any()) Directory.Delete(Uninstaller.KeyFolder, false); } catch (Exception e) { Log.Write("kept: " + e.Message); }
    }
    /// <summary>"Your stageplays and settings from before are still here and will be used.", or "".</summary>
    public static string Of(Place at) {
      if (State.Read(at).Exists) return ""; List<string> n = new Uninstaller(at).Personal().Select(delegate(Tuple<string, int> t) { return Uninstaller.Names[t.Item1]; }).ToList(); if (n.Count == 0) return "";
      string s = n.Count == 1 ? n[0] : string.Join(", ", n.Take(n.Count - 1)) + " and " + n.Last(); return "Your " + s + " from before are still here and will be used.";
    }
  }

  /// <summary>Removes what this program put there and what the game made while running. Things of the player only when they say so; unknown files never.</summary>
  public sealed class Uninstaller {
    readonly Place at; readonly State state;
    public Uninstaller(Place p) { at = p; state = State.Read(p); }
    public static string Key(Place p) { return @"Software\Microsoft\Windows\CurrentVersion\Uninstall\FacadeRemastered-" + Files.Hash(System.Text.Encoding.UTF8.GetBytes(p.Root.ToLowerInvariant())).Substring(0, 8); }

    public static readonly Dictionary<string, string> Names = new Dictionary<string, string> { { @"stageplays", "stageplays" }, { @"util\mod\scripts", "own prompts" }, { @"util\mod\llm\data\story_cards_written", "stories written for you" }, { @"util\mod\facademod.properties", "settings" }, { @"util\mod\launcher.properties", "launcher options" } };
    /// <summary>What belongs to the player and is there now: path, number of files.</summary>
    public List<Tuple<string, int>> Personal() {
      var l = new List<Tuple<string, int>>();
      foreach (string p in Place.Personal) { string f = at.P(p); int n = File.Exists(f) ? 1 : Directory.Exists(f) && !Files.IsLink(f) ? Directory.GetFiles(f, "*", SearchOption.AllDirectories).Length : 0; if (n > 0) l.Add(Tuple.Create(p, n)); }
      return l;
    }
    public static string KeyFolder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "FacadeRemastered");        // tests use another one
    public static bool HasKeys { get { try { return Directory.Exists(KeyFolder) && Directory.GetFiles(KeyFolder, "*.key").Length > 0; } catch (Exception) { return false; } } }

    static readonly Regex Made = new Regex(@"^(logs\\|util\\sources\\facade\\eventlogs\\|util\\sources\\facade\\Sounds\\(grace|trip)\\\d\d\\\d{5}\.wav|util\\sources\\facade\\(Sounds|animation)\\\.|util\\sources\\facade\\animation\\.*\.tmp$|util\\mod\\llm\\(tmp|venv)\\|util\\mod\\llm\\voice\\(tmp|cache|venv)\\|util\\mod\\(display\.starting|facademod\.debug|facademod\.safe-mode.*|debug-cmd.*|slots-silence\.txt|llm\\data\\(slots\.json|datypes\.json|lines\.jsonl)(\.tmp)?)$|util\\mod\\llm\\.*\\__pycache__\\|util\\mod\\llm\\__pycache__\\)", RegexOptions.IgnoreCase);

    /// <summary>
    /// own: remove the player's things as well. keys: also the stored keys, which every installation on this computer uses. Returns what stays: things of
    /// the player, unknown files, linked folders. When files of ours cannot be deleted, the list of what is installed stays too, so that it can be tried again.
    /// </summary>
    public List<string> Run(bool own, bool keys, Action<double, string> say, CancellationToken ct) {
      if (!state.Exists || at.Root.Length < 4) throw new SetupException(SetupException.BadPlace, "Nothing to remove", "There is no installation in this folder. Nothing was changed.");
      string busy = Installer.Running(at, true); if (busy.Length > 0) throw new SetupException(SetupException.Running, "Something is still running", busy);
      foreach (string d in new[] { "util", @"util\setup" }) if (Files.IsLink(at.P(d))) throw new SetupException(SetupException.BadPlace, "A folder leads somewhere else", d + " in the installation is only a link to another folder. Put the real folder back in its place, then try again. Nothing was changed.");
      var ours = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
      foreach (GameFolder.Entry e in GameFolder.List) ours.Add(e.Rel);
      foreach (string o in Patches.Outputs) ours.Add(o.Replace('/', '\\')); ours.Add(Installer.Readme);
      string lists = Path.Combine(at.Setup, "files");
      if (Directory.Exists(lists)) foreach (string f in Directory.GetFiles(lists, "*.txt")) foreach (var t in Installer.Recorded(f)) ours.Add(t.Item2);
      foreach (string g in new[] { "kokoro", "qwen", "qwenLarge", "breeze" }) foreach (Download d in Fetch.Group(g)) { ours.Add(@"util\mod\llm\voice\models\" + d.Name); ours.Add(@"util\mod\llm\voice\models\" + d.Name + ".part"); }
      var left = new List<string>(); var stuck = new List<string>();
      using (new Hold(at)) {
        Log.To(at.P(@"logs\setup.log")); Log.Write("removing" + (own ? ", also what is the player's" : "") + (keys ? ", also the keys" : ""));
        state.Units.Clear(); state.Units[State.Leaving] = "1"; try { state.Save(at); } catch (Exception) { }       // from here on it is no longer complete; a full disk must not stop the removal
        List<string> all = Walk(at.Root, "", left).ToList(); int n = 0;
        foreach (string rel in all) {
          ct.ThrowIfCancellationRequested(); if (Files.Under(rel, @"util\setup")) continue;       // comes last
          bool personal = Place.Personal.Any(delegate(string p) { return rel.Equals(p, StringComparison.OrdinalIgnoreCase) || Files.Under(rel, p); });
          if (personal ? own : ours.Contains(rel) || Made.IsMatch(rel) || rel.EndsWith(".fr-new") || rel.EndsWith(".fr-old")) { try { Files.Delete(at.P(rel), stuck.Count < 3); } catch (Exception) { stuck.Add(rel); } }
          else left.Add(rel);
          if (++n % 50 == 0) say((double)n / all.Count, rel);
        }
        if (stuck.Count > 0) {
          Directory.CreateDirectory(at.P("logs")); foreach (string s in stuck.Take(50)) Log.Write("could not be deleted: " + s);
          throw new SetupException(SetupException.Failed, "Not everything could be removed", (stuck.Count == 1 ? "One file is" : stuck.Count + " files are") + " in use or protected, for example " + stuck[0] + ". Close the programs that may use " + (stuck.Count == 1 ? "it" : "them") + " and try again; the rest is already gone.");
        }
      }
      foreach (string rel in Walk(at.Setup, @"util\setup", left).ToList()) try { Files.Delete(at.P(rel)); } catch (Exception) { left.Add(rel); }
      Empty(at.Root);
      foreach (string l in state.Links) try { if (new[] { at.Launcher, state.Root.Length > 0 ? new Place(state.Root).Launcher : "" }.Contains(Shortcut.Target(l) ?? "-", StringComparer.OrdinalIgnoreCase) && !File.Exists(Shortcut.Target(l))) Files.Delete(l); } catch (Exception e) { Log.Write("shortcut: " + e.Message); }
      foreach (string r in new[] { at.Root, state.Root }) if (r.Length > 0 && !State.Read(new Place(r)).Exists) try { Registry.CurrentUser.DeleteSubKeyTree(Key(new Place(r)), false); } catch (Exception) { }
      if (keys && Directory.Exists(KeyFolder)) foreach (string f in Directory.GetFiles(KeyFolder)) { string x = Path.GetFileName(f).ToLowerInvariant(); if (x.EndsWith(".key") || x == "model_needs.json") try { Files.Delete(f); } catch (Exception e) { Log.Write("key: " + e.Message); left.Add(f); } }
      if (keys && Directory.Exists(KeyFolder) && !Directory.EnumerateFileSystemEntries(KeyFolder).Any()) try { Directory.Delete(KeyFolder, false); } catch (Exception e) { Log.Write("keys: " + e.Message); }
      if (Personal().Count > 0) Kept.Write(at, state.Made);
      else {
        Kept.Forget(at);
        foreach (string d in state.Made.OrderByDescending(delegate(string x) { return x.Length; })) try { if (Files.Under(at.Root, d) && Directory.Exists(d) && !Files.IsLink(d) && !Directory.EnumerateFileSystemEntries(d).Any()) Directory.Delete(d, false); } catch (Exception e) { Log.Write("folder: " + e.Message); }       // folders around it that were made for it
      }
      return left;
    }

    /// <summary>All files below a folder, as paths from the root of the installation. A folder that is only a link to another place is not entered; it is reported as left.</summary>
    static IEnumerable<string> Walk(string dir, string rel, List<string> links) {
      if (!Directory.Exists(dir)) yield break; string pre = rel.Length > 0 ? rel + "\\" : "";
      foreach (string f in Directory.GetFiles(dir)) yield return pre + Path.GetFileName(f);
      foreach (string d in Directory.GetDirectories(dir)) { string r = pre + Path.GetFileName(d); if (Files.IsLink(d)) links.Add(r + " (a link to another folder)"); else foreach (string f in Walk(d, r, links)) yield return f; }
    }
    static bool Empty(string dir) {
      bool all = true; foreach (string d in Directory.GetDirectories(dir)) if (Files.IsLink(d) || !Empty(d)) all = false;
      if (!all || Directory.GetFiles(dir).Length > 0) return false;
      try { Files.Unlock(dir); Files.Patient(delegate { Directory.Delete(dir, false); }); return true; } catch (Exception) { return false; }
    }
    /// <summary>Removes empty folders from here upwards, never above "stop".</summary>
    public static void Prune(string dir, string stop) {
      while (dir != null && Files.Under(dir, stop) && Directory.Exists(dir) && !Directory.EnumerateFileSystemEntries(dir).Any()) { try { Directory.Delete(dir, false); } catch (Exception) { return; } dir = Path.GetDirectoryName(dir); }
    }
  }
}
