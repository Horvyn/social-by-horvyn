# reel.ps1: runs one reel program with the kit's own Python, on Windows (S4-F6, CC104, CC114).
#
# Claude runs every reel step through this one line, so the person approves one command shape,
# not one per program:
#     powershell -NoProfile -ExecutionPolicy Bypass -File "<programs folder>\reel.ps1" <program> <words...>
# for example:  ... reel.ps1 analyze_rushes acme-bakery 'mont-dor' --pace-notes '<kit>\work\acme-bakery\pace.json'
#
# What it does, in plain words: finds the kit (the HORVYN_REELS_KIT setting, or
# %LOCALAPPDATA%\Social by Horvyn\reels), checks the program is one of the reel programs below (no
# other file can be started this way), and runs it with the kit's Python, passing the words on
# exactly as given. Its exit code is the program's. Plain ASCII on purpose (PowerShell 5.1).

$ErrorActionPreference = 'Stop'
$Programs = @('doctor', 'analyze_rushes', 'render_roughcut', 'qa_check', 'park_rushes', 'transcribe',
              'sample_frame', 'get_font')

if ($args.Count -lt 1 -or $Programs -notcontains [string]$args[0]) {
    Write-Output ("Usage: reel.ps1 <program> <words...>   (program: " + ($Programs -join ', ') + ")")
    exit 2
}
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
if ($env:HORVYN_REELS_KIT) { $Kit = $env:HORVYN_REELS_KIT }
else { $Kit = Join-Path $env:LOCALAPPDATA 'Social by Horvyn\reels' }
$Python = Join-Path $Kit 'venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python)) {
    Write-Output "Stopped: the reel tools are not installed on this computer yet: run the reel tools' install."
    exit 1
}
$env:HORVYN_REELS_KIT = $Kit
$env:PYTHONUTF8 = '1'
$Rest = @()
if ($args.Count -gt 1) { $Rest = $args[1..($args.Count - 1)] }
& $Python (Join-Path $Here ([string]$args[0] + '.py')) @Rest
exit $LASTEXITCODE
