# Items to fill: 0
"""Guards on what FlashStud publishes and how it is branded.

These tests read the list of files git actually tracks, so a private file that
slips past the allow-list in .gitignore fails the suite rather than reaching
the remote.
"""

from __future__ import annotations

import csv
import io
import json
import struct
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Every dash that is not a plain ASCII hyphen: en dash, em dash, figure dash,
# horizontal bar, minus sign, hyphen and non-breaking hyphen.
FORBIDDEN_DASHES = "–—‒―−‐‑"

TEXT_SUFFIXES = {".html", ".json", ".py", ".md", ".sh", ".bat", ".command", ".csv", ".js", ""}

# The old name may survive only where dropping it would strand a returning
# user's saved data or an already downloaded backup file.
LEGACY_NAME_ALLOWANCES = (
    "localStorage.getItem('recall-flashcards-v1')",
    "const LEGACY_STORAGE_KEY = 'recall-flashcards-v1';",
    "['FlashStud','Recall'].includes(payload.app)",
    "// The app was called Recall before",
)


def tracked_files() -> list[Path]:
    result = subprocess.run(["git", "-C", str(ROOT), "ls-files"],
                            capture_output=True, text=True, check=True)
    return [ROOT / line for line in result.stdout.splitlines() if line]


def tracked_text_files() -> list[Path]:
    """Published text files, minus this one.

    The scans below ban literals that this file has to spell out in order to
    search for them, so including it would fail every run.
    """
    here = Path(__file__).resolve()
    return [path for path in tracked_files()
            if path.suffix.lower() in TEXT_SUFFIXES and path.exists()
            and path.resolve() != here]


def in_git_repo() -> bool:
    return (ROOT / ".git").exists()


# One term per line, blank lines and # comments ignored. Kept out of the
# repository by .gitignore, because the list is itself private.
PRIVATE_TERMS_FILE = ROOT / "tests" / "private-terms.txt"


def private_terms() -> list[str]:
    if not PRIVATE_TERMS_FILE.exists():
        return []
    return [line.strip().casefold()
            for line in PRIVATE_TERMS_FILE.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")]


def local_identifiers() -> list[str]:
    """Identifiers of this machine and checkout, computed rather than written down.

    Absolute paths only, never bare directory names: a fragment like "Documents"
    is meaningless on its own, while "/home/<user>/..." locates a real person.
    The committer's name is deliberately left out, since it belongs in LICENSE
    and in the clone URL. Private wording goes in the deny-list file instead.
    """
    home = Path.home()
    found = {str(home), str(ROOT)}
    for parent in ROOT.parents:
        if parent == home or home in parent.parents:
            found.add(str(parent))
    result = subprocess.run(["git", "-C", str(ROOT), "config", "user.email"],
                            capture_output=True, text=True)
    email = result.stdout.strip()
    if email:
        found.add(email)
        if "@" in email:
            found.add(email.split("@", 1)[1])
    return sorted(term for term in found if len(term) > 3)


@unittest.skipUnless(in_git_repo(), "not a git checkout")
class TrackedFileTests(unittest.TestCase):
    def test_no_course_material_is_tracked(self):
        published = {path.relative_to(ROOT).as_posix() for path in tracked_files()}
        for private in ["decks", "practice", "personal-media", "personal-fonts", "node_modules"]:
            leaked = sorted(name for name in published if name.split("/")[0] == private)
            self.assertEqual(leaked, [], f"{private}/ must never be published")

    def test_private_folders_are_ignored_even_when_populated(self):
        for candidate in ["decks/Subject/deck.csv", "practice/Subject/pack.practice.json",
                          "personal-media/track.mp3", "flashstud-2026-01-01.flashstud-backup.json"]:
            result = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", candidate])
            self.assertEqual(result.returncode, 0, f"{candidate} is not ignored")

    def test_sample_content_is_published(self):
        published = {path.relative_to(ROOT).as_posix() for path in tracked_files()}
        self.assertIn("samples/decks/Geography/01_Capitals.csv", published)
        self.assertIn("samples/practice/Statistics/01_descriptives.practice.json", published)

    def test_no_local_identifier_is_published(self):
        """No home directory, checkout path, or git address reaches the repo.

        The terms are derived from this machine rather than written down, so
        the guard never publishes the identifiers it is protecting.
        """
        for needle in local_identifiers():
            for path in tracked_text_files():
                text = path.read_text(encoding="utf-8", errors="replace")
                self.assertTrue(needle not in text, f"{path.name} leaks a local identifier")

    def test_no_private_term_is_published(self):
        """Screens for the terms listed in the private deny-list, if there is one.

        PRIVATE_TERMS_FILE is ignored by git, so course codes and any other
        private wording can be screened for without publishing the list.
        """
        terms = private_terms()
        if not terms:
            self.skipTest(f"no deny-list at {PRIVATE_TERMS_FILE.name}")
        for index, term in enumerate(terms):
            for path in tracked_text_files():
                text = path.read_text(encoding="utf-8", errors="replace").casefold()
                self.assertTrue(term not in text,
                                f"{path.name} matches deny-list entry {index + 1}")


@unittest.skipUnless(in_git_repo(), "not a git checkout")
class DashTests(unittest.TestCase):
    def test_no_published_text_file_contains_a_non_ascii_dash(self):
        offences = []
        for path in tracked_text_files():
            for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if any(dash in line for dash in FORBIDDEN_DASHES):
                    offences.append(f"{path.relative_to(ROOT)}:{number}")
        self.assertEqual(offences, [], "non-ASCII dashes found")


class BrandingTests(unittest.TestCase):
    def setUp(self):
        self.html = (ROOT / "index.html").read_text(encoding="utf-8")

    def test_page_title_and_web_app_title_use_the_app_name(self):
        self.assertIn("<title>FlashStud: Local Flashcards</title>", self.html)
        self.assertIn('<meta name="apple-mobile-web-app-title" content="FlashStud">', self.html)

    def test_header_shows_the_app_name(self):
        self.assertIn('<span class="brand-name">FlashStud</span>', self.html)
        self.assertIn('<span class="brand-mark">F</span>', self.html)

    def test_dialogs_and_fallbacks_use_the_app_name(self):
        self.assertIn("How FlashStud works", self.html)
        self.assertIn("FlashStud settings", self.html)
        self.assertIn("selector:'.brand-name',fallback:'FlashStud'", self.html)

    def test_the_old_name_survives_only_where_it_protects_saved_data(self):
        # "recall" the English verb is fine anywhere; the old brand spelling is
        # allowed only on the handful of lines that keep saved data readable.
        stray = []
        for number, line in enumerate(self.html.splitlines(), 1):
            if "Recall" not in line and "recall-flashcards" not in line:
                continue
            if not any(allowed in line for allowed in LEGACY_NAME_ALLOWANCES):
                stray.append(f"index.html:{number}")
        self.assertEqual(stray, [], "unbranded leftovers from the old name")
        for allowed in LEGACY_NAME_ALLOWANCES:
            self.assertIn(allowed, self.html, f"legacy compatibility line is missing: {allowed}")
        self.assertNotIn("recall_server", self.html)

    def test_manifest_matches_the_app(self):
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "FlashStud: Local Flashcards")
        self.assertEqual(manifest["short_name"], "FlashStud")
        self.assertEqual(manifest["start_url"], "index.html")
        for icon in manifest["icons"]:
            self.assertTrue((ROOT / icon["src"]).exists(), f"{icon['src']} is missing")

    def test_declared_icon_sizes_match_the_actual_files(self):
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        for icon in manifest["icons"]:
            data = (ROOT / icon["src"]).read_bytes()
            self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"), f"{icon['src']} is not a PNG")
            width, height = struct.unpack(">II", data[16:24])
            self.assertEqual(f"{width}x{height}", icon["sizes"])

    def test_apple_touch_icon_is_present_and_square(self):
        data = (ROOT / "icon-180.png").read_bytes()
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (180, 180))


class LauncherTests(unittest.TestCase):
    def test_server_module_compiles(self):
        source = (ROOT / "flashstud_server.py").read_text(encoding="utf-8")
        compile(source, "flashstud_server.py", "exec")

    def test_launchers_point_at_the_renamed_server(self):
        for name in ["start_flashstud.sh", "start_flashstud.bat"]:
            self.assertIn("flashstud_server.py", (ROOT / name).read_text(encoding="utf-8"))
        self.assertIn("./start_flashstud.sh", (ROOT / "start_flashstud.command").read_text(encoding="utf-8"))

    def test_unix_launchers_are_executable(self):
        for name in ["start_flashstud.sh", "start_flashstud.command"]:
            self.assertTrue((ROOT / name).stat().st_mode & 0o111, f"{name} is not executable")

    def test_the_offline_warning_names_the_current_launcher(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn("<code>./start_flashstud.sh</code>", html)


class SampleContentTests(unittest.TestCase):
    def test_every_sample_deck_parses_with_a_question_and_answer(self):
        decks = sorted((ROOT / "samples" / "decks").rglob("*.csv"))
        self.assertTrue(decks, "no sample decks found")
        for deck in decks:
            rows = list(csv.DictReader(io.StringIO(deck.read_text(encoding="utf-8"))))
            self.assertTrue(rows, f"{deck.name} is empty")
            self.assertIn("question", rows[0])
            self.assertIn("answer", rows[0])
            for row in rows:
                self.assertTrue((row["question"] or "").strip(), f"{deck.name} has a blank question")
                self.assertTrue((row["answer"] or "").strip(), f"{deck.name} has a blank answer")

    def test_every_sample_practice_pack_has_the_required_shape(self):
        packs = sorted((ROOT / "samples" / "practice").rglob("*.practice.json"))
        self.assertTrue(packs, "no sample practice packs found")
        for path in packs:
            pack = json.loads(path.read_text(encoding="utf-8"))
            for key in ["id", "subject", "title", "tasks"]:
                self.assertIn(key, pack, f"{path.name} is missing {key}")
            ids = [task["id"] for task in pack["tasks"]]
            self.assertEqual(len(ids), len(set(ids)), f"{path.name} repeats a task id")
            for task in pack["tasks"]:
                for key in ["id", "title", "prompt", "solution"]:
                    self.assertIn(key, task, f"{path.name}/{task.get('id')} is missing {key}")


class ScreenshotTests(unittest.TestCase):
    """The README images are the bulk of a clone, so they stay compressed."""

    MAX_TOTAL_KB = 1600
    MAX_SINGLE_KB = 400

    def setUp(self):
        self.shots = sorted((ROOT / "docs" / "screenshots").glob("*.png"))
        self.assertTrue(self.shots, "no screenshots found")

    def test_every_screenshot_is_a_readable_png(self):
        for path in self.shots:
            data = path.read_bytes()
            self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"), f"{path.name} is not a PNG")
            width, height = struct.unpack(">II", data[16:24])
            self.assertGreater(width, 0)
            self.assertGreater(height, 0)

    def test_screenshots_stay_within_their_size_budget(self):
        oversized = [f"{path.name} at {path.stat().st_size // 1024}K"
                     for path in self.shots
                     if path.stat().st_size > self.MAX_SINGLE_KB * 1024]
        self.assertEqual(oversized, [],
                         f"run tests/optimize-screenshots.py (limit {self.MAX_SINGLE_KB}K each)")
        total = sum(path.stat().st_size for path in self.shots) // 1024
        self.assertLessEqual(total, self.MAX_TOTAL_KB,
                             f"screenshots total {total}K, budget {self.MAX_TOTAL_KB}K")

    def test_screenshots_are_palettised(self):
        # Catches a capture that was committed before the optimizer ran. The
        # size budget above is the check that matters and needs no dependency,
        # so this one steps aside when Pillow is not installed.
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        unoptimized = []
        for path in self.shots:
            with Image.open(path) as image:   # closed explicitly, or it leaks a handle
                if image.mode != "P":
                    unoptimized.append(path.name)
        self.assertEqual(unoptimized, [], "run tests/optimize-screenshots.py")

    def test_the_readme_shows_every_screenshot(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for path in self.shots:
            reference = f"docs/screenshots/{path.name}"
            self.assertIn(reference, readme, f"{path.name} is committed but not shown")


class ReadmeTests(unittest.TestCase):
    def setUp(self):
        self.readme = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_readme_covers_the_points_the_project_promises(self):
        import re
        flowed = re.sub(r"\s+", " ", self.readme).lower()
        missing = [term for term in ["flashstud", "ubuntu", "open source", "locally", "mit license"]
                   if term not in flowed]
        self.assertEqual(missing, [], "README does not mention these")

    def test_readme_links_resolve_to_files_in_the_repository(self):
        import re
        for target in re.findall(r"]\(([^)#][^)]*)\)", self.readme):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            self.assertTrue((ROOT / target).exists(), f"README links to missing {target}")


if __name__ == "__main__":
    unittest.main()
