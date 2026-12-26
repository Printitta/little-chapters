CREATE TABLE IF NOT EXISTS users(
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT,
    clerk_id TEXT UNIQUE,
    guest BOOLEAN NOT NULL DEFAULT FALSE,
    last_seen TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS stories(
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    goal INTEGER NOT NULL DEFAULT 50000 CHECK(goal>0),
    genre TEXT NOT NULL DEFAULT '',
    theme TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS pen_names(
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS pen_names_user_name ON pen_names(user_id, lower(name));
ALTER TABLE stories ADD COLUMN IF NOT EXISTS pen_name_id BIGINT REFERENCES pen_names(id) ON DELETE SET NULL;
ALTER TABLE users ADD COLUMN IF NOT EXISTS pen_name_asked BOOLEAN NOT NULL DEFAULT FALSE;
-- Chosen on the account page. Kept apart from name, which follows Clerk at each sign-in.
ALTER TABLE users ADD COLUMN IF NOT EXISTS display_name TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN IF NOT EXISTS bio TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN IF NOT EXISTS photo BYTEA;
CREATE TABLE IF NOT EXISTS chapters(
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    story_id BIGINT NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    complete INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 0,
    position INTEGER NOT NULL DEFAULT 0
);
-- Counted in the browser, which can split Thai into words. NULL until the chapter is next saved.
ALTER TABLE chapters ADD COLUMN IF NOT EXISTS word_count INTEGER;
-- When the text was last saved, to offer the right chapter under "Continue writing".
ALTER TABLE chapters ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
CREATE TABLE IF NOT EXISTS scenes(
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    story_id BIGINT NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    chapter_id BIGINT REFERENCES chapters(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    stage TEXT NOT NULL DEFAULT 'ideas' CHECK(stage IN ('ideas','drafting','ready')),
    position INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS notebook(
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    story_id BIGINT NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK(kind IN ('character','idea','task')),
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    due TEXT NOT NULL DEFAULT '',
    done INTEGER NOT NULL DEFAULT 0,
    profile TEXT NOT NULL DEFAULT '{}',
    image BYTEA
);
CREATE TABLE IF NOT EXISTS timeline(
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    story_id BIGINT NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL,
    chapter_id BIGINT REFERENCES chapters(id) ON DELETE SET NULL,
    legacy_scene_id BIGINT UNIQUE
);
CREATE TABLE IF NOT EXISTS event_characters(
    object_id BIGINT NOT NULL REFERENCES timeline(id) ON DELETE CASCADE,
    character_id BIGINT NOT NULL REFERENCES notebook(id) ON DELETE CASCADE,
    action TEXT NOT NULL DEFAULT '',
    target_id BIGINT REFERENCES notebook(id) ON DELETE SET NULL,
    PRIMARY KEY(object_id,character_id)
);
CREATE TABLE IF NOT EXISTS note_characters(
    object_id BIGINT NOT NULL REFERENCES notebook(id) ON DELETE CASCADE,
    character_id BIGINT NOT NULL REFERENCES notebook(id) ON DELETE CASCADE,
    PRIMARY KEY(object_id,character_id)
);
CREATE TABLE IF NOT EXISTS chapter_characters(
    object_id BIGINT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    character_id BIGINT NOT NULL REFERENCES notebook(id) ON DELETE CASCADE,
    PRIMARY KEY(object_id,character_id)
);
CREATE INDEX IF NOT EXISTS stories_user ON stories(user_id);
CREATE INDEX IF NOT EXISTS stories_pen_name ON stories(pen_name_id);
CREATE INDEX IF NOT EXISTS chapters_story ON chapters(story_id);
CREATE INDEX IF NOT EXISTS scenes_story ON scenes(story_id);
CREATE INDEX IF NOT EXISTS notebook_story ON notebook(story_id);
CREATE INDEX IF NOT EXISTS timeline_story ON timeline(story_id);
-- How pressing a milestone is: 0 no rush, 1 normal, 2 urgent.
ALTER TABLE notebook ADD COLUMN IF NOT EXISTS urgency SMALLINT NOT NULL DEFAULT 1 CHECK(urgency BETWEEN 0 AND 2);
-- The day the writer called the book finished, or '' while it is being written.
ALTER TABLE stories ADD COLUMN IF NOT EXISTS finished_on TEXT NOT NULL DEFAULT '';
CREATE TABLE IF NOT EXISTS trophies(
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    earned_on TEXT NOT NULL,
    PRIMARY KEY(user_id,key)
);
-- Pictures on an idea, an event or a chapter.
CREATE TABLE IF NOT EXISTS images(
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    story_id BIGINT NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
    note_id BIGINT REFERENCES notebook(id) ON DELETE CASCADE,
    event_id BIGINT REFERENCES timeline(id) ON DELETE CASCADE,
    chapter_id BIGINT REFERENCES chapters(id) ON DELETE CASCADE,
    data BYTEA NOT NULL,
    small BYTEA NOT NULL,
    CHECK(num_nonnulls(note_id,event_id,chapter_id)=1)
);
CREATE INDEX IF NOT EXISTS images_story ON images(story_id);
CREATE INDEX IF NOT EXISTS images_note ON images(note_id);
CREATE INDEX IF NOT EXISTS images_event ON images(event_id);
CREATE INDEX IF NOT EXISTS images_chapter ON images(chapter_id);
