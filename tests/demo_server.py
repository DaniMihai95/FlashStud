# Items to fill: 0
"""Serve FlashStud against the public sample content, in a throwaway folder.

The browser tests and the README screenshots both need a running app with
decks in it, and neither may touch the private decks/ and practice/ folders.
This builds a temporary app folder from samples/ and serves that instead.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import flashstud_server as server  # noqa: E402

APP_FILES = ["index.html", "manifest.json", "icon-180.png", "icon-192.png",
             "icon-512.png", "icon-512-maskable.png", "ctai-watch.css", "ctai-watch.js",
             "flashstud-sync.js"]


def build_demo_tree() -> Path:
    root = Path(tempfile.mkdtemp(prefix="flashstud-demo-"))
    for name in APP_FILES:
        shutil.copy2(ROOT / name, root / name)
    shutil.copytree(ROOT / "samples" / "decks", root / "decks")
    shutil.copytree(ROOT / "samples" / "practice", root / "practice")
    return root


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--sync-file", type=Path)
    args = parser.parse_args()

    root = build_demo_tree()
    server.APP_DIR = root
    server.DECK_DIR = root / "decks"
    server.PRACTICE_DIR = root / "practice"
    server.SYNC_FILE = args.sync_file

    httpd = ThreadingHTTPServer((args.host, args.port), server.FlashStudHandler)
    print(f"FlashStud demo is running at http://{args.host}:{httpd.server_address[1]}/index.html", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
