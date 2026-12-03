#!/usr/bin/env python3
# Items to fill: 0
"""Serve FlashStud locally and sync subject-organized decks and practice packs."""

from __future__ import annotations

import argparse
import errno
import hashlib
import io
import json
import os
import re
import sqlite3
import socket
import sys
import tempfile
import threading
import webbrowser
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

APP_DIR = Path(__file__).resolve().parent
DECK_DIR = APP_DIR / "decks"
PRACTICE_DIR = APP_DIR / "practice"
DECK_SUFFIXES = {".csv", ".tsv", ".txt", ".apkg"}
SUBJECTS = None
SYNC_FILE = None
SYNC_LOCK = threading.Lock()
SYNC_LIMIT = 32 * 1024 * 1024
SYNC_GROUPS = {
    "decks", "cards", "ratings", "histories", "quizzes", "settings", "preferences",
    "customColors", "labels", "notes", "bookmarks", "categoryColors", "practiceProgress",
    "listeningProgress", "focusSessions", "goals", "watch", "watchCompleted",
}
APP_ASSETS = {"/", "/index.html", "/manifest.json", "/icon-180.png",
              "/icon-192.png", "/icon-512.png", "/icon-512-maskable.png", "/favicon.ico",
              "/ctai-watch.js", "/ctai-watch.css", "/flashstud-sync.js"}


def read_sync_state() -> dict:
    try:
        with SYNC_FILE.open(encoding="utf-8") as source:
            return json.load(source)
    except FileNotFoundError:
        return {"revision": 0, "records": {}, "clients": {}}


def write_sync_state(state: dict) -> None:
    # Keep the previous state intact until the complete update is on disk.
    target = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=SYNC_FILE.parent,
                                         prefix=".flashstud-", delete=False)
    temporary = Path(target.name)
    try:
        with target:
            json.dump(state, target, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
            target.flush()
            os.fsync(target.fileno())
        temporary.replace(SYNC_FILE)
    finally:
        temporary.unlink(missing_ok=True)


def validate_sync_batch(batch: dict) -> None:
    if not isinstance(batch, dict) or not re.fullmatch(r"[a-z0-9-]{16,80}", str(batch.get("client", ""))):
        raise ValueError("Invalid sync client.")
    changes = batch.get("changes")
    if not isinstance(changes, list):
        raise ValueError("Missing changes.")
    previous = 0
    for change in changes:
        if not isinstance(change, list) or len(change) != 5:
            raise ValueError("Invalid change.")
        sequence, group, key, value, seed = change
        if (type(sequence) is not int or not previous < sequence <= 2**53 - 1
                or not isinstance(group, str) or group not in SYNC_GROUPS
                or not isinstance(key, str) or not key or len(key) > 2048
                or type(seed) is not bool):
            raise ValueError("Invalid change.")
        previous = sequence


def apply_sync_batch(state: dict, batch: dict) -> None:
    client = batch["client"]
    acknowledged = state["clients"].get(client, 0)
    for sequence, group, key, value, seed in batch["changes"]:
        if sequence <= acknowledged:
            continue
        records = state["records"].setdefault(group, {})
        # A newly connected device contributes its existing records. Keep
        # deletions so a browser with an older cache cannot restore them.
        if not seed or key not in records:
            records[key] = value
        state["clients"][client] = sequence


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
         and (SUBJECTS is None or path.relative_to(DECK_DIR).parts[0] in SUBJECTS)
         and path.suffix.lower() in DECK_SUFFIXES),
        key=lambda item: item.relative_to(DECK_DIR).as_posix().casefold(),
    )


def practice_paths() -> list[Path]:
    if not PRACTICE_DIR.exists():
        return []
    return sorted(
        (path for path in PRACTICE_DIR.rglob("*.practice.*")
         if path.is_file() and path.name.endswith((".practice.json", ".practice.md"))
         and (SUBJECTS is None or path.relative_to(PRACTICE_DIR).parts[0] in SUBJECTS)
         and not any(part.startswith(".") for part in path.relative_to(PRACTICE_DIR).parts)),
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
    paths = practice_paths()
    for path in paths:
        stat = path.stat()
        name = path.relative_to(PRACTICE_DIR).as_posix()
        digest.update(name.encode("utf-8"))
        digest.update(str(stat.st_mtime_ns).encode("ascii"))
        digest.update(str(stat.st_size).encode("ascii"))
        entries.append({"name": name, "mtime": stat.st_mtime, "size": stat.st_size})
    for directory in sorted({path.parent for path in paths}):
        for path in sorted(directory.iterdir()):
            if path.is_file() and (path.name == "ctai.watch.json"
                                   or path.name.endswith((".listen.md", ".listen.mp3"))
                                   or re.fullmatch(r"(?:learn|exam)-[a-z0-9-]+\.png", path.name)):
                stat = path.stat()
                digest.update(str(path.relative_to(PRACTICE_DIR)).encode("utf-8"))
                digest.update(str((stat.st_mtime_ns, stat.st_size)).encode("ascii"))
    return {"files": entries, "manifestHash": digest.hexdigest()}


def markdown_practice(text: str, name: str) -> dict:
    """Read a heading, instructions, and question sections with marking points."""
    header, *sections = text.split("\n## ")
    heading, _, description = header.strip().partition("\n")
    if not heading.startswith("# ") or not sections:
        raise ValueError(f"Missing title or question sections in {name}")
    tasks = []
    for index, section in enumerate(sections, 1):
        title, _, body = section.partition("\n")
        prompt, marker, solution = body.partition("\n### Marking points\n")
        if not (title.strip() and prompt.strip() and marker and solution.strip()):
            raise ValueError(f"Incomplete question {index} in {name}")
        tasks.append({
            "id": f"q{index}", "title": title.strip(),
            "prompt": prompt.strip(), "solution": solution.strip(),
        })
    instructions = []
    pack = {"title": heading[2:].strip(), "tasks": tasks}
    for line in description.splitlines():
        if line.startswith("Study path: "):
            pack["dashboardShortcut"] = {"label": line[len("Study path: "):], "mode": "guided"}
        elif line.startswith("Shortcut: "):
            pack["dashboardShortcut"] = {"label": line[len("Shortcut: "):]}
        elif not line.startswith("Items to fill:"):
            instructions.append(line)
    pack["description"] = "\n".join(instructions).strip()
    return pack


def practice_payload() -> dict:
    manifest = practice_manifest()
    packs = []
    for entry in manifest["files"]:
        name = entry["name"]
        path = PRACTICE_DIR / name
        text = path.read_text(encoding="utf-8-sig")
        pack = markdown_practice(text, name) if path.suffix == ".md" else json.loads(text)
        pack.setdefault("id", name)
        pack.setdefault("subject", Path(name).parts[0] if "/" in name else "General")
        pack["sourceFile"] = name
        if pack.get("dashboardShortcut", {}).get("mode") == "guided":
            pack["listening"] = listening_episodes(path.parent)
            if pack["subject"] == "CTAI" and (path.parent / "ctai.watch.json").is_file():
                pack["presentation"] = True
        packs.append(pack)
    return {"packs": packs, "manifestHash": manifest["manifestHash"]}


def listening_episodes(directory: Path) -> list:
    if directory.parent != PRACTICE_DIR or not re.fullmatch(r"[a-zA-Z0-9_-]+", directory.name):
        return []
    episodes = []
    for transcript in sorted(directory.glob("*.listen.md")):
        audio = transcript.with_suffix(".mp3")
        if not audio.is_file() or not re.fullmatch(r"[a-z0-9-]+\.listen\.mp3", audio.name):
            continue
        title, _, text = transcript.read_text(encoding="utf-8-sig").partition("\n")
        turns = re.findall(r"^\*\*(Learner|Tutor)\.\*\* (.+)$", text, re.M)
        if title.startswith("# ") and turns:
            prefix = f"/listening/{quote(directory.name)}/"
            series = re.search(r"^Series: (.+)$", text, re.M)
            visuals = [
                {"src": prefix + quote(name), "caption": caption}
                for name, caption in re.findall(
                    r"^Visual: ((?:learn|exam)-[a-z0-9-]+\.png) \| (.+)$", text, re.M
                )
                if (directory / name).is_file()
            ]
            episodes.append({
                "title": title[2:].strip(), "src": prefix + quote(audio.name), "turns": turns,
                "series": series[1].strip() if series else "Full course", "visuals": visuals,
            })
    return episodes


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

    def send_head(self):
        path = urlparse(self.path).path
        if path == "/watch/ctai.json":
            if SUBJECTS is None or "CTAI" in SUBJECTS:
                try:
                    deck = (PRACTICE_DIR / "CTAI" / "ctai.watch.json").open("rb")
                except FileNotFoundError:
                    pass
                else:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(os.fstat(deck.fileno()).st_size))
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    return deck
            self.send_error(404)
            return None
        if path.startswith("/listening/"):
            return self.send_listening_media(path)
        if SUBJECTS is not None and path not in APP_ASSETS:
            self.send_error(404, "Not found")
            return None
        return super().send_head()

    def send_listening_media(self, path: str):
        match = re.fullmatch(
            r"/listening/([a-zA-Z0-9_-]+)/([a-z0-9-]+\.listen\.mp3|(?:learn|exam)-[a-z0-9-]+\.png)", path
        )
        if not match or (SUBJECTS is not None and match[1] not in SUBJECTS):
            self.send_error(404)
            return None
        directory = PRACTICE_DIR / match[1]
        try:
            data = (directory / match[2]).read_bytes()
        except OSError:
            self.send_error(404)
            return None
        size = len(data)
        start, end = 0, size - 1
        requested = self.headers.get("Range")
        if requested:
            limits = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", requested)
            if limits and limits[1]:
                start = int(limits[1])
                if limits[2]:
                    end = min(end, int(limits[2]))
            elif limits and limits[2]:
                start = max(0, size - int(limits[2]))
            else:
                start = size
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
        self.send_response(206 if requested else 200)
        if requested:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Type", "image/png" if match[2].endswith(".png") else "audio/mpeg")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        return io.BytesIO(data[start:end + 1])

    def do_GET(self):  # noqa: N802 - HTTP handler API
        request_path = urlparse(self.path).path
        if request_path == "/api/sync":
            self.handle_sync()
            return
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
            except (OSError, ValueError) as error:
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
        path = urlparse(self.path).path
        if path == "/api/sync":
            self.handle_sync()
            return
        if path != "/api/import/apkg":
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

    def handle_sync(self) -> None:
        if SYNC_FILE is None:
            self.send_response(204)
            self.send_header("X-FlashStud-Sync", "off")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        batch = None
        if self.command == "POST":
            origin = self.headers.get("Origin")
            host = self.headers.get("Host")
            if self.headers.get_content_type() != "application/json" or (
                origin and origin not in {f"http://{host}", f"https://{host}"}
            ):
                self.send_json({"error": "Sync requires a same-origin JSON request."}, status=403)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= SYNC_LIMIT:
                    self.send_json({"error": "Sync request is empty or too large."}, status=413)
                    return
                batch = json.loads(self.rfile.read(length))
                validate_sync_batch(batch)
            except (ValueError, RecursionError):
                self.send_json({"error": "Invalid sync request."}, status=400)
                return
        try:
            with SYNC_LOCK:
                state = read_sync_state()
                if batch and batch["changes"] and batch["changes"][-1][0] > state["clients"].get(batch["client"], 0):
                    apply_sync_batch(state, batch)
                    state["revision"] += 1
                    write_sync_state(state)
        except (OSError, ValueError, RecursionError) as error:
            self.log_error("Could not save FlashStud sync data: %s", error)
            self.send_json({"error": "Shared study data is unavailable."}, status=503)
            return
        since = parse_qs(urlparse(self.path).query).get("since", [""])[0]
        if batch is None and since == str(state["revision"]):
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        body = {"revision": state["revision"], "records": state["records"]}
        self.send_json(body)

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
    global SUBJECTS, SYNC_FILE
    parser = argparse.ArgumentParser(description="Run FlashStud with automatic deck-folder sync.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--subjects", nargs="+", metavar="NAME",
                        help="Serve only these course libraries and the app assets")
    parser.add_argument("--sync-file", type=Path,
                        help="Share study data on this private server using a state file outside the app folder")
    args = parser.parse_args()
    SUBJECTS = set(args.subjects) if args.subjects else None
    if args.sync_file:
        SYNC_FILE = args.sync_file.resolve()
        if SYNC_FILE == APP_DIR or APP_DIR in SYNC_FILE.parents:
            parser.error("--sync-file must be outside the app folder")
        SYNC_FILE.parent.mkdir(parents=True, exist_ok=True)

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
