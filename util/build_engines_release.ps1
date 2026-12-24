param(
  [ValidateSet('breeze', 'qwen-cuda', 'qwen-cpu')]
  [string[]]$Only = @('breeze', 'qwen-cpu', 'qwen-cuda'),   # built in this order
  [string]$Archs = '75;86-real;89-real;120a-real',   # no suffix = machine code and PTX, -real = machine code only
  [int]$Jobs = 0,          # at most this many compilers at once; 0 = half of the processor threads. Less if memory is short
  [ValidateSet('BelowNormal', 'Normal')]
  [string]$Priority = 'BelowNormal',   # of the compilers; BelowNormal gets nothing while other programs use the whole processor
  [string]$Drive = 'B:',   # free drive letter: the compilers only ever see this neutral path
  [string]$Work = '',      # default build\engines-work (about 1.5 GB, deleted at the end)
  [string]$Out = '',       # default build\dist\engines
  [double]$MinFreeGB = 8,  # stop when less than this would stay free
  [double]$MinCommitGB = 4, # freeze the compilers while Windows can promise less memory than this
  [switch]$FetchOnly,      # download and unpack only
  [switch]$KeepWork        # keep the work folder: the next run continues there
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
# Release builds of the two speech engines for other people's computers (notes/installer/engines.md):
#   build\dist\engines\breeze\      breeze-server.exe + ggml, NVIDIA
#   build\dist\engines\qwen-cuda\   qwen.dll + ggml, NVIDIA
#   build\dist\engines\qwen-cpu\    qwen.dll + ggml, processor only
#   build\dist\engines\nvidia-files.json   what the installer must fetch from NVIDIA itself; no NVIDIA file is in the folders
# Same pinned sources and patches as build_voice.ps1 (checked below). Different from it: every graphics card that CUDA 13
# supports instead of only the one in this computer, no instructions of only this processor (AVX2 is the minimum), the C++
# runtime is linked in, no paths of this computer in the files. Never touches util\.

$modRoot = Split-Path -Parent $PSScriptRoot
if (-not $Work) { $Work = Join-Path $modRoot 'build\engines-work' }
if (-not $Out) { $Out = Join-Path $modRoot 'build\dist\engines' }
$patchFile = Join-Path $modRoot 'src\llm\voice\engine\patch_breeze.py'

# pinned sources: must be the ones in build_voice.ps1
$qwenRepo = 'ServeurpersoCom/qwentts.cpp'; $qwenSha = 'f7e9ad57e01b2fb6a3f55785d683e09a19cc0153'
$ggmlRepo = 'ServeurpersoCom/ggml';        $ggmlSha = '9b044a1dabb929ba14444fab3fdff5ddebe067ee'
$brzRepo = 'HoppouAI/Breeze-TTS-2.cpp';    $brzSha = '4110a9fff4e47d4d1ba850d92d81f3ba86bf39c6'
$brzGgmlRepo = 'ggml-org/ggml';            $brzGgmlSha = '36da57138425487184aa1da2eee2cde155909c6f'
$cudaVersion = '13.0.2'
$kvTokens = 1024
$redist = 'https://developer.download.nvidia.com/compute/cuda/redist'
$installed = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'build_voice.ps1'))
foreach ($p in @("'$qwenSha'", "'$ggmlSha'", "'$brzSha'", "'$brzGgmlSha'", "`$cudaVersion = '$cudaVersion'", "`$kvTokens = $kvTokens ")) {
  if (-not $installed.Contains($p)) { throw "build_voice.ps1 uses other sources now: $p is not in it. Bring both scripts in line." }
}
# the first line of BUILD.txt starts like the one build_voice.ps1 writes, so that it accepts these engines as up to date
$engineStamp = "$qwenSha $ggmlSha cuda$cudaVersion kv$kvTokens v1"
$brzStamp = "$brzSha $brzGgmlSha cuda$cudaVersion patch$((Get-FileHash -LiteralPath $patchFile -Algorithm SHA256).Hash.Substring(0, 12))"

Add-Type -AssemblyName Microsoft.VisualBasic
Add-Type -AssemblyName System.IO.Compression.FileSystem
# Freezing the compilers while the game runs: this script and everything it starts are in one Windows job, so the list of processes
# in it is exact and nobody else's process can be meant
Add-Type -TypeDefinition @'
using System; using System.Collections.Generic; using System.Runtime.InteropServices;
public static class OwnJob {
  [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateJobObjectW(IntPtr attributes, string name);
  [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
  [DllImport("kernel32.dll")] static extern bool QueryInformationJobObject(IntPtr job, int kind, byte[] data, int size, IntPtr length);
  [DllImport("kernel32.dll")] static extern bool IsProcessInJob(IntPtr process, IntPtr job, out bool result);
  [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint access, bool inherit, int id);
  [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
  [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
  [DllImport("ntdll.dll")] static extern int NtSuspendProcess(IntPtr process);
  [DllImport("ntdll.dll")] static extern int NtResumeProcess(IntPtr process);
  static IntPtr job;
  static Dictionary<int, IntPtr> held = new Dictionary<int, IntPtr>();
  public static bool Join() { job = CreateJobObjectW(IntPtr.Zero, null); return AssignProcessToJobObject(job, GetCurrentProcess()); }
  public static int Freeze() {
    int me = System.Diagnostics.Process.GetCurrentProcess().Id;
    for (bool more = true; more; ) {                 // again until no new child has appeared meanwhile
      more = false;
      byte[] d = new byte[8 + 8 * 1024];
      if (!QueryInformationJobObject(job, 3, d, d.Length, IntPtr.Zero)) break;
      for (int i = 0, n = BitConverter.ToInt32(d, 4); i < n; i++) {
        int id = (int)BitConverter.ToInt64(d, 8 + 8 * i);
        if (id == me || held.ContainsKey(id)) continue;
        IntPtr h = OpenProcess(0x1800, false, id);   // suspend/resume, query
        bool ours;
        if (h == IntPtr.Zero) continue;
        if (IsProcessInJob(h, job, out ours) && ours && NtSuspendProcess(h) == 0) { held[id] = h; more = true; } else CloseHandle(h);
      }
    }
    return held.Count;
  }
  public static void Thaw() { foreach (IntPtr h in held.Values) { NtResumeProcess(h); CloseHandle(h); } held.Clear(); }
}
'@
if (-not [OwnJob]::Join()) { throw 'could not create a job object' }

function Say($text) { Write-Host ('{0:HH:mm:ss} {1}' -f (Get-Date), $text) }

function Assert-Space($needGB, $what) {
  $free = (New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($Work))).AvailableFreeSpace / 1GB
  if ($free - $needGB -lt $MinFreeGB) { throw ("not enough disk space for {0}: {1:n1} GB free, {2:n1} needed, {3:n1} must stay free" -f $what, $free, $needGB, $MinFreeGB) }
}

function Test-Playing {
  # the game's window, or its own Java 1.4 (not somebody's newer Java). The launcher's tests start stand-ins of the same name
  # under %TEMP%\flt-*: nobody plays those. A process whose path cannot be read counts as the game
  $found = @(Get-Process -Name animEngineStarter -ErrorAction SilentlyContinue) +
           @(Get-Process -Name java, javaw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '*j2re1.4*' })
  @($found | Where-Object { $_.Path -notmatch '\\Temp\\flt-[^\\]+\\' }).Count -gt 0
}

$commitLimit = New-Object Diagnostics.PerformanceCounter('Memory', 'Commit Limit')
$committed = New-Object Diagnostics.PerformanceCounter('Memory', 'Committed Bytes')
function Get-Commit { ($commitLimit.NextValue() - $committed.NextValue()) / 1GB }       # what Windows can still promise, in GB

function Wait-Game {
  if (Test-Playing) { Say 'the game is running: waiting until it is closed'; while (Test-Playing) { Start-Sleep -Seconds 20 }; Say 'going on' }
}

function Expand-Into($zip, $dest) {
  # unpack without the archive's top folder
  $z = [IO.Compression.ZipFile]::OpenRead($zip)
  try {
    $root = [IO.Path]::GetFullPath($dest).TrimEnd('\') + '\'
    foreach ($e in $z.Entries) {
      $rel = $e.FullName.Substring($e.FullName.IndexOf('/') + 1)
      if ($rel -eq '' -or $rel.EndsWith('/')) { continue }
      $p = [IO.Path]::GetFullPath((Join-Path $dest $rel))
      if (-not $p.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) { throw "bad path in archive: $rel" }
      [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($p)) | Out-Null
      [IO.Compression.ZipFileExtensions]::ExtractToFile($e, $p, $true)
    }
  } finally { $z.Dispose() }
}

function Get-Many($list) {
  # @(@(url, path), ...) at the same time; partial files are resumed
  $running = foreach ($i in $list) {
    $p = Start-Process -FilePath curl.exe -ArgumentList @('-sSfL', '--retry', '8', '--retry-delay', '3', '-C', '-', '-o', "`"$($i[1])`"", $i[0]) -PassThru -WindowStyle Hidden
    $null = $p.Handle
    [pscustomobject]@{ P = $p; Url = $i[0] }
  }
  foreach ($r in $running) { $r.P.WaitForExit(); if ($r.P.ExitCode -ne 0) { throw "download failed ($($r.P.ExitCode)): $($r.Url)  (run the script again to resume)" } }
}

function Get-Source($repo, $sha, $dest) {
  $zip = Join-Path $Work ('src-' + $sha.Substring(0, 12) + '.zip')
  if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip }
  & curl.exe -sSfL --retry 5 -o $zip "https://github.com/$repo/archive/$sha.zip"
  if ($LASTEXITCODE -ne 0) { throw "download failed: $repo" }
  Expand-Into $zip $dest
  Remove-Item -LiteralPath $zip
}

function Test-Ready($dir, $stamp) {
  $t = Join-Path $dir 'READY.txt'
  (Test-Path -LiteralPath $t) -and ([IO.File]::ReadAllText($t).Trim() -eq $stamp)
}

function Clear-Folder($names) { foreach ($n in $names) { $x = Join-Path $Work $n; if (Test-Path -LiteralPath $x) { Remove-Item -LiteralPath $x -Recurse -Force } } }

# ---------------------------------------------------------------------------------------------------------- preparation
$needCuda = @($Only | Where-Object { $_ -ne 'qwen-cpu' }).Count -gt 0
if ($needCuda -and -not (Test-Path -LiteralPath (Join-Path $Work 'cuda\READY.txt'))) { Assert-Space 1.7 "NVIDIA's compiler" }
New-Item -ItemType Directory -Force -Path $Work, $Out, (Join-Path $Work 't') | Out-Null
$Work = (Resolve-Path -LiteralPath $Work).Path.TrimEnd('\')
$mapped = (& subst.exe) | Where-Object { $_ -like "$Drive\*" } | Select-Object -First 1
if ($mapped) {
  if (($mapped -split '=> ', 2)[1].TrimEnd('\') -ne $Work) { throw "$Drive is already in use: $mapped" }
} else {
  if (Test-Path -LiteralPath "$Drive\") { throw "$Drive is already in use, choose another with -Drive" }
  & subst.exe $Drive $Work
  if ($LASTEXITCODE -ne 0) { throw "subst $Drive failed" }
}

try {
  $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
  $vs = if (Test-Path -LiteralPath $vswhere) { & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath | Select-Object -First 1 }
  if (-not $vs) { throw 'Visual Studio C++ tools not found' }
  $vcomp = Get-ChildItem -Path "$vs\VC\Redist\MSVC\*\x64\Microsoft.VC*.OpenMP\vcomp140.dll" | Sort-Object FullName | Select-Object -Last 1
  if (-not $vcomp) { throw 'vcomp140.dll not found in the redistributable folder of Visual Studio' }
  $dumpbin = Get-ChildItem -Path "$vs\VC\Tools\MSVC\*\bin\Hostx64\x64\dumpbin.exe" | Sort-Object FullName | Select-Object -Last 1

  if (-not $FetchOnly) {
    # the compiler's environment, asked once: vcvars64.bat starts dozens of small programs
    $lines = & cmd.exe /c "`"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul 2>&1 && set"
    if ($LASTEXITCODE -ne 0) { throw 'vcvars64.bat failed' }
    foreach ($l in $lines) { $k, $v = $l -split '=', 2; if ($k) { [Environment]::SetEnvironmentVariable($k, $v) } }
    if (-not $env:VCToolsInstallDir) { throw 'vcvars64.bat did not set up the compiler' }
  }
  if (-not (Test-Path -LiteralPath "$Work\tools\Scripts\ninja.exe")) {
    Say 'fetching cmake and ninja'
    $env:UV_CACHE_DIR = "$Work\uv"; $env:UV_PYTHON_INSTALL_DIR = "$Work\python"; $env:UV_LINK_MODE = 'copy'
    & uv venv -q --clear --managed-python --python 3.12 "$Work\tools"
    & uv pip install -q --python "$Work\tools\Scripts\python.exe" cmake==4.5.1 ninja==1.13.2
    if ($LASTEXITCODE -ne 0) { throw 'could not install cmake/ninja' }
    Clear-Folder @('uv')
  }
  if ($needCuda -and -not (Test-Ready "$Work\cuda" $cudaVersion)) {
    Say "fetching NVIDIA's compiler $cudaVersion (0.5 GB)"
    $man = Invoke-RestMethod -UseBasicParsing "$redist/redistrib_$cudaVersion.json"
    $parts = foreach ($c in @('cuda_cccl', 'cuda_crt', 'cuda_cudart', 'cuda_nvcc', 'cuda_nvml_dev', 'libnvvm', 'libcublas')) {
      $w = $man.$c.'windows-x86_64'
      [pscustomobject]@{ Name = $c; Url = "$redist/$($w.relative_path)"; Size = [long]$w.size; Sha = $w.sha256; Zip = "$Work\$c.zip" }
    }
    $missing = @($parts | Where-Object { -not ((Test-Path -LiteralPath $_.Zip) -and (Get-Item -LiteralPath $_.Zip).Length -eq $_.Size) })
    if ($missing) { Get-Many @($missing | ForEach-Object { , @($_.Url, $_.Zip) }) }
    foreach ($p in $parts) {
      if ((Get-FileHash -LiteralPath $p.Zip -Algorithm SHA256).Hash -ne $p.Sha.ToUpper()) { Remove-Item -LiteralPath $p.Zip; throw "checksum mismatch: $($p.Url)" }
      Expand-Into $p.Zip "$Work\cuda"
      Remove-Item -LiteralPath $p.Zip
    }
    # what the installer has to fetch: the archives as NVIDIA lists them, and the files it needs out of them
    $files = foreach ($f in @(@('libcublas', 'cublas64_13.dll'), @('libcublas', 'cublasLt64_13.dll'))) {     # not cudart64_13.dll: it is linked in
      $d = Get-Item -LiteralPath "$Work\cuda\bin\x64\$($f[1])"
      [ordered]@{ name = $f[1]; archive = $f[0]; size = $d.Length; sha256 = (Get-FileHash -LiteralPath $d.FullName -Algorithm SHA256).Hash.ToLower() }
    }
    $archives = foreach ($p in ($parts | Where-Object { $_.Name -eq 'libcublas' })) { [ordered]@{ name = $p.Name; url = $p.Url; size = $p.Size; sha256 = $p.Sha } }
    [ordered]@{ manifest = "$redist/redistrib_$cudaVersion.json"; archives = @($archives); files = @($files) } | ConvertTo-Json -Depth 4 |
      Set-Content -LiteralPath (Join-Path $Out 'nvidia-files.json') -Encoding ASCII
    Remove-Item -Path "$Work\cuda\bin\x64\cublas*.dll"         # 0.5 GB; compiling needs only the .lib files
    Set-Content -LiteralPath "$Work\cuda\READY.txt" -Value $cudaVersion -Encoding ASCII
  }

  if ($Only -contains 'breeze' -and -not (Test-Ready "$Work\breeze" $brzStamp)) {
    Say 'fetching the Breeze sources'
    Clear-Folder @('breeze', 'breeze-o')
    Get-Source $brzRepo $brzSha "$Work\breeze"
    Get-Source $brzGgmlRepo $brzGgmlSha "$Work\breeze\third_party\ggml"
    & "$Work\tools\Scripts\python.exe" -I $patchFile "$Work\breeze"
    if ($LASTEXITCODE -ne 0) { throw 'the speed patch does not fit the Breeze sources' }
    Set-Content -LiteralPath "$Work\breeze\READY.txt" -Value $brzStamp -Encoding ASCII
  }
  if (@($Only | Where-Object { $_ -like 'qwen*' }).Count -and -not (Test-Ready "$Work\qwen" $engineStamp)) {
    Say 'fetching the Qwen sources'
    Clear-Folder @('qwen', 'qwen-cuda-o', 'qwen-cpu-o')
    Get-Source $qwenRepo $qwenSha "$Work\qwen"
    Get-Source $ggmlRepo $ggmlSha "$Work\qwen\ggml"
    $pt = "$Work\qwen\src\pipeline-tts.cpp"
    $code = [IO.File]::ReadAllText($pt)
    if (([regex]::Matches($code, 'head_dim, 4096, pt->max_batch')).Count -ne 1) { throw 'pipeline-tts.cpp changed: cannot set the context size' }
    [IO.File]::WriteAllText($pt, $code.Replace('head_dim, 4096, pt->max_batch', "head_dim, $kvTokens, pt->max_batch"))
    Set-Content -LiteralPath "$Work\qwen\READY.txt" -Value $engineStamp -Encoding ASCII
  }
  if ($FetchOnly) { Say 'everything is fetched'; return }

  # ----------------------------------------------------------------------------------------------------------- compiling
  (Get-Process -Id $PID).PriorityClass = $Priority        # the compilers inherit this
  $maxJobs = if ($Jobs -gt 0) { $Jobs } else { [Math]::Max(2, [int][Math]::Floor([Environment]::ProcessorCount / 2)) }

  function Get-Jobs {
    # fewer when Windows can promise less than 6 GB (memory + page file): others must not run out of it. A job takes 0.2-1 GB
    $commit = Get-Commit
    $free = (New-Object Microsoft.VisualBasic.Devices.ComputerInfo).AvailablePhysicalMemory / 1GB
    $n = [Math]::Max(1, [Math]::Min($maxJobs, [Math]::Min([int][Math]::Floor($commit), [int][Math]::Floor($free / 0.7))))
    Say ('memory: {0:n1} GB can still be promised, {1:n1} GB are free: {2} jobs' -f $commit, $free, $n)
    $n
  }

  function Invoke-Build($name, $source, $flags, $target) {
    # GGML_NATIVE=OFF: do not ask which processor is in this computer; AVX2 + FMA + F16C + BMI2, no AVX-512
    $all = @('-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded', '-DBUILD_SHARED_LIBS=ON', '-DGGML_CCACHE=OFF',
             '-DGGML_NATIVE=OFF', '-DGGML_SSE42=ON', '-DGGML_AVX=ON', '-DGGML_AVX2=ON', '-DGGML_BMI2=ON',
             '-DGGML_AVX_VNNI=OFF', '-DGGML_AVX512=OFF', '-DGGML_AVX512_VBMI=OFF', '-DGGML_AVX512_VNNI=OFF', '-DGGML_AVX512_BF16=OFF') + $flags
    if ($name -ne 'qwen-cpu') {
      $all += @("-DCUDAToolkit_ROOT=`"$Drive/cuda`"", "-DCMAKE_CUDA_COMPILER=`"$Drive/cuda/bin/nvcc.exe`"", "-DCMAKE_CUDA_ARCHITECTURES=`"$Archs`"",
                "-DCMAKE_CUDA_FLAGS=`"-frandom-seed=release`"")
    }
    $cuda = if ($name -ne 'qwen-cpu') { "set `"CUDA_PATH=$Drive\cuda`"`r`nset `"PATH=$Drive\cuda\bin;%PATH%`"" } else { 'set "CUDA_PATH="' }
    # GIT_DIR: upstream asks git for a version, git would answer with this project's.  CL/LINK: read by every cl.exe and link.exe,
    # also those started by nvcc; /Brepro leaves the time of the build out of the files
    Set-Content -LiteralPath "$Work\$name.cmd" -Encoding ASCII -Value @"
@echo off
set "TEMP=$Drive\t"
set "TMP=$Drive\t"
set "GIT_DIR=$Drive\none"
set "CL=/Brepro"
set "LINK=/Brepro"
$cuda
set "PATH=$Drive\tools\Lib\site-packages\cmake\data\bin;$Drive\tools\Scripts;%PATH%"
$Drive
cd \
if not exist "$Drive\$name-o\build.ninja" (cmake -S "$Drive\$source" -B "$Drive\$name-o" -G Ninja $($all -join ' ') || exit /b 1)
cmake --build "$Drive\$name-o" -j %1 --target $target || exit /b 1
"@
    $blog = "$Work\$name.log"
    while ($true) {
      Wait-Game
      if ((Get-Commit) -lt $MinCommitGB) {
        Say ('memory is short ({0:n1} GB can still be promised): waiting' -f (Get-Commit))
        while ((Get-Commit) -lt $MinCommitGB + 1.5) { Start-Sleep -Seconds 5 }
      }
      $n = Get-Jobs
      Say "compiling $name ($n jobs$(if ($name -ne 'qwen-cpu') { ", graphics cards: $Archs" })), log: $blog"
      $p = Start-Process -FilePath cmd.exe -ArgumentList "/c `"`"$Work\$name.cmd`" $n >> `"$blog`" 2>&1`"" -PassThru -WindowStyle Hidden
      $null = $p.Handle
      try {
        while (-not $p.WaitForExit(2000)) {
          if (Test-Playing) {
            Say ('the game was started: {0} processes of this build are frozen' -f [OwnJob]::Freeze())
            while (Test-Playing) { Start-Sleep -Seconds 3 }
            [OwnJob]::Thaw()
            Say 'the game is closed: going on'
          }
          if ((Get-Commit) -lt $MinCommitGB) {
            Say ('memory is short ({0:n1} GB can still be promised): {1} processes of this build are frozen' -f (Get-Commit), [OwnJob]::Freeze())
            while ((Get-Commit) -lt $MinCommitGB + 1.5) { Start-Sleep -Seconds 5 }
            [OwnJob]::Thaw()
            Say 'there is memory again: going on'
          }
          Assert-Space 0 'going on'
        }
      } finally {
        # also after an error or Ctrl+C: nothing goes on in the background. ninja continues later where it was
        [OwnJob]::Thaw()
        if (-not $p.HasExited) { cmd.exe /c "taskkill /T /F /PID $($p.Id) >nul 2>&1"; $p.WaitForExit() }
      }
      if ($p.ExitCode -ne 0) { Get-Content -LiteralPath $blog -Tail 20 | Write-Host; throw "compiling $name failed, see $blog" }
      return
    }
  }

  function Publish-Engine($name, $files, $first) {
    $dir = Join-Path $Out $name
    if (Test-Path -LiteralPath $dir) { Remove-Item -LiteralPath $dir -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    foreach ($f in $files) { Copy-Item -Path $f -Destination $dir }
    Copy-Item -LiteralPath $vcomp.FullName -Destination $dir
    $src = if ($name -eq 'breeze') { 'breeze' } else { 'qwen' }
    if ($src -eq 'breeze') {
      Copy-Item -LiteralPath "$Work\breeze\LICENSE" -Destination "$dir\LICENSE-Breeze-TTS-2.cpp.txt"
      Copy-Item -LiteralPath "$Work\breeze\third_party\ggml\LICENSE" -Destination "$dir\LICENSE-ggml.txt"
      Copy-Item -LiteralPath $patchFile -Destination $dir      # Apache 2.0: say what was changed
      $mit = [IO.File]::ReadAllText("$Work\breeze\third_party\ggml\LICENSE")
      $mit = $mit.Substring($mit.IndexOf('Permission is hereby granted'))
      [IO.File]::WriteAllText("$dir\LICENSE-cpp-httplib.txt", "MIT License`n`nCopyright (c) 2024 Yuji Hirose. All rights reserved.`n`n" + $mit)
    } else {
      Copy-Item -LiteralPath "$Work\qwen\LICENSE" -Destination "$dir\LICENSE-qwentts.cpp.txt"
      Copy-Item -LiteralPath "$Work\qwen\ggml\LICENSE" -Destination "$dir\LICENSE-ggml.txt"
    }
    $text = @($first, '')
    if ($src -eq 'breeze') {
      $text += "Breeze-TTS-2.cpp  https://github.com/$brzRepo  commit $brzSha  Apache 2.0, changed by patch_breeze.py (in this folder)"
      $text += "ggml              https://github.com/$brzGgmlRepo  commit $brzGgmlSha  MIT"
      $text += 'cpp-httplib       https://github.com/yhirose/cpp-httplib  0.18.3  MIT'
    } else {
      $text += "qwentts.cpp       https://github.com/$qwenRepo  commit $qwenSha  MIT, changed: context of $kvTokens instead of 4096 tokens"
      $text += "ggml              https://github.com/$ggmlRepo  commit $ggmlSha  MIT"
    }
    $text += 'vcomp140.dll      Microsoft Visual C++ 2022 OpenMP runtime, unchanged, redistributable'
    $text += ''
    $text += 'Processor: x64 with AVX2, FMA and F16C. Windows 10 or 11, 64 bit. No Visual C++ runtime has to be installed.'
    if ($name -ne 'qwen-cpu') {
      $text += "Graphics card: NVIDIA, driver 580 or newer, compute capability 7.5 or higher. Compiled for: $Archs"
      $text += "Needs from NVIDIA CUDA $cudaVersion (not included): cublas64_13.dll, cublasLt64_13.dll"
    }
    $text += ''
    foreach ($f in (Get-ChildItem -LiteralPath $dir -File | Where-Object { $_.Extension -in '.dll', '.exe' } | Sort-Object Name)) {
      $text += '{0}  {1}  {2}' -f (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash.ToLower(), $f.Name, $f.Length
    }
    [IO.File]::WriteAllText("$dir\BUILD.txt", ($text -join "`r`n") + "`r`n")
    Test-Release $dir ($name -ne 'qwen-cpu')
  }

  function Test-Release($dir, $cuda) {
    # only DLLs that every Windows 10/11 has, our own, and (CUDA builds) NVIDIA's; no trace of this computer
    $ok = @('kernel32.dll', 'advapi32.dll', 'ws2_32.dll', 'user32.dll', 'shell32.dll', 'ole32.dll', 'bcrypt.dll') + @(Get-ChildItem -LiteralPath $dir -Filter *.dll | ForEach-Object { $_.Name.ToLower() })
    if ($cuda) { $ok += @('cublas64_13.dll', 'cublaslt64_13.dll', 'nvcuda.dll') }
    $latin = [Text.Encoding]::GetEncoding(28591)
    foreach ($f in (Get-ChildItem -LiteralPath $dir -File)) {
      if ($f.Name -like 'cu*' -or $f.Name -like 'nv*') { throw "NVIDIA file in ${dir}: $($f.Name)" }
      $raw = $latin.GetString([IO.File]::ReadAllBytes($f.FullName))
      foreach ($bad in @('\Users\', '/Users/', "\$env:USERNAME\", "/$env:USERNAME/", ('\' + (Split-Path -Leaf $modRoot) + '\'))) {
        foreach ($form in @($bad, ($bad.ToCharArray() -join "`0"))) {
          $at = $raw.IndexOf($form, [StringComparison]::OrdinalIgnoreCase)
          if ($at -ge 0) { throw "$($f.Name) contains '$bad' at $at" }
        }
      }
      if ($f.Name -eq 'BUILD.txt' -and $raw -match ('\b' + [regex]::Escape($env:USERNAME) + '\b|[A-Z]:\\')) { throw "BUILD.txt contains the user name or a path: $($Matches[0])" }
      if ($f.Extension -notin '.dll', '.exe') { continue }
      $deps = & $dumpbin.FullName -nologo -dependents $f.FullName | Where-Object { $_ -match '^\s+\S+\.dll$' } | ForEach-Object { $_.Trim().ToLower() }
      $alien = @($deps | Where-Object { $_ -notin $ok })
      if ($alien) { throw "$($f.Name) needs DLLs that a fresh Windows does not have: $($alien -join ', ')" }
      Say ('  ok {0,-20} {1,12:n0} bytes, needs {2}' -f $f.Name, $f.Length, ($deps -join ' '))
    }
  }

  foreach ($e in $Only) {
    if (-not (Test-Path -LiteralPath "$Work\$e-o\build.ninja")) { Assert-Space $(if ($e -eq 'qwen-cpu') { 0.1 } else { 0.6 }) $e }
    if ($e -eq 'breeze') {
      Invoke-Build 'breeze' 'breeze' @('-DBREEZE_VULKAN=OFF', '-DBREEZE_CUDA=ON', '-DBREEZE_MP3=OFF') 'breeze-server'
      Publish-Engine 'breeze' @("$Work\breeze-o\breeze-server.exe", "$Work\breeze-o\*.dll") "$brzStamp release gpu=$Archs"
    } elseif ($e -eq 'qwen-cuda') {
      Invoke-Build 'qwen-cuda' 'qwen' @('-DQWEN_SHARED=ON', '-DGGML_CUDA=ON') 'qwen'
      Publish-Engine 'qwen-cuda' @("$Work\qwen-cuda-o\*.dll") "$engineStamp release gpu=$Archs"
    } else {
      Invoke-Build 'qwen-cpu' 'qwen' @('-DQWEN_SHARED=ON', '-DGGML_CUDA=OFF') 'qwen'
      Publish-Engine 'qwen-cpu' @("$Work\qwen-cpu-o\*.dll") "$engineStamp release gpu=none"
    }
    Say "built $(Join-Path $Out $e)"
    if (-not $KeepWork) { Clear-Folder @("$e-o") }
  }
} finally {
  & subst.exe $Drive /D 2>&1 | Out-Null
}
if (-not $KeepWork) { Remove-Item -LiteralPath $Work -Recurse -Force; Say 'work folder deleted' }
