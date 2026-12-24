# Checks the display layer (build\display\DINPUT8.dll) with a stand-in engine in a window that is never shown.
# Does not touch the game. Build the DLL first: util\build_display.ps1 -BuildOnly. Pictures go to build\display\test\*.bmp
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$src = Join-Path $root 'src\display\test'; $t = Join-Path $root 'build\display\test'; $bin = Join-Path $t 'util\sources\facade'
New-Item -ItemType Directory -Force -Path $bin, (Join-Path $t 'util\mod'), (Join-Path $t 'logs') | Out-Null
$vsw = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer'; $vs = & "$vsw\vswhere.exe" -latest -products * -property installationPath
@"
@echo off
set "PATH=%PATH%;$vsw"
call "$vs\VC\Auxiliary\Build\vcvarsamd64_x86.bat" >nul || exit /b 1
cd /d "$bin" || exit /b 1
cl /nologo /LD /MT /O2 "$src\stand_in_engine.c" /Fe:animEngineDLL.dll /link user32.lib gdi32.lib opengl32.lib glu32.lib "$root\build\display\DINPUT8.lib" || exit /b 1
cl /nologo /MT "$src\starter.c" /Fe:starter.exe /link animEngineDLL.lib || exit /b 1
"@ | Set-Content (Join-Path $t 'build.cmd') -Encoding ascii
& cmd.exe /c "`"$(Join-Path $t 'build.cmd')`"" | Out-Null; if ($LASTEXITCODE) { throw 'test build failed' }
Copy-Item (Join-Path $root 'build\display\DINPUT8.dll') $bin -Force
$cases = @(
  @('full', 'display.mode=borderless;display.msaa=8;display.view=original', '', '8'), @('wide', 'display.mode=borderless;display.msaa=8', '1', '8'),
  @('window', 'display.mode=window;display.size=1270x926;display.msaa=4;display.view=original', '', '4'), @('noaa', 'display.mode=borderless;display.msaa=0', '1', '0'),
  @('original', 'display.mode=original', '', '0'))
$fail = 0; $marker = Join-Path $t 'util\mod\display.starting'; if (Test-Path $marker) { Remove-Item $marker }
foreach ($c in $cases) {
  $env:FACADE_DISPLAY = $c[1]; $env:TEST_WIDE = $c[2]; $env:TEST_SAMPLES = $c[3]; $env:TEST_ORIGINAL = $(if ($c[0] -eq 'original') { '1' } else { $null })
  $out = & (Join-Path $bin 'starter.exe') (Join-Path $t "$($c[0]).bmp"); $code = $LASTEXITCODE
  "== $($c[0]): $($out[-1])  $($out -match '^client')  $($out -match '^draw')"; $out -match '^FAIL'
  Get-Content (Join-Path $t 'logs\display.log') | ForEach-Object { "   $_" }
  if ($code) { $fail++ }
}
$env:FACADE_DISPLAY = $null; $env:TEST_WIDE = $null; $env:TEST_SAMPLES = $null; $env:TEST_ORIGINAL = $null
# a start that dies early must lead to a plainer picture next time: without anti-aliasing, then the original one, then all again
$env:FACADE_DISPLAY = 'display.mode=borderless;display.msaa=8'; $got = @()
for ($i = 0; $i -lt 4; $i++) { $env:TEST_CRASH = '1'; & (Join-Path $bin 'starter.exe') | Out-Null
  $l = Get-Content (Join-Path $t 'logs\display.log') -Raw; $got += $(if ($l -match 'mode borderless.* msaa 8') { 'full' } elseif ($l -match 'mode borderless.* msaa 0') { 'no aa' } else { 'original' }) }
$env:TEST_CRASH = $null; $env:FACADE_DISPLAY = $null; if (Test-Path $marker) { Remove-Item $marker }
"== fallback after crashes: $($got -join ', ')"; if (($got -join ',') -ne 'full,no aa,original,full') { $fail++ }
if ($fail) { "$fail case(s) failed"; exit 1 }
'display layer: all cases ok'
