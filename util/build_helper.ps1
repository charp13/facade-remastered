param([string]$Out = '')   # other output file (release build); default: util\mod\FacadeOverlayHelper.exe
$ErrorActionPreference = 'Stop'
# Builds the native overlay helper used by the mod menu (Insert-key overlay).
#   src\helper\FacadeOverlayHelper.cs  ->  util\mod\FacadeOverlayHelper.exe
# Uses the .NET Framework 4 C# compiler that ships with Windows (C# 5).
# /target:winexe = GUI subsystem: never creates/flashes a console window, while
# stdin/stdout still work through the pipes that Java's Runtime.exec provides.

$modRoot = Split-Path -Parent $PSScriptRoot
$src = Join-Path $modRoot 'src\helper\FacadeOverlayHelper.cs'
if (-not $Out) { $Out = Join-Path $PSScriptRoot 'mod\FacadeOverlayHelper.exe' }
$outDir = Split-Path -Parent $Out

$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $csc)) {
  $csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
}
if (-not (Test-Path -LiteralPath $csc)) { throw "csc.exe (.NET Framework 4) not found" }
if (-not (Test-Path -LiteralPath $src)) { throw "Source not found: $src" }

New-Item -ItemType Directory -Force -Path $outDir | Out-Null

Write-Host "Compiling $src"
& $csc /nologo /target:winexe /platform:anycpu /optimize+ /warn:4 `
  /reference:System.dll /reference:System.Core.dll /reference:System.Drawing.dll `
  "/out:$out" (Join-Path $modRoot 'src\helper\*.cs')
if ($LASTEXITCODE -ne 0) { throw "csc failed with exit code $LASTEXITCODE" }

# The helper must run at the same integrity level as the game (Medium since build_llm.ps1 -FixGameIntegrity): a Low helper
# cannot see the game process or the Insert key (Windows UIPI).
& icacls.exe $out /setintegritylevel M | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Warning "could not set a Medium integrity label on $out" }
$size = (Get-Item -LiteralPath $out).Length
Write-Host "Built $out ($size bytes)"
