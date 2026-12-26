"""Cover art and the character thread map, drawn as SVG from the writer's own data.

Shapes use the classes a, b and c, which each genre colors in static/shelf.css. Only numbers
are written into the SVG, so nothing a writer types can reach it from here.
"""
import math
import random

from markupsafe import Markup

GENRE_CLASSES = {
    'Fantasy': 'fantasy', 'Romance': 'romance', 'Mystery': 'mystery', 'Thriller': 'thriller', 'Science fiction': 'scifi',
    'Historical fiction': 'historical', 'Literary fiction': 'literary', 'Adventure': 'adventure', 'Horror': 'horror', 'Slice of life': 'life',
}


def genre_class(genre):
    return 'g-' + GENRE_CLASSES.get(genre, 'other')


def thickness(words):
    """Longer stories make thicker books, in five steps."""
    return 1 + sum(words >= step for step in (2_000, 10_000, 30_000, 60_000))


def circle(kind, x, y, r):
    return f'<circle class="{kind}" cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}"/>'


def path(kind, d):
    return f'<path class="{kind}" d="{d}"/>'


def fantasy(r):
    x = r.randint(60, 120)
    arches = [path('abc'[i % 3], f'M{x - w} 260V{190 - w * .55:.0f}a{w} {w} 0 0 1 {2 * w} 0V260z') for i, w in enumerate((88, 68, 48, 28))]
    return arches + [circle('b', r.randint(10, 170), r.randint(104, 150), r.uniform(1, 2.6)) for _ in range(14)]


def romance(r):
    gap, y = r.randint(24, 40), r.randint(178, 194)
    return [circle('a', 90 - gap, y, 52), circle('b', 90 + gap, y, 52),
            path('c', f'M90 {y - math.sqrt(52**2 - gap**2):.1f}A52 52 0 0 1 90 {y + math.sqrt(52**2 - gap**2):.1f}A52 52 0 0 1 90 {y - math.sqrt(52**2 - gap**2):.1f}z')]


def mystery(r):
    x = r.randint(70, 110)
    return [path('b', f'M{x} 158L{x - 95} 260H{x + 95}z'), circle('a', x, 156, 30), circle('c', x, 150, 11), path('c', f'M{x - 5} 154h10l6 24h-22z')]


def thriller(r):
    lean = r.choice((-1, 1)) * r.randint(50, 80)
    return [path('ab'[i % 2], f'M{x} 260L{x + lean} 112h13L{x + 13} 260z') for i, x in enumerate(range(-70, 260, 26))] + [circle('c', r.randint(50, 130), 186, 24)]


def scifi(r):
    x, y = r.randint(70, 110), 188
    rings = [f'<ellipse class="line-a" cx="{x}" cy="{y}" rx="{w}" ry="{w * .32:.1f}" transform="rotate({r.randint(-28, -12)} {x} {y})"/>' for w in (62, 82, 104)]
    return rings + [circle('a', x, y, 34), path('b', f'M{x - 34} {y}a34 34 0 0 0 68 0z'), circle('c', x + 62, y - 34, 7)]


def historical(r):
    shapes = []
    for row, (y, w) in enumerate(((118, 30), (188, 45))):
        for i in range(180 // w + 1):
            shapes.append(path('ab'[(i + row) % 2], f'M{i * w + 4} {y + 66}v-{40 - w * .2:.0f}a{w / 2 - 4:.1f} {w / 2 - 4:.1f} 0 0 1 {w - 8} 0v{40 - w * .2:.0f}z'))
    return shapes + [circle('c', r.randint(40, 140), 108, 7)]


def literary(r):
    phase = r.uniform(0, 6)
    lines = []
    for i in range(12):
        y = 124 + i * 12
        points = ' '.join(f'{x},{y + 9 * math.sin(x / 24 + phase + i * .42):.1f}' for x in range(-6, 192, 6))
        lines.append(f'<polyline class="line-{"ab"[i % 4 == 3]}" points="{points}"/>')
    return lines


def adventure(r):
    a, b = r.randint(40, 70), r.randint(110, 140)
    return [circle('c', r.randint(60, 130), 138, 20), path('a', f'M-10 260L{a} 146L{a + 76} 260z'), path('b', f'M40 260L{b} 164L{b + 76} 260z'),
            path('c', f'M{a} 146l-13 26 9-4 7 7 8-8 6 3z')]


def horror(r):
    top = 'M0 128' + ''.join(f'L{x + 11} {128 + r.randint(28, 58)}L{x + 22} 128' for x in range(0, 180, 22)) + 'V112H0z'
    low = 'M0 260' + ''.join(f'L{x + 11} {252 - r.randint(24, 52)}L{x + 22} 260' for x in range(-11, 191, 22)) + 'z'
    return [circle('b', 90, 192, 22), circle('c', 90, 192, 7), path('a', top), path('a', low)]


def life(r):
    lit = r.sample(range(12), 4)
    return [f'<rect class="{"b" if i in lit else "a"}" x="{26 + (i % 4) * 33}" y="{124 + (i // 4) * 42}" width="28" height="36"/>' for i in range(12)] + [circle('c', 26 + lit[0] % 4 * 33 + 14, 124 + lit[0] // 4 * 42 + 20, 7)]


def other(r):
    return [circle(r.choice('aab'), 18 + x * 24, 130 + y * 24, r.uniform(3, 11)) for x in range(7) for y in range(6)]


ARTISTS = dict(zip(GENRE_CLASSES, (fantasy, romance, mystery, thriller, scifi, historical, literary, adventure, horror, life)))


def cover_art(genre, seed):
    shapes = ARTISTS.get(genre, other)(random.Random(seed * 7919))
    return Markup('<svg class="cover-art" viewBox="0 0 180 260" preserveAspectRatio="xMidYMax slice" aria-hidden="true">' + ''.join(shapes) + '</svg>')


def character_threads(chapters, events, characters):
    """Lay out one line per character across the placed events; people in the same event run side by side."""
    order = {chapter['id']: index for index, chapter in enumerate(chapters)}
    placed = sorted((event for event in events if event['chapter_id'] in order), key=lambda event: order[event['chapter_id']])
    names = {person['id']: person['title'] for person in characters}
    cast = []
    for event in placed:
        cast += [person for person in event['selected'] if person in names and person not in cast]
    if len(placed) < 2 or not cast:
        return None
    left, step, top, apart, together = 150, 150, 92, 42, 15
    height = top + apart * len(cast) + 10
    tracks = {person: [(left - 34, top + 20 + apart * i)] for i, person in enumerate(cast)}
    columns = []
    for i, event in enumerate(placed):
        x = left + 40 + step * i
        inside = [person for person in cast if person in event['selected']]
        middle = sum(map(cast.index, inside)) / len(inside) if inside else 0
        above = [p for p in cast if p not in inside and cast.index(p) < middle]
        rows = above + inside + [p for p in cast if p not in inside and p not in above]
        gaps = [together if a in inside and b in inside else apart for a, b in zip(rows, rows[1:])]
        y = top + (apart * len(cast) - sum(gaps)) / 2
        places = {}
        for person, gap in zip(rows, gaps + [0]):
            places[person] = y
            tracks[person] += [(x - 16, y), (x + 16, y)]
            y += gap
        ys = [places[person] for person in inside]
        chapter = chapters[order[event['chapter_id']]]
        first = i == 0 or placed[i - 1]['chapter_id'] != event['chapter_id']
        columns.append({'id': event['id'], 'title': event['title'], 'x': x, 'y': min(ys, default=0) - 9, 'height': max(ys, default=0) - min(ys, default=0) + 18 if ys else 0,
                        'chapter': chapter['title'] if first else None, 'number': order[event['chapter_id']] + 1, 'dots': ys, 'names': [names[p] for p in inside]})
    lines = []
    for i, person in enumerate(cast):
        last = max(n for n, event in enumerate(placed) if person in event['selected'])
        points = tracks[person][:1 + 2 * (last + 1)]
        d = f'M{points[0][0]} {points[0][1]:.1f}'
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            half = (x2 - x1) / 2
            d += f'C{x1 + half:.1f} {y1:.1f} {x2 - half:.1f} {y2:.1f} {x2} {y2:.1f}'
        lines.append({'id': person, 'name': names[person], 'path': d, 'y': points[0][1], 'color': i % 6})
    return {'width': left + step * len(placed) + 20, 'height': height, 'lines': lines, 'events': columns}
