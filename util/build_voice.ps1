param(
  [switch]$Clean,        # delete util\mod\llm\voice (venv, engine, everything) except the downloaded models first
  [switch]$CleanModels,  # with -Clean: delete the models too (about 6 GB to download again)
  [switch]$Rebuild,      # compile the speech engine again even if it is already there
  [switch]$NoTest        # skip the self-test at the end
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
# Builds the neural voices (notes/voice.md) in util\mod\llm\voice\:
#   *.py, voices\   copied from src\llm\voice
#   breeze\         breeze-server.exe + ggml (Breeze TTS 2 engine, the acting voices), compiled here like bin\
#   python\, venv\  own Python 3.12 (uv) with onnxruntime + kokoro-onnx for the fallback voice; no PyTorch
#   bin\            qwen.dll + ggml (Qwen3-TTS engine), compiled here from pinned sources with the local Visual Studio
#   models\         downloaded, resumable, checked by SHA-256
# Idempotent: finished steps are skipped. After this, nothing needs the network.

$modRoot = Split-Path -Parent $PSScriptRoot
$src = Join-Path $modRoot 'src\llm\voice'
$out = Join-Path $PSScriptRoot 'mod\llm\voice'
$models = Join-Path $out 'models'
$bin = Join-Path $out 'bin'
$venvPy = Join-Path $out 'venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath (Join-Path $src 'voice_worker.py'))) { throw "Source not found: $src" }

# pinned sources
$qwenRepo = 'ServeurpersoCom/qwentts.cpp'; $qwenSha = 'f7e9ad57e01b2fb6a3f55785d683e09a19cc0153'   # 2026-12-14, MIT
$ggmlRepo = 'ServeurpersoCom/ggml';        $ggmlSha = '9b044a1dabb929ba14444fab3fdff5ddebe067ee'
$brzRepo = 'HoppouAI/Breeze-TTS-2.cpp'; $brzSha = '4110a9fff4e47d4d1ba850d92d81f3ba86bf39c6'        # v0.1.7, 2026-11-08, Apache 2.0
$brzGgmlRepo = 'ggml-org/ggml';        $brzGgmlSha = '36da57138425487184aa1da2eee2cde155909c6f'
$cudaVersion = '13.0.2'
$kvTokens = 1024      # talker context: 1024 tokens = 60 s of speech + reference; upstream's 4096 costs 340 MB more
$engineStamp = "$qwenSha $ggmlSha cuda$cudaVersion kv$kvTokens v1"
$patchFile = Join-Path $src 'engine\patch_breeze.py'
$brzStamp = "$brzSha $brzGgmlSha cuda$cudaVersion patch$((Get-FileHash -LiteralPath $patchFile -Algorithm SHA256).Hash.Substring(0, 12))"
$hfb = 'https://huggingface.co/HoppouAI/Breeze-TTS-2.cpp/resolve/e4fae6493ffb8bbeacc402d1b36f18dfa18fc8d5'
$hf = 'https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF/resolve/b7ee2e8c7459c3bea99da23e3d178125a7d1713c'
$ko = 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0'
$modelFiles = @(
  @('breeze-tts-2-q8_0.gguf',           "$hfb/breeze-tts-2-q8_0.gguf",          3568844480, 'a02bcc4b69b0601032727f8040c4942149b1b73aa0f69022fe5aaa6a8f0ef879'),
  @('qwen-tokenizer-12hz-Q8_0.gguf',    "$hf/qwen-tokenizer-12hz-Q8_0.gguf",    291150624,  '1883beeed99348fc35e23dd225e9082f93f6f8c109330a33d935baa8acdbfd94'),
  @('qwen-talker-1.7b-base-Q4_K_M.gguf', "$hf/qwen-talker-1.7b-base-Q4_K_M.gguf", 1219245248, 'ea393ebaf2167ea23ce9fc18b093822851358a950d7075cd47ab4f6ce23e887d'),
  @('qwen-talker-0.6b-base-Q4_K_M.gguf', "$hf/qwen-talker-0.6b-base-Q4_K_M.gguf", 628905056,  '4b468ec7b1f62b90ef4ca316c0aa57deadfd54b2cf9651703ea753cedaf04226'),
  @('kokoro-v1.0.onnx',                 "$ko/kokoro-v1.0.onnx",                 325532387,  '7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5'),
  @('voices-v1.0.bin',                  "$ko/voices-v1.0.bin",                  28214398,   'bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d')
)
$packages = @('numpy==2.5.5', 'onnxruntime==1.32.0', 'kokoro-onnx==0.6.1', 'phonemizer==3.6.0', 'espeakng-loader==0.2.4')

function Get-File($url, $path, $size, $sha) {
  # resumes a partial download; the finished file is verified once, then recognised by its size
  if ((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path).Length -eq $size)) { return }
  $part = "$path.part"
  Write-Host ("Downloading {0} ({1:n0} MB)" -f (Split-Path -Leaf $path), ($size / 1MB))
  $done = (Test-Path -LiteralPath $part) -and ((Get-Item -LiteralPath $part).Length -eq $size)
  if (-not $done) {
    & curl.exe -sSfL --retry 8 --retry-delay 3 -C - -o $part $url
    if ($LASTEXITCODE -ne 0) { throw "download failed ($LASTEXITCODE): $url  (run the script again to resume)" }
  }
  if ((Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash -ne $sha.ToUpper()) {
    Remove-Item -LiteralPath $part -Force; throw "checksum mismatch: $url"
  }
  Move-Item -LiteralPath $part -Destination $path -Force
}

function Expand-Into($zip, $dest) {
  # unpack without the archive's top folder; Expand-Archive is far too slow for these
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $z = [IO.Compression.ZipFile]::OpenRead($zip)
  try {
    $root = [IO.Path]::GetFullPath($dest) + '\'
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

if ($Clean -and (Test-Path -LiteralPath $out)) {
  Write-Host "Clean: removing $out$(if (-not $CleanModels) { ' (models are kept)' })"
  Get-ChildItem -LiteralPath $out -Force | Where-Object { $CleanModels -or $_.Name -ne 'models' } | Remove-Item -Recurse -Force
}
foreach ($d in @($out, $models, $bin, (Join-Path $out 'tmp'), (Join-Path $out 'cache'))) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
Set-Content -LiteralPath (Join-Path $out '.gitignore') -Value '*' -Encoding ASCII
# Files under util\ carry a Low integrity label and must not depend on %TEMP% or the user profile (notes/llm_sidecar.md §6)
$env:TEMP = $env:TMP = Join-Path $out 'tmp'
$env:UV_CACHE_DIR = Join-Path $out 'cache\uv'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $out 'python'
$env:HF_HOME = Join-Path $out 'cache\hf'
$env:UV_LINK_MODE = 'copy'

# 1. sources
foreach ($f in @('voice_worker.py', 'qwen_native.py', 'breeze_client.py')) { Copy-Item -LiteralPath (Join-Path $src $f) -Destination $out -Force }
$vd = Join-Path $out 'voices'
if (Test-Path -LiteralPath $vd) { Remove-Item -LiteralPath $vd -Recurse -Force }
Copy-Item -LiteralPath (Join-Path $src 'voices') -Destination $vd -Recurse
Write-Host "Copied sources to $out"

# 2. Python
$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv) { throw "uv not found on PATH (https://docs.astral.sh/uv/)" }
$stamp = Join-Path $out 'venv\packages.txt'
$want = $packages -join "`n"
if (-not ((Test-Path -LiteralPath $venvPy) -and (Test-Path -LiteralPath $stamp) -and ((Get-Content -LiteralPath $stamp -Raw).Trim() -eq $want))) {
  Write-Host 'Creating the voice venv (Python 3.12)'
  & uv venv -q --clear --managed-python --python 3.12 (Join-Path $out 'venv')
  if ($LASTEXITCODE -ne 0) { throw "uv venv failed ($LASTEXITCODE)" }
  & uv pip install -q --python $venvPy @packages
  if ($LASTEXITCODE -ne 0) { throw "uv pip install failed ($LASTEXITCODE)" }
  Set-Content -LiteralPath $stamp -Value $want -Encoding ASCII
} else { Write-Host 'venv ok' }
Get-Item -Path (Join-Path $out 'venv\Scripts\python*.exe'), (Join-Path $out 'python\*\python*.exe') |
  ForEach-Object {
    & icacls.exe $_.FullName /setintegritylevel M | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Warning "could not set a Medium integrity label on $($_.FullName)" }
  }

# 3. speech engines, compiled from pinned sources with the local Visual Studio; NVIDIA's compiler parts are fetched into a
#    temporary folder. An interrupted compilation continues where it stopped.
$brzDir = Join-Path $out 'breeze'
New-Item -ItemType Directory -Force -Path $brzDir | Out-Null
$b = Join-Path $out 'build'
$cap = & nvidia-smi.exe --query-gpu=compute_cap --format=csv,noheader 2>$null | Select-Object -First 1
$arch = if ($cap) { ($cap.Trim() -replace '\.', '') } else { '' }
if ($arch -eq '120') { $arch = '120a' }

function Test-Engine($dir, $file, $stamp) {
  $t = Join-Path $dir 'BUILD.txt'
  (Test-Path -LiteralPath (Join-Path $dir $file)) -and (Test-Path -LiteralPath $t) -and ((Get-Content -LiteralPath $t -Raw).Trim() -like "$stamp*")
}

function Get-Source($repo, $sha, $dest) {
  $zip = Join-Path $b 'src.zip'
  & curl.exe -sSfL --retry 5 -o $zip "https://github.com/$repo/archive/$sha.zip"
  if ($LASTEXITCODE -ne 0) { throw "download failed: $repo" }
  Expand-Into $zip $dest
  Remove-Item -LiteralPath $zip
}

function Get-BuildTools {
  if (-not (Test-Path -LiteralPath (Join-Path $b 'tools\Scripts\ninja.exe'))) {
    & uv venv -q --clear --managed-python --python 3.12 (Join-Path $b 'tools')
    & uv pip install -q --python (Join-Path $b 'tools\Scripts\python.exe') cmake==4.5.1 ninja==1.13.2
    if ($LASTEXITCODE -ne 0) { throw 'could not install cmake/ninja' }
  }
  $done = Join-Path $b 'cuda\READY.txt'
  if ($arch -and -not (Test-Path -LiteralPath $done)) {
    # NVIDIA's official redistributable parts, unpacked locally: no CUDA installation, no admin rights
    $redist = 'https://developer.download.nvidia.com/compute/cuda/redist'
    $man = Invoke-RestMethod -UseBasicParsing "$redist/redistrib_$cudaVersion.json"
    foreach ($c in @('cuda_cccl', 'cuda_crt', 'cuda_cudart', 'cuda_nvcc', 'cuda_nvml_dev', 'libnvvm', 'libcublas')) {
      $w = $man.$c.'windows-x86_64'
      $zip = Join-Path $b ([IO.Path]::GetFileName($w.relative_path))
      Get-File "$redist/$($w.relative_path)" $zip ([long]$w.size) $w.sha256
      Expand-Into $zip (Join-Path $b 'cuda')
      Remove-Item -LiteralPath $zip
    }
    Set-Content -LiteralPath $done -Value $cudaVersion -Encoding ASCII
  }
}

function Invoke-Build($name, $flags, $target) {
  $cf = (Join-Path $b 'cuda') -replace '\\', '/'
  if ($arch) { $flags += " -DCUDAToolkit_ROOT=`"$cf`" -DCMAKE_CUDA_COMPILER=`"$cf/bin/nvcc.exe`" -DCMAKE_CUDA_ARCHITECTURES=$arch-real" }
  $cmd = Join-Path $b "$name.cmd"
  Set-Content -LiteralPath $cmd -Encoding ASCII -Value @"
@echo off
call "$vs\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "CUDA_PATH=$b\cuda"
set "TEMP=$b\t"
set "TMP=$b\t"
if not exist "$b\t" mkdir "$b\t"
set "PATH=$b\tools\Scripts;$b\cuda\bin;%PATH%"
cmake -S "$b\$name" -B "$b\$name-o" -G Ninja -DCMAKE_BUILD_TYPE=Release $flags || exit /b 1
cmake --build "$b\$name-o" -j $jobs --target $target || exit /b 1
"@
  $blog = Join-Path $out "tmp\$name-build.log"
  & cmd.exe /c "`"$cmd`" > `"$blog`" 2>&1"
  if ($LASTEXITCODE -ne 0) { Get-Content -LiteralPath $blog -Tail 15; throw "compiling $name failed, see $blog" }
}

$needQwen = $Rebuild -or -not (Test-Engine $bin 'qwen.dll' $engineStamp)
$needBrz = $arch -and ($Rebuild -or -not (Test-Engine $brzDir 'breeze-server.exe' $brzStamp))
if (-not ($needQwen -or $needBrz)) {
  Write-Host 'speech engines ok'
} else {
  $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
  $vs = if (Test-Path -LiteralPath $vswhere) { & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath | Select-Object -First 1 }
  if (-not $vs) {
    Write-Warning 'Visual Studio C++ tools not found: the realistic voice engines cannot be compiled. Only the simpler fallback voices will work. Install "Desktop development with C++" and run this script again.'
  } else {
    # each compiler process wants up to 1 GB of memory: leave room for everything else that is running
    $os = Get-CimInstance Win32_OperatingSystem
    $jobs = [Math]::Max(2, [Math]::Min([Environment]::ProcessorCount, [int]($os.FreeVirtualMemory / 1MB / 1.5)))
    New-Item -ItemType Directory -Force -Path $b | Out-Null
    Get-BuildTools
    $cudaFlag = if ($arch) { 'ON' } else { 'OFF' }
    if ($needBrz) {
      Write-Host "Compiling the Breeze engine (about 10 minutes, $jobs jobs, GPU architecture $arch)"
      $ready = Join-Path $b 'breeze\READY.txt'
      if (-not ((Test-Path -LiteralPath $ready) -and ((Get-Content -LiteralPath $ready -Raw).Trim() -eq $brzStamp))) {
        foreach ($d in @('breeze', 'breeze-o')) { $x = Join-Path $b $d; if (Test-Path -LiteralPath $x) { Remove-Item -LiteralPath $x -Recurse -Force } }
        Get-Source $brzRepo $brzSha (Join-Path $b 'breeze')
        Get-Source $brzGgmlRepo $brzGgmlSha (Join-Path $b 'breeze\third_party\ggml')
        & $venvPy $patchFile (Join-Path $b 'breeze')
        if ($LASTEXITCODE -ne 0) { throw 'the speed patch does not fit the Breeze sources' }
        Set-Content -LiteralPath $ready -Value $brzStamp -Encoding ASCII
      }
      Invoke-Build 'breeze' '-DBREEZE_VULKAN=OFF -DBREEZE_CUDA=ON -DBREEZE_MP3=OFF' 'breeze-server'
      Remove-Item -Path (Join-Path $brzDir '*') -Recurse -Force
      Copy-Item -LiteralPath (Join-Path $b 'breeze-o\breeze-server.exe') -Destination $brzDir
      Copy-Item -Path (Join-Path $b 'breeze-o\*.dll') -Destination $brzDir
      Copy-Item -LiteralPath (Join-Path $b 'breeze\LICENSE') -Destination (Join-Path $brzDir 'LICENSE-Breeze-TTS-2.cpp.txt')
      & icacls.exe (Join-Path $brzDir 'breeze-server.exe') /setintegritylevel M | Out-Null
      Set-Content -LiteralPath (Join-Path $brzDir 'BUILD.txt') -Value "$brzStamp gpu=$arch" -Encoding ASCII
    }
    if ($needQwen) {
      Write-Host "Compiling the Qwen engine (about 10 minutes, $jobs jobs, GPU architecture: $(if ($arch) { $arch } else { 'none, processor only' }))"
      $ready = Join-Path $b 'qwen\READY.txt'
      if (-not ((Test-Path -LiteralPath $ready) -and ((Get-Content -LiteralPath $ready -Raw).Trim() -eq $engineStamp))) {
        foreach ($d in @('qwen', 'qwen-o')) { $x = Join-Path $b $d; if (Test-Path -LiteralPath $x) { Remove-Item -LiteralPath $x -Recurse -Force } }
        Get-Source $qwenRepo $qwenSha (Join-Path $b 'qwen')
        Get-Source $ggmlRepo $ggmlSha (Join-Path $b 'qwen\ggml')
        $pt = Join-Path $b 'qwen\src\pipeline-tts.cpp'
        $code = [IO.File]::ReadAllText($pt)
        if (([regex]::Matches($code, 'head_dim, 4096, pt->max_batch')).Count -ne 1) { throw 'pipeline-tts.cpp changed: cannot set the context size' }
        [IO.File]::WriteAllText($pt, $code.Replace('head_dim, 4096, pt->max_batch', "head_dim, $kvTokens, pt->max_batch"))
        Set-Content -LiteralPath $ready -Value $engineStamp -Encoding ASCII
      }
      Invoke-Build 'qwen' "-DBUILD_SHARED_LIBS=ON -DQWEN_SHARED=ON -DGGML_CUDA=$cudaFlag" 'qwen'
      Get-ChildItem -LiteralPath $bin -File | Where-Object { $_.Name -notlike 'cu*' } | Remove-Item -Force
      Copy-Item -Path (Join-Path $b 'qwen-o\*.dll') -Destination $bin
      Copy-Item -LiteralPath (Join-Path $b 'qwen\LICENSE') -Destination (Join-Path $bin 'LICENSE-qwentts.cpp.txt')
      Set-Content -LiteralPath (Join-Path $bin 'BUILD.txt') -Value "$engineStamp gpu=$arch" -Encoding ASCII
    }
    # both engines use the CUDA libraries in bin\ (0.5 GB)
    if ($arch) { foreach ($d in @('cublas64_13.dll', 'cublasLt64_13.dll', 'cudart64_13.dll')) { if (-not (Test-Path -LiteralPath (Join-Path $bin $d))) { Copy-Item -LiteralPath (Join-Path $b "cuda\bin\x64\$d") -Destination $bin } } }
    Remove-Item -LiteralPath $b -Recurse -Force
    Write-Host 'Built the speech engines'
  }
}

# 4. models
foreach ($m in $modelFiles) { Get-File $m[1] (Join-Path $models $m[0]) $m[2] $m[3] }
Write-Host 'models ok'
$uvCache = Join-Path $out 'cache\uv'
if (Test-Path -LiteralPath $uvCache) { Remove-Item -LiteralPath $uvCache -Recurse -Force }

# 5. self-test: every tier says one line into a file (no sound is played)
if (-not $NoTest) {
  $env:PYTHONUTF8 = '1'; $env:PYTHONDONTWRITEBYTECODE = '1'
  & $venvPy (Join-Path $modRoot 'src\llm\tools\voice_test.py') --selftest
  if ($LASTEXITCODE -ne 0) { throw "voice self-test failed ($LASTEXITCODE); see $(Join-Path $out 'tmp\worker.log')" }
}
Write-Host "Built $out"
