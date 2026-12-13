"""sample_frame.py: one picture showing a proposed reel look on the person's own video (S4-F6, CC109).

How to run it (with the kit's own Python, through the reel starter):
    <kit python> sample_frame.py <client>
  It reads <kit>/work/<client>/sample.json, which Claude writes with its own file tools:
    {"video": "<a file name in the inbox>", "title": "<a title>", "subtitle": "<a sentence>", "at": 2}
  (free text never goes on the command line, where an apostrophe would break the quoting).
  By hand: sample_frame.py <client> '<video>' '<title>' '<subtitle>' [seconds]

What it does, in plain words:
  Before a client's look is saved, the person sees what it will really give. This takes one moment
  of a video they dropped in the client's inbox (2 seconds in by default), fitted to the reel's
  1080 x 1920 picture exactly as the render fits it, and draws a title and a subtitle on it with
  the PROPOSED look (<clients>/<client>/brand.json and its fonts): the same subtitle code, the same
  fonts, the same safe zone as the render. So the sample is exactly what the reel will show, not a
  drawing of it. The look is complete or it says what is missing (the render's own check).

  The picture goes to <kit>/work/<client>/look-sample.jpg; the program prints its path last. Claude
  shows it to the person, who says yes or what to change. Nothing is saved as the client's look by
  this program.
"""
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reel_common as rc  # noqa: E402
import render_roughcut as rr  # noqa: E402

SHOWN_S = 4.0           # the chosen moment is held still for 4 s with the text on it, the picture
TAKEN_AT_S = 3.0        # taken at 3 s, after every animation (letter by letter, pop, fade) has finished


def sample(slug, video_name, title, subtitle, at=2.0, say=print):
    """Make the sample picture and return its path. Raises ReelError (plain words) on any problem."""
    look = rc.look_dir(slug)
    brand = rc.read_json(look / 'brand.json')
    fonts = look / 'fonts'
    problems = rr.style_errors(brand, fonts)
    if problems:
        raise rc.ReelError('the proposed look is not complete:\n  - ' + '\n  - '.join(problems))
    name = Path(str(video_name)).name                  # a file name only: never a path elsewhere
    video = rc.inbox(slug) / name
    if name != str(video_name) or not video.is_file():
        raise rc.ReelError(f'"{video_name}" is not a video in {rc.inbox(slug)}.')
    facts = rc.probe(video)
    start = max(0.0, min(float(at), facts['duration'] - 0.1))       # any video length works
    zone = rc.safe_zone(brand)
    width = rr.text_width(zone)
    events = []
    for style, text in (('title', title), ('body', subtitle)):
        shown = rr.as_shown(text, rc.reel_rules(slug).get('punctuation', 'keep'))
        if not shown:
            continue
        measure = rr.font_measure(brand['captions'][style], fonts)
        lines, scale = rr.wrap_to_width(shown, rr.MAX_LINES[style], measure, width)
        if lines is None:
            raise rc.ReelError(f'"{text}" does not fit the screen in this look: shorten it.')
        events.append({'start': 0.0, 'end': SHOWN_S, 'lines': lines, 'style': style, 'scale': scale})
    work = rc.kit() / 'work' / rc.check_slug(slug) / 'look-sample'
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    (work / 'captions.ass').write_text(rr.ass_document(events, brand, zone), encoding='utf-8')
    shutil.copytree(fonts, work / 'fonts')
    target = work.parent / 'look-sample.jpg'
    target.unlink(missing_ok=True)
    say('Drawing the sample...')
    # the one picture at that moment, held still (loop) for SHOWN_S seconds at the reel's frame rate,
    # then the text drawn over it as the render draws it, and the picture taken at TAKEN_AT_S
    held = int(SHOWN_S * rc.FPS)
    graph = (f"{rc.fit_filter(hdr=facts.get('hdr', False))},trim=end_frame=1,loop=loop={held}:size=1:start=0,"
             f"setpts=N/{rc.FPS}/TB,subtitles=captions.ass:fontsdir=fonts,select='gte(t\\,{TAKEN_AT_S})'")
    code, _, err = rc.run(rc.ffmpeg(*rc.local_input(video.resolve(), '-ss', f'{start:.3f}'),
                                    '-an', '-vf', graph, '-frames:v', '1', '-q:v', '3', 'sample.jpg'), cwd=work)
    if code != 0 or not (work / 'sample.jpg').is_file():
        raise rc.ReelError(f'the sample could not be drawn ({rc.last_line(err)}).')
    os.replace(work / 'sample.jpg', target)
    shutil.rmtree(work, ignore_errors=True)
    return target


def main(argv):
    """The command line: one sample picture, or a plain reason why not."""
    rc.utf8_output()
    if len(argv) not in (1, 4, 5):
        print("Usage: sample_frame.py <client>   (reads sample.json)   or   <client> '<video>' '<title>' '<subtitle>' [seconds]")
        return 2
    try:
        if len(argv) == 1:
            asked = rc.read_json(rc.note_file(argv[0], 'sample.json'))
            if not isinstance(asked, dict):
                raise rc.ReelError('sample.json must be {"video": ..., "title": ..., "subtitle": ...}.')
            target = sample(argv[0], str(asked.get('video', '')), str(asked.get('title', '')),
                            str(asked.get('subtitle', '')), float(asked.get('at', 2.0)))
        else:
            at = float(argv[4]) if len(argv) == 5 else 2.0
            target = sample(argv[0], argv[1], argv[2], argv[3], at)
    except ValueError:
        print('Stopped: the moment must be a number of seconds (for example 2.5).')
        return 1
    except rc.ReelError as problem:
        print(f'Stopped: {problem}')
        return 1
    print(f'Sample: {target}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
