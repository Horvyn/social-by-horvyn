#!/bin/sh
# reel.sh: runs one reel program with the kit's own Python, on a Mac (S4-F6, CC104, CC114).
#
# Claude runs every reel step through this one line, so the person approves one command shape,
# not one per program:
#     /bin/sh "<programs folder>/reel.sh" <program> <words...>
#
# What it does, in plain words: finds the kit (the HORVYN_REELS_KIT setting, or
# ~/Library/Application Support/Social by Horvyn/reels), checks the program is one of the reel
# programs below (no other file can be started this way), and runs it with the kit's Python, passing
# the words on exactly as given. Its exit code is the program's.

set -eu
PROGRAMS='doctor analyze_rushes render_roughcut qa_check park_rushes transcribe sample_frame get_font'

PROGRAM=${1:-}
case " $PROGRAMS " in
    *" $PROGRAM "*) [ -n "$PROGRAM" ] || { echo "Usage: reel.sh <program> <words...>"; exit 2; } ;;
    *) echo "Usage: reel.sh <program> <words...>   (program: $PROGRAMS)"; exit 2 ;;
esac
shift

HERE=$(cd "$(dirname "$0")" && pwd)
KIT=${HORVYN_REELS_KIT:-"$HOME/Library/Application Support/Social by Horvyn/reels"}
PYTHON="$KIT/venv/bin/python"
if [ ! -x "$PYTHON" ]; then
    echo "Stopped: the reel tools are not installed on this computer yet: run the reel tools' install."
    exit 1
fi
export HORVYN_REELS_KIT="$KIT"
export PYTHONUTF8=1
exec "$PYTHON" "$HERE/$PROGRAM.py" "$@"
