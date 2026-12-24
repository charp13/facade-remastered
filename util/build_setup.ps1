param(
  [Parameter(Mandatory = $true)][string]$Payload,   # folder with payload.zip, payload.json and game-files.gz (util\make_release.py)
  [Parameter(Mandatory = $true)][string]$Out
)
$ErrorActionPreference = 'Stop'
# Builds the installer from src\setup and the controls it shares with the launcher. Only the C# 5 compiler that ships with Windows.
$modRoot = Split-Path -Parent $PSScriptRoot
$src = Join-Path $modRoot 'src\setup'
$l = Join-Path $modRoot 'src\launcher'
$fw = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$wpf = Join-Path $fw 'WPF'
$refs = @('System.dll', 'System.Core.dll', 'System.Web.Extensions.dll', 'System.Xaml.dll', 'System.Xml.dll', 'System.IO.Compression.dll', 'System.IO.Compression.FileSystem.dll',
  "$wpf\WindowsBase.dll", "$wpf\PresentationCore.dll", "$wpf\PresentationFramework.dll", "$wpf\UIAutomationTypes.dll") | ForEach-Object { "/reference:$_" }
$res = @("$Payload\payload.zip", "$Payload\payload.json", "$Payload\game-files.gz", "$src\downloads.json", "$src\patches.json", "$src\release.json", "$src\licence-breeze.txt", "$src\licence-nvidia.txt", "$l\theme.xaml", "$l\app.ico") |
  ForEach-Object { "/resource:$_,$(Split-Path -Leaf $_)" }
# the theme names the assembly, so the assembly keeps this name whatever the file is called
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('facade-setup-' + [Guid]::NewGuid().ToString('n')); New-Item -ItemType Directory -Path $tmp | Out-Null
try {
  $built = Join-Path $tmp 'Facade Remastered Setup.exe'
  $files = @(Get-ChildItem -LiteralPath $src -Filter '*.cs' | Sort-Object Name | ForEach-Object { $_.FullName }) + @('Controls.cs', 'Native.cs', 'PropsFile.cs', 'Ui.cs' | ForEach-Object { Join-Path $l $_ })
  & (Join-Path $fw 'csc.exe') /nologo /target:winexe /platform:anycpu /optimize+ /warn:4 /utf8output /codepage:65001 $refs $res "/win32icon:$l\app.ico" "/win32manifest:$src\app.manifest" "/out:$built" $files
  if ($LASTEXITCODE -ne 0) { throw "csc failed with exit code $LASTEXITCODE" }
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Out) | Out-Null
  Copy-Item -LiteralPath $built -Destination $Out -Force
} finally { Remove-Item -LiteralPath $tmp -Recurse -Force }
Write-Host "Built $Out ($((Get-Item -LiteralPath $Out).Length) bytes)"
exit 0
