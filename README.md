# Little Chapters

A cozy place to plan and write stories, in English and Thai.

**[Try it live](https://little-chapters.onrender.com)**. No account needed: start writing as a guest, or sign in to keep your stories. The first visit can take up to a minute while the free server wakes up.

[![A bookshelf with four 3D books, each with its own cover art, word count and chapter progress](docs/bookshelf.png)](https://little-chapters.onrender.com)

## What it does

- **Write:** a distraction-free chapter editor with autosave, focus mode and word counts, including Thai, which has no spaces between words.
- **Plan:** drag events between chapters on a story board, link characters to them, and see whose paths cross.
- **Keep track:** milestones with deadlines and urgency, a calendar, and trophies for finishing things.
- **Make it yours:** a 3D bookshelf grouped by stage name, with cover art drawn from each story's genre.
- **Take it with you:** download a whole story as text at any time.

## Built with

| Part | Tools |
|---|---|
| Server | Python, Flask |
| Database | Postgres on Neon |
| Sign-in | Clerk |
| Front end | HTML templates, CSS and JavaScript, no framework |
| Hosting | Render |

Some details worth a look:

- The 3D books are plain CSS, and their covers are SVG generated in `artwork.py`.
- Every private page checks who owns the story. Forms are protected against forged requests, and a strict content security policy limits what scripts can run.
- Saving a chapter checks its version, so two open tabs cannot overwrite each other.
- Thai text lives in `translations/th.json`, and a test fails if a translation is missing.

## Run it yourself

You need Python 3.11 or newer, a [Neon](https://neon.com) database and a [Clerk](https://clerk.com) app.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env   # then fill in the database and Clerk keys
.venv/bin/python app.py
```

Open http://localhost:5001. Tables are created on first start.

To run the tests, which use their own temporary database:

```sh
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python run_tests.py
```

To deploy, choose New > Blueprint on Render and pick this repository. The settings are in `render.yaml`.
