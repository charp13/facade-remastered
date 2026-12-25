# Offline smoke test of the overlay UI on the bundled Java 1.4.2 JRE (no game needed).
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File util\test\run_ui_smoke.ps1 [-Helper] [-Mode classic|enhanced|remaster]
# Build the mod first (util\build_mod.ps1). Screenshots go to notes\screenshots.
param([switch]$Helper, [ValidateSet('classic', 'enhanced', 'remaster')][string]$Mode = 'classic')
$ErrorActionPreference = 'Stop'
$modRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$testDir = $PSScriptRoot
$buildDir = Join-Path $testDir 'build'
$rtJar = Join-Path $modRoot 'util\j2re1.4.2_06\lib\rt.jar'
$classes = Join-Path $modRoot 'util\classes'
$modDir = Join-Path $modRoot 'util\mod'
$java = Join-Path $modRoot 'util\j2re1.4.2_06\bin\java.exe'
$javac = 'C:\Program Files\Java\jdk-17\bin\javac.exe'
$javap = 'C:\Program Files\Java\jdk-17\bin\javap.exe'
$shots = Join-Path $modRoot 'notes\screenshots'
$gameDir = Join-Path $modRoot 'util\sources\facade'   # the game's working directory (stageplay/helper paths resolve from it)

if (Test-Path -LiteralPath $buildDir) { Remove-Item -LiteralPath $buildDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $buildDir | Out-Null
New-Item -ItemType Directory -Force -Path $shots | Out-Null

& $javac -source 8 -target 8 -Xlint:-options -bootclasspath $rtJar -classpath "$modDir;$classes" -d $buildDir (Join-Path $testDir 'facade\UiSmoke.java')
if ($LASTEXITCODE -ne 0) { throw "javac failed" }
$built = Get-ChildItem -Path (Join-Path $buildDir 'facade') -Filter '*.class'
foreach ($cls in $built) {
  $bytes = [System.IO.File]::ReadAllBytes($cls.FullName)
  if ((($bytes[6] -shl 8) -bor $bytes[7]) -gt 48) { $bytes[6] = 0; $bytes[7] = 48; [System.IO.File]::WriteAllBytes($cls.FullName, $bytes) }
}
$bad = & $javap -c ($built | ForEach-Object { $_.FullName }) | Select-String -Pattern 'ldc(_w)?\s+#\d+\s+// class '
if ($bad) { throw "Illegal ldc <Class> in the test harness:`n$($bad -join "`n")" }

$settings = Join-Path $buildDir 'smoke-settings.properties'   # never touch the real util\mod\facademod.properties
[IO.File]::WriteAllText($settings, "ai.mode=$Mode`r`nai.enabled=$(if ($Mode -eq 'classic') { 'false' } else { 'true' })`r`n")
$cp = "$buildDir;$modDir;$classes"
$javaArgs = @('-Xverify:none', "-Dfacade.modSettings=$settings", '-cp', $cp, 'facade.UiSmoke', $shots)
if ($Helper) { $javaArgs += 'helper' }

$errFile = Join-Path $buildDir 'stderr.txt'
$outFile = Join-Path $buildDir 'stdout.txt'
$p = Start-Process -FilePath $java -ArgumentList $javaArgs -WorkingDirectory $gameDir -NoNewWindow -PassThru `
  -RedirectStandardError $errFile -RedirectStandardOutput $outFile
$null = $p.Handle   # keeps the exit code available after WaitForExit
Write-Host "java.exe started, PID $($p.Id)"
if (-not $p.WaitForExit(180000)) {
  Write-Host "Timeout: killing PID $($p.Id)"
  Stop-Process -Id $p.Id -Force
}
# kill only helper processes started by this JVM (its children)
Get-CimInstance Win32_Process -Filter "Name='FacadeOverlayHelper.exe'" | Where-Object { $_.ParentProcessId -eq $p.Id } |
  ForEach-Object { Write-Host "Stopping helper PID $($_.ProcessId)"; Stop-Process -Id $_.ProcessId -Force }

Get-Content $outFile | Where-Object { $_ -match '^\[smoke\]' -or $_ -match 'ERROR|WARN' }
$err = Get-Content $errFile -Raw
if ($err) { Write-Host "---- stderr ----"; Write-Host $err }
Write-Host "exit code: $($p.ExitCode)"
exit $p.ExitCode
