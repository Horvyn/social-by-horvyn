"""get_font.py: puts one free font, in one weight, into a client's fonts folder (S4-F6, branding rule 3).

How to run it (with the kit's own Python, through the reel starter):
    <kit python> get_font.py <client> '<font family>' <weight>
    for example:  get_font.py acme-bakery 'Montserrat' 700

What it does, in plain words:
  The reel draws its words with real font files, one file per font and weight. This finds the font
  in Google Fonts' own public collection (github.com/google/fonts), only among the fonts whose
  licence lets anyone use and share them (the "ofl" and "apache" folders), downloads it from there
  onto this computer, and, when the font is a "variable" one (all weights in one file), makes the
  single weight asked for (fontTools, the same tool the reel uses). The file goes to
  <clients>/<client>/fonts/ with the font's licence text next to it.

  It prints, last, the exact family name the reel look must use for this file (the name the video
  tool looks up; for a heavy weight it is often "<Font> Black" rather than "<Font>").

  A font that is not in the free collection (a paid or custom font) stops with a plain sentence:
  Claude then proposes the closest free font, says so, and the person may give their own file.
"""
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reel_common as rc  # noqa: E402

LISTING = 'https://api.github.com/repos/google/fonts/contents/{folder}/{name}'
FREE_FOLDERS = ('ofl', 'apache')           # licences that let anyone use and share the font
LICENCE_FILES = ('OFL.txt', 'LICENSE.txt')
TIMEOUT_S = 60
# The usual names of weights in static font files.
WEIGHT_NAMES = {100: 'Thin', 200: 'ExtraLight', 300: 'Light', 400: 'Regular', 500: 'Medium',
                600: 'SemiBold', 700: 'Bold', 800: 'ExtraBold', 900: 'Black'}


def fetch(url, opener=urllib.request.urlopen):
    """The bytes at an address, or a plain-words ReelError."""
    request = urllib.request.Request(url, headers={'User-Agent': 'social-by-horvyn-reels'})
    try:
        with opener(request, timeout=TIMEOUT_S) as answer:
            return answer.read()
    except OSError as problem:
        raise rc.ReelError(f'could not reach Google Fonts ({problem}). Check the internet connection and try again.') from None


def folder_name(family):
    """'Poppins Black' -> 'poppins': Google's folder is the family in lowercase, spaces removed.
    Weight words at the end are not part of the folder name."""
    words = str(family).split()
    while len(words) > 1 and words[-1].lower() in {w.lower() for w in WEIGHT_NAMES.values()} | {'extra', 'semi'}:
        words.pop()
    return re.sub(r'[^a-z0-9]', '', ''.join(words).lower())


def find_font(family, opener=urllib.request.urlopen):
    """(folder, listing) of the font in the free collection, or None when it is not there."""
    name = folder_name(family)
    if not name:
        return None
    for folder in FREE_FOLDERS:
        try:
            raw = fetch(LISTING.format(folder=folder, name=name), opener)
        except rc.ReelError:
            continue
        try:
            listing = json.loads(raw)
        except ValueError:
            continue
        if isinstance(listing, list) and listing:
            return folder, listing
    return None


def choose_file(listing, weight):
    """(entry, is_variable) of the best file for this weight: an upright variable font when there is
    one (any weight can be made from it), else the static file named for the weight."""
    files = [e for e in listing if isinstance(e, dict) and str(e.get('name', '')).endswith('.ttf')]
    variable = [e for e in files if '[' in e['name'] and 'italic' not in e['name'].lower()]
    if variable:
        return variable[0], True
    wanted = WEIGHT_NAMES.get(int(weight), '')
    static = [e for e in files if e['name'].lower().endswith(f'-{wanted.lower()}.ttf')]
    if static:
        return static[0], False
    return None, False


def family_of(font):
    """The family name the video tool finds (name 1), as the reel look must write it."""
    return str(font['name'].getDebugName(1) or '').strip()


def get_font(slug, family, weight, opener=urllib.request.urlopen, say=print):
    """Download one weight of a free font into the client's fonts folder. Returns (path, family name
    to use in the look). Raises ReelError in plain words."""
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer
    if not re.fullmatch(r'[A-Za-z0-9 ]{1,60}', str(family)):
        raise rc.ReelError(f'"{family}" is not a font family name (letters, digits and spaces only).')
    weight = int(weight)
    if weight not in WEIGHT_NAMES:
        raise rc.ReelError('the weight must be one of 100, 200, ... 900 (400 = regular, 700 = bold).')
    found = find_font(family, opener)
    if found is None:
        raise rc.ReelError(f'"{family}" is not in Google Fonts\' free collection (a paid or custom font?): '
                           'use the closest free font, or the file the person gives.')
    folder, listing = found
    entry, is_variable = choose_file(listing, weight)
    if entry is None:
        raise rc.ReelError(f'"{family}" has no file for weight {weight} in the free collection.')
    fonts = rc.clients() / rc.check_slug(slug) / 'fonts'
    fonts.mkdir(parents=True, exist_ok=True)
    say(f'Downloading {entry["name"]} ({folder})...')
    temp = fonts / 'download.tmp'
    temp.write_bytes(fetch(entry['download_url'], opener))
    try:
        font = TTFont(str(temp))
        if is_variable:
            axes = {a.axisTag: (a.minValue, a.maxValue) for a in font['fvar'].axes} if 'fvar' in font else {}
            low, high = axes.get('wght', (weight, weight))
            if not low <= weight <= high:
                raise rc.ReelError(f'"{family}" goes from weight {low:g} to {high:g}, not {weight}.')
            pinned = {tag: (weight if tag == 'wght' else None) for tag in axes}
            limits = {k: v for k, v in pinned.items() if v is not None}
            try:            # weight-specific names ("Montserrat Black") when the font says how (STAT)
                font = instancer.instantiateVariableFont(font, limits, updateFontNames=True)
            except Exception:
                font = instancer.instantiateVariableFont(TTFont(str(temp)), limits)
        name = family_of(font)
        safe = re.sub(r'[^A-Za-z0-9]+', '', name) or 'Font'
        target = fonts / f'{safe}-{weight}.ttf'
        font.save(str(target))
    except rc.ReelError:
        raise
    except Exception as problem:                     # a damaged file, an unexpected font table...
        raise rc.ReelError(f'the font file could not be prepared ({type(problem).__name__}: {problem}).') from None
    finally:
        temp.unlink(missing_ok=True)
    for licence in LICENCE_FILES:
        match = next((e for e in listing if isinstance(e, dict) and e.get('name') == licence), None)
        if match:
            (fonts / f'{safe}-{licence}').write_bytes(fetch(match['download_url'], opener))
            break
    return target, name


def main(argv):
    """The command line: one font weight into a client's folder, or a plain reason why not."""
    rc.utf8_output()
    if len(argv) != 3:
        print("Usage: get_font.py <client> '<font family>' <weight>   (e.g. acme-bakery 'Montserrat' 700)")
        return 2
    try:
        target, name = get_font(argv[0], argv[1], argv[2])
    except ValueError:
        print('Stopped: the weight must be a number (400 = regular, 700 = bold).')
        return 1
    except rc.ReelError as problem:
        print(f'Stopped: {problem}')
        return 1
    print(f'Saved: {target}')
    print(f'Family name for the look: {name}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
