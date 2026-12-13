"""install_kit.py: puts everything a reel needs into the kit, on this computer, for this person only.

Nobody runs this by hand. The small starter for this kind of computer (install.ps1 on Windows,
install.sh on a Mac) fetches `uv` (Astral's Python installer), lets uv put Python in the kit, and
then runs this program with that Python:

    <kit>/venv/<python> install_kit.py --uv <kit>/uv/<uv program>

What it does, in plain words, each step skipped when it is already done (so running it again
repairs what is missing and changes nothing else; S4-F6 CC104):
  1. SPACE: checks there is enough free space for what is still missing, BEFORE downloading
     anything (F6-C4), and says how much is needed.
  2. PACKAGES: the speech tool and the font tool into the kit's Python, through uv, from
     requirements.lock: every package, the ones they pull in included, at one exact version and
     with its fingerprint (a package whose file differs is refused; S4-F6 review, security).
  3. FFMPEG: the video tool, a ready-made build pinned to one version and one checksum (a
     fingerprint of the file): Windows from gyan.dev's own releases, a Mac from
     ffmpeg.martin-riedl.de (CC103). A file whose fingerprint differs is refused and deleted:
     nothing from it is installed. A download cut halfway resumes next time.
  4. MODEL: the speech model (about 1.5 GB), downloaded here so a reel never waits for it (CC115).
  5. REELS FOLDER: Documents/Social by Horvyn/Reels, or, when Documents is copied to the cloud
     (OneDrive, iCloud), a folder outside it, said in one sentence (CC116).
  6. SETTINGS: kit.json, written last (a kit with no settings file is "not installed").
  7. CHECK: the tool check (doctor.py) runs and its READY or NOT READY ends the install.

Every download comes from its official source straight onto this computer: Horvyn hands out no
program (F6-C6). Nothing is written outside the kit except the reels folder; no administrator
rights; the PATH and the person's other folders are not touched (CC103).

Exit code: 0 = installed and READY; 1 = stopped, with a plain sentence saying why and what to do.
"""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import reel_common as rc  # noqa: E402

GB = 1024 ** 3

# The ready-made ffmpeg builds, each pinned to a version and to the SHA-256 fingerprint of the file
# (read 2026-12-12: Windows from the digest GitHub publishes for gyan.dev's release; the Mac files
# hashed on download, the Intel ones identical to the fingerprints pinned for the first Mac
# install on 2026-11-26). The Apple-chip build is not run on a real Mac before S4-F9 (CC102).
FFMPEG = {
    'windows': {
        'version': '9.1 essentials (gyan.dev)',
        'files': [('ffmpeg-9.1-essentials_build.zip',
                   'https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip',
                   'b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd')],
        'programs': ('ffmpeg.exe', 'ffprobe.exe'),
    },
    'macos-intel': {
        'version': '9.1 (ffmpeg.martin-riedl.de, Intel)',
        'files': [('ffmpeg.zip', 'https://ffmpeg.martin-riedl.de/download/macos/amd64/1795212433_9.1/ffmpeg.zip',
                   '35b3d82cccc2c1d644d49d15f5e57eb913a08ef68f798042c90eecec62c51f1e'),
                  ('ffprobe.zip', 'https://ffmpeg.martin-riedl.de/download/macos/amd64/1795212433_9.1/ffprobe.zip',
                   '41ca7b7cba7992e33f1da3f1bf54db8ec103a4d387b1bfac3162062e8b1074ad')],
        'programs': ('ffmpeg', 'ffprobe'),
    },
    'macos-apple': {
        'version': '9.1 (ffmpeg.martin-riedl.de, Apple chip)',
        'files': [('ffmpeg.zip', 'https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1/ffmpeg.zip',
                   '1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1'),
                  ('ffprobe.zip', 'https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1/ffprobe.zip',
                   '6ef2df5f575042923a28537ab37adf936f28bf3e7b85de23a1447ed447ec1dbd')],
        'programs': ('ffmpeg', 'ffprobe'),
    },
}

# Free space each missing part needs while installing (downloads and unpacked files together),
# rounded up from what T2 measured on Windows (see the plan).
NEED = {'packages': 0.8 * GB, 'ffmpeg': 0.5 * GB, 'model': 1.8 * GB}
DOWNLOAD_CHUNK = 1024 * 1024
TIMEOUT_S = 60


class Stop(Exception):
    """A plain-words reason to stop the install."""


def say(text):
    """One line of progress, printed at once (Claude shows it while the install runs)."""
    print(text, flush=True)


def computer(system=platform.system, arch=platform.machine):
    """Which ffmpeg build this computer needs: 'windows', 'macos-intel' or 'macos-apple'."""
    if system() == 'Windows':
        return 'windows'
    if system() == 'Darwin':
        return 'macos-apple' if arch().lower() in ('arm64', 'aarch64') else 'macos-intel'
    raise Stop('the reel tools are made for Windows and Mac only.')


def sha256(path):
    """The SHA-256 fingerprint of a file."""
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(DOWNLOAD_CHUNK), b''):
            digest.update(block)
    return digest.hexdigest()


def download(url, target, expected, opener=urllib.request.urlopen):
    """Download `url` to `target`, resuming a cut download (target + '.part'), and keep it only when
    its fingerprint is `expected`. A wrong fingerprint deletes the file and stops: nothing from it
    is ever unpacked."""
    target = Path(target)
    if target.is_file() and sha256(target) == expected:
        return target
    target.unlink(missing_ok=True)
    part = target.with_name(target.name + '.part')
    have = part.stat().st_size if part.is_file() else 0
    request = urllib.request.Request(url, headers={'User-Agent': 'social-by-horvyn-reels-install'})
    if have:
        request.add_header('Range', f'bytes={have}-')
    try:
        with opener(request, timeout=TIMEOUT_S) as answer:
            resumed = have and getattr(answer, 'status', 200) == 206
            with open(part, 'ab' if resumed else 'wb') as out:
                for block in iter(lambda: answer.read(DOWNLOAD_CHUNK), b''):
                    out.write(block)
    except OSError as problem:
        raise Stop(f'could not download {target.name} ({problem}). Check the internet connection and run '
                   'the install again: it carries on where it stopped.') from None
    found = sha256(part)
    if found != expected:
        part.unlink(missing_ok=True)
        raise Stop(f'{target.name} is not the expected file (its fingerprint does not match), so nothing '
                   'from it was installed. Run the install again later; if it happens again, send the help '
                   'request from the app with this message.')
    os.replace(part, target)
    return target


def missing_parts(kit, programs, model_present, packages_present):
    """The parts not installed yet, by name ('packages', 'ffmpeg', 'model')."""
    missing = []
    if not packages_present():
        missing.append('packages')
    if not all((kit / 'ffmpeg' / name).is_file() for name in programs):
        missing.append('ffmpeg')
    if not model_present():
        missing.append('model')
    return missing


def check_space(kit, missing, free=None):
    """Stop before any download when the disk holding the kit has less free space than the missing
    parts need. Returns the number of bytes needed."""
    need = int(sum(NEED[part] for part in missing))
    if not need:
        return 0
    probe = kit
    while not probe.exists():
        probe = probe.parent
    available = free if free is not None else shutil.disk_usage(probe).free
    if available < need:
        raise Stop(f'not enough free space: the reel tools need about {need / GB:.1f} GB more and this disk has '
                   f'{available / GB:.1f} GB free. Free some space (empty the bin, delete old videos), then run '
                   'the install again.')
    return need


def install_packages(uv, python, requirements, run=subprocess.run):
    """The speech tool and the font tool, exact versions, into the kit's Python (uv)."""
    done = run([str(uv), 'pip', 'install', '--python', str(python), '--require-hashes', '-r', str(requirements)],
               capture_output=True, encoding='utf-8', errors='replace')
    if done.returncode != 0:
        tail = rc.last_line(done.stderr or done.stdout)
        raise Stop(f'the speech tool could not be installed ({tail}). Check the internet connection and run '
                   'the install again.')


def install_ffmpeg(kit, pins, fetch=download, run=subprocess.run):
    """The pinned ffmpeg and ffprobe into <kit>/ffmpeg/. Skipped when both are there and come from
    the pinned files (a note, source.json, says which)."""
    folder = kit / 'ffmpeg'
    note = folder / 'source.json'
    wanted = {'version': pins['version'], 'sha256': [sha for _, _, sha in pins['files']]}
    have = rc.read_json(note) if note.is_file() else None
    if have == wanted and all((folder / name).is_file() for name in pins['programs']):
        say(f'ffmpeg already in the kit ({pins["version"]}).')
        return False
    downloads = kit / 'downloads'
    downloads.mkdir(parents=True, exist_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    for name, url, sha in pins['files']:
        say(f'Downloading {name}...')
        archive = fetch(url, downloads / name, sha)
        with zipfile.ZipFile(archive) as packed:
            for member in packed.infolist():
                base = Path(member.filename).name
                if base in pins['programs'] and not member.is_dir():
                    with packed.open(member) as source, open(folder / (base + '.tmp'), 'wb') as out:
                        shutil.copyfileobj(source, out)
                    os.replace(folder / (base + '.tmp'), folder / base)
                    if os.name != 'nt':
                        os.chmod(folder / base, 0o755)
    absent = [name for name in pins['programs'] if not (folder / name).is_file()]
    if absent:
        raise Stop(f'the ffmpeg download did not hold {", ".join(absent)}: send the help request from the app '
                   'with this message.')
    if sys.platform == 'darwin':
        # The Mac builds are signed by their maker: an intact signature is checked as on the first
        # Mac install (the first Mac install guide in this repository), on top of the fingerprint.
        for name in pins['programs']:
            signed = run(['codesign', '--verify', '--strict', str(folder / name)], capture_output=True)
            if signed.returncode != 0:
                for program in pins['programs']:
                    (folder / program).unlink(missing_ok=True)
                raise Stop(f'{name} does not carry its maker\'s intact signature, so it was removed. Send the help '
                           'request from the app with this message.')
    rc.write_json(note, wanted)
    shutil.rmtree(downloads, ignore_errors=True)            # the archives are not needed any more
    return True


def documents(system=platform.system):
    """The person's real Documents folder, as the system names it (it may have been moved)."""
    if system() == 'Windows':
        try:
            import ctypes
            from ctypes import wintypes
            # FOLDERID_Documents {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
            guid = (ctypes.c_byte * 16)(*bytes.fromhex('d09ad3fd8f23af46adb46c85480369c7'))
            path = ctypes.c_wchar_p()
            shell = ctypes.windll.shell32
            shell.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE,
                                                   ctypes.POINTER(ctypes.c_wchar_p)]
            if shell.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(path)) == 0:
                found = path.value
                ctypes.windll.ole32.CoTaskMemFree(path)
                return Path(found)
        except (AttributeError, OSError):
            pass
    return Path.home() / 'Documents'


def synced(folder, environ=os.environ):
    """True when `folder` is copied to a cloud service: inside a OneDrive folder (Windows), or in
    iCloud Drive or another cloud folder on a Mac (its real place is under Library)."""
    real = str(Path(folder).resolve()).lower()
    for key in ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial'):
        root = environ.get(key)
        if root and real.startswith(str(Path(root).resolve()).lower()):
            return True
    return any(mark in real for mark in ('\\onedrive', '/onedrive', 'mobile documents', 'cloudstorage'))


def reels_folder(current=None, system=platform.system, environ=os.environ):
    """(the reels folder, a sentence for the person or None). Kept as it is when already set and
    there; otherwise Documents/Social by Horvyn/Reels, or the home folder's when Documents is
    synced to a cloud (gigabytes of videos uploaded, and files "on demand" can hang the tools)."""
    if current and Path(current).is_dir():
        return Path(current), None
    docs = documents(system)
    if docs.is_dir() and not synced(docs, environ):
        return docs / 'Social by Horvyn' / 'Reels', None
    folder = Path.home() / 'Social by Horvyn' / 'Reels'
    return folder, (f'Your Documents folder is copied to the cloud, so your reels go in {folder} instead, '
                    'to keep large videos off the cloud.')


def folder_size(folder):
    """Bytes used by everything inside a folder (links not followed)."""
    total = 0
    for root, dirs, files in os.walk(folder):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def install(uv, kit=None, requirements=None, run=subprocess.run, fetch=download, free=None):
    """Steps 1-7 of the header. Returns the tool check's exit code (0 = READY)."""
    kit = Path(kit) if kit else rc.kit()
    kit.mkdir(parents=True, exist_ok=True)
    python = Path(sys.executable)
    requirements = Path(requirements) if requirements else next(
        (p for p in (HERE / 'requirements.lock', HERE.parent / 'requirements.lock') if p.is_file()), None)
    if requirements is None:
        raise Stop('requirements.lock is missing next to the reel programs: reinstall the Social by Horvyn package.')
    pins = FFMPEG[computer()]
    env = dict(os.environ, **{rc.KIT_ENV: str(kit), 'PYTHONUTF8': '1'})

    def packages_present():
        check = run([str(python), '-c', 'import faster_whisper, fontTools'], capture_output=True)
        return check.returncode == 0

    def model_present():
        check = run([str(python), str(HERE / 'transcribe.py'), '--present'], capture_output=True, env=env)
        return check.returncode == 0

    missing = missing_parts(kit, pins['programs'], model_present, packages_present)
    need = check_space(kit, missing, free)
    if need:
        say(f'Needs about {need / GB:.1f} GB of free space while installing (the kit ends near 2.3 GB); '
            'a few minutes on a good connection.')
    say('Speech tool...')
    install_packages(uv, python, requirements, run)              # fast when already there
    say('ffmpeg...')
    install_ffmpeg(kit, pins, fetch, run)
    say('Speech model...')
    done = run([str(python), str(HERE / 'transcribe.py'), '--download'], env=env)
    if done.returncode != 0:
        raise Stop('the speech model could not be downloaded (see the line above). Run the install again: it '
                   'carries on where it stopped.')
    settings_file = kit / rc.SETTINGS_FILE
    old = rc.read_json(settings_file) if settings_file.is_file() else {}
    reels, sentence = reels_folder(old.get('reels'))
    reels.mkdir(parents=True, exist_ok=True)
    if sentence:
        say(sentence)
    settings = {'ffmpeg': str(kit / 'ffmpeg' / pins['programs'][0]),
                'ffprobe': str(kit / 'ffmpeg' / pins['programs'][1]),
                'reels': str(reels), 'python': str(python), 'ffmpeg_version': pins['version']}
    if old != settings:
        rc.write_json(settings_file, settings)
    say(f'Reels folder: {reels}')
    say(f'The kit uses {folder_size(kit) / GB:.2f} GB in {kit}.')
    check = run([str(python), str(HERE / 'doctor.py')], env=env)
    return check.returncode


def main(argv):
    """The command line: --uv <path to uv> [--kit <folder>]."""
    rc.utf8_output()
    options = dict(zip(argv[::2], argv[1::2]))
    if '--uv' not in options or len(argv) % 2:
        print('Usage: install_kit.py --uv <uv program> [--kit <folder>]')
        return 2
    try:
        code = install(options['--uv'], options.get('--kit'))
    except (Stop, rc.ReelError) as problem:
        print(f'Stopped: {problem}', flush=True)
        return 1
    print('Installed.' if code == 0 else 'Installed, but the check above is NOT READY.', flush=True)
    return 0 if code == 0 else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
