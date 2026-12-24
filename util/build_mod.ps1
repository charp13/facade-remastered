param(
  [string]$Game = '',      # folder with the game's "classes" and "j2re1.4.2_06" (default: this folder)
  [string]$Out = '',       # only compile, and put the classes here (release build); default: compile and install into util\mod
  [string]$Jdk = ''        # JDK 11 or newer (default: 17, with which the releases are made, else the newest one there is)
)
$ErrorActionPreference = 'Stop'
# Compiles the mod's Java classes (src\facade) against the player's own copy of the game, for its Java 1.4:
#   1. src\java\lang\StringBuilder.java (Java 1.4 has none; newer compilers use it for every "a" + b)
#   2. src\facade\**                     marked as Java 1.4 classes (major version 48)
#   3. no "ldc <class>" instruction may be left: Java 1.4 does not know it
#   4. install: util\mod\facade, then util\patch_classes.py (the names changed in the game's own classes)
$modRoot = Split-Path -Parent $PSScriptRoot
$src = Join-Path $modRoot 'src'
$install = -not $Out
if (-not $Game) { $Game = $PSScriptRoot }
if (-not $Out) { $Out = Join-Path $modRoot 'build\java' }
$classes = Join-Path $Game 'classes'
$rt = Join-Path $Game 'j2re1.4.2_06\lib\rt.jar'
foreach ($p in $classes, $rt) { if (-not (Test-Path -LiteralPath $p)) { throw "Not found: $p (-Game must be the 'util' folder of Facade)" } }

# Rebuilding while the game runs mixes old and new classes in the live JVM (NoSuchMethodError on lazily loaded classes).
if ($install -and (Get-Process -Name animEngineStarter -ErrorAction SilentlyContinue) -and -not $env:FACADEMOD_BUILD_WHILE_RUNNING) {
  throw 'Facade is running. Close the game before rebuilding the mod (set FACADEMOD_BUILD_WHILE_RUNNING=1 to override).'
}

if (-not $Jdk) {
  $all = @(Get-ChildItem -Path "$env:ProgramFiles\Java\*", "$env:ProgramFiles\Eclipse Adoptium\*", "$env:ProgramFiles\Microsoft\jdk*" -Directory -ErrorAction SilentlyContinue |
    Sort-Object { $v = [int]([regex]::Match($_.Name, '\d+').Value); if ($v -eq 17) { 999 } else { $v } } -Descending | ForEach-Object { $_.FullName }) + @($env:JAVA_HOME)
  $Jdk = $all | Where-Object { $_ -and (Test-Path -LiteralPath (Join-Path $_ 'bin\javac.exe')) } | Select-Object -First 1
  if (-not $Jdk) { throw 'No JDK found. Install one (for example Eclipse Temurin 17) or name its folder with -Jdk.' }
}
$javac = Join-Path $Jdk 'bin\javac.exe'

$boot = Join-Path $Out 'boot'
foreach ($d in $boot, (Join-Path $Out 'facade')) { if (Test-Path -LiteralPath $d) { for ($try = 1; ; $try++) { try { Remove-Item -LiteralPath $d -Recurse -Force -ErrorAction Stop; break } catch { if ($try -ge 10) { throw }; Start-Sleep -Milliseconds 700 } } } }
New-Item -ItemType Directory -Force -Path $boot | Out-Null
$list = Join-Path $Out 'sources.txt'
function Invoke-Javac([string]$bootPath, [string]$dest, [string[]]$files) {
  # an argument file: the names of all sources are too long for one command line; "/" because javac reads "\" as an escape there
  [IO.File]::WriteAllLines($list, @($files | ForEach-Object { '"' + $_.Replace('\', '/') + '"' }), (New-Object Text.UTF8Encoding $false))
  & $javac -nowarn -encoding UTF-8 -source 8 -target 8 -Xlint:-options -g:source,lines -bootclasspath $bootPath -classpath $classes -d $dest "@$list"
  if ($LASTEXITCODE -ne 0) { throw "javac failed with exit code $LASTEXITCODE" }
}
$sources = @(Get-ChildItem -LiteralPath (Join-Path $src 'facade') -Filter '*.java' -Recurse | ForEach-Object { $_.FullName } | Sort-Object)
Write-Host "Compiling $($sources.Count) source files with $Jdk"
Invoke-Javac $rt $boot @(Join-Path $src 'java\lang\StringBuilder.java')
Invoke-Javac "$boot;$rt" $Out $sources
Remove-Item -LiteralPath $list

$built = @(Get-ChildItem -LiteralPath $boot, (Join-Path $Out 'facade') -Filter '*.class' -Recurse)
foreach ($c in $built) {
  $b = [IO.File]::ReadAllBytes($c.FullName)
  if ((($b[6] -shl 8) -bor $b[7]) -gt 48) { $b[6] = 0; $b[7] = 48; [IO.File]::WriteAllBytes($c.FullName, $b) }
}
$javap = Join-Path $Jdk 'bin\javap.exe'
$paths = @($built | ForEach-Object { $_.FullName })
for ($i = 0; $i -lt $paths.Count; $i += 80) {      # in batches: all paths at once are too long for one command line
  $bad = & $javap -p -c $paths[$i..([Math]::Min($i + 79, $paths.Count - 1))] | Select-String -Pattern 'ldc(_w)?\s+#\d+\s+// class '
  if ($LASTEXITCODE -ne 0) { throw "javap failed with exit code $LASTEXITCODE" }
  if ($bad) { throw "Java 1.4 does not know this (a class literal such as Main.class in the source?):`n$($bad -join "`n")" }
}
if (-not $install) { Write-Host "Built $($built.Count) classes in $Out"; exit 0 }

$dest = Join-Path $PSScriptRoot 'mod\facade'
if (Test-Path -LiteralPath $dest) { Get-ChildItem -LiteralPath $dest -Filter '*.class' -Recurse | Remove-Item -Force }
& robocopy.exe (Join-Path $Out 'facade') $dest /E /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "copying to $dest failed ($LASTEXITCODE)" }
& python (Join-Path $PSScriptRoot 'patch_classes.py')
if ($LASTEXITCODE -ne 0) { throw "patch_classes.py failed (exit $LASTEXITCODE): the game cannot start like this" }
# The game's Java also loads classes from this folder; rt.jar itself stays as Sun made it.
$jre = Join-Path $PSScriptRoot 'j2re1.4.2_06\classes\java\lang'
New-Item -ItemType Directory -Force -Path $jre | Out-Null
Copy-Item -LiteralPath (Join-Path $boot 'java\lang\StringBuilder.class') -Destination $jre -Force
Write-Host "Built and installed $($built.Count) classes in $dest"
exit 0
