"""park_rushes.py: moves the videos already in a client's inbox out of the way, when they belong to
an older reel, so the next analysis only sees the new ones.

How to run it (with the kit's own Python; PowerShell or zsh alike):
    <kit python> park_rushes.py <client>

What it does, in plain words:
  - every file in <reels>/<client>/inbox/ moves into <reels>/<client>/old-rushes/<date>-<time>/
    (local time); the person can open that folder, take a video back, or delete it themselves;
  - file names are only ever read as data, never put inside a command (they can come from
    anywhere), so a strange name cannot do anything;
  - a link (a shortcut pointing elsewhere) and a folder are left where they are;
  - nothing is overwritten: a name already there gets -2, -3... before its extension;
  - nothing is ever deleted;
  - a client's first reel: the inbox does not exist yet, so it is made (empty) and its place printed.

It replaces the small bash program the first /reel ran for this (S4-F6, outside voice 3): a clean
Windows computer may have no bash at all, only PowerShell.
"""
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reel_common as rc  # noqa: E402


def free_name(folder, name):
    """A path in `folder` for `name` that is not taken yet: name, then name-2, name-3..."""
    first = Path(folder) / name
    dest, k = first, 2
    while dest.exists() or dest.is_symlink():
        dest, k = first.with_name(f'{first.stem}-{k}{first.suffix}'), k + 1
    return dest


def park(slug, now=None, say=print):
    """Move every plain file of the client's inbox into old-rushes/<date>-<time>/. Returns the list
    of (old name, new path). An empty or missing inbox moves nothing and is not an error."""
    inbox = rc.inbox(slug)
    if not inbox.is_dir():                   # a client's first reel: its inbox is made, empty
        inbox.mkdir(parents=True)
        say(f'Inbox ready (empty): {inbox}')
        return []
    files = sorted(p for p in inbox.iterdir() if not p.is_symlink() and p.is_file())
    if not files:
        say(f'Nothing to move: {inbox} is empty.')
        return []
    target = rc.client_reels(slug) / 'old-rushes' / time.strftime('%Y-%m-%d-%H%M', now or time.localtime())
    target.mkdir(parents=True, exist_ok=True)
    moved = []
    for src in files:
        dest = free_name(target, src.name)
        shutil.move(str(src), str(dest))
        moved.append((src.name, dest))
        say(f'moved {src.name} -> {dest}')
    return moved


def main(argv):
    """The command line: moves one client's inbox aside, or says why it cannot."""
    rc.utf8_output()
    if len(argv) != 1:
        print('Usage: park_rushes.py <client>')
        return 2
    try:
        park(argv[0])
    except rc.ReelError as problem:
        print(f'Stopped: {problem}')
        return 1
    except OSError as problem:
        print(f'Stopped: a video could not be moved ({problem}). Close any program using it and run again.')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
