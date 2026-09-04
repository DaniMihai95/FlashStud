#!/usr/bin/env sh
# Linux and macOS launcher.
set -eu
cd "$(dirname "$0")"

for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    # Skip a "python" that is really Python 2.
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
      exec "$candidate" flashstud_server.py "$@"
    fi
  fi
done

echo "FlashStud needs Python 3.8 or newer, which was not found." >&2
if [ "$(uname -s)" = "Darwin" ]; then
  echo "On macOS install it with:  xcode-select --install" >&2
  echo "or download it from https://www.python.org/downloads/macos/" >&2
else
  echo "On Ubuntu or Debian install it with:  sudo apt install python3" >&2
fi
exit 1
