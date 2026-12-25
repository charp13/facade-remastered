param([string]$Work = (Join-Path ([IO.Path]::GetTempPath()) 'facade-launcher-test'), [switch]$KeepRoot, [string]$Part = '', [string]$Exe = '', [int]$Jobs = 2, [switch]$Hidden)   # -Exe: test another build of the launcher; -Jobs: parts at the same time; -Hidden: only used by this script itself
$ErrorActionPreference = 'Stop'
if (-not $Hidden) {
  # Everything happens on a desktop of Windows that is never shown (Backstage in src\launcher\Native.cs): no window of a test, or of a program that a test starts, can
  # appear on the screen of somebody who is working or playing. If that desktop cannot be made, nothing runs.
  Add-Type -Path (Join-Path (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))) 'src\launcher\Native.cs')
  $line = "`"$PSHOME\powershell.exe`" -STA -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Hidden -Work `"$Work`" -Jobs $Jobs"
  if ($KeepRoot) { $line += ' -KeepRoot' }; if ($Part) { $line += " -Part $Part" }; if ($Exe) { $line += " -Exe `"$((Resolve-Path -LiteralPath $Exe).ProviderPath)`"" }
  exit [FacadeLauncher.Backstage]::Run($line, (Get-Location).ProviderPath)
}
# no window of Windows about a crash; every process started from here inherits this. It does not keep .NET's own box away ("This application could not be
# started"): never start a damaged or half-written .NET program here. For a damaged program take plain text called .exe, which Windows itself refuses
Add-Type -Namespace Quiet -Name Errors -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetErrorMode(uint mode);'; [void][Quiet.Errors]::SetErrorMode(3)
$parts = 'settings', 'voice', 'launch', 'dead', 'menu', 'replay', 'ollama', 'memory', 'asleep', 'ui', 'claude', 'writers', 'takeover', 'list', 'choices', 'eleven', 'repairs', 'scripts', 'editor', 'subtitles', 'keys', 'voices', 'plays', 'private', 'single', 'models'
if (-not $Part) {
  # the parts do not depend on each other: each has its own folder and port, and some run side by side
  $run = foreach ($p in $parts) {
    while (@($going | Where-Object { -not $_.HasExited }).Count -ge $Jobs) { Start-Sleep -Milliseconds 200 }
    $log = "$Work-$p.log"       # beside the work folders: two runs with different ones do not meet
    $a = @('-STA', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-Hidden', '-Part', $p, '-Work', "`"$Work-$p`""); if ($KeepRoot) { $a += '-KeepRoot' }; if ($Exe) { $a += '-Exe', "`"$Exe`"" }
    $q = Start-Process powershell.exe -ArgumentList $a -WindowStyle Hidden -PassThru -RedirectStandardOutput $log -RedirectStandardError "$log.err"
    [void]$q.Handle; $going = @($going) + $q; [pscustomobject]@{ Name = $p; P = $q; Log = $log }
  }
  $bad = 0
  foreach ($x in @($run)) {
    $x.P.WaitForExit()
    Get-Content -LiteralPath $x.Log -Encoding UTF8; Get-Content -LiteralPath "$($x.Log).err" | Where-Object { $_ -and $_ -notmatch '^(#< CLIXML|<Objs)' }
    Write-Host "      $($x.Name): $([int]($x.P.ExitTime - $x.P.StartTime).TotalSeconds) s"
    if ($x.P.ExitCode -ne 0) { $bad++; Write-Host "FAIL  part $($x.Name) (exit $($x.P.ExitCode))" }
    Remove-Item -LiteralPath $x.Log, "$($x.Log).err" -ErrorAction SilentlyContinue
    if (-not $KeepRoot) { Remove-Item -LiteralPath "$Work-$($x.Name)" -Recurse -Force -ErrorAction SilentlyContinue }      # the launcher in it was in use until now
  }
  Write-Host $(if ($bad) { "$bad part(s) failed" } else { 'All launcher tests passed' })
  exit $bad
}
# Tests the launcher's logic against a throw-away project folder with a fake game and a fake Ollama on another port.
# Never touches the real game, the real settings file or the real Ollama.
$root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
if (-not $Exe) { $Exe = Join-Path $root 'Facade Remastered.exe' }
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$port = 18434 + 2 * [array]::IndexOf($parts, $Part)
$script:fail = 0
function Check([string]$name, [bool]$ok, $info = '') { $script:done++; if ($ok) { Write-Host "ok    $name" } else { $script:fail++; Write-Host "FAIL  $name  $info" } }

if (Test-Path -LiteralPath $Work) { Remove-Item -LiteralPath $Work -Recurse -Force }
$fake = Join-Path $Work 'proj'; $game = Join-Path $fake 'util\sources\facade'; $jre = Join-Path $fake 'util\j2re1.4.2_06'; $llm = Join-Path $fake 'util\mod\llm'; $oll = Join-Path $Work 'ollama'
foreach ($d in $game, "$jre\bin", "$jre\lib", "$fake\util\mod\facade", "$llm\venv\Scripts", "$llm\facadellm", "$llm\data", "$fake\stageplays", $oll) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
foreach ($n in 'animation', 'cursors', 'nlu', 'Sounds', 'textures') { New-Item -ItemType Directory -Path "$game\$n" | Out-Null; Set-Content "$game\$n\x.txt" 'x' }
foreach ($n in 'animation', 'Sounds') { Set-Content "$game\$n\.mod-owned" 'x' }
& $csc /nologo /target:winexe "/out:$game\animEngineStarter.exe" (Join-Path $PSScriptRoot 'FakeGame.cs') | Out-Host
& $csc /nologo "/out:$oll\ollama.exe" (Join-Path $PSScriptRoot 'FakeOllama.cs') | Out-Host
Copy-Item "$game\animEngineStarter.exe" "$jre\bin\java.exe"; Copy-Item "$game\animEngineStarter.exe" "$jre\bin\javaw.exe"
$tools = Join-Path $Work 'tools'; New-Item -ItemType Directory -Force -Path $tools | Out-Null
if ($Part -in 'claude', 'writers', 'takeover', 'eleven', 'ui', 'keys', 'voices') { & $csc /nologo "/out:$tools\claude.exe" (Join-Path $PSScriptRoot 'FakeTools.cs') | Out-Host; New-Item -ItemType Directory "$tools\el" | Out-Null; Copy-Item "$tools\claude.exe" "$tools\el\eleven.exe" }
foreach ($f in "$game\animEngineDLL.dll", "$jre\lib\rt.jar", "$fake\util\mod\facade\Main.class", "$fake\util\mod\facade\ModBackend.class", "$llm\facade_llm.py", "$llm\facadellm\cloud.py", "$llm\venv\Scripts\python.exe", "$llm\venv\Scripts\pythonw.exe") { Set-Content $f 'x' }
Set-Content "$llm\facadellm\config.py" 'D = {"ollama": {"url": "x", "model": "fake:7b", "num_ctx": 6144}}'
Set-Content "$fake\util\mod\launcher.properties" "ollama.dir=$($oll -replace '\\','\\')"
$props = "$fake\util\mod\facademod.properties"
# the real file is only ever read here
$real = Join-Path $root 'util\mod\facademod.properties'
$realHash = if (Test-Path -LiteralPath $real) { Copy-Item -LiteralPath $real -Destination $props; (Get-FileHash $real).Hash } else { Set-Content -LiteralPath $props "#Facade mod settings`nai.mode=remaster`nai.enabled=true`nai.ollama.url=http\://localhost\:11434" }

# a copy of its own for every process: .NET refuses files with a Low label, and the parts must not share one file
$mine = Join-Path $Work "launcher-$Part-$PID.exe"; [IO.File]::WriteAllBytes($mine, [IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $Exe).ProviderPath)); [void][Reflection.Assembly]::LoadFrom($mine)
$NS = 'FacadeLauncher'
if (-not ([type]"$NS.Paths").Assembly.GetType("$NS.Backstage").GetProperty('Here').GetValue($null, $null)) { Write-Host 'FAIL  not on the invisible desktop: nothing is run'; exit 1 }
([type]"$NS.Unseen")::On = $true; ([type]"$NS.Backstage")::Watch()      # second safeguard, and somebody who looks
([type]"$NS.GameProcs")::IgnoreOthers = $true   # a real game may be running
$P = New-Object "$NS.Paths" $fake
# never the user's own sign-ins, keys or models
$env:DEEPSEEK_API_KEY = $null; $env:ELEVENLABS_API_KEY = $null
([type]"$NS.Cloud")::KeyFile = "$Work\keys\deepseek.key"; ([type]"$NS.Eleven")::KeyFile = "$Work\keys\elevenlabs.key"; ([type]"$NS.Eleven")::Address = "http://127.0.0.1:$($port + 1)"
([type]"$NS.ModelNeeds")::CacheFile = "$Work\needs.json"
([type]"$NS.Stageplays")::Documents = "$Work\Documents"; ([type]"$NS.Stageplays")::LocalData = "$Work\local"; ([type]"$NS.Stageplays")::Home = "$Work\home"; ([type]"$NS.Stageplays")::Homes = [string[]]@()      # nor the user's folders
([type]"$NS.OllamaStarter")::Only = $Work      # the user's own Ollama may be running
([type]"$NS.ClaudeCode")::Override = ''; ([type]"$NS.OllamaDisk")::Dir = "$Work\models"
$none = [Threading.CancellationToken]::None
function Settings([string]$mode) {
  $s = New-Object "$NS.LauncherSettings"; $s.Mode = $mode; $s.Model = 'fake:7b'; $s.Url = "http://localhost:$port"; $s
}
function Launch($mode, [int]$cancelMs = 0, [scriptblock]$tune = $null) {
  $f = New-Object "$NS.LaunchFlow" $P, (Settings $mode)
  $f.Game.JavaWaitMs = 4000; $f.Game.JavaGraceMs = 1500; $f.Game.SettledMs = 1500; $f.Game.PollMs = 200; $f.Game.LingerMs = 3000
  $f.Starter.ServeWaitMs = 6000; $f.Starter.AppWaitMs = 3000
  $script:played = $false; $f.Playing = [Action] { $script:played = $true }
  if ($tune) { & $tune $f }
  $cts = New-Object Threading.CancellationTokenSource; if ($cancelMs) { $cts.CancelAfter($cancelMs) }
  $r = $f.Run($cts.Token); $script:flow = $f; $r
}
function EndHelper($h) { if ($h.HasExited) { Write-Host "      the overlay helper had ended by itself, code $($h.ExitCode)"; $script:ended = $h.ExitCode } else { try { $h.Kill(); [void]$h.WaitForExit(5000) } catch [InvalidOperationException] { } } }
function Mode($file, $m) { Set-Content (Join-Path $file 'fake-mode.txt') $m -Encoding ASCII }
function KillOllama { Get-Process ollama -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq "$oll\ollama.exe" } | Stop-Process -Force; Start-Sleep -Milliseconds 300 }
function Procs { @(Get-Process animEngineStarter, java -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$fake\*" }) }

try {
  if ($Part -eq 'settings') {
  Write-Host '--- settings file'
  $before = [IO.File]::ReadAllText($props)
  $pf = ([type]"$NS.PropsFile")::Load($props)
  Check 'unchanged file is written back byte for byte' ($pf.ToString() -eq $before)
  Check 'reads the escaped url' ($pf.Get('ai.ollama.url', '') -eq 'http://localhost:11434') $pf.Get('ai.ollama.url', '')
  $tricky = ' lead = : # ! back\slash tab' + "`t" + ' caf' + [char]0xe9 + ' ' + [char]0x201c + 'q' + [char]0x201d
  $d = New-Object 'System.Collections.Generic.Dictionary[string,string]'; $d['x.tricky key'] = $tricky; $d['ai.ollama.url'] = 'http://localhost:11434'; $d['ai.mode'] = 'remaster'
  ([type]"$NS.PropsFile")::Update($props, $d)
  $after = [IO.File]::ReadAllText($props)
  $lost = @($before -split "\r?\n" | Where-Object { $_ -and $_ -notmatch '^ai\.mode' -and -not ($after -split "\r?\n" -ccontains $_) })
  Check 'every other line keeps its exact text' ($lost.Count -eq 0) ($lost -join '|')
  Check 'round trip in the launcher' (([type]"$NS.PropsFile")::Load($props).Get('x.tricky key', '') -ceq $tricky)
  $cont = ([type]"$NS.PropsFile")::FromText("a=one\`r`n    two`r`n! note`r`nb : x\u00e9y`r`na=last`r`n")
  $mix = "a=1`r`nb=2`n#c`rd=4"; $q = ([type]"$NS.PropsFile")::FromText($mix); $same = $q.ToString() -ceq $mix; [void]$q.Set('b', '3'); [void]$q.Set('e', '5')
  Check 'mixed line endings stay as they are' ($same -and $q.ToString() -ceq "a=1`r`nb=3`n#c`rd=4`r`ne=5`r`n")
  Check 'continuation, unicode, duplicate keys' ($cont.Get('b', '') -eq ('x' + [char]0xe9 + 'y') -and $cont.Get('a', '') -eq 'last')
  $javaExe = Join-Path $root 'util\j2re1.4.2_06\bin\java.exe'; 
  $all = @(Get-ChildItem -Path "$env:ProgramFiles\Java\*", "$env:ProgramFiles\Eclipse Adoptium\*", "$env:ProgramFiles\Microsoft\jdk*" -Directory -ErrorAction SilentlyContinue |      # as in util\build_mod.ps1: 17 first, else the newest
    Sort-Object { $v = [int]([regex]::Match($_.Name, '\d+').Value); if ($v -eq 17) { 999 } else { $v } } -Descending | ForEach-Object { $_.FullName }) + @($env:JAVA_HOME)
  $jdk = $all | Where-Object { $_ -and (Test-Path -LiteralPath (Join-Path $_ 'bin\javac.exe')) } | Select-Object -First 1
  if ($jdk -and (Test-Path -LiteralPath $javaExe)) { $jdk = Join-Path $jdk 'bin'
    Set-Content "$Work\R.java" 'import java.util.*;import java.io.*;public class R{public static void main(String[] a)throws Exception{Properties p=new Properties();p.load(new FileInputStream(a[0]));String v=p.getProperty("x.tricky key");StringBuffer b=new StringBuffer();for(int i=0;i<v.length();i++)b.append((int)v.charAt(i)).append(" ");System.out.println(p.size()+"|"+p.getProperty("ai.ollama.url")+"|"+b.toString().trim());p.store(new FileOutputStream(a[1]),"Facade mod settings");}}' -Encoding ASCII
    & "$jdk\javac.exe" --release 8 -Xlint:-options -d $Work "$Work\R.java"
    # version 52 -> 48 so that the game's own Java 1.4 can run it, as util\build_mod.ps1 does
    $c = [IO.File]::ReadAllBytes("$Work\R.class"); $c[7] = 48; [IO.File]::WriteAllBytes("$Work\R.class", $c)
    $j = & $javaExe -Xverify:none -cp $Work R $props "$Work\stored.properties"
    $codes = ($tricky.ToCharArray() | ForEach-Object { [int]$_ }) -join ' '
    Check 'the game''s Java 1.4 reads the same values' ($j -eq "$(@($pf.Keys).Count + $(if ($pf.Get('ai.mode', $null)) { 1 } else { 2 }))|http://localhost:11434|$codes") $j
    Check 'the launcher reads what Java 1.4 stores' (([type]"$NS.PropsFile")::Load("$Work\stored.properties").Get('x.tricky key', '') -ceq $tricky)
  } else { Write-Host '      (no JDK, or no Java of the game in this folder: not compared with Java)' }
  $s = ([type]"$NS.LauncherSettings")::From(([type]"$NS.PropsFile")::Load($props), 'm'); $s.Mode = 'Enhanced'; $s.Length = 'long'; $s.Subtitles = $false; $s.Volume = 40; $s.Story = 'card-x'
  ([type]"$NS.PropsFile")::Update($props, $s.ToKeys())
  $t = ([type]"$NS.LauncherSettings")::From(([type]"$NS.PropsFile")::Load($props), 'm')
  Check 'settings survive a save and a load' ($t.Mode -eq 'Enhanced' -and $t.Length -eq 'long' -and -not $t.Subtitles -and $t.Volume -eq 40 -and $t.Story -eq 'card-x')
  $q = ([type]"$NS.PropsFile")::Load($props)
  Check 'enhanced writes assist, generated, on' ($q.Get('ai.understanding', '') -eq 'assist' -and $q.Get('ai.answers', '') -eq 'generated' -and $q.Get('ai.director', '') -eq 'on' -and $q.Get('ai.enabled', '') -eq 'true')

  $SP = [type]"$NS.Speaker"
  $s.Speak('grace', $SP::Parse('qwen3:june'), $null); foreach ($w in 'grace', 'trip') { $s.Speak($w, $SP::Parse('windows:Microsoft Zira Desktop'), $null) }; ([type]"$NS.PropsFile")::Update($props, $s.ToKeys()); $q = ([type]"$NS.PropsFile")::Load($props)
  Check 'Windows voices: the older key is cleared for the game, the last voice of this PC remembered' ($q.Get('ai.voice.grace', 'x') -eq '' -and $q.Get('ai.voice.engine', '') -eq 'sapi' -and ([type]"$NS.LauncherSettings")::From($q, 'm').VoiceGrace -eq 'june') "$($q.Get('ai.voice.grace', 'x')) $($q.Get('ai.voice.engine', ''))"

  $L = [type]"$NS.LauncherSettings"; $PF = [type]"$NS.PropsFile"
  Check 'no ai.brain yet: Claude writes, and so after a reset' ($L::From($PF::FromText('a=b'), 'm').Brain -eq 'claude' -and (New-Object "$NS.LauncherSettings").Brain -eq 'claude')
  foreach ($b in 'claude', 'deepseek', 'auto', 'direct') {
    $d = $L::From($PF::FromText("ai.brain=$b`nai.claude.model=claude-haiku-5-5`nai.brain.model=deepseek-v4-pro`nai.voices=elevenlabs`nai.eleven.grace=abc`nai.eleven.graceName=Laura"), 'm').ToKeys()
    Check "ai.brain=$b is written back" ($d['ai.brain'] -eq $b -and $d['ai.claude.model'] -eq 'claude-haiku-5-5' -and $d['ai.brain.model'] -eq 'deepseek-v4-pro' -and $d['ai.voices'] -eq 'elevenlabs' -and $d['ai.eleven.grace'] -eq 'abc' -and $d['ai.eleven.graceName'] -eq 'Laura') ($d | Out-String)
  }
  function Old($t) { $L::From($PF::FromText($t), 'm') }
  $d = (Old 'a=b').ToKeys(); Check 'defaults: Opus, one model for both, Marlowe and Teddy, ask' ($d['ai.brain'] -eq 'claude' -and $d['ai.claude.model'] -eq 'claude-opus-5-6' -and $d['ai.drama'] -eq 'same' -and $d['ai.speaker.grace'] -eq 'breeze:marlowe' -and $d['ai.speaker.trip'] -eq 'breeze:teddy' -and $d['ai.standin'] -eq 'ask' -and $d['ai.voices'] -eq 'local') ($d | Out-String)
  $x = Old "ai.voices=elevenlabs`nai.eleven.grace=GGGGGGGGGGGGGGGGGGGG`nai.voice.engine=auto`nai.voice.trip=brooks"
  Check 'older settings: ElevenLabs for both' ($x.SpeakerGrace -eq 'elevenlabs:GGGGGGGGGGGGGGGGGGGG' -and $x.SpeakerTrip -eq "elevenlabs:$($L::EddieId)" -and $x.VoiceTrip -eq 'brooks') "$($x.SpeakerGrace) $($x.SpeakerTrip)"
  $x = Old "ai.voices=local`nai.voice.engine=auto`nai.voice.grace=june`nai.voice.trip="; Check 'older settings: automatic = the acting voices' ($x.SpeakerGrace -eq 'breeze:june' -and $x.SpeakerTrip -eq 'breeze:teddy') "$($x.SpeakerGrace) $($x.SpeakerTrip)"
  $x = Old "ai.voice.engine=sapi`nai.tts.grace=Microsoft Zira Desktop`nlauncher.voice.grace=sloane"; Check 'older settings: Windows voices' ($x.SpeakerGrace -eq 'windows:Microsoft Zira Desktop' -and $x.VoiceGrace -eq 'sloane') $x.SpeakerGrace
  $x = Old "ai.speaker.grace=kokoro:june`nai.speaker.trip=none:`nai.voices=elevenlabs`nai.drama=local:gemma4:12b`nai.standin=auto"; $d = $x.ToKeys()
  Check 'the new keys win and come back unchanged' ($d['ai.speaker.grace'] -eq 'kokoro:june' -and $d['ai.speaker.trip'] -eq 'none:' -and $d['ai.drama'] -eq 'local:gemma4:12b' -and $d['ai.standin'] -eq 'auto' -and $d['ai.voices'] -eq 'local') ($d | Out-String)
  $x = Old "ai.speaker.grace=nonsense:x`nai.drama=robot:9`nai.standin=maybe"; Check 'nonsense becomes the default' ($x.SpeakerGrace -eq 'breeze:marlowe' -and $x.Drama -eq 'same' -and $x.StandIn -eq 'ask') "$($x.SpeakerGrace) $($x.Drama)"
  $a = Old "ai.mode=enhanced`naudio.game=40"; $b = Old "ai.mode=remaster`naudio.game=40"; $c = Old "ai.mode=classic`naudio.game=40`naudio.game.2005=70"
  Check 'the volume of 1.0.1 keeps its meaning: in Enhanced and Classic for the whole game, in Remastered only there' ($a.GameVolume2005 -eq 40 -and $b.GameVolume -eq 40 -and $b.GameVolume2005 -eq 100 -and $c.GameVolume2005 -eq 70 -and $a.ToKeys()['audio.game.2005'] -eq '40') "$($a.GameVolume2005) $($b.GameVolume2005) $($c.GameVolume2005)"
  $x = Old 'a=b'; $x.Speak('grace', $SP::Parse('elevenlabs:AAAAAAAAAAAAAAAAAAAA'), 'Anna'); $x.Speak('grace', $SP::Parse('breeze:june'), $null); $d = $x.ToKeys()
  Check 'the last ElevenLabs voice is remembered while this PC speaks' ($d['ai.eleven.grace'] -eq 'AAAAAAAAAAAAAAAAAAAA' -and $d['ai.eleven.graceName'] -eq 'Anna' -and $d['ai.voice.grace'] -eq 'june' -and $d['ai.voice.engine'] -eq 'breeze' -and $d['ai.voices'] -eq 'local')
  $x.Speak('grace', $SP::Parse('elevenlabs:AAAAAAAAAAAAAAAAAAAA'), 'Anna'); $d = $x.ToKeys(); Check 'and the last voice of this PC while ElevenLabs speaks: the game offers it' ($d['ai.voice.grace'] -eq 'june' -and $d['ai.voice.engine'] -eq 'breeze' -and $d['ai.voices'] -eq 'elevenlabs')
  $x = Old "ai.brain=auto`nai.ollama.model=gemma4`nai.drama=local:gemma4:latest"; Check 'the same model under two names runs once' ($x.DramaId -eq '' -and $x.LocalModels().Count -eq 1) "$($x.DramaId) $($x.LocalModels())"
  Check 'real settings file untouched' (-not (Test-Path -LiteralPath $real) -or (Get-FileHash $real).Hash -eq $realHash)

  $d = $L::From($PF::FromText("display.mode=window`ndisplay.msaa=4`ndisplay.monitor=2`ndisplay.size=1270x926"), 'm').ToKeys(); $n = $L::From($PF::FromText('a=b'), 'm').ToKeys()
  Check 'picture settings, full screen by default, a size of one''s own stays' ($d['display.mode'] -eq 'window' -and $d['display.msaa'] -eq '4' -and $d['display.monitor'] -eq '2' -and $d['display.size'] -eq '1270x926' -and $n['display.mode'] -eq 'borderless' -and $n['display.msaa'] -eq '8' -and $n['display.monitor'] -eq '0' -and $n['display.size'] -eq 'auto')

  Write-Host '--- memory'
  $total = [long]0; $ram = ([type]"$NS.SysMemory")::FreeRamMB([ref]$total); $os = Get-CimInstance Win32_OperatingSystem; $i = (New-Object "$NS.Checker" $P).Run((Settings 'Classic')).Items | Where-Object Id -eq 'memory'
  Check 'free memory is the RAM that is free, not what the page file could hold' ([Math]::Abs($total - $os.TotalVisibleMemorySize / 1024) -lt 50 -and [Math]::Abs($ram - $os.FreePhysicalMemory / 1024) -lt 3000 -and $ram -lt $total -and $i.Detail -match '^[\d.]+ GB free of [\d.]+ GB\.' -and $i.Detail -match [regex]::Escape(([type]"$NS.Checker")::GB($total))) "$ram of $total, Windows says $([int]($os.FreePhysicalMemory / 1024)): $($i.Detail)"

  Write-Host '--- the newer settings (notes/settings.md)'
  $f = "$Work\new.properties"; [IO.File]::WriteAllText($f, "a=b`r`n"); (Old 'a=b').SaveTo($f); $t = [IO.File]::ReadAllText($f)
  Check 'defaults are not written: missing = default' ($t -notmatch 'ai\.opt|ai\.script|ai\.content|audio\.|overlay\.|display\.(view|size|vsync)|subtitles\.|story\.' -and $t -match 'ai\.brain=claude') $t
  $all = [ordered]@{ 'ai.opt.mood' = 'dark'; 'ai.content' = 'tv'; 'ai.opt.patience' = 'strict'; 'ai.opt.quiet' = 'lively'; 'ai.opt.door' = '0'; 'ai.opt.period' = 'false'; 'ai.opt.newEndings' = 'false'; 'ai.opt.looks' = 'often'; 'ai.opt.think' = 'true'; 'ai.opt.creativity' = 'high'; 'ai.opt.transcripts' = 'false'; 'ui.subtitles.size' = 'huge'; 'ui.subtitles.names' = 'false'; 'ui.subtitles.band' = 'false'; 'audio.game' = '35'; 'overlay.hotkey' = 'PAGEUP'; 'display.view' = 'original'; 'display.size' = '1600x900'; 'display.vsync' = 'true'; 'ai.script' = 'my-evening' }
  $text = (@($all.Keys | ForEach-Object { "$_=$($all[$_])" }) -join "`n"); $d = (Old $text).ToKeys(); $lost = @($all.Keys | Where-Object { $d[$_] -cne $all[$_] })
  Check 'every one of them is read and written back' ($lost.Count -eq 0) ($lost -join ', ')
  [IO.File]::WriteAllText($f, $text); $x = Old $text; $z = Old 'a=b'; $z.SaveTo($f); $q = $PF::Load($f); Check 'a value in the file goes back to the default when it is chosen again' ($q.Get('ai.opt.mood', 'x') -eq '' -and $q.Get('ai.opt.door', '') -eq '20' -and $q.Get('ai.script', 'x') -eq '' -and $q.Get('overlay.hotkey', '') -eq 'INSERT') ([IO.File]::ReadAllText($f))
  $x = Old "ai.opt.mood=angry`nai.opt.door=7`ndisplay.size=big`nui.subtitles.size=giant`naudio.game=900"; Check 'nonsense becomes the default' ($x.Mood -eq '' -and $x.Door -eq '20' -and $x.WindowSize -eq 'auto' -and $x.SubSize -eq 'normal' -and $x.GameVolume -eq 100)
  $x = Old 'ai.story=fresh'; Check 'a brand-new story' ($x.Story -eq 'fresh' -and $x.ToKeys()['ai.story'] -eq 'fresh' -and $x.ToKeys()['ai.story.idea'] -eq '')
  $x.Story = 'idea'; $x.Idea = "Trip has sold`r`nthe piano  $([char]0x201e)Gro$([char]0xdf)mutter$([char]0x201c)"; $x.SaveTo($f); $y = $L::From($PF::Load($f), 'm')
  Check 'an idea of one''s own: one line for the game, umlauts and quotes intact' ($PF::Load($f).Get('ai.story', '') -eq 'fresh' -and $y.Story -eq 'idea' -and $y.Idea -ceq "Trip has sold the piano $([char]0x201e)Gro$([char]0xdf)mutter$([char]0x201c)") $y.Idea
  $y.Story = 'random'; $y.SaveTo($f); $q = $PF::Load($f); $y = $L::From($q, 'm'); Check 'another story: the game gets no idea, but it is remembered here' ($q.Get('ai.story.idea', 'x') -eq '' -and $q.Get('ai.story', '') -eq 'random' -and $y.Idea -match 'piano')
  $x = Old "ai.story=fresh`nlauncher.story.own=true"; Check 'an idea that is still empty stays chosen' ($x.Story -eq 'idea')
  $x = Old 'a=b'; $x.Idea = 'x' * 900; $x.Story = 'idea'; Check 'at most 300 characters' ($x.ToKeys()['ai.story.idea'].Length -eq 300)

  Write-Host '--- the last evening'
  $EV = [type]"$NS.Evening"; $sp = "$fake\stageplays"; $sc = "$sp\Facade Remastered Fri Dec 11 21 30 10 2026.txt"
  [IO.File]::WriteAllText($sc, "`r`nFACADE REMASTERED`r`nFri Dec 11 21 30 10 2026`r`n`"Eleven O'Clock`"`r`n`r`nTRIP`r`nHey!`r`n`r`n(Jane comes in.)`r`n`r`nGRACE`r`nOh, hi -- (interrupted)`r`n`r`n(They separate.)`r`n`r`nEPILOGUE`r`nTrip took the couch. Grace took the caf$([char]0xe9).`r`n")
  $e = $EV::Read((Get-Item -LiteralPath $sc)); Check 'title, ending and epilogue' ($e.Title -eq "Eleven O'Clock" -and $e.Ending -eq 'They separate.' -and $e.Epilogue -eq "Trip took the couch. Grace took the caf$([char]0xe9)." -and $e.Lines -eq 2 -and $e.Speaker -eq 'GRACE') ($e | Out-String)
  [IO.File]::WriteAllText($sc, "`nFACADE REMASTERED`nWed`n`"Ten Years`"`n`n(Jane comes in.)`n`nJANE`nmelon`n"); $e = $EV::Read((Get-Item -LiteralPath $sc)); Check 'without an ending nothing is made up' ($e.Title -eq 'Ten Years' -and $e.Ending -eq '' -and $e.Epilogue -eq '')
  $cl = "$sp\Facade Stageplay Fri Dec 11 22 30 10 2026.txt"; [IO.File]::WriteAllText($cl, "`nFACADE STAGEPLAY`nFri Dec 11 22 30 10 2026`n`nTRIP`nGood night, then.`n`n(Trip opens the door.)`n`nGRACE`n(sighs) Goodbye.`n(unintelligable arguing)`n`nTRIP`n(unintelligable arguing)`n`nGRACE`n(crying) (whispering).`n")
  $e = $EV::Read((Get-Item -LiteralPath $cl)); Check 'a remark in brackets is nobody''s last word, and no line' ($e.Speaker -eq 'GRACE' -and $e.LastLine -eq '(sighs) Goodbye.' -and $e.Lines -eq 2) "$($e.Speaker) $($e.LastLine) $($e.Lines)"
  [IO.File]::WriteAllText($cl, "`nFACADE STAGEPLAY`nWed`n`nTRIP`n(unintelligable arguing)`n"); $e = $EV::Read((Get-Item -LiteralPath $cl)); Check 'when nothing else was said there is no last word at all' ($e.LastLine -eq '' -and $e.Speaker -eq '' -and $e.Lines -eq 0); Remove-Item -LiteralPath $cl
  New-Item -ItemType Directory -Force "$fake\logs" | Out-Null; Set-Content "$fake\logs\facade-llm-1.log" '21:30:10.500 INFO [scene] scene: ending trip_leaves after 12.5 min, 70 turns'
  Check 'running time from the log of the AI helper' ($EV::LoggedMinutes("$fake\logs", [DateTime]::UtcNow.AddMinutes(-1)) -eq 12.5 -and $EV::LoggedMinutes("$fake\logs", [DateTime]::UtcNow.AddMinutes(5)) -eq 0)
  }

  if ($Part -eq 'voice') {
  Write-Host '--- voice engine (stand-in worker)'
  $py = Get-Command python -ErrorAction SilentlyContinue
  if ($py) {
    $vd = "$llm\voice"; New-Item -ItemType Directory -Force "$vd\models" | Out-Null; Set-Content "$vd\models\breeze-x.gguf" 'x'; Set-Content "$vd\models\kokoro-x.onnx" 'x'
    Copy-Item (Join-Path $PSScriptRoot 'fake_voice_worker.py') "$vd\voice_worker.py"
    Copy-Item (Join-Path $root 'src\llm\facadellm\tts_neural.py') "$llm\facadellm\tts_neural.py"
    Check 'partly installed is not installed' (-not ([type]"$NS.VoiceEngine")::Find($P).Installed)
    & $py.Source -m venv --without-pip "$vd\venv"
    $v = ([type]"$NS.VoiceEngine")::Find($P)
    Check 'voices come from the AI helper''s table' ($v.Installed -and @($v.Voices | Where-Object For -eq 'grace').Count -ge 1 -and @($v.Voices | Where-Object For -eq 'trip').Count -ge 1 -and $v.Default['grace'] -and $v.Default['trip']) ($v.Voices | Out-String)
    Check 'which voice models are here' ($v.Has('breeze') -and $v.Has('kokoro') -and -not $v.Has('qwen3') -and $v.Can('breeze', 'marlowe') -and -not $v.Can('breeze', 'nobody')) ($v.Models -join ',')
    $script:begun = 0; $begins = [Action] { $script:begun++ }
    $e = $v.Listen('grace', 'marlowe', 'breeze', 0, 0, $none, $begins); Check 'Listen speaks a line (silent here)' ($null -eq $e -and $begun -eq 1) $e
    Remove-Item "$vd\voice_worker.py"; $e = $v.Listen('grace', 'marlowe', 'breeze', 0, 0, $none, $begins); Check 'the second time it comes at once, without the worker' ($null -eq $e -and $begun -eq 2) $e; Copy-Item (Join-Path $PSScriptRoot 'fake_voice_worker.py') "$vd\voice_worker.py"
    $e = $v.Listen('trip', 'teddy', 'kokoro', 0, 3, $none, $null); Check 'Listen reports a failing engine' ($e -match 'stand-in') $e
    $e = $v.Listen('grace', 'nobody', 'breeze', 0, 0, $none, $null); Check 'unknown voice' ($e -match 'not installed') $e
    $e = $v.Listen('grace', 'marlowe', 'qwen3', 0, 0, $none, $null); Check 'a voice model that is not here' ($e -match 'Qwen3 voices are not installed') $e
  } else { Write-Host 'skipped: no python' }

  }

  if ($Part -eq 'launch') {
  Write-Host '--- launch: everything works, Ollama asleep'
  Mode $oll 'normal'; Mode $game 'normal'
  Check 'fake Ollama is down first' ($null -eq (New-Object "$NS.OllamaClient" "http://localhost:$port").Version())
  $r = Launch 'Enhanced'
  Check 'played to the end' ($r.Outcome -eq 'Played') "$($r.Outcome) $($r.Code) $($r.Message)"
  Check 'reported playing (time to minimise)' $script:played
  Check 'last evening found' ($r.Evening -and $r.Evening.Lines -eq 2 -and $r.Evening.Speaker -eq 'GRACE') ($r.Evening | Out-String)
  $req = @(Get-Content "$oll\fake-requests.txt" -ErrorAction SilentlyContinue)
  Check 'warmed with the helper''s num_ctx, 30m' (@($req | Where-Object { $_ -match '/api/chat' -and $_ -match '"num_ctx":6144' -and $_ -match '"keep_alive":"30m"' }).Count -eq 1) ($req -join "`n")
  Check 'unloaded afterwards' (@($req | Where-Object { $_ -match '"keep_alive":0' }).Count -eq 1)
  Check 'nothing left running' ((Procs).Count -eq 0)

  Check 'cloud and embedding models are hidden' ((New-Object "$NS.OllamaClient" "http://localhost:$port").Models().Count -eq 1)
  }

  if ($Part -eq 'dead') {
  Write-Host '--- launch: dead starts'
  Mode $game 'javadies'; $r = Launch 'Classic'
  Check 'java dies early' ($r.Code -eq 'javadied' -and $r.KillFirst) "$($r.Code)"
  $r2 = Launch 'Classic'; Check 'second copy refused' ($r2.Code -eq 'running') $r2.Code
  Mode $game 'normal'; $r = Launch 'Classic' 0 { param($f) $f.KillFirst = $true }
  Check 'retry clears the leftovers and plays' ($r.Outcome -eq 'Played') "$($r.Outcome) $($r.Code)"
  Mode $game 'nojava'; $r = Launch 'Classic'; Check 'java never comes' ($r.Code -eq 'nojava') $r.Code
  [void](New-Object "$NS.GameProcs" $P).KillLeftovers(); Check 'leftovers closed' ((Procs).Count -eq 0)
  Mode $game 'closes'; $r = Launch 'Classic'; Check 'closes at once' ($r.Code -eq 'closed') $r.Code
  Mode $game 'normal'; $r = Launch 'Classic' 1500; Check 'cancel while loading closes the game' ($r.Outcome -eq 'Cancelled' -and (Procs).Count -eq 0) "$($r.Outcome) $((Procs).Count)"
  }

  if ($Part -eq 'menu') {
  Write-Host '--- the end menu of the game'
  Mode $game 'menu'; $sw = [Diagnostics.Stopwatch]::StartNew(); $r = Launch 'Classic'
  Check 'the end menu is left alone' ($r.Outcome -eq 'Played' -and $sw.Elapsed.TotalSeconds -gt 10 -and $r.Evening) "$($r.Outcome) $($r.Code) $($sw.Elapsed)"
  Mode $game 'short'; $r = Launch 'Classic'
  Check 'an evening in which nobody spoke is over too' ($r.Outcome -eq 'Played' -and $r.Evening -and $r.Evening.Lines -eq 0) "$($r.Outcome) $($r.Code)"
  Mode $game 'endmenu'; Start-Process "$game\animEngineStarter.exe" -WorkingDirectory $game; Start-Sleep -Milliseconds 800
  $f = New-Object "$NS.LaunchFlow" $P, (Settings 'Classic'); $f.Game.PollMs = 200; $f.Game.JavaWaitMs = 3000
  $script:over = $false; $f.Changed = [Action] { if ($f.Game.Over) { $script:over = $true } }
  $r = $f.Follow($true, [DateTime]::UtcNow, $none)
  Check 'launcher opened during the end menu: not stuck' ($r.Outcome -eq 'Played' -and $script:over) "$($r.Outcome) $($r.Code) $($script:over)"
  }

  if ($Part -eq 'replay') {
  Write-Host '--- a second evening from the end menu'
  Mode $game 'replay'; $r = Launch 'Classic'
  Check 'two evenings, the second one on the card' ($r.Outcome -eq 'Played' -and $flow.Game.Evenings -eq 2 -and $r.Evening.LastLine -eq 'You again?') "$($r.Outcome) $($r.Code) $($flow.Game.Evenings) $($r.Evening.LastLine)"
  Mode $game 'replaydead'; $r = Launch 'Classic'
  Check 'the second evening dies while loading' ($r.Code -eq 'javadied' -and $r.KillFirst -and $r.Message -match 'next evening') "$($r.Outcome) $($r.Code) $($r.Message)"
  }

  if ($Part -eq 'ollama') {
  Write-Host '--- launch: Ollama in trouble'
  Mode $game 'normal'; Mode $oll 'slow'
  $sw = [Diagnostics.Stopwatch]::StartNew(); $r = Launch 'Enhanced' 5000; Check 'cancel while the model loads' ($r.Outcome -eq 'Cancelled' -and $sw.Elapsed.TotalSeconds -lt 9 -and (Procs).Count -eq 0) "$($r.Outcome) $($sw.Elapsed)"
  KillOllama; Mode $oll 'nothink'; $r = Launch 'Enhanced'; Check 'model without a thinking switch' ($r.Outcome -eq 'Played') "$($r.Code) $($r.Message)"
  Check 'the game is gone, its Java stayed: it is ended as well, so nothing keeps the graphics memory' ((Procs).Count -eq 0) ((Procs | ForEach-Object ProcessName) -join ',')
  $e = $null; try { (New-Object "$NS.OllamaClient" 'http://localhost:9').Unload('x') } catch { $e = $_.Exception.InnerException }; Check 'Ollama was closed before the game: an answer the launcher expects, no crash' ($e -and $e.GetType().Name -eq 'OllamaException') $e
  $D = [type]"$NS.OllamaDisk"; $was = $D::Dir, $env:OLLAMA_MODELS; $D::Dir = [NullString]::Value; $q = "$Work\my models"; New-Item -ItemType Directory -Force "$q\manifests\registry.ollama.ai\library\gem" | Out-Null; Set-Content "$q\manifests\registry.ollama.ai\library\gem\12b" '{"layers":[{"mediaType":"application/vnd.ollama.image.model","size":8000000000}]}'
  $env:OLLAMA_MODELS = '"' + $q + '"'; $n = @($D::Models() | ForEach-Object Name) -join ','; Check 'the folder of the models stands in quotation marks: read all the same' ($n -eq 'gem:12b') $n
  $env:OLLAMA_MODELS = 'D:\a|b<c>'; $e = ''; try { $n = @($D::Models()).Count } catch { $e = "$_" }; Check 'a folder that is none: no models, no error' ($e -eq '' -and $n -eq 0) $e; $D::Dir = $was[0]; $env:OLLAMA_MODELS = $was[1]
  $r = ([type]"$NS.Checker")::Broken((Settings 'Remaster'), (New-Object Exception 'x')); $x = ([type]"$NS.Readiness")::For('Classic', $r), ([type]"$NS.Readiness")::For('Remaster', $r); Check 'the checks themselves fail: every version can still be started' ($x[0].CanPlay -and $x[1].CanPlay -and $r.Items[0].State -eq 'Warn')
  New-Item -ItemType Junction -Path "$Work\link" -Target $fake | Out-Null; $P2 = New-Object "$NS.Paths" "$Work\link"; $real = ([type]"$NS.Native")::RealPath("$Work\link\util"); Check 'the real place behind a link' ($real -eq "$fake\util") $real
  Mode $game 'window'; $g = Start-Process "$Work\link\util\sources\facade\animEngineStarter.exe" -WorkingDirectory "$Work\link\util\sources\facade" -PassThru; Start-Sleep -Milliseconds 700; $n = (New-Object "$NS.GameProcs" $P2).OurEngines().Count; if (-not $g.HasExited) { $g.Kill(); $g.WaitForExit() }; [IO.Directory]::Delete("$Work\link", $false); Check 'an installation behind a link knows its own game' ($n -eq 1) $n
  }

  if ($Part -eq 'memory') {
  Write-Host '--- launch: the model does not load'
  Mode $game 'normal'; Mode $oll 'oom'; $r = Launch 'Enhanced'; Check 'model does not load: Classic offered' ($r.Code -eq 'warm' -and $r.OfferClassic -and $r.Message -match 'memory') "$($r.Code) $($r.Message)"
  $s = Settings 'Enhanced'; $s.Url = 'http://192.0.2.1:11434'; $f = New-Object "$NS.LaunchFlow" $P, $s; $r = $f.Run([Threading.CancellationToken]::None)
  Check 'another computer is refused' ($r.Outcome -eq 'Problem' -and $r.Code -ne 'start') "$($r.Code) $($r.Message)"
  }

  if ($Part -eq 'asleep') {
  Write-Host '--- launch: Ollama never answers'
  Mode $game 'normal'; Mode $oll 'dead'; $r = Launch 'Enhanced'; Check 'Ollama never answers: Classic offered' ($r.Code -eq 'ollama' -and $r.OfferClassic) "$($r.Code) $($r.Message)"
  }

  if ($Part -in 'claude', 'writers', 'takeover') {
  $CC = [type]"$NS.ClaudeCode"; $env:ANTHROPIC_API_KEY = $null; $env:CLAUDECODE = '1'; $env:CLAUDE_CODE_ENTRYPOINT = 'x'
  $CC::Override = "$tools\claude.exe"
  }
  if ($Part -eq 'claude') {
  Write-Host '--- is Claude signed in'
  Check 'no key of the player' (-not $CC::OwnKey); $env:ANTHROPIC_API_KEY = 'x'; Check 'a key of the player is noticed' ($CC::OwnKey); $env:ANTHROPIC_API_KEY = $null
  Mode $tools 'ok'; $c = $CC::Check($true, $none); Check 'Claude signed in, plan known' ($c.State -eq 'Ok' -and $c.Plan -eq 'Pro') $c.State
  Mode $tools 'out'; Check 'the answer is remembered between checks' ($CC::Check($false, $none).State -eq 'Ok')
  Check 'Claude signed out' ($CC::Check($true, $none).State -eq 'SignedOut')
  Mode $tools 'old'; $c = $CC::Check($true, $none); Check 'an old version that cannot say' ($c.State -eq 'Unknown' -and $c.Usable) $c.State
  Mode $tools 'hang'; $sw = [Diagnostics.Stopwatch]::StartNew(); $c = $CC::Check($true, $none); Check 'a version that hangs' ($c.State -eq 'Unknown' -and $sw.Elapsed.TotalSeconds -lt 25) "$($c.State) $($sw.Elapsed)"
  $calls = @(Get-Content "$tools\fake-calls.txt"); Check 'the checks only ask "auth status", without keys from the environment' (@($calls | Where-Object { $_ -ne 'auth status --json | leaked:' }).Count -eq 0) ($calls -join "`n")
  $tmp0 = $env:TMP; $env:TMP = (New-Item -ItemType Directory -Force "$Work\tmp").FullName
  Mode $tools 'ok'; $e = $CC::Probe('claude-opus-5-6', $none); Check 'PLAY asks the chosen model for one word' ($null -eq $e) $e
  $call = @(Get-Content "$tools\fake-calls.txt")[-1]; Check 'like the game: no tools, no settings, no keys, the chosen model' ($call -match '^-p ' -and $call -match '--tools\s+--strict-mcp-config' -and $call -match '--no-session-persistence' -and $call -match '--model claude-opus-5-6 --effort low \| leaked:$') $call
  Mode $tools 'limit'; $e = $CC::Probe('claude-opus-5-6', $none); Check 'the limit in plain words' ($e -eq 'the session limit of your Claude plan is reached; it starts again at 3pm') $e
  Mode $tools 'nomodel'; $e = $CC::Probe('claude-opus-5-6', $none); Check 'a model the account cannot use' ($e -eq 'your account cannot use Claude Opus 5.6') $e
  Mode $tools 'mute'; $e = $CC::Probe('claude-opus-5-6', $none); Check 'it stops without an answer' ($e -match 'without an answer') $e
  foreach ($x in @("You've hit your Opus limit $([char]0xb7) resets Dec 27, 9am", 'the Opus limit of your Claude plan is reached; it starts again on Dec 27, 9am'), @('Claude AI usage limit reached|1766500000', 'the limit of your Claude plan is reached'), @("You're out of extra usage", 'your Claude account has no usage left'),
      @('Invalid API key. Please run /login', 'Claude Code has to sign in again'), @('API Error: 529 Overloaded', 'Claude is overloaded right now'), @('', 'Claude did not answer')) { $e = $CC::Plain($x[0], 'claude-opus-5-6'); Check "plain words: $($x[0])" ($e -eq $x[1]) $e }
  $left = @(Get-ChildItem "$Work\tmp" -Filter 'facade-claude-*'); Check 'nothing is left in the temporary folder' ($left.Count -eq 0) ($left -join ', '); $env:TMP = $tmp0

  }
  function Rem($brain) { $s = Settings 'Remaster'; $s.Brain = $brain; $s }
  if ($Part -in 'writers', 'takeover') {
  ([type]"$NS.LaunchFlow")::NeedFreeMB = 0
  $gpu = New-Object "$NS.GpuInfo"; $gpu.Name = 'RTX 5070'; $gpu.TotalMB = 12227; $gpu.FreeMB = 11690; ([type]"$NS.Checker")::GpuOverride = $gpu
  $setkey = "$fake\util\mod\llm\venv\Scripts"; Copy-Item "$tools\claude.exe" "$setkey\python.exe" -Force; Mode $setkey 'ok'
  New-Item -ItemType Directory -Force "$Work\keys" | Out-Null
  Mode $game 'normal'; Mode $oll 'normal'; Mode $tools 'ok'; [void]$CC::Check($true, $none)
  function Report($s) { (New-Object "$NS.Checker" (New-Object "$NS.Paths" $fake)).Run($s) }
  function Ready($r, $m = 'Remaster') { ([type]"$NS.Readiness")::For($m, $r) }
  # only the writer matters here
  function Writing($r) { @((Ready $r).Reasons | Where-Object { $_ -match 'Claude|DeepSeek|Ollama|model|memory|NeuralD|Fake' }) }
  function Play($s) {
    $f = New-Object "$NS.LaunchFlow" $P, $s; $f.Game.JavaWaitMs = 4000; $f.Game.SettledMs = 600; $f.Game.PollMs = 150; $f.Starter.ServeWaitMs = 6000; $f.Starter.AppWaitMs = 3000
    $cts = New-Object Threading.CancellationTokenSource; $f.Playing = [Action] { $script:hit = $true; $cts.Cancel() }      # seen playing is enough: do not wait for the end
    $script:hit = $false; $r = $f.Run($cts.Token); $script:flow = $f; [void](New-Object "$NS.GameProcs" $P).KillLeftovers(); $r
  }
  function Labels($t) { @($t.Offers | ForEach-Object Label) -join ' | ' }
  }
  if ($Part -eq 'writers') {
  Write-Host '--- Classic needs no AI: what is missing there is a note, not a fault'
  $lp = "$fake\util\mod\launcher.properties"; $lpWas = [IO.File]::ReadAllText($lp); [IO.File]::WriteAllText($lp, "ollama.dir=$("$Work\no-ollama" -replace '\\','\\')")
  $r = Report (Settings 'Classic'); $i = @($r.Items | Where-Object Id -eq 'ollama')[0]
  Check 'Classic without Ollama: a note that says so' ($i.State -eq 'Info' -and $i.Detail -like '*Classic does not need it.' -and -not @($r.Items | Where-Object { $_.State -eq 'Fail' -and $_.Id -in 'ollama', 'running', 'model', 'loaded' })) "$($i.State) $($i.Detail)"
  Move-Item "$llm\facade_llm.py" "$llm\x.py"; $i = @((Report (Settings 'Classic')).Items | Where-Object Id -eq 'helper')[0]; $j = @((Report (Settings 'Remaster')).Items | Where-Object Id -eq 'helper')[0]; Move-Item "$llm\x.py" "$llm\facade_llm.py"; Check 'Classic without the AI helper as well, and Remastered does need it' ($i.State -eq 'Info' -and $j.State -eq 'Fail') "$($i.State) $($j.State)"
  Check 'the other versions still say what they need' ((Ready $r 'Enhanced').Reasons -contains 'Ollama is not installed') ((Ready $r 'Enhanced').Reasons -join '; ')
  [IO.File]::WriteAllText($lp, $lpWas)
  Write-Host '--- who writes: nothing is replaced by itself'
  $r = Report (Rem 'claude')
  Check 'Claude: nothing from Ollama is needed' ($r.Writer -eq 'claude' -and (Writing $r).Count -eq 0 -and -not ($r.Items | Where-Object { $_.Id -in 'ollama', 'running', 'model' })) ((Writing $r) -join '; ')
  $r = Report (Rem 'deepseek'); Check 'DeepSeek without a key blocks' ((Writing $r) -join '' -match 'DeepSeek key') ((Writing $r) -join '; ')
  Mode $tools 'out'; [void]$CC::Check($true, $none); Set-Content "$Work\keys\deepseek.key" 'x'
  $r = Report (Rem 'claude'); Check 'signed out: said and blocked, nobody steps in' ($r.Writer -eq 'claude' -and $r.WriterNote -eq '' -and @(Writing $r)[0] -match 'not signed in') "$($r.Writer) $($r.WriterNote) $((Writing $r) -join '; ')"
  $t = @(([type]"$NS.Trouble")::From($r, (Rem 'claude'), $P, (New-Object "$NS.VoiceEngine")) | Where-Object Part -eq 'writer')[0]
  Check 'the page offers DeepSeek and the sign-in' ($t.Title -eq "Claude Opus 5.6 can't write tonight" -and (Labels $t) -match 'Let DeepSeek Flash write' -and $t.FixLabel -eq 'Sign in') "$($t.Title) $(Labels $t) $($t.FixLabel)"
  $r = Play (Rem 'claude'); Check 'signed out: PLAY asks, the game stays closed' (-not $hit -and $r.Code -eq 'choose' -and $r.Troubles.Count -eq 1 -and $r.Troubles[0].FixLabel -eq 'Sign in' -and (Procs).Count -eq 0) "$($r.Outcome) $($r.Code) $($r.Message)"

  Mode $tools 'ok'; $r = Play (Rem 'claude')
  Check 'Claude: the game starts, Ollama stays asleep' ($hit -and -not (Test-Path "$oll\fake-requests.txt") -and ($flow.Stages | ForEach-Object Id) -join ',' -eq 'save,claude,start,curtain') "$($r.Outcome) $($r.Code) $($r.Message) $(($flow.Stages | ForEach-Object Id) -join ',')"
  Mode $tools 'limit'; $r = Play (Rem 'claude'); $t = $r.Troubles[0]
  Check 'the plan is used up: PLAY asks, with the reason and the way out' (-not $hit -and $t.Part -eq 'writer' -and $t.Why -match 'session limit of your Claude plan is reached; it starts again at 3pm' -and (Labels $t) -match 'Let DeepSeek Flash write' -and (Labels $t) -notmatch 'Claude') "$($r.Code) $($t.Why) $(Labels $t)"
  $s = Rem 'claude'; $t.Offers[0].Set.Invoke($s); Check 'the button changes the choice itself' ($s.WriterId -eq 'deepseek:deepseek-flash') $s.WriterId
  $s.Mode = 'Remaster'; $r = Play $s; Check 'and with it the evening begins' ($hit -and ($flow.Stages | ForEach-Object Id) -join ',' -eq 'save,deepseek,start,curtain') "$($r.Code) $($r.Message)"
  Mode $tools 'opus'; $r = Play (Rem 'claude'); Check 'only Opus is used up: Sonnet is offered' ((Labels $r.Troubles[0]) -match 'Let Claude Sonnet 5.6 write') (Labels $r.Troubles[0])
  $s = Rem 'deepseek'; $s.Drama = 'claude:claude-opus-5-6'; $r = Play $s; $t = $r.Troubles[0]
  Check 'a drama manager of its own is asked too' (-not $hit -and $r.Troubles.Count -eq 1 -and $t.Part -eq 'drama' -and (Labels $t) -eq 'Let DeepSeek Flash do both | Use the story card') "$($r.Code) $($t.Part) $(Labels $t)"
  $t.Offers[1].Set.Invoke($s); Check 'the story card needs nobody' ($s.Drama -eq 'cards' -and $s.DramaId -eq '')
  Mode $setkey 'bad'; $s = Rem 'deepseek'; $s.Drama = 'claude:claude-opus-5-6'; $r = Play $s
  Check 'both refuse: two questions side by side' ($r.Troubles.Count -eq 2 -and ($r.Troubles | ForEach-Object Part) -join ',' -eq 'writer,drama' -and $r.Troubles[0].Why -match 'no credit' -and $r.Troubles[0].FixLabel -eq 'Change key' -and (Labels $r.Troubles[1]) -eq 'Use the story card') "$($r.Troubles.Count) $($r.Troubles[0].Why) $(Labels $r.Troubles[1])"

  $s = Rem 'auto'; $s.Model = 'gone:1b'; $r = Play $s; Check 'a model that is not there: PLAY asks' ($r.Code -eq 'choose' -and $r.Troubles[0].Why -match 'Gone 1B is not installed' -and (Labels $r.Troubles[0]) -match 'Let Claude') "$($r.Code) $($r.Message) $(Labels $r.Troubles[0])"
  $s = Rem 'claude'; Mode $tools 'ok'; $s.Drama = 'local:fake:7b'; $r = Play $s; Check 'Claude writes, a model on this PC runs the drama' ($hit -and ($flow.Stages | ForEach-Object Id) -join ',' -eq 'save,claude,ollama,model,start,curtain') "$($r.Code) $($r.Message)"
  KillOllama; Remove-Item "$oll\ollama.exe"; $env:PATH = "$env:SystemRoot\System32"      # a real Ollama must not be found
  Remove-Item "$Work\keys\deepseek.key"; Mode $tools 'out'
  $f = New-Object "$NS.LaunchFlow" $P, (Rem 'claude'); $f.Starter.Dir = [NullString]::Value; $r = $f.Run($none)
  Check 'nobody else is there: PLAY still explains it' ($r.Code -eq 'choose' -and $r.Troubles[0].Offers.Count -eq 0 -and $r.Troubles[0].FixLabel -eq 'Sign in' -and (Procs).Count -eq 0) "$($r.Code) $($r.Message)"
  }

  if ($Part -eq 'takeover') {
  Write-Host '--- who writes: "let the next best one take over"'
  function Auto($b) { $s = Rem $b; $s.StandIn = 'auto'; $s }
  Mode $tools 'out'; [void]$CC::Check($true, $none)
  $r = Report (Auto 'claude'); Check 'signed out, no key: the model on this PC is announced' ($r.Writer -eq 'local' -and $r.WriterNote -match 'not signed in, so Fake 7B on this PC writes') "$($r.Writer) $($r.WriterNote)"
  Set-Content "$Work\keys\deepseek.key" 'x'
  $r = Report (Auto 'claude'); Check 'signed out, key stored: DeepSeek is announced' ($r.Writer -eq 'deepseek' -and $r.WriterNote -match 'so DeepSeek writes tonight' -and (Writing $r).Count -eq 0) "$($r.Writer) $($r.WriterNote)"
  $r = Play (Auto 'claude'); Check 'signed out: DeepSeek steps in, and it says so' ($hit -and ($flow.Stages | Where-Object Id -eq 'claude').Text -match 'DeepSeek writes tonight: Claude Code is not signed in' -and -not (Test-Path "$oll\fake-requests.txt")) "$($r.Outcome) $($r.Code) $($r.Message)"
  $s = Auto 'deepseek'; $s.Drama = 'claude:claude-opus-5-6'; $r = Play $s; Check 'the drama manager is missing: the story card leads, and it says so' ($hit -and ($flow.Stages | Where-Object Id -eq 'claude').Text -match "Tonight's story card leads") "$($r.Outcome) $($r.Code) $($r.Message)"
  New-Item -ItemType Directory -Force "$Work\models\manifests\registry.ollama.ai\library\fake", "$Work\models\blobs" | Out-Null; Set-Content "$Work\models\manifests\registry.ollama.ai\library\fake\7b" '{"config":{"digest":"sha256:a"},"layers":[{"mediaType":"application/vnd.ollama.image.model","size":5000000000}]}'
  Mode $setkey 'bad'; $r = Play (Auto 'claude')
  Check 'DeepSeek has no credit: the model on this PC steps in' ($hit -and ($flow.Stages | ForEach-Object Id) -join ',' -eq 'save,claude,ollama,model,start,curtain') "$($r.Outcome) $($r.Code) $($r.Message)"
  Remove-Item "$Work\keys\deepseek.key"; KillOllama; Remove-Item "$oll\ollama.exe"
  $r = Report (Auto 'claude'); Check 'nobody can write: blocked, Claude first' (@(Writing $r)[0] -match 'Claude Code is not signed in') ((Writing $r) -join '; ')
  $env:PATH = "$env:SystemRoot\System32"
  $f = New-Object "$NS.LaunchFlow" $P, (Auto 'claude'); $f.Starter.Dir = [NullString]::Value; $r = $f.Run($none)
  Check 'nobody can write: PLAY explains it' ($r.Code -eq 'choose' -and (Procs).Count -eq 0) "$($r.Code) $($r.Message)"
  }

  if ($Part -eq 'list') {
  Write-Host '--- the menu "Who writes tonight"'
  $WP = [type]"$NS.WriterPicker"
  function Menu($s, $r) { $sel = ''; $l = $WP::Choices($s, $r, $P, [ref]$sel); [pscustomobject]@{ Ids = @($l | ForEach-Object Id); L = $l; Sel = $sel } }
  $rep = New-Object "$NS.Report"; $rep.OllamaInstalled = $true
  $gpu = New-Object "$NS.GpuInfo"; $gpu.TotalMB = 12227; $gpu.FreeMB = 11000; $rep.Gpu = $gpu
  foreach ($x in @(@('small:7b', 5e9), @('middle:9b', 9.6e9), @('huge:27b', 16e9))) { $mi = New-Object "$NS.ModelInfo"; $mi.Name = $x[0]; $mi.Size = $x[1]; $rep.Models.Add($mi) }
  $s = Rem 'claude'
  [IO.File]::WriteAllText("$Work\needs.json", '{"small:7b|5000000000":5800,"middle:9b|9600000000":9900,"huge:27b|16000000000":16300}')
  $m = Menu $s $rep; Check 'three groups, Claude Opus chosen' (@($m.L | ForEach-Object Group | Select-Object -Unique).Count -eq 3 -and $m.Sel -eq 'claude:claude-opus-5-6' -and $m.Ids.Count -eq 9 -and $m.Ids[-1] -eq 'local:?download') ($m.Ids -join ', ')
  Check 'honest notes about size, and about models that nobody has tried' (($m.L | Where-Object Id -eq 'local:small:7b').Note -eq 'Not tested with this mod.' -and ($m.L | Where-Object Id -eq 'local:middle:9b').Note -match 'next to the acting voices' -and ($m.L | Where-Object Id -eq 'local:huge:27b').Note -match 'Too big')
  $MI = [type]"$NS.ModelInfo"
  $want = [ordered]@{ 'SomeBody/storyteller-abliterated:latest' = 'SomeBody Storyteller'; 'gemma4:12b' = 'Gemma 4 12B'; 'gemma4:latest' = 'Gemma 4 8B'; 'some_body/deepseek-r1-uncensored:latest' = 'some_body DeepSeek R1'
    'hf.co/somebody/Example3.6-27B-GGUF:IQ4_XS' = 'somebody Example 3.6 27B IQ4_XS'; 'hf.co/anybody/Example2.5-14B-Instruct-1M-GGUF:Q6_K_L' = 'anybody Example 2.5 14B 1M Q6_K_L'; 'deepseek-r1:14b' = 'DeepSeek R1 14B'; 'nobody/example2.5-coder-14b-instruct-abliterated:latest' = 'nobody Example 2.5 Coder 14B'; 'mistral:latest' = 'Mistral 8B' }
  $odd = @($want.Keys | Where-Object { $MI::Nice($_, '8.0B') -cne $want[$_] } | ForEach-Object { "$_ -> $($MI::Nice($_, '8.0B'))" }); Check 'readable model names' ($odd.Count -eq 0) ($odd -join '; ')
  Check 'the exact Ollama name stays visible' (($m.L | Where-Object Id -eq 'local:small:7b').Small -eq 'small:7b')
  Set-Content "$fake\util\mod\llm\data\local_models.json" '{"small:7b": {"verdict": "Quick, but forgets who said what", "first_s": 1.24}, "x": {}}'
  $n = ((Menu $s $rep).L | Where-Object Id -eq 'local:small:7b').Note; Check 'the verdict of local_models.json' ($n -eq 'Quick, but forgets who said what. First words after 1.2 s.') $n
  Set-Content "$fake\util\mod\llm\data\local_models.json" 'broken'; Check 'a broken verdict file does no harm' ((Menu $s $rep).Ids.Count -eq 9)
  $s.ClaudeModel = 'claude-next'; Check 'an unknown model from the settings stays chosen' ((Menu $s $rep).Sel -eq 'claude:claude-next')
  $s = Settings 'Enhanced'; $s.Brain = 'claude'; $s.Model = 'small:7b'; $m = Menu $s $rep
  Check 'Enhanced offers only this PC' (@($m.Ids | Where-Object { $_ -notlike 'local:*' }).Count -eq 0 -and $m.Sel -eq 'local:small:7b') ($m.Ids -join ', ')
  $DP = [type]"$NS.DramaPicker"; function Drama($s) { $sel = ''; $l = $DP::Drama($s, $rep, $P, [ref]$sel); [pscustomobject]@{ Ids = @($l | ForEach-Object Id); L = $l; Sel = $sel } }
  Set-Content "$fake\util\mod\llm\data\local_models.json" '{"small:7b": {"verdict": "Quick", "drama": "Plans well"}}'
  $s = Rem 'claude'; $m = Drama $s; Check 'drama manager: the writer itself, the story card, then everybody' (($m.Ids[0..1] -join ',') -eq 'same,cards' -and $m.Sel -eq 'same' -and $m.Ids.Count -eq 10 -and ($m.L | Where-Object Id -eq 'local:small:7b').Note -eq 'Plans well.' -and ($m.L | Where-Object Id -eq 'local:middle:9b').Note -match '^Not tested with this mod\.') ($m.Ids -join ', ')
  $s.Drama = 'local:gone:3b'; $m = Drama $s; Check 'a chosen drama manager that is gone stays in the list' ($m.Sel -eq 'local:gone:3b' -and ($m.L | Where-Object Id -eq $m.Sel).Note -match 'Not installed')
  $s = Settings 'Enhanced'; $m = Drama $s; Check 'Enhanced keeps the drama manager of 2005' ($m.Ids.Count -eq 1)
  $VP = [type]"$NS.VoicePicker"; ([type]"$NS.WindowsVoices")::Names() | Out-Null
  $v = New-Object "$NS.VoiceEngine"; $v.Installed = $true; foreach ($x in 'breeze', 'kokoro') { $v.Models.Add($x) }; foreach ($x in @('marlowe', 'grace'), @('june', 'grace'), @('teddy', 'trip')) { $c = New-Object "$NS.VoiceChoice"; $c.Id = $x[0]; $c.Name = $x[0]; $c.For = $x[1]; $v.Voices.Add($c) }
  function VoiceList($who, $s, $ve) { $sel = ''; $l = $VP::Choices($who, $s, $rep, $P, $ve, [ref]$sel); [pscustomobject]@{ Ids = @($l | ForEach-Object Id); L = $l; Sel = $sel } }
  Copy-Item (Join-Path $root 'src\llm\facadellm\eleven.py') "$llm\facadellm\eleven.py"
  $s = Rem 'claude'; $m = VoiceList 'grace' $s $v
  Check 'voices of Grace: acting voices first, then ElevenLabs, only what is here, subtitles last' ($m.Sel -eq 'breeze:marlowe' -and ($m.Ids[0..1] -join ',') -eq 'breeze:marlowe,breeze:june' -and $m.Ids[2] -like 'elevenlabs:*' -and $m.Ids -contains 'kokoro:june' -and -not ($m.Ids -like 'qwen3*') -and -not ($m.Ids -like '*teddy') -and $m.Ids[-1] -eq 'none:') ($m.Ids -join ', ')
  Check 'the standard ElevenLabs voices of the AI helper' (@($m.Ids -like 'elevenlabs:*').Count -ge 2 -and ($m.L | Where-Object Id -eq 'elevenlabs:WQP7cQUF5aAS6Axh5yaa').Title -eq 'Elara') ($m.Ids -join ', ')
  $s.SpeakerTrip = 'elevenlabs:ZZZZZZZZZZZZZZZZZZZZ'; $m = VoiceList 'trip' $s $v; Check 'a voice chosen by its id stays in the list' ($m.Sel -eq 'elevenlabs:ZZZZZZZZZZZZZZZZZZZZ' -and $m.Ids -contains $m.Sel) ($m.Ids -join ', ')
  $m = VoiceList 'grace' (Rem 'claude') (New-Object "$NS.VoiceEngine"); Check 'no realistic voices: one entry that installs them' ($m.Ids -contains '?install' -and $m.Sel -eq 'breeze:marlowe') ($m.Ids -join ', ')
  $rep.Models.Clear(); $s = Rem 'auto'; $m = Menu $s $rep; Check 'the chosen model is gone, and there is no other: it stays chosen, and the well-tested one is offered with its size' ($m.Sel -eq 'local:fake:7b' -and ($m.L | Where-Object Id -eq 'local:?download').Title -eq 'Get Gemma 4 12B (8 GB)') "$($m.Sel) $($m.Ids -join ', ')"
  $cfg = [IO.File]::ReadAllText("$llm\facadellm\config.py"); [IO.File]::WriteAllText("$llm\facadellm\config.py", $cfg.Replace('fake:7b', 'gemma4:12b')); $gpu.Name = 'GTX 1070 Ti'; $gpu.TotalMB = 8192; $gpu.FreeMB = 7600; $s = Rem 'auto'; $s.Model = 'gemma4:12b'
  $m = Menu $s $rep; $o = $m.L | Where-Object Id -eq 'local:?big'; Check 'a card with 8 GB: the recommended model is not offered, and why' ($o -and -not $o.Enabled -and $m.Ids -notcontains 'local:?download' -and $o.Note -match 'It needs 7\.6 GB of graphics memory, and the GTX 1070 Ti can give 7\.4 GB\. Claude or DeepSeek write better') "$($m.Ids -join ', ') $($o.Note)"
  $g12 = New-Object "$NS.ModelInfo"; $g12.Name = 'gemma4:12b'; $g12.Size = 8021618941; $rep.Models.Add($g12); [IO.File]::WriteAllText("$Work\needs.json", '{}'); $s = Rem 'claude'; foreach ($w in 'Grace', 'Trip') { $s."Speaker$w" = 'kokoro:marlowe' }
  $o = (Menu $s $rep).L | Where-Object Id -eq 'local:gemma4:12b'; Check 'and when it is installed, it is not shown as fitting, also beside Kokoro' ($o.Note -match 'Too big for this graphics card') $o.Note
  $T = [type]"$NS.Trouble"; $r8 = New-Object "$NS.Report"; $r8.Gpu = $gpu; $r8.OllamaInstalled = $true; $r8.DeepSeekKey = $true; $r8.Models.Add($g12); Check 'nor offered when Claude cannot write' (($T::Writers((Rem 'claude'), $r8, $P, [string[]]@(), '') -join ',') -eq 'deepseek:deepseek-flash') ($T::Writers((Rem 'claude'), $r8, $P, [string[]]@(), '') -join ',')
  [IO.File]::WriteAllText("$llm\facadellm\config.py", $cfg); $rep.Models.Clear(); $gpu.TotalMB = 12227; $s = Rem 'auto'
  $rep.OllamaInstalled = $false; $m = Menu $s $rep; Check 'no Ollama: one entry that says so' ($m.Sel -eq 'local:?install') $m.Sel
  $mf = "$Work\models\manifests\registry.ollama.ai"; New-Item -ItemType Directory -Force "$mf\library\gem", "$mf\library\cloudy", "$mf\library\embed", "$mf\who\own", "$Work\models\blobs" | Out-Null
  $lay = '"layers":[{"mediaType":"application/vnd.ollama.image.model","size":5000000000}]'
  Set-Content "$mf\library\gem\12b" "{`"config`":{`"digest`":`"sha256:a`"},$lay}"; Set-Content "$mf\who\own\latest" "{`"config`":{`"digest`":`"sha256:a`"},$lay}"; Set-Content "$mf\library\embed\latest" "{`"config`":{`"digest`":`"sha256:b`"},$lay}"
  Set-Content "$mf\library\cloudy\cloud" '{"config":{"digest":"sha256:c"},"layers":null}'; Set-Content "$Work\models\blobs\sha256-a" '{"model_family":"gemma"}'; Set-Content "$Work\models\blobs\sha256-b" '{"model_family":"nomic-bert"}'
  $n = @(([type]"$NS.OllamaDisk")::Models() | ForEach-Object Name | Sort-Object) -join ','; Check 'Ollama asleep: models read from its folder' ($n -eq 'gem:12b,who/own:latest') $n
  }

  if ($Part -eq 'choices') {
  Write-Host '--- the graphics card, and what could be done instead'
  $T = [type]"$NS.Trouble"; $F = [type]"$NS.Fit"
  [IO.File]::WriteAllText("$Work\needs.json", '{"gemma4:12b|8000000000":7799,"quick:8b|4600000000":5814,"huge:27b|16000000000":16300}')
  Set-Content "$fake\util\mod\llm\data\local_models.json" '{"gemma4:12b": {"verdict": "Best"}, "quick:8b": {"verdict": "Fast"}}'
  Set-Content "$llm\facadellm\brain.py" 'VOICE_MB = {"breeze": 4300, "qwen3": 1800}      # x'
  $rep = New-Object "$NS.Report"; $rep.OllamaInstalled = $true; $gpu = New-Object "$NS.GpuInfo"; $gpu.Name = 'RTX 5070'; $gpu.TotalMB = 12227; $gpu.FreeMB = 11690; $rep.Gpu = $gpu
  foreach ($x in @(@('gemma4:12b', 8e9), @('quick:8b', 4.6e9), @('huge:27b', 16e9))) { $mi = New-Object "$NS.ModelInfo"; $mi.Name = $x[0]; $mi.Size = $x[1]; $rep.Models.Add($mi) }
  $v = New-Object "$NS.VoiceEngine"; $v.Installed = $true; foreach ($x in 'breeze', 'qwen3', 'qwen3-cpu', 'kokoro') { $v.Models.Add($x) }
  function Lab($t) { @($t.Offers | ForEach-Object Label) -join ' | ' }
  function Pc($model) { $s = Rem 'auto'; $s.Model = $model; $s }
  Check 'graphics memory of the voices comes from the AI helper' (([type]"$NS.VoiceEngine")::NeedMB('breeze', $P) -eq 4300 -and ([type]"$NS.VoiceEngine")::NeedMB('kokoro', $P) -eq 0)
  $f = $F::Of((Pc 'quick:8b'), $rep, $P); Check 'a small model beside the acting voices: fits, voices counted once' ($f.Ok -and $f.Need -eq 5814 + 4300) $f.Need
  $f = $F::Of((Pc 'gemma4:12b'), $rep, $P); Check 'a larger one does not' (-not $f.Ok -and $f.Sure) $f.Need
  $t = $T::TooMuch($f, (Pc 'gemma4:12b'), $rep, $P, $v); Check 'said with numbers, only offers that fit' ($t.Why -match 'Gemma 4 12B \(7\.6 GB\) and the acting voices \(4\.2 GB\) together need more than the RTX 5070' -and (Lab $t) -eq 'Qwen3 voices for Grace and Trip | Let Quick 8B write') "$($t.Why) $(Lab $t)"
  # "the next best takes over": only voices that are really on this PC (the release has none of Qwen)
  $m = "$llm\voice\models"; New-Item -ItemType Directory -Force $m, "$llm\voice\venv\Scripts" | Out-Null; foreach ($x in "$llm\voice\voice_worker.py", "$llm\voice\venv\Scripts\python.exe", "$m\breeze-x.gguf") { Set-Content $x 'x' }
  $a = "$($F::Instead((Pc 'gemma4:12b'), $rep, $P))"; Set-Content "$m\kokoro-x.onnx" 'x'; $c = $F::Instead((Pc 'gemma4:12b'), $rep, $P); Set-Content "$m\qwen-talker-x.gguf" 'x'; $d = $F::Instead((Pc 'gemma4:12b'), $rep, $P); Remove-Item -LiteralPath "$llm\voice" -Recurse -Force
  Check 'which voices take over: none, Kokoro, or the Qwen3 voices, as they are here' ($a -eq '' -and $c -eq 'kokoro' -and $d -eq 'qwen3') "'$a' '$c' '$d'"
  $s = Pc 'gemma4:12b'; $t.Offers[0].Set.Invoke($s); Check 'the offer keeps the voices, with the smaller model' ($s.SpeakerGrace -eq 'qwen3:marlowe' -and $s.SpeakerTrip -eq 'qwen3:teddy' -and $F::Of($s, $rep, $P).Ok) "$($s.SpeakerGrace) $($s.SpeakerTrip)"
  $s = Pc 'quick:8b'; $s.Drama = 'local:gemma4:12b'; $f = $F::Of($s, $rep, $P); $t = $T::TooMuch($f, $s, $rep, $P, $v); Check 'two models: counted together, one for both is offered' ($f.What.Count -eq 3 -and -not $f.Ok -and (Lab $t) -match '^Let Quick 8B do both') "$($f.What -join '; ') $(Lab $t)"
  $s = Rem 'claude'; $s.Drama = 'local:gemma4:12b'; $f = $F::Of($s, $rep, $P); Check 'a local drama manager beside the acting voices runs partly on the processor' ($f.Ok -and $f.Partly -and ([type]"$NS.Checker")::FitNote($rep.Models[0], (Rem 'claude'), $rep, $P, { param($n) $n.Drama = 'local:gemma4:12b' }) -match '^Thinks partly') "$($f.Need) $($f.Partly)"
  $s = Pc 'quick:8b'
  $s.Drama = 'local:quick:8b'; Check 'the same model twice counts once' ($F::Of($s, $rep, $P).What.Count -eq 2)
  $s = Pc 'gemma4:12b'; $s.Speak('grace', ([type]"$NS.Speaker")::Parse('none:'), $null); $s.Speak('trip', ([type]"$NS.Speaker")::Parse('elevenlabs:cjVigY5qzO86Huf0OWal'), 'Eric'); Check 'voices that need no graphics card leave room' ($F::Of($s, $rep, $P).Ok)
  $mi = New-Object "$NS.ModelInfo"; $mi.Name = 'new:12b'; $mi.Size = 9e9; $rep.Models.Add($mi); $f = $F::Of((Pc 'new:12b'), $rep, $P); Check 'a guess never blocks' (-not $f.Ok -and -not $f.Sure -and $F::Fits((Pc 'new:12b'), $rep, $P))

  Write-Host '--- voices that cannot speak'
  function Names([string[]]$w) { $l = New-Object 'Collections.Generic.List[string]'; foreach ($x in $w) { $l.Add($x) }; , $l }
  $s = Rem 'claude'; foreach ($w in 'grace', 'trip') { $s.Speak($w, ([type]"$NS.Speaker")::Parse('elevenlabs:' + $(if ($w -eq 'grace') { 'WQP7cQUF5aAS6Axh5yaa' } else { 'l7kNoIfnJKPg7779LI2t' })), $(if ($w -eq 'grace') { 'Elara' } else { 'Eddie' })) }
  $dead = [string[]]@('elevenlabs'); $t = $T::Voices((Names 'grace', 'trip'), 'your ElevenLabs credits are used up', $s, $rep, $P, $v, $dead)
  Check 'credits used up: Marlowe and Teddy, or subtitles' ($t.Title -eq "Elara and Eddie can't speak tonight" -and $t.Why -eq 'Your ElevenLabs credits are used up.' -and (Lab $t) -eq 'Let Marlowe and Teddy speak | Subtitles only') "$($t.Title) $(Lab $t)"
  $s2 = $s.Clone(); $t.Offers[0].Set.Invoke($s2); Check 'chosen: both acting voices' ($s2.SpeakerGrace -eq 'breeze:marlowe' -and $s2.SpeakerTrip -eq 'breeze:teddy' -and $t.Offers[0].Done -eq 'Marlowe and Teddy speak tonight.')
  $s2 = $s.Clone(); $s2.Subtitles = $false; $t.Offers[1].Set.Invoke($s2); Check 'subtitles only: silent, and the subtitles are on' ($s2.SpeakerGrace -eq 'none:' -and $s2.Subtitles)
  $s2 = $s.Clone(); $s2.Brain = 'auto'; $s2.Model = 'gemma4:12b'; $t = $T::Voices((Names 'grace', 'trip'), 'x', $s2, $rep, $P, $v, $dead); Check 'beside a large model the offered voices are the smaller ones' ($t.Offers[0].Done -match 'with the Qwen3 voices') $t.Offers[0].Done
  $s2 = $s.Clone(); $s2.Speak('grace', ([type]"$NS.Speaker")::Parse('breeze:june'), $null); $t = $T::Voices((Names @('trip')), 'this voice needs a paid ElevenLabs plan', $s2, $rep, $P, $v, [string[]]@()); $t.Offers[0].Set.Invoke($s2)
  Check 'only one of them: the other one stays' ((Lab $t) -match '^Let Teddy speak for Trip \| ' -and $s2.SpeakerGrace -eq 'breeze:june' -and $s2.SpeakerTrip -eq 'breeze:teddy') (Lab $t)
  }

  if ($Part -eq 'eleven') {
  Write-Host '--- ElevenLabs (stand-in server)'
  $E = [type]"$NS.Eleven"; $dead = "http://127.0.0.1:9"; $live = $E::Address
  $srv = Start-Process "$tools\el\eleven.exe" -ArgumentList ($port + 1) -WindowStyle Hidden -PassThru; Start-Sleep -Milliseconds 700
  $req = "$tools\el\fake-requests.txt"
  Check 'no key yet' (-not $E::HasKey() -and $E::Listen($P, 'grace', 'AAAAAAAAAAAAAAAAAAAA', 0, $none) -match 'No ElevenLabs key')
  $e1 = $E::Store('wrong-key-000001', $none); Check 'a wrong key is not stored' ($e1 -match 'does not accept' -and -not $E::HasKey()) $e1
  $e1 = $E::Store('move-key-0000001', $none); Check 'a redirect is not followed' ($e1 -match 'Not stored' -and -not (Select-String -Path $req -Pattern '/stolen' -Quiet)) $e1
  $E::Address = $dead; $e1 = $E::Store('full-key-0000001', $none); Check 'offline: not stored, plain words' ($e1 -match 'could not be reached' -and -not $E::HasKey()) $e1; $E::Address = $live
  $e1 = $E::Store('speak-key-000001', $none); $i = $E::Last
  Check 'a key that may only speak is fine, credits unknown' ($null -eq $e1 -and $E::HasKey() -and -not $i.Bad -and $i.Left -eq -1 -and -not $i.CanList -and $i.Why -eq '') "$e1"
  $e1 = $E::Store('full-key-0000001', $none); $i = $E::Last
  Check 'credits and all pages of voices' ($null -eq $e1 -and $i.Left -eq 9340 -and $i.Credits -match '^9,340 of 10,000 credits left until' -and $i.CanList -and ($i.Voices | ForEach-Object Name) -join ',' -eq 'Anna,Bruno' -and $i.Voices[0].About -eq 'female, middle aged') "$e1 $($i.Credits)"
  $raw = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes("$Work\keys\elevenlabs.key")); Check 'the key file is encrypted' ($raw -notmatch 'full-key')
  $vpy = Join-Path $root 'util\mod\llm\venv\Scripts\python.exe'
  if (Test-Path $vpy) {
    New-Item -ItemType Directory -Force "$Work\FacadeRemastered" | Out-Null; Copy-Item "$Work\keys\elevenlabs.key" "$Work\FacadeRemastered\"; $was = $env:LOCALAPPDATA; $env:LOCALAPPDATA = $Work
    $k = & $vpy -c "import sys;sys.path.insert(0,sys.argv[1]);from facadellm import eleven as e;print(e.load_key());e.save_key('speak-key-000002')" (Join-Path $root 'src\llm'); $env:LOCALAPPDATA = $was
    Check 'the AI helper reads the launcher''s key' ($k -eq 'full-key-0000001')
    Copy-Item "$Work\keys\elevenlabs.key" "$Work\k.bak"; Copy-Item "$Work\FacadeRemastered\elevenlabs.key" "$Work\keys\elevenlabs.key"; $E::Stale(); [void]$E::Update($none)
    Check 'and the launcher the AI helper''s' ($E::Last.Left -eq -1 -and -not $E::Last.Bad); Copy-Item "$Work\k.bak" "$Work\keys\elevenlabs.key" -Force; $E::Stale(); [void]$E::Update($none)
  }
  Check 'asked only now and then' (-not $E::Update($none))
  $e1 = $E::Listen($P, 'grace', 'AAAAAAAAAAAAAAAAAAAA', 0, $none); $n1 = @(Select-String -Path $req -Pattern 'text-to-speech/AAAA').Count
  $E::Address = $dead; $e2 = $E::Listen($P, 'grace', 'AAAAAAAAAAAAAAAAAAAA', 0, $none); $e3 = $E::Listen($P, 'trip', 'BBBBBBBBBBBBBBBBBBBB', 0, $none); $E::Address = $live
  Check 'Listen; the second time costs nothing, even offline' ($null -eq $e1 -and $null -eq $e2 -and $n1 -eq 1) "$e1 $e2 $n1"
  Check 'Listen offline: a plain sentence' ($e3 -eq 'ElevenLabs could not be reached.') $e3
  $e1 = $E::Listen($P, 'trip', 'PAIDPAIDPAIDPAIDPAID', 0, $none); Check 'a voice of a paid plan' ($e1 -match 'paid') $e1
  $e1 = $E::Listen($P, 'trip', '../../v1/user', 0, $none); Check 'only real voice ids are sent' ($e1 -match 'No voice') $e1
  $n1 = @(Select-String -Path $req -Pattern '"Hi\."').Count; $e1 = $E::Probe($P, 'AAAAAAAAAAAAAAAAAAAA', $none); $e2 = $E::Probe($P, 'PAIDPAIDPAIDPAIDPAID', $none); $E::Address = $dead; $e3 = $E::Probe($P, 'AAAAAAAAAAAAAAAAAAAA', $none); $E::Address = $live
  Check 'PLAY lets each voice say one syllable' ($null -eq $e1 -and $e2 -match 'this voice needs a paid' -and $e3 -match 'could not be reached' -and @(Select-String -Path $req -Pattern '"Hi\."').Count -eq $n1 + 2) "$e1 / $e2 / $e3"
  function El($g, $t) { $s = Settings 'Remaster'; $s.SpeakerGrace = "elevenlabs:$g"; $s.SpeakerTrip = $t; $s.Brain = 'deepseek'; $s }
  $setkey = "$fake\util\mod\llm\venv\Scripts"; Copy-Item "$tools\claude.exe" "$setkey\python.exe" -Force; Set-Content "$Work\keys\deepseek.key" 'x'; $f = New-Object "$NS.LaunchFlow" $P, (El 'AAAAAAAAAAAAAAAAAAAA' 'elevenlabs:PAIDPAIDPAIDPAIDPAID'); $r = $f.Run($none)
  Check 'a paid voice: only Trip is asked about, before the game starts' ($r.Code -eq 'choose' -and $r.Troubles.Count -eq 1 -and $r.Troubles[0].Who -join ',' -eq 'trip' -and $r.Troubles[0].FixId -eq $null -and (Procs).Count -eq 0) "$($r.Code) $($r.Message)"
  function Voices([string]$auto = 'ask') { $s = El 'AAAAAAAAAAAAAAAAAAAA' 'elevenlabs:BBBBBBBBBBBBBBBBBBBB'; $s.StandIn = $auto; $E::Stale(); [void]$E::Update($none); (New-Object "$NS.Checker" $P).Run($s) }
  $r = Voices; $it = $r.Items | Where-Object Id -eq 'eleven'
  Check 'checklist: ready, credits shown; the voices of this PC are not needed' ($it.State -eq 'Ok' -and $it.Detail -match '9,340' -and $r.VoiceNote -eq '' -and -not ($r.Items | Where-Object Id -eq 'voice')) "$($it.State) $($it.Detail)"
  $sw = [Diagnostics.Stopwatch]::StartNew(); $E::Address = $dead; $r = Voices; $it = $r.Items | Where-Object Id -eq 'eleven'
  Check 'checklist offline: still fine, says so' ($it.State -eq 'Ok' -and $it.Detail -match 'could not be reached just now' -and $sw.Elapsed.TotalSeconds -lt 15) "$($it.State) $($it.Detail) $($sw.Elapsed)"; $E::Address = $live
  $e1 = $E::Store('empty-key-000001', $none); $r = Voices; $x = ([type]"$NS.Readiness")::For('Remaster', $r); Check 'credits used up: blocked and said, nobody steps in' ($r.VoiceNote -eq '' -and ($r.Items | Where-Object Id -eq 'eleven').State -eq 'Fail' -and @($x.Reasons) -match 'credits are used up') "$($r.VoiceNote) $($x.Reasons -join '; ')"
  $f = New-Object "$NS.LaunchFlow" $P, (El 'AAAAAAAAAAAAAAAAAAAA' 'elevenlabs:BBBBBBBBBBBBBBBBBBBB'); $r = $f.Run($none); $t = $r.Troubles[0]
  Check 'and PLAY finds it out by itself: one question for both' ($r.Troubles.Count -eq 1 -and $t.Who -join ',' -eq 'grace,trip' -and $t.Why -eq 'Your ElevenLabs credits are used up.' -and $t.FixLabel -eq 'Change key' -and @($t.Offers | ForEach-Object Label) -contains 'Subtitles only') "$($r.Code) $($r.Message)"
  $s = El 'AAAAAAAAAAAAAAAAAAAA' 'breeze:teddy'; $s.StandIn = 'auto'; Mode $game 'normal'; $f = New-Object "$NS.LaunchFlow" $P, $s; $f.Game.JavaWaitMs = 4000; $f.Game.SettledMs = 600; $f.Game.PollMs = 150
  $cts = New-Object Threading.CancellationTokenSource; $f.Playing = [Action] { $cts.Cancel() }; [void]$f.Run($cts.Token); [void](New-Object "$NS.GameProcs" $P).KillLeftovers()
  Check '"take over": the evening begins and the step says who speaks' (($f.Stages | Where-Object Id -eq 'eleven').Text -match 'tonight: your ElevenLabs credits are used up' -and ($f.Stages | Where-Object Id -eq 'start').State -eq 'Done') (($f.Stages | ForEach-Object Text) -join '; ')
  Remove-Item "$Work\keys\elevenlabs.key"; $r = Voices; Check 'no key: blocked and said' ((([type]"$NS.Readiness")::For('Remaster', $r).Reasons -join ';') -match 'no ElevenLabs key') ($r.VoiceNote)
  $left = @(Get-ChildItem $Work -Recurse -File | Where-Object { $_.Extension -in '.log', '.txt', '.properties' -and (Select-String -LiteralPath $_.FullName -Pattern '(full|speak|empty)-key-0' -Quiet) }); Check 'no key in any log or settings file' ($left.Count -eq 0) ($left -join ', ')
  }

  if ($Part -eq 'subtitles') {
  Write-Host '--- subtitles (overlay helper)'
  # the helper only draws while the game is in front, and on the invisible desktop nothing ever is: in this copy the game's window answers that question
  $hx = "$Work\FacadeOverlayHelper.exe"; Copy-Item (Join-Path $root 'src\helper') "$Work\helper" -Recurse; $hf = "$Work\helper\FacadeOverlayHelper.cs"; $ht = [IO.File]::ReadAllText($hf); $hn = $ht.Replace('[DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();', 'static IntPtr GetForegroundWindow() { return FindGameWindow(); }')
  Check 'the stand-in for "which window is in front" is in the copy' ($hn -cne $ht); [IO.File]::WriteAllText($hf, $hn, (New-Object Text.UTF8Encoding $true))
  & $csc /nologo /target:winexe /optimize+ /reference:System.dll /reference:System.Core.dll /reference:System.Drawing.dll "/out:$hx" "$Work\helper\*.cs" | Out-Host
  Add-Type @'
using System; using System.Runtime.InteropServices; using System.Text;
public class WS { public struct R { public int l, t, r, b; } delegate bool P(IntPtr h, IntPtr l);
[DllImport("user32.dll")] static extern bool EnumWindows(P p, IntPtr l); [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr h, out int p); [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
[DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassNameW(IntPtr h, StringBuilder b, int n); [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out R r); [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
public static int Fore() { int p; GetWindowThreadProcessId(GetForegroundWindow(), out p); return p; }
public static int Height(int pid) { return Height(pid, "FacadeModSubtitles"); } public static int Top; public static int Height(int pid, string cls) { int h = 0; Top = 0; EnumWindows(delegate(IntPtr w, IntPtr l) { int p; GetWindowThreadProcessId(w, out p); var b = new StringBuilder(99); GetClassNameW(w, b, 99); if (p == pid && b.ToString() == cls && IsWindowVisible(w)) { R r; GetWindowRect(w, out r); h = r.b - r.t; Top = r.t; } return true; }, IntPtr.Zero); return h; } }
'@
  Mode $game 'window'; $g = Start-Process "$game\animEngineStarter.exe" -WorkingDirectory $game -PassThru; Start-Sleep -Milliseconds 800
  function Helper {
    $script:front = [WS]::Fore()
    $si = New-Object Diagnostics.ProcessStartInfo $hx, "--game $($g.Id) --parent $front --no-hook --no-poll --stay-after-game"      # the front window counts as ours, so nothing has to be brought to the front
    $si.UseShellExecute = $false; $si.RedirectStandardInput = $true; $si.RedirectStandardOutput = $true; [Diagnostics.Process]::Start($si)
  }
  function Say($h, $line) { $h.StandardInput.WriteLine($line); $h.StandardInput.Flush() }
  function Tall($h) { for ($k = 0; $k -lt 25; $k++) { Start-Sleep -Milliseconds 100; $v = [WS]::Height($h.Id); if ($v) { Start-Sleep -Milliseconds 150; return [WS]::Height($h.Id) } }; 0 }
  $long = 'I have asked you a hundred times not to bring that up in front of our friends, and here we are again, are we not, with everybody listening to it.'
  # somebody may be using the PC: subtitles hide when another program comes to the front, so such a try does not count
  for ($try = 0; $try -lt 6; $try++) {
  $h = Helper; Say $h "SUBTITLE 9000 G $long"; $one = Tall $h
  Say $h "SUBTITLE 9000 T $long"; Start-Sleep -Milliseconds 300; $two = [WS]::Height($h.Id)
  if ([WS]::Fore() -eq $front) { break }; EndHelper $h }
  Write-Host "      (tries: $($try + 1))"
  Check 'a new speaker replaces the older line' ($one -gt 0 -and [Math]::Abs($two - $one) -le 40) "$one then $two of 480"
  Check 'a long line leaves the picture free' ($two -lt 480 * 0.3) "$two of 480"
  Say $h 'SUBTITLE 9000 T '; Start-Sleep -Milliseconds 450; Check 'an empty line clears it' ([WS]::Height($h.Id) -eq 0)
  for ($try = 0; $try -lt 6; $try++) { EndHelper $h; $h = Helper; Say $h 'SUBTITLE 9000 G Back again.'; $v = Tall $h; if ($v -or [WS]::Fore() -eq $front) { break } }
  Check 'a helper started again shows subtitles' ($v -gt 0) "tries $($try + 1), front $front now $([WS]::Fore())"
  for ($try = 0; $try -lt 6; $try++) {
    EndHelper $h; $h = Helper; Say $h "SUBTITLE 9000 G $long"; [void](Tall $h)
    Say $h "TITLE 1500 Eleven O'Clock"; Say $h 'NOTICE 0 DeepSeek writes tonight.'; Start-Sleep -Milliseconds 450; for ($k = 0; $k -lt 12 -and [WS]::Height($h.Id, 'FacadeModCardN') -eq 0; $k++) { Start-Sleep -Milliseconds 50 }
    $sub = [WS]::Height($h.Id); $subTop = [WS]::Top; $title = [WS]::Height($h.Id, 'FacadeModCardT'); $under = [WS]::Top + $title; $note = [WS]::Height($h.Id, 'FacadeModCardN')
    Start-Sleep -Milliseconds 1300; $gone = [WS]::Height($h.Id, 'FacadeModCardT')
    Say $h 'EPILOGUE 0 Trip took the couch. Grace took the caf\u00e9.'; Say $h 'SUBCLEAR'; Start-Sleep -Milliseconds 600; $epi = [WS]::Height($h.Id, 'FacadeModCardE'); $left = [WS]::Height($h.Id)
    Say $h 'CARDCLEAR'; Start-Sleep -Milliseconds 1200; $after = [WS]::Height($h.Id, 'FacadeModCardE') + [WS]::Height($h.Id, 'FacadeModCardN')
    if ([WS]::Fore() -eq $front) { break }
  }
  Check 'title and notice beside a subtitle; the title is never over it' ($sub -gt 0 -and $title -gt 0 -and $note -gt 0 -and $under -le $subTop) "sub $sub top $subTop, title $title ends $under, notice $note"
  Check 'the title leaves by itself' ($gone -eq 0) $gone
  Check 'epilogue; SUBCLEAR takes only the subtitle' ($epi -gt 0 -and $left -eq 0) "$epi $left"
  Check 'CARDCLEAR takes the cards' ($after -eq 0) $after
  Say $h 'TITLE x'; Say $h 'PING'; $o = ''; for ($k = 0; $k -lt 40 -and $o -ne 'PONG'; $k++) { $o = $h.StandardOutput.ReadLine(); if ($o -like 'ERR*') { $err = $o } }; Check 'a wrong command is reported' ($err -eq 'ERR TITLE bad-args') $err
  EndHelper $h
  }

  if ($Part -eq 'ui') {
  Write-Host '--- the window: one choice, two pages'
  Add-Type -AssemblyName PresentationFramework
  [void](New-Object Windows.Application); [Windows.Application]::Current.ShutdownMode = 'OnExplicitShutdown'; ([type]"$NS.MainWindow")::LoadTheme([Windows.Application]::Current)
  $m = New-Object "$NS.AppModel" $P; $m.Set.Mode = 'Remaster'; $m.Set.Brain = 'claude'; $m.Set.Model = 'fake:7b'; $m.Set.Url = "http://localhost:$port"
  $sh = New-Object "$NS.Shell" $m; $w = New-Object Windows.Window; $w.Content = $sh; $w.Left = -5000; $w.Top = -5000; $w.Width = 1080; $w.Height = 760; $w.ShowInTaskbar = $false; $w.ShowActivated = $false; [void]([type]"$NS.Unseen")::Prepare($w); $w.Show(); [Windows.Application]::Current.MainWindow = $w
  function Pump([int]$ms) { $until = (Get-Date).AddMilliseconds($ms); do { $w.Dispatcher.Invoke([Action] { }, 'ApplicationIdle'); Start-Sleep -Milliseconds 20 } while ((Get-Date) -lt $until) }
  function Settle { for ($k = 0; $k -lt 300; $k++) { Pump 50; if ($m.Report -and -not $m.Checking -and -not $m.Outdated -and $m.Fixing.Count -eq 0) { return } } }
  function Pick($box, $id) { $box.SelectedItem = @($box.Items | Where-Object Id -eq $id)[0] }
  function Prop($k) { ([type]"$NS.PropsFile")::Load($props).Get($k, '') }
  $home1 = $sh.Home.Writer.Box; $set1 = $sh.Settings.ModelBox; ([type]"$NS.ClaudeCode")::Override = "$tools\claude.exe"; Mode $tools 'ok'
  $m.Refresh(); Settle
  Pick $home1 'claude:claude-haiku-5-5'; Settle
  Check 'chosen on the first page: saved, and shown in Settings' ((Prop 'ai.brain') -eq 'claude' -and (Prop 'ai.claude.model') -eq 'claude-haiku-5-5' -and $set1.SelectedItem.Id -eq 'claude:claude-haiku-5-5') "$(Prop 'ai.claude.model') $($set1.SelectedItem.Id)"
  $env:OLLAMA_HOST = "127.0.0.1:$port";   Mode $oll 'normal'; $o = Start-Process "$oll\ollama.exe" -ArgumentList serve -WindowStyle Hidden -PassThru; Start-Sleep 2; $m.Refresh(); Pump 200; Settle
  Pick $set1 'local:fake:7b'; Settle
  Check 'a model on this PC, chosen in Settings: shown on the first page' ((Prop 'ai.brain') -eq 'auto' -and (Prop 'ai.ollama.model') -eq 'fake:7b' -and $home1.SelectedItem.Id -eq 'local:fake:7b') "$(Prop 'ai.brain') $($home1.SelectedItem.Id)"
  Pick $home1 'claude:claude-opus-5-6'; Settle; $m.Set.Mode = 'Enhanced'; $m.Save(); $m.Refresh(); Settle
  Pick $home1 'local:fake:7b'; Settle
  Check 'choosing for Enhanced leaves the writer of Remastered alone' ((Prop 'ai.brain') -eq 'claude' -and $home1.SelectedItem.Id -eq 'local:fake:7b') "$(Prop 'ai.brain') $($home1.SelectedItem.Id)"
  $m.Set.Mode = 'Remaster'; $m.Save(); $m.Refresh(); Settle
  $script:asked = $false; $tm = New-Object Windows.Threading.DispatcherTimer; $tm.Interval = [TimeSpan]::FromMilliseconds(200)
  $tm.add_Tick({ foreach ($x in @([Windows.Application]::Current.Windows)) { if ($x.Title -eq 'DeepSeek key') { $script:asked = $true; $x.Close() } } }); $tm.Start()
  Pick $home1 'deepseek:deepseek-v4-pro'; Pump 1500; Settle; $tm.Stop()
  Check 'DeepSeek without a key asks for it; cancelled, nothing changes' ($asked -and (Prop 'ai.brain') -eq 'claude' -and $home1.SelectedItem.Id -eq 'claude:claude-opus-5-6') "$asked $(Prop 'ai.brain') $($home1.SelectedItem.Id)"
  Pick $sh.Home.Drama.Box 'cards'; Settle; Check 'the drama manager: saved, and shown in Settings' ((Prop 'ai.drama') -eq 'cards' -and $sh.Settings.DramaBox.SelectedItem.Id -eq 'cards') (Prop 'ai.drama')
  $gb = $sh.Home.Voice('grace').Box; $tb = $sh.Settings.VoiceBox('trip')
  Pick $gb 'none:'; Settle; Check 'one voice at a time: Grace silent, Trip as before' ((Prop 'ai.speaker.grace') -eq 'none:' -and (Prop 'ai.speaker.trip') -eq $m.Set.SpeakerTrip -and $sh.Settings.VoiceBox('grace').SelectedItem.Id -eq 'none:') "$(Prop 'ai.speaker.grace') $(Prop 'ai.speaker.trip')"
  $script:asked = $false; $tm = New-Object Windows.Threading.DispatcherTimer; $tm.Interval = [TimeSpan]::FromMilliseconds(200); Pick $tb 'none:'; Settle; $was = Prop 'ai.speaker.trip'
  $tm.add_Tick({ foreach ($x in @([Windows.Application]::Current.Windows)) { if ($x.Title -eq 'ElevenLabs key') { $script:asked = $true; $x.Close() } } }); $tm.Start()
  Pick $tb @($tb.Items | Where-Object Id -like 'elevenlabs:*')[0].Id; Pump 1500; Settle; $tm.Stop()
  Check 'ElevenLabs without a key asks for it; cancelled, nothing changes' ($asked -and (Prop 'ai.speaker.trip') -eq $was) "$asked $(Prop 'ai.speaker.trip')"
  $m.Set.Mode = 'Classic'; $m.Save(); Pump 100; Check 'hidden in Classic' (-not $home1.IsVisible -and -not $gb.IsVisible -and -not $sh.Home.StoryBox.IsVisible)
  $m.ResetDefaults(); Settle; Check 'reset: Claude Opus for both, Marlowe and Teddy, ask' ((Prop 'ai.brain') -eq 'claude' -and (Prop 'ai.claude.model') -eq 'claude-opus-5-6' -and (Prop 'ai.drama') -eq 'same' -and (Prop 'ai.speaker.grace') -eq 'breeze:marlowe' -and (Prop 'ai.speaker.trip') -eq 'breeze:teddy' -and (Prop 'ai.standin') -eq 'ask')

  # the page after PLAY: the realistic voices are not installed here
  Set-Content "$fake\util\mod\facade\ModScene.class" 'x'; Set-Content "$llm\facadellm\scene.py" 'x'; [IO.File]::WriteAllText("$llm\data\slots.json", (ConvertTo-Json @{ grace = @(1); trip = @(1); soundsDir = "$game\Sounds" })); Mode $game 'normal'
  $m.Refresh(); Pump 200; Settle; $m.Play($false); Pump 100
  Check 'PLAY leads to the question' ($m.Phase -eq 'Blocked' -and $m.Asks.Count -eq 1 -and $m.Asks[0].Part -eq 'voices' -and $sh.Launch.IsVisible) "$($m.Phase) $($m.Asks.Count) $($m.Ready.Text)"
  $o = @($m.Asks[0].Offers | Where-Object Label -eq 'Subtitles only')[0]; $m.Choose($m.Asks[0], $o); for ($k = 0; $k -lt 200 -and $m.Phase -eq 'Blocked'; $k++) { Pump 50 }
  Check 'one click: saved, and the evening goes on' ($m.Phase -in 'Launching', 'Playing' -and (Prop 'ai.speaker.grace') -eq 'none:' -and (Prop 'ai.speaker.trip') -eq 'none:') "$($m.Phase) $(Prop 'ai.speaker.trip')"
  $m.Cancel(); for ($k = 0; $k -lt 200 -and $m.Phase -ne 'Idle'; $k++) { Pump 50 }; [void](New-Object "$NS.GameProcs" $P).KillLeftovers(); $m.Dismiss(); Settle
  Mode $tools 'limit'; $m.Play($false); for ($k = 0; $k -lt 200 -and $m.Phase -ne 'Blocked'; $k++) { Pump 50 }
  Check 'a used-up plan is found out by PLAY itself' ($m.Phase -eq 'Blocked' -and $m.Asks[0].Part -eq 'writer' -and $m.Asks[0].Why -match 'limit') "$($m.Phase) $($m.Asks.Count)"
  $m.Dismiss(); Settle; Check 'Back: nothing was changed' ($m.Phase -eq 'Idle' -and (Prop 'ai.brain') -eq 'claude')
  $w.Close()
  }

  if ($Part -eq 'scripts') {
  Write-Host '--- the player''s own prompts'
  $pd = "$llm\prompts"; New-Item -ItemType Directory -Force $pd | Out-Null; $sd = "$fake\util\mod\scripts"
  foreach ($n in 'lean_system.md', 'lean_local.md', 'drama_system.md') { Copy-Item (Join-Path $root "src\llm\prompts\$n") $pd }
  $hash = @(Get-ChildItem $pd | Get-FileHash | ForEach-Object Hash) -join ''
  $PR = [type]"$NS.Prompts"; $SB = [type]"$NS.ScriptBook"; $SC = [type]"$NS.Script"; $U = [Text.Encoding]::UTF8
  function Text8($f) { [IO.File]::ReadAllText($f, $U) }
  $strong = $PR::Read("$pd\lean_system.md"); $ids = @($strong | ForEach-Object Id)
  Check 'the prompt is cut into its parts' (($ids -join ' ') -eq 'setting trip grace past tonight rules wishes format' -and $strong[4].Fixed -and -not $strong[1].Fixed -and $strong[1].Text -match '^TRIP, 31' -and $strong[1].Title -eq 'Trip') ($ids -join ' ')
  $whole = (Text8 "$pd\lean_system.md") -replace "`r`n", "`n" -replace '(?m)^\[\[.*\]\]\n', ''; $pos = 0; $ok = $true; foreach ($x in $strong) { $i = $whole.IndexOf($x.Text, $pos, [StringComparison]::Ordinal); if ($i -lt 0) { $ok = $false } else { $pos = $i + $x.Text.Length } }
  Check 'nothing of the prompt is missing between the parts' ($ok -and ($whole.Length - ($strong | ForEach-Object { $_.Text.Length } | Measure-Object -Sum).Sum) -lt 20)
  $b = New-Object "$NS.ScriptBook" $P; Check 'without own scripts there is only the default' ($b.All.Count -eq 0 -and $b.Ready -and @($b.Options('')).Count -eq 1 -and -not (Test-Path $sd))
  $trip = $b.Part('trip', $false); $tonight = $b.Part('tonight', $false)
  $s = $b.Create("M$([char]0xfc)de Gr$([char]0xfc)$([char]0xdf)e & 'Fun' / 1", $null); $f = "$sd\muede-gruesse-fun-1.json"
  Check 'a name with umlauts, quotes and slashes gets a simple file name' ($s.Slug -eq 'muede-gruesse-fun-1' -and (Test-Path $f)) $s.Slug
  foreach ($c in @('...', 'script'), @('CON', 'script-con'), @("$([char]0x65e5)$([char]0x672c)", 'script'), @("$([char]0xc9)t$([char]0xe9) noir", 'ete-noir'), @(('ab ' * 40), $null)) { $g = $SB::Slug($c[0]); Check "slug of '$($c[0].Substring(0, [Math]::Min(9, $c[0].Length)))'" ($g -match '^[a-z0-9-]{1,40}$' -and ($null -eq $c[1] -or $g -eq $c[1])) $g }
  $mine = "TRIP says `"hi`" \ and`r`n`r`n`tthen: $([char]0x201e)na ja$([char]0x201c), caf$([char]0xe9) $([char]::ConvertFromUtf32(0x1F384))`r`n`r`n"
  $b.Write($s, $trip, $mine); Check 'typed text waits for the hand to rest' ($b.Waiting -and (Text8 $f) -notmatch 'then'); $b.Reload(); Check 'and is not lost when the scripts are read again meanwhile' ($SB::Text($s, $trip) -match 'then' -and $b.All[0] -eq $s)
  Check 'then it is written' ($b.Flush() -and -not $b.Waiting)
  $j = (Text8 $f) | ConvertFrom-Json; $want = ($mine -replace "`r`n", "`n").TrimEnd()
  Check 'any JSON reader gets the same text: quotes, backslash, tab, umlauts, one kind of line end' ($j.parts.trip -ceq $want -and $j.name -ceq $s.Name) $j.parts.trip
  $py = Get-Command python -ErrorAction SilentlyContinue
  if ($py) { $o = & $py.Source -c "import json,sys;d=json.load(open(sys.argv[1],encoding='utf-8'));print(sorted(d['parts']),len(d['parts']['trip']),'\r' in d['parts']['trip'])" $f; Check 'Python reads it too' ($o -eq "['trip'] $($want.Length - 1) False" -or $o -eq "['trip'] $($want.Length) False") $o }
  $n = New-Object "$NS.ScriptBook" $P; Check 'and so does the next start' ($n.All.Count -eq 1 -and $SB::Text($n.All[0], $trip) -ceq $want -and $n.All[0].Name -ceq $s.Name)
  $b.Write($s, $trip, ($trip.Text -replace "`n", "`r`n") + "`r`n"); [void]$b.Flush(); Check 'the default text again: nothing is stored for it' (-not $SB::Changed($s, 'trip') -and @(((Text8 $f) | ConvertFrom-Json).parts.PSObject.Properties).Count -eq 0) (Text8 $f)
  $b.Write($s, $tonight, 'I know everything'); Check 'a fixed part cannot be changed' (-not $b.Waiting -and $SB::Text($s, $tonight) -ceq $tonight.Text)
  $b.Write($null, $trip, 'x'); Check 'nor can the default' (-not $b.Waiting)
  $b.Write($s, $trip, 'x' * 9000); [void]$b.Flush(); Check 'at most 6000 characters' ($SB::Text($s, $trip).Length -eq 6000)
  $b.Write($s, $trip, ''); [void]$b.Flush(); Check 'an emptied text stays empty' ($SB::Changed($s, 'trip') -and $SB::Text($s, $trip) -eq '')
  $b.Write($s, $trip, 'TRIP is a sailor.'); [void]$b.Flush()
  $c = $b.Create($s.Name, $s); Check 'a copy: a name and a file of its own, the same texts' ($c.Name -ceq "$($s.Name) 2" -and $c.Slug -ne $s.Slug -and $SB::Text($c, $trip) -eq 'TRIP is a sailor.' -and (Test-Path "$sd\$($c.Slug).json")) "$($c.Name) $($c.Slug)"
  $b.Write($c, $trip, 'TRIP is a baker.'); [void]$b.Flush(); Check 'and changing it leaves the first one alone' ($SB::Text($s, $trip) -eq 'TRIP is a sailor.')
  Check 'two cannot have the same name, and nobody is called Default' ($b.Rename($c, $s.Name.ToUpper()) -match 'already' -and $b.Rename($c, 'default') -match 'already' -and $b.Rename($c, '  ') -match 'needs a name')
  $old = $c.Slug; Check 'renamed: the settings still find it' ($null -eq $b.Rename($c, "  A`tnew   name ") -and $c.Name -eq 'A new name' -and $c.Slug -eq $old -and $b.Find($old.ToUpper()) -eq $c)
  [IO.File]::WriteAllText("$sd\twin.json", '{"name": "A new name", "parts": {"grace": "GRACE sings.", "later": "kept", "odd": 7}}'); [IO.File]::WriteAllText("$sd\broken.json", '{"name": "Half'); [IO.File]::WriteAllText("$sd\list.json", '[1, 2]'); [IO.File]::WriteAllText("$sd\empty.json", '')
  $b.Reload(); $o = @($b.Options('gone')); $t = @($o | ForEach-Object Title)
  Check 'two files with the same name can be told apart' (@($t | Where-Object { $_ -like 'A new name*' }).Count -eq 2 -and @($t | Select-Object -Unique).Count -eq $t.Count) ($t -join ' | ')
  Check 'broken files are shown as broken, a missing one as missing' (@($o | Where-Object Note -match 'cannot be read').Count -eq 3 -and $o[-1].Id -eq 'gone' -and $o[-1].Note -match 'not there any more' -and $b.Find('broken').Broken) ($o | Out-String)
  $x = $b.Find('broken'); $b.Write($x, $trip, 'new'); [void]$b.Flush(); Check 'a broken file is left alone' ((Text8 "$sd\broken.json") -eq '{"name": "Half' -and $SB::Text($x, $trip) -ceq $trip.Text)
  $x = $b.Find('twin'); $b.Write($x, $trip, 'TRIP hums.'); [void]$b.Flush(); $j = (Text8 "$sd\twin.json") | ConvertFrom-Json; Check 'parts of a later version are kept' ($j.parts.later -eq 'kept' -and $j.parts.grace -eq 'GRACE sings.' -and $j.parts.trip -eq 'TRIP hums.')
  $lock = [IO.File]::Open("$sd\twin.json", 'Open', 'Read', 'None'); $b.Write($x, $trip, 'TRIP whistles.'); $r = $b.Flush(); $lock.Close()
  Check 'a locked file: said, kept in memory, written the next time' (-not $r -and $b.Waiting -and $b.Error -match 'could not be saved yet' -and $b.Flush() -and $b.Error -eq '' -and ((Text8 "$sd\twin.json") | ConvertFrom-Json).parts.trip -eq 'TRIP whistles.') $b.Error
  Check 'deleted: the file is gone, the others stay' ($null -eq $b.Delete($x) -and -not (Test-Path "$sd\twin.json") -and $null -eq $b.Find('twin') -and (Test-Path $f) -and @(Get-ChildItem $sd -Filter *.tmp).Count -eq 0)
  Check 'the defaults were never written' ((@(Get-ChildItem $pd | Get-FileHash | ForEach-Object Hash) -join '') -eq $hash)
  $s.Broken = $false; $set = Settings 'Remaster'; $set.Script = $s.Slug; $set.Write('claude:claude-opus-5-6'); $ST = [type]"$NS.SentText"
  $v = $ST::Preview($b, $set, $null); $w = @($v.WriterBlocks | ForEach-Object Id)
  Check 'a preview of tonight: own text, story kept secret, empty wishes left out, then what comes during the evening' (($w -join ' ') -eq 'setting trip grace past tonight rules format script now facts idea' -and $v.WriterBlocks[1].Text -eq 'TRIP is a sailor.' -and $v.WriterBlocks[4].Later -and @($v.DramaBlocks | Where-Object Id -eq 'trip').Count -eq 1) "$($w -join ' ') / $($v.WriterBlocks[1].Text) / $($v.WriterBlocks[4].Later) / $(@($v.DramaBlocks | ForEach-Object Id) -join ' ')"
  $set.Write('local:fake:7b'); $v = $ST::Preview($b, $set, $null); Check 'for a model on this PC its own rules' (@($v.WriterBlocks | Where-Object Id -eq 'rules_local').Count -eq 1 -and @($v.WriterBlocks | Where-Object Id -eq 'rules').Count -eq 0)
  Check 'no evening yet: nothing to show' ($null -eq $ST::Last($P))
  New-Item -ItemType Directory -Force "$fake\logs" | Out-Null; [IO.File]::WriteAllText("$fake\logs\last_context.json", '{"when": "2026-12-23 13:05", "title": "One New Message", "writer": {"name": "Claude Opus 5.6", "blocks": [{"id": "trip", "title": "Trip", "text": "TRIP, 31.\n"}, {"id": "idea", "title": "Idea", "text": ""}]}, "drama": {"name": "", "blocks": []}}')
  $v = $ST::Last($P); Check 'the last evening' ($v.Title -eq 'One New Message' -and $v.WriterBlocks.Count -eq 1 -and $v.Copy($false) -eq "[Trip]`r`nTRIP, 31.") ($v.Copy($false))
  [IO.File]::WriteAllText("$fake\logs\last_context.json", '{"when": "20'); Check 'half a file is no evening' ($null -eq $ST::Last($P))
  }

  if ($Part -eq 'editor') {
  Write-Host '--- the window: settings and the editor'
  $pd = "$llm\prompts"; New-Item -ItemType Directory -Force $pd | Out-Null; $sd = "$fake\util\mod\scripts"; foreach ($n in 'lean_system.md', 'lean_local.md', 'drama_system.md') { Copy-Item (Join-Path $root "src\llm\prompts\$n") $pd }
  Add-Type -AssemblyName PresentationFramework
  [void](New-Object Windows.Application); [Windows.Application]::Current.ShutdownMode = 'OnExplicitShutdown'; ([type]"$NS.MainWindow")::LoadTheme([Windows.Application]::Current)
  $m = New-Object "$NS.AppModel" $P; $m.Set.Mode = 'Remaster'; $m.Set.Brain = 'claude'; $m.Set.Url = "http://localhost:$port"
  $sh = New-Object "$NS.Shell" $m; $w = New-Object Windows.Window; $w.Content = $sh; $w.Left = -5000; $w.Top = -5000; $w.Width = 1080; $w.Height = 760; $w.ShowInTaskbar = $false; $w.ShowActivated = $false; [void]([type]"$NS.Unseen")::Prepare($w); $w.Show(); [Windows.Application]::Current.MainWindow = $w
  function Pump([int]$ms) { $until = (Get-Date).AddMilliseconds($ms); do { $w.Dispatcher.Invoke([Action] { }, 'ApplicationIdle'); Start-Sleep -Milliseconds 20 } while ((Get-Date) -lt $until) }
  function Prop($k) { ([type]"$NS.PropsFile")::Load($props).Get($k, '') }
  function Click($b) { $b.RaiseEvent((New-Object Windows.RoutedEventArgs ([Windows.Controls.Primitives.ButtonBase]::ClickEvent))); Pump 60 }
  function Stored($slug, $part) { $x = ([type]"$NS.ScriptBook")::Read("$sd\$slug.json"); if ($x.Parts.ContainsKey($part)) { $x.Parts[$part] } else { $null } }
  $m.Save(); $SP = $sh.Settings; $E = $SP.Scripts
  $sh.Show('settings:evening'); Pump 100; $SP.Seg('Mood').Press('funny'); $SP.Seg('The front door').Press('0'); Pump 50
  Check 'a choice is saved at once' ((Prop 'ai.opt.mood') -eq 'funny' -and (Prop 'ai.opt.door') -eq '0' -and $SP.Opened -eq 'evening')
  Check 'Back to default is offered, and only for this category' ($SP.BackButton.IsVisible); $SP.Open('picture'); Pump 50; Check 'not where nothing was changed' (-not $SP.BackButton.IsVisible)
  $m.Set.Volume = 40; $SP.Open('evening'); Pump 50; Click $SP.BackButton; Check 'it puts this category back and nothing else' ((Prop 'ai.opt.mood') -eq '' -and (Prop 'ai.opt.door') -eq '20' -and (Prop 'ai.tts.volume') -eq '40' -and -not $SP.BackButton.IsVisible) "$(Prop 'ai.opt.door') $(Prop 'ai.tts.volume')"

  $sh.Show('home'); Pump 50; Click $sh.Home.Script.EditButton; Check 'Edit on the first page opens the editor' ($sh.Page -eq 'settings' -and $SP.Opened -eq 'characters' -and $E.IsVisible)
  $def = $E.Text.Text; Check 'the default is shown and cannot be changed' ($E.Text.IsReadOnly -and $def -match '^TRIP, 31' -and $E.OfferBox.IsVisible)
  $E.Text.Select(8, 0); $ev = New-Object Windows.Input.TextCompositionEventArgs ([Windows.Input.Keyboard]::PrimaryDevice), (New-Object Windows.Input.TextComposition ([Windows.Input.InputManager]::Current), $E.Text, 'X'); $ev.RoutedEvent = [Windows.UIElement]::PreviewTextInputEvent; $E.Text.RaiseEvent($ev); Pump 50
  Check 'typing in it changes nothing yet' ($E.Text.Text -ceq $def -and -not (Test-Path $sd))
  $E.Mine(); Pump 700; $slug = $m.Set.Script
  Check 'a copy of one''s own, with the letter where it was typed' ($slug -eq 'my-version' -and (Prop 'ai.script') -eq 'my-version' -and $E.Text.Text -ceq $def.Insert(8, 'X') -and -not $E.Text.IsReadOnly -and (Stored $slug 'trip') -ceq $def.Insert(8, 'X')) $E.Text.Text.Substring(0, 30)
  $E.Text.Text = "TRIP, 40.`r`nA baker."; Check 'saved after a short pause' ((Stored $slug 'trip') -ne "TRIP, 40.`nA baker."); Pump 800; Check 'and then really' ((Stored $slug 'trip') -ceq "TRIP, 40.`nA baker.") (Stored $slug 'trip')
  $E.Text.Text = 'TRIP, 41.'; $E.Open('grace'); Check 'another text: the last one is saved first' ((Stored $slug 'trip') -eq 'TRIP, 41.' -and $E.Text.Text -match '^GRACE')
  $E.Text.Text = 'GRACE paints.'; $sh.Show('status'); Check 'another page: saved' ((Stored $slug 'grace') -eq 'GRACE paints.')
  $sh.Show('settings:characters'); Pump 50; $E.Text.Text = 'GRACE paints again.'; $SP.Open('sound'); Check 'another category: saved' ((Stored $slug 'grace') -eq 'GRACE paints again.')
  $SP.Open('characters'); $E.Open('trip'); Pump 50; Click $E.Undo; Check 'Back to default for one text' ($E.Text.Text -ceq $def -and $E.Undo.Content -eq 'Bring my text back'); Click $E.Undo; Pump 700; Check 'and back again' ($E.Text.Text -eq 'TRIP, 41.' -and (Stored $slug 'trip') -eq 'TRIP, 41.')
  Click $E.Undo; Pump 700; Check 'the default is not stored' ($null -eq (Stored $slug 'trip') -and (Stored $slug 'grace') -eq 'GRACE paints again.')
  $E.Text.Text = 'TRIP waits.  '; $E.Text.CaretIndex = 13; $m.Book.Flush(); $m.Book.Reload(); $m.Raise(); Pump 50; Check 'the regular checks do not touch what is being typed' ($E.Text.Text -ceq 'TRIP waits.  ' -and $E.Text.CaretIndex -eq 13) "'$($E.Text.Text)' $($E.Text.CaretIndex)"
  $E.Open('rules'); $m.Set.Write('local:fake:7b'); $E.Update(); Check 'a model on this PC has rules of its own' ($E.Text.Text -match '^HOW THEY TALK'); $m.Set.Write('claude:claude-opus-5-6'); $E.Update(); Check 'and Claude the longer ones' ($E.Text.Text -match '^HOW TO WRITE THEM')
  $E.Open('format'); Check 'a fixed text can only be read, without an offer' ($E.Text.IsReadOnly -and -not $E.OfferBox.IsVisible -and $E.Text.Text.Length -gt 50)
  Check 'renaming: no two with the same name' ($E.Rename('Default') -match 'already' -and $E.Rename('Christmas') -eq '' -and $E.Which.SelectedItem.Title -eq 'Christmas' -and $m.Set.Script -eq $slug)
  $E.New(); Pump 50; Check 'New: a copy of the chosen one' ($m.Set.Script -eq 'christmas-2' -and (Stored 'christmas-2' 'grace') -eq 'GRACE paints again.') $m.Set.Script
  $E.View.Press('gets'); Pump 50; Check 'what the model gets, before the first evening' ($E.Shown -match "^setting`ntrip`ngrace" -and $E.Shown -match "script`nnow`nfacts`nidea$" -and -not $E.Time.IsVisible) ($E.Shown -replace "`n", ' ')
  New-Item -ItemType Directory -Force "$fake\logs" | Out-Null; [IO.File]::WriteAllText("$fake\logs\last_context.json", '{"when": "w", "title": "T", "writer": {"name": "N", "blocks": [{"id": "only", "title": "Only", "text": "text"}]}, "drama": {"name": "", "blocks": []}}'); $E.Update()
  Check 'after an evening it still opens with the next one' ($E.Shown -match '^setting' -and $E.Time.IsVisible); $E.Time.Press('last'); Check 'the last one is a record to read' ($E.Shown -eq 'only'); $E.Whose.Press('drama'); Check 'no drama manager: nothing' ($E.Shown -eq ''); $E.Whose.Press('writer'); $E.Time.Press('tonight'); Check 'and back' ($E.Shown -match '^setting')
  $E.View.Press('edit'); $E.Remove(); Pump 50; Check 'deleted: back to the default' ($m.Set.Script -eq '' -and (Prop 'ai.script') -eq '' -and -not (Test-Path "$sd\christmas-2.json") -and (Test-Path "$sd\$slug.json"))
  $m.Set.Script = $slug; $m.Save(); $m.ResetDefaults(); Pump 50; Check 'Reset everything: the default is chosen, the scripts stay' ($m.Set.Script -eq '' -and (Test-Path "$sd\$slug.json") -and $m.Book.Find($slug))
  $sh.Show('home'); Pump 50; $st = $sh.Home.Story; $st.Box.SelectedItem = @($st.Box.Items | Where-Object Id -eq 'idea')[0]; Pump 50; $st.IdeaBox.Text = 'They have a dog.'; Pump 700
  Check 'an idea for tonight' ($st.IdeaBox.IsVisible -and (Prop 'ai.story') -eq 'fresh' -and (Prop 'ai.story.idea') -eq 'They have a dog.'); $st.Box.SelectedItem = @($st.Box.Items | Where-Object Id -eq 'random')[0]; Pump 50; Check 'another story: the field goes' (-not $st.IdeaBox.IsVisible -and (Prop 'ai.story.idea') -eq '')
  $sh.Home.Script.Box.SelectedItem = @($sh.Home.Script.Box.Items | Where-Object Id -eq $slug)[0]; Pump 50; Check 'the script can be chosen on the first page' ((Prop 'ai.script') -eq $slug)
  $w.Close()
  }

  if ($Part -eq 'repairs') {
  Write-Host '--- repairs'
  & icacls.exe "$jre\bin\java.exe" /setintegritylevel L | Out-Null
  Copy-Item "$game\animEngineStarter.exe" "$fake\util\mod\FacadeOverlayHelper.exe"; & icacls.exe "$fake\util\mod\FacadeOverlayHelper.exe" /setintegritylevel L | Out-Null
  Check 'sees a Low label' (([type]"$NS.Native")::FileLevel("$jre\bin\java.exe") -eq 0x1000)
  $fx = New-Object "$NS.Fixer" $P; $say = [Action[string]] { }
  Check 'repairs it' ($null -eq $fx.Run('labels', (Settings 'Classic'), $say, [Threading.CancellationToken]::None) -and ([type]"$NS.Native")::FileLevel("$jre\bin\java.exe") -eq 0x2000)
  Check 'repairs the overlay helper too' (([type]"$NS.Native")::FileLevel("$fake\util\mod\FacadeOverlayHelper.exe") -eq 0x2000)
  Remove-Item "$game\textures" -Recurse; $orig = "$Work\orig\util\sources\facade\textures"; New-Item -ItemType Directory -Force $orig | Out-Null; Set-Content "$orig\t.bmp" 'x'
  Add-Content "$fake\util\mod\launcher.properties" "original.dir=$("$Work\orig" -replace '\\','\\')"
  $P2 = New-Object "$NS.Paths" $fake; $fx = New-Object "$NS.Fixer" $P2
  $rep = (New-Object "$NS.Checker" $P2).Run((Settings 'Classic')); $it = $rep.Items | Where-Object Id -eq 'links'
  Check 'missing link found' ($it.State -eq 'Fail' -and $it.Detail -match 'textures') $it.Detail
  $e = $fx.Run('links', (Settings 'Classic'), $say, [Threading.CancellationToken]::None)
  Check 'link reconnected' ($null -eq $e -and (Test-Path "$game\textures\t.bmp")) $e
  $i = $rep.Items | Where-Object Id -eq 'display'; Check 'no large picture: information, nothing blocked' ($i.State -eq 'Info' -and $i.Blocks -eq 'None' -and -not $rep.LargePicture) "$($i.State) $($i.Detail)"
  Set-Content "$game\DINPUT8.dll" 'x'; $i = (New-Object "$NS.Checker" $P2).Run((Settings 'Classic')).Items | Where-Object Id -eq 'display'; Check 'a foreign DINPUT8.dll is not taken for ours' ($i.State -eq 'Info' -and $i.Detail -match 'Another' -and -not $i.FixLabel)
  $dll = Join-Path $root 'build\display\DINPUT8.dll'; if (Test-Path $dll) { Copy-Item $dll "$game\DINPUT8.dll" -Force; $x = (New-Object "$NS.Checker" $P2).Run((Settings 'Classic')); Check 'the display layer is recognised' $x.LargePicture }
  Remove-Item "$game\DINPUT8.dll"
  Remove-Item "$fake\util\mod\FacadeOverlayHelper.exe"; $rep = (New-Object "$NS.Checker" $P2).Run((Settings 'Classic')); Check 'a missing overlay helper is noticed' (($rep.Items | Where-Object Id -eq 'overlay').State -eq 'Warn')
  }
  # ------------------------------------------------------------------ the window, for the parts below
  function Window_ {
    Add-Type -AssemblyName PresentationFramework
    [void](New-Object Windows.Application); [Windows.Application]::Current.ShutdownMode = 'OnExplicitShutdown'; ([type]"$NS.MainWindow")::LoadTheme([Windows.Application]::Current)
    $script:m = New-Object "$NS.AppModel" $P; $m.Set.Mode = 'Remaster'; $m.Set.Brain = 'claude'; $m.Set.Url = "http://localhost:$port"
    $script:sh = New-Object "$NS.Shell" $m; $script:w = New-Object Windows.Window; $w.Content = $sh; $w.Left = -5000; $w.Top = -5000; $w.Width = 1080; $w.Height = 760; $w.ShowInTaskbar = $false; $w.ShowActivated = $false; [void]([type]"$NS.Unseen")::Prepare($w); $w.Show(); [Windows.Application]::Current.MainWindow = $w
  }
  function Pump_([int]$ms) { $until = (Get-Date).AddMilliseconds($ms); do { $w.Dispatcher.Invoke([Action] { }, 'ApplicationIdle'); Start-Sleep -Milliseconds 15 } while ((Get-Date) -lt $until) }
  function Until([scriptblock]$ok, [int]$s = 150) { $end = (Get-Date).AddSeconds($s); while (-not (& $ok) -and (Get-Date) -lt $end) { Pump_ 60 }; [bool](& $ok) }
  function Click_($b) { $b.RaiseEvent((New-Object Windows.RoutedEventArgs ([Windows.Controls.Primitives.ButtonBase]::ClickEvent))) }
  function Prop_($k) { ([type]"$NS.PropsFile")::Load($props).Get($k, '') }
  # A window that waits for an answer blocks everything but timers: each step runs when the one before it has returned $true. Closed by force after some time.
  function Drive([string]$title, [scriptblock[]]$steps) {
    $script:step = 0; $script:asked = 0; $script:notes = @(); $script:driveSteps = $steps; $script:driveTitle = $title; $script:driveEnd = (Get-Date).AddSeconds(200)
    $script:tm = New-Object Windows.Threading.DispatcherTimer; $tm.Interval = [TimeSpan]::FromMilliseconds(70)
    $tm.add_Tick({
      foreach ($x in @([Windows.Application]::Current.Windows)) {
        if ($x.Title -ne $driveTitle) { continue }
        $script:asked++; if ((Get-Date) -gt $driveEnd) { $script:notes += "stuck at step $step"; $x.Close(); return }
        if ($step -lt $driveSteps.Count) { try { if (& $driveSteps[$step] $x.Content) { $script:step++ } } catch { $script:notes += "step ${step}: $_"; $script:step = 99; $x.Close() } }
      }
    }); $tm.Start()
  }
  function Drove { $tm.Stop(); $step -eq $driveSteps.Count -and $notes.Count -eq 0 }
  function AsInstalled { New-Item -ItemType Directory -Force "$fake\util\setup" | Out-Null; Copy-Item "$tools\claude.exe" "$fake\util\setup\setup.exe" -Force; Brings @('picture', 'ai', 'breeze', 'qwen', 'kokoro') }
  function Brings($offers, [string[]]$parts = @('ai')) { $o = @{ parts = $parts; units = @{} }; if ($null -ne $offers) { $o.offers = $offers }; [IO.File]::WriteAllText("$fake\util\setup\installed.json", (ConvertTo-Json $o)) }      # $null: an installer from before the list
  function Texts($o) { if ($o -is [Windows.Controls.TextBlock] -and $o.IsVisible) { $o.Text }; for ($i = 0; $i -lt [Windows.Media.VisualTreeHelper]::GetChildrenCount($o); $i++) { Texts ([Windows.Media.VisualTreeHelper]::GetChild($o, $i)) } }

  if ($Part -eq 'keys') {
  Write-Host '--- a key: every way it can fail, in plain words'
  $C = [type]"$NS.Cloud"; $E = [type]"$NS.Eleven"; $pyd = "$llm\venv\Scripts"; $keyf = "$Work\keys\deepseek.key"; $SK = 'sk-' + 'not-a-key-0123456789'
  AsInstalled; Copy-Item "$tools\claude.exe" "$pyd\python.exe" -Force; New-Item -ItemType Directory -Force "$Work\keys" | Out-Null; Set-Content $keyf 'x'
  $C::LimitMs = 60000       # generous: the PC may be busy
  Mode $pyd 'ok'; $x = $C::Check($P, $none); Check 'a stored key that works' ($null -eq $x) "$($x.Fault) $($x.Text)"
  $want = [ordered]@{ bad = @('Credit', 'no credit left. Add some at platform'); refused = @('Refused', 'does not accept the stored key. .*shown there only once'); offline = @('Offline', 'could not be reached. Is this PC online|not connected to the internet'); unsafe = @('Offline', 'is not safe \(a virus scanner'); crash = @('Helper', 'does not start. The repair'); none = @('Lost', 'cannot be read any more. Windows encrypted it') }
  foreach ($k in $want.Keys) { Mode $pyd $k; $x = $C::Check($P, $none); Check "$k is said plainly" ("$($x.Fault)" -eq $want[$k][0] -and $x.Text -match $want[$k][1]) "$($x.Fault) $($x.Text)" }
  $C::LimitMs = 9000
  Mode $pyd 'slow'; $x = $C::Check($P, $none); Check 'DeepSeek does not answer' ("$($x.Fault)" -eq 'Slow' -and $x.Text -match '^DeepSeek did not answer in time') $x.Text
  Mode $pyd 'stuck'; $x = $C::Check($P, $none); Check 'the computer is too busy to start the helper' ("$($x.Fault)" -eq 'Slow' -and $x.Text -match 'did not start in time. This computer is very busy') $x.Text
  $C::LimitMs = 60000
  Check 'a busy computer gets more than a minute' ((Get-Content (Join-Path $root 'src\launcher\Cloud.cs') -Raw) -match 'LimitMs = (\d+)' -and [int]$Matches[1] -ge 60000)
  for ($k = 0; $k -lt 80; $k++) { try { Set-Content "$pyd\python.exe" 'x'; break } catch { Start-Sleep -Milliseconds 250 } }      # the one that was just ended may still hold its file
  $x = $C::Check($P, $none); Check 'a damaged Python' ("$($x.Fault)" -eq 'Helper' -and $x.Text -match 'does not start') $x.Text
  Copy-Item "$tools\claude.exe" "$pyd\python.exe" -Force; Mode $pyd 'ok'; Remove-Item "$llm\facadellm\cloud.py"; $x = $C::Check($P, $none); Check 'a file of the helper is missing' ("$($x.Fault)" -eq 'Helper' -and $x.Text -match 'is not complete. The repair puts it right') $x.Text
  function Deep { $s = Settings 'Remaster'; $s.Brain = 'deepseek'; $s.SpeakerGrace = $s.SpeakerTrip = 'none:'; $s }
  $i = (New-Object "$NS.Checker" $P).Run((Deep)).Items | Where-Object Id -eq 'helper'; Check 'the checklist says so and offers the repair, with its size' ($i.State -eq 'Fail' -and $i.FixLabel -eq 'Repair (up to 40 MB)' -and $i.Detail -match 'talks to DeepSeek') "$($i.State) $($i.Detail)"
  $i = (New-Object "$NS.Checker" $P).Run((Settings 'Remaster')).Items | Where-Object Id -eq 'helper'; Check 'but only when DeepSeek is needed' ($i.State -eq 'Ok') "$($i.State) $($i.Detail)"
  $r = (New-Object "$NS.LaunchFlow" $P, (Deep)).Run($none); $t = $r.Troubles[0]; Check 'PLAY: the button repairs the helper, not the key' ($r.Code -eq 'choose' -and $t.FixId -eq 'helper' -and $t.FixLabel -eq 'Repair (up to 40 MB)' -and $t.Why -match 'not complete') "$($r.Code) $($t.FixId) $($t.Why)"
  Set-Content "$llm\facadellm\cloud.py" 'x'; Mode $pyd 'offline'; $t = (New-Object "$NS.LaunchFlow" $P, (Deep)).Run($none).Troubles[0]; Check 'PLAY without internet: nobody is told to change the key' ($null -eq $t.FixId -and $t.Why -match 'reached|not connected') "$($t.FixId) $($t.Why)"
  Mode $pyd 'refused'; $t = (New-Object "$NS.LaunchFlow" $P, (Deep)).Run($none).Troubles[0]; Check 'PLAY with a refused key: change it' ($t.FixId -eq 'cloud' -and $t.FixLabel -eq 'Change key' -and $t.Why -match 'does not accept the stored key') "$($t.FixId) $($t.Why)"
  foreach ($x in @("  $SK`r`n", $SK), @("DEEPSEEK_API_KEY=`"$SK`"", $SK), @("Bearer $SK", $SK), @("'abc-def-12345'", 'abc-def-12345'), @("$([char]0xfeff)$SK", $SK)) { $alone = ([type]"$NS.KeyPanel")::Clean($x[0]); Check "copied along with it: $($x[0].Trim() -replace '[^ -~]', '?')" ($alone -ceq $x[1]) $alone }

  Write-Host '--- the window for a key'
  Window_; Remove-Item $keyf; Mode $pyd 'refused'; Remove-Item "$pyd\fake-*.txt" -Exclude 'fake-mode.txt'
  $m.Set.Brain = 'claude'; $m.Set.SpeakerGrace = $m.Set.SpeakerTrip = 'none:'; $m.Save()
  Drive 'DeepSeek key' @(
    { param($k) $script:first = "$($k.Ok.IsEnabled) $($k.Forget.IsVisible)"; $k.Field.Password = 'tiny'; $k.Try(); $script:form = $k.Message; $k.Field.Password = $SK; $k.Try(); $script:while = "$($k.Working) $($k.Ok.IsEnabled) $($k.Message)"; $true },
    { param($k) if ($k.Working) { return $false }; $script:m1 = "$($k.Message) | $($k.Field.Password -ceq $SK) $($k.Field.IsEnabled) $($k.Anyway.IsVisible) $($k.Mend.IsVisible)"; Mode $pyd 'offline'; $k.Try(); $true },
    { param($k) if ($k.Working) { return $false }; $script:m2 = "$($k.Message) | $($k.Field.Password -ceq $SK) $($k.Anyway.IsVisible) $(Test-Path $keyf)"; Mode $pyd 'ok'; Remove-Item "$llm\facadellm\cloud.py"; $k.Try(); $true },
    { param($k) if ($k.Working) { return $false }; $script:m3 = "$($k.Message) | $($k.Mend.IsVisible)"; Mode "$fake\util\setup" 'broken'; Click_ $k.Mend; $true },
    { param($k) if ($k.Working) { return $false }; $script:m4 = "$($k.Message) | $($k.Mend.IsVisible) $($k.Field.Password -ceq $SK)"; Mode "$fake\util\setup" 'ok'; Click_ $k.Mend; $true })
  $m.Fix('cloud'); [void](Until { $step -ge 5 -and $m.Fixing.Count -eq 0 }); $ok = Drove
  Check 'the window went through all steps' ($ok) ($notes -join '; ')
  Check 'nothing typed: nothing to store or forget' ($first -eq 'False False') $first
  Check 'something that is no key is not sent' ($form -match 'does not look like a key') $form
  Check 'while it is checked, the window says so' ($while -match '^True False Checking the key with DeepSeek') $while
  Check 'refused: said, and what was typed is still there' ($m1 -match 'does not accept this key.* \| True True False False$') $m1
  Check 'no internet: it can be stored without the check' ($m2 -match '(reached|not connected).* \| True True False$') $m2
  Check 'helper incomplete: the repair is offered in the window' ($m3 -match 'not complete.* \| True$') $m3
  Check 'the repair fails: its reason, and the key is still there' ($m4 -match 'The repair did not work: Not enough room on the disk\. \| True True$') $m4
  Check 'repaired: checked again and stored, encrypted' ((Test-Path $keyf) -and ([type]"$NS.Secret")::Load($keyf) -ceq $SK -and [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($keyf)) -notmatch 'not-a-key') (Test-Path $keyf)
  Check 'the installer mended only the AI helper' (@(Get-Content "$fake\util\setup\fake-calls.txt")[-1] -eq '--silent --accept-licences --repair ai')
  Check 'the key went over the standard input, never over the command line' ((Get-Content "$pyd\fake-stdin.txt") -ceq $SK -and -not (Select-String -LiteralPath "$pyd\fake-calls.txt" -Pattern $SK -SimpleMatch -Quiet))
  Check 'no error is left on the page' (-not $m.FixErrors.ContainsKey('cloud'))

  $N = 'sk-' + 'another-that-is-none-1'; Mode $pyd 'bad'
  Drive 'DeepSeek key' @({ param($k) $script:o = "$($k.Ok.Content) $($k.Forget.IsVisible) $($k.Field.Password.Length)"; $k.Field.Password = "key: $N"; $k.Try(); $true }, { param($k) if ($k.Working) { return $false }; $script:m1 = $k.Message; Click_ $k.Anyway; $true })
  $m.Fix('cloud'); [void](Until { $step -ge 2 -and $m.Fixing.Count -eq 0 }); $ok = Drove
  Check 'replace a key; the old one is not shown' ($ok -and $o -eq 'Replace key True 0') "$o $($notes -join '; ')"
  Check 'no credit left: said, and stored on wish' ($m1 -match 'The key is right, but the DeepSeek account has no credit left' -and ([type]"$NS.Secret")::Load($keyf) -ceq $N) $m1
  $env:DEEPSEEK_API_KEY = 'from-elsewhere'; Drive 'DeepSeek key' @({ param($k) $script:o = (Texts $k) -join ' '; Click_ $k.Forget; $true }); $m.Fix('cloud'); [void](Until { $step -ge 1 -and $m.Fixing.Count -eq 0 }); $ok = Drove; $env:DEEPSEEK_API_KEY = $null
  Check 'forget a key; one in the environment is mentioned' ($ok -and -not (Test-Path $keyf) -and $o -match 'environment variable DEEPSEEK_API_KEY') $o
  Mode $pyd 'slow'; $sw = [Diagnostics.Stopwatch]::StartNew(); Drive 'DeepSeek key' @({ param($k) $k.Field.Password = $SK; $k.Try(); $true }, { param($k) if (-not $k.Working) { return $false }; Click_ $k.No; $true }); $m.Fix('cloud'); [void](Until { $step -ge 2 -and $m.Fixing.Count -eq 0 }); $ok = Drove
  Check 'Cancel while it is checked: closed at once, nothing stored' ($ok -and $sw.Elapsed.TotalSeconds -lt 10 -and -not (Test-Path $keyf)) $sw.Elapsed
  function Asking { @(Get-Process python -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq "$pyd\python.exe" }).Count }
  Drive 'DeepSeek key' @({ param($k) $script:k1 = $k; $k.Field.Password = $SK; $k.Try(); $true }, { param($k) if (-not (Asking)) { return $false }; [Windows.Window]::GetWindow($k).Close(); $true }); $m.Fix('cloud'); [void](Until { $step -ge 2 -and $m.Fixing.Count -eq 0 }); $ok = Drove; $gone = Until { (Asking) -eq 0 -and -not $k1.Working } 10
  Check 'closed with the X while it is checked: the check is stopped, nothing is stored later' ($ok -and $gone -and -not (Test-Path $keyf)) "$ok $gone"
  Mode $pyd 'ok'; Drive 'DeepSeek key' @({ param($k) $k.Field.Password = $SK; $k.Try(); $true }); $box = $sh.Home.Writer.Box; $box.SelectedItem = @($box.Items | Where-Object Id -eq 'deepseek:deepseek-flash')[0]; [void](Until { $step -ge 1 -and $m.Fixing.Count -eq 0 }); $ok = Drove; Pump_ 200
  Check 'DeepSeek chosen in the menu: asked, stored, and the choice stays' ($ok -and (Prop_ 'ai.brain') -eq 'deepseek' -and (Test-Path $keyf)) (Prop_ 'ai.brain')

  $srv = Start-Process "$tools\el\eleven.exe" -ArgumentList ($port + 1) -WindowStyle Hidden -PassThru; Start-Sleep -Milliseconds 700; $live = $E::Address; $E::Address = 'http://127.0.0.1:9'
  Drive 'ElevenLabs key' @({ param($k) $k.Field.Password = 'full-key-0000001'; $k.Try(); $true }, { param($k) if ($k.Working) { return $false }; $script:m1 = "$($k.Message) | $($k.Field.Password.Length) $($k.Anyway.IsVisible)"; $E::Address = $live; $k.Field.Password = 'wrong-key-000001'; $k.Try(); $true },
    { param($k) if ($k.Working) { return $false }; $script:m2 = "$($k.Message) | $($k.Field.Password.Length) $($k.Anyway.IsVisible)"; $k.Field.Password = 'full-key-0000001'; $k.Try(); $true })
  $m.Fix('eleven'); [void](Until { $step -ge 3 -and $m.Fixing.Count -eq 0 }); $ok = Drove
  Check 'ElevenLabs offline: said, kept, may be stored anyway' ($m1 -match '^(ElevenLabs could not be reached. Is this PC online|This PC is not connected).* \| 16 True$') "$m1 $($notes -join '; ')"
  Check 'ElevenLabs refuses: said and kept' ($m2 -match '^ElevenLabs does not accept this key.* \| 16 False$') $m2
  Check 'then the right one is stored, and the credits are known at once' ($ok -and $E::HasKey() -and $E::Last.Left -eq 9340)
  Set-Content "$Work\keys\elevenlabs.key" 'x'; $E::Stale(); [void]$E::Update($none); Check 'a stored key that Windows cannot decrypt is not called wrong' ($E::Last.Why -match 'cannot be read any more') $E::Last.Why
  $w.Close()

  $py = Get-Command python -ErrorAction SilentlyContinue
  if ($py) {      # the real cloud.py of the AI helper, pointed at this computer
    $L2 = "$Work\real"; New-Item -ItemType Directory -Force "$L2\util\mod\llm\facadellm" | Out-Null; Copy-Item (Join-Path $root 'src\llm\facadellm\__init__.py') "$L2\util\mod\llm\facadellm"
    [IO.File]::WriteAllText("$L2\util\mod\llm\facadellm\cloud.py", ([IO.File]::ReadAllText((Join-Path $root 'src\llm\facadellm\cloud.py')) -replace '(?m)^HOST = .*$', 'HOST = "127.0.0.1"')); & $py.Source -m venv --without-pip "$L2\util\mod\llm\venv"
    $was = $env:LOCALAPPDATA; $env:LOCALAPPDATA = $Work; $P2 = New-Object "$NS.Paths" $L2; $C::LimitMs = 60000
    $x = $C::Texts($P2).Check.Invoke($SK, [Action[string]] { }, $none); $y = $C::Check($P2, $none); $env:LOCALAPPDATA = $was
    Check 'the real cloud.py is asked with the typed key' ("$($x.Fault)" -eq 'Offline' -and $x.Why -match 'DeepSeek could not be reached|not connected') "$($x.Fault) $($x.Text)"
    Check 'and with the stored one' ("$($y.Fault)" -eq 'Lost') "$($y.Fault) $($y.Text)"
  }
  $vpy = Join-Path $root 'util\mod\llm\venv\Scripts\python.exe'
  if (Test-Path $vpy) {
    New-Item -ItemType Directory -Force "$Work\FacadeRemastered" | Out-Null; ([type]"$NS.Secret")::Save("$Work\FacadeRemastered\deepseek.key", $SK); $was = $env:LOCALAPPDATA; $env:LOCALAPPDATA = $Work
    $k = & $vpy -c "import sys;sys.path.insert(0,sys.argv[1]);from facadellm import cloud as c;print(c.load_key())" (Join-Path $root 'src\llm'); $env:LOCALAPPDATA = $was; Check 'the AI helper reads the launcher''s key' ($k -ceq $SK)
  }
  $left = @(Get-ChildItem $fake -Recurse -File | Where-Object { $_.Extension -in '.log', '.json', '.properties' -and (Select-String -LiteralPath $_.FullName -Pattern 'not-a-key|that-is-none|full-key' -Quiet) }); Check 'no key in any log or settings file' ($left.Count -eq 0) ($left -join ', ')
  }

  if ($Part -eq 'voices') {
  Write-Host '--- better voices for an installation'
  $K = [type]"$NS.Kit"; $VP = [type]"$NS.VoicePicker"; $su = Join-Path $root 'src\setup'
  function Gpu_($name, $mb, $drv, $cuda) { $g = New-Object "$NS.GpuInfo"; $g.Name = $name; $g.TotalMB = $mb; $g.FreeMB = $mb; $g.Driver = $drv; $g.Cuda = $cuda; $g }
  $mc = Get-Content "$su\Machine.cs" -Raw; $in = Get-Content "$su\Install.cs" -Raw
  Check 'the same limits as in the installer' ($mc -match 'MinCuda = ([\d.]+)' -and [double]::Parse($Matches[1], [Globalization.CultureInfo]::InvariantCulture) -eq $K::MinCuda -and $mc -match 'MinDriver = (\d+)' -and [int]$Matches[1] -eq $K::MinDriver -and $in -match 'CardMB < (\d+) \? "Needs a graphics card with 6 GB' -and [int]$Matches[1] -eq $K::BreezeMB -and $in -match 'CardMB >= (\d+) && Not\(Qwen' -and [int]$Matches[1] -eq $K::QwenMB)
  $good = Gpu_ 'RTX 5070' 12227 591 12.0
  Check 'a good card can run them' ($K::Not('breeze', $good, $false) -eq '' -and $K::Not('qwen', $good, $false) -eq '')
  Check 'no NVIDIA card' ($K::Not('breeze', $null, $true) -match 'NVIDIA graphics card with 6 GB or more, and this PC has none')
  Check 'a card that did not answer is left to the installer' ($K::Not('breeze', $null, $false) -eq '')
  Check 'an old card, an old driver, a small card' ($K::Not('breeze', (Gpu_ 'GTX 1080' 8192 581 6.1), $false) -match 'GTX 1080 in this PC is too old' -and $K::Not('breeze', (Gpu_ 'RTX 3060' 12288 566 8.6), $false) -match '580 or later from nvidia.com. This PC has 566' -and $K::Not('breeze', (Gpu_ 'RTX 3050' 4096 591 8.6), $false) -match '6 GB or more. The RTX 3050 in this PC has 4 GB' -and $K::Not('qwen', (Gpu_ 'RTX 3050' 4096 591 8.6), $false) -eq '')
  Check 'Kokoro runs everywhere' ($K::Not('kokoro', $null, $true) -eq '')

  $vd = "$llm\voice"; New-Item -ItemType Directory -Force "$vd\models", "$vd\venv\Scripts" | Out-Null; Set-Content "$vd\voice_worker.py" 'x'; Set-Content "$vd\venv\Scripts\python.exe" 'x'; Copy-Item (Join-Path $root 'src\llm\facadellm\tts_neural.py') "$llm\facadellm\tts_neural.py"
  function Have([string[]]$n) { Remove-Item "$vd\models\*"; foreach ($x in $n) { Set-Content "$vd\models\$x" 'x' }; ([type]"$NS.VoiceEngine")::Find($P) }
  $rep = New-Object "$NS.Report"; $rep.Gpu = $good; $s = Settings 'Remaster'; $s.SpeakerGrace = 'kokoro:marlowe'; $s.SpeakerTrip = 'kokoro:teddy'
  function Menu_($who, $v) { $sel = ''; $l = $VP::Choices($who, $s, $rep, $P, $v, [ref]$sel); [pscustomobject]@{ Extra = @($l | Where-Object Id -like '?*' | Where-Object { $_.Id[0] -eq '?' }); Sel = $sel; Ids = @($l | ForEach-Object Id) } }
  $v = Have @('kokoro-x.onnx'); $a = Menu_ 'grace' $v; Check 'the project folder of the developers: nothing new' ($a.Extra.Count -eq 0); $a = Menu_ 'grace' (Have @()); Check 'and without voices its own entry' (($a.Extra | ForEach-Object Id) -join ',' -eq '?install')
  AsInstalled; $v = Have @('kokoro-x.onnx')
  foreach ($who in 'grace', 'trip') { $a = Menu_ $who $v; Check "only Kokoro: $who is offered the acting voices, and Qwen" (($a.Extra | ForEach-Object Id) -join ',' -eq '?get:breeze,?get:qwen' -and $a.Extra[0].Note -match '^Marlowe and Teddy act every line\. A download of about 4 GB, or files you already have\.$' -and $a.Extra[0].Enabled -and $a.Sel -like 'kokoro:*') (($a.Extra | ForEach-Object { "$($_.Id) $($_.Note)" }) -join ' / ') }
  $a = Menu_ 'grace' (Have @()); Check 'no voices at all: Kokoro as well' (($a.Extra | ForEach-Object Id) -join ',' -eq '?get:breeze,?get:qwen,?get:kokoro') (($a.Extra | ForEach-Object Id) -join ',')
  $a = Menu_ 'grace' (Have @('breeze-x.gguf')); Check 'with the acting voices nothing is offered' ($a.Extra.Count -eq 0)
  $rep.Gpu = $null; $rep.NoCard = $true; $a = Menu_ 'grace' (Have @('kokoro-x.onnx')); Check 'no card: said in the menu, and not to be chosen' ($a.Extra.Count -eq 1 -and $a.Extra[0].Id -eq '?no:breeze' -and -not $a.Extra[0].Enabled -and $a.Extra[0].Note -match 'this PC has none') (($a.Extra | ForEach-Object Id) -join ',')

  Write-Host '--- what this version of the installer has'
  $old = Gpu_ 'GTX 1070 Ti' 8192 581 6.1; $v = Have @(); $NIV = $K::NotInVersion
  function Why_($part, $gpu) { $rep.Gpu = $gpu; $rep.NoCard = $false; $K::Why($P, $part, $rep) }
  Brings @('breeze', 'qwen', 'kokoro'); Check 'all there' (-not (Why_ 'breeze' $good) -and -not (Why_ 'qwen' $good) -and -not (Why_ 'kokoro' $good))
  Brings @('kokoro', 'breeze'); Check 'without the engine of Qwen: said, never offered' ((Why_ 'qwen' $good) -eq $NIV -and (((Menu_ 'grace' $v).Extra | ForEach-Object Id) -join ',') -eq '?get:breeze,?get:kokoro' -and $K::Next($P, $rep, [Func[string, bool]] { param($x) $x -ne 'qwen' }) -eq $null)
  Check 'an old card does not get Qwen for the processor either' ((Why_ 'qwen' $old) -match 'GTX 1070 Ti in this PC is too old'); Brings @('qwen', 'kokoro'); Check 'unless the installer has that one' ((Why_ 'qwen' $old) -eq '' -and -not $K::Fast($old, $false))
  Brings $null; [void](Why_ 'breeze' $good); $a = Menu_ 'grace' $v; Check 'an installer that does not say what it has: only Kokoro' ((Why_ 'breeze' $good) -eq $NIV -and (Why_ 'kokoro' $good) -eq '' -and ($a.Extra | ForEach-Object Id) -join ',' -eq '?no:breeze,?get:kokoro' -and $a.Extra[0].Title -eq 'Not in this version') (($a.Extra | ForEach-Object Id) -join ',')
  Check 'the installer writes the list in the same words' ($in -match '"offers", Offers' -and $in -match 'Offers = Parts\.All\.Where' -and $in -match 'Breeze = "breeze", Qwen = "qwen", Kokoro = "kokoro"')
  $rep.Gpu = $null; $rep.NoCard = $true; Check 'no card comes before the version: another installer would not help' ($K::Why($P, 'breeze', $rep) -match 'this PC has none')

  Write-Host '--- the checklist, for the part that is really offered'
  function Item($s, $gpu) { ([type]"$NS.Checker")::GpuOverride = $gpu; (New-Object "$NS.Checker" $P).Run($s).Items | Where-Object Id -eq 'voice' }
  Brings @('kokoro', 'breeze'); $s = Settings 'Remaster'; $s.SpeakerGrace = 'kokoro:marlowe'; $s.SpeakerTrip = 'kokoro:teddy'
  $i = Item $s $old; Check 'Kokoro was removed: its own size' ($i.State -eq 'Fail' -and $i.Detail -eq 'The Kokoro voices are not installed. A download of about 400 MB, or files you already have.' -and $i.FixLabel -eq 'Install' -and $i.Short -eq 'the Kokoro voices are not installed') "$($i.Detail) [$($i.FixLabel)]"
  $s.SpeakerGrace = 'breeze:marlowe'; $s.SpeakerTrip = 'breeze:teddy'; $i = Item $s $old
  Check 'the acting voices on a card that cannot run them: why, and what can speak instead' ($i.Detail -match '^The acting voices are not installed\. They need .*GTX 1070 Ti in this PC is too old\. The Kokoro voices can speak instead\. A download of about 400 MB, or files you already have\.$' -and $i.FixLabel -eq 'Get Kokoro') "$($i.Detail) [$($i.FixLabel)]"
  $i = Item $s $good; Check 'on a card that can: about 4 GB' ($i.Detail -eq 'The acting voices are not installed. A download of about 4 GB, or files you already have.' -and $i.FixLabel -eq 'Install') $i.Detail
  $v = Have @('kokoro-x.onnx'); $i = Item $s $old; Check 'Kokoro is there, nothing else can run: no button that leads nowhere' ($i.Detail -match 'too old\.$' -and -not $i.FixLabel) "$($i.Detail) [$($i.FixLabel)]"
  $v = Have @(); Brings @('kokoro') @('ai', 'kokoro'); $s.SpeakerGrace = 'kokoro:marlowe'; $s.SpeakerTrip = 'kokoro:teddy'; $i = Item $s $good; Check 'installed, but files are gone: repair' ($i.Detail -match 'some of their files are missing' -and $i.FixLabel -eq 'Repair (up to 400 MB)') $i.Detail
  AsInstalled; $rep.Gpu = $good; $rep.NoCard = $false

  Write-Host '--- the installer, and the question afterwards'
  $CC = [type]"$NS.ClaudeCode"; $CC::Override = "$tools\claude.exe"; Mode $tools 'ok'; ([type]"$NS.Checker")::GpuOverride = $good; [void](Have @('kokoro-x.onnx')); $calls = "$fake\util\setup\fake-calls.txt"
  Window_; $m.Set.SpeakerGrace = 'kokoro:marlowe'; $m.Set.SpeakerTrip = 'kokoro:teddy'; $m.Save(); $m.Refresh(); [void](Until { $m.Report -and -not $m.Checking }); $before = [IO.File]::ReadAllText($props)
  function Choose_($id) { $b = $sh.Home.Voice('grace').Box; $b.SelectedItem = @($b.Items | Where-Object Id -eq $id)[0] }
  Mode "$fake\util\setup" 'cancel'; Drive 'New voices' @({ $true }); Choose_ '?get:breeze'; $busy = $m.Fixing.ContainsKey('get'); for ($k = 0; $k -lt 300 -and -not $busy; $k++) { Pump_ 10; $busy = $m.Fixing.ContainsKey('get') }; [void](Until { $m.Fixing.Count -eq 0 }); Pump_ 300; $tm.Stop()
  Check 'the installer opens with this part' ($busy -and @(Get-Content $calls)[-1] -eq '--add breeze') "$busy $(@(Get-Content $calls)[-1])"
  Check 'closed without installing: no question, the choice is as it was' ($asked -eq 0 -and [IO.File]::ReadAllText($props) -ceq $before -and $sh.Home.Voice('grace').Box.SelectedItem.Id -eq 'kokoro:marlowe') $sh.Home.Voice('grace').Box.SelectedItem.Id
  Mode "$fake\util\setup" 'ok'; Drive 'New voices' @({ param($k) $script:o = (Texts $k) -join ' '; $script:not = @($k.Children[2].Children)[1]; Click_ $not; $true }); Choose_ '?get:breeze'; [void](Until { $step -ge 1 -and $m.Fixing.Count -eq 0 }); $ok = Drove
  Check 'installed: asked once' ($ok -and $o -match 'The acting voices are here Should Marlowe speak for Grace and Teddy for Trip from now on') "$o $($notes -join '; ')"
  Check '"Not now": nothing was changed' ([IO.File]::ReadAllText($props) -ceq $before)
  [void](Until { -not $m.Checking }); Pump_ 200; Check 'now they are in the menu' (@($sh.Home.Voice('grace').Box.Items | ForEach-Object Id) -contains 'breeze:marlowe')
  Drive 'New voices' @({ $true }); $m.GetVoices('breeze'); [void](Until { $m.Fixing.Count -eq 0 }); Pump_ 300; $tm.Stop(); Check 'opened again: no second question' ($asked -eq 0)
  Mode "$fake\util\setup" 'half'; Drive 'New voices' @({ $true }); $m.GetVoices('qwen'); [void](Until { $m.Fixing.Count -eq 0 }); Pump_ 300; $tm.Stop(); Check 'a part that is only half there is not offered' ($asked -eq 0)
  Remove-Item "$vd\models\qwen*"; Mode "$fake\util\setup" 'ok'; Drive 'New voices' @({ param($k) Click_ @($k.Children[2].Children)[0]; $true }); $sh.Show('settings:sound'); [void](Until { -not $m.Checking }); Pump_ 200
  $b = $sh.Settings.MoreVoicesButton; $t = (Texts $sh.Settings) -join ' | '; Click_ $b; [void](Until { $step -ge 1 -and $m.Fixing.Count -eq 0 }); $ok = Drove
  Check 'Settings, Sound: what is installed' ($t -match 'Acting voices \| Marlowe and Teddy act every line\. \| Installed' -and $t -match 'Qwen3 voices \| [^|]*about 2 GB, or files you already have\. \| Not installed' -and $t -match 'Kokoro voices \| [^|]* \| Installed') $t
  Check '"Get more voices" opens the installer with the best one that is missing' (@(Get-Content $calls)[-1] -eq '--add qwen') @(Get-Content $calls)[-1]
  Check '"Yes": both speak with it, saved' ($ok -and (Prop_ 'ai.speaker.grace') -eq 'qwen3:marlowe' -and (Prop_ 'ai.speaker.trip') -eq 'qwen3:teddy') "$(Prop_ 'ai.speaker.grace') $($notes -join '; ')"
  [void](Until { -not $m.Checking }); Pump_ 200; Check 'everything installed: the button rests' (-not $sh.Settings.MoreVoicesButton.IsEnabled -and ((Texts $sh.Settings) -join ' ') -match 'All of them are installed')

  # an old card, the acting voices chosen, nothing installed: the button of the checklist leads to Kokoro
  ([type]"$NS.Checker")::GpuOverride = $old; [void](Have @()); AsInstalled; $m.Set.SpeakerGrace = 'breeze:marlowe'; $m.Set.SpeakerTrip = 'breeze:teddy'; $m.Save(); $m.CheckAgain(); Pump_ 100; [void](Until { -not $m.Checking -and -not $m.Outdated }); Start-Sleep 6; $m.CheckAgain(); [void](Until { -not $m.Checking })
  Drive 'New voices' @({ param($k) $script:o = (Texts $k) -join ' '; Click_ @($k.Children[2].Children)[0]; $true }); $m.Fix('voice'); [void](Until { $step -ge 1 -and $m.Fixing.Count -eq 0 }); $ok = Drove
  Check 'the repair opens the installer with what can run here, then asks' ($ok -and @(Get-Content $calls)[-1] -eq '--add kokoro' -and $o -match 'Kokoro is here Should Marlowe' -and (Prop_ 'ai.speaker.grace') -eq 'kokoro:marlowe') "$(@(Get-Content $calls)[-1]) $o $(Prop_ 'ai.speaker.grace') $($notes -join '; ')"
  [void](Have @()); AsInstalled; Drive 'New voices' @({ $true }); $m.Fix('voice'); [void](Until { $m.Fixing.Count -eq 0 }); Pump_ 300; $tm.Stop(); Check 'Kokoro chosen and fetched again: nothing to ask' ($asked -eq 0 -and @(Get-Content $calls)[-1] -eq '--add kokoro' -and $m.Voice.Has('kokoro')) $asked
  [void](Have @()); Brings @('kokoro') @('ai', 'kokoro'); $m.Fix('voice'); [void](Until { $m.Fixing.Count -eq 0 }); Check 'its files are gone: mended, not added' (@(Get-Content $calls)[-1] -eq '--silent --accept-licences --repair voice') @(Get-Content $calls)[-1]
  $w.Close(); Remove-Item "$fake\util\setup\setup.exe"; $m2 = New-Object "$NS.AppModel" $P; $s2 = New-Object "$NS.SettingsPage" $m2, ([Action[string]] { }); Check 'the project folder of the developers has no such button' ($null -eq $s2.MoreVoicesButton)
  }

  if ($Part -eq 'plays') {
  Write-Host '--- the saved evenings'
  $ST = [type]"$NS.Stageplays"; $L = [type]"$NS.LauncherSettings"; $PF = [type]"$NS.PropsFile"; $sp = "$fake\stageplays"; $my = "$Work\Meine Dateien $([char]0xe9)\Facade Stageplays"; $inv = [Globalization.CultureInfo]::InvariantCulture
  $ST::LateS = 1.0; $orig = "$Work\Program Files (x86)\Facade"; Add-Content "$fake\util\mod\launcher.properties" "original.dir=$($orig -replace '\\','\\')"; $P = New-Object "$NS.Paths" $fake      # never the user's own game
  function Stamp_([DateTime]$d) { $d.ToString('ddd MMM dd HH mm ss yyyy', $inv) }
  function Evening_($kind, [DateTime]$d, $title, $say = 'Hello.', $dir = $sp) {      # kind: ours, engine, merged
    $f = "$dir\Facade $(if ($kind -eq 'ours') { 'Remastered' } else { 'Stageplay' }) $(Stamp_ $d).txt"
    $t = if ($kind -eq 'engine') { "`nFACADE STAGEPLAY`n$(Stamp_ $d)`n`nJANE`n$say`n" } else { "`r`nFACADE REMASTERED`r`n$(Stamp_ $d)`r`n`"$title`"`r`n`r`nTRIP`r`n$say`r`n`r`nGRACE`r`nOh, hi.`r`n`r`n(They separate.)`r`n`r`nEPILOGUE`r`nTrip took the couch.`r`n" }
    [IO.File]::WriteAllText($f, $t, (New-Object Text.UTF8Encoding ($kind -eq 'merged'))); [IO.File]::SetLastWriteTime($f, $d); $f
  }
  function Keep_($s) { $script:X.Keep($s, $none) }
  function Copies { @(Get-ChildItem -LiteralPath $my -ErrorAction SilentlyContinue | Sort-Object Name | ForEach-Object Name) }
  $s = Settings 'Remaster'; $f = "$Work\p.properties"
  $s.SaveTo($f); Check 'untouched settings are not written' ([IO.File]::ReadAllText($f) -notmatch 'stageplays'); $s.KeepCopy = 'true'; $s.CopyDir = $my; $s.SaveTo($f); $q = $L::From($PF::Load($f), 'm')
  Check 'the folder survives the settings file, umlauts too' ($q.KeepCopy -eq 'true' -and $q.CopyDir -ceq $my -and $PF::Load($f).Get('launcher.stageplays.copy', '') -eq 'true') $q.CopyDir
  $raw = [IO.File]::ReadAllText($f); $q.SaveTo($f); Check 'and nothing is rewritten' ([IO.File]::ReadAllText($f) -ceq $raw)
  $X = New-Object "$NS.Stageplays" $P; $e = Settings 'Remaster'; Check 'the project folder of the developers: no copies unless wanted' (-not $X.On($e) -and $X.On($s)); New-Item -ItemType Directory -Force "$fake\util\setup" | Out-Null; Set-Content "$fake\util\setup\setup.exe" 'x'
  $e.KeepCopy = 'false'; Check 'an installation: copies, unless switched off' ($X.On((Settings 'Remaster')) -and -not $X.On($e) -and $ST::Dir((Settings 'Remaster')) -eq "$($ST::Documents)\Facade Stageplays" -and $ST::Nice($ST::Dir((Settings 'Remaster'))) -eq 'Documents\Facade Stageplays')
  $k = Keep_ $s; Check 'no evening yet: no folder is made' (-not (Test-Path $my) -and $null -eq $k.Error -and $X.List().Count -eq 0)

  $d1 = [DateTime]'2026-12-20 21:00:00'; $d2 = [DateTime]'2026-12-21 22:10:05'; $d3 = [DateTime]'2026-12-22 23:20:40'
  $f1 = Evening_ 'engine' $d1; $f2 = Evening_ 'merged' $d2 'Business Hours'; $f3 = Evening_ 'ours' $d3 'Ten Years'; $f3b = Evening_ 'engine' $d3.AddSeconds(33); Set-Content "$sp\my notes.txt" 'milk, bread'
  New-Item -ItemType Directory -Force "$fake\logs", "$llm\logs" | Out-Null; Set-Content "$fake\logs\facade-llm-20261221-215501.log" '22:09:40.300 INFO [scene] scene: ending separate after 12.6 min, 30 turns'; Set-Content "$llm\logs\facade-llm-20261222-231000.log" '23:20:05.100 INFO [scene] scene: ending fade after 8.3 min, 9 turns'
  $l = $X.List()
  Check 'newest first, one entry per evening, no other files' ($l.Count -eq 3 -and $l[0].File -eq $f3 -and $l[1].File -eq $f2 -and $l[2].File -eq $f1) (($l | ForEach-Object Name) -join ' / ')
  Check 'a merged evening shows its title and its ending' ($l[1].Text.Title -eq 'Business Hours' -and $l[1].Text.Ending -eq 'They separate.' -and $l[1].Text.Epilogue -eq 'Trip took the couch.' -and $l[1].Date -eq $d2) "$($l[1].Text.Title) $($l[1].Text.Ending)"
  Check 'minutes from the logs, past midnight and from the older place too' ($l[1].Text.Minutes -eq 12.6 -and $l[0].Text.Minutes -eq 8.3 -and $l[2].Text.Minutes -eq 0) "$($l[0].Text.Minutes) $($l[1].Text.Minutes)"
  Remove-Item "$fake\logs\facade-llm-*", "$llm\logs\*"; $l = (New-Object "$NS.Stageplays" $P).List(); Check 'and remembered when the logs are gone' ($l[1].Text.Minutes -eq 12.6)
  $sum = @(Get-ChildItem $sp | Get-FileHash | ForEach-Object Hash) -join ''

  Write-Host '--- copies in the player''s folder'
  $k = Keep_ $s; $c = Copies
  Check 'every evening once, under its own name and with its own date' ($k.New -eq 3 -and $null -eq $k.Error -and $c.Count -eq 3 -and $c -contains (Split-Path $f2 -Leaf) -and (Get-FileHash -LiteralPath "$my\$(Split-Path $f2 -Leaf)").Hash -eq (Get-FileHash -LiteralPath $f2).Hash -and (Get-Item -LiteralPath "$my\$(Split-Path $f2 -Leaf)").LastWriteTime -eq $d2) "$($k.New) $($k.Error) $($c -join ' / ')"
  $k = Keep_ $s; Check 'the second time there is nothing to do' ($k.New -eq 0 -and $k.Files.Count -eq 3)
  Remove-Item -LiteralPath "$my\$(Split-Path $f1 -Leaf)"; $k = (New-Object "$NS.Stageplays" $P).Keep($s, $none); Check 'a copy that the player deletes stays deleted' ($k.New -eq 0 -and (Copies).Count -eq 2)
  $d4 = [DateTime]'2026-12-23 20:00:00'; $f4 = Evening_ 'merged' $d4 'A'; $n4 = Split-Path $f4 -Leaf; Set-Content -LiteralPath "$my\$n4" 'something of my own'; $k = Keep_ $s
  Check 'a different file with this name is left alone' ((Get-Content -LiteralPath "$my\$n4") -eq 'something of my own' -and (Copies) -contains ($n4 -replace '\.txt$', ' (2).txt') -and $k.New -eq 1) ((Copies) -join ' / ')
  $d5 = [DateTime]'2026-12-23 21:00:00'; $f5 = Evening_ 'merged' $d5 'B'; Copy-Item -LiteralPath $f5 $my; $k = Keep_ $s; Check 'the same file is there already: recognised' ($k.New -eq 0 -and $null -eq $k.Error -and $k.Files.Count -eq 5) "$($k.New) $($k.Files.Count)"
  Check 'nothing unfinished is left behind' (@(Get-ChildItem -LiteralPath $my -Filter *.part).Count -eq 0)
  Check 'the notes hold no folder of the player' (-not (Select-String -LiteralPath "$fake\logs\stageplays.json" -Pattern 'Meine|Users' -Quiet))
  $off = $s.Clone(); $off.Transcripts = $false; $f6 = Evening_ 'engine' ([DateTime]'2026-12-23 22:00:00'); $n = (Copies).Count; $k = Keep_ $off; Check 'transcripts switched off: nothing is copied' ((Copies).Count -eq $n -and $k.New -eq 0 -and $null -eq $k.Error); Remove-Item -LiteralPath $f6
  $off = $s.Clone(); $off.KeepCopy = 'false'; $f6 = Evening_ 'merged' ([DateTime]'2026-12-23 22:10:00') 'C'; $k = Keep_ $off; Check 'copies switched off: nothing is copied' ((Copies).Count -eq $n -and -not $k.On); [void](Keep_ $s); Check 'switched on again: what was missed is copied' ((Copies).Count -eq $n + 1)

  Write-Host '--- what can go wrong'
  Rename-Item -LiteralPath $my 'moved'; $k = Keep_ $s; Check 'the folder was moved away: said, not silently made again' ($k.Gone -and $k.Error -match 'is not there any more. Choose another one, or make it again' -and -not (Test-Path $my)) $k.Error
  $X.Forget($my); $k = Keep_ $s; Check '"Make it again": everything is copied once more' ($null -eq $k.Error -and (Copies).Count -eq $X.List().Count) "$($k.Error) $((Copies).Count)"
  $free = @([char[]](90..70) | Where-Object { -not (Test-Path "${_}:\") })[0]; $t = $s.Clone(); $t.CopyDir = "${free}:\Stageplays"; $k = Keep_ $t; Check 'a drive that is not there' ($k.Error -match "cannot be reached. Is drive ${free}: connected") $k.Error
  $t.CopyDir = $sp; $k = Keep_ $t; Check 'the folder where they are already' ($k.Error -match 'in this folder already' -and @(Get-ChildItem $sp -Filter '*(2)*').Count -eq 0) $k.Error
  $ro = "$Work\readonly"; New-Item -ItemType Directory $ro | Out-Null; & icacls.exe $ro /deny "$($env:USERNAME):(WD,AD)" | Out-Null; $t.CopyDir = $ro; $k = Keep_ $t; & icacls.exe $ro /remove:d $env:USERNAME | Out-Null
  Check 'a folder that Windows protects' ($k.Refused -and -not $k.Moved -and $k.Error -match '^Windows protects .*readonly. from programs it does not know, so nothing can be saved there\. Choose another folder\.$' -and @(Get-ChildItem $ro).Count -eq 0 -and -not (Test-Path $ST::HomeDir)) $k.Error
  Check 'nobody is told to loosen the protection' (-not (Select-String -Path (Join-Path $root 'src\launcher\*.cs') -Pattern 'Windows Security|Ransomware protection|allow the launcher' -Quiet))
  function Hr($n) { New-Object IO.IOException 'x', ([int](0x80070000 -bor $n)) }
  Check 'the disk is full' ($ST::Why((Hr 112), 'D:\x') -match '^There is no room left on drive D:'); Check 'OneDrive is not running' ($ST::Why((Hr 362), "$($ST::Documents)\Facade Stageplays") -match '^OneDrive does not answer')
  Check 'the evenings themselves were never touched' ((@(Get-ChildItem $sp | Where-Object { $_.FullName -notin $f4, $f5, $f6 } | Get-FileHash | ForEach-Object Hash) -join '') -eq $sum)

  Write-Host '--- Windows protects the documents, and nobody has chosen a folder'
  Add-Type 'using System; using System.IO; public class Refuse { public static string Where = ""; public static int Asked; public static void Make(string d) { if (Where.Length > 0 && d.StartsWith(Where, StringComparison.OrdinalIgnoreCase)) { Asked++; throw new FileNotFoundException("Could not find file (stand-in for controlled folder access)."); } Directory.CreateDirectory(d); } }'
  $ST::Make = [Delegate]::CreateDelegate([Action[string]], [Refuse].GetMethod('Make')); $doc = $ST::Documents; New-Item -ItemType Directory -Force $doc, $ST::Home | Out-Null; [Refuse]::Where = $doc
  $t = Settings 'Remaster'; $t.KeepCopy = 'true'; $all = $X.List().Count; $k = Keep_ $t
  Check '"not found" although the documents are there: the copies go to the user''s own folder' ([Refuse]::Asked -eq 1 -and $k.Moved -and $null -eq $k.Error -and $k.Dir -eq "$($ST::Home)\Facade Stageplays" -and @(Get-ChildItem $k.Dir).Count -eq $all -and @(Get-ChildItem $doc).Count -eq 0) "$($k.Dir) $($k.Error)"
  $t.CopyHome = 'new'; $k = Keep_ $t; Check 'remembered: the documents are not tried again' ([Refuse]::Asked -eq 1 -and -not $k.Moved -and $k.New -eq 0 -and $k.Files.Count -eq $all)
  $t.SaveTo($f); Check 'in the settings too' (([type]"$NS.LauncherSettings")::From($PF::Load($f), 'm').CopyHome -eq 'new')
  $c = $s.Clone(); $c.CopyDir = $ST::DefaultDir; $k = Keep_ $c; Check 'the same folder, but chosen by the player: said, not replaced' ($k.Refused -and -not $k.Moved -and $k.Dir -eq $ST::DefaultDir -and $k.Error -match 'Windows protects .Documents\\Facade Stageplays.') $k.Error
  [Refuse]::Where = ''; Remove-Item $ST::HomeDir -Recurse; $X.Forget($ST::HomeDir); New-Item -ItemType Directory $ST::DefaultDir | Out-Null; & icacls.exe $ST::DefaultDir /deny "$($env:USERNAME):(WD,AD)" | Out-Null; $t.CopyHome = ''; $k = Keep_ $t; & icacls.exe $ST::DefaultDir /remove:d $env:USERNAME | Out-Null
  Check 'the folder is there, but writing in it is denied: the same' ($k.Moved -and @(Get-ChildItem $ST::HomeDir).Count -eq $all -and @(Get-ChildItem $ST::DefaultDir).Count -eq 0) "$($k.Dir) $($k.Error)"
  $t.CopyHome = ''; Remove-Item $ST::DefaultDir, $ST::HomeDir -Recurse; $X.Forget($ST::HomeDir); $k = Keep_ $t; Check 'nothing is protected: Documents, as before' (-not $k.Moved -and @(Get-ChildItem $ST::DefaultDir).Count -eq $all); Remove-Item $ST::DefaultDir -Recurse; $X.Forget($ST::DefaultDir)
  $one = "$Work\one.properties"; Copy-Item $props $one; $t = $s.Clone(); $t.CopyDir = "$Work\by command"; $t.SaveTo($props); $h = (Get-FileHash $props).Hash; $o = & $mine --root $fake --keep | Out-String | ConvertFrom-Json
  Check '--keep copies without a window and changes no settings' ($o.new -eq $all -and $o.there -eq $all -and $null -eq $o.error -and @(Get-ChildItem "$Work\by command").Count -eq $all -and (Get-FileHash $props).Hash -eq $h) "$($o.new) $($o.error)"; Copy-Item $one $props -Force

  Write-Host '--- an evening that is just being written'
  $py = Get-Command python -ErrorAction SilentlyContinue
  if ($py) {
    $now = [DateTime]::Now.AddSeconds(-2); $o = Evening_ 'ours' $now 'Just Now'; $before = (Copies).Count
    $pg = Start-Process $py.Source -ArgumentList '-I', "`"$(Join-Path $root 'src\llm\facadellm\page.py')`"", "`"$o`"" -WindowStyle Hidden -PassThru; Start-Sleep -Milliseconds 900
    $g = "$sp\Facade Stageplay $(Stamp_ ([DateTime]::Now)).txt"; [IO.File]::WriteAllText($g, "`nFACADE STAGEPLAY`n`n`nJANE`nhi`n"); $k = Keep_ $s; $w1 = "$($k.Waiting) $((Copies).Count - $before)"
    for ($i = 0; $i -lt 60; $i++) { $k = Keep_ $s; if ($k.Waiting -eq 0) { break }; Start-Sleep -Milliseconds 250 }; [void]$pg.WaitForExit(9000)
    $c = "$my\$(Split-Path $g -Leaf)"; Check 'first it is waited for' ($w1 -eq '1 0') $w1
    Check 'then the merged script is copied, and only that' ((Copies).Count -eq $before + 1 -and (Test-Path -LiteralPath $c) -and (Get-Content -LiteralPath $c -Raw) -match 'Just Now' -and -not (Test-Path -LiteralPath $o)) ((Copies) -join ' / ')
  }

  Write-Host '--- older stageplays'
  $vs = "$($ST::LocalData)\VirtualStore$($orig.Substring(2))\stageplays"; New-Item -ItemType Directory -Force "$orig\stageplays", $vs | Out-Null; $ST::Homes = [string[]]@($orig)
  $n = $X.List().Count; $bad = $false; $t = $X.Fetch($none, [ref]$bad); Check 'nothing there' (-not $bad -and $t -match 'has left none') $t
  $a = Evening_ 'engine' ([DateTime]'2024-05-10 15:20:30') '' 'melon' $vs; $b = Evening_ 'engine' ([DateTime]'2024-05-11 15:20:30') '' 'melon' "$orig\stageplays"; Copy-Item $a "$orig\stageplays"; Copy-Item -LiteralPath $f1 $vs; Set-Content "$vs\readme.txt" 'x'
  $z = Evening_ 'engine' $d1 '' 'another evening' "$orig\stageplays"; $h = @(Get-ChildItem $vs, "$orig\stageplays" | Get-FileHash | ForEach-Object Hash) -join ''
  $t = $X.Fetch($none, [ref]$bad); $l = $X.List()
  Check 'from the hidden folder and from the game''s own, each once' (-not $bad -and $l.Count -eq $n + 3 -and $t -match '^3 older stageplays were fetched\. The others were here already' -and -not (Test-Path "$sp\readme.txt")) "$t $($l.Count) $n"
  Check 'two evenings with one name: both are kept' ((Test-Path -LiteralPath ($f1 -replace '\.txt$', ' (2).txt')) -and (Get-Content -LiteralPath $f1 -Raw) -match 'Hello')
  Check 'with their own dates, at the end of the list' ($l[$l.Count - 1].Date -eq [DateTime]'2024-05-10 15:20:30')
  $t = $X.Fetch($none, [ref]$bad); Check 'fetched twice: nothing new' ($t -match '^Nothing new' -and $X.List().Count -eq $n + 3) $t
  Check 'the originals stay as they were' ((@(Get-ChildItem $vs, "$orig\stageplays" | Get-FileHash | ForEach-Object Hash) -join '') -eq $h)

  Write-Host '--- the page, and the card after an evening'
  Window_; $m.Set.Mode = 'Classic'; $m.Set.KeepCopy = 'true'; $m.Set.CopyDir = $my; $m.Save(); $sh.Show('plays'); [void](Until { $m.Shelf -and -not $m.Keeping }); $pg = $sh.Plays; $n = $m.Shelf.Count
  $t = (Texts $pg) -join ' | '; Check 'the page lists them' ($t -match "^Stageplays \| $n evenings are saved\. Every script is always kept in the game's own folder, whatever you choose below: $([regex]::Escape($sp))\." -and $t -match 'Business Hours \| Monday 21 December 2026, 22:10\s+\S\s+13 minutes\s+\S\s+2 lines \| They separate\.' -and $pg.State -match "^$n evenings are there") "$($pg.State) $t"
  $other = "$Work\another"; New-Item -ItemType Directory $other | Out-Null; $pg.Use($other); [void](Until { -not $m.Keeping }); Check 'another folder: everything is copied there, the old one stays' (@(Get-ChildItem $other).Count -eq $n -and (Copies).Count -ge $n -and (Prop_ 'launcher.stageplays.dir') -eq $other) @(Get-ChildItem $other).Count
  $pg.Copy.IsChecked = $false; Click_ $pg.Copy; Pump_ 200; Check 'switched off' ((Prop_ 'launcher.stageplays.copy') -eq 'false' -and -not $pg.Change.IsVisible); $pg.Copy.IsChecked = $true; Click_ $pg.Copy; [void](Until { -not $m.Keeping })
  $m.Set.Transcripts = $false; $m.Raise(); Pump_ 100; $t = (Texts $pg) -join ' '; Check 'transcripts switched off: the page says so' ($t -match 'New evenings are not saved as scripts' -and -not $pg.Copy.IsEnabled) $t; $m.Set.Transcripts = $true; $m.Raise()
  Mode $game 'menu'; $m.Play($true); $m.Flow.Game.SettledMs = 1500; $m.Flow.Game.PollMs = 200; [void](Until { $m.Phase -eq 'Ended' } 60); [void](Until { -not $m.Keeping -and $m.Kept.Waiting -eq 0 } 20); Pump_ 200; $t = (Texts $sh.Launch) -join ' | '
  Check 'after an evening the card says where it is saved' ("$($m.Phase)" -eq 'Ended' -and $t -match 'Saved, with a copy in' -and (Test-Path "$other\Facade Stageplay fake.txt")) "$($m.Phase) $t"
  Remove-Item $other -Recurse; $m.Keep(); [void](Until { -not $m.Keeping }); Pump_ 100; $t = (Texts $sh.Launch) -join ' | '; Check 'or what went wrong' ($t -match 'but not in your own folder\. The folder .*another.* is not there any more') $t
  $m.Dismiss()
  [Refuse]::Where = $doc; $m.Set.CopyDir = ''; $m.Set.CopyHome = ''; $m.Save(); $sh.Show('plays'); $m.Keep(); [void](Until { -not $m.Keeping -and $m.Kept.Dir -eq $ST::HomeDir }); Pump_ 100; $t = (Texts $pg) -join ' | '
  Check 'the page says once where the copies are, and why' ($pg.Told -and $t -match 'Windows protects your Documents folder from programs it does not know, so the copies are in your own user folder: .*home\\Facade Stageplays\.' -and (Prop_ 'launcher.stageplays.home') -eq 'new' -and $pg.State -match 'evenings are there') "$($pg.State) $t"
  Click_ $pg.Understood; Pump_ 100; Check '"All right": not again' (-not $pg.Told -and (Prop_ 'launcher.stageplays.home') -eq 'true' -and $m.Kept.Dir -eq $ST::HomeDir)
  $pg.Use($ST::DefaultDir); [void](Until { -not $m.Keeping }); Pump_ 100; Check 'a chosen folder that is protected: said, with a way out' ($pg.State -match 'Windows protects .Documents.* Choose another folder\. The evenings themselves are safe' -and $pg.Instead.IsVisible -and -not $pg.Told) $pg.State
  Click_ $pg.Instead; [void](Until { -not $m.Keeping }); Pump_ 100; Check 'one click: the user''s own folder' ($m.Set.CopyDir -eq $ST::HomeDir -and $null -eq $m.Kept.Error -and -not $pg.Instead.IsVisible) $pg.State; [Refuse]::Where = ''
  $w.Close()

  Write-Host '--- evenings from while the launcher was closed'
  $m.Set.CopyDir = $my; $m.Save(); $X.Forget($my); Remove-Item -LiteralPath $my -Recurse; $f7 = Evening_ 'merged' ([DateTime]'2026-12-23 23:30:00') 'While You Were Away'
  $m = New-Object "$NS.AppModel" $P; $w = New-Object "$NS.MainWindow" $m; $w.WindowStartupLocation = 'Manual'; $w.Left = -5000; $w.Top = -5000; $w.ShowInTaskbar = $false; $w.ShowActivated = $false; [void]([type]"$NS.Unseen")::Prepare($w); $w.Show()
  [void](Until { $m.Kept -and -not $m.Keeping }); Check 'they are copied when it starts' ((Test-Path -LiteralPath "$my\$(Split-Path $f7 -Leaf)") -and (Copies).Count -eq $m.Shelf.Count) "$($m.Kept.Error) $((Copies).Count) $($m.Shelf.Count)"
  $w.Close()
  }

  if ($Part -eq 'single') {
  Write-Host '--- one Ollama, never a second one'
  $OS = [type]"$NS.OllamaStarter"; $says = New-Object 'Collections.Generic.List[string]'; $say = [Delegate]::CreateDelegate([Action[string]], $says, 'Add'); $cl = New-Object "$NS.OllamaClient" "http://localhost:$port"; $cl.Patience = 5
  function Serve([string]$mode, [string]$at) { Mode $oll $mode; $si = New-Object Diagnostics.ProcessStartInfo "$oll\ollama.exe", 'serve'; $si.UseShellExecute = $false; $si.CreateNoWindow = $true; $si.EnvironmentVariables['OLLAMA_HOST'] = "${at}:$port"; [Diagnostics.Process]::Start($si) }
  function Count_ { @(Get-Process ollama -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq "$oll\ollama.exe" }) }
  function Listening { for ($i = 0; $i -lt 100 -and -not $OS::Listens($port); $i++) { Start-Sleep -Milliseconds 100 }; $OS::Listens($port) }
  function Try_($patient, $ct = $none) { $st = New-Object "$NS.OllamaStarter" $oll; $st.PatientMs = $patient; $st.ServeWaitMs = 15000; $script:sw = [Diagnostics.Stopwatch]::StartNew(); $says.Clear(); try { $st.EnsureRunning($cl, 'fake:7b', $say, $ct); 'up' } catch { $_.Exception.InnerException.Message } }
  $OS::Remember($P); Check 'nobody there at first' (-not $OS::Listens($port) -and -not $OS::Somebody($cl.Base) -and -not $OS::Ours)

  # a program that listens on all addresses makes Windows ask about the firewall, on the screen of whoever sits there. So theirs only listens on this PC here, and all
  # addresses are tried below by PowerShell itself; FACADE_TEST_ANY=1 takes the real thing
  $theirs = Serve 'busy' $(if ($env:FACADE_TEST_ANY) { '0.0.0.0' } else { '127.0.0.1' }); [void](Listening); $s = Rem 'auto'; $i = (New-Object "$NS.Checker" $P).Run($s).Items | Where-Object Id -eq 'running'
  Check 'theirs is too busy: the checklist does not call it missing' ($i.State -eq 'Warn' -and $i.Detail -match 'It is there but does not answer yet, because this computer is very busy' -and -not $i.FixLabel) $i.Detail
  $cts = New-Object Threading.CancellationTokenSource; $cts.CancelAfter(1500); $r = Try_ 60000 $cts.Token; Check 'Cancel while it is waited for' ($sw.Elapsed.TotalSeconds -lt 6 -and $r -match 'cancel' -and (Count_).Count -eq 1) "$r $($sw.Elapsed)"
  $r = Try_ 60000; Check 'it is waited for, and no second one is started' ($r -eq 'up' -and (Count_).Count -eq 1 -and (Count_)[0].Id -eq $theirs.Id -and $sw.Elapsed.TotalSeconds -gt 4 -and ($says -join ' ') -match 'Ollama is there but does not answer yet\. This computer is very busy') "$r $($sw.Elapsed) $((Count_).Count) $($says -join ' / ')"
  Check 'it is not ours, so it is never closed' (-not $OS::Ours -and $OS::Finish($cl, $false, [string[]]@()) -eq '' -and -not $theirs.HasExited)
  KillOllama

  foreach ($any in [Net.IPAddress]::Any, [Net.IPAddress]::IPv6Any) {
    $tl = New-Object Net.Sockets.TcpListener $any, $port; $tl.Start(); Mode $oll 'normal'; $r = Try_ 3000; $tl.Stop()
    Check "somebody on $any who never answers: said, and nothing started beside it" ($r -match 'has not answered for 3 seconds, so this computer is too busy' -and (Count_).Count -eq 0) "$r $((Count_).Count)" }
  $theirs = Serve 'dead' '127.0.0.1'; Start-Sleep -Milliseconds 500; $r = Try_ 3000; Check 'one that has just been started and does not listen yet: waited for too' ($r -match 'has not answered' -and (Count_).Count -eq 1) "$r $((Count_).Count)"
  $OS::Young = 0; $r = Try_ 60000; $OS::Young = 3; Check 'one that has long been running somewhere else: said at once' ($r -match "Ollama is running, but not at 127\.0\.0\.1:$port" -and $sw.Elapsed.TotalSeconds -lt 8 -and (Count_).Count -eq 1) "$r $($sw.Elapsed)"
  KillOllama

  Mode $oll 'normal'; $r = Try_ 60000; $i = (New-Object "$NS.Checker" $P).Run($s).Items | Where-Object Id -eq 'running'
  Check 'nobody listens: one is started, and it says whose it is' ($r -eq 'up' -and (Count_).Count -eq 1 -and $OS::Ours -and $i.State -eq 'Ok' -and $i.Detail -match 'This launcher started it and closes it again') "$r $((Count_).Count) $($i.Detail)"
  [void](Try_ 60000); Check 'asked again: still one' ((Count_).Count -eq 1)
  $mine_ = [string[]]@('fake:7b'); Check 'the launcher closes during an evening: it stays' ($OS::Finish($cl, $true, $mine_) -match 'game is still open' -and $OS::Ours)
  $tc = New-Object Net.Sockets.TcpClient '127.0.0.1', $port; $r = $OS::Finish($cl, $false, $mine_); $tc.Close(); Check 'another program is connected: it stays' ($r -match 'another program is connected' -and $OS::Ours) $r
  $cl.Warm('fake:7b', 6144, $none); $r = $OS::Finish($cl, $false, [string[]]@('mistral:7b')); Check 'another program has loaded a model: it stays' ($r -match 'has loaded a model' -and $OS::Ours) $r
  $fo = ([type]"$NS.Paths").Assembly.GetType("$NS.OllamaStarter").GetField('own', [Reflection.BindingFlags]'NonPublic,Static'); $fo.SetValue($null, $null); $gone = -not $OS::Ours; $OS::Remember($P); Check 'the next start of the launcher knows it again' ($gone -and $OS::Ours)
  $r = $OS::Finish($cl, $false, $mine_); for ($k = 0; $k -lt 30 -and (Count_).Count; $k++) { Start-Sleep -Milliseconds 100 }; Check 'nobody else uses it: it is closed with the launcher' ($r -match 'is closed again' -and (Count_).Count -eq 0 -and -not $OS::Ours -and -not (Test-Path "$fake\logs\ollama-started.txt")) "$r $((Count_).Count)"
  }

  if ($Part -eq 'models') {
  Write-Host '--- the models the player has'
  $LS = [type]"$NS.LauncherSettings"; $PF = [type]"$NS.PropsFile"; $WP = [type]"$NS.WriterPicker"; $list = "$oll\fake-models.txt"; $reqs = "$oll\fake-requests.txt"
  Copy-Item (Join-Path $root 'src\llm\data\local_models.json') "$llm\data\local_models.json"; Set-Content "$llm\facadellm\config.py" 'D = {"ollama": {"url": "x", "model": "gemma4:12b", "num_ctx": 6144}}'
  $gpu = New-Object "$NS.GpuInfo"; $gpu.Name = 'RTX 5070'; $gpu.TotalMB = 12227; $gpu.FreeMB = 11690; ([type]"$NS.Checker")::GpuOverride = $gpu; ([type]"$NS.LaunchFlow")::NeedFreeMB = 0
  function Have_([string[]]$l) { [IO.File]::WriteAllText($list, ($l -join "`n") + "`n") }
  # what the installer writes for somebody with Ollama and without Claude: no model is named
  function Fresh_([string]$mode = 'remaster', [string]$more = '') { [IO.File]::WriteAllText($props, "ai.mode=$mode`nai.enabled=true`nai.brain=auto`nai.ollama.url=http://localhost:$port`nai.speaker.grace=kokoro:marlowe`nai.speaker.trip=kokoro:teddy`n$more"); $LS::From($PF::Load($props), $P.DefaultModel()) }
  function Look($s) { $script:r = (New-Object "$NS.Checker" $P).Run($s); $sel = ''; $n = $s.Clone(); if ($n.ModelOpen -and $r.Suggested) { $n.Model = $r.Suggested }; $l = $WP::Choices($n, $r, $P, [ref]$sel); $script:sel = $sel; $script:menu = $l; $script:item = $r.Items | Where-Object Id -eq 'model'; $script:now = $n }
  function Entry($id) { $menu | Where-Object Id -eq $id }
  function Pulls { if (Test-Path $reqs) { @(Select-String -LiteralPath $reqs -Pattern '^/api/pull').Count } else { 0 } }
  function File_($k) { $PF::Load($props).Get($k, '') }
  Have_ @(); Mode $oll 'normal'; $si = New-Object Diagnostics.ProcessStartInfo "$oll\ollama.exe", 'serve'; $si.UseShellExecute = $false; $si.CreateNoWindow = $true; $si.EnvironmentVariables['OLLAMA_HOST'] = "127.0.0.1:$port"; [void][Diagnostics.Process]::Start($si); for ($k = 0; $k -lt 80 -and -not (New-Object "$NS.OllamaClient" "http://localhost:$port").Version(); $k++) { Start-Sleep -Milliseconds 100 }

  $s = Fresh_; Look $s
  Check 'no models: said, not called a missing Gemma' ($s.ModelOpen -and $item.State -eq 'Fail' -and $item.Short -eq 'there are no models in Ollama yet' -and $item.Detail -match '^There are no models in Ollama yet\. Choose Claude or DeepSeek' -and $item.FixLabel -eq 'Get Gemma 4 12B (8 GB)') "$($item.State) $($item.Detail) [$($item.FixLabel)]"
  Check 'the menu asks for a choice; Gemma is an offer with its size' ($sel -eq 'local:?none' -and (Entry $sel).Note -eq 'There are no models in Ollama yet.' -and (Entry 'local:?download').Title -eq 'Get Gemma 4 12B (8 GB)' -and (Entry 'local:?download').Note -match 'Asks before it downloads') "$sel $(($menu | ForEach-Object Id) -join ', ')"

  Have_ @('my-own-tale:Q5_K_M|5000000000'); $s = Fresh_; Look $s
  Check 'one model that nobody has tested: suggested, listed, and said honestly' ($r.Suggested -eq 'my-own-tale:Q5_K_M' -and $sel -eq 'local:my-own-tale:Q5_K_M' -and (Entry $sel).Note -eq 'Suggested from your own models. Not tested with this mod.' -and $item.State -eq 'Ok' -and $item.Detail -match 'Suggested from your own models\. Not tested with this mod\.$') "$($r.Suggested) $sel $((Entry $sel).Note) / $($item.Detail)"
  Check 'nothing is reported as missing' (-not ($r.Items | Where-Object { $_.Parts -contains 'writer' -and $_.State -eq 'Fail' }) -and $r.Key -eq $now.CheckKey) (($r.Items | Where-Object State -eq 'Fail' | ForEach-Object Detail) -join '; ')
  $s.Subtitles = $false; $s.SaveTo($props); Check 'a suggestion is not written down as a choice' ((File_ 'ui.subtitles') -eq 'false' -and [IO.File]::ReadAllText($props) -notmatch 'ai\.ollama\.model') ([IO.File]::ReadAllText($props))
  Mode $game 'normal'; $f = New-Object "$NS.LaunchFlow" $P, (Fresh_ 'enhanced' "ai.speaker.grace=none:`nai.speaker.trip=none:`n"); $f.Game.JavaWaitMs = 4000; $f.Game.SettledMs = 600; $f.Game.PollMs = 150; $cts = New-Object Threading.CancellationTokenSource; $script:hit = $false; $f.Playing = [Action] { $script:hit = $true; $cts.Cancel() }; $r1 = $f.Run($cts.Token); [void](New-Object "$NS.GameProcs" $P).KillLeftovers()
  Check 'PLAY: the evening begins with it, and now it is the choice' ($hit -and (File_ 'ai.ollama.model') -eq 'my-own-tale:Q5_K_M' -and (Select-String -LiteralPath $reqs -Pattern '^/api/chat .*"model":"my-own-tale:Q5_K_M"' -Quiet)) "$($r1.Code) $($r1.Message) $(File_ 'ai.ollama.model')"

  Have_ @('giant:70b|40000000000'); Look (Fresh_)
  Check 'only one that is too large: nothing is suggested, and why' (-not $r.Suggested -and $sel -eq 'local:?none' -and (Entry $sel).Note -eq 'Your model Giant 70B is too big for the RTX 5070.' -and (Entry 'local:giant:70b').Note -match 'Too big for this graphics card' -and $item.Short -eq 'no model on this PC fits the graphics card') "$($r.Suggested) $sel $((Entry $sel).Note) $($item.Short)"
  $r1 = (New-Object "$NS.LaunchFlow" $P, (Fresh_ 'enhanced')).Run($none); $t = $r1.Troubles[0]; Check 'PLAY asks, and offers the tested one' ($r1.Code -eq 'choose' -and $t.Title -eq 'Nobody writes yet' -and $t.Why -match 'too big for the RTX 5070' -and $t.FixLabel -eq 'Get Gemma 4 12B (8 GB)' -and (Procs).Count -eq 0) "$($r1.Code) $($t.Title) $($t.Why) [$($t.FixLabel)]"
  $x = Fresh_; $x.Write('local:giant:70b'); Check 'it can still be chosen' ($x.WriterId -eq 'local:giant:70b' -and -not $x.ModelOpen)

  Have_ @('mistral:latest|4400000000', 'giant:70b|40000000000', 'somebody/new-model:13b-q4_K_M|8000000000', 'llama3:latest|4661211879'); Look (Fresh_)
  Check 'several, without Gemma: the best tested one that fits' ($r.Suggested -eq 'llama3:latest' -and $sel -eq "local:$($r.Suggested)" -and $item.State -eq 'Ok') $r.Suggested
  $all = @($menu | Where-Object Id -like 'local:*' | ForEach-Object Id); Check 'all of them are in the menu, and Gemma comes last, as an offer' ($all.Count -eq 5 -and $all -contains 'local:somebody/new-model:13b-q4_K_M' -and $all[-1] -eq 'local:?download') ($all -join ', ')
  Have_ @('alpha:8b|4700000000', 'beta:14b|8000000000', 'giant:70b|40000000000'); Look (Fresh_); Check 'none of them tested: the largest that fits' ($r.Suggested -eq 'beta:14b') $r.Suggested
  $x = Fresh_ 'remaster' "ai.speaker.grace=breeze:marlowe`n"; Look $x; Check 'beside the acting voices a smaller one' ($r.Suggested -eq 'alpha:8b') $r.Suggested

  Look (Fresh_ 'remaster' "ai.ollama.model=gone:1b`n"); Check 'a chosen model that is gone: asked about, never replaced' (-not $r.Suggested -and $now.Model -eq 'gone:1b' -and $sel -eq 'local:gone:1b' -and $item.State -eq 'Fail' -and $item.Detail -match 'gone:1b is not installed' -and $item.FixLabel -eq 'Pick another') "$($r.Suggested) $sel $($item.Detail) [$($item.FixLabel)]"
  $r1 = (New-Object "$NS.LaunchFlow" $P, (Fresh_ 'remaster' "ai.ollama.model=gone:1b`n")).Run($none); Check 'by PLAY too' ($r1.Code -eq 'choose' -and $r1.Troubles[0].Why -match 'Gone 1B is not installed' -and (File_ 'ai.ollama.model') -eq 'gone:1b') "$($r1.Code) $(File_ 'ai.ollama.model')"
  $gpu.Name = 'GTX 1070 Ti'; $gpu.TotalMB = 8192; $gpu.FreeMB = 7600; Look (Fresh_ 'remaster' "ai.ollama.model=gemma4:12b`n"); Check 'a card with 8 GB: the checklist says that Gemma is too big, and does not offer it' ($item.Detail -match 'It needs 7\.6 GB of graphics memory, and the GTX 1070 Ti can give 7\.4 GB' -and $item.FixLabel -eq 'Pick another' -and -not (Entry 'local:?download')) "$($item.Detail) [$($item.FixLabel)]"
  Look (Fresh_); Check 'there the player''s own smaller model is suggested' ($r.Suggested -eq 'alpha:8b') $r.Suggested
  $gpu.Name = 'RTX 5070'; $gpu.TotalMB = 12227; $gpu.FreeMB = 11690
  Check 'until here nothing was downloaded' ((Pulls) -eq 0) (Pulls)

  Write-Host '--- the only download there is'
  Have_ @(); [void](Fresh_); $CC = [type]"$NS.ClaudeCode"; Window_; $m.Set = $LS::From($PF::Load($props), 'gemma4:12b'); $m.Refresh(); [void](Until { $m.Report -and -not $m.Checking -and -not $m.Outdated }); Pump_ 100; $before = [IO.File]::ReadAllText($props); $box = $sh.Home.Writer.Box
  function Take_($id) { $box.SelectedItem = @($box.Items | Where-Object Id -eq $id)[0] }
  Drive 'A model for Ollama' @({ param($k) $script:o = (Texts $k) -join ' '; Click_ @($k.Children[2].Children)[1]; $true }); Take_ 'local:?download'; [void](Until { $step -ge 1 }); $ok = Drove; Pump_ 300
  Check 'it asks first, and the button names the size' ($ok -and $o -match 'Get Gemma 4 12B\?.*about 8 GB.*You do not need it: every model you already have can write.*Download 8 GB Not now') "$o $($notes -join '; ')"
  Check '"Not now": nothing is downloaded, nothing changes' ((Pulls) -eq 0 -and [IO.File]::ReadAllText($props) -ceq $before -and $box.SelectedItem.Id -eq 'local:?none' -and $m.Fixing.Count -eq 0) "$(Pulls) $($box.SelectedItem.Id)"
  Drive 'A model for Ollama' @({ param($k) Click_ @($k.Children[2].Children)[0]; $true }); Take_ 'local:?download'; [void](Until { $step -ge 1 }); $ok = Drove; [void](Until { $m.Fixing.Count -eq 0 -and (Pulls) -eq 1 -and -not $m.Checking -and -not $m.Outdated }); Pump_ 200
  Check 'one click on "Download 8 GB": it is fetched once, and then it writes' ($ok -and (Pulls) -eq 1 -and (Prop_ 'ai.ollama.model') -eq 'gemma4:12b' -and $box.SelectedItem.Id -eq 'local:gemma4:12b' -and @($box.Items | ForEach-Object Id) -notcontains 'local:?download') "$(Pulls) $(Prop_ 'ai.ollama.model') $($box.SelectedItem.Id) $($m.FixErrors['model'])"
  $m.ResetDefaults(); Pump_ 100; Check '"Reset everything" forgets the choice, so that the best one is suggested again' ($m.Set.ModelOpen -and (Prop_ 'ai.ollama.model') -eq '' -and $LS::From($PF::Load($props), 'x').ModelOpen)
  $w.Close()
  Check 'no other place in the launcher downloads a model' (@(Select-String -Path (Join-Path $root 'src\launcher\*.cs') -Pattern '\.Pull\(').Count -eq 1)
  }

  if ($Part -eq 'private') {
  Write-Host '--- no names in the logs'
  $PV = [type]"$NS.Private"; $long = "$Work\A Rather Long Profile Name"; New-Item -ItemType Directory -Force "$long\AppData\Local" | Out-Null
  $c = New-Object "$NS.Private" 'C:\Users\Alex Smith', 'C:\Users\Alex Smith\AppData\Local', 'C:\Users\Alex Smith\AppData\Roaming', 'Alex', 'HAL-9000'
  foreach ($x in @('Access to the path ''C:\Users\Alex Smith\AppData\Local\x.key'' is denied.', 'Access to the path ''%LOCALAPPDATA%\x.key'' is denied.'), @('c:\users\alex smith\AppData\Roaming\y', '%APPDATA%\y'), @('C:\Users\Alex Smith\Documents\Facade', '%USERPROFILE%\Documents\Facade'),
    @('{"p":"C:\\Users\\Alex Smith\\AppData\\Local\\z"}', '{"p":"%LOCALAPPDATA%\\z"}'), @('file:///C:/Users/Alex Smith/a.py', 'file:///%USERPROFILE%/a.py'), @('D:\Games\Alex\Facade', 'D:\Games\<user>\Facade'), @('D:\Alexandria\Facade', 'D:\Alexandria\Facade'), @('on HAL-9000 as hal-9000\alex', 'on <computer> as <computer>\<user>'),
    @('C:\Users\Josh\a', 'C:\Users\<user>\a'), @('C:\Users\Public\a', 'C:\Users\Public\a'), @('C:\Users\Alex Smithers\a', 'C:\Users\<user>\a'), @('login alex@example.com failed', 'login <e-mail> failed'), @(('key sk-' + 'not-a-key-0123456789 refused'), 'key <key> refused'), @('launch: Problem nojava', 'launch: Problem nojava'), @('', '')) {
    $o = $c.Clean($x[0]); Check "clean: $($x[0])" ($o -ceq $x[1]) $o }
  $short = (New-Object -ComObject Scripting.FileSystemObject).GetFolder($long).ShortPath
  if ($short -ne $long) { $c = New-Object "$NS.Private" $long, "$long\AppData\Local", "$long\AppData\Roaming", 'Alex', 'HAL-9000'; $o = $c.Clean("$short\x and $($short -replace '\\', '\\')\\y"); Check 'the short form of a folder' ($o -ceq '%USERPROFILE%\x and %USERPROFILE%\\y') $o } else { Write-Host '      (this drive has no short names)' }
  $f = ([type]"$NS.Paths").Assembly.GetType("$NS.Program").GetField('paths', [Reflection.BindingFlags]'NonPublic,Static'); $f.SetValue($null, $P.PSObject.BaseObject); New-Item -ItemType Directory -Force "$fake\logs" | Out-Null
  ([type]"$NS.Program")::Log("crash: Could not find file '$env:LOCALAPPDATA\FacadeRemastered\deepseek.key' ($env:USERPROFILE\Desktop, $($env:APPDATA -replace '\\', '\\'), $env:COMPUTERNAME)")
  $t = Get-Content "$fake\logs\launcher.log" -Raw; Check 'launcher.log holds neither the user nor the computer' ($t -match '%LOCALAPPDATA%\\FacadeRemastered.*%USERPROFILE%\\Desktop' -and $t -notmatch [regex]::Escape("\$env:USERNAME") -and $t -notmatch [regex]::Escape($env:COMPUTERNAME)) $t
  Set-Content "$fake\util\build_voice.ps1" 'Write-Output "downloading to $env:USERPROFILE\x on $env:COMPUTERNAME"; exit 3'
  $said = New-Object 'Collections.Generic.List[string]'; $e = (New-Object "$NS.Fixer" $P).Run('voice', (Settings 'Remaster'), [Delegate]::CreateDelegate([Action[string]], $said, 'Add'), $none); $t = Get-Content "$fake\logs\launcher-build_voice.log" -Raw
  Check 'nor does the log of a repair' ($e -match 'did not work' -and $t -match 'downloading to %USERPROFILE%\\x on <computer>') $t
  }
} catch { $script:fail++; Write-Host "FAIL  $Part stopped: $_ $($_.InvocationInfo.PositionMessage)"
} finally {
  $onScreen = @(([type]"$NS.Backstage")::Seen); Check 'no window of this test was ever on a monitor' ($onScreen.Count -eq 0) ($onScreen -join ' / ')
  if ($srv -and -not $srv.HasExited) { $srv.Kill() }
  KillOllama
  Procs | Stop-Process -Force
  if (Test-Path "$game\textures") { try { [IO.Directory]::Delete("$game\textures", $false) } catch { } }
  if (-not $KeepRoot) { Start-Sleep 1; Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue }
}
if ($script:done -lt 2) { Write-Host "FAIL  $Part checked nothing"; exit 1 }
exit $script:fail
