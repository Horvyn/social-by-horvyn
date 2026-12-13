"""reel_common.py: small helpers shared by the reel programs (analyze_rushes, transcribe,
render_roughcut, qa_check, park_rushes, doctor). Nothing here runs on its own.

What lives here, in plain words:
  - where things are. Everything is found through ONE settings file, `kit.json`, inside the
    "kit": the folder in the person's own user folder that holds ffmpeg, Python, the speech
    model, the fonts and each client's reel look. Nothing is looked up on the PATH (another
    ffmpeg already on the computer is never used by mistake) and nothing is looked up next to
    these programs (they may live in a folder that changes at every update):
      <kit>/kit.json                 where ffmpeg, ffprobe and the reels folder are
      <clients>/<client>/            one client: rules.json (its rules, approved by the person),
                                     brand.json (the reel look) and fonts/ (its font files)
      <kit>/models/                  the speech model
      <kit>/work/<client>/<reel>/    the working files of one reel (never in a synced folder)
      <reels>/<client>/inbox/        where the person drops the videos ("rushes")
      <reels>/<client>/<reel>/       one reel; its three finished files land in delivery/
    The kit is in the folder named by the HORVYN_REELS_KIT setting when it is set, otherwise in
    the usual place for an application's own files on this computer (default_kit below). <clients>
    is the HORVYN_CLIENTS setting, otherwise the folder next to the kit: .../Social by Horvyn/clients/.
    It is outside the kit on purpose: the carousel uses the same client folder, and a person who
    only makes carousels never installs the reel kit (CC120).
  - the reel's fixed format: 1080 x 1920 pixels, 30 pictures ("frames") per second;
  - Instagram's safe zone (the part of the screen no button or caption covers);
  - one way to start ffmpeg / ffprobe, always with a list of words (never through a shell) and
    always locked to files on this computer (`-protocol_whitelist file`), so a strange video can
    never make ffmpeg open a web address or another kind of link (plan E9);
  - reading and writing JSON files safely (a file is written whole or not at all).

Plan: docs/designs/stage-3-rough-cut.md (eng review: E9, OV-E4, OV-E10); the kit and its settings
file: Social by Horvyn's plan, S4-F6 (CC103, CC112, CC116).
"""
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

# The setting that names the kit folder, and the settings file inside it.
KIT_ENV = 'HORVYN_REELS_KIT'
CLIENTS_ENV = 'HORVYN_CLIENTS'
SETTINGS_FILE = 'kit.json'
RULES_FILE = 'rules.json'
# The settings every program needs: full paths to ffmpeg and ffprobe, and the reels folder.
REQUIRED_SETTINGS = ('ffmpeg', 'ffprobe', 'reels')
# The sentence for anything missing that the install puts back (running it again repairs).
REINSTALL = 'run the reel tools\' install again (it repairs what is missing and changes nothing else)'

# The reel's picture: 1080 pixels wide, 1920 high (9:16, a phone held upright), 30 frames a second.
WIDTH, HEIGHT, FPS = 1080, 1920, 30

# Instagram's safe zone (measured on Instagram's own reel screen). Text must stay inside it:
#   top 220 px clear (Instagram's header), nothing below y 1470 (name, caption, sound row),
#   35 px clear on the left and right, and a 100 px column on the right clear from y 1155 down
#   (the like / comment / share buttons). A client's brand.json may change these ("safe_zone").
SAFE_ZONE = {'top': 220, 'bottom_y': 1470, 'side': 35, 'right_column': 100, 'right_column_from_y': 1155}

VIDEO_TYPES = ('.mp4', '.mov', '.m4v', '.mkv', '.webm', '.avi')
FFMPEG_TIMEOUT_S = 1800           # the longest any single ffmpeg run may take (a long rush, a full render)
SLUG = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')        # a client folder name: lowercase, digits, dashes
# A reel's folder name, as analyze_rushes makes it: the date, then the short name (and -2, -3...).
REEL_NAME = re.compile(r'\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,60}')


class ReelError(Exception):
    """A problem explained in plain words for the person running /reel. Scripts print it and stop."""


def default_kit():
    """The usual place for an application's own files, for this person, on this computer (no
    administrator rights needed): Windows %LOCALAPPDATA%, a Mac's Library/Application Support."""
    if os.name == 'nt':
        base = os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')
        return Path(base) / 'Social by Horvyn' / 'reels'
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'Social by Horvyn' / 'reels'
    return Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share') / 'social-by-horvyn' / 'reels'


def kit():
    """The kit folder: the HORVYN_REELS_KIT setting when it is set, otherwise default_kit()."""
    named = os.environ.get(KIT_ENV, '').strip()
    return Path(named) if named else default_kit()


def settings():
    """The kit's settings file, read and checked. Raises ReelError (plain words) when it is missing,
    broken, or a needed setting is not a full path."""
    path = kit() / SETTINGS_FILE
    if not path.is_file():
        raise ReelError(f'the reel tools are not installed on this computer yet (no {SETTINGS_FILE} in '
                        f'{kit()}): {REINSTALL}.')
    data = read_json(path)
    missing = [k for k in REQUIRED_SETTINGS
               if not isinstance(data.get(k), str) or not data[k].strip() or not Path(data[k]).is_absolute()]
    if missing:
        raise ReelError(f'{SETTINGS_FILE} has no full path for {", ".join(missing)}: {REINSTALL}.')
    return data


def tool(name):
    """The full path of ffmpeg or ffprobe, from the kit's settings file (never from the PATH, CC112).
    Raises ReelError when the settings do not name it or the file is not there."""
    path = Path(settings()[name])
    if not path.is_file():
        raise ReelError(f'{name} is missing from the kit ({path}): {REINSTALL}.')
    return str(path)


def clients():
    """The folder of every client's rules and look: the HORVYN_CLIENTS setting, otherwise the folder
    next to the kit (.../Social by Horvyn/clients/), CC120."""
    named = os.environ.get(CLIENTS_ENV, '').strip()
    return Path(named) if named else kit().parent / 'clients'


def models():
    """The folder of the speech model: <kit>/models/."""
    return kit() / 'models'


def reels():
    """The reels folder (where the person drops videos and finds reels), from the settings file."""
    return Path(settings()['reels'])


def check_slug(slug):
    """Stop with a plain message unless `slug` is a plain client folder name (lowercase letters,
    digits and dashes): it becomes part of folder paths, so nothing else is accepted."""
    if not SLUG.fullmatch(str(slug)):
        raise ReelError(f'"{slug}" is not a client folder name (lowercase letters, digits and dashes only; '
                        'slug_for() makes one from a client\'s name).')
    return str(slug)


def slug_for(name):
    """A client's name -> its folder name: "Le Fromage d'Or" -> "le-fromage-dor" (accents
    removed, lowercase letters, digits and dashes only, at most 64 characters)."""
    text = unicodedata.normalize('NFKD', str(name))
    text = ''.join(c for c in text if not unicodedata.combining(c)).lower().replace("'", '').replace('’', '')
    slug = re.sub(r'[^a-z0-9]+', '-', text).strip('-')[:64].strip('-')
    if not slug:
        raise ReelError(f'"{name}" gives no usable folder name: use letters or digits.')
    return slug


def look_dir(slug):
    """A client's folder (<clients>/<client>/), after checking the name and that its reel look
    (brand.json) exists: the look is made once per client, with the person's yes, before any reel."""
    folder = clients() / check_slug(slug)
    if not (folder / 'brand.json').is_file():
        raise ReelError(f'"{slug}" has no reel look yet (no brand.json in {folder}): make the look first.')
    return folder


def fonts_dir(slug):
    """A client's font files: <clients>/<client>/fonts/."""
    return look_dir(slug) / 'fonts'


def reel_rules(slug):
    """The reel part of a client's rules (<clients>/<client>/rules.json, key "reel"), as the person
    approved them (CC119). {} when there are none yet: then nothing of anybody else's habits is
    applied (text shown as written, normal speed). A broken file stops with a plain message."""
    path = clients() / check_slug(slug) / RULES_FILE
    if not path.is_file():
        return {}
    rules = read_json(path)
    reel = rules.get('reel') if isinstance(rules, dict) else None
    if reel is None:
        return {}
    if not isinstance(reel, dict):
        raise ReelError(f'{RULES_FILE} of "{slug}": "reel" must be an object.')
    return reel


def client_reels(slug):
    """A client's folder in the reels folder: <reels>/<client>/ (inbox/ and one folder per reel)."""
    return reels() / check_slug(slug)


def reel_dir(slug, name):
    """A reel's folder from its client and its name (<reels>/<client>/<date>-<short name>), after
    checking both: the programs take these two plain words, never a path, so no folder name with
    spaces or apostrophes ever has to be quoted on a command line (S4-F6 review)."""
    if not REEL_NAME.fullmatch(str(name)):
        raise ReelError(f'"{name}" is not a reel name (like 2026-12-12-mont-dor).')
    return client_reels(slug) / name


def reel_from_args(words):
    """The reel a program was given: <client> <reel name> (how /horvyn:reel calls it), or one reel
    folder path (by hand)."""
    if len(words) == 2:
        return reel_dir(words[0], words[1])
    return Path(words[0])


def note_file(slug, name):
    """A small file Claude writes for a program, in the client's working folder in the kit:
    <kit>/work/<client>/<name>. Free text (titles, video names, reasons) reaches the programs this
    way, never on a command line where an apostrophe would break the quoting."""
    return kit() / 'work' / check_slug(slug) / name


def inbox(slug):
    """Where the person drops a client's videos: <reels>/<client>/inbox/."""
    return client_reels(slug) / 'inbox'


def work_dir(reel):
    """The working files of one reel: <kit>/work/<client>/<reel>/, from the reel's folder
    (<reels>/<client>/<reel>/). Kept in the kit so gigabytes of temporary files never go to a
    folder a cloud service copies (OneDrive, iCloud; CC116)."""
    reel = Path(reel)
    for part in (reel.parent.name, reel.name):
        if part in ('', '.', '..'):
            raise ReelError(f'"{reel}" is not a reel folder.')
    return kit() / 'work' / reel.parent.name / reel.name


def shown(path, reel):
    """A file's place for the result file: relative to the reel folder when inside it, otherwise
    relative to the reel's working folder, written "work/..." ("delivery", "work/failed/...")."""
    path, reel = Path(path), Path(reel)
    try:
        return path.relative_to(reel).as_posix()
    except ValueError:
        return 'work/' + path.relative_to(work_dir(reel)).as_posix()


def utf8_output():
    """Print in UTF-8 even where the console's default is an old character set (Windows
    PowerShell): every program calls this first, so an accent in a name never stops it."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass


def run(command, timeout=FFMPEG_TIMEOUT_S, cwd=None):
    """Run one program with its words as a list (no shell, so no file name can turn into a command).
    Returns (exit code, normal output, error output) as text. A program that runs too long or cannot
    start gives a plain-words ReelError, never a raw error (review 2026-11-11)."""
    name = Path(str(command[0])).stem
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace',
                              timeout=timeout, cwd=cwd)
    except subprocess.TimeoutExpired:
        limit = f'{timeout // 60} minutes' if timeout >= 120 else f'{timeout} seconds'
        raise ReelError(f'{name} ran longer than {limit} and was stopped (a very long or very '
                        'large video?). Try a shorter rush.') from None
    except OSError as problem:
        raise ReelError(f'{name} could not start ({problem}): run the tool check (doctor.py).') from None
    return done.returncode, done.stdout, done.stderr


def local_input(path, *before):
    """The words that open one input file for ffmpeg/ffprobe, locked to local files.
    `before` are options that must come just before this input (for example a start time)."""
    return [*before, '-protocol_whitelist', 'file', '-i', str(path)]


def ffmpeg(*words, loglevel='error'):
    """The start of every ffmpeg command: quiet, never waits for a keyboard, overwrites its own outputs.
    Each input must be added with local_input() so it is locked to local files."""
    return [tool('ffmpeg'), '-hide_banner', '-nostdin', '-y', '-loglevel', loglevel, *words]


def probe(path):
    """Facts about one video file, read with ffprobe: length, size, frame rate, rotation, sound, and
    whether it is HDR (an iPhone records HDR by default; its colours must be converted).
    Raises ReelError when the file is not a video ffprobe can read."""
    code, out, err = run([tool('ffprobe'), '-v', 'error', '-protocol_whitelist', 'file',
                          '-show_entries', 'format=duration:stream=codec_type,width,height,r_frame_rate,color_transfer:'
                          'stream_side_data=rotation:stream_tags=rotate',
                          '-of', 'json', str(path)], timeout=120)
    if code != 0:
        raise ReelError(f'{Path(path).name}: not a video this computer can read ({last_line(err)}).')
    data = json.loads(out or '{}')
    video = next((s for s in data.get('streams', []) if s.get('codec_type') == 'video'), None)
    if video is None:
        raise ReelError(f'{Path(path).name}: has no picture (not a video).')
    rotation = 0
    for side in video.get('side_data_list', []) or []:
        if 'rotation' in side:
            rotation = int(float(side['rotation']))
    if not rotation and (video.get('tags') or {}).get('rotate'):
        rotation = int(float(video['tags']['rotate']))
    width, height = int(video.get('width') or 0), int(video.get('height') or 0)
    if abs(rotation) % 180 == 90:                 # a phone video stored sideways: ffmpeg turns it upright
        width, height = height, width
    try:
        duration = float((data.get('format') or {}).get('duration') or 0)
    except ValueError:
        duration = 0.0
    if duration <= 0:
        raise ReelError(f'{Path(path).name}: its length cannot be read (empty or damaged video).')
    return {'duration': round(duration, 3), 'width': width, 'height': height,
            'fps': frame_rate(video.get('r_frame_rate', '0/1')), 'rotation': rotation,
            'has_audio': any(s.get('codec_type') == 'audio' for s in data.get('streams', [])),
            # False for normal video; for HDR, which kind: 'arib-std-b67' (HLG) or 'smpte2084' (PQ)
            'hdr': video.get('color_transfer') if video.get('color_transfer') in HDR_TRANSFERS else False}


def frame_count(path):
    """The number of pictures in a video (ffprobe counts them one by one)."""
    code, out, err = run([tool('ffprobe'), '-v', 'error', '-protocol_whitelist', 'file', '-count_packets',
                          '-select_streams', 'v:0', '-show_entries', 'stream=nb_read_packets', '-of', 'csv=p=0',
                          str(path)], timeout=300)
    first = out.strip().split(',')[0]
    if code != 0 or not first.isdigit():
        raise ReelError(f'{Path(path).name}: its pictures cannot be counted ({last_line(err)}).')
    return int(first)


def frame_rate(text):
    """'30000/1001' -> 29.97. Returns 0.0 for anything unreadable."""
    try:
        top, _, bottom = str(text).partition('/')
        return round(float(top) / float(bottom or 1), 3)
    except (ValueError, ZeroDivisionError):
        return 0.0


def to_frame(seconds):
    """A time in seconds -> the nearest whole frame at 30 frames a second (plan OV-E4).
    Every cut is rounded to a frame FIRST, and all later times are computed from those frames,
    so cuts and subtitles can never drift apart at the joins."""
    return int(round(float(seconds) * FPS))


def frame_time(frame):
    """A frame number -> its time in seconds."""
    return frame / FPS


# HDR video: HLG (iPhone, most phones) and PQ (HDR10). Their colours are converted to normal video
# (BT.709): the clients' reels are in normal colours (181 of 183 reference reels; the other 2 only
# carry an HDR label). Without it the picture came out grey (tested 2026-11-11 on an HLG copy of a
# real client rush).
#
# How (fixed 2026-12-11, after a first real iPhone rush came out too yellow):
# 1. turn the HDR picture into plain light values, with HDR's standard "normal white" (BT.2408:
#    203 nits) as 1.0;
# 2. switch to normal video's range of colours while still in plain light (no clipping yet);
# 3. "hable" tone mapping, told that the brightest light is 1000 nits (the HDR peak phones record,
#    BT.2100's HLG reference display; 1000 / 203 = 4.93 times normal white): everything up to that
#    peak is squeezed into normal video gently instead of being cut off one colour channel at a time;
#    desat=0 keeps bright colours as they are instead of washing them out;
# 4. write it as normal video.
# The old way (one zscale step, no step 3) cut bright colours off channel by channel, so bright
# greens and skin turned yellow and over-saturated. Measured on 8 real iPhone clips (CHUG research
# set, UT Austin, 4 by day, 4 at night) against libplacebo, the reference converter (higher is
# closer): old way 15-25 dB, this way 30-38 dB (average 33); on 3 PQ clips 22-24 dB -> 31-37 dB.
# Also tried and worse: mobius, reinhard, gamma, clip, hable at other peaks, and a by-hand
# "relabel as normal" workaround (21-38 dB, flat and greyish in daylight).
# libplacebo itself is not used: it runs on the graphics card, which is not checked on every computer.
# `tonemap` is built into every ffmpeg (doctor.py checks it with the other filters). The input
# colours are stated at every step (pin, min, tin): a file that lost those labels in a re-export
# must still convert.
HDR_TRANSFERS = ('arib-std-b67', 'smpte2084')
HDR_WHITE_NITS = 203
HDR_PEAK_NITS = 1000


def to_normal_colours(transfer):
    """ffmpeg words converting one kind of HDR (HLG or PQ) to normal video colours (see above)."""
    transfer = transfer if transfer in HDR_TRANSFERS else 'arib-std-b67'
    peak = round(HDR_PEAK_NITS / HDR_WHITE_NITS, 3)
    return (f'zscale=pin=bt2020:min=bt2020nc:tin={transfer}:p=bt2020:t=linear:npl={HDR_WHITE_NITS},'
            f'format=gbrpf32le,zscale=pin=bt2020:tin=linear:p=bt709,'
            f'tonemap=hable:desat=0:peak={peak},'
            f'zscale=pin=bt709:tin=linear:t=bt709:m=bt709:r=tv,format=yuv420p,')


def fit_filter(zoom=1.0, focus=(0.5, 0.5), hdr=False):
    """ffmpeg words that fit any video into the reel's 1080 x 1920 picture at 30 frames a second:
    enlarge it until it covers the whole picture, then cut off what sticks out, keeping the middle
    (plan E3).

    `zoom` (1.0 = none) enlarges further, like an editor's punch-in, and `focus` (x, y from 0 to 1,
    0.5 = the middle) says which part of the picture stays in view. Added 2026-11-11: a long single
    shot (a first real client rush) needs the punch-ins the client's own reels use to hide jump cuts.

    `hdr` (an HDR rush's kind, from probe: 'arib-std-b67' or 'smpte2084') converts its colours to
    normal video first; False or None for normal video."""
    convert = to_normal_colours(hdr) if hdr else ''
    if zoom == 1.0 and tuple(focus) == (0.5, 0.5):
        return (f'{convert}scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase:flags=lanczos,'
                f'crop={WIDTH}:{HEIGHT},setsar=1,fps={FPS}')
    # the enlarged size, rounded to even numbers (the video format needs even sizes)
    width, height = 2 * round(WIDTH * zoom / 2), 2 * round(HEIGHT * zoom / 2)
    x, y = focus
    return (f'{convert}scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,'
            f'crop={WIDTH}:{HEIGHT}:(iw-{WIDTH})*{x:g}:(ih-{HEIGHT})*{y:g},setsar=1,fps={FPS}')


def last_line(text):
    """The last non-empty line of a program's message, for short error reports."""
    lines = [line.strip() for line in str(text).splitlines() if line.strip()]
    return lines[-1] if lines else 'no message'


def read_json(path):
    """Read a JSON file. Raises ReelError (plain words) when it is missing or broken."""
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise ReelError(f'{Path(path).name} is missing ({path}).') from None
    except json.JSONDecodeError as problem:
        raise ReelError(f'{Path(path).name} is not valid JSON (line {problem.lineno}): fix it and run again.') from None


def write_json(path, data):
    """Write a JSON file whole: first under a temporary name, then swapped into place."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temp, path)


def safe_zone(brand):
    """The safe zone for this client: the defaults above, changed by brand.json "safe_zone" if set."""
    zone = dict(SAFE_ZONE)
    custom = brand.get('safe_zone')
    if isinstance(custom, dict):
        zone.update({k: int(v) for k, v in custom.items() if k in SAFE_ZONE and isinstance(v, (int, float))})
    return zone
