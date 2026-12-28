# Sternbasis

[Deutsch](README.md) · **English**

Your knowledge as a space station. Sternbasis (German for "starbase") is a Mac app that shows a folder of notes as a station in orbit and keeps it up to date together with Claude or ChatGPT. You put new things in and ask questions. The AI takes care of the order, in every session and thoroughly once a week. Your notes stay ordinary text files.

> The app and its help are in German. Issues and discussions in English are welcome.

![The station: every coloured section is an area, every light is a page](docs/bilder/station.webp)

| Ask | Maintain |
|---|---|
| ![An answer names the pages it is based on. They light up on the station.](docs/bilder/fragen.webp) | ![The last weekly run, the schedule and an open question](docs/bilder/pflege.webp) |
| **Rules** | **Read on the go** |
| ![The twelve rules of a brain and their check](docs/bilder/regeln.webp) | ![The same brain on an iPhone](docs/bilder/iphone.webp) |

![The event "The cube ship": twelve shield plates hold off the attacker, each one is a rule](docs/bilder/ereignis.webp)

<sub>The pictures show an invented example and were taken from the running app, formerly called "The Brain 2.0".</sub>

## What it does

- **View and read:** areas, pages and their links on the station, in the brain or as a list. Search also finds text in PDFs, photos and scans, plus other word forms, parts of words and typos.
- **Two worlds:** one button switches between the space station and an artificial brain with a glowing city on it. There, every page is a building, and up close its title hangs on the wall as an advertisement.
- **Claude or ChatGPT:** you choose who works in your brain and can switch at any time. With two subscriptions, one AI answers your questions and the other looks after your brain. When one reaches its usage limit, the other can take over if you say so. The app protects originals and rules the same way with both.
- **Ask your brain:** the AI reads only in your brain and names the pages that hold the answer. One click adds a good answer to the brain.
- **Rules:** twelve sentences that guide the AI in every session. The app checks that it finds them and that they do not contradict each other.
- **Weekly run:** the AI reviews old pages, works in new material, resolves contradictions and asks when it is stuck. The app makes a backup first, checks the result and can undo everything.
- **Events:** six short flights explain what rules, the weekly run, backups, skills and MCP servers are, one by one or as one long journey. A calm voice can read them aloud (in German). In daily use, short scenes show when something really happens. You can skip them or turn them off.
- **Time travel:** station and brain grow from their first page to today.
- **iPhone and iPad:** read and ask from there as well, on your home network. You choose which brains a device can see.
- **On your NAS:** optionally the core runs in Docker on your NAS, so iPhone, iPad and the weekly run work without a running Mac. The guide is in German: [nas/README.md](nas/README.md).

## Requirements

- a Mac with Apple silicon (M1 or later) and macOS 14 or later
- for everything with AI, one of these two. Viewing, reading and searching work without it.
  - **Claude:** a Claude subscription and [Claude Code](https://code.claude.com/docs/en/setup)
  - **ChatGPT:** a ChatGPT subscription that includes [Codex](https://learn.chatgpt.com/docs/pricing). The app downloads the program itself.

## Installation

1. Download `Sternbasis-<version>.zip` from [Releases](https://github.com/Blutbart/Sternbasis/releases).
2. Unpack it with a double-click and drag **Sternbasis** into **Applications**.
3. Open the app. It is not notarized by Apple, so macOS asks the first time:
   - **macOS 15 and later:** close the warning. Open *System Settings → Privacy & Security*, scroll down and click **Open Anyway** next to "Sternbasis".
   - **macOS 14:** right-click the app, then **Open** and **Open** again.
4. Create a new brain ("Neues Brain") or add a folder you already have ("Ordner einbinden"). The app does not change anything in an existing folder.

The help inside the app (⌘?) explains the rest.

## How a brain is built

```
Mein Wissen/
├── CLAUDE.md            signpost: which brains there are
└── Zuhause/
    ├── AGENTS.md        the rules the AI works by
    ├── CLAUDE.md        points to AGENTS.md, so Claude finds the rules when it starts
    ├── raw/             originals, never changed: PDFs, photos, transcripts
    └── wiki/            the knowledge: one topic per page, with links and sources
        ├── start.md     the current state
        ├── index.md     every page in one line
        ├── log.md       every change with its date
        ├── haus/ …      your areas
        ├── quellen/     one page per original
        └── archiv/      what is done
```

This follows Andrej Karpathy's ["LLM Wiki"](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) idea: instead of answering from the originals again each time, the AI maintains a wiki that gets better with every source. Other folders work too, for example an Obsidian vault. The app shows them and adds the rules if you like.

## Your data

- Your pages stay in your folder. You can keep using them with any editor, even without the app.
- Search index, backups and settings are kept on your Mac in `~/Library/Application Support/The Brain 2.0`.
- When you ask a question or start a run, the pages it needs go through your own account to the provider you chose for it: Anthropic for Claude, OpenAI for ChatGPT. The app asks before one AI takes over for the other. Once a day the app asks GitHub for a new version, and you can switch that off. Programs it fetches for the AI itself (Codex for ChatGPT, on the NAS also Claude Code) come from registry.npmjs.org. It sends nothing else to the internet.
- The app stores no passwords. With Claude you sign in through Claude Code. With ChatGPT you sign in on OpenAI's page, and the sign-in stays on your Mac or NAS.
- In the app's runs the AI executes no commands and does not search the internet. Originals and rules are locked.

## Upgrading

**From "The Brain 2.0":** drag Sternbasis into Applications and move the old app to the Trash. The new one finds your folders, settings and backups by itself, because the data folder keeps its old name.

**From 0.10:** Version 1.0 focuses on the brain itself. Planning, prompt generator, Paperless, calendar, tasks, follow-ups, daily note and the figures are gone. Your folders are there right after the start, and nothing in them is changed. The old version stays available under Releases and keeps working with its settings.

## Build it yourself

Only the Command Line Tools are needed (`xcode-select --install`), no Xcode.

```
sh mac/build.sh install    # builds the app and puts it into /Applications
sh mac/smoke.sh            # checks the built app
```

The script downloads a pinned Python (version and checksum in `mac/python.env`), compiles the shell with `swiftc` and signs it ad hoc. `--zip` also creates the ZIP file.

## Command line

The core also runs without the window, with Python 3.11 or later from the source folder:

```
python3 -m thebrain vault add <path> [--name NAME]   # add a folder
python3 -m thebrain index <id>                       # read it
python3 -m thebrain search <id> <text>               # search
python3 -m thebrain serve --open                     # interface in the browser
```

`python3 werkzeuge/beispiel.py <target>` creates an invented brain with about 230 pages to play with.

## Development

The core uses only the Python standard library. The interface is JavaScript and WebGL 2 without third-party libraries and without a build step, the macOS shell is a single Swift file (`mac/Sources/main.swift`). The tools that built the station and the shape of the brain are in `werkzeuge/`.

Tests: `python3 -m unittest discover -s tests -v`

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to report bugs, suggest ideas and send pull requests.

## License

Sternbasis is free software under the [MIT License](LICENSE). The folds of the brain are derived from freely available scans of the Amsterdam Open MRI Collection (CC0). The app bundle also contains a Python runtime with its own free licenses, see [DRITTANBIETER.md](DRITTANBIETER.md) (third-party notices).

## Support

The app is free. If you would like to support its development, you can do so via [GitHub Sponsors](https://github.com/sponsors/Blutbart). Thank you!
