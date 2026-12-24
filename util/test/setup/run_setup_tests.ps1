param(
  [Parameter(Mandatory = $true)][string]$Exe,      # Facade-Remastered-Setup.exe
  [string]$Game = '',                              # unmodified game; without it only the parts that need none
  [string]$Work = (Join-Path ([IO.Path]::GetTempPath()) 'facade-setup-test'),
  [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
# Tests of the installer's building blocks: patches, downloads that go wrong, places, advice for different computers, removing.
# Everything happens in $Work. No shortcuts, no registry, no real downloads, and the player's keys and installations are not looked at.
$fail = 0
function Check([string]$name, [bool]$ok, $info = '') { if ($ok) { Write-Host "ok    $name" } else { $script:fail++; Write-Host "FAIL  $name  $info" } }
if (Test-Path -LiteralPath $Work) { Remove-Item -LiteralPath $Work -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Work | Out-Null
$copy = Join-Path $Work 'setup.exe'; Copy-Item -LiteralPath $Exe -Destination $copy
[void][Reflection.Assembly]::LoadFrom($copy)
$S = 'FacadeSetup'
$Files = [type]"$S.Files"; $Fetch = [type]"$S.Fetch"; $Patches = [type]"$S.Patches"; $Parts = [type]"$S.Parts"; $Machine = [type]"$S.Machine"; $Inst = [type]"$S.Installer"; $GameF = [type]"$S.GameFolder"; $Unpack = [type]"$S.Unpack"; $Log = [type]"$S.Log"
$none = [Threading.CancellationToken]::None
function Fails([scriptblock]$b) { try { & $b; $null } catch { $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }; $e } }

Write-Host '--- downloads'
$www = Join-Path $Work 'www'; $dl = Join-Path $Work 'dl'; New-Item -ItemType Directory -Force -Path $www, $dl | Out-Null
$data = New-Object byte[] 1000000; (New-Object Random 7).NextBytes($data)
foreach ($n in 'ok-1.bin', 'cut-1.bin', 'norange-1.bin', 'bad-1.bin', 'bad1-1.bin', 'stop-1.bin', 'login-1.bin', 'login1-1.bin', 'deny-1.bin') { [IO.File]::WriteAllBytes("$www\$n", $data) }
$sha = $Files::Hash($data); ([type]"$S.Owned")::Override = ''; $root0 = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))        # never look into the real Downloads folder
$port = 18900 + (Get-Random -Maximum 90)
$srv = Start-Process $Python -ArgumentList "`"$PSScriptRoot\serve.py`"", $port, "`"$www`"" -WindowStyle Hidden -PassThru
try {
  $up = $false; for ($i = 0; $i -lt 100 -and -not $up; $i++) { try { $c = New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1', $port); $c.Close(); $up = $true } catch { Start-Sleep -Milliseconds 200 } }
  $Fetch::Mirror = "http://127.0.0.1:$port/"; $Fetch::FirstWait = 1; $Fetch::Patience = 2
  $script:got = 0; $script:notes = @()
  function Get-One([string]$n, $ct = $none) {
    $script:got = 0; $script:notes = @()
    $d = New-Object "$S.Download"; $d.Url = "https://example.org/$n"; $d.Sha = $sha; $d.Size = $data.Length
    $Fetch::Get($d, "$dl\$n", [Action[long]] { param($x) $script:got += $x }, [Action[string]] { param($x) $script:notes += $x }, $ct)
  }
  function Same([string]$n) { (Test-Path "$dl\$n") -and $Files::Hash("$dl\$n") -eq $sha -and -not (Test-Path "$dl\$n.part") }
  Get-One 'ok-1.bin'; Check 'a download arrives, progress adds up' ((Same 'ok-1.bin') -and $got -eq 1000000) $got
  Get-One 'cut-1.bin'; $r = @(Get-Content "$www\requests.log" | Where-Object { $_ -like 'cut-1*' }); Check 'a broken connection goes on where it was' ((Same 'cut-1.bin') -and $got -eq 1000000 -and $r[1] -eq 'cut-1.bin bytes=300000-') ($r -join '; ')
  Get-One 'norange-1.bin'; Check 'a server without Range: starts again, progress is right' ((Same 'norange-1.bin') -and $got -eq 1000000) $got
  Get-One 'bad1-1.bin'; Check 'damaged once: fetched again' (Same 'bad1-1.bin')
  $e = Fails { Get-One 'bad-1.bin' }; Check 'damaged twice: refused, nothing left' ($e.Title -like '*damaged twice*' -and -not (Test-Path "$dl\bad-1.bin*")) $e
  $e = Fails { Get-One 'gone-1.bin' }; Check 'a file that is gone: plain words' ($e.Message -like '*error 404*') $e
  $e = Fails { Get-One 'login-1.bin' }; Check 'a login page of the network instead of the file: refused, not a byte of it is kept' ($e.Message -like '*something else came*' -and -not (Test-Path "$dl\login-1.bin*") -and $got -eq 0) "$e $got"
  Get-One 'login1-1.bin'; Check 'after the login it goes on' ((Same 'login1-1.bin') -and $got -eq 1000000) $got
  $e = Fails { Get-One 'deny-1.bin' }; Check 'refused by a filter: plain words, no advice to look for another installer' ($e.Title -eq 'A download was refused' -and $e.Message -like '*error 403*') $e
  $z = $data.Clone(); $z[5] = $z[5] -bxor 1; [IO.File]::WriteAllBytes("$dl\ok-1.bin", $z); Get-One 'ok-1.bin'; Check 'a damaged file of the right length is fetched again' ((Same 'ok-1.bin') -and $got -eq 1000000) $got
  [IO.File]::WriteAllBytes("$dl\stop-1.bin.part", $data[0..399999]); Get-One 'stop-1.bin'; $r = @(Get-Content "$www\requests.log" | Where-Object { $_ -like 'stop-1*' }); Check 'half a file from last time is used' ((Same 'stop-1.bin') -and $r[0] -eq 'stop-1.bin bytes=400000-') ($r -join '; ')
  Set-Content "$www\latest" '{"tag_name":"v9.1.0","name":"x"}'; $v = $Inst::Newest(); Set-Content "$www\latest" '<html>log in</html>'; $e1 = Fails { $Inst::Newest() }; Set-Content "$www\latest" '{"tag_name":"later"}'; $e2 = Fails { $Inst::Newest() }; Remove-Item "$www\latest"; $e3 = Fails { $Inst::Newest() }
  Check 'the number of the latest version; anything else is no answer' ($v -eq '9.1.0' -and $e1 -and $e2 -and $e3) "$v $e1"; Check 'the page for it belongs to this project' ($Inst::Page -match '^https://github\.com/[\w-]+/facade-remastered/releases/latest$') $Inst::Page
  $cts = New-Object Threading.CancellationTokenSource; $cts.Cancel(); $e = Fails { Get-One 'cut-2.bin' $cts.Token }; Check 'stopping stops' ($e -is [OperationCanceledException]) $e
  $Fetch::Mirror = 'http://127.0.0.1:9/'; $e = Fails { Get-One 'ok-2.bin' }; Check 'nobody answers: says so and keeps what is there' ($e.Title -eq 'The download stopped' -and ($notes -like '*next try in*').Count -gt 0) $e
  $Fetch::Local = $www; Get-One 'ok-1.bin'; Remove-Item "$dl\ok-1.bin"; Get-One 'ok-1.bin'; Check 'a file that is already on this computer is used' (Same 'ok-1.bin'); $Fetch::Local = $null
  Check 'the proxy of a company gets the name of the Windows user' ([Net.WebRequest]::DefaultWebProxy -eq $null -or [Net.WebRequest]::DefaultWebProxy.Credentials -ne $null)
} finally { Stop-Process -Id $srv.Id -Force }

Write-Host '--- archives'
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
$z = [IO.Compression.ZipFile]::Open("$Work\evil.zip", 'Create'); foreach ($n in 'good.txt', '../../evil.txt') { $w = New-Object IO.StreamWriter ($z.CreateEntry($n).Open()); $w.Write('x'); $w.Close() }; $z.Dispose()
$e = Fails { $Unpack::Zip("$Work\evil.zip", "$Work\un\a\b", [Func[string, string]] { param($n) $n }, $none) }; Check 'an archive cannot write outside its folder' ($e.Message -like 'bad path*' -and -not (Test-Path "$Work\un\evil.txt")) $e
Remove-Item -LiteralPath "$Work\un" -Recurse -Force -ErrorAction SilentlyContinue
$z = [IO.Compression.ZipFile]::Open("$Work\many.zip", 'Create'); for ($i = 0; $i -lt 300; $i++) { $w = New-Object IO.StreamWriter ($z.CreateEntry("d$($i % 7)/f$i.txt").Open()); $w.Write("text $i"); $w.Close() }; $z.Dispose()
New-Item -ItemType Directory -Force -Path "$Work\un\d1" | Out-Null; Set-Content -LiteralPath "$Work\un\d1\f1.txt" 'old'; (Get-Item "$Work\un\d1\f1.txt").IsReadOnly = $true
$r = @($Unpack::Zip("$Work\many.zip", "$Work\un", [Func[string, string]] { param($n) $n }, $none)); Check 'many files at once: all right, each with its sum, also over a write-protected one' ($r.Count -eq 300 -and @($r | Where-Object { $Files::Hash("$Work\un\$($_.Item2)") -ne $_.Item1 }).Count -eq 0 -and [IO.File]::ReadAllText("$Work\un\d1\f1.txt") -eq 'text 1' -and @(Get-ChildItem "$Work\un" -Recurse -Filter '*.fr-new').Count -eq 0)
Check 'packages: tests, headers and tools stay out, licences and programs do not' (-not $Unpack::Wheel('numpy/tests/a.py') -and -not $Unpack::Wheel('win32com/test/a.py') -and -not $Unpack::Wheel('numpy/a.pyi') -and $Unpack::Wheel('win32com/License.txt') -and $Unpack::Wheel('pythonwin/license.txt') -and $Unpack::Wheel('numpy-2.dist-info/licenses/x/tests/LICENSE') -and $Unpack::Wheel('numpy/testing/a.py') -and $Unpack::Wheel('win32/win32crypt.pyd') -and $Unpack::Wheel('espeakng_loader/espeak-ng-data/en_dict'))
Check 'packages: where files go' ($Unpack::Wheel('numpy/a.py') -eq 'Lib/site-packages/numpy/a.py' -and $Unpack::Wheel('x-1.data/platlib/win32/y.pyd') -eq 'Lib/site-packages/win32/y.pyd' -and -not $Unpack::Wheel('x-1.data/scripts/z.exe'))

Write-Host '--- files, links, OneDrive'
Check 'only junctions and symbolic links count as links, OneDrive folders do not' ($Files::LinkTag(0xA0000003L) -and $Files::LinkTag(0xA000000CL) -and -not $Files::LinkTag(0x9000701AL) -and -not $Files::LinkTag(0x9000001AL) -and $Files::CloudTag(0x9000701AL) -and $Files::CloudTag(0x9000001AL) -and -not $Files::CloudTag(0xA0000003L))
New-Item -ItemType Directory -Force -Path "$Work\t\a\b", "$Work\behind" | Out-Null; Set-Content "$Work\behind\keep.txt" 'x'; Set-Content "$Work\t\a\b\x.txt" 'x'; (Get-Item "$Work\t\a\b\x.txt").IsReadOnly = $true; (Get-Item "$Work\t\a\b").Attributes = 'ReadOnly, Directory'; New-Item -ItemType Junction -Path "$Work\t\a\link" -Target "$Work\behind" | Out-Null
Check 'a junction is one' ($Files::IsLink("$Work\t\a\link") -and -not $Files::IsLink("$Work\t\a")); $Files::DeleteTree("$Work\t"); Check 'deleting a folder: write-protected things go, what is behind a link stays' (-not (Test-Path "$Work\t") -and (Test-Path "$Work\behind\keep.txt"))
$full = New-Object IO.IOException 'x', ([int]0x80070070); Check 'a full disk is recognised, also behind another error' ($Files::Full($full) -and $Files::Full((New-Object IO.IOException 'copying', $full)) -and -not $Files::Full((New-Object IO.IOException 'x', ([int]0x80070020))))
Set-Content "$Work\held.txt" 'old'; $h = [IO.File]::Open("$Work\held.txt", 'Open', 'Read', 'None'); $t = Get-Date; $e = Fails { $Files::Write("$Work\held.txt", 'new') }; $h.Close(); Check 'a file in use: tries for some seconds, then names it' ($e.Message -like '*held.txt*' -and ((Get-Date) - $t).TotalSeconds -gt 2 -and (Get-Content "$Work\held.txt") -eq 'old') $e
$pl = New-Object "$S.Place" "$Work\linked"; New-Item -ItemType Directory -Force -Path "$Work\linked\util\mod\llm\voice", "$Work\linked\util\sources" | Out-Null; New-Item -ItemType Junction -Path "$Work\linked\util\mod\llm\voice\models" -Target "$Work\behind" | Out-Null
Check 'the folder of the large models may lie on another disk' ($Inst::Linked($pl) -eq $null) $Inst::Linked($pl); New-Item -ItemType Junction -Path "$Work\linked\util\sources\facade" -Target "$Work\behind" | Out-Null; Check 'the folder of the game may not' ($Inst::Linked($pl) -eq 'util\sources\facade') $Inst::Linked($pl)
[IO.Directory]::Delete("$Work\linked\util\sources\facade", $false); [IO.Directory]::Delete("$Work\linked\util\mod\llm\voice\models", $false)

Check 'command line: a path that ends with a backslash' ((@(([type]"$S.Program")::Pieces('"C:\a b\setup.exe" --silent --target "D:\My Games\" --find "" --parts a,b')) -join '|') -eq 'C:\a b\setup.exe|--silent|--target|D:\My Games\|--find||--parts|a,b')

Write-Host '--- places'
function Bad([string]$p, [bool]$there = $false) { $Inst::BadPlace((New-Object "$S.Place" $p), $there) }
$new = "C:\Spiele\Neu, h$([char]0xfc)bsch $([char]0xe9)"; Check 'a new folder is fine' ((Bad $new) -eq '' -or [Text.Encoding]::Default.CodePage -notin 1250, 1252, 1254) (Bad $new)
$acc = "C:\Jos$([char]0xe9)"; $cyr = "C:\$([char]0x418)$([char]0x433)$([char]0x440)$([char]0x430)"; $jp = "C:\$([char]0x5bbf)"; $jp5c = "C:\$([char]0x8868)"        # the last letter ends with a backslash in the Japanese code page
Check 'letters: Western, Cyrillic, Japanese Windows' ($Inst::Readable($acc, 1252) -and -not $Inst::Readable($cyr, 1252) -and $Inst::Readable($cyr, 1251) -and $Inst::Readable($jp, 932) -and -not $Inst::Readable($jp5c, 932))
Check 'letters: when Windows'' code page is UTF-8, only plain ones' ($Inst::Readable('C:\Games', 65001) -and -not $Inst::Readable($acc, 65001))
$was = $env:OneDriveConsumer; $env:OneDriveConsumer = "$Work\cloud"; $b = Bad "$Work\cloud\x"; $b2 = Bad "$Work\cloud2\x"; $env:OneDriveConsumer = $was; Check 'a folder of OneDrive is refused' ($b -like '*OneDrive*' -and $b2 -eq '') "$b / $b2"
New-Item -ItemType Directory -Force -Path "$Work\try\logs", "$Work\try\util\setup" | Out-Null; Set-Content "$Work\try\logs\setup.log" 'x'; Check 'what a first try left behind does not block the second one' ((Bad "$Work\try") -eq ''); Set-Content "$Work\try\util\x.txt" 'x'; Check 'but one other file does' ((Bad "$Work\try") -like '*not empty*')
Check 'Program Files is refused' ((Bad "$env:ProgramFiles\Facade Remastered") -like '*does not let programs write*')
Check 'letters the old game cannot read are refused' ((Bad "C:\Games\$([char]0x5bbf)") -like '*cannot read all letters*' -or [Text.Encoding]::Default.CodePage -in 65001, 932, 936, 949, 950)
Check 'a folder with other files is refused' ((Bad 'C:\Users') -like '*not empty*'); Check 'a whole drive is refused' ((Bad 'C:\') -ne ''); Check 'a network folder is refused' ((Bad '\\server\share\x') -ne ''); Check 'a long path is refused, as soon as the longest file would not fit' ((Bad ('C:\' + ('a' * 78))) -like '*too long*' -and (Bad ('C:\' + ('a' * 77))) -eq '')

Write-Host '--- different computers'
([type]"$S.Payload")::Pretend = $true
foreach ($c in @(
    @('nvidia 12288 591 12.0', 'breeze'), @('nvidia 8192 580 8.9', 'breeze'), @('nvidia 6144 591 8.6', 'qwen'), @('nvidia 4096 591 7.5', 'qwen'),
    @('nvidia 8192 580 6.1', 'kokoro'), @('nvidia 12288 566 12.0', 'kokoro'), @('amd', 'kokoro'), @('none noavx2', 'kokoro'), @('none windows8', ''))) {
  $m = $Machine::Parse($c[0]); $r = $Parts::Recommended($m); $want = $(if ($c[1]) { 'picture,ai' } else { 'picture' })
  Check "$($c[0]): recommended is '$r', ticked is only $want" ($r -eq $c[1] -and ($Parts::Advice($m) -join ',') -eq $want -and (-not $r -or -not $Parts::Not($r, $m)) -and $m.Sentence().Length -gt 20) $m.Sentence()
}
Check 'acting voices: refused without a card, on an old card, with an old driver' ($Parts::Not('breeze', $Machine::Parse('amd')) -and $Parts::Not('breeze', $Machine::Parse('nvidia 8192 580 6.1')) -and $Parts::Not('breeze', $Machine::Parse('nvidia 8192 560 8.9')) -and -not $Parts::Not('breeze', $Machine::Parse('nvidia 6144 580 8.9')))
([type]"$S.Payload")::Pretend = $false; $strong = $Machine::Parse('nvidia 12288 591 12.0'); if (-not $Parts::Built('breeze', $strong)) { Check 'a strong card and an installer without the acting voices: not offered, not recommended' ($Parts::Not('breeze', $strong) -like '*built without it*' -and $Parts::Recommended($strong) -ne 'breeze') $Parts::Recommended($strong) }
$q = $Parts::Not('qwen', $Machine::Parse('nvidia 8192 580 6.1')); if (-not $Parts::Built('qwen', $Machine::Parse('amd'))) { Check 'Qwen on an old card, not in this installer: the card comes first' ($q -like 'This graphics card is too old*not in this installer.') $q }; ([type]"$S.Payload")::Pretend = $true
Check 'a voice brings the AI helper with it' ((@($Parts::Clean([string[]]@('kokoro'))) -join ',') -eq 'ai,kokoro')

Write-Host '--- the note of what is installed'
$St = [type]"$S.State"; $pl = New-Object "$S.Place" "$Work\note"; New-Item -ItemType Directory -Force -Path "$Work\note\util\setup\files", "$Work\note\util\sources\facade" | Out-Null
$s1 = New-Object "$S.State"; $s1.Version = '1.2.3'; $s1.Source = 'D:\x'; $s1.Parts.Add('picture'); $s1.Units['picture'] = 'abc'; $s1.Save($pl); $s2 = $St::Read($pl); Check 'written and read' ($s2.Exists -and $s2.Version -eq '1.2.3' -and $s2.Units['picture'] -eq 'abc' -and -not $s2.Check)
Set-Content -LiteralPath $pl.State '{"version":"1.2.3","uni'; $s2 = $St::Read($pl); Check 'half written: the copy is used, and everything is compared once' ($s2.Exists -and $s2.Source -eq 'D:\x' -and $s2.Check)
[IO.File]::WriteAllBytes($pl.State, (New-Object byte[] 50)); Remove-Item -LiteralPath $pl.StateCopy; Set-Content "$Work\note\util\sources\facade\animEngineDLL.dll" 'x'
foreach ($f in @('core', 'aaaa'), @('python', 'bbbb'), @('kokoro', 'cccc'), @('runtime', 'dddd')) { [IO.File]::WriteAllText("$Work\note\util\setup\files\$($f[0]).txt", "# $($f[1])`n00 util\a b.txt`n") }
$s2 = $St::Read($pl); Check 'both gone: rebuilt from the lists' ($s2.Exists -and $s2.Check -and ($s2.Parts -join ',') -eq 'ai,kokoro' -and $s2.Units['python'] -eq 'bbbb' -and $s2.Units.ContainsKey('game')) ($s2 | Out-String)
Check 'the first line of a list is not a file' (@($Inst::Recorded("$Work\note\util\setup\files\core.txt")).Count -eq 1); Check 'an empty folder is no installation' (-not $St::Read((New-Object "$S.Place" "$Work\nothing")).Exists)

Write-Host '--- removing and coming back (a made-up installation of three files)'
$Un = [type]"$S.Uninstaller"; $KeptT = [type]"$S.Kept"; $Un::KeyFolder = "$Work\keys"; $say = [Action[double, string]] { param($a, $b) }
function Fake([string]$root, [string[]]$made) {
  $pl = New-Object "$S.Place" $root; foreach ($f in 'util\sources\facade\general.map', 'util\setup\files\core.txt', 'logs\setup.log', 'stageplays\mine.txt', 'util\mod\facademod.properties') { [void](New-Item -ItemType Directory -Force -Path (Split-Path -Parent "$root\$f")); Set-Content -LiteralPath "$root\$f" 'x' }
  $st = New-Object "$S.State"; $st.Units['game'] = '1.1'; foreach ($m in $made) { $st.Made.Add($m) }; $st.Save($pl); $pl
}
$r = "$Work\come\back\game"; $pl = Fake $r @("$Work\come\back", "$Work\come")
New-Item -ItemType Directory -Force -Path "$Work\nowhere" | Out-Null; Check 'a folder named by the player: the installation itself, a folder in it, the one around it, and none' ($Inst::Near($pl.Root) -eq $pl.Root -and $Inst::Near($pl.P('util\mod')) -eq $pl.Root -and $Inst::Near((Split-Path -Parent $pl.Root)) -eq $pl.Root -and $Inst::Near("$Work\nowhere") -eq $null -and $Inst::Near('Q:\not there') -eq $null) $Inst::Near((Split-Path -Parent $pl.Root))
$l = (New-Object "$S.Uninstaller" $pl).Run($false, $false, $say, $none); Check 'removed, the player''s things stay' ((@($l) | Sort-Object) -join ',' -eq 'stageplays\mine.txt,util\mod\facademod.properties') ($l -join ',')
Check 'the next installation proposes this place again' ($Inst::DefaultPlace() -eq $r -and (Bad $r) -eq '') "$($Inst::DefaultPlace()) $(Bad $r)"; Check 'and says what is there' ($KeptT::Of($pl) -eq 'Your stageplays and settings from before are still here and will be used.') $KeptT::Of($pl)
Set-Content "$r\other.txt" 'x'; Check 'but not when something else has come into the folder' ($Inst::DefaultPlace() -ne $r -and (Bad $r) -like '*not empty*'); Remove-Item "$r\other.txt"
$pl = Fake $r ([string[]]@($KeptT::Made($pl))); $l = (New-Object "$S.Uninstaller" $pl).Run($true, $false, $say, $none); Check 'removed with everything: the folders made for it go as well, others do not' (-not (Test-Path "$Work\come") -and (Test-Path $Work) -and @($l).Count -eq 0); Check 'and nothing is remembered any more' (-not (Test-Path "$Work\keys\kept-place.txt"))
$pl = Fake $r @("$Work\come\back", "$Work\come"); Set-Content "$Work\come\other.txt" 'x'; [void](New-Object "$S.Uninstaller" $pl).Run($true, $false, $say, $none); Check 'a folder around it with something else in it stays' (-not (Test-Path "$Work\come\back") -and (Test-Path "$Work\come\other.txt"))
$pl = Fake $r @("$Work\come"); $pl2 = New-Object "$S.Place" $Work; $st = New-Object "$S.State"; Check 'only folders around the installation count' ((New-Object "$S.Uninstaller" (Fake "$Work\solo" @("$Work\behind", 'C:\'))).Run($true, $false, $say, $none).Count -eq 0 -and (Test-Path "$Work\behind"))

# settings from before that name a voice which is not chosen now
$pl = Fake "$Work\heard" @(); function Unheard([string]$props, [string[]]$parts) { Set-Content -LiteralPath $pl.Settings $props; @($Inst::Unheard($pl, [string[]]$parts)) -join ',' }
$k = "ai.mode=remaster`nai.speaker.grace=kokoro\:marlowe`nai.speaker.trip=kokoro\:teddy"
Check 'the settings name a voice that is not chosen: told once, and only then' ((Unheard $k @('picture', 'ai')) -eq 'kokoro' -and (Unheard $k @('ai', 'kokoro')) -eq '' -and (Unheard $k.Replace('grace=kokoro', 'grace=breeze') @('ai')) -eq 'breeze,kokoro' -and (Unheard $k.Replace('trip=kokoro', 'trip=qwen3-cpu') @('ai', 'kokoro')) -eq 'qwen') (Unheard $k @('picture', 'ai'))
Check 'not for Classic, not without live evenings, not for voices that need no part, not without settings' ((Unheard $k.Replace('remaster', 'classic') @('ai')) -eq '' -and (Unheard $k @('picture')) -eq '' -and (Unheard "ai.speaker.grace=windows\:Zira`nai.speaker.trip=elevenlabs\:x" @('ai')) -eq '' -and (Unheard 'x' @('ai')) -eq '' -and @($Inst::Unheard((New-Object "$S.Place" "$Work\nowhere"), [string[]]@('ai'))).Count -eq 0)

# a removal that was stopped is told from an installation that was not finished
$pl = Fake "$Work\half" @(); $stop = New-Object Threading.CancellationTokenSource; $stop.Cancel(); $e = Fails { (New-Object "$S.Uninstaller" $pl).Run($false, $false, $say, $stop.Token) }; $s2 = $St::Read($pl)
Check 'a removal that was stopped is noted as one' ($e -is [OperationCanceledException] -and $s2.HalfGone -and -not $s2.Units.ContainsKey('game')); [void](New-Object "$S.Uninstaller" $pl).Run($true, $false, $say, $none); Check 'and can be finished' (-not (Test-Path "$Work\half"))
# somebody moved "util" to a larger drive and left a link
$pl = Fake "$Work\linked" @(); [IO.Directory]::Move("$Work\linked\util", "$Work\behind-it"); New-Item -ItemType Junction -Path "$Work\linked\util" -Target "$Work\behind-it" | Out-Null; $n = @(Get-ChildItem "$Work\behind-it" -Recurse -File).Count
$e = Fails { (New-Object "$S.Uninstaller" $pl).Run($false, $false, $say, $none) }; Check 'the folder util is only a link: refused, nothing behind it is gone' ($e.Title -eq 'A folder leads somewhere else' -and @(Get-ChildItem "$Work\behind-it" -Recurse -File).Count -eq $n) "$e"; [IO.Directory]::Delete("$Work\linked\util", $false)
# a list of files that is damaged must never lead out of the installation, nor to what is the player's
Set-Content "$Work\list.txt" "# x", "0 ..\outside\x", "0 C:\x", "0 \x", "0 ok\..\..\x", "0 a:b", "0 ok\y"; $l = @($Inst::Recorded("$Work\list.txt") | ForEach-Object { $_.Item2 }); Check 'a damaged list: only paths inside the installation count' (($l -join ',') -eq 'ok\y') ($l -join ',')
Check 'and never the things of the player' (-not $Inst::MayGo('stageplays\mine.txt') -and -not $Inst::MayGo('util/mod/facademod.properties') -and $Inst::MayGo('util\mod\x.class'))
[void](New-Item -ItemType Directory -Force (Split-Path -Parent $pl.State)); [IO.File]::WriteAllText($pl.State, '{"version":"1.0.0","root":"C:\\a|b","units":{}}'); $s2 = $St::Read($pl); Check 'a note with a place that is none: read, and everything is compared' ($s2.Exists -and $s2.Root -eq '' -and $s2.Check)
# a stored key that another program holds
$pl = Fake "$Work\keyed" @(); New-Item -ItemType Directory -Force "$Work\keys" | Out-Null; Set-Content "$Work\keys\deepseek.key" 'x'; $held = [IO.File]::Open("$Work\keys\deepseek.key", 'Open', 'Read', 'None'); $l = (New-Object "$S.Uninstaller" $pl).Run($true, $true, $say, $none); $held.Close(); Check 'a key that is held by another program: removed to the end, and the key is named' (@($l) -join ',' -like '*deepseek.key*' -and -not (Test-Path "$Work\keyed")); Remove-Item "$Work\keys\deepseek.key"
# started by Windows' list of apps, and there is no room for a copy in the temporary folder: it used to end without a word
$pl = Fake "$Work\notemp" @(); Copy-Item -LiteralPath $copy $pl.Exe; $tmp0 = $env:TEMP, $env:TMP; $env:TEMP = $env:TMP = 'Q:\not there'; try { $q = Start-Process -FilePath $pl.Exe -ArgumentList "--uninstall --silent --keys `"$Work\keys`"" -PassThru -WindowStyle Hidden -RedirectStandardOutput "$Work\notemp.txt"; [void]$q.Handle; $q.WaitForExit() } finally { $env:TEMP, $env:TMP = $tmp0 }
Check 'no temporary folder: removed all the same' ($q.ExitCode -eq 0 -and -not (Test-Path "$Work\notemp\util\sources") -and (Get-Content "$Work\notemp.txt" -Raw) -like '*Removed.*') "$($q.ExitCode) $(Get-Content "$Work\notemp.txt" -Raw)"

# another installer may be opening its copy in the temporary folder at this moment (seen: Windows said "This application could not be started")
$tmp0 = $env:TMP; $env:TMP = (New-Item -ItemType Directory -Force "$Work\tmp").FullName
foreach ($n in 'facade-remove-0000000a', 'facade-remove-0000000b') { [void](New-Item -ItemType Directory "$env:TMP\$n"); Set-Content "$env:TMP\$n\setup.exe" 'x' }; [IO.Directory]::SetCreationTimeUtc("$env:TMP\facade-remove-0000000b", [DateTime]::UtcNow.AddHours(-2))
[void]([type]"$S.Program").GetMethod('Tidy', [Reflection.BindingFlags]'NonPublic,Static').Invoke($null, $null); $left = @(Get-ChildItem $env:TMP -Name); $env:TMP = $tmp0
Check 'an old copy in the temporary folder is cleared away, one that has just been made is not' ($left.Count -eq 1 -and $left[0] -eq 'facade-remove-0000000a') ($left -join ', ')

Write-Host '--- model files that the player already has (small stand-ins)'
$Owned = [type]"$S.Owned"; $mine = "$Work\mine"; $inst = "$Work\owned"; [void](New-Item -ItemType Directory -Force -Path "$mine\models--x--y\blobs", "$mine\models--x--y\snapshots\1", "$inst\util\mod\llm\voice\models", "$Work\named")
function Bytes([int]$n, [int]$seed) { $b = New-Object byte[] $n; (New-Object Random $seed).NextBytes($b); , $b }
$k1 = Bytes 300000 1; $k2 = Bytes 20000 2; $b1 = Bytes 500000 3; $s1, $s2, $s3 = $Files::Hash($k1), $Files::Hash($k2), $Files::Hash($b1)
$real = Get-Content -LiteralPath "$root0\src\setup\downloads.json" -Raw | ConvertFrom-Json
$real.kokoro = @(@{ url = 'https://example.org/kokoro-v1.0.onnx'; size = 300000; sha256 = $s1 }, @{ url = 'https://example.org/voices-v1.0.bin'; size = 20000; sha256 = $s2 }); $real.breeze = @(, @{ url = 'https://example.org/breeze.gguf'; size = 500000; sha256 = $s3 })
$keep = Get-Content -LiteralPath "$root0\src\setup\downloads.json" -Raw; $Fetch::UseList(($real | ConvertTo-Json -Depth 6)); $quiet = [Action] { }
try {
  # in the cache of Hugging Face a file is called like its checksum; one other file has the right name and size, but not the content
  [IO.File]::WriteAllBytes("$mine\models--x--y\blobs\$s1", $k1); $wrong = $k2.Clone(); $wrong[7] = $wrong[7] -bxor 1; [IO.File]::WriteAllBytes("$mine\voices-v1.0.bin", $wrong); [IO.File]::WriteAllBytes("$mine\breeze.gguf", $b1[0..400000])
  $stamp = [DateTime]'2020-02-02'; foreach ($f in "$mine\models--x--y\blobs\$s1", "$mine\voices-v1.0.bin") { [IO.File]::SetLastWriteTime($f, $stamp) }
  $Owned::Override = $mine; $n = $Owned::Look($null, $null, $quiet, $none); $d1, $d2 = $Fetch::Group('kokoro'); $d3 = $Fetch::Group('breeze')[0]
  Check 'found in a Hugging Face cache by its checksum' ($n -eq 1 -and $Owned::Has($d1) -and $Owned::Where($d1) -like '*\blobs\*'); Check 'right name, wrong content: not used, and said so; wrong size: not looked at' (-not $Owned::Has($d2) -and -not $Owned::Has($d3) -and @($Owned::Refused).Count -eq 1 -and $Owned::Refused[0] -like 'voices-v1.0.bin in *other content*not used*') ($Owned::Refused -join '; ')
  $to1 = "$inst\util\mod\llm\voice\models\kokoro-v1.0.onnx"; $script:got = 0; $Fetch::Mirror = 'http://127.0.0.1:9/'; $Fetch::Patience = 1
  $Fetch::Get($d1, $to1, [Action[long]] { param($x) $script:got += $x }, [Action[string]] { param($x) }, $none); $names = @(& fsutil hardlink list $to1)
  Check 'taken without a download, as a second name of the same file' ($Files::Hash($to1) -eq $s1 -and $got -eq 300000 -and $names.Count -eq 2) "$got $names"
  # write-protected: a copy, and nothing is changed at the player's file
  [IO.File]::WriteAllBytes("$Work\named\voices-v1.0.bin", $k2); [IO.File]::SetLastWriteTime("$Work\named\voices-v1.0.bin", $stamp); (Get-Item "$Work\named\voices-v1.0.bin").IsReadOnly = $true
  $n = $Owned::Look("$Work\named", $null, $quiet, $none); $to2 = "$inst\util\mod\llm\voice\models\voices-v1.0.bin"; $Fetch::Get($d2, $to2, [Action[long]] { param($x) }, [Action[string]] { param($x) }, $none)
  Check 'from a folder that the player names; a write-protected file is copied' ($n -eq 1 -and $Files::Hash($to2) -eq $s2 -and @(& fsutil hardlink list $to2).Count -eq 1 -and (Get-Item "$Work\named\voices-v1.0.bin").IsReadOnly)
  # repair: the installation's file is missing or another one; the player's stays
  [IO.File]::Delete($to1); [IO.File]::WriteAllBytes($to1, (Bytes 300000 9)); $Fetch::Get($d1, $to1, [Action[long]] { param($x) }, [Action[string]] { param($x) }, $none); Check 'repair takes it again' ($Files::Hash($to1) -eq $s1)
  # removing, after the player has protected their file: both names share the protection
  $own = "$mine\models--x--y\blobs\$s1"; (Get-Item $own).IsReadOnly = $true; $pl = Fake $inst @(); $l = (New-Object "$S.Uninstaller" $pl).Run($true, $false, $say, $none)
  Check 'removing leaves the player''s files alone: content, time, write protection' (-not (Test-Path $to1) -and -not (Test-Path $to2) -and $Files::Hash($own) -eq $s1 -and (Get-Item $own).LastWriteTime -eq $stamp -and (Get-Item $own).IsReadOnly -and $Files::Hash("$mine\voices-v1.0.bin") -eq $Files::Hash($wrong) -and $Files::Hash("$Work\named\voices-v1.0.bin") -eq $s2 -and @($l).Count -eq 0) ($l -join '; ')
  (Get-Item $own).IsReadOnly = $false; [IO.File]::WriteAllBytes($own, (Bytes 300000 5)); $e = Fails { $Fetch::Get($d1, $to1, [Action[long]] { param($x) }, [Action[string]] { param($x) }, $none) }; Check 'changed since it was compared: not used, downloaded instead' ($e -ne $null -and -not (Test-Path $to1) -and -not $Owned::Has($d1)) $e
} finally { $Fetch::UseList($keep); $Owned::Forget(); $Owned::Override = ''; $Fetch::Patience = 2 }
$was = $env:HF_HOME, $env:HF_HUB_CACHE, $env:HUGGINGFACE_HUB_CACHE, $env:XDG_CACHE_HOME; $env:HF_HUB_CACHE = $env:HUGGINGFACE_HUB_CACHE = $env:XDG_CACHE_HOME = $env:HF_HOME = $null; $h = @($Owned::Hub()); $env:HF_HOME = 'D:\hf'; $h += $Owned::Hub(); $env:HUGGINGFACE_HUB_CACHE = 'E:\x'; $h += $Owned::Hub(); $env:HF_HOME, $env:HF_HUB_CACHE, $env:HUGGINGFACE_HUB_CACHE, $env:XDG_CACHE_HOME = $was
Check 'the cache of Hugging Face, with and without its settings' ($h[0] -like '*\.cache\huggingface\hub' -and $h[1] -eq 'D:\hf\hub' -and $h[2] -eq 'E:\x') ($h -join '; ')
$Owned.GetField('Override').SetValue($null, $null); $l = @($Owned.GetMethod('Usual', [Reflection.BindingFlags]'NonPublic, Static').Invoke($null, @()) | ForEach-Object { "$($_.Item1)|$($_.Item2)" }); $Owned::Override = ''; Check 'the usual places: Downloads only at the top, and the cache' (@($l | Where-Object { $_ -like '*|0' }).Count -ge 1 -and $l -contains "$($Owned::Hub())|6") ($l -join '; ')

Write-Host '--- models in Ollama'
$om = "$Work\ollama"; [void](New-Item -ItemType Directory -Force -Path "$om\manifests\registry.ollama.ai\library\a", "$om\manifests\hf.co\x\b", "$om\blobs"); $env:OLLAMA_MODELS, $was = $om, $env:OLLAMA_MODELS
foreach ($m in @('registry.ollama.ai\library\a\8b', 5000000000, 'llama', ''), @('registry.ollama.ai\library\a\latest', 7000000000, 'gemma4', ''), @('registry.ollama.ai\library\a\cloud', 5000000000, 'x', 'https://ollama.com'), @('hf.co\x\b\embed', 700000000, 'nomic-bert', ''), @('hf.co\x\b\note', 400, 'x', '')) {
  $id = $m[0].Replace('\', '-'); Set-Content -LiteralPath "$om\blobs\sha256-$id" "{`"model_family`":`"$($m[2])`",`"remote_host`":`"$($m[3])`"}"; Set-Content -LiteralPath "$om\manifests\$($m[0])" "{`"config`":{`"digest`":`"sha256:$id`"},`"layers`":[{`"mediaType`":`"application/vnd.ollama.image.model`",`"size`":$($m[1])}]}" }
$n = $Owned::OllamaModels(); $env:OLLAMA_MODELS = $was; Check 'counted without starting Ollama: 2; cloud models, embedders and empty notes are not' ($n -eq 2) $n

Write-Host '--- log'
$u = 'C:\Us' + 'ers'        # in two pieces, so that the public check does not take these examples for real folders
$hide = $Log::Hidden("$u\Old~1\AppData\Local", "$u\oldname\AppData\Roaming", "$u\oldname", 'Newname', 'MYCOMPUTER')
$t = $Log::Clean("a $("$u\oldname\Desktop".Replace('\', '\\')) b $("$u\OLDNAME\x".Replace('\', '/')) c $u\Old~1\AppData\Local\y d D:\Backup\Newname\z e MyComputer", $hide); Check 'no names in the log: double backslashes, slashes, short form, a renamed account' (-not ($t -match 'oldname|old~1|newname|mycomputer')) $t
$t = $Log::Clean("$env:USERPROFILE\x $env:LOCALAPPDATA\y $env:COMPUTERNAME"); Check 'no names in the log' (-not ($t -match [regex]::Escape($env:USERNAME)) -and -not ($t -match [regex]::Escape($env:COMPUTERNAME))) $t

Write-Host '--- scripts for a release'
$root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)); $py = "import sys; sys.path.insert(0, sys.argv[1]); import make_release as m; k = [p for p, w in m.used()] + ['a/b/' + p for p, w in m.used()]; print(len(m.used()) > 80, len(m.missing(k)), any('voice_worker' in x for x in m.missing([p for p in k if 'voice_worker' not in p])))"
$o = & $Python -c $py "$root\util"; Check 'the check of the payload names a file that is used but not packed' ($o -eq 'True 0 True') $o
$py = "import sys; sys.path.insert(0, sys.argv[1]); import make_release as m; b = m.models({'core/a.gguf': b'x', 'core/b.onnx': b'x', 'core/c.safetensors': b'x', 'core/d.bin': b'x', 'core/e.dat': b'GGUF1234', 'core/f.dll': bytes(21000000), 'breeze-engine/util/mod/llm/voice/breeze/ggml-cuda.dll': bytes(21000000), 'core/util/mod/llm/voice/voices/june.npz': bytes(60000)}); print(len(b), any('ggml-cuda' in x or 'npz' in x for x in b))"
$o = & $Python -c $py "$root\util"; Check 'the build refuses models and unnamed large files, by name and by content' ($o -eq '6 False') $o
$pubt = "$Work\pubt"; New-Item -ItemType Directory -Force -Path "$pubt\src\setup" | Out-Null; foreach ($f in 'game-files.txt', 'patches.json') { Copy-Item "$root\src\setup\$f" "$pubt\src\setup" }
$was = $env:USERNAME; $env:USERNAME = 'Grace'; Set-Content "$pubt\a.md" 'Grace opens the door.'
[void](& $Python "$root\util\check_public.py" $pubt); $c1 = $LASTEXITCODE; [void](& $Python "$root\util\check_public.py" $pubt --author); $c2 = $LASTEXITCODE; Set-Content "$pubt\a.md" "$u\Grace\x"; [void](& $Python "$root\util\check_public.py" $pubt); $c3 = $LASTEXITCODE; $env:USERNAME = $was
Check 'public check: a builder called Grace can build; her folder and, with --author, her name are found' ($c1 -eq 0 -and $c2 -eq 1 -and $c3 -eq 1) "$c1 $c2 $c3"

if ($Game) {
  Write-Host '--- the game'
  $g = $GameF::Look($Game); Check 'an unmodified game is recognised' $g.Ok $g.Sentence()
  $u = Join-Path $Game 'util'; $dll = [IO.File]::ReadAllBytes("$u\sources\facade\animEngineDLL.dll")
  $p = $Patches::Engine($dll); Check 'engine: result as known, input unchanged, a second time changes nothing' ($Files::Hash($p) -eq $Patches::EngineAfter -and $Files::Hash($dll) -eq $Patches::EngineBefore -and $Files::Hash($Patches::Engine($p)) -eq $Patches::EngineAfter)
  $d2 = $dll.Clone(); $d2[5000] = $d2[5000] -bxor 1; $e = Fails { $Patches::Engine($d2) }; Check 'engine: anything unknown is refused' ($e.Message -like '*not the file this mod was made for*') $e
  $pl = New-Object "$S.Place" "$Work\inst"; New-Item -ItemType Directory -Force -Path "$Work\inst\util" | Out-Null; & robocopy "$u\classes" "$Work\inst\util\classes" /E /NFL /NDL /NJH /NJS /NP | Out-Null
  $Patches::Classes($pl); Check 'classes: all come out as known' ($Patches::ClassesOk($pl))
  $spec = (Get-Content -LiteralPath (Join-Path (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))) 'src\setup\patches.json') -Raw | ConvertFrom-Json).classes
  Check 'classes: every one of the list was checked' (@($spec | Where-Object { (Get-FileHash -LiteralPath (Join-Path "$Work\inst" $_.out) -Algorithm SHA256).Hash -eq $_.after }).Count -eq $spec.Count)
  $f = "$Work\inst\util\classes\facade\Main.class"; $b = [IO.File]::ReadAllBytes($f); $b[200] = $b[200] -bxor 1; [IO.File]::WriteAllBytes($f, $b); $e = Fails { $Patches::Classes($pl) }; Check 'classes: a changed original is refused' ($e.Message -like '*not the original file*') $e
}
Write-Host '--- finding the game on a computer'
# an entry like that of the game's own setup: called "Facade" with a cedilla, InstallLocation empty, Windows Installer to remove it. Only this one key is made, and it is removed again.
$there = "$Work\Some where\Fa$([char]0xe7)ade 2005"; New-Item -ItemType Directory -Force -Path "$there\util\sources\facade" | Out-Null; Set-Content -LiteralPath "$there\util\sources\facade\animEngineDLL.dll" 'x'
$call = [Reflection.BindingFlags]'NonPublic, Static'; $reg = $GameF.GetMethod('FromRegistry', $call); $lnk = $GameF.GetMethod('FromShortcuts', $call)
function Roots($dirs) { @($dirs | ForEach-Object { $GameF::RootNear($_) } | Where-Object { $_ }) }
$key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{$([Guid]::NewGuid().ToString().ToUpper())}"
try {
  [void](New-Item -Path $key); foreach ($v in @('DisplayName', "Fa$([char]0xe7)ade"), @('DisplayVersion', '1.1.2'), @('InstallLocation', ''), @('UninstallString', 'MsiExec.exe /I{00000000-0000-0000-0000-000000000000}'), @('DisplayIcon', "$there\util\sources\facade\animEngineStarter.exe,0")) { [void](New-ItemProperty -Path $key -Name $v[0] -Value $v[1]) }
  $l = $reg.Invoke($null, @()); Check 'list of programs, InstallLocation empty: found by its icon' ((Roots $l) -contains $there) ($l -join '; ')
  Set-ItemProperty -Path $key -Name DisplayIcon -Value "$env:WINDIR\Installer\{0}\icon.exe"; Set-ItemProperty -Path $key -Name UninstallString -Value "`"$there\Uninstall.exe`" /remove"
  $l = $reg.Invoke($null, @()); Check 'or by its program to remove it; folders of Windows are not searched' ((Roots $l) -contains $there -and -not ($l | Where-Object { $_ -like "$env:WINDIR*" })) ($l -join '; ')
} finally { if (Test-Path -Path $key) { Remove-Item -Path $key } }
New-Item -ItemType Directory -Force -Path "$Work\links" | Out-Null; ([type]"$S.Shortcut")::Make("$Work\links\Fa$([char]0xe7)ade.lnk", "$there\util\sources\facade\animEngineStarter.exe", 'x')
$l = $lnk.Invoke($null, @("$Work\links")); Check 'found by a shortcut' ((Roots $l) -contains $there) ($l -join '; ')
$l = @($GameF.GetMethod('Places', $call).Invoke($null, @())); $std = "${env:ProgramFiles(x86)}\Facade"; Check 'the usual folder is looked at when it is there' (-not (Test-Path -LiteralPath $std) -or $l -contains $std) ($l -join '; ')

Remove-Item -LiteralPath $www, $dl -Recurse -Force
Write-Host $(if ($fail) { "$fail failed" } else { 'All installer tests passed' })
exit $fail
