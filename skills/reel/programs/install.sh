#!/bin/sh
# install.sh: the Mac starter of the reel tools' install (S4-F6, CC103, CC104).
#
# Claude runs it from the Claude app (zsh, a Mac's own shell, or any sh), the person only clicks
# "allow":
#     /bin/sh "<programs folder>/install.sh"
#
# What it does, in plain words, and nothing else (the same steps as install.ps1 on Windows):
#   1. finds the kit folder: the HORVYN_REELS_KIT setting, or
#      ~/Library/Application Support/Social by Horvyn/reels (the person's own folder: no
#      administrator password, nothing for other people on the Mac);
#   2. when nothing is installed yet, checks the free space BEFORE downloading anything;
#   3. downloads uv (Astral's Python installer) from its official release, pinned to one version,
#      and keeps it only if its SHA-256 fingerprint is the one written below (Intel or Apple chip);
#   4. lets uv put Python in the kit (3.13 on an Intel Mac, where the speech tool stops; 3.14 on an
#      Apple chip), with no shortcut in the person's folders, and make the kit's Python environment;
#   5. hands over to install_kit.py, which does the rest.
# Running it again repairs what is missing and changes nothing else.
#
# Reviewed against the first Mac install (the first Mac install guide in this repository); first run on a real Mac at
# S4-F9 (CC102). Until then it is checked on paper and by its syntax only.

set -eu

UV_VERSION='0.13.14'
NEED_GB=4

stop() {
    echo "Stopped: $1"
    exit 1
}

case "$(uname -m)" in
    arm64|aarch64)
        UV_FILE='uv-aarch64-apple-darwin'
        UV_SHA256='698daab0890891db80485b6f400c1952b322c651f0a2a0213ce933da91e6a368'
        PYTHON_VERSION='3.14' ;;
    x86_64)
        UV_FILE='uv-x86_64-apple-darwin'
        UV_SHA256='6d070845aa31c6733cc1e6e1900ffbbbfbaad6069a5a52a6ce5f745f179c9c3b'
        PYTHON_VERSION='3.13' ;;
    *) stop 'this Mac is neither Intel nor Apple chip: the reel tools cannot run on it.' ;;
esac
[ "$(uname -s)" = 'Darwin' ] || stop 'install.sh is for a Mac; on Windows the install is install.ps1.'

HERE=$(cd "$(dirname "$0")" && pwd)
KIT=${HORVYN_REELS_KIT:-"$HOME/Library/Application Support/Social by Horvyn/reels"}
mkdir -p "$KIT"

# 2. Space, before any download, when nothing is installed yet.
if [ ! -f "$KIT/kit.json" ]; then
    FREE_KB=$(df -Pk "$KIT" | awk 'NR==2 {print $4}')
    if [ "$FREE_KB" -lt $((NEED_GB * 1024 * 1024)) ]; then
        stop "not enough free space: the reel tools need about $NEED_GB GB and this disk has $((FREE_KB / 1024 / 1024)) GB free. Free some space (empty the bin, delete old videos), then run the install again."
    fi
fi

# 3. uv, pinned and checked.
UV="$KIT/uv/uv"
HAVE=''
[ -x "$UV" ] && HAVE=$("$UV" --version 2>/dev/null || true)
case "$HAVE" in
    "uv $UV_VERSION "*) ;;
    *)
        echo 'Downloading uv (the Python installer)...'
        mkdir -p "$KIT/downloads" "$KIT/uv"
        ARCHIVE="$KIT/downloads/uv.tar.gz"
        curl -fsSL -o "$ARCHIVE" "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/$UV_FILE.tar.gz" \
            || stop 'could not download uv. Check the internet connection and run the install again.'
        FOUND=$(shasum -a 256 "$ARCHIVE" | awk '{print $1}')
        if [ "$FOUND" != "$UV_SHA256" ]; then
            rm -f "$ARCHIVE"
            stop 'the uv download is not the expected file (its fingerprint does not match), so nothing from it was installed. Run the install again later; if it happens again, send the help request from the app with this message.'
        fi
        tar -xzf "$ARCHIVE" -C "$KIT/uv" --strip-components 1 "$UV_FILE/uv"
        rm -f "$ARCHIVE"
        chmod 755 "$UV" ;;
esac

# 4. Python in the kit, and the kit's own Python environment; everything uv writes stays in the kit.
export UV_CACHE_DIR="$KIT/uv-cache"
export UV_PYTHON_INSTALL_DIR="$KIT/python"
export UV_NO_CONFIG=1
export PYTHONDONTWRITEBYTECODE=1                  # a repair run leaves no new cache files behind
PYTHON="$KIT/venv/bin/python"
WANT_MINOR=${PYTHON_VERSION#3.}
if ! "$PYTHON" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, $WANT_MINOR) else 1)" 2>/dev/null; then
    # first run, or a damaged Python: (re)make it
    echo 'Python...'
    "$UV" python install "$PYTHON_VERSION" --no-bin --quiet \
        || stop 'Python could not be installed (see the line above). Check the internet connection and run the install again.'
    "$UV" venv "$KIT/venv" --clear --python "$PYTHON_VERSION" --managed-python --no-python-downloads --quiet \
        || stop "the kit's Python could not be prepared (see the line above). Run the install again."
fi

# 5. The rest, in Python (the same program as on Windows).
export HORVYN_REELS_KIT="$KIT"
export PYTHONUTF8=1
exec "$PYTHON" "$HERE/install_kit.py" --uv "$UV" --kit "$KIT"
