# How it works

Contains spoilers for the game.

## Parts

| Folder | What | Language |
|---|---|---|
| `src/facade` | The mod inside the game's own Java: takes the evening over, moves Grace and Trip, mod menu | Java, compiled for the Java 1.4 that comes with the game |
| `src/helper` | Draws the mod menu, subtitles and questions over the game window, plays the voices | C# 5, .NET Framework |
| `src/display` | The large picture. A `DINPUT8.dll` next to the game that stands between it and Windows' graphics | C, 32 bit |
| `src/llm` | The AI helper: writer, drama manager, stories, voices | Python |
| `src/llm/voice` | A separate process that runs the voices of this computer | Python and two C++ programs |
| `src/launcher` | The launcher | C# 5, WPF |
| `src/setup` | The installer; shares its look with the launcher | C# 5, WPF |

The game starts its Java, the Java starts the AI helper and talks to it in lines of text over its standard input and output
(`ModLlmBridge.java`, `protocol.py`). Comments in the sources mention files in `notes/` and scripts such as `build_llm.ps1`: working notes and tools of the developers that are not part of this
repository.

## What the installer changes in the player's copy

The original game is only read. The installer copies it to a folder of its own, compares every file with
[`src/setup/game-files.txt`](../src/setup/game-files.txt) while copying, and then changes **the copy**. All changes are listed in
[`src/setup/patches.json`](../src/setup/patches.json), each with a SHA-256 before and after. Anything that does not match is refused.

1. **`animEngineDLL.dll`**, 57 bytes differ: the command line with which the engine starts Java. The mod's folder comes first on the class path, and the class
   verifier is off, because the old one does not understand newer compilers.
2. **Ten Java classes**, in copies below `util/mod`: in each, one name in the table of names points to a class of the mod instead. No instruction changes.
   Seven are hooks (typed text, parser, clicks, gestures, the recorded lines of each of the two, finished actions), two let the mod post behaviours to
   Grace and Trip, and one gives the game's start-up class another name so that ours can run first.
3. **`graceScript.sbinary`, `tripScript.sbinary`**: 73 dialogue scripts per character that have no recording get new lengths, so that their mouths
   move as long as a new line takes (`util/build_slots.py`). The originals are kept in `util/setup/original`.
4. **One new class for the old Java**, `java.lang.StringBuilder`, in the folder `classes` of the game's Java. Sun's own files stay as they are.
5. The names a player can choose from and the dialogue of 2005 (for the Enhanced mode) are read from the player's copy on the player's computer.

## Folders of an installation

```
Facade Remastered.exe        the launcher
stageplays\                  the evenings                                   (the player's)
logs\
util\classes, j2re1.4.2_06, sources\facade     the copy of the game
util\mod\                    the mod; facademod.properties = settings       (the player's)
util\mod\scripts\            own prompts                                    (the player's)
util\mod\llm\                AI helper, with a Python of its own in venv\Scripts
util\mod\llm\voice\          voices, models, with another Python of its own
util\setup\setup.exe         the installer, for changes, repairs and removing
util\setup\installed.json    what is installed; a step is only listed once it is finished
util\setup\files\            which files belong to which step, with SHA-256
```

The installation is a plain folder, but `slots.json` contains its path: after moving it, use "Repair" in the installer.

## The installer

Every step can be repeated. A step is taken off the list before it starts and written down when it is done, so after a crash, a full disk or a stop the
installer knows where to go on. Our own files are unpacked beside the installation and exchanged at the end; if one cannot be replaced, the others go back.
An interrupted download continues where it stopped. `Repair` compares every file with its SHA-256; the game's speech files are only checked for format and
length, because the game's setup unpacks them anew on every computer.

No administrator rights are needed. In the registry it only writes the entry for Windows' list of programs, for the current user.

Python is python.org's "embeddable" package. Its `python3xx._pth` file restricts it to the mod's folders, so it cannot collide with a Python that is
already on the computer. The packages are unpacked directly from PyPI's files; pip is not involved.
**phonemizer** and **eSpeak NG** (GPL) are only fetched when the player chooses Kokoro, directly from PyPI, and only run in the voice process.

## Tests

```powershell
util\test\setup\run_setup_tests.ps1 -Exe release\Facade-Remastered-Setup.exe -Game "C:\Program Files (x86)\Facade"
util\test\setup\run_install_tests.ps1 -Exe release\Facade-Remastered-Setup.exe -Game "C:\Program Files (x86)\Facade"     # installs into a test folder, about 5 minutes
util\test\setup\run_window_tests.ps1 -Exe release\Facade-Remastered-Setup.exe -Game "C:\Program Files (x86)\Facade" -Downloads C:\FacadeDownloads     # through the window, off screen, without keys or mouse
util\test\setup\run_registered_test.ps1 -Exe release\Facade-Remastered-Setup.exe -Game "C:\Program Files (x86)\Facade" -Work C:\FacadeTest2 -Downloads C:\FacadeDownloads     # installs with shortcuts and removes it with the button; not where the mod is installed
util\test\launcher\run_launcher_tests.ps1 -Exe "build\parts\launcher.exe"
python src\llm\tools\scene_test.py     # needs numpy
python src\llm\tools\cloud_test.py     # a slow or busy DeepSeek, played by a server on this PC; no key, no network
```

## Changing a version

Downloads are pinned in `util/pin_downloads.py` and `util/build_voice.ps1`; run the first to write `src/setup/downloads.json`. The version of the installer is in
`src/setup/release.json`, `src/setup/AssemblyInfo.cs`, `src/launcher/AssemblyInfo.cs` and `CHANGELOG.md`. When `patches.json` changes, `python util/patch_classes.py --hashes` prints the new sums
(it needs a folder `util/classes` with the game's classes).
