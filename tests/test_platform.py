"""Checks that keep FlashStud runnable on Windows and macOS, not only Linux.

Most of these cannot be run on the other platform from here, so they assert on
the things that actually break a cross-platform launch: line endings, the way a
file path is turned into a SQLite URI, console encoding, and whether the
launchers explain themselves when Python is missing.
"""

from __future__ import annotations

import io
import socket
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import flashstud_server as server  # noqa: E402


class LineEndingTests(unittest.TestCase):
    """cmd.exe can choke on a .bat with Unix endings; sh always chokes on CRLF."""

    def test_gitattributes_pins_the_endings_that_matter(self):
        text = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("*.bat text eol=crlf", text)
        self.assertIn("*.sh text eol=lf", text)
        self.assertIn("*.command text eol=lf", text)

    def test_the_windows_launcher_uses_windows_line_endings(self):
        data = (ROOT / "start_flashstud.bat").read_bytes()
        self.assertIn(b"\r\n", data)
        # Every line feed must belong to a CRLF pair, with none left on its own.
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))

    def test_the_unix_launchers_have_no_carriage_returns(self):
        for name in ["start_flashstud.sh", "start_flashstud.command", "flashstud_server.py"]:
            self.assertNotIn(b"\r", (ROOT / name).read_bytes(), f"{name} has CRLF endings")

    def test_the_unix_launchers_start_with_a_shebang(self):
        for name in ["start_flashstud.sh", "start_flashstud.command"]:
            self.assertTrue((ROOT / name).read_bytes().startswith(b"#!/usr/bin/env sh"), name)


class WindowsLauncherTests(unittest.TestCase):
    def setUp(self):
        self.bat = (ROOT / "start_flashstud.bat").read_text(encoding="ascii")

    def test_it_tries_the_py_launcher_before_bare_python(self):
        self.assertLess(self.bat.index("py -3"), self.bat.index("python --version"))

    def test_it_keeps_the_window_open_on_failure(self):
        # Without pause the console window vanishes and the student sees nothing.
        self.assertGreaterEqual(self.bat.count("pause"), 2)

    def test_it_explains_how_to_install_python(self):
        self.assertIn("python.org", self.bat)
        self.assertIn("Add python.exe to PATH", self.bat)

    def test_it_runs_the_server_from_its_own_folder(self):
        self.assertIn('cd /d "%~dp0"', self.bat)
        self.assertIn("flashstud_server.py", self.bat)

    def test_it_passes_arguments_through(self):
        self.assertIn("%*", self.bat)


class UnixLauncherTests(unittest.TestCase):
    def test_the_launcher_rejects_python_2(self):
        text = (ROOT / "start_flashstud.sh").read_text(encoding="utf-8")
        self.assertIn("sys.version_info", text)

    def test_it_names_the_install_route_for_each_platform(self):
        text = (ROOT / "start_flashstud.sh").read_text(encoding="utf-8")
        self.assertIn("Darwin", text)
        self.assertIn("xcode-select --install", text)
        self.assertIn("apt install python3", text)

    def test_the_mac_entry_point_says_how_to_restore_the_executable_bit(self):
        # Downloading the repo as a ZIP drops the bit and Finder then refuses.
        text = (ROOT / "start_flashstud.command").read_text(encoding="utf-8")
        self.assertIn("chmod +x", text)


class SqliteUriTests(unittest.TestCase):
    """An .apkg is opened through a file: URI, which is where Windows bites."""

    def test_a_plain_path_becomes_a_triple_slash_uri(self):
        uri = server.read_only_uri(Path("/tmp/deck.anki2"))
        self.assertTrue(uri.startswith("file:///"), uri)
        self.assertTrue(uri.endswith("?mode=ro"), uri)

    def test_spaces_are_escaped(self):
        # Windows temp paths sit under the user's name, which often has a space.
        uri = server.read_only_uri(Path("/tmp/my decks/a b.anki2"))
        self.assertIn("%20", uri)
        self.assertNotIn(" ", uri)

    def test_a_windows_path_would_not_carry_backslashes(self):
        # Documents the shape the Windows branch produces. Interpolating the
        # path directly gives "file:C:\Users\..." which SQLite cannot parse.
        uri = PureWindowsPath(r"C:\Users\A Student\AppData\Local\Temp\d.anki2").as_uri()
        self.assertTrue(uri.startswith("file:///C:/"), uri)
        self.assertNotIn("\\", uri)

    def test_the_reader_actually_opens_a_package_through_that_uri(self):
        from test_anki import FIELD_SEPARATOR, build_apkg, build_collection
        collection = build_collection([(f"Q{FIELD_SEPARATOR}A", "", 1)])
        self.assertIn("Q\tA", server.apkg_to_anki_text(build_apkg(collection)))


class ConsoleEncodingTests(unittest.TestCase):
    """A legacy Windows console is cp1252 and cannot print every deck name."""

    def run_say(self, message, encoding):
        buffer = io.BytesIO()
        stream = io.TextIOWrapper(buffer, encoding=encoding, errors="strict")
        original = sys.stdout
        sys.stdout = stream
        try:
            server.say(message)
            stream.flush()
        finally:
            sys.stdout = original
        return buffer.getvalue()

    def test_an_unencodable_deck_name_does_not_raise(self):
        written = self.run_say("Skipping 日本語.apkg: broken", "cp1252")
        self.assertTrue(written, "nothing was written")

    def test_text_the_console_can_encode_is_unchanged(self):
        self.assertIn(b"Espanol", self.run_say("Espanol", "cp1252"))

    def test_utf8_consoles_keep_every_character(self):
        self.assertIn("日本語".encode("utf-8"), self.run_say("日本語", "utf-8"))


class PortInUseTests(unittest.TestCase):
    """The port is part of the browser storage origin, so it must not drift."""

    def test_a_running_flashstud_is_recognised(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.FlashStudHandler)
        self.addCleanup(httpd.server_close)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(httpd.shutdown)
        self.assertTrue(server.flashstud_already_serving("127.0.0.1", httpd.server_address[1]))

    def test_some_other_program_on_the_port_is_not_mistaken_for_flashstud(self):
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        self.addCleanup(listener.close)
        self.assertFalse(server.flashstud_already_serving("127.0.0.1", listener.getsockname()[1]))

    def test_a_closed_port_is_not_flashstud(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        self.assertFalse(server.flashstud_already_serving("127.0.0.1", port))


if __name__ == "__main__":
    unittest.main()
