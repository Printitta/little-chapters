"""Trophies: a few steps for words, chapters and milestones, and one for every finished book.

Once earned a trophy is stored, so deleting old work never takes it away."""
from datetime import date

from language import show_date, t

# kind: [(needed, name), ...] from bronze to gold
LADDERS = {
    'words': [(1_000, 'First thousand'), (10_000, 'Ten thousand words'), (50_000, 'Novel length')],
    'chapters': [(1, 'First chapter'), (10, 'Ten chapters'), (25, 'Twenty-five chapters')],
    'milestones': [(1, 'First milestone'), (5, 'Five milestones'), (20, 'Twenty milestones')],
}
TOTALS = {'words': 'Words written: {n}', 'chapters': 'Chapters completed: {n}', 'milestones': 'Milestones completed: {n}'}
STATS = r"""SELECT
    (SELECT COALESCE(SUM(CASE WHEN c.word_count IS NOT NULL THEN c.word_count WHEN c.content ~ '\S' THEN cardinality(regexp_split_to_array(btrim(c.content), '\s+')) ELSE 0 END),0)
       FROM chapters c JOIN stories s ON s.id=c.story_id WHERE s.user_id=%(user)s) AS words,
    (SELECT COUNT(*) FROM chapters c JOIN stories s ON s.id=c.story_id WHERE s.user_id=%(user)s AND c.complete=1) AS chapters,
    (SELECT COUNT(*) FROM notebook n JOIN stories s ON s.id=n.story_id WHERE s.user_id=%(user)s AND n.kind='task' AND n.done=1) AS milestones"""


def describe(key, title=''):
    """What to draw and say for a stored trophy."""
    kind, number = key.split('-')
    if kind == 'book':
        return {'kind': 'book', 'tier': 3, 'name': title, 'text': t('Book finished')}
    tier, name = next((i, name) for i, (needed, name) in enumerate(LADDERS[kind], 1) if needed == int(number))
    return {'kind': kind, 'tier': tier, 'name': t(name), 'text': t(TOTALS[kind], n=f'{int(number):,}')}


def award(connection, user_id):
    """Store any trophies this writer has now reached and return only the new ones."""
    stats = connection.execute(STATS, {'user': user_id}).fetchone()
    reached = [(f'{kind}-{needed}', '') for kind, steps in LADDERS.items() for needed, _ in steps if stats[kind] >= needed]
    reached += [(f"book-{story['id']}", story['title']) for story in connection.execute("SELECT id,title FROM stories WHERE user_id=%s AND finished_on<>'' ORDER BY finished_on,id", (user_id,))]
    if not reached:
        return []
    keys, titles = map(list, zip(*reached))
    new = {row['key'] for row in connection.execute('''INSERT INTO trophies(user_id,key,title,earned_on) SELECT %s,key,title,%s FROM unnest(%s::text[],%s::text[]) AS new(key,title)
        ON CONFLICT DO NOTHING RETURNING key''', (user_id, date.today().isoformat(), keys, titles))}
    return [describe(key, title) for key, title in reached if key in new]


def collection(connection, user_id):
    """Everything there is to earn, for the trophy page: finished books, then each ladder in full."""
    rows = {row['key']: row for row in connection.execute('SELECT key,title,earned_on FROM trophies WHERE user_id=%s ORDER BY earned_on,key', (user_id,))}
    stats = connection.execute(STATS, {'user': user_id}).fetchone()
    books = [{**describe(key, row['title']), 'earned': show_date(row['earned_on'])} for key, row in rows.items() if key.startswith('book-')]
    ladders = {kind: [{**describe(f'{kind}-{needed}'), 'have': min(stats[kind], needed), 'needed': needed,
                       'earned': show_date(rows[f'{kind}-{needed}']['earned_on']) if f'{kind}-{needed}' in rows else ''} for needed, _ in steps]
               for kind, steps in LADDERS.items()}
    return books, ladders


def cabinet(connection, user_id):
    """Every earned trophy, then the next step of each ladder with the progress toward it."""
    rows = connection.execute('SELECT key,title,earned_on FROM trophies WHERE user_id=%s ORDER BY earned_on,key', (user_id,)).fetchall()
    stats = connection.execute(STATS, {'user': user_id}).fetchone()
    earned = [{**describe(row['key'], row['title']), 'earned': show_date(row['earned_on'])} for row in rows]
    earned.sort(key=lambda trophy: (trophy['kind'] != 'book', -trophy['tier']))
    keys = {row['key'] for row in rows}
    ahead = []
    for kind, steps in LADDERS.items():
        needed = next((needed for needed, _ in steps if f'{kind}-{needed}' not in keys), None)
        if needed:
            ahead.append({**describe(f'{kind}-{needed}'), 'have': stats[kind], 'needed': needed})
    return earned, ahead
