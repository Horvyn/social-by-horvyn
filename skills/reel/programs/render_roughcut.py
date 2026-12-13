"""render_roughcut.py: turns an approved cut plan into the reel's files (stage 3, step 4 of /reel).

How to run it (with the kit's own Python; PowerShell or zsh alike; the path in quotes):
    <kit python> render_roughcut.py "<reels>/<client>/<reel folder>"

What it reads (nothing else):
  <reel>/edl.json                the approved cut plan (written by Claude, approved before rendering)
  <work>/rushes.json             the facts and words of each rush (analyze_rushes.py); <work> is the
                                 reel's working folder in the kit, <kit>/work/<client>/<reel folder>
  <kit>/looks/<client>/brand.json and fonts/   the client's reel look
  <reels>/<client>/inbox/        the rushes

What it does, in plain words:
  1. CHECKS the plan (validate_edl): every piece, cover, word and text line must make sense; and
     the client's look must be complete (colours, fonts, the "captions" block, the font files).
     Anything wrong: it stops and says what, before touching any video.
  2. ROUNDS every cut to a whole frame (30 a second) first; all later times come from those frames,
     so cuts and subtitles never drift apart (OV-E4).
  3. CUTS each piece from its rush, fitted to 1080 x 1920 (fill, then keep the middle; E3). A
     "cover" (a silent shot shown over part of a talking piece) replaces the picture only; the
     voice carries on. A silent shot, or a rush with no sound, gets silence. Pieces are joined.
  4. LEVELS the voice to -14 LUFS (Instagram's loudness), in two passes so it lands on target.
     With a "speed" in the plan (1.1 = 10 % faster, stage 6), the voice is then sped up once,
     keeping its pitch (atempo), and the picture is sped up to the same pace.
  5. WRITES the text: the spoken words (or Claude's corrected words, OV-E3) and the text lines of
     the plan, with no "," or "." ending a sentence (stage 6: they were deleted by hand; "2,99 EUR"
     and "@my.shop.name" stay), in the client's fonts, colours and animation, inside the safe
     zone, at most 2 lines of about 26 characters (titles: 3), each line MEASURED with the client's font so it really fits
     the screen; text that cannot fit shrinks, down to 60 % (E6).
  6. MAKES both videos in ONE ffmpeg run from the same pictures (OV-E12): rough-cut.mp4 (text drawn
     on) and rough-cut-clean.mp4 (no text), plus captions.srt (the words, for CapCut). Every time in
     the plan is "plan time" (the reel at normal speed), except "target_s", which is the length of
     the final, sped-up reel (qa_check compares it with that); at another speed they are all converted to
     the final reel's time once, in to_final_time(), and the text, captions.srt and cuts.json all
     read that one converted list, so they can never disagree.
ffmpeg runs from inside <work>/ with short plain file names, so no folder name (spaces,
apostrophes, drive letters) can break it (OV-E5).

The three files go to <work>/candidate/. They become the reel's real files only after
qa_check.py passes every check (CEO-1). <work>/render.log keeps ffmpeg's messages (font choices).

Plan: docs/designs/stage-3-rough-cut.md (step 4; eng review E3, E4, E6, E10, OV-E3 to OV-E13);
stage 6 (punctuation, speed): the stage 6 plan in docs/designs/.
"""
import json
import itertools
import math
import os
import re
import shutil
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reel_common as rc  # noqa: E402

LINE_CHARS = 26                       # E6: about 26 characters a line
MAX_LINES = {'body': 2, 'title': 3}
SUB_GAP_S = 0.5                       # a pause longer than this starts a new subtitle
SUB_HOLD_S = 0.15                     # a subtitle stays this much after its last word
SUB_MIN_S = 0.5
TYPE_STEP_MAX_S = 0.05                # "type" animation: at most 0.05 s per letter
STYLES = ('title', 'body')
POSITIONS = {'top': 8, 'middle': 5, 'bottom': 2}       # ASS alignment numbers (centred)
ANIMATIONS = ('none', 'fade', 'pop', 'type')
LOUDNESS = 'I=-14:TP=-1.5:LRA=11'      # -14 LUFS: must match qa_check.LOUDNESS_TARGET
MEASURED = re.compile(r'^-?\d+(\.\d+)?$')  # a plain number, as loudnorm prints it
HEX = re.compile(r'^#[0-9A-Fa-f]{6}$')
OUTPUTS = ('rough-cut.mp4', 'rough-cut-clean.mp4', 'captions.srt')
# What a client's rules may say about sentence marks on screen (CC119): "remove" takes off every ","
# "." and "..." that ends a sentence (and the 10th check then refuses any left); "keep" shows the
# text as written. A client with no rule keeps them: removing them was one person's habit.
PUNCTUATION = ('keep', 'remove')
# Stage 6: the speeds a reel may have (1.0 = normal, unless the client's rules or the plan say
# otherwise; CC119: no one's habit is applied to another client). Only speeds measured to keep
# every cut on its exact frame are allowed: at 1.2 some cuts landed one frame off (/review 2026-11-30).
SPEEDS = (1.0, 1.1, 1.25)
# The marks that are never shown on screen (stage 6: they were being deleted by hand), in this order:
#   - two or more marks in a row ("...", ",,", ".,"): never part of a number or an address;
#   - the one-character ellipsis "…": never part of a number or an address either;
#   - a single "," or "." NOT followed by a letter or a digit: it ends a sentence or a pause;
#   - a single "," or "." stuck to the START of a word (".Bonjour"), but not one starting a number
#     (".5 kg");
#   - a comma squeezed between a letter or digit and a letter ("Bonjour,ça", "2,mais").
# So "2,99", "1.5", "@my.shop.name" and "my-shop.fr" keep theirs. ([^\W_] means "a letter or
# a digit", in any language; [^\W\d_] means "a letter".)
SENTENCE_MARK = re.compile(r'[,.…]{2,}|…|[,.](?![^\W_])|(?<![^\W_])[,.](?=[^\W\d_])|(?<=[^\W_]),(?=[^\W\d_])')


# --- 1. checks ---------------------------------------------------------------------------------

def is_number(value):
    """True for a real, finite number of seconds. Not true/false (Python counts them as 1 and 0) and
    not NaN or infinity (the JSON reader accepts them; found in the review of 2026-11-11)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def changed_rushes(edl, rushes, inbox):
    """Rushes of the plan whose file in the inbox is missing or has changed since the analysis (its
    size differs): a new clip with the same name would be cut with the old plan's times and pass
    every check (ship review 2026-11-11)."""
    used = {p.get('rush') for p in edl.get('pieces') or [] if isinstance(p, dict)}
    used |= {c.get('rush') for p in edl.get('pieces') or [] if isinstance(p, dict)
             for c in (p.get('covers') or []) if isinstance(c, dict)}
    problems = []
    for rush in rushes.get('rushes', []):
        if rush['file'] not in used or 'size' not in rush:
            continue
        path = Path(inbox) / rush['file']
        if not path.is_file():
            problems.append(f'rush "{rush["file"]}" is no longer in the inbox: put it back.')
        elif path.stat().st_size != rush['size']:
            problems.append(f'rush "{rush["file"]}" has changed since the analysis: run analyze_rushes.py again.')
    return problems


def validate_edl(edl, rushes):
    """Every problem in the cut plan, in plain words (empty list = fine). Nothing is rendered
    while this list is not empty."""
    errors = []
    if not isinstance(edl, dict) or edl.get('version') != 1:
        return ['edl.json: "version" must be 1.']
    by_name = {r['file']: r for r in rushes.get('rushes', [])}
    pieces = edl.get('pieces')
    if not isinstance(pieces, list) or not pieces:
        return ['edl.json: "pieces" must list at least one piece.']
    if edl.get('target_s') is not None and not is_number(edl.get('target_s')):
        errors.append('edl.json: "target_s" must be a number of seconds (or left out).')
    if 'speed' in edl and not (is_number(edl['speed']) and edl['speed'] in SPEEDS):
        errors.append(f'edl.json: "speed" must be one of {", ".join(f"{s:g}" for s in SPEEDS)} '
                      '(1 = normal), or left out.')
    reel_s = 0.0
    for n, piece in enumerate(pieces, 1):
        where = f'piece {n}'
        if not isinstance(piece, dict):
            errors.append(f'{where}: must be an object with "rush", "in", "out" and "sound".')
            continue
        if not isinstance(piece.get('rush'), str) or Path(piece['rush']).name != piece['rush']:
            errors.append(f'{where}: rush "{piece.get("rush")}" must be a file name in the inbox, with no folder.')
            continue
        source = by_name.get(piece.get('rush'))
        if source is None:
            errors.append(f'{where}: rush "{piece.get("rush")}" is not in work/rushes.json.')
            continue
        start, end = piece.get('in'), piece.get('out')
        if not all(is_number(v) for v in (start, end)):
            errors.append(f'{where}: "in" and "out" must be numbers of seconds.')
            continue
        if rc.to_frame(end) <= rc.to_frame(start):
            errors.append(f'{where}: ends before it starts (or is shorter than one frame).')
            continue
        if start < 0 or end > source['duration'] + 0.02:
            errors.append(f'{where}: longer than the rush ({source["duration"]:.2f} s).')
        if not isinstance(piece.get('sound'), bool):
            errors.append(f'{where}: "sound" must be true or false.')
        elif piece['sound'] and not source.get('has_audio'):
            errors.append(f'{where}: "sound" is true but {source["file"]} has no sound track.')
        if 'still' in piece and not isinstance(piece['still'], bool):
            errors.append(f'{where}: "still" must be true or false.')
        # zoom: 1 (none) to 2.5; focus: [x, y], each from 0 (left/top) to 1 (right/bottom)
        zoom = piece.get('zoom', 1.0)
        if not is_number(zoom) or not 1.0 <= zoom <= 2.5:
            errors.append(f'{where}: "zoom" must be a number from 1 (no zoom) to 2.5.')
        focus = piece.get('focus', [0.5, 0.5])
        if not (isinstance(focus, list) and len(focus) == 2
                and all(is_number(v) and 0 <= v <= 1 for v in focus)):
            errors.append(f'{where}: "focus" must be [x, y], each from 0 to 1 (0.5 = the middle).')
        length = (rc.to_frame(end) - rc.to_frame(start)) / rc.FPS
        if not isinstance(piece.get('covers') or [], list):
            errors.append(f'{where}: "covers" must be a list.')
            continue
        if not isinstance(piece.get('words') or [], list):
            errors.append(f'{where}: corrected "words" must be a list.')
            continue
        for k, cover in enumerate(piece.get('covers') or [], 1):
            label = f'{where}, cover {k}'
            if not isinstance(cover, dict):
                errors.append(f'{label}: must be an object with "rush", "in", "out" and "at".')
                continue
            name = cover.get('rush')
            shot = by_name.get(name) if isinstance(name, str) and Path(name).name == name else None
            if shot is None:
                errors.append(f'{label}: rush "{cover.get("rush")}" is not in work/rushes.json.')
                continue
            if not all(is_number(cover.get(x)) for x in ('in', 'out', 'at')):
                errors.append(f'{label}: "in", "out" and "at" must be numbers of seconds.')
                continue
            if rc.to_frame(cover['out']) <= rc.to_frame(cover['in']) or cover['in'] < 0 \
                    or cover['out'] > shot['duration'] + 0.02:
                errors.append(f'{label}: its "in"/"out" do not fit its rush.')
            elif cover['at'] < 0 or cover['at'] + (cover['out'] - cover['in']) > length + 0.001:
                errors.append(f'{label}: must start and end inside its piece (piece is {length:.2f} s).')
        for word in piece.get('words') or []:
            if not (isinstance(word, dict) and str(word.get('w', '')).strip()
                    and is_number(word.get('start')) and is_number(word.get('end'))):
                errors.append(f'{where}: every corrected word needs "w", "start" and "end".')
                break
            if word['start'] < start - 0.001 or word['end'] > end + 0.001 or word['end'] < word['start']:
                errors.append(f'{where}: corrected word "{word["w"]}" is not inside the piece ({start}-{end} s).')
                break
        reel_s += length
    if not isinstance(edl.get('texts') or [], list):
        return errors + ['edl.json: "texts" must be a list.']
    for n, text in enumerate(edl.get('texts') or [], 1):
        where = f'text {n}'
        if not isinstance(text, dict):
            errors.append(f'{where}: must be an object with "text", "start", "end" and "style".')
            continue
        if text.get('style') not in STYLES:
            errors.append(f'{where}: "style" must be "title" or "body".')
            continue
        shown = clean_text(text.get('text', ''))           # what will really be on screen
        if not shown:
            errors.append(f'{where}: empty text.')
            continue
        if not all(is_number(text.get(x)) for x in ('start', 'end')) or text['end'] <= text['start']:
            errors.append(f'{where}: ends before it starts.')
            continue
        if text['end'] > reel_s + 0.001:
            errors.append(f'{where}: ends after the reel ({reel_s:.2f} s).')
        if wrap(shown, LINE_CHARS, MAX_LINES[text['style']])[0] is None:
            errors.append(f'{where}: too long for {MAX_LINES[text["style"]]} lines of about {LINE_CHARS} '
                          'characters: shorten it or split it in two.')
    return errors


def font_names(fonts_dir):
    """{family name: [(weight, PostScript name, file)]} for every font file in a client's fonts
    folder, read with fontTools. A family is listed under its "family" name only (name 1): that is
    the name libass finds. The "typographic family" (name 16) is not: for one client, Poppins-Black.ttf
    (family "Poppins Black", typographic family "Poppins") asked as "Poppins" came out in Arial."""
    from fontTools.ttLib import TTFont
    found = {}
    for path in sorted(Path(fonts_dir).glob('*')) if Path(fonts_dir).is_dir() else []:
        if path.suffix.lower() not in ('.ttf', '.otf'):
            continue
        font = TTFont(str(path), lazy=True)
        names = font['name']
        weight = font['OS/2'].usWeightClass if 'OS/2' in font else 400
        postscript = str(names.getDebugName(6) or '')
        family = names.getDebugName(1)
        if family:
            found.setdefault(str(family), []).append((weight, postscript, path.name))
        font.close()
    return found


def style_errors(brand, fonts_dir):
    """Everything missing from the client's look (empty list = complete)."""
    errors = []
    colors = brand.get('colors') or {}
    if not any(HEX.match(str(v or '')) for v in colors.values()):
        errors.append('brand.json: "colors" has no colour yet.')
    fonts = brand.get('fonts') or {}
    if not any(fonts.get(k) for k in ('heading', 'body')):
        errors.append('brand.json: "fonts" has no font yet.')
    captions = brand.get('captions')
    if not isinstance(captions, dict):
        return errors + ['brand.json: the "captions" block (title and body text style) is missing.']
    try:
        available = font_names(fonts_dir)
    except ImportError:
        # without the font tool the font files cannot be read, but every typed value is still checked
        available = None
        errors.append('the font tool (fontTools) is missing: run /reel, its tool check gives the line.')
    for style in STYLES:
        block = captions.get(style)
        if not isinstance(block, dict):
            errors.append(f'brand.json: captions.{style} is missing.')
            continue
        for key, ok in (('font', lambda v: bool(str(v or '').strip())),
                        ('size', lambda v: is_number(v) and 20 <= v <= 200),
                        ('color', lambda v: bool(HEX.match(str(v or '')))),
                        ('position', lambda v: v in POSITIONS),
                        ('animation', lambda v: v in ANIMATIONS)):
            if not ok(block.get(key)):
                errors.append(f'brand.json: captions.{style}.{key} is missing or not valid.')
        # optional values: when typed, they must be usable (ship review 2026-11-11: "bold" or "3px"
        # crashed with a raw error, "black" gave a wrong colour)
        for key, ok, meaning in (('weight', lambda v: is_number(v) and 100 <= v <= 1000, 'a number from 100 to 1000'),
                                 ('outline', lambda v: is_number(v) and 0 <= v <= 20, 'a number from 0 to 20'),
                                 ('shadow', lambda v: is_number(v) and 0 <= v <= 20, 'a number from 0 to 20'),
                                 ('outline_color', lambda v: bool(HEX.match(str(v))), 'a colour like #1A1A1A'),
                                 ('words', lambda v: is_number(v) and v == int(v) and 1 <= v <= 30, 'a whole number of words')):
            if key in block and block[key] is not None and not ok(block[key]):
                errors.append(f'brand.json: captions.{style}.{key} must be {meaning}.')
        family = str(block.get('font') or '')
        bold = (block.get('weight') if is_number(block.get('weight')) else 400) >= 600
        if available is None:
            continue
        files = available.get(family, [])
        if family and not any((w >= 600) == bold for w, _, _ in files):
            kind = 'bold' if bold else 'regular'
            errors.append(f'font "{family}" ({kind}) has no file in {Path(fonts_dir).as_posix()} '
                          '(add the .ttf; free Google fonts can be downloaded).')
    return errors


def rule_errors(rules):
    """What is wrong in the reel part of a client's rules, in plain words ([] when nothing)."""
    errors = []
    if 'punctuation' in rules and rules['punctuation'] not in PUNCTUATION:
        errors.append(f'rules.json: "punctuation" must be "keep" or "remove", not {rules["punctuation"]!r}.')
    if 'speed' in rules and not (is_number(rules['speed']) and rules['speed'] in SPEEDS):
        errors.append(f'rules.json: "speed" must be one of {", ".join(f"{s:g}" for s in SPEEDS)}.')
    return errors


def as_shown(text, punctuation='remove'):
    """The text as it will be on screen for this client: cleaned (clean_text) when its rule is
    "remove", otherwise as written, with only extra spaces taken out."""
    if punctuation == 'remove':
        return clean_text(text)
    return ' '.join(unicodedata.normalize('NFC', str(text)).split())


def clean_text(text):
    """The text as it is shown on screen: every "," "." and "..." that ends a sentence or a pause is
    removed (SENTENCE_MARK), "?" "!" and emoji stay, and no double space is left behind.
    "Bonjour, ça va." -> "Bonjour ça va"; "2,99 EUR" stays "2,99 EUR" (stage 6, item 1)."""
    # accents can be stored as one character or as a letter plus a separate accent (Mac file names,
    # pasted text): both are put in the one-character form first, so they are cleaned the same way
    text = unicodedata.normalize('NFC', str(text))

    def removed(mark):
        # a mark with a letter or digit right after it sat between two words or numbers ("Hmm...oui",
        # "Bonjour,ça", "2...5"): it becomes a space, so they never stick together; any other mark goes
        after = text[mark.end():mark.end() + 1]
        return ' ' if after.isalnum() else ''
    return ' '.join(SENTENCE_MARK.sub(removed, text).split())


def has_sentence_marks(text):
    """True when a text still has a mark clean_text() would remove (used by qa_check's 10th check,
    so the cleaning and the check can never follow different rules)."""
    return bool(SENTENCE_MARK.search(unicodedata.normalize('NFC', str(text))))


def speed_of(edl):
    """The reel's speed: 1.1 = 10 % faster. A plan without "speed" plays at normal speed (1.0), so
    plans written before stage 6 render exactly as before."""
    return float(edl.get('speed', 1.0))


# --- 2. timing ---------------------------------------------------------------------------------

def timeline(edl):
    """Each piece with its place on the reel, in whole frames (OV-E4)."""
    line, start = [], 0
    for piece in edl['pieces']:
        in_f, out_f = rc.to_frame(piece['in']), rc.to_frame(piece['out'])
        covers = []
        for cover in piece.get('covers') or []:
            c_in = rc.to_frame(cover['in'])
            frames = rc.to_frame(cover['out']) - c_in
            at = rc.to_frame(cover['at'])
            covers.append({**cover, 'in_frame': c_in, 'frames': frames, 'at_frame': at})
        line.append({**piece, 'in_frame': in_f, 'frames': out_f - in_f, 'start_frame': start, 'covers': covers})
        start += out_f - in_f
    return line


def total_frames(line):
    """How many pictures the whole reel has (the sum of every piece)."""
    return sum(p['frames'] for p in line)


def cut_frames(line):
    """Every frame where the picture changes: joins between pieces, and each cover's start and end."""
    cuts = set()
    for piece in line:
        if piece['start_frame']:
            cuts.add(piece['start_frame'])
        for cover in piece['covers']:
            cuts.add(piece['start_frame'] + cover['at_frame'])
            cuts.add(piece['start_frame'] + cover['at_frame'] + cover['frames'])
    end = total_frames(line)
    return sorted(c for c in cuts if 0 < c < end)


# --- 5. text -----------------------------------------------------------------------------------

STANDALONE = ('?', '!', ':', ';', '»')        # French: a space before, but never alone on a line


def tokens(text):
    """The words of a text for line breaking. A "?" "!" ":" ";" written apart ("QUOI ?") stays
    with the word before it, so it can never end up alone on the next line."""
    found = []
    for word in str(text).split():
        if found and word in STANDALONE:
            found[-1] = f'{found[-1]} {word}'
        else:
            found.append(word)
    return found


def wrap(text, chars, max_lines):
    """Break text between words into lines of about `chars` characters.
    Returns (lines, shrink factor): factor below 1 when one word is longer than a line;
    (None, 1.0) when it needs more than `max_lines` lines."""
    words = tokens(text)
    lines, current = [], ''
    for word in words:
        if current and len(current) + 1 + len(word) > chars:
            lines.append(current)
            current = word
        else:
            current = f'{current} {word}'.strip()
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        return None, 1.0
    longest = max((len(line) for line in lines), default=0)
    return lines, (round(chars / longest, 2) if longest > chars else 1.0)


SHRINK_STEPS = [round(1.0 - 0.05 * n, 2) for n in range(9)]        # 1.0 down to 0.6


def balance(words, count, measure, max_width, chars):
    """The same words on `count` lines, as even as possible: of every way to break them that fits,
    the one whose longest line is shortest. So never "C'est un fruit qui est" / "fort" but
    "C'est un fruit" / "qui est fort" (found on a first real client rush). None if nothing fits."""
    if count < 2 or len(words) < count:
        return None
    best, best_key = None, None
    for cuts in itertools.combinations(range(1, len(words)), count - 1):
        edges = (0, *cuts, len(words))
        lines = [' '.join(words[a:b]) for a, b in zip(edges, edges[1:])]
        widths = [measure(line) for line in lines]
        if any(w > max_width for w in widths) or any(len(line) > chars for line in lines):
            continue
        key = (max(widths), -min(widths))
        if best_key is None or key < best_key:
            best, best_key = lines, key
    return best


def wrap_to_width(text, max_lines, measure, max_width, chars=LINE_CHARS):
    """Break text into at most `max_lines` lines that really fit `max_width` pixels, measured with
    the client's font (`measure(text)` = width in pixels at full size), and at most about `chars`
    letters a line. When a word cannot fit, the whole text shrinks (down to 60 %).
    Returns (lines, shrink factor), or (None, 1.0) when it needs more lines than allowed."""
    words = tokens(text)
    for scale in SHRINK_STEPS:
        lines, current = [], ''
        for word in words:
            candidate = f'{current} {word}'.strip()
            if not current or (measure(candidate) * scale <= max_width and len(candidate) <= chars):
                current = candidate
                continue
            lines.append(current)
            current = word
        if current:
            lines.append(current)
        fits = all(measure(line) * scale <= max_width for line in lines)
        if fits and len(lines) <= max_lines:
            return balance(words, len(lines), measure, max_width / scale, chars) or lines, scale
        if fits:                                     # too many lines: shrinking will not reduce them
            return None, 1.0
    return None, 1.0


def font_measure(block, fonts_dir):
    """A function giving the width in pixels of a text in one captions style (its font file, size,
    outline and shadow), read from the font file with fontTools. Font size follows libass: the
    size is the font's full height (usWinAscent + usWinDescent)."""
    from fontTools.ttLib import TTFont
    bold = int(block.get('weight') or 400) >= 600
    files = font_names(fonts_dir).get(str(block['font']), [])
    chosen = next((f for w, _, f in files if (w >= 600) == bold), None) or (files[0][2] if files else None)
    if chosen is None:
        raise rc.ReelError(f'no font file for "{block["font"]}" in {fonts_dir}.')
    font = TTFont(str(Path(fonts_dir) / chosen))
    cmap, metrics = font.getBestCmap(), font['hmtx'].metrics
    height = font['OS/2'].usWinAscent + font['OS/2'].usWinDescent
    factor = float(block['size']) / height
    fallback = metrics.get('.notdef', (height // 2, 0))[0]
    extra = 2 * float(block.get('outline') or 0) + float(block.get('shadow') or 0)

    def measure(text):
        return sum(metrics.get(cmap.get(ord(c)), (fallback, 0))[0] for c in str(text)) * factor + extra
    return measure


def text_width(zone):
    """The width text may use: the screen minus the side margins of style_line() and a small safety."""
    side = max(zone['side'], zone['right_column']) + 20
    return rc.WIDTH - 2 * side - 8


# Glued to the word before. "?", "!", ";" and ":" keep their space (French typography: "envie ?").
GLUE = ("'", '’', '-', ',', '.', '…', ')')


def join_words(words):
    """Words -> one line of text. The speech tool splits French words ("Qu" "'est" "-ce",
    "Saint" "-Gilles."): a piece starting with an apostrophe, a hyphen, a comma or a full stop is
    glued to the word before it, without a space."""
    text = ''
    for word in words:
        word = str(word).strip()
        if not word:
            continue
        text = text + word if (text and word.startswith(GLUE)) else f'{text} {word}'.strip()
    return text


def piece_words(piece, rushes_by_name):
    """The words of a talking piece in its rush's time: Claude's corrected words if the plan has
    them (OV-E3), else the transcript's words that fall inside the piece."""
    if piece.get('words'):
        return [w for w in piece['words'] if str(w.get('w', '')).strip()]
    source = rushes_by_name[piece['rush']]
    start, end = rc.frame_time(piece['in_frame']), rc.frame_time(piece['in_frame'] + piece['frames'])
    return [w for w in source.get('words') or [] if w['start'] >= start - 0.02 and w['end'] <= end + 0.02]


def ends_a_subtitle(group, max_words):
    """True when the words gathered so far should close this subtitle: a sentence ends, a comma
    comes after at least 3 words (a natural pause, the way the clients' own reels cut), or the
    client's word limit (`captions.body.words` in brand.json) is reached. At the limit, a small
    word ("de", "la", "le", 3 letters or fewer) never ends a subtitle: up to 2 more words are let in
    so it stays with the word it belongs to (found on a first real client rush: "tellement de")."""
    words = join_words(w['w'] for w in group).split()   # whole words: "n" + "'ont" is one word
    last = words[-1]
    if last.endswith(('.', '…', '?', '!')):
        return True
    if last.endswith(',') and len(words) >= 3:
        return True
    if not max_words or len(words) < max_words:
        return False
    small = len(last.strip("'’-")) <= 3
    return not small or len(words) >= max_words + 2


def glued(word):
    """True for a piece the speech tool wrote apart that belongs to the word before it: a lone
    "?" "!" "," "." or a piece starting with an apostrophe or hyphen ("'est", "-là"). It never
    starts a new subtitle (found on a first real client rush: a "?" alone on screen)."""
    text = str(word['w']).strip()
    return text in STANDALONE or text in (',', '.', '…') or text.startswith(("'", '’', '-'))


def subtitle_events(edl, rushes, line, fit=None, max_words=None, punctuation='remove'):
    """All the text of the reel, in reel time: the spoken words of talking pieces (grouped into
    subtitles of at most 2 lines, cut at sentence ends, commas and the client's word limit) and the
    plan's text lines. `fit(text, style)` breaks a text into lines (by real width in render(); by
    letter count when not given). `punctuation` is the client's rule (as_shown)."""
    fit = fit or (lambda text, style: wrap(text, LINE_CHARS, MAX_LINES[style]))
    by_name = {r['file']: r for r in rushes['rushes']}
    events = []
    for piece in line:
        if not piece.get('sound'):
            continue
        offset = rc.frame_time(piece['start_frame']) - rc.frame_time(piece['in_frame'])
        piece_end = rc.frame_time(piece['start_frame'] + piece['frames'])
        group = []
        for word in piece_words(piece, by_name) + [None]:
            if word is not None and group:
                gap = word['start'] - group[-1]['end']
                lines, _ = fit(as_shown(join_words(w['w'] for w in group + [word]), punctuation), 'body')
                if lines is not None and (glued(word) or (gap <= SUB_GAP_S
                                                          and not ends_a_subtitle(group, max_words))):
                    group.append(word)
                    continue
            # the words decide where a subtitle ends (with their punctuation); the screen shows them
            # cleaned, and the lines are fitted to what is shown
            shown = as_shown(join_words(w['w'] for w in group), punctuation) if group else ''
            if shown:
                lines, scale = fit(shown, 'body')
                if lines is None:                      # one word wider than the screen, even at 60 %
                    raise rc.ReelError(f'the spoken words "{join_words(w["w"] for w in group)}" do not fit '
                                       'the screen: give that piece shorter corrected "words".')
                start = round(group[0]['start'] + offset, 3)
                end = round(min(piece_end, max(group[-1]['end'] + offset + SUB_HOLD_S, start + SUB_MIN_S)), 3)
                if end > start:          # a word at the very edge of a piece leaves no time to show it
                    events.append({'start': start, 'end': end, 'lines': lines, 'style': 'body', 'scale': scale})
            group = [word] if word is not None else []
    for n, event in enumerate(events[:-1]):                     # never two spoken subtitles at once
        event['end'] = min(event['end'], events[n + 1]['start'])
    for text in edl.get('texts') or []:
        lines, scale = fit(as_shown(text['text'], punctuation), text['style'])
        if lines is None:
            raise rc.ReelError(f'text "{text["text"]}" does not fit {MAX_LINES[text["style"]]} lines in this '
                               'font: shorten it or split it in two.')
        events.append({'start': float(text['start']), 'end': float(text['end']), 'lines': lines,
                       'style': text['style'], 'scale': scale})
    return sorted(events, key=lambda e: (e['start'], e['style']))


def ass_colour(hex_colour, alpha='00'):
    """'#RRGGBB' -> ASS colour '&HAABBGGRR' (ASS writes blue, green, red)."""
    h = hex_colour.lstrip('#')
    return f'&H{alpha}{h[4:6]}{h[2:4]}{h[0:2]}'.upper()


def ass_time(seconds):
    """Seconds -> ASS time 'H:MM:SS.cc'."""
    cs = int(round(max(0.0, seconds) * 100))
    return f'{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}'


def style_line(name, block, zone):
    """One ASS style line from a brand.json captions block, with margins inside the safe zone."""
    align = POSITIONS[block['position']]
    side = max(zone['side'], zone['right_column']) + 20          # centred text clears the button column
    if align == 8:
        margin_v = zone['top'] + 20
    elif align == 2:
        margin_v = rc.HEIGHT - zone['bottom_y'] + 20
    else:
        margin_v = 0
    bold = -1 if int(block.get('weight') or 400) >= 600 else 0
    outline_colour = block.get('outline_color') or '#000000'
    return (f"Style: {name},{block['font']},{int(block['size'])},{ass_colour(block['color'])},"
            f"{ass_colour(block['color'])},{ass_colour(outline_colour)},{ass_colour(outline_colour, '80')},"
            f"{bold},0,0,0,100,100,0,0,1,{float(block.get('outline') or 0):g},{float(block.get('shadow') or 0):g},"
            f"{align},{side},{side},{margin_v},1")


def escape(text):
    """Text safe inside an ASS line (no override braces, no line-break codes from the words)."""
    return str(text).replace('\\', '/').replace('{', '(').replace('}', ')')


def dialogue(event, style_name, animation, step_count=None):
    """The ASS lines for one text event, with its animation."""
    lines = [escape(line) for line in event['lines']]
    shrink = '' if event.get('scale', 1.0) >= 1.0 else f'\\fscx{int(event["scale"] * 100)}\\fscy{int(event["scale"] * 100)}'
    full_scale = int(event.get('scale', 1.0) * 100) if event.get('scale', 1.0) < 1.0 else 100
    start, end = event['start'], event['end']
    head = f'Dialogue: 0,{{}},{{}},{style_name},,0,0,0,,'
    if animation == 'type':
        letters = sum(len(line) for line in lines)
        step = min(TYPE_STEP_MAX_S, 0.5 * (end - start) / max(1, letters))
        out = []
        for shown in range(1, letters + 1):
            parts, left = [], shown
            for line in lines:
                if left >= len(line):                  # this line is fully typed
                    parts.append(line)
                elif left >= 0:                        # typing stops here (or at its very start): hide the rest
                    parts.append(line[:left] + '{\\alpha&HFF&}' + line[left:])
                else:                                  # a later line: already hidden by the tag before it
                    parts.append(line)
                left -= len(line)
            text = '\\N'.join(parts)
            # once the hidden part starts, every later line stays hidden: the alpha tag carries on.
            # A line starting exactly where typing stopped gets the tag too (review 2026-11-11: it
            # used to show in full for one step, a flicker on every two-line title).
            t0 = start + (shown - 1) * step
            t1 = end if shown == letters else start + shown * step
            prefix = f'{{{shrink}}}' if shrink else ''
            out.append(head.format(ass_time(t0), ass_time(t1)) + prefix + text)
        return out
    tags = shrink
    if animation == 'fade':
        tags += '\\fad(120,120)'
    elif animation == 'pop':
        small = int(full_scale * 0.7)
        tags += f'\\fscx{small}\\fscy{small}\\t(0,120,\\fscx{full_scale}\\fscy{full_scale})'
    prefix = f'{{{tags}}}' if tags else ''
    return [head.format(ass_time(start), ass_time(end)) + prefix + '\\N'.join(lines)]


def ass_document(events, brand, zone):
    """The whole ASS subtitle file: the client's two styles and every text event."""
    captions = brand['captions']
    out = ['[Script Info]', 'ScriptType: v4.00+', f'PlayResX: {rc.WIDTH}', f'PlayResY: {rc.HEIGHT}',
           'WrapStyle: 2', 'ScaledBorderAndShadow: yes', '', '[V4+ Styles]',
           'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, '
           'Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, '
           'Alignment, MarginL, MarginR, MarginV, Encoding',
           style_line('Title', captions['title'], zone), style_line('Body', captions['body'], zone), '',
           '[Events]', 'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text']
    for event in events:
        name = 'Title' if event['style'] == 'title' else 'Body'
        out += dialogue(event, name, captions[event['style']].get('animation', 'none'))
    return '\n'.join(out) + '\n'


def srt_time(seconds):
    """A time in seconds written the subtitle-file way: 00:00:01,250."""
    ms = int(round(max(0.0, seconds) * 1000))
    return f'{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}'


def srt_document(events):
    """The plain subtitle file for CapCut (UTF-8): every text event, in order."""
    blocks = []
    for n, event in enumerate(sorted(events, key=lambda e: e['start']), 1):
        blocks.append(f"{n}\n{srt_time(event['start'])} --> {srt_time(event['end'])}\n" + '\n'.join(event['lines']))
    return '\n\n'.join(blocks) + ('\n' if blocks else '')


# --- 3, 4, 6. video ----------------------------------------------------------------------------

def hdr_of(rush, inbox):
    """A rush's HDR kind (False for normal video). A rushes.json written before HDR was handled has
    no "hdr" fact: the rush itself is looked at again, so it never renders grey (second review round)."""
    if 'hdr' in rush:
        return rush['hdr']
    return rc.probe(Path(inbox) / rush['file'])['hdr']


def render_piece(n, piece, inbox, work, rushes_by_name):
    """Cut one piece (with its covers) into work/seg_NN.mkv: exactly piece['frames'] frames,
    sound of exactly the same length (its own, or silence)."""
    frames, duration = piece['frames'], piece['frames'] / rc.FPS
    source = rushes_by_name[piece['rush']]
    words = [*rc.local_input(inbox / piece['rush'], '-ss', f"{rc.frame_time(piece['in_frame']):.4f}")]
    # the piece's own punch-in, if the plan gives one (zoom 1 and the middle otherwise)
    # (and an HDR rush's colours converted to normal video, see reel_common.fit_filter)
    fit = rc.fit_filter(piece.get('zoom', 1.0), tuple(piece.get('focus', (0.5, 0.5))),
                        hdr=hdr_of(source, inbox))
    # tpad repeats the last picture if the rush ends a frame early, so the piece always has exactly
    # `frames` pictures (found on a real reel: 471 pictures for 472).
    graph = [f'[0:v]{fit},tpad=stop_mode=clone:stop_duration=1,trim=end_frame={frames},'
             'setpts=PTS-STARTPTS[v0]']
    label = 'v0'
    for k, cover in enumerate(piece['covers'], 1):
        words += rc.local_input(inbox / cover['rush'], '-ss', f"{rc.frame_time(cover['in_frame']):.4f}")
        at, last = cover['at_frame'], cover['at_frame'] + cover['frames'] - 1
        shot_hdr = hdr_of(rushes_by_name[cover['rush']], inbox)
        graph.append(f"[{k}:v]{rc.fit_filter(hdr=shot_hdr)},tpad=stop_mode=clone:stop_duration=1,trim=end_frame={cover['frames']},"
                     f"setpts=PTS-STARTPTS+{at}/({rc.FPS}*TB)[c{k}]")
        graph.append(f"[{label}][c{k}]overlay=eof_action=pass:enable='between(n,{at},{last})'[v{k}]")
        label = f'v{k}'
    audio_input = len(piece['covers']) + 1
    if piece.get('sound') and source.get('has_audio'):
        graph.append(f'[0:a]aresample=48000,aformat=channel_layouts=stereo,atrim=end={duration:.4f},'
                     f'asetpts=PTS-STARTPTS,apad=whole_dur={duration:.4f},'
                     f'afade=t=in:d=0.02,afade=t=out:st={max(0.0, duration - 0.03):.4f}:d=0.03[a]')
    else:
        words += rc.local_input('anullsrc=r=48000:cl=stereo', '-f', 'lavfi')
        graph.append(f'[{audio_input}:a]atrim=end={duration:.4f}[a]')
    out = work / f'seg_{n:02d}.mkv'
    code, _, err = rc.run(rc.ffmpeg(*words, '-filter_complex', ';'.join(graph), '-map', f'[{label}]', '-map', '[a]',
                                    '-frames:v', str(frames), '-r', str(rc.FPS), '-c:v', 'libx264', '-preset', 'fast',
                                    '-crf', '16', '-pix_fmt', 'yuv420p', '-c:a', 'pcm_s16le', str(out)))
    if code != 0:
        raise rc.ReelError(f'piece {n} could not be cut ({rc.last_line(err)}).')
    return out


def to_final_time(events, line, speed):
    """The ONE place where plan time (the reel at normal speed) becomes the final reel's time (CEO
    review D4). Every time is divided by the speed and every frame becomes round(frame / speed).
    Returns (the text events in final time, the cuts.json facts in final time). The burnt-in text,
    captions.srt and cuts.json (which qa_check reads) all come from this, so they always agree.
    At speed 1.0 everything comes back exactly as it was (plans written before stage 6)."""
    def frame(f):
        # a frame number of the plan -> the same moment's frame in the final reel
        return f if speed == 1.0 else round(f / speed)

    def seconds(t):
        # a time of the plan -> the same moment in the final reel
        return t if speed == 1.0 else round(t / speed, 3)

    frames = frame(total_frames(line))
    final = [{**e, 'start': seconds(e['start']), 'end': min(seconds(e['end']), rc.frame_time(frames))}
             for e in events]
    def stretch(piece):
        # a piece of the plan -> where it starts and ends, in seconds of the final reel
        return [rc.frame_time(frame(piece['start_frame'])),
                rc.frame_time(frame(piece['start_frame'] + piece['frames']))]

    cuts = {'fps': rc.FPS, 'frames': frames,
            'cuts': sorted({frame(c) for c in cut_frames(line)} - {0} - {frames}),
            'events': [{'start': e['start'], 'end': e['end'], 'style': e['style']} for e in final],
            'talking': [stretch(p) for p in line if p.get('sound')],
            'stills': [stretch(p) for p in line if p.get('still')]}
    return final, cuts


def final_graph(level, speed, frames):
    """The ffmpeg recipe of the final run: both videos from the same pictures, and the sound.
    At speed 1.0 it is exactly the recipe used before stage 6 (a test compares the two). At another
    speed, in this order: the picture is sped up (setpts), put back to 30 pictures a second (fps),
    cut to exactly `frames` pictures (tpad then trim: the size check wants that exact number), and
    only then gets its text; the voice is levelled first, then sped up once with its pitch kept
    (atempo), and made exactly as long as the picture."""
    if speed == 1.0:
        return (f'[0:v]split=2[t][c];[t]subtitles=captions.ass:fontsdir=fonts[vt];'
                f'[0:a]{level},aresample=48000,asplit=2[a1][a2]')
    length = frames / rc.FPS
    return (f'[0:v]setpts=PTS/{speed:g},fps={rc.FPS},tpad=stop_mode=clone:stop_duration=1,'
            f'trim=end_frame={frames},setpts=PTS-STARTPTS,split=2[t][c];'
            f'[t]subtitles=captions.ass:fontsdir=fonts[vt];'
            f'[0:a]{level},aresample=48000,atempo={speed:g},apad=whole_dur={length:.4f},'
            f'atrim=end={length:.4f},asplit=2[a1][a2]')


def measure_loudness(path):
    """First loudness pass: ffmpeg measures the joined sound. None when there is nothing to level."""
    code, _, err = rc.run(rc.ffmpeg(*rc.local_input(path), '-vn', '-af', f'loudnorm={LOUDNESS}:print_format=json',
                                    '-f', 'null', '-', loglevel='info'))
    if code != 0:
        raise rc.ReelError(f'loudness could not be measured ({rc.last_line(err)}).')
    found = re.findall(r'\{[^{}]*"input_i"[^{}]*\}', err, re.S)
    if not found:
        return None
    data = json.loads(found[-1])                                        # loudnorm's summary comes last
    # every measured value goes into the next ffmpeg command: only plain numbers are accepted
    # (review 2026-11-11, defence in depth: the log can also show text from the video file)
    names = ('input_i', 'input_tp', 'input_lra', 'input_thresh', 'target_offset')
    if not all(MEASURED.fullmatch(str(data.get(name, ''))) for name in names):
        return None
    if float(data['input_i']) < -70:
        return None                                                      # silence: nothing to level
    return data


def render(reel, brand=None, inbox=None, fonts=None, say=print, rules=None):
    """Steps 1-6 of the header for one reel folder. Leaves the three files in <work>/candidate/."""
    reel = Path(reel)
    work = rc.work_dir(reel)
    rushes = rc.read_json(work / 'rushes.json')
    edl = rc.read_json(reel / 'edl.json')
    # an older render's cut list must never be checked against this render (review 2026-11-11)
    (work / 'cuts.json').unlink(missing_ok=True)
    if brand is None or not inbox or not fonts:                # read from the client's look and inbox,
        slug = rushes.get('client', '')                        # after checking it is a real client name
        brand = brand if brand is not None else rc.read_json(rc.look_dir(slug) / 'brand.json')
        inbox = inbox or rc.inbox(slug)
        fonts = fonts or rc.fonts_dir(slug)
    inbox, fonts = Path(inbox), Path(fonts)
    if rules is None:                                          # the client's own rules (CC119)
        rules = rc.reel_rules(rushes.get('client', ''))
    punctuation = rules.get('punctuation', 'keep')
    if 'speed' not in edl and 'speed' in rules:               # the plan says, else the client's rule
        edl = dict(edl, speed=rules['speed'])
    problems = (rule_errors(rules) + validate_edl(edl, rushes) + style_errors(brand, fonts)
                + changed_rushes(edl, rushes, inbox))
    if problems:
        raise rc.ReelError('nothing rendered:\n  - ' + '\n  - '.join(problems))
    by_name = {r['file']: r for r in rushes['rushes']}
    line = timeline(edl)
    candidate = work / 'candidate'
    shutil.rmtree(candidate, ignore_errors=True)
    candidate.mkdir(parents=True)
    say(f'Cutting {len(line)} piece(s)...')
    segments = [render_piece(n, piece, inbox, work, by_name) for n, piece in enumerate(line, 1)]
    (work / 'segments.txt').write_text(''.join(f"file '{s.name}'\n" for s in segments), encoding='utf-8')
    code, _, err = rc.run(rc.ffmpeg(*rc.local_input('segments.txt', '-f', 'concat', '-safe', '0'),
                                    '-c', 'copy', 'aroll.mkv'), cwd=work)
    if code != 0:
        raise rc.ReelError(f'the pieces could not be joined ({rc.last_line(err)}).')
    level = 'anull'
    if any(p.get('sound') for p in line):
        say('Levelling the voice to -14 LUFS...')
        measured = measure_loudness(work / 'aroll.mkv')
        if measured:
            level = (f"loudnorm={LOUDNESS}:measured_I={measured['input_i']}:measured_TP={measured['input_tp']}:"
                     f"measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:"
                     f"offset={measured['target_offset']}:linear=true")
    zone = rc.safe_zone(brand)
    measures = {style: font_measure(brand['captions'][style], fonts) for style in STYLES}
    width = text_width(zone)
    planned = subtitle_events(edl, rushes, line,
                              fit=lambda text, style: wrap_to_width(text, MAX_LINES[style], measures[style], width),
                              max_words=brand['captions']['body'].get('words'), punctuation=punctuation)
    speed = speed_of(edl)
    events, cut_facts = to_final_time(planned, line, speed)       # the one conversion (CEO D4)
    (work / 'captions.ass').write_text(ass_document(events, brand, zone), encoding='utf-8')
    (candidate / 'captions.srt').write_text(srt_document(events), encoding='utf-8')
    shutil.rmtree(work / 'fonts', ignore_errors=True)
    shutil.copytree(fonts, work / 'fonts')
    say('Making both videos...')
    encode = ['-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p', '-r', str(rc.FPS),
              '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-movflags', '+faststart']
    graph = final_graph(level, speed, cut_facts['frames'])
    code, _, err = rc.run(rc.ffmpeg(*rc.local_input('aroll.mkv'), '-filter_complex', graph,
                                    '-map', '[vt]', '-map', '[a1]', *encode, 'candidate/rough-cut.mp4',
                                    '-map', '[c]', '-map', '[a2]', *encode, 'candidate/rough-cut-clean.mp4',
                                    loglevel='verbose'), cwd=work)
    (work / 'render.log').write_text(err, encoding='utf-8')
    if code != 0:
        raise rc.ReelError(f'the videos could not be made ({rc.last_line(err)}); see {work / "render.log"}.')
    rc.write_json(work / 'cuts.json', dict(cut_facts, punctuation=punctuation))
    for segment in segments:
        segment.unlink(missing_ok=True)
    return candidate


def main(argv):
    """The command line: renders one reel folder, or says in plain words why it cannot."""
    rc.utf8_output()
    if len(argv) not in (1, 2):
        print('Usage: render_roughcut.py <client> <reel name>   (or one reel folder)')
        return 2
    try:
        candidate = render(rc.reel_from_args(argv))
    except rc.ReelError as problem:
        print(f'Stopped: {problem}')
        return 1
    print(f'Rendered into {candidate} (not delivered yet: run qa_check.py).')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
