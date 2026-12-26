"""Copy accounts and stories from the old SQLite file into the Postgres database.

    .venv/bin/python migrate_sqlite.py [--file PATH] [--email YOU@EXAMPLE.COM]

The SQLite file is only read. Everything is copied in one transaction, so a failure
leaves Postgres as it was. Old passwords are not copied: each writer signs in through
Clerk with the same email address, and their stories are waiting.
"""
import argparse
import sqlite3
import sys
from pathlib import Path

LINKS = [('event_characters', 'timeline'), ('note_characters', 'notebook'), ('chapter_characters', 'chapters')]
TABLES = ['stories', 'chapters', 'scenes', 'notebook', 'timeline'] + [table for table, _ in LINKS]


def insert(target, table, values, returning=True):
    columns = ','.join(values)
    marks = ','.join(['%s'] * len(values))
    cursor = target.execute(f'INSERT INTO {table}({columns}) VALUES({marks})' + (' RETURNING id' if returning else ''), list(values.values()))
    return cursor.fetchone()['id'] if returning else None


def migrate(source, target, email=None):
    source.row_factory = sqlite3.Row
    users = source.execute('SELECT id,name,email FROM users ORDER BY id').fetchall()
    if email and len(users) != 1:
        raise SystemExit('--email only works when the old database has exactly one account.')
    copied = dict.fromkeys(TABLES, 0)
    ids = {table: {} for table in TABLES}

    def copy(table, row, **changes):
        values = {key: row[key] for key in row.keys() if key != 'id'}
        values.update(changes)
        ids[table][row['id']] = insert(target, table, values)
        copied[table] += 1

    with target.transaction():
        for user in users:
            address = (email or user['email']).strip().lower()
            existing = target.execute('SELECT id FROM users WHERE lower(email)=%s AND NOT guest ORDER BY id LIMIT 1', (address,)).fetchone()
            if existing and target.execute('SELECT 1 FROM stories WHERE user_id=%s LIMIT 1', (existing['id'],)).fetchone():
                raise SystemExit('An account in Postgres already has stories under the same email. Nothing was copied, to avoid duplicates.')
            user_id = existing['id'] if existing else insert(target, 'users', {'name': user['name'], 'email': address})
            for story in source.execute('SELECT * FROM stories WHERE user_id=? ORDER BY id', (user['id'],)).fetchall():
                copy('stories', story, user_id=user_id)
                story_id = ids['stories'][story['id']]
                rows = lambda table: source.execute(f'SELECT * FROM {table} WHERE story_id=? ORDER BY id', (story['id'],)).fetchall()
                for row in rows('chapters'):
                    copy('chapters', row, story_id=story_id)
                for row in rows('scenes'):
                    copy('scenes', row, story_id=story_id, chapter_id=ids['chapters'].get(row['chapter_id']))
                for row in rows('notebook'):
                    copy('notebook', row, story_id=story_id)
                for row in rows('timeline'):
                    copy('timeline', row, story_id=story_id, chapter_id=ids['chapters'].get(row['chapter_id']), legacy_scene_id=ids['scenes'].get(row['legacy_scene_id']))
        for table, parent in LINKS:
            for row in source.execute(f'SELECT * FROM {table}').fetchall():
                values = {key: row[key] for key in row.keys()}
                values.update(object_id=ids[parent][row['object_id']], character_id=ids['notebook'][row['character_id']])
                if 'target_id' in values:
                    values['target_id'] = ids['notebook'].get(row['target_id'])
                insert(target, table, values, returning=False)
                copied[table] += 1
        for table in TABLES:
            expected = source.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
            if copied[table] != expected:
                raise SystemExit(f'{table}: expected {expected} rows but copied {copied[table]}. Nothing was saved.')
    return {'users': len(users), **copied}


def main():
    parser = argparse.ArgumentParser(description='Copy the old SQLite data into Postgres.')
    parser.add_argument('--file', type=Path, default=Path(__file__).parent / 'instance' / 'workspace.sqlite')
    parser.add_argument('--email', help='email you will use with Clerk, if it differs from the old account')
    args = parser.parse_args()
    if not args.file.exists():
        sys.exit(f'No SQLite database at {args.file}')
    import psycopg
    from app import app, connection_options  # creates the Postgres tables if needed
    source = sqlite3.connect(f'{args.file.resolve().as_uri()}?mode=ro', uri=True)
    try:
        with psycopg.connect(app.config['DATABASE_URL'], **connection_options()) as target:
            result = migrate(source, target, args.email)
    finally:
        source.close()
    for table, count in result.items():
        print(f'{table}: {count}')
    print('Done. The SQLite file was not changed.')


if __name__ == '__main__':
    main()
