#!/usr/bin/env python3
"""Palette-compress the README screenshots.

The captures are flat interface colors, so a 256 colour adaptive palette is
visually identical to full RGB while cutting the files by about 60 percent.
Dithering is off on purpose: it adds noise that costs bytes and shows up as
speckle on the app's flat panels.

Run directly, or let tests/capture-screenshots.js call it after a capture.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

SHOTS = Path(__file__).resolve().parent.parent / "docs" / "screenshots"


def optimize(path: Path) -> tuple[int, int]:
    before = path.stat().st_size
    image = Image.open(path)
    if image.mode == "P":  # already palettised, leave it alone
        return before, before
    palettised = image.convert("RGB").quantize(
        colors=256, method=Image.MEDIANCUT, dither=Image.NONE)
    palettised.save(path, optimize=True)
    return before, path.stat().st_size


def main() -> int:
    images = sorted(SHOTS.glob("*.png"))
    if not images:
        print(f"no screenshots in {SHOTS}", file=sys.stderr)
        return 1
    total_before = total_after = 0
    for path in images:
        before, after = optimize(path)
        total_before += before
        total_after += after
        print(f"  {path.name:<26}{before / 1024:>7.0f}K -> {after / 1024:>6.0f}K")
    saved = 100 * (1 - total_after / total_before) if total_before else 0
    print(f"  {'total':<26}{total_before / 1024:>7.0f}K -> {total_after / 1024:>6.0f}K"
          f"  ({saved:.0f}% smaller)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
