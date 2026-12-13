"""analyze_rushes.py: looks at every rush in a client's inbox and writes down what /reel needs to
plan the cut (stage 3, step 2 of the /reel flow).

How to run it (with the kit's own Python, which has the speech tool; PowerShell or zsh alike):
    <kit python> analyze_rushes.py <client> '<short-name>' [--pace-notes <file.json>]
  <client> is the client's folder name (lowercase letters, digits and dashes, e.g. acme-bakery);
  <short-name> names this reel in lowercase letters, digits and dashes, in single quotes
  (e.g. 'mont-dor'), so the shell never reads it as a command. --pace-notes names a small JSON file
  Claude writes from the app's reel notes: a list of {"cuts": <number of cuts>, "length_s": <reel
  length in seconds>}, one per reference reel (see pace_from).

What it does, in plain words, for each file in <reels>/<client>/inbox/:
  1. FACTS: length, size, frames per second, rotation, and whether it has a sound track at all.
     A file that is not a video is listed and left out, the others go on.
  2. SPEECH: a rush with sound is listened to (transcribe.py): "talking" or "silent", and every
     word with its time. A rush with no sound track is "silent" and can never be switched.
  3. SILENCES: the quiet moments in the sound (where a talking cut can start or stop).
  4. SHOTS: where the picture changes (a new shot), and for each shot one small picture, with its
     brightness and sharpness. All the small pictures of one rush go on one "contact sheet"
     (work/sheets/<n>.jpg, shot 1 top left, then left to right), which Claude reads to pick shots.
It also works out the PACE for silent shots from the client's reference reels (E7), and says
where it came from ("pace_source"): Claude tells the person when the default was used.

It makes a new folder for this reel, <reels>/<client>/<date>-<short name>/ (the finished reel
lands there later, in delivery/), and its working folder in the kit,
<kit>/work/<client>/<date>-<short name>/ (footage, words and pictures never leave this computer):
  rushes.json   the facts above, read by Claude for the plan and by render_roughcut.py
  sheets/       the contact sheets
  thumbs/       the small pictures

Plan: docs/designs/stage-3-rough-cut.md (step 2; eng review E3, E7, E12, OV-E10, OV-E1).
"""
import datetime
import math
import os
import re
import shutil
import statistics
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reel_common as rc  # noqa: E402

SCENE_THRESHOLD = 0.30           # how different two pictures must be to count as a new shot (0 to 1)
MAX_SHOTS = 40                   # at most this many small pictures per rush on its contact sheet
SHEET_COLUMNS = 8
THUMB_W, THUMB_H = 180, 320      # one small picture, already cut to the reel's 9:16 shape
SILENCE_DB = -35                 # quieter than this counts as silence; must match qa_check.SILENCE_DB
SILENCE_MIN_S = 0.3
PACE_DEFAULT_S, PACE_MIN_S, PACE_MAX_S, PACE_MIN_NOTES = 2.5, 1.0, 5.0, 3
def pace_from(notes):
    """Typical length of a silent shot for this client, in seconds (plan E7), and where it came
    from: (seconds, 'references') or (2.5, 'default').

    `notes` is one entry per reference reel, from the app's reel notes: {"cuts": the reel's number
    of cuts, "length_s": its length in seconds}. A shot lasts length / (cuts + 1). The middle value
    of all of them, never below 1 s or above 5 s. Fewer than 3 usable reels: 2.5 s, 'default' (a
    new client with few reels); the person is told, never silently (S4-F6, outside voice 2)."""
    lengths = []
    for note in notes or []:
        if not isinstance(note, dict):
            continue
        cuts, length = note.get('cuts'), note.get('length_s')
        if isinstance(cuts, bool) or isinstance(length, bool):
            continue
        if isinstance(cuts, int) and cuts >= 0 and isinstance(length, (int, float)) and length > 0:
            lengths.append(float(length) / (cuts + 1))
    if len(lengths) < PACE_MIN_NOTES:
        return PACE_DEFAULT_S, 'default'
    return round(min(PACE_MAX_S, max(PACE_MIN_S, statistics.median(lengths))), 2), 'references'


def read_pace_notes(path):
    """The --pace-notes file: a JSON list (see pace_from). A missing or broken file stops with a
    plain message (a wrong pace must never pass unnoticed)."""
    notes = rc.read_json(path)
    if not isinstance(notes, list):
        raise rc.ReelError(f'{Path(path).name} must be a list of {{"cuts": ..., "length_s": ...}}.')
    return notes


def short_name(text):
    """'Mont d'Or hook!' -> 'mont-dor-hook' (letters and digits only, for a folder name)."""
    text = unicodedata.normalize('NFKD', str(text))
    text = ''.join(c for c in text if not unicodedata.combining(c)).lower().replace("'", '')
    return re.sub(r'[^a-z0-9]+', '-', text).strip('-')[:40] or 'reel'


def new_reel_dir(client_folder, name, today=None):
    """<reels>/<client>/<date>-<short name>/, with -2, -3... if that name is already used, as a
    reel folder or as a working folder in the kit (E12). Never "inbox" or "old-rushes": the date
    comes first."""
    base = f'{today or datetime.date.today().isoformat()}-{short_name(name)}'
    out = Path(client_folder)
    candidate, n = out / base, 1
    while candidate.exists() or rc.work_dir(candidate).exists():
        n += 1
        candidate = out / f'{base}-{n}'
    return candidate


def silences(path):
    """The quiet moments in a rush's sound: [[start, end], ...] in seconds."""
    code, _, err = rc.run(rc.ffmpeg(*rc.local_input(path), '-vn', '-af',
                                    f'silencedetect=noise={SILENCE_DB}dB:d={SILENCE_MIN_S}', '-f', 'null', '-',
                                    loglevel='info'))
    if code != 0:
        raise rc.ReelError(f'{Path(path).name}: its sound cannot be read ({rc.last_line(err)}).')
    found, start = [], None
    for line in err.splitlines():
        if 'silence_start:' in line:
            start = float(line.rsplit('silence_start:', 1)[1].split()[0])
        elif 'silence_end:' in line and start is not None:
            found.append([round(max(0.0, start), 3), round(float(line.rsplit('silence_end:', 1)[1].split()[0]), 3)])
            start = None
    return found


def shot_starts(path, duration):
    """The times (seconds) where a new shot starts, found by ffmpeg comparing each picture with the
    one before. The first shot starts at 0."""
    code, _, err = rc.run(rc.ffmpeg(*rc.local_input(path), '-an', '-vf',
                                    f"select='gt(scene,{SCENE_THRESHOLD})',showinfo", '-f', 'null', '-',
                                    loglevel='info'))
    if code != 0:
        raise rc.ReelError(f'{Path(path).name}: its pictures cannot be read ({rc.last_line(err)}).')
    starts = [0.0]
    for line in err.splitlines():
        if 'Parsed_showinfo' in line and 'pts_time:' in line:
            t = float(line.split('pts_time:', 1)[1].split()[0])
            if 0.2 < t < duration - 0.2 and t - starts[-1] >= 0.2:      # ignore flickers under 0.2 s
                starts.append(round(t, 3))
    return starts


def number(text):
    """A number read from ffmpeg's messages, rounded; None when ffmpeg says "nan" or "inf" (a black
    picture has no sharpness), so rushes.json stays valid JSON."""
    try:
        value = float(text)
    except ValueError:
        return None
    return round(value, 2) if math.isfinite(value) else None


def thumb(path, at, target, hdr=False):
    """One small picture at time `at`, cut to the reel's shape, plus its brightness (0-255) and
    sharpness (higher = blurrier, ffmpeg's blurdetect). An HDR rush is converted to normal colours
    first, the same way the render does, so its brightness and look are what the reel will show."""
    code, _, err = rc.run(rc.ffmpeg(*rc.local_input(path, '-ss', f'{at:.3f}'), '-frames:v', '1', '-an', '-vf',
                                    f'{rc.fit_filter(hdr=hdr)},scale={THUMB_W}:{THUMB_H},signalstats,blurdetect,'
                                    'metadata=mode=print', str(target), loglevel='info'))
    if code != 0 or not Path(target).is_file():
        raise rc.ReelError(f'{Path(path).name}: no picture at {at:.1f} s ({rc.last_line(err)}).')
    stats = {}
    for line in err.splitlines():
        for key, name in (('lavfi.signalstats.YAVG=', 'brightness'), ('lavfi.blur=', 'blur')):
            if key in line:
                stats[name] = number(line.rsplit(key, 1)[1].split()[0])
    return stats


def contact_sheet(thumbs, target):
    """Put a rush's small pictures on one image, left to right, top to bottom."""
    rows = (len(thumbs) + SHEET_COLUMNS - 1) // SHEET_COLUMNS
    folder = Path(thumbs[0]).parent
    code, _, err = rc.run(rc.ffmpeg('-framerate', '1', *rc.local_input(folder / '%02d.jpg', '-start_number', '1'),
                                    '-vf', f'tile={SHEET_COLUMNS}x{rows}:padding=4:color=white',
                                    '-frames:v', '1', str(target)))
    if code != 0:
        raise rc.ReelError(f'contact sheet failed ({rc.last_line(err)}).')


def shots(path, duration, work, rush_number, hdr=False):
    """Every shot of one rush, with its small picture and numbers, and the rush's contact sheet."""
    starts = shot_starts(path, duration)
    ends = starts[1:] + [duration]
    folder = work / 'thumbs' / f'{rush_number:02d}'
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    found = []
    for i, (start, end) in enumerate(list(zip(starts, ends))[:MAX_SHOTS], 1):
        picture = folder / f'{i:02d}.jpg'
        found.append({'n': i, 'start': start, 'end': round(end, 3),
                      **thumb(path, start + (end - start) / 2, picture, hdr=hdr)})
    sheet = work / 'sheets' / f'{rush_number:02d}.jpg'
    sheet.parent.mkdir(parents=True, exist_ok=True)
    contact_sheet(sorted(folder.glob('*.jpg')), sheet)
    return found, sheet


def default_speech(path, language, hint, seconds=None):
    """The real speech check (transcribe.py); imported only when needed (it loads the model)."""
    import transcribe
    return transcribe.speech_for_file(path, language, hint, seconds)


def analyze(slug, name, speech=None, today=None, say=print, pace_notes=None):
    """Steps 1-4 of the header for every rush of one client. Returns the new reel folder."""
    import transcribe                                          # light: the model loads only on first use
    rc.settings()                                              # no kit: say "install" before anything else
    brand = rc.read_json(rc.look_dir(slug) / 'brand.json')
    language = str(brand.get('language') or 'fr')
    inbox = rc.inbox(slug)
    files = sorted(p for p in inbox.iterdir() if p.is_file() and not p.name.startswith('.')) if inbox.is_dir() else []
    if not files:
        raise rc.ReelError(f'The inbox is empty: put the videos in {inbox} and run again.')
    speech = speech or default_speech
    reel = new_reel_dir(rc.client_reels(slug), name, today)
    work = rc.work_dir(reel)
    reel.mkdir(parents=True)
    work.mkdir(parents=True)
    rushes, skipped = [], []
    for path in files:
        if path.suffix.lower() not in rc.VIDEO_TYPES:
            skipped.append({'file': path.name, 'why': 'not a video file'})
            continue
        try:
            facts = rc.probe(path)
        except rc.ReelError as problem:
            skipped.append({'file': path.name, 'why': str(problem)})
            continue
        rush_number = len(rushes) + 1
        say(f'Rush {rush_number}: {path.name} ({facts["duration"]:.1f} s)')
        # size: a file replaced later under the same name is noticed at render time
        rush = {'n': rush_number, 'file': path.name, 'size': path.stat().st_size, **facts,
                'kind': 'silent', 'can_be_talking': False,
                'speech': None, 'words': [], 'silences': []}
        if facts['has_audio']:
            heard = speech(path, language, transcribe.hint_for(brand))
            rush.update(kind=heard['kind'], speech=heard['speech'], words=heard['words'],
                        can_be_talking=True, silences=silences(path))
        found, sheet = shots(path, facts['duration'], work, rush_number, hdr=facts.get('hdr', False))
        rush.update(shots=found, sheet=sheet.relative_to(work).as_posix())
        rushes.append(rush)
        say(f'  {rush["kind"]}, {len(found)} shot(s)')
    if not rushes:
        shutil.rmtree(reel, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
        raise rc.ReelError(f'No video could be read in {inbox}: '
                           + '; '.join(f"{s['file']}: {s['why']}" for s in skipped))
    pace_s, pace_source = pace_from(pace_notes)
    rc.write_json(work / 'rushes.json', {'version': 1, 'client': slug, 'language': language,
                                         'pace_s': pace_s, 'pace_source': pace_source,
                                         'rushes': rushes, 'skipped': skipped})
    return reel


def main(argv):
    """The command line: analyses one client's inbox for a new reel, or says why it cannot."""
    rc.utf8_output()
    notes_file = None
    if len(argv) == 4 and argv[2] == '--pace-notes':
        notes_file, argv = argv[3], argv[:2]
    elif len(argv) == 3 and argv[2] == '--pace':        # the pace notes Claude wrote in pace.json
        try:
            notes_file, argv = rc.note_file(argv[0], 'pace.json'), argv[:2]
        except rc.ReelError as problem:
            print(f'Stopped: {problem}')
            return 1
    if len(argv) != 2:
        print("Usage: analyze_rushes.py <client> <short-name> [--pace | --pace-notes <file.json>]   "
              "(e.g. acme-bakery mont-dor --pace)")
        return 2
    try:
        notes = read_pace_notes(notes_file) if notes_file else None
        reel = analyze(argv[0], argv[1], pace_notes=notes)
    except rc.ReelError as problem:
        print(f'Stopped: {problem}')
        return 1
    saved = rc.read_json(rc.work_dir(reel) / 'rushes.json')
    print(f'Reel folder: {reel}')
    print(f'Done: {rc.work_dir(reel) / "rushes.json"}')
    print(f'Pace: {saved["pace_s"]} s a silent shot ({saved["pace_source"]})')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
