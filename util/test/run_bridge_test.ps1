# Headless test of the AI bridge (LlmBridgeTest: ModLlmBridge + ModAiRules) and of what the three modes keep apart (ModesTest) on the bundled
# Java 1.4.2 JRE against a fake sidecar (util\test\fake_sidecar.py, stdlib Python). No game, no network. Build the mod first (util\build_mod.ps1).
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File util\test\run_bridge_test.ps1 [-Classes folder of build_mod.ps1 -Out] [-Build folder to work in]
param([string]$Classes = '', [string]$Build = '')
$ErrorActionPreference = 'Stop'
$modRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$testDir = $PSScriptRoot
$buildDir = if ($Build) { $Build } else { Join-Path $testDir 'build-bridge' }
$rtJar = Join-Path $modRoot 'util\j2re1.4.2_06\lib\rt.jar'
$game = Join-Path $modRoot 'util\classes'
$modDir = Join-Path $modRoot 'util\mod'
$path = (@($Classes, $modDir, $game) | Where-Object { $_ }) -join ';'
$java = Join-Path $modRoot 'util\j2re1.4.2_06\bin\java.exe'
$javac = 'C:\Program Files\Java\jdk-17\bin\javac.exe'
$python = (Get-Command python -ErrorAction Stop).Source
$fake = Join-Path $testDir 'fake_sidecar.py'

if (Test-Path -LiteralPath $buildDir) { Remove-Item -LiteralPath $buildDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null
& $javac -encoding UTF-8 -source 8 -target 8 -Xlint:-options -bootclasspath $rtJar -classpath $path -d $buildDir (Join-Path $testDir 'facade\LlmBridgeTest.java') (Join-Path $testDir 'facade\ModesTest.java')
if ($LASTEXITCODE -ne 0) { throw "javac failed" }
Get-ChildItem -Path (Join-Path $buildDir 'facade') -Filter '*.class' | ForEach-Object {
  $bytes = [System.IO.File]::ReadAllBytes($_.FullName)
  if ((($bytes[6] -shl 8) -bor $bytes[7]) -gt 48) { $bytes[6] = 0; $bytes[7] = 48; [System.IO.File]::WriteAllBytes($_.FullName, $bytes) }
}

# an installation as the game sees it from its working folder (util\sources\facade): logs, util\mod with a list of slots like the installer makes it
$util = Join-Path $buildDir 'inst\util'; $work = Join-Path $util 'sources\facade'; $data = Join-Path $util 'mod\llm\data'
New-Item -ItemType Directory -Force -Path $work, $data | Out-Null
[IO.File]::WriteAllText("$data\slots.json", '{"soundsDir":"x","grace":[{"script":808,"file":"grace/02/00611.wav","ms":350}],"trip":[{"script":309,"file":"trip/01/00007.wav","ms":350},{"script":1081,"file":"trip/02/00780.wav","ms":560}]}')
[IO.File]::WriteAllText("$util\mod\slots-silence.txt", "805 308`n")
$code = 0
foreach ($test in 'LlmBridgeTest', 'ModesTest remaster', 'ModesTest enhanced', 'ModesTest classic') {
$settings = Join-Path $buildDir ('settings ' + $test + '.properties')   # never touch the real util\mod\facademod.properties
$cp = "$buildDir;$path"
$javaArgs = "-Dfacade.llmCmd=`"$python|-u|$fake`" -Dfacade.llmDir=`"$testDir`" -Dfacade.modSettings=`"$settings`" -cp `"$cp`" facade.$test"
$errFile = Join-Path $buildDir 'stderr.txt'
$outFile = Join-Path $buildDir 'stdout.txt'
Write-Host "---- $test"
$p = Start-Process -FilePath $java -ArgumentList $javaArgs -WorkingDirectory $work -NoNewWindow -PassThru `
  -RedirectStandardError $errFile -RedirectStandardOutput $outFile
$null = $p.Handle
if (-not $p.WaitForExit(120000)) { Write-Host "Timeout: killing PID $($p.Id)"; Stop-Process -Id $p.Id -Force }
# no orphans: any fake sidecar still running whose command line names fake_sidecar.py is reported and killed
$orphans = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*fake_sidecar.py*' }
foreach ($o in $orphans) { Write-Host "ORPHAN fake sidecar PID $($o.ProcessId) - killing"; Stop-Process -Id $o.ProcessId -Force }
Get-Content $outFile | Where-Object { $_ -match '^\[bridge\]' }
$err = Get-Content $errFile -Raw
if ($err) { Write-Host "---- stderr ----"; Write-Host $err }
if ($p.ExitCode -ne 0 -or $orphans) { $code = 1 }
}
Write-Host "exit code: $code"
exit $code
