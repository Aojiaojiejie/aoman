# AOMAN build script: tests -> dependency fetch/verify -> PyInstaller -> payload manifest -> installer -> package
param(
    [switch]$SkipTests,
    [switch]$SkipUninstaller,
    [switch]$SkipInstaller,
    [switch]$Zip,
    [string]$Python = 'python',
    [string]$DepsDir = '',
    [string]$SevenZip = ''
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $DepsDir) { $DepsDir = Join-Path $root 'build\deps' }
$DepsDir = [IO.Path]::GetFullPath($DepsDir)
$pyCmd = Get-Command $Python -ErrorAction SilentlyContinue
if (-not $pyCmd) { throw "Python not found: $Python (pass -Python <path-to-python.exe>)" }
$py = $pyCmd.Source
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments, [string]$LogPath)
    if ($LogPath -and (Test-Path -LiteralPath $LogPath)) {
        Remove-Item -LiteralPath $LogPath -Force -ErrorAction SilentlyContinue
    }
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $Exe @Arguments 2>&1 | ForEach-Object { "$_" }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    $text = ($out -join [Environment]::NewLine)
    if ($LogPath) { Set-Content -LiteralPath $LogPath -Value $text -Encoding UTF8 }
    if ($text) { Write-Host $text }
    if ($code -ne 0) { throw "Command failed (exit $code): $Exe $($Arguments -join ' ')" }
}

function Assert-Sha256 {
    param([string]$Path, [string]$Expected)
    if (-not (Test-Path -LiteralPath $Path)) { throw "Missing file for hash check: $Path" }
    $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $Expected.ToLowerInvariant()) {
        throw "SHA-256 mismatch for $Path : got $actual, expected $Expected"
    }
}

function Find-SevenZip {
    param([string]$Hint = '')
    foreach ($cand in @($Hint, $env:AOMAN_7Z)) {
        if ($cand -and (Test-Path -LiteralPath $cand)) { return $cand }
    }
    foreach ($name in @('7z', '7zz', '7za')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    foreach ($cand in @(
        (Join-Path $env:ProgramFiles '7-Zip\7z.exe'),
        (Join-Path ${env:ProgramFiles(x86)} '7-Zip\7z.exe')
    )) {
        if ($cand -and (Test-Path -LiteralPath $cand)) { return $cand }
    }
    return $null
}

$work = Join-Path $root 'build\v1.5'
if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
New-Item -ItemType Directory -Force -Path $work, (Join-Path $work 'dist'), (Join-Path $work 'logs') | Out-Null
$dist = Join-Path $work 'dist'

if (-not $SkipTests) {
    Write-Host '== 1/7 Run regression and security tests =='
    Invoke-Native -Exe $py -Arguments @((Join-Path $root 'tests\test_core.py')) -LogPath (Join-Path $work 'logs\tests.log')
    Invoke-Native -Exe $py -Arguments @((Join-Path $root 'tests\test_prompt_ai.py')) -LogPath (Join-Path $work 'logs\tests-prompt-ai.log')
}

Write-Host '== 2/7 Read version info, fetch and verify dependencies =='
$jsonCode = "import sys,json,pathlib; sys.path.insert(0, sys.argv[1]); import version; keys=['VERSION','APP_EXE_NAME','UNINSTALLER_NAME','TELA_VERSION','DISPLAY_NAME','INSTALLER_NAME','PACKAGE_NAME','TELA_EXE_SHA256']; pathlib.Path(sys.argv[2]).write_text(json.dumps({k:getattr(version,k) for k in keys}, ensure_ascii=False), encoding='utf-8')"
Invoke-Native -Exe $py -Arguments @('-c', $jsonCode, (Join-Path $root 'app\backend'), (Join-Path $work 'version-info.json')) -LogPath (Join-Path $work 'logs\version.log')
$info = Get-Content -LiteralPath (Join-Path $work 'version-info.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($info.VERSION -ne '1.5') { throw "Unexpected version: $($info.VERSION)" }
if ($info.TELA_EXE_SHA256 -notmatch '^[0-9a-f]{64}$') { throw 'Missing TELA_EXE_SHA256 baseline' }
$appExe = $info.APP_EXE_NAME
$unName = $info.UNINSTALLER_NAME
$telaVer = $info.TELA_VERSION
$setupName = $info.INSTALLER_NAME
$pkgName = $info.PACKAGE_NAME

Invoke-Native -Exe $py -Arguments @((Join-Path $root 'scripts\fetch_deps.py'), '--deps-dir', $DepsDir) -LogPath (Join-Path $work 'logs\fetch-deps.log')

$ffmpeg = Join-Path $DepsDir 'ffmpeg\ffmpeg.exe'
$ffprobe = Join-Path $DepsDir 'ffmpeg\ffprobe.exe'
$telaSrc = Join-Path $DepsDir ("tela\" + $telaVer)
$telaExe = Join-Path $telaSrc 'bin\tela.exe'
Assert-Sha256 -Path $ffmpeg -Expected 'ed8f66cb877087a96f5bbb40a2944f0e764f2ad8870d5cb647360d912e62bc07'
Assert-Sha256 -Path $ffprobe -Expected 'df0199f606faa88e9ad192732a7c3987acfb647663534c297772e17730611a08'
Assert-Sha256 -Path $telaExe -Expected $info.TELA_EXE_SHA256
Write-Host 'Dependency hash checks passed.'

Write-Host '== 3/7 Build desktop client =='
Invoke-Native -Exe $py -Arguments @('-m', 'PyInstaller', '--noconfirm', '--clean', '--distpath', $dist, '--workpath', (Join-Path $work 'work-desktop'), (Join-Path $root 'scripts\specs\desktop.spec')) -LogPath (Join-Path $work 'logs\desktop.log')
$appBuilt = Join-Path $dist 'AomanApp.exe'
$appTarget = Join-Path $dist $appExe
if (-not (Test-Path -LiteralPath $appBuilt)) { throw "Desktop build output missing: $appBuilt" }
if (Test-Path -LiteralPath $appTarget) { Remove-Item -LiteralPath $appTarget -Force }
Move-Item -LiteralPath $appBuilt -Destination $appTarget

if (-not $SkipUninstaller) {
    Write-Host '== 4/7 Build uninstaller =='
    Invoke-Native -Exe $py -Arguments @('-m', 'PyInstaller', '--noconfirm', '--clean', '--distpath', $dist, '--workpath', (Join-Path $work 'work-uninstaller'), (Join-Path $root 'scripts\specs\uninstaller.spec')) -LogPath (Join-Path $work 'logs\uninstaller.log')
    $unBuilt = Join-Path $dist 'AomanUninstaller.exe'
    $unTarget = Join-Path $dist $unName
    if (-not (Test-Path -LiteralPath $unBuilt)) { throw "Uninstaller build output missing: $unBuilt" }
    if (Test-Path -LiteralPath $unTarget) { Remove-Item -LiteralPath $unTarget -Force }
    Move-Item -LiteralPath $unBuilt -Destination $unTarget
}
$unExe = Join-Path $dist $unName
if (-not (Test-Path -LiteralPath $unExe)) { throw "Missing uninstaller: $unExe" }

Write-Host '== 5/7 Assemble payload and generate integrity manifest =='
$pkg = Join-Path $root ("dist\" + $pkgName)
$payload = Join-Path $pkg 'payload'
if (Test-Path -LiteralPath $pkg) { Remove-Item -LiteralPath $pkg -Recurse -Force }
New-Item -ItemType Directory -Force -Path $payload, (Join-Path $payload 'tela') | Out-Null

Copy-Item -LiteralPath $appTarget -Destination (Join-Path $payload $appExe)
Copy-Item -LiteralPath $unExe -Destination (Join-Path $payload $unName)
Copy-Item -LiteralPath $ffmpeg -Destination (Join-Path $payload 'ffmpeg.exe')
Copy-Item -LiteralPath $ffprobe -Destination (Join-Path $payload 'ffprobe.exe')
Copy-Item -LiteralPath (Join-Path $root 'app\assets\icon.ico') -Destination (Join-Path $payload 'icon.ico')

$dstTela = Join-Path $payload ("tela\" + $telaVer)
New-Item -ItemType Directory -Force -Path $dstTela | Out-Null
$winDir = [Environment]::GetFolderPath('Windows')
$robocopy = Join-Path $winDir 'System32\robocopy.exe'
if (-not (Test-Path -LiteralPath $robocopy)) { throw "Missing system robocopy: $robocopy" }
& $robocopy $telaSrc $dstTela /E /NJH /NJS /NP /NFL /NDL /R:2 /W:1 | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed (exit $LASTEXITCODE)" }

$manifestPath = Join-Path $root 'scripts\payload_manifest.json'
Invoke-Native -Exe $py -Arguments @((Join-Path $root 'tools\make_payload_manifest.py'), $payload, $manifestPath) -LogPath (Join-Path $work 'logs\manifest.log')

if (-not $SkipInstaller) {
    Write-Host '== 6/7 Build installer with embedded manifest =='
    Invoke-Native -Exe $py -Arguments @('-m', 'PyInstaller', '--noconfirm', '--clean', '--distpath', $dist, '--workpath', (Join-Path $work 'work-installer'), (Join-Path $root 'scripts\specs\installer.spec')) -LogPath (Join-Path $work 'logs\installer.log')
    $setupBuilt = Join-Path $dist 'AomanSetup.exe'
    $setupTarget = Join-Path $dist $setupName
    if (-not (Test-Path -LiteralPath $setupBuilt)) { throw "Installer build output missing: $setupBuilt" }
    if (Test-Path -LiteralPath $setupTarget) { Remove-Item -LiteralPath $setupTarget -Force }
    Move-Item -LiteralPath $setupBuilt -Destination $setupTarget
    Copy-Item -LiteralPath $setupTarget -Destination (Join-Path $pkg $setupName)
}

Write-Host '== 7/7 Copy documentation and licenses =='
foreach ($doc in @('README.md', 'THIRD_PARTY_NOTICES.txt')) {
    $p = Join-Path $root $doc
    if (Test-Path -LiteralPath $p) { Copy-Item -LiteralPath $p -Destination (Join-Path $pkg $doc) }
}
$notes = Join-Path $root 'docs\v1.5-hardening-notes.md'
if (Test-Path -LiteralPath $notes) { Copy-Item -LiteralPath $notes -Destination (Join-Path $pkg 'v1.5-hardening-notes.md') }
$licDir = Join-Path $root 'licenses'
if (Test-Path -LiteralPath $licDir) {
    $pkgLic = Join-Path $pkg 'licenses'
    New-Item -ItemType Directory -Force -Path $pkgLic | Out-Null
    Copy-Item -Path (Join-Path $licDir '*') -Destination $pkgLic
}
Copy-Item -LiteralPath $manifestPath -Destination (Join-Path $pkg 'payload_manifest.json')

if ($Zip) {
    Write-Host '== Packaging release zip =='
    $seven = Find-SevenZip -Hint $SevenZip
    if (-not $seven) { throw '7-Zip (7z.exe) is required for -Zip; install 7-Zip or pass -SevenZip <path-to-7z.exe>' }
    $outDir = Join-Path $root 'dist'
    New-Item -ItemType Directory -Force -Path $outDir | Out-Null
    $zipName = "AomanV$($info.VERSION)-win64.zip"
    $zipPath = Join-Path $outDir $zipName
    if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
    Push-Location $outDir
    try {
        & $seven a -tzip -mx=5 $zipPath $pkgName | Out-Null
        if ($LASTEXITCODE -ge 2) { throw "7z failed to create $zipName (exit $LASTEXITCODE)" }
    } finally {
        Pop-Location
    }
    $zipHash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $sums = Join-Path $outDir 'SHA256SUMS.txt'
    Set-Content -LiteralPath $sums -Value ("{0}  {1}" -f $zipHash, $zipName) -Encoding ASCII
    Write-Host ("Release zip: {0} ({1:N0} bytes, sha256 {2})" -f $zipPath, (Get-Item -LiteralPath $zipPath).Length, $zipHash)
}

Write-Host ''
Write-Host "Build complete: $pkg"
Get-ChildItem -LiteralPath $pkg -File | Select-Object Name, Length | Format-Table -AutoSize
Get-ChildItem -LiteralPath $payload -File | Select-Object Name, Length | Format-Table -AutoSize
