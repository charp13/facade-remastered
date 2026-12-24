# Headless test of the AI bridge (ModLlmBridge + ModAiRules) on the bundled Java 1.4.2 JRE against a fake sidecar
# (util\test\fake_sidecar.py, stdlib Python). No game, no network. Build the mod first (util\build_mod.ps1).
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File util\test\run_bridge_test.ps1
$ErrorActionPreference = 'Stop'
$modRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$testDir = $PSScriptRoot
$buildDir = Join-Path $testDir 'build-bridge'
$rtJar = Join-Path $modRoot 'util\j2re1.4.2_06\lib\rt.jar'
$classes = Join-Path $modRoot 'util\classes'
$modDir = Join-Path $modRoot 'util\mod'
$java = Join-Path $modRoot 'util\j2re1.4.2_06\bin\java.exe'
$javac = 'C:\Program Files\Java\jdk-17\bin\javac.exe'
$python = (Get-Command python -ErrorAction Stop).Source
$fake = Join-Path $testDir 'fake_sidecar.py'

if (Test-Path -LiteralPath $buildDir) { Remove-Item -LiteralPath $buildDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null
& $javac -encoding UTF-8 -source 8 -target 8 -Xlint:-options -bootclasspath $rtJar -classpath "$modDir;$classes" -d $buildDir (Join-Path $testDir 'facade\LlmBridgeTest.java')
if ($LASTEXITCODE -ne 0) { throw "javac failed" }
Get-ChildItem -Path (Join-Path $buildDir 'facade') -Filter '*.class' | ForEach-Object {
  $bytes = [System.IO.File]::ReadAllBytes($_.FullName)
  if ((($bytes[6] -shl 8) -bor $bytes[7]) -gt 48) { $bytes[6] = 0; $bytes[7] = 48; [System.IO.File]::WriteAllBytes($_.FullName, $bytes) }
}

$settings = Join-Path $buildDir 'bridge-settings.properties'   # never touch the real util\mod\facademod.properties
$cp = "$buildDir;$modDir;$classes"
$javaArgs = @("-Dfacade.llmCmd=$python|-u|$fake", "-Dfacade.llmDir=$testDir", "-Dfacade.modSettings=$settings", '-cp', $cp, 'facade.LlmBridgeTest')
$errFile = Join-Path $buildDir 'stderr.txt'
$outFile = Join-Path $buildDir 'stdout.txt'
$p = Start-Process -FilePath $java -ArgumentList $javaArgs -WorkingDirectory $testDir -NoNewWindow -PassThru `
  -RedirectStandardError $errFile -RedirectStandardOutput $outFile
$null = $p.Handle
if (-not $p.WaitForExit(120000)) { Write-Host "Timeout: killing PID $($p.Id)"; Stop-Process -Id $p.Id -Force }
# no orphans: any fake sidecar still running whose command line names fake_sidecar.py is reported and killed
$orphans = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*fake_sidecar.py*' }
foreach ($o in $orphans) { Write-Host "ORPHAN fake sidecar PID $($o.ProcessId) - killing"; Stop-Process -Id $o.ProcessId -Force }
Get-Content $outFile | Where-Object { $_ -match '^\[bridge\]' }
$err = Get-Content $errFile -Raw
if ($err) { Write-Host "---- stderr ----"; Write-Host $err }
$code = $p.ExitCode
if ($orphans) { $code = 1 }
Write-Host "exit code: $code"
exit $code
