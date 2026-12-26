# Little Chapters — Writer's Workspace

A cozy, private writing workspace built with Flask, Postgres (Neon), Clerk sign-in, server-rendered templates, and vanilla JavaScript. Cream pages, sage accents, illustrated book covers, and friendly empty states give each story a welcoming home.

## Run locally

1. Install the dependencies:

   ```sh
   python3.14 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and fill in:
   - `DATABASE_URL`: the pooled connection string from your Neon project.
   - `CLERK_PUBLISHABLE_KEY` and `CLERK_SECRET_KEY`: from API keys in the Clerk Dashboard. In Clerk, turn on email and Google sign-in, and require a verified email address.

3. Start the app, then open http://localhost:5001:

   ```sh
   .venv/bin/python app.py
   ```

Tables are created on first start. Without Clerk keys the guest workspace still works, but sign-in is unavailable.

## Deploy

`render.yaml` describes the site for [Render](https://render.com). In Render choose New > Blueprint, pick this repository, and fill in `DATABASE_URL`, `CLERK_PUBLISHABLE_KEY` and `CLERK_SECRET_KEY` when asked. On the free plan the site sleeps after 15 quiet minutes, so the next visit takes up to a minute. With a domain of your own, set `APP_ORIGINS` to its address and use Clerk's production keys.

### Bring over data from the old SQLite version

```sh
.venv/bin/python migrate_sqlite.py
```

This copies `instance/workspace.sqlite` into Postgres without changing the file. Sign in through Clerk with the same email and the stories are there. If you will use a different email, add `--email you@example.com`. Old passwords are not copied.

Each story includes one horizontal story board, a brainstorming notebook for loose ideas, character sketches, and a milestone planner. The old scene garden is merged into the story board: chapters form columns connected in reading order, and event cards can be dragged between columns or reordered within a chapter. Edit & link offers chapter selection without dragging. Existing saved scenes are migrated once, preserving their chapter assignments and notes.

Events, chapters, brainstorming notes, and milestones support character selection. Event cards link to chapter editors and character profiles; chapter editors show their assigned events and link back to their cards. Chapter casts can also be selected directly. Chapters can be reordered using their drag handles or left/right controls. The order is shared by the board, chapter list, and manuscript export; arrows indicate reading order, rather than a freehand drawing canvas.

Download everything exports the manuscript, ordered events, characters, ideas, and deadlines as plain text, including in guest mode. These records and their links transfer to the account when a guest signs in. Deadlines are displayed in the planner; there are no email reminders.

Guest visitors can use every writing feature and download drafts without registering. Their work is saved in the database and tied to a cookie in that browser, so clearing cookies loses access to it. Signing in moves it into the account.

## Included

- The home page has a compact monthly calendar with plan counts and a selected-day agenda. Click a date to see existing details; double-click to add more. Keyboard users can activate dates, and touch users can select a date then choose Add details. Home, full calendar, and story planner all use the same milestone records, including notes and completion state.

- A monthly writing calendar at `/calendar`, available from the header and footer. It shows the same dated milestones as each story planner, with completed and overdue labels, month navigation, and a readable agenda. Select a date to add a milestone directly to a story. Guest plans transfer at sign-in; account calendars show only their owner's data.

- Signed-in writers get a personal dashboard with account details, story and word totals, chapter completion, a link to the first unfinished chapter in their newest story with unfinished work, and their five earliest open deadlines. These summaries are restricted to the current account; guests continue to use the normal workspace.
- Timeline chapter handles are icon-only, with accessible labels and tooltips.

- The Your chapters list supports drag handles and earlier/later arrows. It uses the same saved chapter order as the timeline; changing either view updates both, and failed saves restore the previous layout.

- Double-click empty space in a chapter group to open a new event already assigned to that chapter. Each group also has an Add event button for keyboard and touch use.
- Portrait cropping shows the image behind a circular selection with the surrounding area darkened. Drag to position; zoom with +/− buttons or the mouse wheel. Keyboard users can focus the image and use arrow keys to move, plus/minus to zoom. There are no sliders. Crops apply when the character is saved; existing portraits can be adjusted again. The stored image is cropped square and displayed through circular frames on cards and avatars. Original uploads are not retained after saving, so re-upload to recover areas outside a previous crop.

- Stage names: writers are asked for one after their first sign-in (or can skip), pick or type one when creating a story, and can change it from the story page. The bookshelf is grouped by stage name. Names can be added and renamed on the account page.
- Account page (click your name): change your name, photo, short bio and stage names. Email and password changes open in Clerk.
- 3D bookshelf in plain CSS: books turn toward the pointer, get thicker as the word count grows, and have cover art drawn in SVG from the genre (`artwork.py`). Supporting browsers carry the book across to the story page with a view transition.
- Character threads: an SVG map of which characters meet in which events. It appears once two events are placed in chapters.
- Writing desk: each chapter is a sheet of paper on the genre's color, with the story's contents on one side and its event cards on the other. Page edges build up with the word count, words written in this sitting are shown, and completing a chapter drops a ribbon.
- Pictures: up to 8 on each idea, event and chapter. The browser shrinks them before upload, the server re-encodes them without metadata, and only the story's owner can open them. An idea can be just a picture.
- Milestones have an urgency (no rush, normal, urgent) and show the time left. Urgent ones come first in the plan and on the home page.
- Milestones can be completed from the story page and both calendars. Finishing a book puts a gold seal on its cover.
- Guests see why an account helps on the home and sign-in pages, and can look through every trophy.
- Trophies (`trophies.py`) for words, chapters, milestones and finished books stand on their own shelf, with progress toward the next ones, and `/trophies` shows them all. They stay after the work is deleted; reopening a finished book removes that book's cup.
- Delete stories, chapters, events, characters, ideas, milestones (also from both calendars) and stage names, each after a confirmation. Deleting a chapter keeps its events; deleting a stage name keeps its stories. There is no undo.
- Calendar page: a paper calendar hung on the wall, with milestones in the color of their story's genre.
- Story page: chapters as a contents page, events pinned to a wall in the genre color, framed character portraits, sticky-note ideas and tear-off calendar dates.
- Focus mode in the chapter editor; Esc leaves it. Animations respect the reduced-motion setting.
- English and Thai, switched with the EN / ไทย control in the header and remembered in a cookie. English text is written in the code as `t('...')`; Thai lives in `translations/th.json`, and a test fails if a translation is missing. Thai pages use Buddhist-era years. The font is Sarabun, the open-licensed web release of TH Sarabun, served from `static/fonts`. `static/clerk-th.json` is Clerk's own Thai text (from `@clerk/localizations`, MIT).
- Thai words are counted in the browser with `Intl.Segmenter`, because Thai has no spaces between words. The count is stored when a chapter is saved.
- The shared look is in `static/manuscript.css`; the bookshelf, genre colors, threads, focus mode and account page are in `static/shelf.css`; the icons and the vector logo are in `templates/icons.html`.
- Optional genre and theme choices when starting a story, with a character-role dropdown (main character, antagonist, supporting character, and more). Earlier custom role text is preserved.
- Character portraits or initials appear alongside cast names. Each event has per-character action notes and an optional interaction target from the same story.
- Dropping an event outside chapter groups offers a new-chapter dialog. Nothing moves until the writer confirms a chapter title. A matching event-card button supports keyboard and touch users.
- Chapter plans show compact event cards in a horizontal strip, with involved characters in a right-hand panel (stacked below on narrow screens).

- Character cards have individual fields for role, wants, needs, fears, relationships, growth, and voice, plus additional notes. Existing character notes remain available as earlier notes.
- Portrait uploads accept PNG, JPEG, and WebP; decoded images are resized to at most 800 × 800 and stored privately in the database. Guest portraits transfer with the character at sign-in. Select images under 1.5 MB.
- The story board holds editable events in chapter groups. Dragging and earlier/later controls persist event order. The text export includes events, chapter assignments, event cast, and character fields; portrait images are not embedded in the text file.

- Registration, email verification, password reset, and Google sign-in through Clerk.
- A private bookshelf with story descriptions and word goals.
- Chapters with a plain-text editor, debounced autosave, explicit save, and draft download.
- Saving, saved, and failed-save feedback. Unsaved changes trigger a navigation warning.
- Version checks prevent another browser tab from silently overwriting a chapter.
- One scene/event board with optional chapter assignments and character links.
- Drag-and-drop ordering with database persistence, plus chapter selectors and earlier/later buttons for keyboard and touch use.
- Word totals and completed-chapter counts, calculated from saved chapters.
- Responsive layouts, labeled controls, visible keyboard focus, and live save announcements.

## Data and authorization

Data lives in Postgres; the tables are defined in `schema.sql`. Users own stories; stories own chapters, notes and events. Server-side ownership checks apply to private reads and writes, and foreign keys enforce relationships. Writes use transactions and parameterized queries, and changes to a story's ordering lock that story.

Clerk signs the writer in and gives the browser a short-lived token. `/auth/clerk` verifies its signature, expiry and origin, reads the verified email from Clerk, and starts a Flask session. The server asks Clerk every 10 minutes whether the sign-in is still active, so a session ended in Clerk can last up to 10 minutes here. If Clerk is unreachable, signed-in writers stay signed in.

Guests get a temporary row in `users` when they first save a story. It becomes eligible for removal 7 days after their last visit, and its stories move to the account at sign-in.

Flask-WTF protects forms and JSON mutations against CSRF. Only the sign-in pages allow Clerk's scripts; all other pages keep the strict content security policy. The session secret is generated in `instance/secret.key` unless `SECRET_KEY` is set. `.env`, `instance/` and `.venv/` are excluded from Git.

## Checks

```sh
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python run_tests.py
```

The tests run in parallel groups, each on its own temporary local Postgres. They never use the database or Clerk keys in `.env`. Clerk's responses are simulated, so the real sign-in form needs a check in a browser.

## Before public deployment

- Use Python 3.11 or newer (developed on 3.14) and a production WSGI server behind HTTPS.
- Set `HTTPS=1`, a stable `SECRET_KEY`, and `APP_ORIGINS` to the site's address.
- Create a Clerk production instance (needs a domain you own), with your own Google OAuth credentials.
- Review Neon's backup and restore window for your plan.

There is no rich text, story deletion, or collaborative editing. Chapter autosave failures keep text in the open page; use Download draft before reloading.
