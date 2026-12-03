# FlashStud

Items to fill: 0

FlashStud is a local-first flashcard, practical, and focus app for studying
across several subjects at once. It needs no account, build step, or external
service. The launcher serves it locally on `127.0.0.1`. A private FlashStud server can
also sync study data across your devices. FlashStud is open source under the
[MIT license](LICENSE).

![The FlashStud dashboard](docs/screenshots/01-dashboard.png)

## Requirements and testing status

FlashStud is built and developed on **Ubuntu Linux**, and that is where it is
fully tested: the whole automated suite plus manual use run there on every
change.

The **Windows and macOS launchers are built and shipped here**, and the
requirements below are what they need in order to run. They have not been put
through the same end-to-end testing on that hardware, so if something does not
behave on your machine, please
[open an issue](https://github.com/DaniMihai95/FlashStud/issues) and say which
system you are on.

### What you need

| | Requirement |
|---|---|
| Every system | **Python 3.8 or newer** and any current browser. Nothing else: no build step, no package install, no account. |
| Windows | Python from [python.org](https://www.python.org/downloads/windows/), installed with **Add python.exe to PATH** ticked. |
| macOS | Python 3, which macOS no longer ships. `xcode-select --install` is the quickest way to get it. |
| Linux | Python 3, which Ubuntu and most distributions already have. |

### Two things worth knowing before you start

- **On macOS, if you download the ZIP rather than cloning, you must restore the
  executable bit once** or the launcher will not open. In Terminal, in the
  FlashStud folder: `chmod +x start_flashstud.command start_flashstud.sh`. ZIP
  archives cannot carry that bit, so there is no way around it from inside the
  repository.
- **Importing an Anki `.apkg` needs the launcher running**, because the package
  is a database that the local server unpacks for the browser. Everything else,
  including Anki plain text import and export, works with no server at all.

Optional extras, needed only if you want to work on FlashStud itself: Playwright
for the browser tests, and Pillow for regenerating the README screenshots.

## What it does

- **Multi-subject library.** Drop CSV, TSV, or TXT decks into `decks/<subject>/`
  and the dashboard groups them by subject on its own.
- **Anki decks work as they are.** Import a `.apkg` or an Anki text export, and
  send any deck back to Anki when you want to.
- **Quizzes you shape.** Filter by deck, category, rating, and priority; choose
  the card count, the order, the direction, and whether you self-grade or type
  your answer first.
- **Grading that carries forward.** Again, Hard, Good, and Easy set each card's
  rating, and Smart review brings the weak cards back more often.
- **Practical notebooks.** Longer exercises with hints and solutions you reveal
  only after a real attempt.
- **Focus timer and background music,** generated in the browser, plus your own
  audio files and fonts if you want them.
- **Nothing leaves the machine.** No network calls, no telemetry, no account.

## Running it

Download the repository, either with `git clone` or with the green **Code**
button and **Download ZIP**, then start it for your system. The launcher serves
the app at `http://127.0.0.1:8765` and opens your browser. It watches `decks/`
and `practice/` and picks up new or edited files while it runs.

### Windows

Double-click **`start_flashstud.bat`**.

If you do not have Python, the launcher says so and points you at
[python.org](https://www.python.org/downloads/windows/). Tick **Add python.exe
to PATH** in the installer, then run the file again. The console window stays
open on an error so you can read what went wrong.

### macOS

Double-click **`start_flashstud.command`**.

macOS ships without Python 3. If it is missing, the launcher tells you to run
`xcode-select --install`, which is the quickest way to get it.

If you downloaded the ZIP rather than cloning, macOS will refuse to run the file,
because ZIP archives do not carry the executable bit. Restore it once in
Terminal, in the FlashStud folder:

```bash
chmod +x start_flashstud.command start_flashstud.sh
```

The first double-click may also warn that the file is from the internet. Choose
**Open** on that dialog, or right-click the file and pick **Open**.

### Linux

```bash
./start_flashstud.sh
```

### Any system

If a launcher does not suit you, run the server directly:

```bash
python3 flashstud_server.py          # python flashstud_server.py on Windows
```

You can also open `index.html` directly with no server at all. Automatic folder
syncing and Anki `.apkg` import are the only things you lose; the file picker,
the connect-folder button, and drag and drop all still work.

### Keep the same address

Your decks and progress are saved by the browser against the exact address you
use, so `127.0.0.1:8765` is a different library from `127.0.0.1:8766`, and both
differ from opening the file directly. Stick to one and everything stays where
you left it.

If something else is already using port 8765, FlashStud says so rather than
quietly moving. Starting it a second time simply reopens the copy that is
already running.

### Try it with the sample decks

`samples/` holds a small public library so you can see the app with content in
it. Copy it in and start the server:

```bash
cp -r samples/decks samples/practice .
./start_flashstud.sh
```

## Screenshots

Build a session from any deck, filtered however you like:

![Quiz setup](docs/screenshots/02-quiz-setup.png)

Reveal the answer, then grade yourself honestly:

![Studying a card](docs/screenshots/03-study-card.png)

Work through longer practicals, with hints and solutions held back until you
ask for them:

![Practical notebooks](docs/screenshots/04-practicals.png)

Light and dark, plus themes, fonts, colors, and renameable labels:

![Dark mode](docs/screenshots/05-dark-mode.png)

## Deck format

Put decks in `decks/<subject>/`. Each subject can hold any number of files:

```text
decks/
  Geography/
    01_Capitals.csv
    02_Rivers_And_Ranges.csv
  Statistics/
    01_Core_Ideas.csv
```

Only `question` and `answer` are required. Optional columns are `category`,
`tags`, `source`, `priority`, `rating`, `note`, and `bookmarked`. Aliases such
as `front/back`, `term/definition`, and `difficulty` are recognized, and a file
with no header row uses its first two columns. Commas, tabs, semicolons, and
pipes are all detected, and quoted multiline fields are supported. Plain text
in `Q: ... / A: ...` blocks, or one-line `question :: answer`, `=>`, or `->`
form, is read as well. Anki packages and Anki text exports are recognised too,
which the next section covers.

A file's name is its identity: editing a file updates its deck while your card
progress follows the question and answer text, and deleting a file marks its
deck as missing rather than throwing your study data away.

Practical packs live in `practice/<subject>/*.practice.json` with an `id`,
`subject`, `title`, optional `source` and `estimatedMinutes`, and a `tasks`
array. Each task needs an `id`, `title`, `prompt`, and `solution`, and may add
a `starter` and a `hint`. See
[the sample pack](samples/practice/Statistics/01_descriptives.practice.json).

## Anki

FlashStud reads and writes Anki decks, in both directions.

**Bringing an Anki deck in.** Drag a `.apkg` package straight onto the drop zone,
or put it in `decks/<subject>/` and let the launcher sync it. You can also use
Anki's **File > Export > Notes in Plain Text** and import the `.txt`. All three
routes end up in the same place.

The Anki deck name becomes the card's category, keeping the last part of a nested
name, so `Languages::Spanish::Verbs` becomes `Verbs`. Anki tags become FlashStud
tags. The first two fields of a note are the question and the answer, and any
further fields are ignored. HTML in a field is converted to plain text, so `<br>`
becomes a line break and `&oacute;` becomes a real letter. Audio and images cannot
be imported, so they are named in the card text rather than dropped without a
trace.

**Sending a deck to Anki.** Press **To Anki** on any deck to download a `.txt`,
then use **File > Import** in Anki. The file carries the header Anki needs, so
there is no column mapping to do by hand. Cards arrive in a
`FlashStud::<Subject>::<Deck>` deck, with the category and tags as Anki tags.

Two limits worth knowing:

- **Grades do not transfer, in either direction.** Anki's plain text format has no
  field for scheduling, so an imported deck starts unrated and an exported one
  arrives in Anki as new cards.
- **Very new packages need one checkbox.** Anki 2.1.50 and later can write a
  `.apkg` compressed with zstd, which Python cannot open before version 3.14. If
  you see a message about it, re-export from Anki with **Support older Anki
  versions** ticked.

Reading a `.apkg` needs the launcher running, because it is a SQLite database in a
ZIP and the server unpacks it. Plain text import and export work with no server at
all. Both work the same on Windows, macOS, and Linux.

## Your data

Use the same private FlashStud address on each device. When the dashboard
shows **Synced across devices**, the shared state includes your decks and
card edits, ratings, notes, bookmarks, quizzes and history, practice drafts,
listening and presentation progress, settings, and focus sessions. Opening a
browser with existing study data adds records the server does not already
have. Changes made in an open tab during a disconnect are queued in the
browser and sent when it reconnects. Other open devices check for updates
every few seconds. For two edits to the same record, the most recently
received edit takes precedence.

Start a private server with `--sync-file` pointing to a writable state file
outside the app folder. Bind `--host` to an address accessible only to the
devices you trust, such as a Tailscale IP. Everyone who can reach that instance
shares the same library.

The standard launcher and direct-file mode store data in the browser for the
address you opened. Uploaded audio and fonts stay on the device that owns
them. Use **Settings > Data** to download or restore a study backup. The JSON
backup includes decks and study data. Older FlashStud backups are accepted.

## Tests

```bash
npm install
npx playwright install chromium
npm test
```

All of it passes on Ubuntu Linux. `npm test` runs both suites:

- `tests/test_server.py` and `tests/test_publishing.py` cover the sync server,
  the deck and practice manifests, the branding, the sample content, and the
  rule that no private file is ever published.
- `tests/test_platform.py` covers what breaks a launch on another system:
  line endings in the launchers, the file URI used to open a package (a Windows
  path needs `file:///C:/...`, not a raw path with backslashes), console
  encodings that cannot print every deck name, and the handling of a port that
  is already taken.
- `tests/test_anki.py` covers reading `.apkg` packages: both collection schemas,
  nested deck names, tags, notes missing a side, and the errors for a package
  that is compressed, corrupt, or holds no collection. Packages are built inside
  the tests, so no binary fixture is committed.
- `tests/app.spec.js` drives the real app in Chromium: syncing, the quiz from
  setup through grading to the summary, resuming an interrupted quiz, importing
  files, practicals, settings, backups, the upgrade path from the app's earlier
  storage key, and the Anki round trip, including a real `.apkg` imported end to
  end through the server.

Both suites run against a throwaway copy of the app built from `samples/`, so a
test run never reads or writes your own `decks/` folder.

`npm run screenshots` regenerates the images in this README the same way, then
palette-compresses them through `tests/optimize-screenshots.py`, which keeps the
five images near 1.2 MB rather than 3 MB. That step needs Pillow
(`pip install pillow`); the test suite itself needs nothing beyond Python 3 and
Playwright.

## Privacy

`.gitignore` is an allow-list: everything in the folder is ignored, and only the
app's own files are added back. Personal decks, practice packs, media, fonts,
and backups therefore cannot be committed by accident, and a private file is
private the moment it is created.

`tests/test_publishing.py` enforces this on every test run. It reads the list of
files git actually tracks and fails if any of them carries your home directory,
the checkout path, or your git address, all of which it derives from the machine
rather than storing. For private wording, put one term per line in
`tests/private-terms.txt` and the same scan will screen for those too. That file
is itself ignored, because a deny-list names the things it is protecting.
