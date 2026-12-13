"""qa_check.py: checks a rendered reel automatically and delivers it ONLY if every check passes
(stage 3, step 5 of /reel).

How to run it (through the starter reel.ps1 or reel.sh, which uses the kit's own Python):
    qa_check <client> <reel name>
  To accept a failed check on purpose, write the reasons in overrides.json in the reel's work folder
  ({"frozen": "held shot of the cheese, on purpose"}), render again, then check with --overrides
  (the reasons are saved with the result; free text never goes on the command line). Only black,
  frozen, silence and length can be accepted this way:
    qa_check <client> <reel name> --overrides
  (The older form, a reel folder path and --override 'check=reason', still works.)

<work> below is the reel's working folder in the kit, <kit>/work/<client>/<reel folder>.
The checks, each with its margin (plan E8, OV-4), on the files in <work>/candidate/:
  size       both videos are 1080 x 1920, 30 frames a second, with exactly the plan's number of pictures
  length     the reel is within its target length +/- 2 s (15-35 s +/- 2 s when the plan has none)
  black      no black picture longer than 0.5 s
  frozen     no picture frozen longer than 3 s, except a shot the plan marks as a still shot
  loudness   the voice is at -14 LUFS +/- 1.5 (Instagram's loudness); a reel with no voice passes
  silence    no silence longer than 0.4 s inside a talking piece (dead air)
  font       every letter was drawn with a font file from the client's fonts folder, and no letter
             was missing from it (libass's own log, <work>/render.log; E4, OV-E6)
  safe_zone  all text stays inside Instagram's safe zone, MEASURED: the text is drawn alone, in
             white on black, and ffmpeg's "bbox" finds exactly where it lands, at the end of
             every text line (E5, OV-E7)
  srt        captions.srt is a readable subtitle file
  punctuation  no "," "." or "..." ending a sentence in the text burnt into the video (captions.ass)
             or in captions.srt (stage 6: they were deleted by hand). The same rule as the render's
             cleaning (render_roughcut.SENTENCE_MARK), so "2,99" and "@my.shop.name" pass
It also makes <work>/cut_check.jpg (the picture before and after every cut, two by two) for Claude
to look at: a cut must show the new shot cleanly.

Delivery (CEO-1, OV-E11): when every check passes, the three files move together into
<reel>/delivery/ in one step: they are first moved next to it (<reel>/.delivery-new/, which works
even when the kit and the reels folder are on different disks), then swapped in by one rename.
A second round replaces the first whole; the first is kept in <work>/old/. When a check fails,
they move to <work>/failed/<time>/ and nothing is delivered. The result is saved in <work>/qa.json.

Plan: docs/designs/stage-3-rough-cut.md (step 5; CEO-1, OV-4; eng review E4, E5, E8, OV-E6 to OV-E11);
the punctuation check and sped-up reels: the stage 6 plan in docs/designs/.
"""
import datetime
import os
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reel_common as rc  # noqa: E402
import render_roughcut as rr  # noqa: E402

FROZEN_MAX_S, BLACK_MAX_S = 3.0, 0.5
LOUDNESS_TARGET, LOUDNESS_MARGIN = -14.0, 1.5      # must match render_roughcut.LOUDNESS
LENGTH_MARGIN_S, DEFAULT_LENGTH = 2.0, (15.0, 35.0)
DEAD_AIR_S = 0.4
CHECKS = ('size', 'length', 'black', 'frozen', 'loudness', 'silence', 'font', 'safe_zone', 'srt', 'punctuation')
# Only these can be accepted with a written reason: each can be on purpose (a held shot, a pause,
# a longer reel). The others mean a broken file and must really pass (decided 2026-11-11).
CAN_OVERRIDE = ('black', 'frozen', 'silence', 'length')
MIN_REASON = 10                     # characters: an override needs a real reason
MAX_CUT_PAIRS = 12
SILENCE_DB = -35                    # quieter than this is silence; must match analyze_rushes.SILENCE_DB
BLACK_PIXEL = 0.10                  # how dark a pixel must be to count as black (blackdetect)
FROZEN_NOISE = 0.003                # how little a picture may change to count as frozen (freezedetect)
STILL_SLACK_S = 0.2                 # a frozen stretch may start/end this much around a planned still
TALK_SLACK_S = 0.05                 # a silence may touch a talking piece's edges by this much
FONTSELECT = re.compile(r'fontselect: \(([^,]*), (\d+), \d+\) -> ([^,\s]+)')
GLYPH = re.compile(r'Glyph (0x[0-9A-Fa-f]+) not found')
BBOX = re.compile(r'x1:(\d+) x2:(\d+) y1:(\d+) y2:(\d+)')


def result(name, ok, detail):
    """One check's answer: its name, passed or not, and a short explanation."""
    return {'name': name, 'ok': bool(ok), 'detail': detail}


# --- each check alone (plain numbers in, one result out) ----------------------------------------

def check_size(facts, frames):
    """facts: (width, height, fps, number of pictures) of each video. Both must be 1080 x 1920 at 30
    frames a second with exactly the plan's number of pictures (the file can be a little longer:
    the sound encoder pads its end)."""
    bad = [f'{w}x{h} at {fps} fps, {n} pictures' for w, h, fps, n in facts
           if (w, h) != (rc.WIDTH, rc.HEIGHT) or abs(fps - rc.FPS) > 0.01 or n != frames]
    return result('size', not bad, '; '.join(bad) or f'{rc.WIDTH}x{rc.HEIGHT}, {rc.FPS} fps, {frames} pictures each')


def check_length(seconds, target):
    """The reel lasts its target length +/- 2 s (15-35 s +/- 2 s when the plan gives no target)."""
    low, high = (target - LENGTH_MARGIN_S, target + LENGTH_MARGIN_S) if target else \
        (DEFAULT_LENGTH[0] - LENGTH_MARGIN_S, DEFAULT_LENGTH[1] + LENGTH_MARGIN_S)
    return result('length', low <= seconds <= high, f'{seconds:.1f} s (allowed {low:g}-{high:g} s)')


def check_black(intervals):
    """Fails when the picture is black for longer than 0.5 s anywhere."""
    long_ones = [i for i in intervals if i[1] - i[0] > BLACK_MAX_S]
    return result('black', not long_ones, f'black over {BLACK_MAX_S} s at {long_ones}' if long_ones else 'none')


def check_frozen(intervals, stills):
    """Fails when a picture stays frozen longer than 3 s, unless the plan marks that shot as still."""
    def planned(interval):
        # the frozen stretch sits inside one of the plan's still shots
        return any(s[0] - STILL_SLACK_S <= interval[0] and interval[1] <= s[1] + STILL_SLACK_S for s in stills)
    bad = [i for i in intervals if i[1] - i[0] > FROZEN_MAX_S and not planned(i)]
    return result('frozen', not bad, f'frozen over {FROZEN_MAX_S} s at {bad}' if bad else 'none')


def check_loudness(integrated, has_voice):
    """A reel with a voice must be at -14 LUFS +/- 1.5 (Instagram's loudness); no voice passes."""
    if not has_voice:
        return result('loudness', True, 'no voice in this reel')
    if integrated is None:
        return result('loudness', False, 'loudness could not be measured')
    ok = abs(integrated - LOUDNESS_TARGET) <= LOUDNESS_MARGIN
    return result('loudness', ok, f'{integrated:.1f} LUFS (allowed {LOUDNESS_TARGET:g} +/- {LOUDNESS_MARGIN:g})')


def merged(intervals):
    """Touching or overlapping [start, end] stretches joined into one: two talking pieces back to back
    are one stretch of talking time."""
    joined = []
    for start, end in sorted(intervals):
        if joined and start <= joined[-1][1] + TALK_SLACK_S:
            joined[-1][1] = max(joined[-1][1], end)
        else:
            joined.append([start, end])
    return joined


def check_silence(silences, talking):
    """Fails when more than 0.4 s of a silence falls in talking time (dead air), joins between two
    talking pieces included (ship review 2026-11-11: a silence across a join was missed). The part
    of a silence in a silent shot does not count."""
    talk = merged(talking)
    inside = []
    for s in silences:
        overlap = sum(max(0.0, min(s[1], t[1]) - max(s[0], t[0])) for t in talk)
        if overlap > DEAD_AIR_S + TALK_SLACK_S:
            inside.append(s)
    return result('silence', not inside, f'dead air at {inside}' if inside else 'none')


def check_font(log, allowed, has_text=True):
    """Every letter was drawn with a font file from the client's folder, and none was missing from it
    (read in libass's own log). A reel with text but no font record in the log fails: missing proof
    is never a pass (review 2026-11-11)."""
    used = sorted({m.group(3) for m in FONTSELECT.finditer(log)})
    if has_text and not used:
        return result('font', False, 'no font record in work/render.log: render the reel again')
    foreign = [name for name in used if name not in allowed]
    missing = sorted(set(GLYPH.findall(log)))
    problems = []
    if foreign:
        problems.append(f'drawn with fonts not in the client folder: {", ".join(foreign)}')
    if missing:
        problems.append(f'letters missing from the font: {", ".join(missing)}')
    return result('font', not problems, '; '.join(problems) or (f'used {", ".join(used)}' if used else 'no text'))


def check_safe_zone(boxes, zone, expected=None):
    """boxes: (x1, x2, y1, y2) of all text, measured near the end of each text line. `expected` is how
    many moments were measured: text that cannot be found at one of them is a failure, never a pass."""
    if expected is not None and len(boxes) < expected:
        return result('safe_zone', False, f'text not found at {expected - len(boxes)} of {expected} measured '
                                          'moments (it may be invisible): look at the video')
    bad = []
    for x1, x2, y1, y2 in boxes:
        right_limit = rc.WIDTH - zone['side']
        if y2 > zone['right_column_from_y']:
            right_limit = min(right_limit, rc.WIDTH - zone['right_column'])
        if x1 < zone['side'] or x2 > right_limit or y1 < zone['top'] or y2 > zone['bottom_y']:
            bad.append((x1, x2, y1, y2))
    return result('safe_zone', not bad, f'text outside the safe zone: {bad}' if bad else f'{len(boxes)} measured')


# --- measurements with ffmpeg -------------------------------------------------------------------

def intervals(log, start_key, end_key, until=None):
    """[start, end] pairs from ffmpeg's log lines ("silence_start: 1.5" ... "silence_end: 2.2").
    A start with no end lasted until the end of the video: it is closed at `until` (the video's
    length). ffmpeg's freezedetect prints no end for a picture frozen until the end, and dropping
    it let a frozen ending pass (review 2026-11-11)."""
    found, start = [], None
    for line in log.splitlines():
        if start_key in line:
            start = float(line.split(start_key, 1)[1].split()[0])
        elif end_key in line and start is not None:
            found.append([round(start, 3), round(float(line.split(end_key, 1)[1].split()[0]), 3)])
            start = None
    if start is not None and until is not None:
        found.append([round(start, 3), round(float(until), 3)])
    return found


def measure(video, length):
    """Black, frozen, silence and loudness of one video (`length` seconds long), in one ffmpeg run."""
    code, _, err = rc.run(rc.ffmpeg(*rc.local_input(video), '-filter_complex',
                                    f'[0:v]blackdetect=d={BLACK_MAX_S}:pix_th={BLACK_PIXEL},'
                                    f'freezedetect=n={FROZEN_NOISE}:d={FROZEN_MAX_S}[v];'
                                    f'[0:a]silencedetect=noise={SILENCE_DB}dB:d={DEAD_AIR_S},ebur128=peak=true[a]',
                                    '-map', '[v]', '-map', '[a]', '-f', 'null', '-', loglevel='info'))
    if code != 0:
        raise rc.ReelError(f'the video could not be checked ({rc.last_line(err)}).')
    black = []
    for line in err.splitlines():
        if 'black_start:' in line:
            start = float(line.split('black_start:', 1)[1].split()[0])
            end = float(line.split('black_end:', 1)[1].split()[0])
            black.append([round(start, 3), round(end, 3)])
    frozen = intervals(err, 'lavfi.freezedetect.freeze_start:', 'lavfi.freezedetect.freeze_end:', until=length)
    quiet = intervals(err, 'silence_start:', 'silence_end:', until=length)
    loud = re.findall(r'I:[ \t]+(-?\d+(?:\.\d+)?) LUFS', err)     # spaces or tabs, as ebur128 prints
    return {'black': black, 'frozen': frozen, 'silences': quiet, 'integrated': float(loud[-1]) if loud else None}


def measure_frames(events, total):
    """The picture to measure for each text event: 0.2 s before its end (after any letter-by-letter
    typing, before any fade-out), or its middle when it is shorter than 0.4 s."""
    frames = set()
    for e in events:
        at = e['end'] - 0.2 if e['end'] - e['start'] >= 0.4 else (e['start'] + e['end']) / 2
        frames.add(max(0, min(total - 1, rc.to_frame(at))))
    return sorted(frames)


def text_boxes(work, cuts, seconds):
    """Draw the text alone, white on black, and measure where it lands near the end of every text
    event. Returns (boxes, number of moments measured)."""
    frames = measure_frames(cuts.get('events', []), cuts['frames'])
    if not frames:
        return [], 0
    white = '&H00FFFFFF'
    style = f"PrimaryColour={white},SecondaryColour={white},OutlineColour={white},BackColour={white}"
    pick = '+'.join(f'eq(n,{f})' for f in frames)
    code, _, err = rc.run(rc.ffmpeg(*rc.local_input(f'color=black:s={rc.WIDTH}x{rc.HEIGHT}:r={rc.FPS}:d={seconds:.3f}',
                                                    '-f', 'lavfi'),
                                    '-vf', f"subtitles=captions.ass:fontsdir=fonts:force_style='{style}',"
                                           f"select='{pick}',bbox=min_val=128",
                                    '-f', 'null', '-', loglevel='info'), cwd=work)
    if code != 0:
        raise rc.ReelError(f'the text could not be measured ({rc.last_line(err)}).')
    return [tuple(int(v) for v in m.groups()) for m in BBOX.finditer(err)], len(frames)


def check_srt(path):
    """captions.srt is readable UTF-8 text in subtitle format: numbered blocks 1, 2, 3... each with a
    "00:00:01,000 --> 00:00:02,000" timing line and its words."""
    try:
        text = Path(path).read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as problem:
        return result('srt', False, f'not readable ({problem})')
    blocks = [b for b in text.strip().split('\n\n') if b.strip()]
    timing = re.compile(r'^\d{2}:\d{2}:\d{2},\d{3} --> \d{2}:\d{2}:\d{2},\d{3}$')
    for n, block in enumerate(blocks, 1):
        lines = block.splitlines()
        if len(lines) < 3 or lines[0].strip() != str(n) or not timing.match(lines[1].strip()):
            return result('srt', False, f'block {n} is not in subtitle format')
    return result('srt', True, f'{len(blocks)} subtitle(s)')


def shown_text(ass, srt):
    """Only the words people see: from captions.ass, the text part of each "Dialogue:" line (after
    its 9 setting fields), without the animation codes in braces (the fade code "fad(120,120)" has a
    comma that is not text) and with the line-break code turned into a space; from captions.srt,
    every line of a block after its number and its timing line."""
    found = []
    for line in str(ass).splitlines():
        if line.startswith('Dialogue:'):
            text = line.split(',', 9)[-1]
            found.append(re.sub(r'\{[^}]*\}', '', text).replace(r'\N', ' '))
    for block in str(srt).strip().split('\n\n'):
        found += block.splitlines()[2:]
    return found


def check_punctuation(ass, srt, rule='remove'):
    """The 10th check: for a client whose rules remove sentence marks (CC119), no sentence "," "."
    or "..." on screen or in captions.srt. It can never be accepted with a reason: a mark left on
    screen is then a fault of the tool, never a choice. A client whose rules keep them passes: the
    text is shown as written. A missing file (None) is a failure: text that could not be read was
    never checked."""
    missing = [name for name, text in (('work/captions.ass', ass), ('captions.srt', srt)) if text is None]
    if missing:
        return result('punctuation', False, f'{" and ".join(missing)} missing: render the reel again')
    if rule != 'remove':
        return result('punctuation', True, "kept as written (the client's rules)")
    bad = sorted({line for line in shown_text(ass, srt) if rr.has_sentence_marks(line)})
    return result('punctuation', not bad, f'"," or "." still shown in: {bad[:3]}' if bad else 'none')


def cut_check_picture(work, cuts, video):
    """work/cut_check.jpg: for each cut (at most 12), the frame before and the frame after, side by side."""
    pairs = cuts.get('cuts', [])[:MAX_CUT_PAIRS]
    target = work / 'cut_check.jpg'
    if not pairs:
        target.unlink(missing_ok=True)
        return None
    pick = '+'.join(f'eq(n,{c - 1})+eq(n,{c})' for c in pairs)
    rc.run(rc.ffmpeg(*rc.local_input(video), '-an', '-vf',
                     f"select='{pick}',scale=216:384,tile=2x{len(pairs)}:padding=4:color=white",
                     '-frames:v', '1', '-fps_mode', 'vfr', str(target)))
    return target if target.is_file() else None


# --- overrides, delivery, the whole run ---------------------------------------------------------

def parse_overrides(texts):
    """['frozen=held shot ...'] -> {'frozen': 'held shot ...'}; refuses unknown checks, checks that
    can never be on purpose (size, loudness, font, safe_zone, srt, punctuation) and empty reasons."""
    found = {}
    for text in texts or []:
        name, _, reason = str(text).partition('=')
        name, reason = name.strip(), reason.strip().strip('"').strip()
        if name not in CHECKS:
            raise rc.ReelError(f'--override "{name}": no such check (checks: {", ".join(CHECKS)}).')
        if name not in CAN_OVERRIDE:
            raise rc.ReelError(f'--override {name}: this check cannot be accepted with a reason, it must '
                               f'really pass (only {", ".join(CAN_OVERRIDE)} can).')
        if len(reason) < MIN_REASON:
            raise rc.ReelError(f'--override {name}: write the reason (at least {MIN_REASON} characters).')
        found[name] = reason
    return found


def apply_overrides(results, overrides):
    """A failed check with a written reason counts as passed; the reason stays in the result.
    Only black, frozen, silence and length can be accepted this way, whoever asks (the command line
    or the program itself; second review round, 2026-11-11)."""
    forbidden = sorted(set(overrides) - set(CAN_OVERRIDE))
    if forbidden:
        raise rc.ReelError(f'{", ".join(forbidden)} cannot be accepted with a reason: it must really pass.')
    final = []
    for item in results:
        item = dict(item)
        if not item['ok'] and item['name'] in overrides:
            item.update(ok=True, override=overrides[item['name']])
        final.append(item)
    return final


def stamp():
    """The time now, as a folder name (year month day - hour minute second - microseconds)."""
    return datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')


def deliver(reel, passed):
    """Move the three candidate files to their place in one step (see the header). Returns the folder."""
    reel = Path(reel)
    work = rc.work_dir(reel)
    candidate = work / 'candidate'
    if not passed:
        target = work / 'failed' / stamp()
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(candidate, target)
        return target
    new = reel / '.delivery-new'
    shutil.rmtree(new, ignore_errors=True)
    shutil.move(str(candidate), str(new))          # a rename on one disk; a copy across two
    final = reel / 'delivery'
    if final.exists():
        old = reel / f'.old-{stamp()}'
        try:
            os.replace(final, old)                 # one rename in the reel folder: refused while open
        except PermissionError:
            ready = work / 'ready'
            shutil.rmtree(ready, ignore_errors=True)
            shutil.move(str(new), str(ready))
            # the pass is saved, so running again delivers these files (ship review 2026-11-11)
            saved = rc.read_json(work / 'qa.json') if (work / 'qa.json').is_file() else {}
            rc.write_json(work / 'qa.json', dict(saved, passed=True, files='work/ready'))
            raise rc.ReelError('the old rough cut is open somewhere (a video player?): close it and run '
                               'qa_check.py again. The new files passed every check and wait in the '
                               'working folder.') from None
        (work / 'old').mkdir(parents=True, exist_ok=True)
        shutil.move(str(old), str(work / 'old' / old.name.removeprefix('.old-')))
    os.replace(new, final)
    return final


def delivered_after_lock(reel):
    """The files that passed every check but waited in <work>/ready/ (the old delivery was open in
    a player) are delivered now, without checking them again. Only when <work>/qa.json says they
    passed and are in work/ready: anything else in that folder is never delivered."""
    work = rc.work_dir(reel)
    saved = rc.read_json(work / 'qa.json') if (work / 'qa.json').is_file() else {}
    if not (saved.get('passed') is True and saved.get('files') == 'work/ready'
            and (work / 'ready' / 'rough-cut.mp4').is_file()):
        return False
    os.replace(work / 'ready', work / 'candidate')
    where = deliver(reel, True)
    rc.write_json(work / 'qa.json', dict(saved, files=rc.shown(where, reel)))
    return True


def check(reel, brand=None, fonts=None, overrides=None, say=print):
    """Every check on <work>/candidate/, then delivery. Returns (passed, results)."""
    reel = Path(reel)
    work = rc.work_dir(reel)
    candidate = work / 'candidate'
    if not (candidate / 'rough-cut.mp4').is_file():
        if delivered_after_lock(reel):
            return True, rc.read_json(work / 'qa.json').get('results', [])
        raise rc.ReelError('nothing to check: run render_roughcut.py first.')
    rushes = rc.read_json(work / 'rushes.json')
    edl = rc.read_json(reel / 'edl.json')
    cuts = rc.read_json(work / 'cuts.json')
    if brand is None or not fonts:                             # read from the client's look,
        slug = rushes.get('client', '')                        # after checking it is a real client name
        brand = brand if brand is not None else rc.read_json(rc.look_dir(slug) / 'brand.json')
        fonts = fonts or rc.fonts_dir(slug)
    fonts = Path(fonts)
    expected = cuts['frames'] / rc.FPS
    results = []
    facts = []
    for name in ('rough-cut.mp4', 'rough-cut-clean.mp4'):
        info = rc.probe(candidate / name)
        facts.append((info['width'], info['height'], info['fps'], rc.frame_count(candidate / name)))
    results.append(check_size(facts, cuts['frames']))
    results.append(check_length(expected, edl.get('target_s')))
    say('Measuring black, frozen, silence and loudness...')
    found = measure(candidate / 'rough-cut-clean.mp4', expected)
    results.append(check_black(found['black']))
    results.append(check_frozen(found['frozen'], cuts.get('stills', [])))
    results.append(check_loudness(found['integrated'], has_voice=bool(cuts.get('talking'))))
    results.append(check_silence(found['silences'], cuts.get('talking', [])))
    allowed = {ps for entries in rr.font_names(fonts).values() for _, ps, _ in entries}
    log = (work / 'render.log').read_text(encoding='utf-8', errors='replace') if (work / 'render.log').is_file() else ''
    results.append(check_font(log, allowed, has_text=bool(cuts.get('events'))))
    say('Measuring where the text lands...')
    boxes, moments = text_boxes(work, cuts, expected)
    results.append(check_safe_zone(boxes, rc.safe_zone(brand), expected=moments))
    results.append(check_srt(candidate / 'captions.srt'))
    def read(path):
        # a text file the render made, or None when it is not there
        return path.read_text(encoding='utf-8', errors='replace') if path.is_file() else None
    results.append(check_punctuation(read(work / 'captions.ass'), read(candidate / 'captions.srt'),
                                     cuts.get('punctuation', 'remove')))
    cut_check_picture(work, cuts, candidate / 'rough-cut-clean.mp4')
    results = apply_overrides(results, overrides or {})
    passed = all(r['ok'] for r in results)
    where = deliver(reel, passed)
    rc.write_json(work / 'qa.json', {'passed': passed, 'checked_at': datetime.datetime.now().isoformat(timespec='seconds'),
                                     'results': results, 'overrides': overrides or {},
                                     'files': rc.shown(where, reel)})
    return passed, results


def main(argv):
    """The command line: checks one reel folder, prints PASS/FAIL per check, delivers or not."""
    rc.utf8_output()
    if not argv:
        print('Usage: qa_check.py <client> <reel name> [--overrides]   (or <reel folder> [--override check="reason"] ...)')
        return 2
    words = [w for w in argv if not w.startswith('--')]
    plain = 2 if len(words) >= 2 and not argv[1].startswith('--') and rc.REEL_NAME.fullmatch(argv[1]) else 1
    texts, rest, from_file = [], argv[plain:], False
    while rest:
        if rest[0] == '--override' and len(rest) > 1:
            texts.append(rest[1])
            rest = rest[2:]
        elif rest[0] == '--overrides':                 # the reasons Claude wrote in overrides.json
            from_file, rest = True, rest[1:]
        else:
            print(f'Unknown option: {rest[0]}')
            return 2
    try:
        reel = rc.reel_from_args(argv[:plain])
        if from_file:
            saved = rc.read_json(rc.work_dir(reel) / 'overrides.json')
            if not isinstance(saved, dict):
                raise rc.ReelError('overrides.json must be {"<check>": "<reason>"}.')
            texts += [f'{name}={reason}' for name, reason in saved.items()]
        passed, results = check(reel, overrides=parse_overrides(texts))
    except rc.ReelError as problem:
        print(f'Stopped: {problem}')
        return 1
    for item in results:
        mark = 'PASS' if item['ok'] else 'FAIL'
        extra = f' (override: {item["override"]})' if item.get('override') else ''
        print(f'{mark} {item["name"]}: {item["detail"]}{extra}')
    print(f'DELIVERED: {Path(reel) / "delivery"}' if passed
          else f'NOT DELIVERED: files kept in {rc.work_dir(reel) / "failed"}')
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
