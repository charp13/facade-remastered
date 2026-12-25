# Façade Remastered

A fan mod for [Façade](https://www.playablstudios.com/facade), the 2005 game about an evening with Grace and Trip.
In this version they can answer **anything** you type, and every evening is written while you play.

- **Remastered**: a new evening every time, with a story, a director and more than a dozen endings
- **Enhanced**: the original story, but they understand you better (needs a model on your own computer)
- **Classic**: the game of 2005, untouched by AI
- You choose who writes: Claude, DeepSeek, or a model on your own computer
- You choose who speaks: acting voices on your graphics card, simpler ones for any computer, ElevenLabs, Windows voices, or subtitles only
- **[Mod menu](#the-mod-menu)** in the game: press **Insert** to change moods, the story, objects and much more
- Full screen in the resolution of your monitor, subtitles, your own prompts and stories, and a written record of every evening

![The first page of the launcher: choose how the evening goes, who writes, who speaks, and press PLAY](docs/img/launcher.png)

**You need your own copy of the game.** It is free. None of its files or code are in this repository or in the installer.

> This is a free fan mod. Please read [Rights](#rights) before you use or share it.

## Install

1. Get **Façade 1.1 for Windows** and install it. If you already have it, go to step 2. The [makers' page](https://www.playablstudios.com/facade) leads to a
   download site; the right file is called `FacadeInstaller1.1b.exe` (about 167 MB). The older version 1.0 does not work. The game's setup unpacks the speech at
   the end, which can take up to 30 minutes and looks as if nothing is happening: let it finish.
2. Download `Facade-Remastered-Setup.exe` from the [latest release](../../releases/latest) and start it. Windows shows a blue warning because the program is
   not signed ([why](#is-this-safe)): choose **More info**, then **Run anyway**.
3. Choose what you want. The installer looks at your computer and recommends what suits it. It contains no voice models or other AI models: it uses files you already
   have, or downloads what you tick, with the size next to it.
4. Open the launcher, choose who writes, and press **PLAY**.

![The first page of the installer: the game was found, and Next](docs/img/installer.png)

You need Windows 10 or 11 (64 bit) and free disk space: about 2.3 GB, 3 GB with the Kokoro voices, 7 GB with the acting voices. No administrator rights.
Other programs are only needed if you let Claude (Claude Code) or your own computer (Ollama) write.
The mod works on a copy of the game in a folder of its own (suggested: `%LOCALAPPDATA%\Programs\Facade Remastered`). The installed game is only read, never changed, and you may remove it afterwards.
Outside that folder there are only the shortcuts, an entry in Windows' list of apps, copies of your stageplays in `Documents\Facade Stageplays` (can be
switched off; in your user folder if Windows protects your documents), and in `%LOCALAPPDATA%\FacadeRemastered` your keys, if
you store any, and one or two small notes of the launcher and the installer.

### Which voices?

| Your computer | Recommended | Download | What you get |
|---|---|---|---|
| GeForce GTX 16, RTX 20 or newer, with 8 GB or more | Acting voices | 4.0 GB | They whisper, laugh, shout and interrupt |
| Everything else: smaller or older NVIDIA cards (GTX 10 and before), AMD or Intel graphics, no graphics card | Kokoro voices | 0.4 GB | Clear, but without feeling |

The acting voices need NVIDIA's driver 580 or newer. You can add or remove voices later by starting the installer again.

### Who writes?

| | What you need | Cost | What leaves your computer |
|---|---|---|---|
| Claude | [Claude Code](https://code.claude.com), signed in with your own account | a paid Claude plan, or an API key billed by use | what you type, the evening so far, the story |
| DeepSeek | a key from [DeepSeek](https://platform.deepseek.com) | about a cent per evening | the same |
| This computer | [Ollama](https://ollama.com), a model and a graphics card with 12 GB or more | free | nothing |

The best model tested, `gemma4:12b`, takes about 8 GB of graphics memory for itself. Next to the acting voices it needs a card with 16 GB; with 12 GB, use the
Kokoro voices with it. **With 8 GB or less**, let Claude or DeepSeek write: smaller models start, but they understand you noticeably worse. Without any writer you can still
play Classic. For an older gaming PC (16 GB of memory, GTX 1070 Ti) that means Claude or DeepSeek with the Kokoro voices.

**No AI model is in the installer, and none is downloaded unless you pick it.** Use what you already have:

- **Ollama**: every model you have installed there appears in the launcher, including your own imports. The ones not tested with this mod are marked.
- **Voices**: if the files of a voice model are already on your computer (Hugging Face cache, another copy of this mod, a folder you choose), the installer uses them.
- **None at all**: Claude or DeepSeek can write, and Windows' own voices or subtitles do without a voice model.

Nobody is replaced behind your back: when a writer or a voice stops working, the game asks you what to do.
When nobody has said or done anything for about 20 minutes, no online service is asked any more until you are back.
Whichever you choose, **Grace and Trip are played by an AI**. Do not type anything private when an online service writes or speaks.
The online services are for adults, and their own terms apply.

## In the game

| What | How |
|---|---|
| Walk | Arrow keys |
| Knock, pick things up | Click the door, click the thing |
| Talk | Type and press Enter. Interrupting is allowed |
| Comfort, hug, kiss | Click Grace or Trip |
| **Mod menu** | **Insert** opens and closes it |
| Subtitles on and off | Home |
| Full screen or window | F11 |

### The mod menu

![The mod menu: a page to change the moods of Grace and Trip](docs/img/mod-menu.png)

Press **Insert** while you play. It works in all three versions, also without any AI, and the launcher can put it on another key.

- **Characters**: moods, faces, gestures and positions of Grace and Trip; in Enhanced and Classic also every line recorded in 2005
- **Story** and **Therapy & Endings**: tension, whose side they think you are on, the parts of the evening, and which ending you get. These steer the original story, so they are for Enhanced and Classic. In a Remastered evening they rest
- **World & Objects**: move things, hand out drinks, open the door, music and sound
- **Player**: a map of the apartment, jump to any spot, and say something without typing it in the game
- **AI**: who writes and who speaks tonight; in a Remastered evening also how the story stands, and stage directions you give Grace and Trip yourself
- **Parameters**: every value of the game that is known, with its meaning
- **Stageplays**: read the evenings that were written down, or save this one and quit the game
- **Settings & Log**: where the menu sits, and what the mod is doing

It is made for experimenting and can upset the evening. That is half the fun, but keep it closed if you want to be surprised.

## Is this safe?

Fair question. The honest answers:

- **Windows will warn you** ("Windows protected your PC"), because the installer is not signed. A certificate costs money every year. Compare the
  SHA-256 of your download with `SHA256SUMS.txt` on the releases page: `Get-FileHash Facade-Remastered-Setup.exe` in PowerShell.
- **A virus scanner may complain about `DINPUT8.dll`.** That is the part that draws the large picture. It lies next to the game and is loaded in place of
  Windows' own file of that name, a method that malware uses as well. Its source is one file: [`src/display/facade_display.c`](src/display/facade_display.c).
  If you do not want it, untick "Large, sharp picture"; everything else works without it.
- **Windows 11 with "Smart App Control"** may block unsigned programs without offering a choice, probably also ones you built yourself. It cannot be switched
  off for a single program, only as a whole (Windows Security, "App & browser control"). Whether you want that is your decision.
- **You can build everything yourself** from this repository, see below.
- The installer only fetches files from the addresses in [`src/setup/downloads.json`](src/setup/downloads.json): python.org, PyPI, Hugging Face, GitHub and
  NVIDIA. Each has a fixed version and a SHA-256, and a file that differs is thrown away.
- Keys for DeepSeek and ElevenLabs are encrypted for your Windows account and are only sent to the service they belong to.
- If you choose ElevenLabs, it gets the lines that Grace and Trip speak. Claude and DeepSeek get what the table above says.
- No telemetry, no accounts, and nothing is looked up by itself. Only when you press "Look for a newer version" does the installer ask GitHub for the number of the latest version.

## Repair, update, remove

- **Repair**: the page "Status" in the launcher, or "Repair" in the installer.
- **Update**: "Look for a newer version" in the installer tells you whether there is one. Download it and start it: settings, keys, prompts, stories and stageplays stay.
- **Remove**: start the installer again and press **Remove the mod**, or use Windows' list of installed apps. It asks before it deletes anything of yours.
  Installed in an unusual place? Press "Repair or remove the mod" on the first page and show the installer the folder.

For scripts: `Start-Process .\Facade-Remastered-Setup.exe -ArgumentList '--silent --parts picture,ai,kokoro' -Wait`. All switches are described in
[`src/setup/Program.cs`](src/setup/Program.cs).

## If something is wrong

- *The installer says the game was changed*: it needs an untouched copy. Install the game again, without other mods.
- *Black screen after the red curtain*: loading takes up to 90 seconds.
- *The game hangs while loading*: "Status", then "Windows permissions".
- *Files disappear after the installation*: look into the quarantine of your virus scanner.
- For a report, add `logs\setup.log` and `logs\launcher.log`. Your Windows name is taken out of both, and they contain no keys. **The other logs contain what was said in the game.**

The stories deal with a failing marriage, and some with miscarriage, death, an overdose, violence against a child, betrayal and money trouble. The characters swear unless you
set "Language" to "As on television" in the settings.

## Known limits

- Windows and the English version 1.1 of the game only.
- The game takes about 36 characters per line. Say longer things in two lines.
- After "Replay" the game can stay on the red curtain. Close it and start again from the launcher.
- With a model on your own computer, answers are slower and simpler.
- Not tested yet: Windows 10, AMD graphics cards, and the acting voices on other cards than an RTX 5070.

## Build it yourself

You need Windows, an installed Façade 1.1, Visual Studio 2022 with the C++ tools, a JDK (17 is what the releases are made with), Python 3.10 or newer, and for
the speech program [uv](https://docs.astral.sh/uv/), a free drive letter `B:` and about 10 GB of disk space.

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1 -Game "C:\Program Files (x86)\Facade"
```

The result is in `release\`. The first run also compiles the speech program, which takes several hours; `-NoVoices` leaves it out. How everything fits together is described in [`docs/how-it-works.md`](docs/how-it-works.md).

## Rights

**The game.** Façade is © 2005-2006 Procedural Arts. The characters Grace and Trip, their story and the name belong to its makers. The game is free for
non-commercial use, and its own licence, shown by its setup, applies to it. This fan mod contains none of the game's files, dialogue, pictures, sounds or code,
and the windows of the installer and the launcher show no art or lettering of the game. All changes are made on your own computer, to a copy of your own game.
If you hold rights in Façade and want something changed or removed, please open an issue.

**This project.** Code and prompts: [Apache License 2.0](LICENSE). The stories in `src/llm/data/story_cards`: [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/).
Both cover only our own contribution, not the characters and the story of the game that prompts and stories refer to.

**The finished mod may not be used to earn money**, whichever voice or writer you choose. That includes videos and streams: the game itself is for non-commercial
use only. The Apache License covers our code and prompts alone.

**The acting voices** were made with [Breeze TTS 2](https://huggingface.co/BreezeBlue/Breeze-TTS-2) by BreezeBlue and are for research and
**non-commercial use only**. This includes everything they say.
No real person was recorded or imitated. See [`src/llm/voice/voices/LICENSE.txt`](src/llm/voice/voices/LICENSE.txt).

Everything by others, with their licences: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
