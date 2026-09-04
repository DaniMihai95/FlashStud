"""Tests for reading Anki .apkg packages.

Anki packages are a ZIP around a SQLite collection, so each test builds one
from scratch rather than committing a binary fixture. Both collection schemas
are covered: the modern decks table and the older JSON blob in col.
"""

from __future__ import annotations

import io
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import flashstud_server as server  # noqa: E402

FIELD_SEPARATOR = "\x1f"


def build_collection(notes, *, modern_schema: bool = True, decks=None) -> bytes:
    """A SQLite collection holding just the tables the reader touches.

    notes: (fields, tags, deck_id) triples, fields already joined by \x1f.
    """
    decks = decks or {1: "Default"}
    with tempfile.NamedTemporaryFile(suffix=".anki2", delete=False) as handle:
        path = Path(handle.name)
    try:
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, flds TEXT, tags TEXT)")
        connection.execute("CREATE TABLE cards (id INTEGER PRIMARY KEY, nid INTEGER, did INTEGER)")
        if modern_schema:
            connection.execute("CREATE TABLE decks (id INTEGER PRIMARY KEY, name TEXT)")
            for deck_id, name in decks.items():
                # Newer collections join nested deck names with \x1f.
                connection.execute("INSERT INTO decks VALUES (?, ?)",
                                   (deck_id, name.replace("::", FIELD_SEPARATOR)))
        else:
            connection.execute("CREATE TABLE col (id INTEGER PRIMARY KEY, decks TEXT)")
            blob = {str(key): {"name": value} for key, value in decks.items()}
            connection.execute("INSERT INTO col VALUES (1, ?)", (json.dumps(blob),))
        for index, (fields, tags, deck_id) in enumerate(notes, start=1):
            connection.execute("INSERT INTO notes VALUES (?, ?, ?)", (index, fields, tags))
            connection.execute("INSERT INTO cards VALUES (?, ?, ?)", (index, index, deck_id))
        connection.commit()
        connection.close()
        return path.read_bytes()
    finally:
        path.unlink(missing_ok=True)


def build_apkg(collection: bytes | None = None, *, name: str = "collection.anki21",
               extra: dict | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        if collection is not None:
            package.writestr(name, collection)
        package.writestr("media", "{}")
        for filename, content in (extra or {}).items():
            package.writestr(filename, content)
    return buffer.getvalue()


def parse_rows(text: str) -> list[list[str]]:
    """The data rows of an Anki text export, directives dropped."""
    return [line.split("\t") for line in text.splitlines() if line and not line.startswith("#")]


class ConversionTests(unittest.TestCase):
    def test_fields_split_on_the_field_separator(self):
        collection = build_collection([(f"Front{FIELD_SEPARATOR}Back", "", 1)])
        rows = parse_rows(server.apkg_to_anki_text(build_apkg(collection)))
        self.assertEqual(rows[0][0], "Front")
        self.assertEqual(rows[0][1], "Back")

    def test_output_declares_the_columns_anki_reads_back(self):
        collection = build_collection([(f"Front{FIELD_SEPARATOR}Back", "", 1)])
        text = server.apkg_to_anki_text(build_apkg(collection))
        for directive in ["#separator:tab", "#html:true", "#deck column:3", "#tags column:4"]:
            self.assertIn(directive, text)

    def test_nested_deck_names_survive_the_modern_schema(self):
        collection = build_collection([(f"Q{FIELD_SEPARATOR}A", "", 7)],
                                      decks={7: "Languages::Spanish::Verbs"})
        rows = parse_rows(server.apkg_to_anki_text(build_apkg(collection)))
        self.assertEqual(rows[0][2], "Languages::Spanish::Verbs")

    def test_deck_names_are_read_from_the_older_json_schema(self):
        collection = build_collection([(f"Q{FIELD_SEPARATOR}A", "", 3)],
                                      modern_schema=False, decks={3: "Biology::Cells"})
        rows = parse_rows(server.apkg_to_anki_text(build_apkg(collection)))
        self.assertEqual(rows[0][2], "Biology::Cells")

    def test_tags_are_carried_through(self):
        collection = build_collection([(f"Q{FIELD_SEPARATOR}A", "exam chapter1", 1)])
        rows = parse_rows(server.apkg_to_anki_text(build_apkg(collection)))
        self.assertEqual(rows[0][3], "exam chapter1")

    def test_extra_fields_beyond_the_first_two_are_ignored(self):
        fields = FIELD_SEPARATOR.join(["Front", "Back", "Extra", "More"])
        rows = parse_rows(server.apkg_to_anki_text(build_apkg(build_collection([(fields, "", 1)]))))
        self.assertEqual(rows[0][:2], ["Front", "Back"])

    def test_newlines_and_tabs_cannot_break_the_row_format(self):
        fields = f"Line one\nLine two{FIELD_SEPARATOR}Tabbed\there"
        text = server.apkg_to_anki_text(build_apkg(build_collection([(fields, "", 1)])))
        rows = parse_rows(text)
        self.assertEqual(len(rows), 1, "a newline inside a field split the record")
        self.assertEqual(rows[0][0], "Line one<br>Line two")
        self.assertNotIn("\t", rows[0][1])

    def test_notes_missing_a_side_are_skipped(self):
        notes = [(f"Q1{FIELD_SEPARATOR}A1", "", 1),
                 (f"{FIELD_SEPARATOR}Orphan answer", "", 1),
                 ("NoSeparatorAtAll", "", 1),
                 (f"Q2{FIELD_SEPARATOR}A2", "", 1)]
        rows = parse_rows(server.apkg_to_anki_text(build_apkg(build_collection(notes))))
        self.assertEqual([row[0] for row in rows], ["Q1", "Q2"])

    def test_note_order_is_preserved(self):
        notes = [(f"Q{index}{FIELD_SEPARATOR}A{index}", "", 1) for index in range(1, 6)]
        rows = parse_rows(server.apkg_to_anki_text(build_apkg(build_collection(notes))))
        self.assertEqual([row[0] for row in rows], [f"Q{index}" for index in range(1, 6)])

    def test_the_legacy_collection_name_is_also_accepted(self):
        collection = build_collection([(f"Q{FIELD_SEPARATOR}A", "", 1)])
        rows = parse_rows(server.apkg_to_anki_text(build_apkg(collection, name="collection.anki2")))
        self.assertEqual(rows[0][0], "Q")


class ConversionFailureTests(unittest.TestCase):
    def assertMessage(self, data: bytes, fragment: str):
        with self.assertRaises(server.ApkgError) as caught:
            server.apkg_to_anki_text(data)
        self.assertIn(fragment.casefold(), str(caught.exception).casefold())

    def test_a_zstd_package_explains_the_legacy_export_option(self):
        package = build_apkg(b"not readable", name="collection.anki21b")
        self.assertMessage(package, "support older Anki versions")

    def test_a_package_without_a_collection_is_rejected(self):
        self.assertMessage(build_apkg(None), "no collection")

    def test_a_file_that_is_not_a_zip_is_rejected(self):
        self.assertMessage(b"this is plainly not a zip archive", "not a readable")

    def test_a_package_with_no_usable_notes_is_rejected(self):
        collection = build_collection([(f"{FIELD_SEPARATOR}", "", 1)])
        self.assertMessage(build_apkg(collection), "no notes")

    def test_an_oversized_package_is_rejected_before_being_unzipped(self):
        self.assertMessage(b"x" * (server.APKG_MAX_BYTES + 1), "import limit")


class UploadEndpointTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="flashstud-anki-"))
        self.originals = (server.APP_DIR, server.DECK_DIR, server.PRACTICE_DIR)
        self.addCleanup(self.restore)
        server.APP_DIR = self.root
        server.DECK_DIR = self.root / "decks"
        server.PRACTICE_DIR = self.root / "practice"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), server.FlashStudHandler)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

    def restore(self):
        import shutil
        server.APP_DIR, server.DECK_DIR, server.PRACTICE_DIR = self.originals
        shutil.rmtree(self.root, ignore_errors=True)

    def post(self, path: str, body: bytes, filename: str = "Spanish.apkg"):
        request = urllib.request.Request(self.base + path, data=body, method="POST",
                                         headers={"Content-Type": "application/octet-stream",
                                                  "X-Filename": filename})
        with urllib.request.urlopen(request, timeout=10) as response:
            return response, json.loads(response.read())

    def test_a_package_uploads_and_comes_back_as_deck_text(self):
        collection = build_collection([(f"Hola{FIELD_SEPARATOR}Hello", "greeting", 4)],
                                      decks={4: "Spanish::Basics"})
        response, payload = self.post("/api/import/apkg", build_apkg(collection))
        self.assertEqual(response.status, 200)
        entry = payload["files"][0]
        self.assertEqual(entry["title"], "Spanish")
        self.assertEqual(entry["subject"], "Anki")
        self.assertIn("Hola\tHello\tSpanish::Basics\tgreeting", entry["text"])

    def test_an_unreadable_package_returns_a_message_not_a_crash(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/import/apkg", b"nonsense")
        self.assertEqual(caught.exception.code, 400)
        self.assertIn("error", json.loads(caught.exception.read()))

    def test_an_empty_upload_is_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/import/apkg", b"")
        self.assertEqual(caught.exception.code, 400)

    def test_an_oversized_upload_is_refused_by_content_length(self):
        request = urllib.request.Request(self.base + "/api/import/apkg", data=b"x" * 32,
                                         method="POST", headers={"Content-Length": "999999999"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(caught.exception.code, 413)

    def test_posting_anywhere_else_is_a_404(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.post("/api/import/nope", b"data")
        self.assertEqual(caught.exception.code, 404)


class SyncedPackageTests(unittest.TestCase):
    """An .apkg dropped into decks/<subject>/ is converted by the folder sync."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="flashstud-anki-sync-"))
        self.originals = (server.APP_DIR, server.DECK_DIR, server.PRACTICE_DIR)
        self.addCleanup(self.restore)
        server.APP_DIR = self.root
        server.DECK_DIR = self.root / "decks"
        server.PRACTICE_DIR = self.root / "practice"
        (self.root / "decks" / "Spanish").mkdir(parents=True)

    def restore(self):
        import shutil
        server.APP_DIR, server.DECK_DIR, server.PRACTICE_DIR = self.originals
        shutil.rmtree(self.root, ignore_errors=True)

    def test_a_synced_package_is_served_as_anki_text(self):
        collection = build_collection([(f"Hola{FIELD_SEPARATOR}Hello", "", 1)])
        (server.DECK_DIR / "Spanish" / "Basics.apkg").write_bytes(build_apkg(collection))
        payload = server.deck_payload()
        self.assertEqual(len(payload["files"]), 1)
        self.assertEqual(payload["files"][0]["subject"], "Spanish")
        self.assertIn("#separator:tab", payload["files"][0]["text"])

    def test_one_unreadable_package_does_not_hide_the_rest_of_the_library(self):
        collection = build_collection([(f"Hola{FIELD_SEPARATOR}Hello", "", 1)])
        (server.DECK_DIR / "Spanish" / "Good.apkg").write_bytes(build_apkg(collection))
        (server.DECK_DIR / "Spanish" / "Broken.apkg").write_bytes(b"not a zip at all")
        (server.DECK_DIR / "Spanish" / "Plain.csv").write_text("question,answer\na,b\n", encoding="utf-8")
        names = [entry["name"] for entry in server.deck_payload()["files"]]
        self.assertIn("Spanish/Good.apkg", names)
        self.assertIn("Spanish/Plain.csv", names)
        self.assertNotIn("Spanish/Broken.apkg", names)


if __name__ == "__main__":
    unittest.main()
