param([switch]$Restore, [switch]$BuildOnly, [string]$BuildDir = '')   # -BuildDir: other folder than build\display (release build)
$ErrorActionPreference = 'Stop'
# Builds and installs the display layer (large, sharp, full-screen picture; see notes\display.md).
#   src\display\facade_display.c  ->  build\display\DINPUT8.dll  ->  util\sources\facade\DINPUT8.dll
# No game file is replaced: the game comes without a DINPUT8.dll and takes the one from Windows.
#   -Restore    removes the DLL again: the game is exactly as before
#   -BuildOnly  compiles only
# Building needs Visual Studio 2022 (C++ tools). Without it, the DLL already in build\display is installed. -Restore needs nothing.
# Test without the game: util\test\display_test.ps1

$modRoot = Split-Path -Parent $PSScriptRoot
$src = Join-Path $modRoot 'src\display\facade_display.c'
$def = Join-Path $modRoot 'src\display\facade_display.def'
$outDir = if ($BuildDir) { $BuildDir } else { Join-Path $modRoot 'build\display' }
$out = Join-Path $outDir 'DINPUT8.dll'
$gameDir = Join-Path $PSScriptRoot 'sources\facade'
$installed = Join-Path $gameDir 'DINPUT8.dll'
$marker = Join-Path $PSScriptRoot 'mod\display.starting'

function Test-Game {
  $exe = Join-Path $gameDir 'animEngineStarter.exe'
  [bool](Get-CimInstance Win32_Process -Filter "Name='animEngineStarter.exe'" | Where-Object { $_.ExecutablePath -eq $exe })
}
# Our DLL carries this product name; anything else with that file name is not ours to touch.
function Test-Ours($path) { (Get-Item -LiteralPath $path).VersionInfo.ProductName -eq 'Facade Remastered display' }

if ($Restore) {
  if (Test-Game) { throw 'The game is running. Close it first.' }
  if (Test-Path -LiteralPath $installed) {
    if (-not (Test-Ours $installed)) { throw "$installed is not from this mod; nothing removed" }
    Remove-Item -LiteralPath $installed
  }
  if (Test-Path -LiteralPath "$installed.orig") { Move-Item -LiteralPath "$installed.orig" -Destination $installed }
  if (Test-Path -LiteralPath $marker) { Remove-Item -LiteralPath $marker }
  Write-Host 'Display layer removed: the game shows its original picture.'
  exit 0
}

$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$vs = $null
if (Test-Path -LiteralPath $vswhere) { $vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath }
if (-not $vs) {
  if ($BuildOnly -or -not (Test-Path -LiteralPath $out)) { throw 'Visual Studio with the C++ tools is needed to build the display layer' }
  Write-Host "No Visual Studio on this computer: installing the DLL that is already in build\display"
} else {
$vcvars = Join-Path $vs 'VC\Auxiliary\Build\vcvarsamd64_x86.bat'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$rc = Join-Path $modRoot 'src\display\facade_display.rc'
$bat = Join-Path $outDir 'build.cmd'
# /MT: no runtime DLL needed on the player's computer
@"
@echo off
set "PATH=%PATH%;$(Split-Path -Parent $vswhere)"
call "$vcvars" >nul || exit /b 1
cd /d "$outDir" || exit /b 1
rc /nologo /fo facade_display.res "$rc" || exit /b 1
cl /nologo /LD /MT /O2 /W3 /GS /Brepro "$src" facade_display.res /Fe:DINPUT8.dll /link /Brepro /DEF:"$def" /SUBSYSTEM:WINDOWS,6.00 user32.lib gdi32.lib opengl32.lib || exit /b 1
"@ | Set-Content -LiteralPath $bat -Encoding ascii
& cmd.exe /c "`"$bat`""
if ($LASTEXITCODE -ne 0) { throw "build failed with exit code $LASTEXITCODE" }
}
Write-Host "Built $out ($((Get-Item -LiteralPath $out).Length) bytes)"
if ($BuildOnly) { exit 0 }

if (Test-Game) { throw 'The game is running: built, but not installed. Close the game and run this again.' }
if ((Test-Path -LiteralPath $installed) -and -not (Test-Ours $installed)) {
  if (Test-Path -LiteralPath "$installed.orig") { throw "$installed is not from this mod, and a .orig exists already" }
  Move-Item -LiteralPath $installed -Destination "$installed.orig"
}
Copy-Item -LiteralPath $out -Destination $installed -Force
# Same integrity level as the exe (Medium): the folder hands down Low, and with a Low file next to a Medium exe the game hangs.
& icacls.exe $installed /setintegritylevel M | Out-Null
if ($LASTEXITCODE -ne 0) { Remove-Item -LiteralPath $installed; throw 'could not set the Medium integrity label; not installed' }
Write-Host "Installed $installed"
