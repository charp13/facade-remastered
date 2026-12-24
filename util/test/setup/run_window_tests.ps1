param(
  [Parameter(Mandatory = $true)][string]$Exe,        # Facade-Remastered-Setup.exe
  [Parameter(Mandatory = $true)][string]$Game,       # an unmodified game; it is only read
  [string]$Work = 'C:\FacadeTest',                   # about 1.5 GB
  [Parameter(Mandatory = $true)][string]$Downloads,                           # folder with files that were fetched before (with the Kokoro models, or 350 MB are fetched)
  [ValidateSet('all', 'first', 'second', 'third')][string]$Part = 'all',      # side by side, each with its own $Work and limit: "first" installs, "second" goes on with an installation that is there (parts picture,ai), "third" is about the button "Remove the mod"
  [int]$Limit = 240                                  # seconds for everything
)
$ErrorActionPreference = 'Stop'
# Goes through the installer's window the way a player does: find the game, parts, place, install, change parts, repair, remove. The window is outside of the
# screen (--out-of-sight) and is only moved through UI Automation, as a screen reader does it: no key is pressed, no mouse moved, no focus taken.
# Windows does not draw it there, so this test makes no pictures. Pictures of all pages, and what Tab, Enter and Esc do, checked from inside the program:
# Facade-Remastered-Setup.exe --screens DIR (keyboard.txt, layout.txt).
# The first failure ends the test. Whatever happens, the installer it started is closed, at the latest after $Limit seconds.
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type @'
using System; using System.Diagnostics; using System.Threading;
public static class Win {
  public static volatile int Child; static Timer timer;
  public static void Close() { int c = Child; Child = 0; if (c != 0) try { Process p = Process.GetProcessById(c); if (!p.HasExited) p.Kill(); } catch (Exception) { } }
  /// <summary>A thread of its own: it also ends the test when a call to the window never comes back.</summary>
  public static void Limit(int seconds) { timer = new Timer(delegate { Console.WriteLine("FAIL  time is up (" + seconds + " s); the installer was closed"); Close(); Environment.Exit(99); }, null, seconds * 1000, -1); }
}
'@
$A = [Windows.Automation.AutomationElement]; $Tree = [Windows.Automation.TreeScope]; $Kind = [Windows.Automation.ControlType]
New-Item -ItemType Directory -Force -Path $Work | Out-Null; $Work = (Get-Item -LiteralPath $Work).FullName; $around = Join-Path $Work 'new folder'; $to = Join-Path $around 'window'; $keys = Join-Path $Work 'keys'
if ($Part -ne 'second' -and (Test-Path -LiteralPath $around)) { throw "$around exists: remove it first" }
if ($Part -eq 'second' -and -not (Test-Path -LiteralPath "$to\util\setup\installed.json")) { throw 'run it with -Part first before' }
if (Get-Process -Name animEngineStarter -ErrorAction SilentlyContinue) { Write-Host 'The game is running; waiting until it is closed.'; while (Get-Process -Name animEngineStarter -ErrorAction SilentlyContinue) { Start-Sleep -Seconds 5 } }
[Win]::Limit($Limit); $t0 = Get-Date; $n = 0; $p = $null
New-Item -ItemType Directory -Force -Path $keys | Out-Null; Set-Content -LiteralPath "$keys\deepseek.key" 'x'
$local = ''; if ($Downloads) { $local = '--downloads "' + $Downloads + '"' }
$base = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
# small files that stand for the Kokoro models, with their own list of sums; everything else in the list is as it is
function StandIn([string]$dir) {
  [void](New-Item -ItemType Directory -Force -Path $dir); $j = Get-Content -LiteralPath "$base\src\setup\downloads.json" -Raw | ConvertFrom-Json; $n = 3
  $j.kokoro = @(foreach ($d in $j.kokoro) { $b = New-Object byte[] (2000000 * $n); (New-Object Random $n).NextBytes($b); $n--; $f = Join-Path $dir ($d.url -split '/')[-1]; [IO.File]::WriteAllBytes($f, $b); [IO.File]::SetLastWriteTime($f, [DateTime]'2020-02-02'); @{ url = $d.url; size = $b.Length; sha256 = (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLower() } })
  [IO.File]::WriteAllText("$Work\list.json", ($j | ConvertTo-Json -Depth 6))
}
StandIn "$Work\mine"
$options = "--owned `"`" --pick `"$Work\mine`" --mirror http://127.0.0.1:9/ --list `"$Work\list.json`" --out-of-sight --no-shortcuts --keys `"$keys`" --machine none --log `"$Work\window.log`" $local"

function Open([string]$more, [string]$from = $Exe) { Attach (Start-Process -FilePath $from -ArgumentList "--target `"$to`" $options $more" -PassThru) }
function Attach($process) {
  $script:p = $process; [Win]::Child = $p.Id; $script:h = [IntPtr]::Zero; $end = (Get-Date).AddSeconds(30)
  $mine = New-Object Windows.Automation.AndCondition((New-Object Windows.Automation.PropertyCondition($A::ProcessIdProperty, $p.Id)), (New-Object Windows.Automation.PropertyCondition($A::NameProperty, 'Mod Setup (fan mod)')))
  while ($h -eq [IntPtr]::Zero) { if ($p.HasExited -or (Get-Date) -gt $end) { throw 'FAIL  the installer did not open its window' }; $e = $A::RootElement.FindFirst($Tree::Children, $mine); if ($e) { $script:h = [IntPtr]$e.Current.NativeWindowHandle } else { Start-Sleep -Milliseconds 100 } }
}
# Fetched anew every time: an element that was taken in the first moment, before the window could answer, can stay an empty shell.
function Window { $A::FromHandle($h) }
function All($kind) { @((Window).FindAll($Tree::Descendants, (New-Object Windows.Automation.PropertyCondition($A::ControlTypeProperty, $kind)))) }
function Text { (All $Kind::Text | ForEach-Object { $_.Current.Name }) -join ' | ' }
function Names { @(All $Kind::Button | Where-Object { $_.Current.ClassName -eq 'Button' } | ForEach-Object { $_.Current.Name }) }
function Item([string]$name, $kind = $Kind::Button) { All $kind | Where-Object { $_.Current.Name -eq $name } | Select-Object -First 1 }
function Wait([scriptblock]$what, [int]$seconds = 20) { $end = (Get-Date).AddSeconds($seconds); while ((Get-Date) -lt $end) { try { if (& $what) { return $true } } catch { }; if ($p -and $p.HasExited) { return $false }; Start-Sleep -Milliseconds 120 }; $false }
function Page([string]$head, [int]$seconds = 20) { Wait { (All $Kind::Text | Where-Object { $_.Current.Name -like $head }) } $seconds }
function Press([string]$name) { if (-not (Wait { $script:b = Item $name; $script:b -and $script:b.Current.IsEnabled } 10)) { throw "FAIL  there is no button '$name' to press" }; $script:b.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke() }
function Flip([string]$name) { (Item $name $Kind::CheckBox).GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Toggle() }
function On([string]$name) { (Item $name $Kind::CheckBox).GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Current.ToggleState -eq 'On' }
function Shut { (Window).GetCurrentPattern([Windows.Automation.WindowPattern]::Pattern).Close() }
function Gone([int]$s = 15) { $r = $p.WaitForExit($s * 1000); if ($r) { [Win]::Child = 0 }; $r }
function Check([string]$name, $ok, $info = '') {
  if ($ok -eq $true) { $script:n++; Write-Host ("ok    {0}  ({1:n0} s)" -f $name, ((Get-Date) - $t0).TotalSeconds); return }
  $page = ''; try { if (-not $p.HasExited) { $page = Text } } catch { }
  throw "FAIL  $name  $info`n      the page says: $page"
}

$code = 1
function First {
  Write-Host '--- the game is not there'
  Open '--find ""'; Check 'says that the game was not found, and where to get it' ((Page 'The game was not found*') -and (Text) -like '*FacadeInstaller1.1b.exe*')
  Check 'the window is outside of the screen' ((Window).Current.BoundingRectangle.Right -lt -10000 -or (Window).Current.IsOffscreen)
  Check 'text first, then the buttons, for a screen reader' (((Names) -join ',') -eq 'Choose the folder,Repair or remove the mod,Look for a newer version,Open the makers'' page,Look again,Cancel') ((Names) -join ',')
  Press 'Look for a newer version'; Check 'GitHub cannot be reached: says so, with a way on' ((Page 'GitHub did not answer') -and ((Names) -join ',') -eq 'Try again,Open the page,Back') ((Names) -join ','); Press 'Back'; Check 'and back to the first page' (Page 'The game was not found*')
  Press 'Look again'; Check 'looking again ends on the same page' (Page 'The game was not found*'); Press 'Cancel'; Check 'Cancel closes it' (Gone); Check 'nothing was written' (-not (Test-Path -LiteralPath $to))

  Write-Host '--- first installation'
  Open "--find `"$Game`""; Check 'the game is found' (Page '*1.1, complete and unchanged.')
  Press 'Next'; Check 'the parts' (Page 'What do you want?')
  Check 'picture and live evenings are ticked, "No voice model now" as well; Kokoro is only recommended' ((On 'Large, sharp picture') -and (On 'Live evenings') -and (On 'No voice model now') -and -not (On 'Kokoro voices') -and -not (Item 'Acting voices' $Kind::CheckBox).Current.IsEnabled -and (Text) -like '*Kokoro voices*Recommended for this computer*')
  Check 'then only the live evenings are downloaded' ((Text) -like '*Live evenings | download 40 MB*Download: 40 MB.*') (Text)
  Flip 'Kokoro voices'; [void](Wait { On 'Kokoro voices' }); Check 'a voice switches "no voice model" off; its price says "download"' (-not (On 'No voice model now') -and (Text) -match 'Kokoro voices \| download \d+ MB')
  $s = @('Live evenings', 'Kokoro voices' | ForEach-Object { [int][regex]::Match((Text), "$_ \| download (\d+) MB").Groups[1].Value }); $sum = [int][regex]::Match((Text), 'Download: (\d+) MB').Groups[1].Value; Check "every part has its own size: $($s -join ' + ') = $sum MB" ($s[0] -gt 20 -and $s[0] -lt 60 -and [Math]::Abs($s[0] + $s[1] - $sum) -le 1)
  Press "I already have model files$([char]0x2026)"; Check 'the player''s own model files: found, and only what is missing is downloaded' ((Page 'The model is already on this PC and will be used.') -and (Page '2 model files found.*stay where they are.') -and [int][regex]::Match((Text), 'Download: (\d+) MB').Groups[1].Value -in ($sum - 11)..($sum - 9)) "$sum $(Text)"
  $f1 = [regex]::Match((Text), 'Download: ([^|]*?) needed').Value; Flip 'Live evenings'; Check 'without live evenings no voices; the sizes change' ((Wait { -not (On 'Live evenings') -and -not (On 'Kokoro voices') }) -and [regex]::Match((Text), 'Download: ([^|]*?) needed').Value -ne $f1) $f1
  Flip 'Kokoro voices'; Check 'a voice brings the live evenings with it' (Wait { (On 'Live evenings') -and (On 'Kokoro voices') }); Flip 'Kokoro voices'; [void](Wait { -not (On 'Kokoro voices') })
  Press 'Back'; Check 'back' (Page 'Set up*'); Press 'Next'; [void](Page 'What do you want?'); Check 'the choice is still there' ((On 'Live evenings') -and -not (On 'Kokoro voices'))
  Press 'Next'; Check 'the place: names the folder' ((Page 'Where to?') -and (Text) -like "*$to*"); Check 'nothing is written before "Install"' (-not (Test-Path -LiteralPath $to))
  Press 'Install'; Check 'it works' (Page 'Installing'); [void](Wait { (Text) -like '*Copy the game. *' })
  Shut; Check 'closing while it works: asks first' (Page 'Stop now?'); Press 'Go on working'; Check 'and goes on' ((Wait { -not (Item 'Go on working') }) -and -not $p.HasExited -and (Text) -like '*Installing*')
  Press 'Stop'; Check 'Stop works' (Page 'Stopped' 30); Check 'the button names what it removes' ((Names) -contains 'Remove what is installed so far') ((Names) -join ','); Check 'a stopped step is not noted as done' (-not (Get-Content -LiteralPath "$to\util\setup\installed.json" -Raw | ConvertFrom-Json).units.game)
  Press 'Go on'; Check 'going on finishes it' (Page 'Installed*' ($Limit - 20)); Check 'says that the voices of Windows speak' ((Text) -like '*voices of Windows*'); Check 'says who can write, and does not promise shortcuts that were not made' ((Text) -like '*Claude Code*' -and (Text) -notlike '*start menu*'); Press 'Close'; Check 'closed' (Gone)
}

function Second {
  Write-Host '--- it is there: change, repair'
  Open ''; Check 'knows its version, and nothing is unfinished' ((Page 'Version*is installed.') -and (Text) -notlike '*not finished*')
  Press 'Close'; [void](Gone)
  # the launcher asks for a part
  Open '--add breeze'; Check 'a part that this computer cannot run: the usual page, says why' ((Page 'Acting voices cannot be added here. Needs an NVIDIA card*') -and (Names) -contains 'Next' -and -not (On 'Acting voices')); Press 'Back'; [void](Page 'Version*'); Press 'Close'; [void](Gone)
  Open '--add nonsense'; Check 'an unknown part: the usual page, says so' ((Page 'There is no part called *nonsense*') -and (Names) -contains 'Next'); Shut; [void](Gone)
  Open '--add qwen'; Check 'a part that is in this installer is ticked, one that is not is explained' ((Page 'Add or remove parts') -and (((Item 'Qwen voices' $Kind::CheckBox) -and (On 'Qwen voices')) -or (Text) -like '*Qwen voices cannot be added here. They need an NVIDIA card*not in this installer.*')); Shut; [void](Gone)
  $offers = @(([IO.File]::ReadAllText("$to\util\setup\installed.json") | ConvertFrom-Json).offers)
  Open ''; [void](Page 'Version*'); Press 'Look for a newer version'; [void](Page 'GitHub did not answer'); Press 'Back'; Check 'back to the installation' (Page 'Version*is installed.'); Press 'Add or remove parts'; [void](Page 'Add or remove parts')
  Check 'only parts that are in this installer are shown' (($offers -contains 'qwen') -eq [bool](Item 'Qwen voices' $Kind::CheckBox) -and (Item 'Kokoro voices' $Kind::CheckBox)) ($offers -join ','); Press 'Next'; Check 'no change: says so, and there is nothing to press' ((Page 'You changed nothing*') -and -not (Item 'Do it').Current.IsEnabled); Press 'Back'; [void](Wait { Item 'Kokoro voices' $Kind::CheckBox })
  Press "I already have model files$([char]0x2026)"; Check 'the player''s own model files are found again, and as no voice was chosen, theirs is ticked' ((Page '2 model files found.*Kokoro voices are ticked now.') -and (On 'Kokoro voices') -and -not (On 'No voice model now'))
  Press 'Next'; Check 'names what will be added' (Page 'Added: Kokoro voices.*'); Press 'Do it'; Check 'and does it' ((Page 'Done' 120) -and (Test-Path -LiteralPath "$to\util\mod\llm\voice\models\kokoro-v1.0.onnx")); Press 'Close'; Check 'closed again' (Gone)
  # the voice that the settings name is taken away again
  $set = "$to\util\mod\facademod.properties"; $speak = "ai.mode=remaster`r`nai.speaker.grace=kokoro\:marlowe`r`nai.speaker.trip=kokoro\:teddy`r`n"; [IO.File]::WriteAllText($set, $speak)
  Open ''; [void](Page 'Version*'); Press 'Add or remove parts'; [void](Page 'Add or remove parts'); Flip 'Kokoro voices'; [void](Wait { -not (On 'Kokoro voices') }); Press 'Next'
  Check 'taking away the voice that speaks: says so, and offers it' ((Page 'Your settings let the Kokoro voices speak, but*') -and (Text) -like '*Removed: Kokoro voices.*' -and @((Names) -like 'Add the Kokoro voices*').Count -eq 1) (Text)
  Press 'Do it'; Check 'at the end as well; the settings are as they were' ((Page 'Your settings still name the Kokoro voices, which are not installed*' 120) -and [IO.File]::ReadAllText($set) -eq $speak) (Text); Press 'Close'; [void](Gone)
  $j = "$to\util\setup\installed.json"; $o = [IO.File]::ReadAllText($j); $was = ($o | ConvertFrom-Json).units.mod; [IO.File]::WriteAllText($j, $o.Replace("`"$was`"", '"another edition"'))
  Open ''; Check 'another edition of the same version: an update, not a fault' ((Page 'This program brings other files*') -and (Names) -contains 'Update' -and (Text) -notlike '*not finished*'); Press 'Update'; Check 'and puts it in' ((Page 'Done' 120) -and ([IO.File]::ReadAllText($j) | ConvertFrom-Json).units.mod -eq $was); Press 'Close'; [void](Gone)
  Set-Content -LiteralPath "$to\util\mod\llm\prompts\always.md" 'broken'
  Open ''; [void](Page 'Version*'); Press 'Repair'; Check 'repair: says that one file was mended' ((Page 'Every file was compared. One file was damaged*' 100) -and (Get-Item -LiteralPath "$to\util\mod\llm\prompts\always.md").Length -gt 10); Press 'Close'; Check 'closed after the repair' (Gone)

  Write-Host '--- remove, with the installed copy, as Windows and the launcher open it'
  New-Item -ItemType Directory -Force -Path "$to\stageplays" | Out-Null; Set-Content -LiteralPath "$to\stageplays\mine.txt" 'x'
  Open '' "$to\util\setup\setup.exe"; [void](Page 'Version*'); Press 'Remove the mod'; Check 'the window of the installation closes' (Gone); $script:next = $null; $script:p = $null
  [void](Wait { $c = Get-CimInstance Win32_Process -Filter "Name='setup.exe'" | Where-Object { $_.ExecutablePath -like '*\facade-remove-*\setup.exe' -and $_.CommandLine -like "*$to*" } | Select-Object -First 1; if ($c) { $script:next = Get-Process -Id $c.ProcessId; $script:copy = Split-Path $c.ExecutablePath }; $script:next }); if (-not $next) { throw 'FAIL  no copy in the temporary folder took over' }
  Attach $next; Check 'a copy in the temporary folder takes over and asks; names what is the player''s' ((Page 'Remove the mod[?]') -and @(All $Kind::CheckBox | Where-Object { $_.Current.Name -like 'Also remove what is yours*stageplays*' }).Count -eq 1)
  Press 'Remove'; Check 'removed: says what stays' ((Page 'Removed' 120) -and (Text) -like '*mine.txt*' -and (Test-Path -LiteralPath "$to\stageplays\mine.txt") -and -not (Test-Path -LiteralPath "$to\util\setup")); Check 'the keys are untouched' (Test-Path -LiteralPath "$keys\deepseek.key"); Press 'Close'; Check 'closed at the end' (Gone); $script:p = $null
  Check 'the copy that did it goes as well' (Wait { -not (Test-Path -LiteralPath $copy) } 150)

  Write-Host '--- and back again'
  Open "--find `"$Game`""; [void](Page 'Set up*'); Press 'Next'; [void](Page 'What do you want?'); Press 'Next'; Check 'the old place: says that the things from before are used, and can be installed to' ((Page 'Your stageplays*from before are still here and will be used.') -and (Item 'Install').Current.IsEnabled)
  Check 'and that they name a voice which is not chosen' (Page 'Your settings let the Kokoro voices speak, but*') (Text); Press (@((Names) -like 'Add the Kokoro voices*')[0]); Check 'added with one click, and nothing more to say' ((Wait { (Text) -notlike '*Your settings let*' }) -and (Item 'Install').Current.IsEnabled) (Text)
  Press 'Back'; [void](Page 'What do you want?'); Check 'its switch is on now' (On 'Kokoro voices'); Shut; Check 'closed without installing' (Gone)

  Write-Host '--- two windows'
  Open '--find ""'; [void](Page 'The game was not found*'); $second = Start-Process -FilePath $Exe -ArgumentList "--target `"$to`" $options" -PassThru; $ended = $second.WaitForExit(20000); if (-not $ended) { $second.Kill() }; Check 'a second window does not open; the first one stays' ($ended -and -not $p.HasExited)
  Shut; Check 'closing when nothing works: does not ask' (Gone)
}

function Third {
  Write-Host '--- the button "Remove the mod" of the downloaded installer, for an installation that Windows does not list'
  $keep = "$to\stageplays"; New-Item -ItemType Directory -Force -Path $keep | Out-Null; Set-Content -LiteralPath "$keep\mine.txt" 'x'
  $q = Start-Process -FilePath $Exe -ArgumentList "--silent --target `"$to`" --game `"$Game`" --parts picture --no-shortcuts --keys `"$keys`" --owned `"`" $local" -PassThru -WindowStyle Hidden; [void]$q.Handle; $q.WaitForExit(); Check 'installed again, with the things from before' ($q.ExitCode -eq 0 -and (Test-Path -LiteralPath "$to\Facade Remastered.exe") -and (Test-Path -LiteralPath "$to\stageplays\mine.txt")) $q.ExitCode
  $o = $options.Replace("--pick `"$Work\mine`"", "--pick `"$Work\mine`" --find `"$Game`""); $none = Join-Path $Work 'nothing here'
  Attach (Start-Process -FilePath $Exe -ArgumentList "--target `"$none`" $o" -PassThru); [void](Page 'Set up*'); Press 'Repair or remove the mod'; Check 'a folder without the mod: says so, and stays on the page' ((Page 'There is no installation of this mod in*') -and (Names) -contains 'Next'); Shut; [void](Gone)
  $o = $options.Replace("--pick `"$Work\mine`"", "--pick `"$to\util\mod`" --find `"$Game`"")
  Attach (Start-Process -FilePath $Exe -ArgumentList "--target `"$none`" $o" -PassThru); [void](Page 'Set up*'); Press 'Repair or remove the mod'; Check 'a folder inside the installation is enough' ((Page 'Version*is installed.') -and (Text) -like "*$to |*") (Text)
  Check '"Remove the mod" is one of the buttons at the bottom' (((Names) -join ',') -like '*,Remove the mod,Close') ((Names) -join ',')
  Press 'Remove the mod'; Check 'it asks first' ((Page 'Remove the mod[?]') -and (Test-Path -LiteralPath "$to\util\setup\installed.json")); Press 'Keep it'; Check '"Keep it" goes back, nothing is gone' ((Page 'Version*is installed.') -and (Test-Path -LiteralPath "$to\Facade Remastered.exe"))
  Shut; [void](Gone); foreach ($f in 'installed.json', 'installed.copy.json') { $j = [IO.File]::ReadAllText("$to\util\setup\$f") | ConvertFrom-Json; $j.units = @{ removing = '1' }; [IO.File]::WriteAllText("$to\util\setup\$f", ($j | ConvertTo-Json -Depth 6 -Compress)) }
  Open ''; Check 'a removal that was stopped: says so, and goes on removing instead of installing everything again' ((Page 'The mod is only partly here') -and ((Names) -join ',') -eq 'Install it again,Go on removing,Close') ((Names) -join ',')
  Copy-Item -LiteralPath "$env:SystemRoot\System32\ping.exe" "$to\logs\python.exe"; $helper = Start-Process -FilePath "$to\logs\python.exe" -ArgumentList '-n 100 127.0.0.1' -PassThru -WindowStyle Hidden        # stands for a helper of the game that still runs
  Press 'Go on removing'; [void](Page 'Remove the mod[?]'); foreach ($c in @(All $Kind::CheckBox)) { $c.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern).Toggle() }
  Press 'Remove'; $r = Page 'Something is still running'; $there = Test-Path -LiteralPath "$to\Facade Remastered.exe"; Stop-Process -Id $helper.Id -Force; $helper.WaitForExit(); Check 'something still runs: says so, and nothing is gone yet' ($r -and $there)
  Press 'Try again'; Check 'removed, with stageplays, settings and keys, as ticked' ((Page 'Removed' 120) -and -not (Test-Path -LiteralPath $to) -and -not (Test-Path -LiteralPath "$keys\deepseek.key")) (Text); Press 'Close'; Check 'closed after removing' (Gone)
}

try { if ($Part -in 'all', 'first') { First }; if ($Part -in 'all', 'second') { Second }; if ($Part -in 'all', 'third') { Third }; $code = 0 } catch { Write-Host $_.Exception.Message } finally { [Win]::Close() }
Write-Host $(if ($code) { "stopped after $n checks; log: $Work\window.log" } else { "All $n window tests passed" })
exit $code
