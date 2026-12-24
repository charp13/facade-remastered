param(
  [Parameter(Mandatory = $true)][string]$Exe,        # Facade-Remastered-Setup.exe
  [Parameter(Mandatory = $true)][string]$Game,       # an unmodified game; it is only read, and compared at the end
  [string]$Work = 'C:\FacadeTest',                   # about 1.5 GB
  [string]$Downloads = '',                           # folder with files that were fetched before
  [string]$Python = 'python',
  [ValidateSet('all', 'first', 'second')][string]$Part = 'all'       # two halves for running side by side, each with its own -Work; the second one makes its own installation
)
$ErrorActionPreference = 'Stop'
# Installs, stops, breaks, repairs, changes, updates and removes a real installation, through the silent mode, in a folder whose name has a space and an
# accent. No shortcuts, no registry. Fetches about 90 MB unless -Downloads is given. The voices are tested elsewhere (src\llm\tools\voice_test.py).
$fail = 0; $t0 = Get-Date
function Check([string]$name, $ok, $info = '') { if ($ok -eq $true) { Write-Host ("ok    {0}  ({1:n0} s)" -f $name, ((Get-Date) - $t0).TotalSeconds) } else { $script:fail++; Write-Host "FAIL  $name  $info" } }
$e2 = [char]0xe9
$to = Join-Path $Work "Mein Spiel ${e2}t$e2"
if (Test-Path -LiteralPath $to) { throw "$to exists: remove it first" }
New-Item -ItemType Directory -Force -Path $Work | Out-Null; $Work = (Get-Item -LiteralPath $Work).FullName
$keys = Join-Path $Work 'keys'; New-Item -ItemType Directory -Force -Path $keys | Out-Null; Set-Content -LiteralPath "$keys\deepseek.key" 'x'; Set-Content -LiteralPath "$keys\other.txt" 'x'
$base = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))        # the folder with src and util
$owned = ''; $local = ''; if ($Downloads) { $local = '--downloads "' + $Downloads + '"' }
# small files that stand for the Kokoro models, with their own list of sums; everything else in the list is as it is
function StandIn([string]$dir) {
  [void](New-Item -ItemType Directory -Force -Path $dir); $j = Get-Content -LiteralPath "$base\src\setup\downloads.json" -Raw | ConvertFrom-Json; $n = 3
  $j.kokoro = @(foreach ($d in $j.kokoro) { $b = New-Object byte[] (2000000 * $n); (New-Object Random $n).NextBytes($b); $n--; $f = Join-Path $dir ($d.url -split '/')[-1]; [IO.File]::WriteAllBytes($f, $b); [IO.File]::SetLastWriteTime($f, [DateTime]'2020-02-02'); @{ url = $d.url; size = $b.Length; sha256 = (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLower() } })
  [IO.File]::WriteAllText("$Work\list.json", ($j | ConvertTo-Json -Depth 6))
}
function Begin([string]$more, [string]$exe = $Exe, [string]$target = $to, [string]$name = 'out') {
  # Start-Process, because the program has no console of its own
  $t = ''; if ($target) { $t = '--target "' + $target + '"' }
  Start-Process -FilePath $exe -ArgumentList "--silent $t --no-shortcuts --keys `"$keys`" --owned `"$owned`" $local $more" -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $Work "$name.txt")
}
function Finish($p, [string]$name = 'out') {
  $h = $p.Handle; $p.WaitForExit(); $o = Join-Path $Work "$name.txt"
  $script:out = [string](Get-Content -LiteralPath $o -Encoding UTF8 -Raw); $script:last = [string](Get-Content -LiteralPath $o -Encoding UTF8 | Select-Object -Last 1); $p.ExitCode
}
function Setup([string]$more, [string]$exe = $Exe, [string]$target = $to) { Finish (Begin $more $exe $target) }
function State { (Get-Content -LiteralPath "$to\util\setup\installed.json" -Raw -Encoding UTF8 | ConvertFrom-Json) }
function Tree([string]$d) { @(Get-ChildItem -LiteralPath $d -Recurse -File -Force | ForEach-Object { "$($_.FullName.Substring($d.Length))|$($_.Length)|$($_.LastWriteTimeUtc.Ticks)" }) }
function Same($a, $b) { -not (Compare-Object @($a) @($b)) }
function Hash([string]$rel) { (Get-FileHash -LiteralPath "$to\$rel" -Algorithm SHA256).Hash.ToLower() }
function Put([string]$rel, [string]$text) { [void](New-Item -ItemType Directory -Force -Path (Split-Path -Parent "$to\$rel")); [IO.File]::WriteAllText("$to\$rel", $text) }
$before = Tree $Game
function Mine { (Get-Content -LiteralPath "$to\util\mod\facademod.properties" -Raw) -match 'mine=1' -and (Test-Path -LiteralPath "$to\util\mod\scripts\mine.json") -and (Test-Path -LiteralPath "$to\stageplays\mine.txt") -and (Test-Path -LiteralPath "$to\unknown.txt") }

if ($Part -ne 'second') {
Write-Host '--- refusals: nothing may be written'
$c = Setup "--game `"$Work`" --parts picture"; Check 'no game there: refused with 3' ($c -eq 3 -and -not (Test-Path -LiteralPath $to)) "$c $last"
$c = Setup "--game `"$Game`" --parts nonsense"; Check 'unknown part: refused' ($c -eq 1) "$c $last"
# as another program starts it: with nowhere to write to (seen: all was done, and then it ended with -532462766)
$q = Start-Process -FilePath $Exe -ArgumentList "--silent --plan --target `"$to`" --game `"$Game`" --parts picture --keys `"$keys`" --owned `"`"" -PassThru -WindowStyle Hidden; [void]$q.Handle; $q.WaitForExit(); Check 'without a file or a console to write to: ends properly as well' ($q.ExitCode -eq 0) $q.ExitCode
$c = Setup "--game `"$Game`" --parts picture --free 900000000"; Check 'not enough room: refused with 4, says how much' ($c -eq 4 -and $last -like '*are needed*900 MB are free*' -and -not (Test-Path -LiteralPath $to)) "$c $last"
$c = Setup "--game `"$Game`" --parts picture" $Exe "$Game\util\mod game"; Check 'inside the original game: refused with 6' ($c -eq 6 -and $last -like '*inside a copy of the game*') "$c $last"
$c = Setup "--game `"$Game`" --parts picture" $Exe "$env:ProgramFiles\Facade Remastered test"; Check 'inside Program Files: refused with 6' ($c -eq 6 -and -not (Test-Path -LiteralPath "$env:ProgramFiles\Facade Remastered test")) "$c $last"
$was = $env:OneDrive; $env:OneDrive = "$Work\cloud"; $c = Setup "--game `"$Game`" --parts picture" $Exe "$Work\cloud\Documents\Facade"; $env:OneDrive = $was; Check 'inside OneDrive: refused with 6' ($c -eq 6 -and $last -like '*OneDrive*' -and -not (Test-Path -LiteralPath "$Work\cloud")) "$c $last"
New-Item -ItemType Directory -Force -Path "$Work\foreign\util\mod" | Out-Null; Set-Content -LiteralPath "$Work\foreign\util\mod\a.txt" 'x'; Set-Content -LiteralPath "$Work\foreign\readme.txt" 'x'; $f1 = Tree "$Work\foreign"
$c = Setup "--game `"$Game`" --parts picture" $Exe "$Work\foreign"; Check 'a folder with other files: refused with 6' ($c -eq 6 -and (Same $f1 (Tree "$Work\foreign"))) "$c $last"
$c = Setup '--uninstall --also-mine' $Exe "$Work\foreign"; Check 'removing from a folder that is no installation: refused, nothing deleted' ($c -eq 6 -and (Same $f1 (Tree "$Work\foreign"))) "$c $last"
$c = Setup '--uninstall --also-mine' $Exe $Game; Check 'removing the original game: refused' ($c -eq 6 -and (Test-Path -LiteralPath "$Game\util\sources\facade\animEngineDLL.dll")) "$c $last"
$c = Setup '--uninstall --also-mine' $Exe 'C:\'; Check 'removing a whole drive: refused' ($c -eq 6) "$c $last"

Write-Host '--- installing: stopped, disk full, two at once'
$c = Setup "--game `"$Game`" --parts picture --plan"; $need1 = ($out | ConvertFrom-Json).disk
$c = Setup "--game `"$Game`" --parts picture --cancel-after 6000"; Check 'stopped: 2, nothing claimed that is not done' ($c -eq 2 -and -not (State).units.game) "$c $last"
$c = Setup "--game `"$Game`" --parts picture --full-after 60000000"; Check 'disk full while copying: 4 in plain words, nothing claimed' ($c -eq 4 -and $last -like 'The disk is full*' -and -not (State).units.game) "$c $last"
$n = @(Get-ChildItem -LiteralPath "$to\util" -Recurse -File).Count; $c = Setup "--game `"$Game`" --parts picture --plan"; $need2 = ($out | ConvertFrom-Json).disk; Check "what is there no longer counts as room needed ($n files)" ($need2 -lt $need1) "$need1 $need2"
$p = Begin "--game `"$Game`" --parts picture,ai"; for ($i = 0; $i -lt 200 -and -not (Test-Path -LiteralPath "$to\util\setup\lock"); $i++) { Start-Sleep -Milliseconds 50 }
$q = Begin "--game `"$Game`" --parts picture" $Exe $to 'second'; $c2 = Finish $q 'second'; $l2 = $last; $r = Begin '--uninstall' $Exe $to 'third'; $c3 = Finish $r 'third'; $l3 = $last
$c = Finish $p; Check 'a second installer in the same folder: refused with 5' ($c2 -eq 5 -and $l2 -like 'Another installer*') "$c2 $l2"; Check 'removing in the meantime: refused with 5' ($c3 -eq 5) "$c3 $l3"
Check 'the first one goes on where it was and finishes' ($c -eq 0) "$c $last"
Check 'the state names the finished steps' ((((State).units.PSObject.Properties.Name | Sort-Object) -join ',') -eq 'end,game,mod,picture,python,slots') ((State).units | Out-String)
$has = State; $c = Setup '--add qwen --accept-licences --plan'; Check "the launcher can read what this installer can bring: $($has.offers -join ', ')" ((($has.offers | Where-Object { $_ -in 'picture', 'ai', 'kokoro' }) -join ',') -eq 'picture,ai,kokoro' -and ($has.offers -contains 'qwen') -eq ($c -eq 0)) "$c $last"
if ($has.offers -notcontains 'qwen') { Check 'a part that is not in this installer: refused, says why' ($c -eq 1 -and $last -like 'qwen: *installer*') "$c $last" }
Check 'nothing half-finished is left' (@(Get-ChildItem -LiteralPath $to -Recurse -File -Force | Where-Object { $_.Name -like '*.fr-new' -or $_.Name -eq 'lock' }).Count -eq 0 -and -not (Test-Path -LiteralPath "$to\util\setup\downloads"))

Write-Host '--- what is there'
$spec = Get-Content -LiteralPath "$base\src\setup\patches.json" -Raw | ConvertFrom-Json
Check 'engine as known' ((Hash $spec.engine.file) -eq $spec.engine.after)
foreach ($m in $spec.made.PSObject.Properties) { Check "$(Split-Path -Leaf $m.Name) as known" ((Hash $m.Name) -eq $m.Value) }
Check 'Java itself is unchanged' ((Hash 'util\j2re1.4.2_06\lib\rt.jar') -eq (Get-FileHash -LiteralPath "$Game\util\j2re1.4.2_06\lib\rt.jar" -Algorithm SHA256).Hash.ToLower())
$o = & $Python "$base\util\make_release.py" paths $to | Out-String; Check 'every file that the launcher, the game and the AI helper open is there' ($LASTEXITCODE -eq 0) $o
$slots = Get-Content -LiteralPath "$to\util\mod\llm\data\slots.json" -Raw -Encoding UTF8 | ConvertFrom-Json; Check 'voice slots: 72 each, in this folder' ($slots.grace.Count -eq 72 -and $slots.trip.Count -eq 72 -and $slots.soundsDir -eq "$to\util\sources\facade\Sounds".Replace('\', '/')) $slots.soundsDir
Check 'dialogue read from the player''s copy' ((Get-Item -LiteralPath "$to\util\mod\llm\data\lines.jsonl").Length -gt 4000000)
$py = "$to\util\mod\llm\venv\Scripts\python.exe"
$o = & $py -c "import sys, numpy, win32crypt, win32com.client; print(all(p.lower().startswith(sys.argv[1].lower()) for p in sys.path))" $to; Check 'its Python only looks into its own folder' ($o -eq 'True') $o
$o = & $py -c "import sys; sys.stdout.reconfigure(encoding='utf-8'); import facadellm.scene, facadellm.server, facadellm.drama, facade_llm as f; print(f.find_mod_root(f.BASE).encode('unicode_escape').decode())" 2>&1 | Out-String; Check 'the AI helper loads and knows its folder' ($o.Trim() -eq $to.Replace('\', '\\').Replace([string]$e2, '\xe9')) $o
$sp = "$to\util\mod\llm\venv\Scripts\Lib\site-packages"; $was = $env:TEMP, $env:TMP; [void](New-Item -ItemType Directory -Force -Path "$Work\tmp"); $env:TEMP = $env:TMP = "$Work\tmp"
$o = & $py -c "import win32com, win32com.client as c; c.gencache.EnsureDispatch('SAPI.SpVoice'); print(win32com.__gen_path__.encode('unicode_escape').decode())"; $env:TEMP, $env:TMP = $was; Check 'the Windows voices keep their notes in the installation, not in the temporary folder' ($o -like '*\\venv\\Scripts\\Lib\\site-packages\\win32com\\gen_py' -and -not (Test-Path -LiteralPath "$Work\tmp\gen_py")) $o
Check 'tests and headers of the packages stayed out, their licences came along' (-not (Test-Path -LiteralPath "$sp\pythonwin\pywin") -and -not (Test-Path -LiteralPath "$sp\numpy\_core\tests") -and (Test-Path -LiteralPath "$sp\pythonwin\license.txt") -and (Test-Path -LiteralPath "$sp\win32\license.txt") -and @(Get-ChildItem -LiteralPath (Get-ChildItem -LiteralPath $sp -Directory -Filter 'numpy-*.dist-info').FullName -Recurse -File -Filter '*LICENSE*').Count -gt 5)
$p = Start-Process -FilePath "$to\Facade Remastered.exe" -ArgumentList '--selfcheck' -PassThru -WindowStyle Hidden -RedirectStandardOutput "$Work\out.txt"; [void](Finish $p); $j = $out | ConvertFrom-Json; $bad = @($j.checks | Where-Object { $_.state -eq 'fail' -and $_.id -notin 'claude', 'cloud', 'ollama', 'model', 'voice', 'winvoice', 'game', 'memory', 'vram', 'fit' }); Check 'the launcher finds nothing wrong with the installation' ($j.root -eq $to -and $bad.Count -eq 0) ($bad | Out-String)
Check 'the log has no names in it' (-not ((Get-Content -LiteralPath "$to\logs\setup.log" -Raw) -match ('[\\/]' + [regex]::Escape($env:USERNAME) + '\b')))

Write-Host '--- broken, then repaired'
Put 'util\mod\facademod.properties' "ai.mode=enhanced`r`nmine=1`r`n"; Put 'util\mod\scripts\mine.json' '{}'; Put 'stageplays\mine.txt' 'x'; Put 'unknown.txt' 'x'
Remove-Item -LiteralPath "$to\util\sources\facade\DINPUT8.dll", "$to\util\mod\facade\ModStage.class", "$to\util\sources\facade\textures" -Recurse -Force
[IO.File]::WriteAllBytes("$to\util\classes\facade\Main.class", [byte[]]@(1, 2, 3)); Put 'util\sources\facade\animEngineDLL.dll' 'broken'; Put 'util\mod\llm\venv\Scripts\Lib\site-packages\h11\_util.py' 'broken'
$same = [IO.File]::ReadAllBytes("$to\util\classes\facade\util\DAType.class"); $same[100] = $same[100] -bxor 1; [IO.File]::WriteAllBytes("$to\util\classes\facade\util\DAType.class", $same)       # damaged, but as long as before
Put 'util\mod\llm\prompts\always.md' 'broken'; foreach ($f in 'util\mod\llm\prompts\always.md', 'util\sources\facade\animEngineDLL.dll', 'util\classes\facade\Main.class', 'util\setup\installed.json', 'util\mod\llm\venv\Scripts\Lib\site-packages\h11\_util.py') { (Get-Item -LiteralPath "$to\$f").IsReadOnly = $true }
$n = 7 + @(Get-ChildItem -LiteralPath "$Game\util\sources\facade\textures" -Recurse -File).Count
$c = Setup '--repair'; Check "repair: done, also with files that are write-protected; says how many it mended ($n)" ($c -eq 0 -and $out -like "*$n files were damaged or missing and have been replaced*") "$c $($out -split "`n" | Select-Object -Last 3)"
Check 'repair: everything is back' ((Hash $spec.engine.file) -eq $spec.engine.after -and (Test-Path -LiteralPath "$to\util\sources\facade\DINPUT8.dll") -and (Test-Path -LiteralPath "$to\util\mod\facade\ModStage.class") -and @(Get-ChildItem -LiteralPath "$to\util\sources\facade\textures" -Recurse -File).Count -eq @(Get-ChildItem -LiteralPath "$Game\util\sources\facade\textures" -Recurse -File).Count -and (Get-Item -LiteralPath "$to\util\mod\llm\venv\Scripts\Lib\site-packages\h11\_util.py").Length -gt 1000 -and (Get-Item -LiteralPath "$to\util\mod\llm\prompts\always.md").Length -gt 10)
Check 'repair: a damaged file of the right length is found' ((Hash 'util\classes\facade\util\DAType.class') -eq (Get-FileHash -LiteralPath "$Game\util\classes\facade\util\DAType.class" -Algorithm SHA256).Hash.ToLower())
Check 'repair: the player''s things are as they were' (Mine)
$c = Setup '--repair'; Check 'once more: everything was in order' ($c -eq 0 -and $out -like '*Everything was in order.*') "$c $($out -split "`n" | Select-Object -Last 3)"
Remove-Item -LiteralPath "$to\util\mod\FacadeOverlayHelper.exe"; $c = Setup '--repair mod' "$to\util\setup\setup.exe" ''; Check 'the installed copy repairs one part, as the launcher asks it to' ($c -eq 0 -and (Test-Path -LiteralPath "$to\util\mod\FacadeOverlayHelper.exe")) "$c $last"
# a real write error: Windows refuses to write in one folder
Put 'util\mod\llm\prompts\always.md' 'broken'; & icacls "$to\util\mod\llm\prompts" /deny '*S-1-1-0:(OI)(CI)(WD,AD,DE,DC)' | Out-Null
$c = Setup '--repair mod'; $l1 = $last; & icacls "$to\util\mod\llm\prompts" /remove:d '*S-1-1-0' /T | Out-Null; Check 'Windows refuses to write: 1, says which file' ($c -eq 1 -and $l1 -like '*always.md*' -and -not (State).units.mod) "$c $l1"
$c = Setup ''; Check 'and the next try finishes it' ($c -eq 0 -and (State).units.mod -and (Get-Item -LiteralPath "$to\util\mod\llm\prompts\always.md").Length -gt 10) "$c $last"
}
if ($Part -eq 'second') {
  $c = Setup "--game `"$Game`" --parts picture,ai"; Check 'installed for the second half' ($c -eq 0) "$c $last"
  Put 'util\mod\facademod.properties' "ai.mode=enhanced`r`nmine=1`r`n"; Put 'util\mod\scripts\mine.json' '{}'; Put 'stageplays\mine.txt' 'x'; Put 'unknown.txt' 'x'
  $py = "$to\util\mod\llm\venv\Scripts\python.exe"
}
if ($Part -ne 'first') {
Write-Host '--- the note of what is installed is damaged'
[IO.File]::WriteAllBytes("$to\util\setup\installed.json", (New-Object byte[] 700)); $c = Setup '--plan --find ""'; $j = $out | ConvertFrom-Json; Check 'one copy damaged: the other one is used' ($c -eq 0 -and ($j.parts -join ',') -eq 'picture,ai') $out
[IO.File]::WriteAllBytes("$to\util\setup\installed.copy.json", (New-Object byte[] 700)); $c = Setup '--plan --find ""'; $j = $out | ConvertFrom-Json; Check 'both damaged: the parts are known from the lists' ($c -eq 0 -and ($j.parts -join ',') -eq 'picture,ai') $out
$c = Setup '--find ""'; Check 'and everything is compared and noted again, without the original game and without a download' ($c -eq 0 -and ((State).parts -join ',') -eq 'picture,ai' -and (State).units.game -eq '1.1' -and -not (State).check -and (Mine)) "$c $last"

Write-Host '--- the folder is moved, the original game is gone'
$old = $to; $to = Join-Path $Work 'moved'; [IO.Directory]::Move($old, $to)
$s = State; $s.source = "$Work\no such folder"; [IO.File]::WriteAllText("$to\util\setup\installed.json", ($s | ConvertTo-Json -Depth 5 -Compress))
$c = Setup '--repair --find ""' "$to\util\setup\setup.exe" ''; $slots = Get-Content -LiteralPath "$to\util\mod\llm\data\slots.json" -Raw -Encoding UTF8 | ConvertFrom-Json; Check 'moved: repair adjusts the paths, without the original game' ($c -eq 0 -and $out -like '*new place of the folder*' -and $slots.soundsDir -eq "$to\util\sources\facade\Sounds".Replace('\', '/') -and (State).root -eq $to) "$c $last $($slots.soundsDir)"
Remove-Item -LiteralPath "$to\util\sources\facade\general.map"; $c = Setup '--repair --find ""'; Check 'a file of the game is missing and the original too: 3, says so' ($c -eq 3 -and $last -like '*One file of the game is missing*') "$c $last"
$c = Setup "--repair --game `"$Game`""; Check 'with the original it works again' ($c -eq 0 -and (Test-Path -LiteralPath "$to\util\sources\facade\general.map")) "$c $last"
[IO.Directory]::Move($to, $old); $to = $old; $c = Setup '--find ""'; Check 'moved back' ($c -eq 0 -and (State).root -eq $to) "$c $last"

Write-Host '--- a folder in the installation is a link to another place'
$an = "$to\util\sources\facade\animation"; [IO.Directory]::Move($an, "$Work\elsewhere"); New-Item -ItemType Junction -Path $an -Target "$Work\elsewhere" | Out-Null; $l1 = Tree "$Work\elsewhere"
$c = Setup '--repair'; Check 'repair: refused with 6, names the folder' ($c -eq 6 -and $last -like '*util\sources\facade\animation*') "$c $last"
$c = Setup '--parts ai'; Check 'change: refused with 6' ($c -eq 6 -and ((State).parts -join ',') -eq 'picture,ai') "$c $last"
$ErrorActionPreference = 'Continue'; $o = & $py "$to\util\build_slots.py" 2>&1 | Out-String; $c = $LASTEXITCODE; $ErrorActionPreference = 'Stop'; Check 'build_slots.py: refused as well' ($c -ne 0 -and $o -like '*is a link to*') "$c $o"
Check 'nothing behind the link was changed' (Same $l1 (Tree "$Work\elsewhere"))
[IO.Directory]::Delete($an, $false); [IO.Directory]::Move("$Work\elsewhere", $an)

Write-Host '--- changing and updating'
$c = Setup '--parts ai'; Check 'a part is taken away' ($c -eq 0 -and -not (Test-Path -LiteralPath "$to\util\sources\facade\DINPUT8.dll") -and -not (State).units.picture) "$c $last"
$c = Setup '--add picture'; Check 'and comes back' ($c -eq 0 -and (Test-Path -LiteralPath "$to\util\sources\facade\DINPUT8.dll")) "$c $last"
if ($Downloads) {        # a voice whose model files the player already has; the address for the models answers nothing
  StandIn "$Work\mine"; $owned = "$Work\mine"; $m1 = Tree "$Work\mine"; $h1 = @(Get-ChildItem -LiteralPath "$Work\mine" -File | Get-FileHash | ForEach-Object { $_.Hash }); $with = "--list `"$Work\list.json`" --mirror http://127.0.0.1:9/"; $model = "$to\util\mod\llm\voice\models\kokoro-v1.0.onnx"
  $c = Setup "--add kokoro $with"; Check 'a voice is added with the player''s own model files: nothing is downloaded' ($c -eq 0 -and $out -like '*kokoro-v1.0.onnx is already on this PC*' -and (Test-Path -LiteralPath $model) -and @(& fsutil hardlink list $model).Count -eq 2) "$c $last"
  Remove-Item -LiteralPath $model; $c = Setup "--repair $with"; Check 'repair takes it from there again' ($c -eq 0 -and (Test-Path -LiteralPath $model) -and $out -like '*One file was damaged or missing*') "$c $last"
  $c = Setup "--parts picture,ai $with"; $h2 = @(Get-ChildItem -LiteralPath "$Work\mine" -File | Get-FileHash | ForEach-Object { $_.Hash })
  Check 'taken away again: the player''s own files are as before (content, names, times)' ($c -eq 0 -and -not (Test-Path -LiteralPath $model) -and (Same $m1 (Tree "$Work\mine")) -and (Same $h1 $h2)) "$c $last"; $owned = ''
}
$s = State; $s.version = '9.0.0'; [IO.File]::WriteAllText("$to\util\setup\installed.json", ($s | ConvertTo-Json -Depth 5 -Compress)); $c = Setup '--repair'; Check 'an older program does not touch a newer installation' ($c -eq 1 -and $last -like 'This program is older*9.0.0*' -and (State).version -eq '9.0.0') "$c $last"
$s.version = [string](Get-Content -LiteralPath "$base\src\setup\release.json" -Raw | ConvertFrom-Json).version; [IO.File]::WriteAllText("$to\util\setup\installed.json", ($s | ConvertTo-Json -Depth 5 -Compress))
# an older version: one file differs, one is no longer part of the new one
Put 'util\mod\llm\prompts\always.md' 'old'; Put 'util\mod\llm\prompts\gone.md' 'old'; Add-Content -LiteralPath "$to\util\setup\files\core.txt" "0 util\mod\llm\prompts\gone.md"
$s = State; $s.version = '0.9.0'; $s.units.mod = 'older'; [IO.File]::WriteAllText("$to\util\setup\installed.json", ($s | ConvertTo-Json -Depth 5 -Compress))
$held = [IO.File]::Open("$to\util\mod\llm\prompts\always.md", 'Open', 'Read', 'None'); $c = Setup ''; $held.Close(); Check 'update with a file in use: says so, the old version is complete' ($c -eq 1 -and $last -like '*always.md*' -and (Get-Content -LiteralPath "$to\util\mod\llm\prompts\always.md") -eq 'old' -and (Test-Path -LiteralPath "$to\Facade Remastered.exe")) "$c $last"
$held = [IO.File]::Open("$to\util\mod\llm\prompts\always.md", 'Open', 'Read', 'None'); $p = Begin ''; Start-Sleep -Milliseconds 2500; $held.Close(); $c = Finish $p; Check 'update with a file that is only held for a moment: waits, done' ($c -eq 0 -and (State).version -ne '0.9.0' -and (Get-Content -LiteralPath "$to\util\mod\llm\prompts\always.md" -Raw) -notmatch '^old' -and -not (Test-Path -LiteralPath "$to\util\mod\llm\prompts\gone.md")) "$c $last"
Check 'update: the player''s things are as they were' (Mine)

Write-Host '--- the game is open'
Copy-Item -LiteralPath "$env:WINDIR\System32\PING.EXE" -Destination "$to\util\sources\facade\java.exe"; $j = Start-Process -FilePath "$to\util\sources\facade\java.exe" -ArgumentList '-n', '600', '127.0.0.1' -PassThru -WindowStyle Hidden
$c = Setup '--repair'; Check 'nothing is changed while the game runs' ($c -eq 5) "$c $last"; $c = Setup '--uninstall'; Check 'and nothing removed' ($c -eq 5 -and (Test-Path -LiteralPath "$to\Facade Remastered.exe")) "$c $last"
Stop-Process -Id $j.Id -Force; $j.WaitForExit(); Start-Sleep -Milliseconds 300; Remove-Item -LiteralPath "$to\util\sources\facade\java.exe"

Write-Host '--- removing'
[void](New-Item -ItemType Directory -Force -Path "$Work\outside"); Set-Content -LiteralPath "$Work\outside\keep.txt" 'x'; [void](New-Item -ItemType Directory -Force -Path "$to\util\mod\llm\tmp"); New-Item -ItemType Junction -Path "$to\util\mod\llm\tmp\link" -Target "$Work\outside" | Out-Null
$held = [IO.File]::Open("$to\util\sources\facade\general.map", 'Open', 'Read', 'None')
$c = Setup '--uninstall'; $held.Close(); Check 'a file is in use: says so and can be tried again' ($c -eq 1 -and $last -like 'Not everything could be removed*' -and (Test-Path -LiteralPath "$to\util\setup\installed.json")) "$c $last"
# the way Windows' list of programs does it: with the installation's own program, which goes on from the temporary folder
$c = Setup '--uninstall' "$to\util\setup\setup.exe" ''; $o = ''; for ($i = 0; $i -lt 240 -and $o -notlike '*Removed.*' -and $o -notlike '*. *'; $i++) { Start-Sleep -Milliseconds 500; $o = [string](Get-Content -LiteralPath "$Work\out.txt" -Encoding UTF8 -Raw) }        # it writes its last line when it is done
Check 'removed by its own program; what is the player''s and what is unknown stays' ($c -eq 0 -and $o -like '*Removed.*' -and ((Get-ChildItem -LiteralPath $to -Recurse -File | Where-Object { $_.FullName -notlike '*\tmp\link\*' } | ForEach-Object { $_.Name } | Sort-Object) -join ',') -eq 'facademod.properties,mine.json,mine.txt,unknown.txt') ("$c $o " + (Get-ChildItem -LiteralPath $to -Recurse -File | Select-Object -First 9 | ForEach-Object { $_.FullName }) -join "`n")
Check 'a linked folder is named as left, what is behind it is untouched' ($o -like '*left: util\mod\llm\tmp\link (a link*' -and (Test-Path -LiteralPath "$Work\outside\keep.txt")) $o; Check 'the keys are untouched' (Test-Path -LiteralPath "$keys\deepseek.key")
for ($i = 0; $i -lt 300 -and (Test-Path -Path "$([IO.Path]::GetTempPath())facade-remove-*"); $i++) { Start-Sleep -Milliseconds 500 }; Check 'its copy in the temporary folder is gone' (-not (Test-Path -Path "$([IO.Path]::GetTempPath())facade-remove-*"))
$c = Setup '--uninstall'; Check 'a second time: nothing to remove' ($c -eq 6) "$c $last"
[IO.Directory]::Delete("$to\util\mod\llm\tmp\link", $false)

Write-Host '--- and back again'
$c = Setup '--plan --find ""' $Exe ''; Check 'with an unknown file in it, the old place is not proposed' ($c -eq 0 -and ($out | ConvertFrom-Json).target -ne $to) $out
Remove-Item -LiteralPath "$to\unknown.txt"; $c = Setup '--plan --find ""' $Exe ''; Check 'without a word about parts: picture and live evenings, no voice model' ($c -eq 0 -and (($out | ConvertFrom-Json).parts -join ',') -eq 'picture,ai' -and ($out | ConvertFrom-Json).download -lt 60000000) $out
$c = Setup '--plan --find ""' $Exe ''; $here = $c -eq 0 -and ($out | ConvertFrom-Json).target -eq $to; Check 'the place with the player''s things is proposed again' $here $out
if ($here) {
  $c = Setup "--game `"$Game`" --parts picture"; Check 'installed there again; says that the things from before are used' ($c -eq 0 -and $out -like '*settings from before are still here and will be used.*') "$c $last"
  Check 'the stageplays and settings are the ones from before' ((Get-Content -LiteralPath "$to\util\mod\facademod.properties" -Raw) -match 'mine=1' -and (Test-Path -LiteralPath "$to\stageplays\mine.txt") -and (Test-Path -LiteralPath "$to\util\mod\scripts\mine.json"))
  $c = Setup '--uninstall --also-mine'; Check 'removed with everything: nothing stays' ($c -eq 0 -and -not (Test-Path -LiteralPath $to) -and -not (Test-Path -LiteralPath "$keys\kept-place.txt")) "$c $last"
}
}
Check 'the original game is exactly as before (names, sizes, times)' (Same $before (Tree $Game))
Write-Host $(if ($fail) { "$fail failed; the test folder stays: $Work" } else { "All installation tests passed; $Work can be deleted" })
exit $fail
