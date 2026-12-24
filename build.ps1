param(
  [Parameter(Mandatory = $true)][string]$Game,   # folder of an installed, unmodified Facade 1.1; the Java classes are compiled against it, nothing of it is copied
  [switch]$NoVoices,                             # leave out the speech program (several hours the first time)
  [switch]$Author,                               # for a release: also stop when your user name or the name of this computer is in any file
  [string]$Jdk = '',                             # folder of a JDK (default: 17, else the newest)
  [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'; $env:PYTHONDONTWRITEBYTECODE = '1'      # compiled Python files would contain the path of this folder
# Builds release\Facade-Remastered-Setup.exe and release\SHA256SUMS.txt from the sources in this folder.
# Needs: Windows 10/11 with .NET Framework 4.8 (part of Windows), Visual Studio 2022 with the C++ tools, a JDK, Python 3.10 or newer,
# and for the speech program uv (https://docs.astral.sh/uv/).
$root = $PSScriptRoot
$util = Join-Path $root 'util'
$b = Join-Path $root 'build\parts'
$rel = Join-Path $root 'release'
$gameUtil = Join-Path $Game 'util'
if (-not (Test-Path -LiteralPath (Join-Path $gameUtil 'classes'))) { throw "Facade was not found in $Game" }
if (-not (Get-Command $Python -ErrorAction SilentlyContinue)) { throw 'Python was not found. Install Python 3.10 or newer, or name the program with -Python.' }
& $Python -c 'import sys; sys.exit(sys.version_info < (3, 10))'; if ($LASTEXITCODE) { throw 'Python 3.10 or newer is needed. -Python names another one.' }
if (-not (Test-Path -LiteralPath (Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'))) { throw 'Visual Studio 2022 with the C++ tools was not found.' }
if (-not $NoVoices -and -not (Test-Path -LiteralPath (Join-Path $b 'engines\breeze\breeze-server.exe')) -and -not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'uv was not found (https://docs.astral.sh/uv/). The speech program needs it; -NoVoices leaves that program out.' }
New-Item -ItemType Directory -Force -Path $b, $rel | Out-Null
Get-ChildItem -LiteralPath $rel -File | Remove-Item -Force      # a build that fails leaves no old release behind that looks like a new one
$who = @(if ($Author) { '--author' })
$step = 0
function Step([string]$what, [scriptblock]$do) {
  $script:step++; $t = Get-Date; Write-Host "[$script:step] $what"
  $global:LASTEXITCODE = 0; & $do
  if ($LASTEXITCODE) { throw "$what failed (exit $LASTEXITCODE)" }
  Write-Host ("    {0:n0} s" -f ((Get-Date) - $t).TotalSeconds)
}

Step 'Check: nothing here that must not be published' { & $Python (Join-Path $util 'check_public.py') $root $who }
Step 'Java classes' { & (Join-Path $util 'build_mod.ps1') -Game $gameUtil -Out (Join-Path $b 'java') -Jdk $Jdk }
Step 'Overlay helper' { & (Join-Path $util 'build_helper.ps1') -Out (Join-Path $b 'overlay.exe'); & $Python (Join-Path $util 'make_release.py') fix (Join-Path $b 'overlay.exe') }
Step 'Launcher' { & (Join-Path $util 'build_launcher.ps1') -Out (Join-Path $b 'launcher.exe'); & $Python (Join-Path $util 'make_release.py') fix (Join-Path $b 'launcher.exe') }
Step 'Picture layer' { & (Join-Path $util 'build_display.ps1') -BuildOnly -BuildDir (Join-Path $b 'display') }
Step 'C++ runtime for the voice helper' {
  # Microsoft allows passing these on with a program, unmodified, from the folder of an installed Visual Studio
  $vs = & (Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe') -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
  $crt = Get-ChildItem -Path (Join-Path $vs 'VC\Redist\MSVC\*\x64\Microsoft.VC*.CRT') -Directory | Sort-Object FullName | Select-Object -Last 1
  if (-not $crt) { throw 'The folder VC\Redist of Visual Studio was not found' }
  $to = Join-Path $b 'runtime'; New-Item -ItemType Directory -Force -Path $to | Out-Null
  foreach ($f in 'msvcp140.dll', 'msvcp140_1.dll') { Copy-Item -LiteralPath (Join-Path $crt.FullName $f) -Destination $to -Force }
}
if (-not $NoVoices) {
  Step 'Speech program' {
    if (Test-Path -LiteralPath (Join-Path $b 'engines\breeze\breeze-server.exe')) { Write-Host '    already built (delete build\parts\engines to build it again)' }
    else { & (Join-Path $util 'build_engines_release.ps1') -Only breeze -Out (Join-Path $b 'engines') -Work (Join-Path $root 'build\engines-work') }
  }
}
Step 'Installer' {
  & $Python (Join-Path $util 'make_release.py') payload $b (Join-Path $root 'build\payload'); if ($LASTEXITCODE) { throw 'payload' }
  & (Join-Path $util 'build_setup.ps1') -Payload (Join-Path $root 'build\payload') -Out (Join-Path $rel 'Facade-Remastered-Setup.exe')
  & $Python (Join-Path $util 'make_release.py') fix (Join-Path $rel 'Facade-Remastered-Setup.exe')
}
Step 'Check: the finished files' { & $Python (Join-Path $util 'check_public.py') $root $who --built (Join-Path $root 'build\payload\payload.zip') (Join-Path $rel 'Facade-Remastered-Setup.exe') }
Step 'Checksums' { & $Python (Join-Path $util 'make_release.py') sums $rel }
Write-Host "Done: $rel"
