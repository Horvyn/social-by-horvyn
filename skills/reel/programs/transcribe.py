"""transcribe.py: listens to one rush and says whether someone TALKS in it, with every word and
its time. Used by analyze_rushes.py; it can also be run alone on one file to check it, with the
kit's own Python (the one that has the speech tool):

    <kit python> transcribe.py <video file> [language]
    <kit python> transcribe.py --download      (the install: fetches the speech model, once)
    <kit python> transcribe.py --present       (the install: exit 0 when the model is in the kit)

How it decides, in plain words (plan docs/designs/stage-3-rough-cut.md step 2.2, OV-1, OV-E1):
  1. ffmpeg turns the rush's sound into plain numbers (16 000 per second, one channel).
  2. The speech tool (faster-whisper, open source, running on this computer) first GUESSES THE
     LANGUAGE on its own, with nothing forced. An English song is heard as English.
  3. Then it writes down the words, told the client's language (e.g. French) and given a hint
     (the client's name and key words) so names like "primeur" are spelled right (E15).
  4. Neither step uses the tool's "voice detector": on 16 real client reels it cut out a voice
     under loud music (measured 2026-11-10).
  5. Speech-to-text invents words on music ("Sous-titres réalisés par...", "Merci."). So the rush
     counts as TALKING only if, after removing those known invented phrases and the parts the
     tool itself thinks are not speech, and the parts that only repeat the hint, there are at least 2 seconds of speech and at least 5
     words the tool is sure of, AND the guessed language is the client's. Otherwise: SILENT.
  The words are kept either way, so a rush can be switched to "talking" at the plan step
  without listening again.

The speech tool and its model live in the kit only: the tool with the kit's Python, the model
("medium", about 1.5 GB) in <kit>/models/. The model is downloaded by the install (download_model),
never in the middle of an analysis: a 1.5 GB download there could outlast the time a command may
run (S4-F6, CC115). An analysis that finds no model says to run the install again.
"""
import os
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reel_common as rc  # noqa: E402

MODEL_SIZE = 'medium'                 # E2: better French words; measured 25 s for 30 s of speech (2026-11-10)
# The model's exact version (a commit of Systran/faster-whisper-medium on Hugging Face, the one checked
# since 2026-11-10): every computer gets these same files, never whatever the site serves that day
# (S4-F6 review, security).
MODEL_REVISION = '08e178d48790749d25932bbc082711ddcfdfbc4f'
SAMPLE_RATE = 16000
MIN_SPEECH_S = 2.0                    # the rule above
MIN_WORDS = 5
MAX_NO_SPEECH = 0.8                   # a segment the tool rates above this is probably not speech
# Measured 2026-11-10 on 16 real client reels (6 with songs and music, 10 with voice): 0.8 with no
# voice detector got all 16 right; 0.6, or the tool's voice detector, missed a French voice-over
# under loud hip-hop music and called it silent.
MIN_WORD_SURE = 0.5                   # a word the tool is less sure of than this does not count
MIN_LANGUAGE_SURE = 0.5
HINT_MAX = 200                        # characters of hint given to the tool

# Phrases speech-to-text is known to invent on music or silence (compared without accents/case).
INVENTED = ('sous-titres realises par', 'sous-titrage', 'amara.org', 'merci d\'avoir regarde',
            'abonnez-vous', 'thank you for watching', 'thanks for watching', 'merci', 'thank you',
            'musique', 'music', 'applaudissements', '...')


def install_hint():
    """The plain-words fix when the speech tool is missing (E1): no command for the person to
    type; the install, run again, puts it back."""
    return f'The speech tool is not installed with this Python: {rc.REINSTALL}.'


def tool_available():
    """True when faster-whisper can be imported here (it is only installed with the kit's Python)."""
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


_MODEL = None


def hub_settings(environ=os.environ):
    """Keep the model library's own files inside the kit and quiet (set before it is imported):
    its cache, logs and settings in <kit>/hf/ instead of the person's own folder, no usage report
    sent, no progress bars or warnings meant for developers in what the person reads."""
    environ['HF_HOME'] = str(rc.kit() / 'hf')
    environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    environ['HF_HUB_DISABLE_PROGRESS_BARS'] = '1'
    environ['HF_HUB_VERBOSITY'] = 'error'
    environ['HF_HUB_DISABLE_IMPLICIT_TOKEN'] = '1'


def model_present(folder=None):
    """True when the speech model's main file is in the kit (it is looked at, not loaded)."""
    folder = Path(folder) if folder else rc.models()
    return any(folder.glob(f'models--*faster-whisper-{MODEL_SIZE}/snapshots/{MODEL_REVISION}/model.bin'))


def load_model():
    """Load the speech model once per run (about 3 seconds); later calls reuse it. Only from the
    kit: nothing is downloaded here (local_files_only), see the header."""
    global _MODEL
    if _MODEL is None:
        hub_settings()
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise rc.ReelError(install_hint()) from None
        if not model_present():
            raise rc.ReelError(f'the speech model is not in the kit ({rc.models()}): {rc.REINSTALL}.')
        try:
            _MODEL = WhisperModel(MODEL_SIZE, device='cpu', compute_type='int8',
                                  download_root=str(rc.models()), local_files_only=True, revision=MODEL_REVISION)
        except Exception as problem:          # a damaged model file, not enough memory...
            raise rc.ReelError(f'the speech model could not be loaded ({type(problem).__name__}: {problem}): '
                               f'{rc.REINSTALL}.') from None
    return _MODEL


def download_model(say=print):
    """The install's step for the model: download it into the kit once (about 1.5 GB). Running it
    again when the model is there downloads nothing. A download cut halfway resumes next time
    (the download tool keeps what it already has)."""
    if model_present():
        say(f'Speech model already in the kit ({rc.models()}).')
        return rc.models()
    hub_settings()
    try:
        from faster_whisper import download_model as fetch
    except ImportError:
        raise rc.ReelError(install_hint()) from None
    rc.models().mkdir(parents=True, exist_ok=True)
    say('Downloading the speech model (about 1.5 GB, once)...')
    try:
        fetch(MODEL_SIZE, cache_dir=str(rc.models()), revision=MODEL_REVISION)
    except Exception as problem:          # no connection, disk full, the site busy...
        raise rc.ReelError(f'the speech model could not be downloaded ({type(problem).__name__}: {problem}). '
                           'Check the internet connection and the free disk space (about 1.5 GB), then run '
                           'the install again: it carries on where it stopped.') from None
    if not model_present():
        raise rc.ReelError(f'the speech model download finished but its file is missing: {rc.REINSTALL}.')
    return rc.models()


def plain(text):
    """Text without accents, in lower case, trimmed: for comparing phrases."""
    text = unicodedata.normalize('NFKD', str(text))
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', text.lower()).strip()


def is_invented(text):
    """True when a segment is only one of the known invented phrases."""
    words = plain(text).strip(' .!?,;:')
    if not words:
        return True
    return any(words == p.strip(' .') or (len(p) > 10 and p in words) for p in INVENTED)


def echoes_hint(text, hint):
    """True when a segment only repeats words of the hint ("ACME ACME ACME"): speech-to-text is
    known to echo its hint on music. Such a segment never counts as speech."""
    words = set(re.findall(r"[a-z0-9']+", plain(text)))
    hinted = set(re.findall(r"[a-z0-9']+", plain(hint or '')))
    return bool(words) and bool(hinted) and words <= hinted


def counts(segment, hint=''):
    """True when a segment counts as possible speech (not 'probably not speech', not a known
    invented phrase, not an echo of the hint)."""
    text = segment.get('text', '')
    return (segment.get('no_speech_prob', 0) <= MAX_NO_SPEECH and not is_invented(text)
            and not echoes_hint(text, hint))


def decide_kind(segments, detected_language, language_probability, client_language, hint=''):
    """The rule in the header. Returns ("talking" or "silent", the numbers behind the decision)."""
    seconds, sure_words = 0.0, 0
    for segment in segments:
        if not counts(segment, hint):
            continue
        seconds += max(0.0, segment['end'] - segment['start'])
        sure_words += sum(1 for w in segment.get('words', []) if w.get('p', 0) >= MIN_WORD_SURE)
    language_ok = (detected_language == client_language and language_probability >= MIN_LANGUAGE_SURE)
    stats = {'seconds': round(seconds, 2), 'words': sure_words, 'language': detected_language,
             'language_probability': round(float(language_probability), 3), 'language_ok': language_ok}
    talking = seconds >= MIN_SPEECH_S and sure_words >= MIN_WORDS and language_ok
    return ('talking' if talking else 'silent'), stats


def hint_for(brand):
    """The hint given to the speech tool: the client's name, then its key words (brand.json
    "keywords", a list typed by hand), cut to HINT_MAX characters."""
    parts = [str(brand.get('name') or '').strip()]
    parts += [str(k).strip() for k in brand.get('keywords') or [] if str(k).strip()]
    hint = ', '.join(p for p in parts if p)
    return hint[:HINT_MAX].rsplit(',', 1)[0] if len(hint) > HINT_MAX else hint


def decode_audio(path, seconds=None):
    """The rush's sound as plain numbers (16 000 a second, one channel), decoded by ffmpeg.
    Using ffmpeg here (not the speech tool's own reader) keeps the "local files only" lock."""
    import numpy
    words = rc.ffmpeg(*rc.local_input(path))
    if seconds:
        words += ['-t', str(seconds)]
    words += ['-vn', '-ac', '1', '-ar', str(SAMPLE_RATE), '-f', 'f32le', '-']
    import subprocess
    try:
        done = subprocess.run(words, capture_output=True, timeout=rc.FFMPEG_TIMEOUT_S)
    except subprocess.TimeoutExpired:           # a plain message, like every other ffmpeg run (rc.run)
        raise rc.ReelError(f'{Path(path).name}: reading its sound took too long and was stopped '
                           '(a very long rush?). Try a shorter rush.') from None
    if done.returncode != 0:
        raise rc.ReelError(f'{Path(path).name}: its sound cannot be read '
                           f'({rc.last_line(done.stderr.decode("utf-8", "replace"))}).')
    return numpy.frombuffer(done.stdout, dtype=numpy.float32)


def speech_for_audio(audio, client_language, hint, model=None):
    """Steps 2-4 of the header on sound already decoded. Returns kind, numbers and words."""
    model = model or load_model()
    # No voice detector (vad_filter=False): it cut out a voice sitting under loud music (see MAX_NO_SPEECH).
    detected, probability, _ = model.detect_language(audio, vad_filter=False, language_detection_segments=3)
    found, _info = model.transcribe(audio, language=client_language, vad_filter=False, word_timestamps=True,
                                    initial_prompt=hint or None, condition_on_previous_text=False)
    segments = []
    for s in found:
        segments.append({'start': round(float(s.start), 3), 'end': round(float(s.end), 3),
                         'text': str(s.text).strip(), 'no_speech_prob': round(float(s.no_speech_prob), 3),
                         'words': [{'w': str(w.word).strip(), 'start': round(float(w.start), 3),
                                    'end': round(float(w.end), 3), 'p': round(float(w.probability), 3)}
                                   for w in (s.words or []) if str(w.word).strip()]})
    kind, stats = decide_kind(segments, detected, probability, client_language, hint)
    words = [w for s in segments if counts(s, hint) for w in s['words']]
    return {'kind': kind, 'speech': stats, 'words': words}


def speech_for_file(path, client_language, hint, seconds=None):
    """The whole check on one video file."""
    if not tool_available():
        raise rc.ReelError(install_hint())
    return speech_for_audio(decode_audio(path, seconds), client_language, hint)


def main(argv):
    """Check one file by hand and print the decision; or, with --download, fetch the model."""
    rc.utf8_output()
    if argv == ['--present']:                 # the install asks: is the model in the kit? (exit 0 = yes)
        return 0 if model_present() else 1
    if argv == ['--download']:
        try:
            download_model()
        except rc.ReelError as problem:
            print(f'Stopped: {problem}')
            return 1
        print('Done: the speech model is in the kit.')
        return 0
    if not argv or len(argv) > 2:
        print('Usage: transcribe.py <video file> [language, default fr]   or   transcribe.py --download')
        return 2
    try:
        result = speech_for_file(argv[0], argv[1] if len(argv) > 1 else 'fr', '')
    except rc.ReelError as problem:
        print(problem)
        return 1
    print(f"{result['kind'].upper()}: {result['speech']}")
    print(' '.join(w['w'] for w in result['words'])[:500])
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
