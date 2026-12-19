param(
  [ValidateSet("cu134", "cu128")]
  [string]$Cuda = ""
)

& {
  param([string]$RequestedCuda)

  $ErrorActionPreference = "Stop"
  $ProgressPreference = "SilentlyContinue"
  [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
  Add-Type -AssemblyName System.IO.Compression.FileSystem

  $Arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
  if ($Arch -ne "AMD64") {
    throw "tela requires Windows x86_64 (detected $Arch)."
  }

  if ($RequestedCuda) {
    $CudaVariant = $RequestedCuda
  } else {
    $DriverMajor = 0
    $SmiExe = Join-Path ($env:SystemRoot + "\System32") "nvidia-smi.exe"
    if (Test-Path -LiteralPath $SmiExe) {
      $PrevEap = $ErrorActionPreference
      try {
        $ErrorActionPreference = "Continue"
        $SmiOut = (& $SmiExe 2>$null | Out-String)
        if ($SmiOut -match 'CUDA Version:\s*(\d+)\.(\d+)') { $DriverMajor = [int]$Matches[1] }
      } catch {
        $DriverMajor = 0
      } finally {
        $ErrorActionPreference = $PrevEap
      }
    }
    if ($DriverMajor -ge 13) {
      $CudaVariant = "cu134"
    } else {
      $CudaVariant = "cu128"
    }
  }

  $Tag = "v0.5.21"
  $Asset = "tela-windows-x86_64-$CudaVariant.zip"
  if ($CudaVariant -eq "cu134") {
    $ExpectedSha = "44669d715816fa1e16beb6280f7038b1ba4117d0d5d1da2921e0be25feae996b"
    $ExpectedSize = 479485050
  } else {
    $ExpectedSha = "5070637e50f69696ae19f60f13c9c3c858047b8c7a573b9738405f701bc98f30"
    $ExpectedSize = 604272017
  }
  $Url = "https://github.com/sfumato-ai/tela/releases/download/$Tag/$Asset"
  $LocalAppData = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { throw "LOCALAPPDATA is missing." }
  $InstallDir = Join-Path $LocalAppData "tela\v0.5.21-$CudaVariant"
  $BinDir = Join-Path $InstallDir "bin"
  $TelaExe = Join-Path $BinDir "tela.exe"
  $Tmp = Join-Path ([IO.Path]::GetTempPath()) ("tela-install-" + [Guid]::NewGuid().ToString("N"))
  $Archive = Join-Path $Tmp $Asset

  try {
    New-Item -ItemType Directory -Force -Path $Tmp | Out-Null
    Write-Host "Downloading pinned tela $Tag ($CudaVariant, $ExpectedSize bytes)..."
    Invoke-WebRequest -Uri $Url -OutFile $Archive -UseBasicParsing

    $ActualSize = (Get-Item -LiteralPath $Archive).Length
    if ($ActualSize -ne $ExpectedSize) {
      throw "tela archive size mismatch: got $ActualSize, expected $ExpectedSize"
    }
    $ActualSha = (Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($ActualSha -ne $ExpectedSha) {
      throw "tela archive SHA-256 mismatch: got $ActualSha, expected $ExpectedSha"
    }

    $Extract = Join-Path $Tmp "extract"
    $Zip = [System.IO.Compression.ZipFile]::OpenRead($Archive)
    try {
      foreach ($Entry in $Zip.Entries) {
        $Name = $Entry.FullName.Replace("\", "/")
        if ($Name.StartsWith("/") -or $Name.Contains(":") -or $Name.Contains([char]0)) {
          throw "Unsafe zip entry: $($Entry.FullName)"
        }
        $Parts = $Name.Split("/")
        if ($Parts -contains ".." -or $Parts -contains ".") {
          throw "Unsafe zip entry: $($Entry.FullName)"
        }
      }
    } finally {
      $Zip.Dispose()
    }
    Expand-Archive -LiteralPath $Archive -DestinationPath $Extract -Force
    if (-not (Test-Path -LiteralPath (Join-Path $Extract "bin\tela.exe"))) {
      throw "Archive does not contain bin/tela.exe"
    }

    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $InstallDir) | Out-Null
    if (Test-Path -LiteralPath $InstallDir) {
      Remove-Item -LiteralPath $InstallDir -Recurse -Force
    }
    Move-Item -LiteralPath $Extract -Destination $InstallDir
  } finally {
    Remove-Item -LiteralPath $Tmp -Recurse -Force -ErrorAction SilentlyContinue
  }

  if (-not (Test-Path -LiteralPath $TelaExe)) {
    throw "Missing $TelaExe after extraction."
  }

  $ErrorActionPreference = "Continue"
  & $TelaExe --help *> $null
  if ($LASTEXITCODE -ne 0) {
    throw "$TelaExe failed --help check."
  }

  $NormBin = $BinDir.TrimEnd([char[]]'\/')
  $UserEntries = @([Environment]::GetEnvironmentVariable("Path", "User") -split ";" | Where-Object { $_ })
  $HasUserPath = [bool]($UserEntries | Where-Object { $_.TrimEnd([char[]]'\/') -ieq $NormBin })
  if (-not $HasUserPath) {
    [Environment]::SetEnvironmentVariable("Path", (($UserEntries + $BinDir) -join ";"), "User")
  }
  if (-not (($env:Path -split ";") | Where-Object { $_ -and $_.TrimEnd([char[]]'\/') -ieq $NormBin })) {
    $env:Path = "$BinDir;$env:Path"
  }

  Write-Host "Installed tela to $TelaExe"
  & $TelaExe doctor
  if (-not $HasUserPath) {
    Write-Host "`nAdded $BinDir to User PATH (restart open terminals to pick it up)."
  }
} -RequestedCuda $Cuda
