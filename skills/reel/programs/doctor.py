#!/usr/bin/env python3
"""doctor.py: checks that the tools a reel needs are in the kit on this computer. It only looks:
it installs nothing, downloads nothing and writes no file.

Run it with the kit's own Python (PowerShell or zsh alike):
    <kit python> doctor.py

What it checks, one STATUS line each (every path comes from the kit's settings file, kit.json,
never from the PATH: another ffmpeg already on the computer is never mistaken for the kit's):
  kit             the kit's settings file is there and complete
  macos           on a Mac only: is macOS new enough for the speech tool?
  ffmpeg          cuts and renders video: the kit's copy starts and says its version
  ffmpeg-filters  every built-in ffmpeg tool the programs use (subtitles and HDR colours included)
  ffprobe         reads each video's facts (comes with ffmpeg)
  speech-tool     faster-whisper (speech to text) and fontTools, installed with this Python
  speech-model    the speech model's file is in the kit (about 1.5 GB, downloaded by the install)
  reels-folder    the folder where videos go in and reels come out exists and can be written
  python          the version running this check (information only, never a failure)

The last line says READY or NOT READY. Every line that is not OK ends with "->" and the fix. A
fix is never a command for the person to type: it is either "run the reel tools' install again"
(Claude runs it; running it again repairs what is missing) or something the person can do alone
(update macOS). The exit code: 0 = READY, 1 = NOT READY, 2 = the check itself crashed.

Written in our own words for S4-F6 (CC105): the earlier check reused two helpers of an outside
project whose licence does not let us hand them out.
"""
import importlib.metadata
import importlib.util
import os
import platform
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reel_common as rc  # noqa: E402
import transcribe  # noqa: E402  (light: the speech tool itself is only imported to transcribe)

# The fix for anything the install puts in place.
REINSTALL = rc.REINSTALL

# Every built-in ffmpeg tool ("filter") the programs use (CEO-9). `subtitles` and `ass` come from
# libass and draw the text; `zscale` (from zimg) and `tonemap` convert iPhone HDR colours; `atempo`
# speeds the voice up (speed 1.1, stage 6) without changing its pitch.
FILTERS = ('subtitles', 'ass', 'zscale', 'bbox', 'freezedetect', 'loudnorm', 'blurdetect',
           'signalstats', 'select', 'silencedetect', 'blackdetect', 'ebur128', 'atempo', 'tonemap')

# The Python packages the programs import, by their installed name.
PACKAGES = (('faster-whisper', 'faster_whisper'), ('fonttools', 'fontTools'))

# The speech tool's oldest macOS (onnxruntime, read on PyPI 2026-11-12): 13 on an Intel Mac,
# 14 on an Apple-chip Mac.
MAC_MINIMUM = {'intel': 13, 'apple': 14}


def say(line):
    """Print one STATUS line at once (a slow check never hides the lines before it)."""
    print(line, flush=True)


def machine(system=platform.system, arch=platform.machine):
    """('windows' | 'macos' | 'linux', 'intel' | 'apple' | 'other') for this computer."""
    name = {'Windows': 'windows', 'Darwin': 'macos'}.get(system(), 'linux')
    chip = arch().lower()
    kind = 'apple' if chip in ('arm64', 'aarch64') else 'intel' if chip in ('x86_64', 'amd64', 'x64') else 'other'
    return name, kind


def expected_python(osn, chip):
    """The Python version the speech tool was checked on for this kind of computer: 3.13 on an
    Intel Mac (onnxruntime stops there), 3.14 elsewhere."""
    return '3.13' if (osn, chip) == ('macos', 'intel') else '3.14'


def check_kit():
    """The kit line. Returns the settings (a dict) when they are complete, else None."""
    try:
        data = rc.settings()
    except rc.ReelError as problem:
        say(f'STATUS kit MISSING ({problem}) -> {REINSTALL}')
        return None
    say(f'STATUS kit OK ({rc.kit()})')
    return data


def check_macos(osn, chip, mac_ver=platform.mac_ver):
    """The macOS line, on a Mac only (True elsewhere). False only when the Mac is too old; a
    version that cannot be read is a note, not a failure."""
    if osn != 'macos':
        return True
    need = MAC_MINIMUM['intel' if chip == 'intel' else 'apple']
    release = mac_ver()[0]
    try:
        major = int(release.split('.')[0])
    except ValueError:
        say(f'STATUS macos UNKNOWN (could not read the version; the speech tool needs macOS {need} or newer)')
        return True
    if major < need:
        say(f'STATUS macos TOO OLD ({release}; the speech tool needs macOS {need} or newer on this Mac) '
            '-> update macOS (Apple menu > System Settings > General > Software Update); a Mac that '
            'cannot update cannot make reels with these tools')
        return False
    say(f'STATUS macos OK ({release})')
    return True


def version_of(path, run=subprocess.run):
    """The first line a program prints for "-version", or None when it does not start or fails."""
    try:
        answer = run([str(path), '-hide_banner', '-version'], timeout=30, capture_output=True,
                     encoding='utf-8', errors='replace')
    except (OSError, subprocess.SubprocessError):
        return None
    if answer.returncode != 0:
        return None
    first = (answer.stdout or '').strip().splitlines()
    # a real ffmpeg or ffprobe starts with "ffmpeg version ..." / "ffprobe version ..."
    return first[0].strip() if first and ' version ' in f' {first[0]} ' else None


def check_program(name, path, run=subprocess.run):
    """The ffmpeg or ffprobe line: the kit's file is there and says its version. Returns True when
    it does."""
    if not os.path.isfile(path):
        say(f'STATUS {name} MISSING (not in the kit: {path}) -> {REINSTALL}')
        return False
    found = version_of(path, run)
    if not found:
        say(f'STATUS {name} BROKEN (it does not start or does not say its version) -> {REINSTALL}')
        return False
    say(f'STATUS {name} OK ({found})')
    return True


def filter_names(listing):
    """The set of filter names in the text of `ffmpeg -hide_banner -filters`.

    Each filter line reads: flags, name, inputs->outputs, description (for example
    " .. subtitles  V->V  Render text subtitles..."). Only the name column is kept, so "bass"
    never counts as "ass", nor "aselect" as "select" (OV-H1). Header lines have no "->" there."""
    names = set()
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) >= 3 and '->' in parts[2]:
            names.add(parts[1])
    return names


def check_filters(path, run=subprocess.run):
    """The ffmpeg-filters line: does the kit's ffmpeg have every filter in FILTERS?"""
    try:
        answer = run([str(path), '-hide_banner', '-filters'], timeout=30, capture_output=True,
                     encoding='utf-8', errors='replace')
        names = filter_names(answer.stdout or '') if answer.returncode == 0 else set()
    except (OSError, subprocess.SubprocessError):
        names = set()
    if not names:
        say(f'STATUS ffmpeg-filters BROKEN (ffmpeg could not list its filters) -> {REINSTALL}')
        return False
    missing = [name for name in FILTERS if name not in names]
    if missing:
        say(f'STATUS ffmpeg-filters MISSING (this ffmpeg has no {", ".join(missing)}) -> {REINSTALL}')
        return False
    say(f'STATUS ffmpeg-filters OK (all {len(FILTERS)} the programs use, subtitles included)')
    return True


def check_speech_tool(find_spec=importlib.util.find_spec, version=importlib.metadata.version):
    """The speech-tool line: faster-whisper and fontTools can be imported by THIS Python (the
    kit's). Looked up, not imported: loading the speech tool takes seconds."""
    found, missing = [], []
    for package, module in PACKAGES:
        try:
            present = find_spec(module) is not None
        except (ImportError, ValueError):
            present = False
        if not present:
            missing.append(package)
            continue
        try:
            found.append(f'{package} {version(package)}')
        except importlib.metadata.PackageNotFoundError:
            found.append(package)
    if missing:
        say(f'STATUS speech-tool MISSING ({", ".join(missing)} not installed with this Python: '
            f'{sys.executable}) -> {REINSTALL}')
        return False
    say(f'STATUS speech-tool OK ({", ".join(found)})')
    return True


def check_model(present=transcribe.model_present):
    """The speech-model line: the model's file is in the kit."""
    if not present():
        say(f'STATUS speech-model MISSING (not in {rc.models()}) -> {REINSTALL}')
        return False
    say(f'STATUS speech-model OK ({transcribe.MODEL_SIZE}, in the kit)')
    return True


def check_reels(path):
    """The reels-folder line: the folder exists and this person may write in it (only looked at)."""
    if not os.path.isdir(path):
        say(f'STATUS reels-folder MISSING ({path}) -> {REINSTALL}')
        return False
    if not os.access(path, os.W_OK):
        say(f'STATUS reels-folder READ-ONLY ({path}) -> {REINSTALL}')
        return False
    say(f'STATUS reels-folder OK ({path})')
    return True


def python_line(osn, chip):
    """The Python running this check. Information only: it never makes the check fail."""
    running = '.'.join(str(n) for n in sys.version_info[:3])
    expected = expected_python(osn, chip)
    note = '' if running.startswith(expected + '.') else f'; note: the speech tool was checked on {expected}'
    say(f'STATUS python OK ({running}{note})')


def run_checks(run=subprocess.run, system=platform.system, arch=platform.machine, mac_ver=platform.mac_ver,
               find_spec=importlib.util.find_spec, model=transcribe.model_present):
    """Every check, then READY or NOT READY. Returns the exit code (0 or 1)."""
    osn, chip = machine(system, arch)
    ready = []
    data = check_kit()
    ready.append(data is not None)
    ready.append(check_macos(osn, chip, mac_ver))
    if data is not None:
        ffmpeg_ok = check_program('ffmpeg', data['ffmpeg'], run)
        ready.append(ffmpeg_ok)
        if ffmpeg_ok:                         # filters are asked only from an ffmpeg that works
            ready.append(check_filters(data['ffmpeg'], run))
        ready.append(check_program('ffprobe', data['ffprobe'], run))
    ready.append(check_speech_tool(find_spec))
    if data is not None:
        ready.append(check_model(model))
        ready.append(check_reels(data['reels']))
    python_line(osn, chip)
    say('READY' if all(ready) else 'NOT READY')
    return 0 if all(ready) else 1


def main():
    """Run every check and return the exit code (0, 1, or 2 when the check itself crashed)."""
    rc.utf8_output()
    try:
        return run_checks()
    except Exception as problem:              # the check must always end with a line Claude can read
        say(f'STATUS doctor BROKEN ({type(problem).__name__}: {problem}) -> {REINSTALL}')
        return 2


# When this file is run as a program (not imported by the tests), run the checks and hand the exit
# code back to whoever started it.
if __name__ == '__main__':
    sys.exit(main())
