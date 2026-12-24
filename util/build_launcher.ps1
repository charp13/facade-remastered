param([string]$Out = '')   # other output file (tests); default: "Facade Remastered.exe" in the project root
$ErrorActionPreference = 'Stop'
# Builds the launcher (notes/launcher.md):
#   src\launcher\*.cs + theme.xaml + app.manifest  ->  "Facade Remastered.exe" (one file, WPF, .NET Framework 4.8)
# Uses only the C# 5 compiler that ships with Windows; no SDK, no packages, no network.
# The icon is made from src\launcher\icon.svg (rect, circle, ellipse, path and text elements; plain fills and strokes).

$modRoot = Split-Path -Parent $PSScriptRoot
$src = Join-Path $modRoot 'src\launcher'
if (-not $Out) { $Out = Join-Path $modRoot 'Facade Remastered.exe' }
$fw = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
if (-not (Test-Path -LiteralPath $fw)) { $fw = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319' }
$csc = Join-Path $fw 'csc.exe'
if (-not (Test-Path -LiteralPath $csc)) { throw 'csc.exe (.NET Framework 4) not found' }

# ---------------------------------------------------------------- icon
Add-Type -AssemblyName PresentationCore, WindowsBase, System.Xaml
function New-Icon([string]$svgFile, [string]$icoFile) {
  $svg = ([xml](Get-Content -LiteralPath $svgFile -Raw -Encoding UTF8)).DocumentElement
  $inv = [Globalization.CultureInfo]::InvariantCulture
  $num = { param($v, $def) $t = "$v" -replace '(px|em)$', ''; if ($t) { [double]::Parse($t, $inv) } else { [double]$def } }
  $box = @($svg.GetAttribute('viewBox') -split '[ ,]+' | Where-Object { $_ } | ForEach-Object { [double]::Parse($_, $inv) })
  if ($box.Count -ne 4) { $box = @(0, 0, (& $num $svg.GetAttribute('width') 64), (& $num $svg.GetAttribute('height') 64)) }
  $brush = { param($e) $f = $e.GetAttribute('fill'); if ($f -eq 'none') { $null } elseif ($f) { [Windows.Media.BrushConverter]::new().ConvertFromInvariantString($f) } elseif ($e.GetAttribute('stroke')) { $null } else { [Windows.Media.Brushes]::Black } }
  $line = { param($e) $c = $e.GetAttribute('stroke'); if (-not $c) { return $null }; $q = [Windows.Media.Pen]::new([Windows.Media.BrushConverter]::new().ConvertFromInvariantString($c), (& $num $e.GetAttribute('stroke-width') 1)); if ($e.GetAttribute('stroke-linecap') -eq 'round') { $q.StartLineCap = $q.EndLineCap = 'Round' }; if ($e.GetAttribute('stroke-linejoin') -eq 'round') { $q.LineJoin = 'Round' }; $q }
  $pngs = foreach ($size in 16, 20, 24, 32, 40, 48, 64, 128, 256) {
    $v = [Windows.Media.DrawingVisual]::new(); $dc = $v.RenderOpen()
    $dc.PushTransform([Windows.Media.ScaleTransform]::new($size / $box[2], $size / $box[3]))
    $dc.PushTransform([Windows.Media.TranslateTransform]::new(-$box[0], -$box[1]))
    foreach ($e in $svg.SelectNodes('.//*')) {
      if ($size -lt (& $num $e.GetAttribute('data-min') 0)) { continue }
      $b = & $brush $e; $q = & $line $e
      switch ($e.LocalName) {
        'rect' { $rx = & $num $e.GetAttribute('rx') 0; $dc.DrawRoundedRectangle($b, $q, [Windows.Rect]::new((& $num $e.GetAttribute('x') 0), (& $num $e.GetAttribute('y') 0), (& $num $e.GetAttribute('width') 0), (& $num $e.GetAttribute('height') 0)), $rx, $rx) }
        'circle' { $r = & $num $e.GetAttribute('r') 0; $dc.DrawEllipse($b, $q, [Windows.Point]::new((& $num $e.GetAttribute('cx') 0), (& $num $e.GetAttribute('cy') 0)), $r, $r) }
        'ellipse' { $dc.DrawEllipse($b, $q, [Windows.Point]::new((& $num $e.GetAttribute('cx') 0), (& $num $e.GetAttribute('cy') 0)), (& $num $e.GetAttribute('rx') 0), (& $num $e.GetAttribute('ry') 0)) }
        'path' { $dc.DrawGeometry($b, $q, [Windows.Media.Geometry]::Parse($e.GetAttribute('d'))) }
        'text' {
          $fs = & $num $e.GetAttribute('font-size') 16
          $w = [Windows.FontWeight]::FromOpenTypeWeight([int](& $num $e.GetAttribute('font-weight') 400))
          $face = [Windows.Media.Typeface]::new([Windows.Media.FontFamily]::new('Segoe UI'), [Windows.FontStyles]::Normal, $w, [Windows.FontStretches]::Normal)
          $ft = [Windows.Media.FormattedText]::new($e.InnerText, $inv, 'LeftToRight', $face, $fs, $b, 1.0)
          $x = & $num $e.GetAttribute('x') 0; $y = & $num $e.GetAttribute('y') 0
          if ($e.GetAttribute('text-anchor') -eq 'middle') { $x -= $ft.Width / 2 } elseif ($e.GetAttribute('text-anchor') -eq 'end') { $x -= $ft.Width }
          if ($e.GetAttribute('dy') -match 'em$') { $y += $fs * (& $num $e.GetAttribute('dy') 0) }
          $dc.DrawText($ft, [Windows.Point]::new($x, $y - $ft.Baseline))
        }
      }
    }
    $dc.Close()
    $bmp = [Windows.Media.Imaging.RenderTargetBitmap]::new($size, $size, 96, 96, [Windows.Media.PixelFormats]::Pbgra32)
    $bmp.Render($v)
    $enc = [Windows.Media.Imaging.PngBitmapEncoder]::new(); $enc.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bmp))
    $ms = [IO.MemoryStream]::new(); $enc.Save($ms)
    , @($size, $ms.ToArray())
  }
  $o = [IO.MemoryStream]::new(); $bw = [IO.BinaryWriter]::new($o)
  $bw.Write([uint16]0); $bw.Write([uint16]1); $bw.Write([uint16]$pngs.Count)
  $off = 6 + 16 * $pngs.Count
  foreach ($p in $pngs) {
    $s = if ($p[0] -ge 256) { 0 } else { $p[0] }
    $bw.Write([byte]$s); $bw.Write([byte]$s); $bw.Write([byte]0); $bw.Write([byte]0); $bw.Write([uint16]1); $bw.Write([uint16]32)
    $bw.Write([uint32]$p[1].Length); $bw.Write([uint32]$off); $off += $p[1].Length
  }
  foreach ($p in $pngs) { $bw.Write([byte[]]$p[1]) }
  $bw.Flush(); [IO.File]::WriteAllBytes($icoFile, $o.ToArray())
}
$ico = Join-Path $src 'app.ico'
$svg = Join-Path $src 'icon.svg'
$other = $PSBoundParameters.ContainsKey('Out')      # a release build takes the icon as it is: the times of files mean nothing after a git clone
if ((Test-Path -LiteralPath $svg) -and (-not (Test-Path -LiteralPath $ico) -or (-not $other -and (Get-Item -LiteralPath $ico).LastWriteTimeUtc -lt (Get-Item -LiteralPath $svg).LastWriteTimeUtc))) {
  Write-Host "Icon: $svg -> $ico"
  New-Icon $svg $ico
}
if (-not (Test-Path -LiteralPath $ico)) { throw "No icon: $ico" }

# ---------------------------------------------------------------- compile
$wpf = Join-Path $fw 'WPF'
$refs = @('System.dll', 'System.Core.dll', 'System.Web.Extensions.dll', 'System.Xaml.dll', 'System.Security.dll', 'System.Windows.Forms.dll', 'System.Drawing.dll',
  (Join-Path $wpf 'WindowsBase.dll'), (Join-Path $wpf 'PresentationCore.dll'), (Join-Path $wpf 'PresentationFramework.dll'),
  (Join-Path $wpf 'UIAutomationTypes.dll'), (Join-Path $wpf 'System.Speech.dll')) | ForEach-Object { "/reference:$_" }
Write-Host "Compiling $src"
# the XAML names the assembly, so the assembly name must stay "Facade Remastered" whatever the file is called
$tmpDir = Join-Path ([IO.Path]::GetTempPath()) ('facade-launcher-' + [Guid]::NewGuid().ToString('n'))
New-Item -ItemType Directory -Path $tmpDir | Out-Null
try {
  $built = Join-Path $tmpDir 'Facade Remastered.exe'
  & $csc /nologo /target:winexe /platform:anycpu /optimize+ /warn:4 /utf8output /codepage:65001 $refs `
    "/win32icon:$ico" "/win32manifest:$(Join-Path $src 'app.manifest')" `
    "/resource:$(Join-Path $src 'theme.xaml'),theme.xaml" "/resource:$ico,app.ico" `
    "/out:$built" (Join-Path $src '*.cs')
  if ($LASTEXITCODE -ne 0) { throw "csc failed with exit code $LASTEXITCODE" }
  try { Copy-Item -LiteralPath $built -Destination $Out -Force }
  catch { throw "Cannot replace $Out - close the launcher first. $($_.Exception.Message)" }
} finally { Remove-Item -LiteralPath $tmpDir -Recurse -Force }
Write-Host "Built $Out ($((Get-Item -LiteralPath $Out).Length) bytes)"
