#!/usr/bin/env python3
"""Write a real .apkg to the path given, for the browser tests to import.

Generated rather than committed, so the repository carries no binary fixture
and the package is built by the same code the server tests exercise.

    python3 tests/make_apkg_fixture.py /tmp/sample.apkg
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_anki import FIELD_SEPARATOR, build_apkg, build_collection  # noqa: E402

NOTES = [
    (f"Bonjour{FIELD_SEPARATOR}<b>Hello</b><br>Good day", "greeting basic", 5),
    (f"Merci{FIELD_SEPARATOR}Thank you", "greeting", 5),
    (f"Au revoir{FIELD_SEPARATOR}Goodbye", "farewell", 5),
]


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    collection = build_collection(NOTES, decks={5: "Languages::French"})
    Path(sys.argv[1]).write_bytes(build_apkg(collection))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
