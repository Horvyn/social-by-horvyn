# install.ps1: the Windows starter of the reel tools' install (S4-F6, CC103, CC104).
#
# Claude runs it from the Claude app, the person only clicks "allow":
#     powershell -NoProfile -ExecutionPolicy Bypass -File "<programs folder>\install.ps1"
# (-ExecutionPolicy Bypass applies to this one run only: a clean Windows refuses script files by
# default, and nothing about the computer's own setting is changed.)
#
# What it does, in plain words, and nothing else:
#   1. finds the kit folder: the HORVYN_REELS_KIT setting, or %LOCALAPPDATA%\Social by Horvyn\reels
#      (the person's own folder: no administrator rights, nothing for other people on the computer);
#   2. when nothing is installed yet, checks the free space BEFORE downloading anything;
#   3. downloads uv (Astral's Python installer, one file) from its official release, pinned to one
#      version, and keeps it only if its SHA-256 fingerprint is the one written below;
#   4. lets uv put Python 3.14 in the kit (no shortcut in the person's folders, no registry entry,
#      the PATH untouched) and make the kit's own Python environment;
#   5. hands over to install_kit.py, which does the rest (the same program on a Mac).
# Running it again repairs what is missing and changes nothing else.
#
# Kept to plain ASCII on purpose: Windows PowerShell 5.1 reads a script file without a byte-order
# mark in the old character set, so an accent typed here would come out wrong. Folder names with
# accents (a person called Helene) are fine: they come from Windows itself while it runs.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'        # PowerShell 5.1's progress bar makes downloads crawl
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$UvVersion = '0.13.14'
$UvUrl = "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-x86_64-pc-windows-msvc.zip"
$UvSha256 = '6590eab7ee7abf178b34ac8213e3b9ecff61c79c04a4f84cc381481cd0269113'
$PythonVersion = '3.14'
$NeedGB = 4                                     # a first install, measured in T2 (see the plan)

function Stop-Install([string]$Text) {
    Write-Output "Stopped: $Text"
    exit 1
}

try {
    $Here = Split-Path -Parent $MyInvocation.MyCommand.Path
    if ($env:HORVYN_REELS_KIT) { $Kit = $env:HORVYN_REELS_KIT }
    else { $Kit = Join-Path $env:LOCALAPPDATA 'Social by Horvyn\reels' }
    New-Item -ItemType Directory -Force -Path $Kit | Out-Null

    # 2. Space, before any download, when nothing is installed yet (install_kit.py checks again,
    #    part by part, for a repair).
    if (-not (Test-Path -LiteralPath (Join-Path $Kit 'kit.json'))) {
        $Drive = New-Object System.IO.DriveInfo ([System.IO.Path]::GetPathRoot($Kit))
        $FreeGB = [math]::Round($Drive.AvailableFreeSpace / 1GB, 1)
        if ($Drive.AvailableFreeSpace -lt ($NeedGB * 1GB)) {
            Stop-Install "not enough free space: the reel tools need about $NeedGB GB and this disk has $FreeGB GB free. Free some space (empty the bin, delete old videos), then run the install again."
        }
    }

    # 3. uv, pinned and checked.
    $UvDir = Join-Path $Kit 'uv'
    $Uv = Join-Path $UvDir 'uv.exe'
    $Have = ''
    if (Test-Path -LiteralPath $Uv) { $Have = (& $Uv --version) -join ' ' }
    if ($Have -notlike "uv $UvVersion *") {
        Write-Output 'Downloading uv (the Python installer)...'
        $Downloads = Join-Path $Kit 'downloads'
        New-Item -ItemType Directory -Force -Path $Downloads | Out-Null
        $Zip = Join-Path $Downloads 'uv.zip'
        try { Invoke-WebRequest -UseBasicParsing -Uri $UvUrl -OutFile $Zip }
        catch { Stop-Install "could not download uv ($($_.Exception.Message)). Check the internet connection and run the install again." }
        $Found = (Get-FileHash -Algorithm SHA256 -LiteralPath $Zip).Hash.ToLower()
        if ($Found -ne $UvSha256) {
            Remove-Item -Force -LiteralPath $Zip
            Stop-Install 'the uv download is not the expected file (its fingerprint does not match), so nothing from it was installed. Run the install again later; if it happens again, send the help request from the app with this message.'
        }
        Expand-Archive -Force -LiteralPath $Zip -DestinationPath $UvDir
        Remove-Item -Force -LiteralPath $Zip
    }

    # 4. Python in the kit, and the kit's own Python environment. Everything uv writes stays in the
    #    kit: its downloads cache, the Python itself; no shortcut, no registry entry, no config read.
    $env:UV_CACHE_DIR = Join-Path $Kit 'uv-cache'
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Kit 'python'
    $env:UV_NO_CONFIG = '1'
    $env:PYTHONDONTWRITEBYTECODE = '1'          # a repair run leaves no new cache files behind
    $Venv = Join-Path $Kit 'venv'
    $Python = Join-Path $Venv 'Scripts\python.exe'
    $Works = $false
    if (Test-Path -LiteralPath $Python) {
        try {
            & $Python -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 14) else 1)"
            $Works = ($LASTEXITCODE -eq 0)
        } catch { $Works = $false }              # a damaged Python that does not even start
    }
    if (-not $Works) {                           # first run, or a damaged Python: (re)make it
        Write-Output 'Python...'
        & $Uv python install $PythonVersion --no-bin --no-registry --quiet
        if ($LASTEXITCODE -ne 0) { Stop-Install 'Python could not be installed (see the line above). Check the internet connection and run the install again.' }
        & $Uv venv $Venv --clear --python $PythonVersion --managed-python --no-python-downloads --quiet
        if ($LASTEXITCODE -ne 0) { Stop-Install 'the kit''s Python could not be prepared (see the line above). Run the install again.' }
    }

    # 5. The rest, in Python (the same program on a Mac).
    $env:HORVYN_REELS_KIT = $Kit
    $env:PYTHONUTF8 = '1'
    & $Python (Join-Path $Here 'install_kit.py') --uv $Uv --kit $Kit
    exit $LASTEXITCODE
}
catch {
    Stop-Install "the install stopped unexpectedly ($($_.Exception.Message)). Run it again; if it happens again, send the help request from the app with this message."
}
