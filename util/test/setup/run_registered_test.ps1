param(
  [Parameter(Mandatory = $true)][string]$Exe,        # Facade-Remastered-Setup.exe
  [Parameter(Mandatory = $true)][string]$Game,       # an unmodified game; it is only read, and compared at the end
  [Parameter(Mandatory = $true)][string]$Work,       # about 1 GB
  [Parameter(Mandatory = $true)][string]$Downloads,
  [int]$Limit = 240
)
$ErrorActionPreference = 'Stop'
# The real thing, as a player has it: installed with shortcuts and an entry in Windows' list of apps, then removed with the button "Remove the mod" of the
# downloaded installer, which has to find the installation by itself. For a moment there are shortcuts on the desktop and in the start menu.
# The other window tests use --no-shortcuts and leave Windows alone. The window is outside of the screen; no key is pressed, no mouse moved.
# Not on a computer where the mod is installed already: this test would then look after that installation. It checks that first.
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$A = [Windows.Automation.AutomationElement]; $Tree = [Windows.Automation.TreeScope]; $Kind = [Windows.Automation.ControlType]; $n = 0; $t0 = Get-Date
$list = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall'; $shell = New-Object -ComObject WScript.Shell; $places = [Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop')
function Entries { @(Get-ChildItem $list | Where-Object { $_.PSChildName -like 'FacadeRemastered-*' }) }
function Links { @(Get-ChildItem -LiteralPath $places -Filter 'Fa*.lnk' | ForEach-Object { "$($_.FullName)|$($shell.CreateShortcut($_.FullName).TargetPath)|$($_.LastWriteTimeUtc.Ticks)" }) }
function Tree([string]$d) { @(Get-ChildItem -LiteralPath $d -Recurse -File -Force | ForEach-Object { "$($_.FullName.Substring($d.Length))|$($_.Length)|$($_.LastWriteTimeUtc.Ticks)" }) }
function Check([string]$name, $ok, $info = '') { if ($ok -eq $true) { $script:n++; Write-Host ("ok    {0}  ({1:n0} s)" -f $name, ((Get-Date) - $t0).TotalSeconds) } else { throw "FAIL  $name  $info" } }
function Window { $A::FromHandle($h) }
function All($k) { @((Window).FindAll($Tree::Descendants, (New-Object Windows.Automation.PropertyCondition($A::ControlTypeProperty, $k)))) }
function Text { (All $Kind::Text | ForEach-Object { $_.Current.Name }) -join ' | ' }
function Wait([scriptblock]$what, [int]$s = 30) { $end = (Get-Date).AddSeconds($s); while ((Get-Date) -lt $end) { try { if (& $what) { return $true } } catch { }; if (((Get-Date) - $t0).TotalSeconds -gt $Limit) { throw 'FAIL  time is up' }; Start-Sleep -Milliseconds 150 }; $false }
function Page([string]$head, [int]$s = 30) { Wait { All $Kind::Text | Where-Object { $_.Current.Name -like $head } } $s }
function Press([string]$name) { if (-not (Wait { $script:b = All $Kind::Button | Where-Object { $_.Current.Name -eq $name } | Select-Object -First 1; $b -and $b.Current.IsEnabled } 10)) { throw "FAIL  there is no button '$name'" }; $b.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke() }

if (@(Entries).Count -or (Test-Path -LiteralPath "$env:LOCALAPPDATA\Programs\Facade Remastered")) { Write-Host 'The mod is installed on this computer: this test is not for here. Nothing was done.'; exit 3 }
$keys = Join-Path $Work 'keys'; New-Item -ItemType Directory -Force -Path $keys | Out-Null; Set-Content -LiteralPath "$keys\deepseek.key" 'x'
$to = Join-Path $Work 'game'; $links = Links; $before = Tree $Game; $p = $null; $code = 1
try {
  $q = Start-Process -FilePath $Exe -ArgumentList "--silent --desktop --target `"$to`" --game `"$Game`" --parts picture --keys `"$keys`" --owned `"`" --downloads `"$Downloads`"" -PassThru -WindowStyle Hidden; [void]$q.Handle; $q.WaitForExit()
  $new = @(Links | Where-Object { $_ -notin $links }); Check 'installed, with an entry in Windows'' list of apps and two shortcuts of its own' ($q.ExitCode -eq 0 -and @(Entries).Count -eq 1 -and $new.Count -eq 2 -and @($new | Where-Object { $_ -like "*|$to\Facade Remastered.exe|*" }).Count -eq 2) ($new -join "`n")
  Check 'shortcuts that were there before are as they were' (@($links | Where-Object { $_ -notin (Links) }).Count -eq 0)
  New-Item -ItemType Directory -Force -Path "$to\stageplays" | Out-Null; Set-Content -LiteralPath "$to\stageplays\mine.txt" 'x'

  # no --target: it has to find the installation as it does for a player
  $p = Start-Process -FilePath $Exe -ArgumentList "--out-of-sight --keys `"$keys`" --owned `"`" --log `"$Work\window.log`"" -PassThru
  $mine = New-Object Windows.Automation.AndCondition((New-Object Windows.Automation.PropertyCondition($A::ProcessIdProperty, $p.Id)), (New-Object Windows.Automation.PropertyCondition($A::NameProperty, 'Mod Setup (fan mod)')))
  $script:h = [IntPtr]::Zero; if (-not (Wait { $e = $A::RootElement.FindFirst($Tree::Children, $mine); if ($e) { $script:h = [IntPtr]$e.Current.NativeWindowHandle; $true } })) { throw 'FAIL  no window' }
  Check 'started without a word it finds the installation' ((Page 'Version*is installed.') -and (Text) -like "*$to*") (Text)
  Press 'Remove the mod'; Check 'the button asks first, and names the stageplay' ((Page 'Remove the mod[?]') -and @(All $Kind::CheckBox | Where-Object { $_.Current.Name -like 'Also remove what is yours*stageplays*' }).Count -eq 1 -and (Test-Path -LiteralPath "$to\Facade Remastered.exe"))
  Press 'Remove'; Check 'removed' (Page 'Removed' 120) (Text)
  Check 'the mod and its copy of the game are gone, stageplay and settings are still there' (-not (Test-Path -LiteralPath "$to\util\sources") -and -not (Test-Path -LiteralPath "$to\Facade Remastered.exe") -and ((Get-ChildItem -LiteralPath $to -Recurse -File | ForEach-Object { $_.Name } | Sort-Object) -join ',') -eq 'facademod.properties,mine.txt') ((Get-ChildItem -LiteralPath $to -Recurse -File | Select-Object -First 9 | ForEach-Object { $_.FullName }) -join ', ')
  Check 'the entry in Windows'' list of apps is gone' (@(Entries).Count -eq 0); Check 'its shortcuts are gone, the others are as they were' (-not (Compare-Object @($links) @(Links))); Check 'the keys are untouched' (Test-Path -LiteralPath "$keys\deepseek.key")
  Press 'Close'; Check 'closed' ($p.WaitForExit(15000)); $p = $null
  Check 'the original game is exactly as before (names, sizes, times)' (-not (Compare-Object $before (Tree $Game))); $code = 0
} catch { Write-Host $_.Exception.Message } finally { if ($p -and -not $p.HasExited) { $p.Kill() } }
Write-Host $(if ($code) { "stopped after $n checks" } else { "All $n checks passed; $Work can be deleted" }); exit $code
