# Changes

## 1.0.4

A bug fixing release for writers that are slow, busy or broken. (There was no public 1.0.3.)

- DeepSeek: an evening no longer ends with "timeout" before it has begun when DeepSeek is busy. The game waits up to a minute and a half for the first
  lines, and says so. Before, it gave up after ten seconds.
- When Claude or DeepSeek does not answer during an evening, a line on the picture says so after 8 seconds, and after about 30 seconds you are asked who should write on.
- When Remastered cannot start, the reason is a plain sentence ("DeepSeek is overloaded right now"), not a technical word.
- When you interrupt Grace and Trip, the next answer no longer waits for the one you interrupted.
- When you choose another writer during an evening and that one cannot start, it no longer keeps the memory of the graphics card.
- When the drama manager does not answer any more, tonight's story card really takes over, so the evening still comes to its end.

## 1.0.2

A bug fixing release.

- Drinks: Trip really makes another drink when you ask for one or when he says he will. He no longer just stands behind the bar.
- Recordings of 2005 can no longer be heard in a Remastered evening, also not the name of the guest.
- The last lines of an evening no longer wait for you to stop typing.
- Story engine: a throw-out only follows what really was too much, and "get out" is meant; secrets are only ticked off when they were said; ideas are not repeated; hugs and kisses are
  understood; people go to the room they say they are going to; lines go to the person they are meant for.
- Enhanced and Classic: a recorded line that was started while the same person was speaking could freeze the evening. It waits now.
- Mod menu: skipping and ending scenes works, drinks can be ordered, wrong values are corrected, and what cannot work in a Remastered evening says so. It no longer
  covers other programs after Alt+Tab.
- Enhanced: more time for models on your own computer, subtitles for new lines, and a word when the AI cannot follow.
- Enhanced and Classic have a volume of their own, so a quiet Remastered evening no longer makes them quiet, too.

## 1.0.1

- "Look for a newer version" in the installer: asks GitHub whether there is one.
- The README explains the mod menu (Insert key) and the other keys.
- Installer and launcher no longer show the Qwen voices, which are not part of this version.

## 1.0.0

First public version.

- Installer for a copy of Façade 1.1 that is already on the computer. It works on a copy; the installed game is only read.
- Three ways to play: Remastered, Enhanced and Classic.
- Claude, DeepSeek or a model on your own computer (Ollama) can write.
- Acting voices, Kokoro voices, ElevenLabs, the voices of Windows, or subtitles only.
- A launcher with status and repairs, settings, your own prompts and stories, and a record of every evening.
- Large, sharp picture in full screen, subtitles, and a menu in the game (Insert key).
- Repair, change, update and remove with the same installer.
