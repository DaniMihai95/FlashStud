# Items to fill: 0
"""Tests for the FlashStud sync server.

The server module resolves its deck and practice folders at import time from
its own location, so every test points those globals at a temporary tree and
restores them afterwards.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import flashstud_server as server  # noqa: E402


class TempTreeTestCase(unittest.TestCase):
    """Redirects the server at a scratch app folder for the duration of a test."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="flashstud-test-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.originals = (server.APP_DIR, server.DECK_DIR, server.PRACTICE_DIR)
        self.addCleanup(self.restore)
        server.APP_DIR = self.root
        server.DECK_DIR = self.root / "decks"
        server.PRACTICE_DIR = self.root / "practice"

    def restore(self):
        server.APP_DIR, server.DECK_DIR, server.PRACTICE_DIR = self.originals

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class DeckDiscoveryTests(TempTreeTestCase):
    def test_no_deck_folder_yields_nothing(self):
        self.assertEqual(server.deck_paths(), [])
        self.assertEqual(server.deck_manifest()["files"], [])

    def test_finds_every_supported_suffix_in_every_subject(self):
        self.write("decks/Geography/capitals.csv", "question,answer\na,b\n")
        self.write("decks/Statistics/spread.tsv", "question\tanswer\na\tb\n")
        self.write("decks/Statistics/notes.txt", "Q: a\nA: b\n")
        names = [path.name for path in server.deck_paths()]
        self.assertEqual(sorted(names), ["capitals.csv", "notes.txt", "spread.tsv"])

    def test_ignores_unsupported_suffixes_and_dot_folders(self):
        self.write("decks/Geography/capitals.csv", "question,answer\na,b\n")
        self.write("decks/Geography/README.md", "not a deck")
        self.write("decks/Geography/notes.json", "{}")
        self.write("decks/.hidden/secret.csv", "question,answer\na,b\n")
        self.write("decks/Geography/.draft.csv", "question,answer\na,b\n")
        names = [path.name for path in server.deck_paths()]
        self.assertEqual(names, ["capitals.csv"])

    def test_paths_are_sorted_case_insensitively(self):
        for name in ["decks/b/zebra.csv", "decks/a/Apple.csv", "decks/a/banana.csv"]:
            self.write(name, "question,answer\na,b\n")
        relative = [p.relative_to(server.DECK_DIR).as_posix() for p in server.deck_paths()]
        self.assertEqual(relative, ["a/Apple.csv", "a/banana.csv", "b/zebra.csv"])

    def test_subject_comes_from_the_folder_and_defaults_to_general(self):
        self.write("decks/Geography/capitals.csv", "question,answer\na,b\n")
        self.write("decks/loose.csv", "question,answer\na,b\n")
        subjects = {entry["title"]: entry["subject"] for entry in server.deck_manifest()["files"]}
        self.assertEqual(subjects, {"capitals": "Geography", "loose": "General"})


class ManifestTests(TempTreeTestCase):
    def test_hash_is_stable_when_nothing_changes(self):
        self.write("decks/Geography/capitals.csv", "question,answer\na,b\n")
        self.assertEqual(server.deck_manifest()["manifestHash"], server.deck_manifest()["manifestHash"])

    def test_hash_changes_when_a_deck_changes(self):
        path = self.write("decks/Geography/capitals.csv", "question,answer\na,b\n")
        before = server.deck_manifest()["manifestHash"]
        path.write_text("question,answer\na,b\nc,d\n", encoding="utf-8")
        self.assertNotEqual(before, server.deck_manifest()["manifestHash"])

    def test_hash_changes_when_a_deck_is_added_or_removed(self):
        self.write("decks/Geography/capitals.csv", "question,answer\na,b\n")
        before = server.deck_manifest()["manifestHash"]
        extra = self.write("decks/Geography/rivers.csv", "question,answer\nc,d\n")
        added = server.deck_manifest()["manifestHash"]
        self.assertNotEqual(before, added)
        extra.unlink()
        self.assertEqual(before, server.deck_manifest()["manifestHash"])

    def test_renaming_a_deck_changes_the_hash(self):
        path = self.write("decks/Geography/capitals.csv", "question,answer\na,b\n")
        before = server.deck_manifest()["manifestHash"]
        path.rename(path.with_name("cities.csv"))
        self.assertNotEqual(before, server.deck_manifest()["manifestHash"])


class PayloadTests(TempTreeTestCase):
    def test_payload_carries_deck_text_and_metadata(self):
        self.write("decks/Geography/capitals.csv", "question,answer\nLisbon?,Portugal\n")
        payload = server.deck_payload()
        self.assertEqual(payload["manifestHash"], server.deck_manifest()["manifestHash"])
        entry = payload["files"][0]
        self.assertEqual(entry["name"], "Geography/capitals.csv")
        self.assertEqual(entry["subject"], "Geography")
        self.assertEqual(entry["title"], "capitals")
        self.assertIn("Lisbon?,Portugal", entry["text"])

    def test_byte_order_mark_is_stripped(self):
        path = self.root / "decks" / "Geography" / "capitals.csv"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\xef\xbb\xbfquestion,answer\na,b\n")
        self.assertTrue(server.deck_payload()["files"][0]["text"].startswith("question"))

    def test_non_ascii_survives_the_round_trip(self):
        self.write("decks/Geography/cafes.csv", "question,answer\nJazz Café?,Paris\n")
        text = server.deck_payload()["files"][0]["text"]
        self.assertIn("Jazz Café?", text)

    def test_practice_packs_report_their_source_file(self):
        self.write("practice/Statistics/01_intro.practice.json",
                   json.dumps({"id": "intro", "subject": "Statistics", "title": "Intro", "tasks": []}))
        packs = server.practice_payload()["packs"]
        self.assertEqual(len(packs), 1)
        self.assertEqual(packs[0]["sourceFile"], "Statistics/01_intro.practice.json")
        self.assertEqual(packs[0]["title"], "Intro")

    def test_only_practice_json_files_are_collected(self):
        self.write("practice/Statistics/01_intro.practice.json",
                   json.dumps({"id": "intro", "tasks": []}))
        self.write("practice/Statistics/notes.json", json.dumps({"id": "nope"}))
        self.assertEqual(len(server.practice_payload()["packs"]), 1)


class HttpTests(TempTreeTestCase):
    def setUp(self):
        super().setUp()
        self.write("decks/Geography/capitals.csv", "question,answer\nLisbon?,Portugal\n")
        self.write("practice/Statistics/01_intro.practice.json",
                   json.dumps({"id": "intro", "subject": "Statistics", "title": "Intro", "tasks": []}))
        self.write("index.html", "<!doctype html><title>FlashStud</title>")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), server.FlashStudHandler)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as response:
            return response, response.read()

    def test_deck_endpoint_returns_json(self):
        response, body = self.get("/api/decks")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        payload = json.loads(body)
        self.assertEqual(payload["files"][0]["subject"], "Geography")

    def test_manifest_endpoint_omits_deck_text(self):
        _, body = self.get("/api/decks/manifest")
        payload = json.loads(body)
        self.assertNotIn("text", payload["files"][0])
        self.assertIn("manifestHash", payload)

    def test_practice_endpoints(self):
        _, body = self.get("/api/practice")
        self.assertEqual(json.loads(body)["packs"][0]["title"], "Intro")
        _, manifest = self.get("/api/practice/manifest")
        self.assertEqual(json.loads(manifest)["files"][0]["name"], "Statistics/01_intro.practice.json")

    def test_query_strings_still_reach_the_api(self):
        response, body = self.get("/api/decks?cachebust=1")
        self.assertEqual(response.status, 200)
        self.assertIn("files", json.loads(body))

    def test_static_files_are_served(self):
        response, body = self.get("/index.html")
        self.assertEqual(response.status, 200)
        self.assertIn(b"FlashStud", body)

    def test_device_sync_seeds_existing_data_and_keeps_deletions_on_retry(self):
        private_dir = tempfile.TemporaryDirectory()
        self.addCleanup(private_dir.cleanup)
        self.addCleanup(setattr, server, "SYNC_FILE", server.SYNC_FILE)
        server.SYNC_FILE = Path(private_dir.name) / "shared.json"

        def post(client, changes):
            batch = json.dumps({"client": client, "changes": changes}).encode()
            request = urllib.request.Request(self.base + "/api/sync", data=batch,
                                             headers={"Content-Type": "application/json", "Origin": self.base})
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.load(response)

        first = "a" * 24
        second = "b" * 24
        saved = [[1, "notes", "one", "Original note", True]]
        self.assertEqual(post(first, saved)["records"]["notes"]["one"], "Original note")
        deletion = post(second, [[1, "notes", "one", None, False]])
        self.assertEqual(post(first, saved)["revision"], deletion["revision"])
        merged = post("c" * 24, [[1, "notes", "one", "Stale", True],
                                 [2, "notes", "two", "Other note", True]])
        self.assertEqual(merged["records"]["notes"], {"one": None, "two": "Other note"})
        response, body = self.get("/api/sync?since=%d" % merged["revision"])
        self.assertEqual((response.status, body), (204, b""))

    def test_missing_file_is_a_404(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get("/nope.html")
        self.assertEqual(caught.exception.code, 404)

    def test_a_broken_practice_pack_reports_an_error_instead_of_crashing(self):
        self.write("practice/Statistics/02_broken.practice.json", "{ not json")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get("/api/practice")
        self.assertEqual(caught.exception.code, 500)
        self.assertIn("error", json.loads(caught.exception.read()))


if __name__ == "__main__":
    unittest.main()
