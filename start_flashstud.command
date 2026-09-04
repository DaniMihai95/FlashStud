#!/usr/bin/env sh
# Double-click this file in Finder to start FlashStud on macOS.
# If macOS refuses to run it, the executable bit was lost by the download.
# Restore it once with:  chmod +x start_flashstud.command start_flashstud.sh
set -eu
cd "$(dirname "$0")"
exec sh ./start_flashstud.sh "$@"
