#!/usr/bin/env python3
"""Serve FlashStud locally and sync subject-organized decks and practice packs."""

from __future__ import annotations

import argparse
import errno
import hashlib
import io
import json
import os
import sqlite3
import socket
import sys
import tempfile
import threading
import webbrowser
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

APP_DIR = Path(__file__).resolve().parent
DECK_DIR = APP_DIR / "decks"
PRACTICE_DIR = APP_DIR / "practice"
DECK_SUFFIXES = {".csv", ".tsv", ".txt", ".apkg"}


def read_only_uri(path: Path) -> str:
    """A SQLite file: URI that is valid on Windows as well as POSIX.

    Interpolating a Windows path directly produces "file:C:\\Users\\..." which
    SQLite cannot parse, and any space in the path breaks it everywhere.
    Path.as_uri() gives "file:///C:/Users/..." with the escaping already done.
    """
    return f"{path.resolve().as_uri()}?mode=ro"


def say(message: str) -> None:
    """Print without ever dying on the console encoding.

    A legacy Windows console is cp1252, so a deck named in Greek or Japanese
    raises UnicodeEncodeError. Losing a character beats losing the server.
    """
    stream = sys.stdout
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        print(message)
    except UnicodeEncodeError:
        print(message.encode(encoding, "replace").decode(encoding, "replace"))


def deck_paths() -> list[Path]:
    if not DECK_DIR.exists():
        return []
    return sorted(
        (path for path in DECK_DIR.rglob("*")
         if path.is_file() and not any(part.startswith(".") for part in path.relative_to(DECK_DIR).parts)
         and path.suffix.lower() in DECK_SUFFIXES),
        key=lambda item: item.relative_to(DECK_DIR).as_posix().casefold(),
    )


def practice_paths() -> list[Path]:
    if not PRACTICE_DIR.exists():
        return []
    return sorted(
        (path for path in PRACTICE_DIR.rglob("*.practice.json")
         if path.is_file() and not any(part.startswith(".") for part in path.relative_to(PRACTICE_DIR).parts)),
        key=lambda item: item.relative_to(PRACTICE_DIR).as_posix().casefold(),
    )


def deck_manifest() -> dict:
    digest = hashlib.sha256()
    entries = []
    for path in deck_paths():
        stat = path.stat()
        name = path.relative_to(DECK_DIR).as_posix()
        digest.update(name.encode("utf-8"))
        digest.update(str(stat.st_mtime_ns).encode("ascii"))
        digest.update(str(stat.st_size).encode("ascii"))
        parts = Path(name).parts
        entries.append({
            "name": name,
            "subject": parts[0] if len(parts) > 1 else "General",
            "title": path.stem,
            "mtime": stat.st_mtime,
            "size": stat.st_size,
        })
    return {"files": entries, "manifestHash": digest.hexdigest()}


def deck_payload() -> dict:
    manifest = deck_manifest()
    files = []
    for entry in manifest["files"]:
        path = DECK_DIR / entry["name"]
        data = path.read_bytes()
        if path.suffix.lower() == ".apkg":
            try:
                text = apkg_to_anki_text(data)
            except ApkgError as error:
                # One unreadable package must not take the whole library down.
                say(f"Skipping {entry['name']}: {error}")
                continue
        else:
            text = data.decode("utf-8-sig")
        files.append({
            "name": entry["name"],
            "title": entry["title"],
            "subject": entry["subject"],
            "text": text,
            "mtime": entry["mtime"],
            "size": len(data),
        })
    return {"files": files, "manifestHash": manifest["manifestHash"]}


def practice_manifest() -> dict:
    digest = hashlib.sha256()
    entries = []
    for path in practice_paths():
        stat = path.stat()
        name = path.relative_to(PRACTICE_DIR).as_posix()
        digest.update(name.encode("utf-8"))
        digest.update(str(stat.st_mtime_ns).encode("ascii"))
        digest.update(str(stat.st_size).encode("ascii"))
        entries.append({"name": name, "mtime": stat.st_mtime, "size": stat.st_size})
    return {"files": entries, "manifestHash": digest.hexdigest()}


def practice_payload() -> dict:
    manifest = practice_manifest()
    packs = []
    for entry in manifest["files"]:
        path = PRACTICE_DIR / entry["name"]
        pack = json.loads(path.read_text(encoding="utf-8-sig"))
        pack["sourceFile"] = entry["name"]
        packs.append(pack)
    return {"packs": packs, "manifestHash": manifest["manifestHash"]}


# --- Anki .apkg import ------------------------------------------------------
#
# An .apkg is a ZIP holding a SQLite collection, so zipfile and sqlite3 from
# the standard library are enough and the browser needs no extra code.
#
# Anki 2.1.50 and later write collection.anki21b, compressed with zstd, which
# the standard library cannot read before Python 3.14. Those packages get an
# explicit message pointing at Anki's "support older Anki versions" export
# option rather than an obscure failure.

APKG_MAX_BYTES = 50 * 1024 * 1024
LEGACY_COLLECTIONS = ("collection.anki21", "collection.anki2")
ZSTD_COLLECTION = "collection.anki21b"
FIELD_SEPARATOR = "\x1f"


class ApkgError(Exception):
    """A package that cannot be read, carrying a message meant for the user."""


def _deck_names(connection: sqlite3.Connection) -> dict[int, str]:
    """Deck id to name, across both collection schemas.

    Schema 18 and later keep decks in their own table. Older collections keep
    them as a JSON blob in the single col row.
    """
    try:
        rows = connection.execute("SELECT id, name FROM decks").fetchall()
        # Newer collections separate the parts of a nested name with \x1f.
        return {int(row[0]): str(row[1]).replace(FIELD_SEPARATOR, "::") for row in rows}
    except sqlite3.DatabaseError:
        pass
    try:
        raw = connection.execute("SELECT decks FROM col").fetchone()
        if not raw or not raw[0]:
            return {}
        return {int(key): str(value.get("name", "")) for key, value in json.loads(raw[0]).items()}
    except (sqlite3.DatabaseError, json.JSONDecodeError, AttributeError):
        return {}


def _collection_bytes(package: zipfile.ZipFile) -> bytes:
    names = set(package.namelist())
    for candidate in LEGACY_COLLECTIONS:
        if candidate in names:
            return package.read(candidate)
    if ZSTD_COLLECTION in names:
        raise ApkgError(
            "This .apkg uses Anki's newer compressed format. In Anki choose "
            "File > Export, pick Anki Deck Package, tick 'Support older Anki "
            "versions', and try again."
        )
    raise ApkgError("That file is not an Anki deck package: it holds no collection.")


def apkg_to_anki_text(data: bytes) -> str:
    """Convert package bytes into the plain-text export format Anki itself writes.

    Returning Anki's own text format means the browser reuses exactly the same
    import path as a file exported from Anki by hand, so there is one parser.
    """
    if len(data) > APKG_MAX_BYTES:
        raise ApkgError(f"That package is larger than the {APKG_MAX_BYTES // (1024 * 1024)} MB import limit.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            collection = _collection_bytes(package)
    except zipfile.BadZipFile:
        raise ApkgError("That file is not a readable .apkg package.") from None

    handle, temp_path = tempfile.mkstemp(suffix=".anki2")
    os.close(handle)
    try:
        Path(temp_path).write_bytes(collection)
        connection = sqlite3.connect(read_only_uri(Path(temp_path)), uri=True)
        try:
            decks = _deck_names(connection)
            try:
                notes = connection.execute(
                    "SELECT n.flds, n.tags, "
                    "       (SELECT c.did FROM cards c WHERE c.nid = n.id LIMIT 1) "
                    "FROM notes n ORDER BY n.id"
                ).fetchall()
            except sqlite3.DatabaseError as error:
                raise ApkgError(f"The collection inside the package could not be read: {error}") from None
        finally:
            connection.close()
    finally:
        Path(temp_path).unlink(missing_ok=True)

    lines = ["#separator:tab", "#html:true", "#deck column:3", "#tags column:4"]
    kept = 0
    for fields, tags, deck_id in notes:
        parts = str(fields or "").split(FIELD_SEPARATOR)
        if len(parts) < 2:
            continue
        question, answer = parts[0].strip(), parts[1].strip()
        if not question or not answer:
            continue
        deck = decks.get(int(deck_id), "") if deck_id is not None else ""
        # Tabs and newlines are the record separators of the text format.
        cell = lambda value: str(value).replace("\t", " ").replace("\r", " ").replace("\n", "<br>")
        lines.append("\t".join([cell(question), cell(answer), cell(deck), cell(str(tags or "").strip())]))
        kept += 1
    if not kept:
        raise ApkgError("No notes with both a front and a back were found in that package.")
    return "\n".join(lines) + "\n"


class FlashStudHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(APP_DIR), **kwargs)

    def do_GET(self):  # noqa: N802 - HTTP handler API
        request_path = urlparse(self.path).path
        if request_path in {"/api/decks", "/api/decks/manifest"}:
            try:
                payload = deck_manifest() if request_path.endswith("/manifest") else deck_payload()
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            except (OSError, UnicodeDecodeError) as error:
                body = json.dumps({"error": str(error)}).encode("utf-8")
                self.send_response(500)
            else:
                self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if request_path in {"/api/practice", "/api/practice/manifest"}:
            try:
                payload = practice_manifest() if request_path.endswith("/manifest") else practice_payload()
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
                body = json.dumps({"error": str(error)}).encode("utf-8")
                self.send_response(500)
            else:
                self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def do_POST(self):  # noqa: N802 - HTTP handler API
        if urlparse(self.path).path != "/api/import/apkg":
            self.send_error(404, "Not found")
            return
        # The browser posts the raw bytes with the name in a header, which
        # avoids a multipart parser for a single-file upload.
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.send_json({"error": "No file was uploaded."}, status=400)
            return
        if length > APKG_MAX_BYTES:
            self.send_json({"error": f"That package is larger than the {APKG_MAX_BYTES // (1024 * 1024)} MB import limit."}, status=413)
            return
        name = self.headers.get("X-Filename") or "Anki import.apkg"
        try:
            text = apkg_to_anki_text(self.rfile.read(length))
        except ApkgError as error:
            self.send_json({"error": str(error)}, status=400)
            return
        except Exception as error:  # noqa: BLE001 - report, never crash the server
            self.send_json({"error": f"The package could not be read: {error}"}, status=500)
            return
        title = Path(name).stem or "Anki import"
        self.send_json({"files": [{"name": name, "title": title, "subject": "Anki", "text": text}]})

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def flashstud_already_serving(host: str, port: int) -> bool:
    """Whether the thing holding this port is another copy of this server."""
    chunks, total = [], 0
    try:
        with socket.create_connection((host, port), timeout=1.5) as connection:
            connection.settimeout(1.5)
            connection.sendall(
                f"GET /api/decks/manifest HTTP/1.0\r\nHost: {host}\r\n\r\n".encode("ascii"))
            # The headers and the body arrive in separate packets, so one recv
            # returns the status line and nothing that identifies the server.
            # HTTP/1.0 means the far end closes when it is done.
            while total < 16384:
                chunk = connection.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
    except OSError:
        return False
    reply = b"".join(chunks)
    return b"200" in reply.split(b"\r\n", 1)[0] and b"manifestHash" in reply


def main() -> int:
    parser = argparse.ArgumentParser(description="Run FlashStud with automatic deck-folder sync.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}/index.html"
    try:
        server = ThreadingHTTPServer((args.host, args.port), FlashStudHandler)
    except OSError as error:
        if error.errno not in (errno.EADDRINUSE, errno.EACCES):
            say(f"FlashStud could not start: {error}")
            return 1
        # The port is part of the browser storage origin, so moving to a free
        # one would hide the decks and progress saved on the usual address.
        # Better to reuse the running copy, or say plainly what is in the way.
        if flashstud_already_serving(args.host, args.port):
            say(f"FlashStud is already running at {url}")
            if not args.no_browser:
                webbrowser.open(url)
            return 0
        say(f"Port {args.port} is already used by another program.")
        say("Close it, or start FlashStud on another port with:")
        say(f"    python3 flashstud_server.py --port {args.port + 1}")
        say("Decks and progress are saved per address, so a different port")
        say("starts an empty library. Use the same port each time.")
        return 1

    host, port = server.server_address[:2]
    say(f"FlashStud is running at http://{host}:{port}/index.html")
    say("Press Ctrl+C to stop it.")
    if not args.no_browser:
        threading.Timer(0.4, webbrowser.open, args=(f"http://{host}:{port}/index.html",)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        say("\nFlashStud stopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
