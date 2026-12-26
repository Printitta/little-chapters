import atexit
import os
import secrets
import time
import json
import io
import warnings
import math
import calendar
import re
from PIL import Image, ImageOps, UnidentifiedImageError
from datetime import date, timedelta
from functools import wraps
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from flask import Flask, abort, g, jsonify, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.exceptions import BadRequest, ServiceUnavailable
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

import clerk_auth
from artwork import character_threads, cover_art, genre_class, thickness
import trophies
from language import JS_TEXT, LANGUAGES, MONTHS, SHORT_MONTHS, current_language, date_leaf, initial, month_title, show_date, show_year, t, time_left

load_dotenv(Path(__file__).with_name('.env'))

app = Flask(__name__)
Path(app.instance_path).mkdir(exist_ok=True)
key_file = Path(app.instance_path) / 'secret.key'
if not key_file.exists():
    key_file.write_text(secrets.token_hex(32))
    key_file.chmod(0o600)
app.config.update(SECRET_KEY=os.environ.get('SECRET_KEY') or key_file.read_text(),
                  DATABASE_URL=os.environ.get('DATABASE_URL', '').strip(),
                  PERMANENT_SESSION_LIFETIME=timedelta(days=7),
                  # Form tokens last as long as the session, or a chapter left open for an hour could not be saved.
                  WTF_CSRF_TIME_LIMIT=None,
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                  SESSION_COOKIE_SECURE=os.environ.get('HTTPS') == '1', MAX_CONTENT_LENGTH=6_000_000)
if not app.config['DATABASE_URL']:
    raise RuntimeError('DATABASE_URL is not set. Copy .env.example to .env and paste in your Neon connection string.')
CSRFProtect(app)
GUEST_DAYS = 7
MAX_PICTURES = 8
# Pillow never tries its many other file readers on an upload.
PICTURE_FORMATS = ('PNG', 'JPEG', 'WEBP')
CLERK_RECHECK_SECONDS = 600
CHARACTER_FIELDS = [('role', 'Role in the story'), ('want', 'What they want'), ('need', 'What they really need'), ('fear', 'Fear or secret'), ('relationships', 'Relationships & tensions'), ('growth', 'How they change'), ('voice', 'Voice & memorable details')]
CHARACTER_ROLES = ['Main character', 'Co-lead', 'Antagonist', 'Supporting character', 'Mentor', 'Love interest', 'Minor character']
GENRES = ['Fantasy', 'Romance', 'Mystery', 'Thriller', 'Science fiction', 'Historical fiction', 'Literary fiction', 'Adventure', 'Horror', 'Slice of life', 'Other']
THEMES = ['Love & connection', 'Identity & belonging', 'Coming of age', 'Power & responsibility', 'Family & friendship', 'Loss & healing', 'Justice & revenge', 'Freedom & survival', 'Hope & resilience', 'Other']


app.jinja_env.globals.update(cover_art=cover_art, genre_class=genre_class, thickness=thickness, t=t, date_leaf=date_leaf, initial=initial, show_date=show_date, show_year=show_year, time_left=time_left)


@app.context_processor
def character_context():
    account = g.get('account') or ({'name': session.get('name', ''), 'has_photo': False} if session.get('user_id') else None)
    return {'cheer': session.pop('cheer', None), 'account': account, 'lang': current_language(), 'languages': LANGUAGES, 'js_text': JS_TEXT if current_language() == 'th' else {}, 'character_fields': CHARACTER_FIELDS, 'guest_days': GUEST_DAYS, 'character_roles': CHARACTER_ROLES, 'genres': GENRES, 'themes': THEMES}


@app.before_request
def load_owner():
    """Resolve the session to a row in users; guests get one when they first save something."""
    g.owner_id = 0
    if request.path.startswith('/static/'):
        return
    if session.get('user_id'):
        account = db().execute("SELECT COALESCE(NULLIF(display_name,''),name) AS name,photo IS NOT NULL AS has_photo FROM users WHERE id=%s AND NOT guest", (session['user_id'],)).fetchone()
        if account and clerk_session_valid():
            g.account = account
            g.owner_id = session['user_id']
        else:
            session.clear()
    elif session.get('guest_id'):
        guest = db().execute("SELECT last_seen < now() - interval '1 hour' AS stale FROM users WHERE id=%s AND guest", (session['guest_id'],)).fetchone()
        if guest is None:
            session['guest_id'] = 0
            return
        if guest['stale']:
            db().execute('UPDATE users SET last_seen=now() WHERE id=%s AND guest', (session['guest_id'],))
        g.owner_id = session['guest_id']


def clerk_session_valid():
    """Ask Clerk now and then whether this sign-in was ended elsewhere."""
    if time.time() - session.get('clerk_checked', 0) < CLERK_RECHECK_SECONDS:
        return True
    active = clerk_auth.session_active(session.get('clerk_session'))
    if active is False:
        return False
    # None means Clerk could not be reached: keep the writer signed in and ask again later.
    session['clerk_checked'] = int(time.time())
    return True


@app.post('/language')
def choose_language():
    chosen, back = request.form.get('lang'), request.form.get('next', '/')
    if chosen not in LANGUAGES:
        abort(400)
    # Only return to a page on this site.
    # Browsers skip tabs and line breaks in an address, so those could hide a second slash.
    if not back.startswith('/') or back.startswith('//') or re.search(r'[\x00-\x1f\\]', back):
        back = '/'
    response = redirect(back)
    response.set_cookie('lang', chosen, max_age=365 * 86400, httponly=True, samesite='Lax', secure=app.config['SESSION_COOKIE_SECURE'])
    return response


@app.get('/try')
def try_workspace():
    if not session.get('user_id'):
        session.permanent = True
        session.setdefault('guest_id', 0)
    return redirect(url_for('index'))


def chapter_words(chapter):
    if chapter['word_count'] is not None:
        return chapter['word_count']
    return len(chapter['content'].split())


def owner_id():
    return g.owner_id


def ensure_owner():
    if not g.owner_id:
        # Guest workspaces nobody has opened for a while are removed along with their stories.
        db().execute("DELETE FROM users WHERE guest AND last_seen < now() - make_interval(days => %s)", (GUEST_DAYS,))
        g.owner_id = session['guest_id'] = db().execute("INSERT INTO users(name,guest) VALUES('Guest',TRUE) RETURNING id").fetchone()['id']
    return g.owner_id


def sign_in(profile):
    """Match a verified Clerk profile to a local user and move guest drafts into it."""
    guest_id = session.get('guest_id')
    with db().transaction():
        user = db().execute('UPDATE users SET name=%s,email=%s WHERE clerk_id=%s RETURNING id', (profile['name'], profile['email'], profile['clerk_id'])).fetchone()
        if user is None:
            # Accounts imported from the old SQLite database have no Clerk ID until their owner,
            # proven by the email address Clerk verified, signs in for the first time.
            user = db().execute('UPDATE users SET clerk_id=%s,name=%s WHERE id=(SELECT id FROM users WHERE lower(email)=lower(%s) AND clerk_id IS NULL AND NOT guest ORDER BY id LIMIT 1) RETURNING id', (profile['clerk_id'], profile['name'], profile['email'])).fetchone()
        if user is None:
            user = db().execute('INSERT INTO users(name,email,clerk_id) VALUES(%s,%s,%s) ON CONFLICT(clerk_id) DO UPDATE SET name=EXCLUDED.name,email=EXCLUDED.email RETURNING id', (profile['name'], profile['email'], profile['clerk_id'])).fetchone()
        if guest_id and db().execute('SELECT 1 FROM users WHERE id=%s AND guest', (guest_id,)).fetchone():
            db().execute('INSERT INTO pen_names(user_id,name) SELECT %s,name FROM pen_names WHERE user_id=%s ON CONFLICT DO NOTHING', (user['id'], guest_id))
            db().execute('''UPDATE stories SET user_id=%(user)s, pen_name_id=(
                SELECT kept.id FROM pen_names old JOIN pen_names kept ON kept.user_id=%(user)s AND lower(kept.name)=lower(old.name)
                WHERE old.id=stories.pen_name_id) WHERE user_id=%(guest)s''', {'user': user['id'], 'guest': guest_id})
            db().execute('DELETE FROM users WHERE id=%s AND guest', (guest_id,))
            trophies.award(db(), user['id'])
    session.clear()
    session.permanent = True
    session.update(user_id=user['id'], name=profile['name'], clerk_session=profile['session_id'], clerk_checked=int(time.time()))


def connection_options():
    # Neon's pooled endpoint uses PgBouncer, where server-side prepared statements are best avoided.
    return dict(autocommit=True, row_factory=dict_row, prepare_threshold=None, connect_timeout=15)


def pool():
    # Opened on first use so each server worker process gets its own connections.
    if 'db_pool' not in app.extensions:
        app.extensions['db_pool'] = ConnectionPool(app.config['DATABASE_URL'], kwargs=connection_options(), min_size=0, max_size=5, max_idle=120, timeout=20, check=ConnectionPool.check_connection, open=True)
        atexit.register(app.extensions['db_pool'].close)
    return app.extensions['db_pool']


def db():
    if 'db' not in g:
        g.db = pool().getconn()
    return g.db


@app.teardown_appcontext
def close_db(error):
    connection = g.pop('db', None)
    if connection:
        pool().putconn(connection)


def init_db(connection=None):
    if connection is None:
        with psycopg.connect(app.config['DATABASE_URL'], **connection_options()) as connection:
            return init_db(connection)
    with connection.transaction():
        # Several workers may start at once.
        connection.execute('SELECT pg_advisory_xact_lock(724001)')
        connection.execute(Path(__file__).with_name('schema.sql').read_text())
        # Keep legacy scene content while moving the visible workflow to one event board.
        for scene in connection.execute('SELECT * FROM scenes WHERE id NOT IN (SELECT legacy_scene_id FROM timeline WHERE legacy_scene_id IS NOT NULL) ORDER BY id').fetchall():
            connection.execute('INSERT INTO timeline(story_id,title,body,position,chapter_id,legacy_scene_id) VALUES(%s,%s,%s,COALESCE((SELECT MAX(position)+1 FROM timeline WHERE story_id=%s),0),%s,%s)', (scene['story_id'],scene['title'],scene['notes'],scene['story_id'],scene['chapter_id'],scene['id']))


def lock_story(story_id):
    """Hold off other changes to this story's items until the current transaction ends."""
    db().execute('SELECT id FROM stories WHERE id=%s FOR UPDATE', (story_id,))


def story_characters(story_id):
    return db().execute("SELECT id,title,image IS NOT NULL AS has_image FROM notebook WHERE story_id=%s AND kind='character' ORDER BY title,id", (story_id,)).fetchall()


def selected_characters(story_id):
    try:
        ids = set(map(int, request.form.getlist('characters')))
    except ValueError:
        abort(400)
    if not ids <= {row['id'] for row in story_characters(story_id)}:
        abort(400, description='Choose characters from this story.')
    return ids


def set_characters(table, object_id, ids):
    db().execute(f'DELETE FROM {table} WHERE object_id=%s', (object_id,))
    db().cursor().executemany(f'INSERT INTO {table}(object_id,character_id) VALUES(%s,%s)', [(object_id, character_id) for character_id in ids])


def linked_characters_for(table, object_ids):
    """Characters for many events, notes or chapters in one query, keyed by object ID."""
    linked = {object_id: [] for object_id in object_ids}
    if not linked:
        return linked
    if table == 'event_characters':
        query = 'SELECT l.object_id,n.id,n.title,n.image IS NOT NULL AS has_image,l.action,l.target_id,t.title AS target_title FROM event_characters l JOIN notebook n ON n.id=l.character_id LEFT JOIN notebook t ON t.id=l.target_id WHERE l.object_id=ANY(%s) ORDER BY n.title,n.id'
    else:
        query = f'SELECT l.object_id,n.id,n.title,n.image IS NOT NULL AS has_image FROM {table} l JOIN notebook n ON n.id=l.character_id WHERE l.object_id=ANY(%s) ORDER BY n.title,n.id'
    for row in db().execute(query, (list(linked),)):
        linked[row['object_id']].append(row)
    return linked


def linked_characters(table, object_id):
    return linked_characters_for(table, [object_id])[object_id]


def story_events(story_id):
    events = db().execute('SELECT * FROM timeline WHERE story_id=%s ORDER BY position,id', (story_id,)).fetchall()
    linked = linked_characters_for('event_characters', [event['id'] for event in events])
    for event in events:
        event['characters'] = linked[event['id']]
        event['selected'] = [character['id'] for character in event['characters']]
        event['participation'] = {character['id']: character for character in event['characters']}
    return events


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get('user_id') and 'guest_id' not in session:
            if request.path.startswith('/api/'):
                abort(401)
            return redirect(url_for('auth', mode='login'))
        return view(*args, **kwargs)
    return wrapped


def owned_story(story_id):
    story = db().execute('SELECT s.*,p.name AS pen_name FROM stories s LEFT JOIN pen_names p ON p.id=s.pen_name_id WHERE s.id=%s AND s.user_id=%s', (story_id, owner_id())).fetchone()
    if story is None:
        abort(404)
    return story


def pen_names():
    return db().execute('SELECT id,name FROM pen_names WHERE user_id=%s ORDER BY lower(name)', (owner_id(),)).fetchall()


def typed_pen_name():
    name = ' '.join(request.form.get('pen_name', '').split())
    if not name or len(name) > 80:
        abort(400, description='Type a stage name of up to 80 characters.')
    return name


def add_pen_name(name):
    # Typing a name that already exists reuses it, whatever the capitalization.
    return db().execute('INSERT INTO pen_names(user_id,name) VALUES(%s,%s) ON CONFLICT(user_id,lower(name)) DO UPDATE SET name=pen_names.name RETURNING id', (ensure_owner(), name)).fetchone()['id']


def chosen_pen_name():
    """The stage name picked in a story form: an existing one, a newly typed one, or none."""
    choice = request.form.get('pen_name_id', '')
    if not choice:
        return None
    if choice == 'new':
        return add_pen_name(typed_pen_name())
    row = db().execute('SELECT id FROM pen_names WHERE id=%s AND user_id=%s', (choice, owner_id())).fetchone()
    if row is None:
        abort(400, description='Choose one of your stage names.')
    return row['id']


def text_field(name, limit, required=True):
    value = request.form.get(name, '').strip()
    if (required and not value) or len(value) > limit:
        abort(400, description=t('Please check “{field}”. It can be up to {limit} characters.', field=t(name), limit=limit))
    return value


@app.get('/auth/<any(login,register,complete):mode>')
def auth(mode):
    if session.get('user_id'):
        return redirect(url_for('index'))
    g.clerk_page = clerk_auth.configured()
    return render_template('auth.html', mode=mode, clerk_key=clerk_auth.publishable_key(), clerk_host=clerk_auth.frontend_host())


@app.post('/auth/clerk')
def clerk_sign_in():
    try:
        profile = clerk_auth.verify(request)
    except clerk_auth.SignInError as error:
        return jsonify(error=t(str(error))), error.status
    sign_in(profile)
    new_writer = db().execute('SELECT 1 FROM users WHERE id=%s AND NOT pen_name_asked AND NOT EXISTS(SELECT 1 FROM pen_names WHERE user_id=users.id)', (session['user_id'],)).fetchone()
    return jsonify(redirect=url_for('stage_name' if new_writer else 'index'))


@app.route('/stage-name', methods=['GET', 'POST'])
def stage_name():
    if not session.get('user_id'):
        return redirect(url_for('auth', mode='login'))
    if request.method == 'POST':
        with db().transaction():
            if request.form.get('skip') != '1':
                add_pen_name(typed_pen_name())
            db().execute('UPDATE users SET pen_name_asked=TRUE WHERE id=%s', (owner_id(),))
        return redirect(url_for('index'))
    return render_template('stage-name.html')


@app.route('/account', methods=['GET', 'POST'])
def account_page():
    if not session.get('user_id'):
        return redirect(url_for('auth', mode='login'))
    if request.method == 'POST':
        name, bio = ' '.join(text_field('name', 80).split()), text_field('bio', 400, False)
        photo = portrait_from_form(db().execute('SELECT photo FROM users WHERE id=%s', (owner_id(),)).fetchone()['photo'])
        db().execute('UPDATE users SET display_name=%s,bio=%s,photo=%s WHERE id=%s', (name, bio, photo, owner_id()))
        return redirect(url_for('account_page', saved=1))
    profile = db().execute('SELECT email,bio FROM users WHERE id=%s', (owner_id(),)).fetchone()
    # This page can open Clerk's own window for email, password and connected accounts.
    g.clerk_page = clerk_auth.configured()
    return render_template('account.html', profile=profile, pen_names=pen_names(), clerk_key=clerk_auth.publishable_key(), clerk_host=clerk_auth.frontend_host())


@app.get('/trophies')
def trophy_page():
    # Guests see what there is to earn, with anything they have earned so far.
    if 'cheer' not in session:
        celebrate()
    books, ladders = trophies.collection(db(), owner_id())
    return render_template('trophies.html', books=books, ladders=ladders)


@app.get('/account/photo')
def account_photo():
    row = db().execute('SELECT photo FROM users WHERE id=%s AND NOT guest', (owner_id(),)).fetchone()
    if not row or not row['photo']:
        abort(404)
    return app.response_class(row['photo'], mimetype='image/jpeg')


@app.post('/pen-names')
@login_required
def create_pen_name():
    add_pen_name(typed_pen_name())
    return redirect(url_for('account_page', _anchor='stage-names'))


@app.post('/pen-names/<int:pen_name_id>')
@login_required
def rename_pen_name(pen_name_id):
    try:
        changed = db().execute('UPDATE pen_names SET name=%s WHERE id=%s AND user_id=%s', (typed_pen_name(), pen_name_id, owner_id()))
    except psycopg.errors.UniqueViolation:
        abort(400, description='You already have that stage name.')
    if changed.rowcount != 1:
        abort(404)
    return redirect(url_for('account_page', _anchor='stage-names'))


@app.post('/stories/<int:story_id>/pen-name')
@login_required
def set_story_pen_name(story_id):
    owned_story(story_id)
    with db().transaction():
        db().execute('UPDATE stories SET pen_name_id=%s WHERE id=%s AND user_id=%s', (chosen_pen_name(), story_id, owner_id()))
    return redirect(url_for('story_page', story_id=story_id))


@app.post('/logout')
def logout():
    clerk_auth.end_session(session.get('clerk_session'))
    session.clear()
    return redirect(url_for('auth', mode='login', signed_out=1))


def recent_chapters(user_id):
    """The last 3 books edited, each with the chapter edited last. Finished books are left out."""
    return db().execute("""SELECT * FROM (
            SELECT DISTINCT ON (story_id) * FROM (
                SELECT c.id,c.title,c.story_id,c.position,c.updated_at,s.title AS story_title,
                       row_number() OVER (PARTITION BY c.story_id ORDER BY c.position,c.id) AS number
                FROM chapters c JOIN stories s ON s.id=c.story_id WHERE s.user_id=%s AND s.finished_on='') numbered
            ORDER BY story_id,updated_at DESC,position DESC,id DESC) latest
        ORDER BY updated_at DESC,story_id DESC LIMIT 3""", (user_id,)).fetchall()


@app.get('/')
def index():
    if not session.get('user_id'):
        try_workspace()
    stories = []
    chapters_by_story = {}
    for chapter in db().execute('SELECT c.story_id,CASE WHEN c.word_count IS NULL THEN c.content END AS content,c.word_count,c.complete FROM chapters c JOIN stories s ON s.id=c.story_id WHERE s.user_id=%s', (owner_id(),)):
        chapters_by_story.setdefault(chapter['story_id'], []).append(chapter)
    for story in db().execute('SELECT s.*,p.name AS pen_name FROM stories s LEFT JOIN pen_names p ON p.id=s.pen_name_id WHERE s.user_id=%s ORDER BY s.id DESC', (owner_id(),)).fetchall():
        chapters = chapters_by_story.get(story['id'], [])
        story.update(words=sum(map(chapter_words, chapters)), total=len(chapters), done=sum(c['complete'] for c in chapters))
        stories.append(story)
    names = pen_names()
    # One shelf per stage name, then anything without one.
    shelves = [{'name': name['name'], 'stories': [story for story in stories if story['pen_name_id'] == name['id']]} for name in names]
    shelves.append({'name': None, 'stories': [story for story in stories if story['pen_name_id'] is None]})
    shelves = [shelf for shelf in shelves if shelf['stories']]
    dashboard = None
    earned = ahead = ()
    if session.get('user_id'):
        user_id = session['user_id']
        if 'cheer' not in session:
            celebrate()
        earned, ahead = trophies.cabinet(db(), user_id)
        dashboard = {
            'words': sum(story['words'] for story in stories),
            'chapters': sum(story['total'] for story in stories),
            'completed': sum(story['done'] for story in stories),
            'goal': sum(story['goal'] for story in stories),
            'resume': recent_chapters(user_id),
            'deadlines': db().execute("SELECT n.id,n.title,n.due,n.urgency,s.id AS story_id,s.title AS story_title FROM notebook n JOIN stories s ON s.id=n.story_id WHERE s.user_id=%s AND n.kind='task' AND n.done=0 AND n.due<>'' ORDER BY n.urgency=2 DESC,n.due,n.id LIMIT 5", (user_id,)).fetchall(),
        }
    return render_template('index.html', stories=stories, shelves=shelves, pen_names=names, current_pen_name=stories[0]['pen_name_id'] if stories else (names[0]['id'] if names else None), dashboard=dashboard, earned=earned, ahead=ahead, **calendar_data(request.args.get('calendar_month')))


@app.post('/stories')
@login_required
def create_story():
    title, description = text_field('title', 150), text_field('description', 1000, False)
    genre, theme = request.form.get('genre', ''), request.form.get('theme', '')
    if genre not in GENRES + [''] or theme not in THEMES + ['']:
        abort(400, description='Choose a listed genre and theme, or leave them undecided.')
    try:
        goal = int(request.form.get('goal', '50000'))
        if not 1 <= goal <= 10000000:
            raise ValueError()
    except ValueError:
        abort(400, description='Word goal must be between 1 and 10,000,000.')
    with db().transaction():
        new_id = db().execute('INSERT INTO stories(user_id,title,description,goal,genre,theme,pen_name_id) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id', (ensure_owner(), title, description, goal, genre, theme, chosen_pen_name())).fetchone()['id']
    return redirect(url_for('story_page', story_id=new_id))


def urgency_from_form():
    urgency = request.form.get('urgency', '1')
    if urgency not in ('0', '1', '2'):
        abort(400, description='Choose an urgency level.')
    return int(urgency)


@app.route('/calendar', methods=['GET', 'POST'])
def writing_calendar():
    if not session.get('user_id'):
        try_workspace()
    if request.method == 'POST':
        story_id = request.form.get('story_id')
        owned_story(story_id)
        title, body = text_field('title', 150), text_field('body', 10000, False)
        try:
            due = date.fromisoformat(request.form.get('due', ''))
        except ValueError:
            abort(400, description='Choose a valid calendar date.')
        with db().transaction():
            db().execute("INSERT INTO notebook(story_id,kind,title,body,due,urgency) VALUES(%s,'task',%s,%s,%s,%s)", (story_id,title,body,due.isoformat(),urgency_from_form()))
        if request.form.get('return_home') == '1':
            return redirect(url_for('index', calendar_month=f'{due.year:04d}-{due.month:02d}', _anchor='home-calendar'))
        return redirect(url_for('writing_calendar', month=f'{due.year:04d}-{due.month:02d}'))
    data = calendar_data(request.args.get('month'))
    year = int(data['month'][:4])
    return render_template('calendar.html', **data, month_names=list(zip(MONTHS[current_language()], SHORT_MONTHS[current_language()])),
                           picker_years=[f'{value:04d}' for value in range(max(1, year - 10), min(9999, year + 10) + 1)],
                           stories=db().execute('SELECT id,title FROM stories WHERE user_id=%s ORDER BY id DESC',(owner_id(),)).fetchall())


def calendar_data(selected_month=None):
    today = date.today()
    month = selected_month if selected_month is not None else f'{today.year:04d}-{today.month:02d}'
    if not re.fullmatch(r'\d{4}-\d{2}', month):
        abort(400, description='Choose a month in YYYY-MM format.')
    try:
        first = date.fromisoformat(month + '-01')
    except ValueError:
        abort(400, description='Choose a valid month.')
    weeks = calendar.Calendar(firstweekday=0).monthdayscalendar(first.year,first.month)
    tasks = db().execute("SELECT n.id,n.title,n.body,n.due,n.done,n.urgency,s.genre,s.title AS story_title,s.id AS story_id FROM notebook n JOIN stories s ON s.id=n.story_id WHERE s.user_id=%s AND n.kind='task' AND substr(n.due,1,7)=%s ORDER BY n.due,n.done,n.urgency DESC,n.id", (owner_id(),month)).fetchall()
    by_day = {}
    for task in tasks:
        by_day.setdefault(int(task['due'][-2:]),[]).append(task)
    month_index = (first.year-1)*12 + first.month-1
    def month_key(index):
        return f'{index//12+1:04d}-{index%12+1:02d}' if 0 <= index < 9999*12 else None
    return dict(weeks=weeks, tasks=tasks, by_day=by_day, month=month,
                month_title=month_title(first.year, first.month),
                previous_month=month_key(month_index-1), next_month=month_key(month_index+1), today=today.isoformat())


@app.get('/stories/<int:story_id>')
@login_required
def story_page(story_id):
    story = owned_story(story_id)
    chapters = db().execute('SELECT * FROM chapters WHERE story_id=%s ORDER BY position,id', (story_id,)).fetchall()
    for chapter in chapters:
        chapter['words'] = chapter_words(chapter)
    scenes = db().execute('SELECT * FROM scenes WHERE story_id=%s ORDER BY position,id', (story_id,)).fetchall()
    entries = [dict(row) for row in db().execute('SELECT id,story_id,kind,title,body,due,done,urgency,profile,image IS NOT NULL AS image FROM notebook WHERE story_id=%s ORDER BY done, urgency=2 DESC, CASE WHEN due = \'\' THEN 1 ELSE 0 END, due, id', (story_id,))]
    linked = linked_characters_for('note_characters', [entry['id'] for entry in entries])
    for entry in entries:
        entry['profile'] = json.loads(entry['profile'])
        entry['characters'] = linked[entry['id']]
        entry['selected'] = [character['id'] for character in entry['characters']]
    story = {**story, 'words': sum(chapter['words'] for chapter in chapters)}
    beats, characters = story_events(story_id), story_characters(story_id)
    return render_template('story.html', story=story, pen_names=pen_names(), chapters=chapters, scenes=scenes,
                           entries=entries, beats=beats, characters=characters, threads=character_threads(chapters, beats, characters), pictures=story_pictures(story_id), today=date.today().isoformat(),
                           words=story['words'], done=sum(c['complete'] for c in chapters))


def cheer_for(new, heading='', note=''):
    """What the browser should celebrate: new trophies in a window, anything smaller in a corner message."""
    if new:
        book = next((trophy for trophy in new if trophy['kind'] == 'book'), None)
        heading = t('You finished “{title}”', title=book['name']) if book else t('New trophy') if len(new) == 1 else t('New trophies')
        return {'heading': heading, 'note': note, 'trophies': new, 'small': False}
    return {'heading': heading, 'note': note, 'trophies': [], 'small': True} if heading else None


def celebrate(heading='', note=''):
    """Show a celebration on the next page."""
    cheer = cheer_for(trophies.award(db(), owner_id()), heading, note)
    if cheer:
        session['cheer'] = cheer


def on_white(picture):
    """Transparent areas become white rather than black."""
    picture = picture.convert('RGBA')
    flat = Image.new('RGB', picture.size, 'white')
    flat.paste(picture, mask=picture.getchannel('A'))
    return flat


def pictures_from_form():
    """Each uploaded picture as (large, small) JPEG bytes, turned upright and without its metadata."""
    pictures = []
    for upload in request.files.getlist('pictures'):
        if not upload.filename:
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(upload.stream, formats=PICTURE_FORMATS) as picture:
                    flat = on_white(ImageOps.exif_transpose(picture))
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            abort(400, description='That image could not be read. Choose a smaller PNG, JPEG, or WebP image.')
        sizes = []
        for side in (1600, 520):
            flat.thumbnail((side, side))
            output = io.BytesIO()
            flat.save(output, format='JPEG', quality=82)
            sizes.append(output.getvalue())
        pictures.append(tuple(sizes))
    return pictures


def add_pictures(story_id, column, object_id, pictures):
    """Column is note_id, event_id or chapter_id. Call inside a transaction."""
    if not pictures:
        return
    lock_story(story_id)
    if db().execute(f'SELECT COUNT(*) AS count FROM images WHERE {column}=%s', (object_id,)).fetchone()['count'] + len(pictures) > MAX_PICTURES:
        abort(400, description='You can add up to 8 pictures here.')
    db().cursor().executemany(f'INSERT INTO images(story_id,{column},data,small) VALUES(%s,%s,%s,%s)', [(story_id, object_id, *sizes) for sizes in pictures])


def story_pictures(story_id):
    """Picture ids for each idea, event and chapter: pictures['event_id', 3] -> [7, 8]"""
    found = {}
    for row in db().execute('SELECT id,note_id,event_id,chapter_id FROM images WHERE story_id=%s ORDER BY id', (story_id,)):
        for column in ('note_id', 'event_id', 'chapter_id'):
            if row[column]:
                found.setdefault((column, row[column]), []).append(row['id'])
    return found


@app.get('/images/<int:image_id>')
@app.get('/images/<int:image_id>/<any(small):size>')
@login_required
def picture(image_id, size='data'):
    if not db().execute('SELECT 1 FROM images i JOIN stories s ON s.id=i.story_id WHERE i.id=%s AND s.user_id=%s', (image_id, owner_id())).fetchone():
        abort(404)
    # A picture never changes, so the browser may keep it, but it has to ask each time whether this person may see it.
    response = app.response_class(mimetype='image/jpeg')
    response.set_etag(f'{image_id}-{size}')
    response.headers['Cache-Control'] = 'private, no-cache'
    if f'{image_id}-{size}' in request.if_none_match:
        response.status_code = 304
    else:
        response.set_data(db().execute(f'SELECT {size} AS picture FROM images WHERE id=%s', (image_id,)).fetchone()['picture'])
    return response


@app.post('/images/<int:image_id>/delete')
@login_required
def delete_picture(image_id):
    image = db().execute('DELETE FROM images i USING stories s WHERE i.id=%s AND s.id=i.story_id AND s.user_id=%s RETURNING i.story_id,i.event_id,i.chapter_id', (image_id, owner_id())).fetchone()
    if image is None:
        abort(404)
    chapter_id = image['chapter_id']
    if image['event_id'] and request.form.get('return_to') == 'chapter':
        chapter_id = db().execute('SELECT chapter_id FROM timeline WHERE id=%s', (image['event_id'],)).fetchone()['chapter_id']
    if chapter_id:
        return redirect(url_for('chapter_page', chapter_id=chapter_id))
    return redirect(url_for('story_page', story_id=image['story_id'], _anchor=f"event-{image['event_id']}" if image['event_id'] else 'idea'))


def portrait_from_form(image):
    """The portrait after any upload, crop or removal in the submitted form."""
    if request.form.get('remove_image') == 'on':
        image = None
    upload = request.files.get('image')
    image_source = upload.stream if upload and upload.filename else io.BytesIO(image) if image and request.form.get('crop_mode') == '1' else None
    if image_source:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(image_source, formats=PICTURE_FORMATS) as portrait:
                    portrait = ImageOps.exif_transpose(portrait)
                    if request.form.get('crop_mode') == '1':
                        try:
                            x, y, size = [float(request.form.get(key, '')) for key in ('crop_x','crop_y','crop_size')]
                            if not all(math.isfinite(value) for value in (x,y,size)) or not (0 <= x <= 1 and 0 <= y <= 1 and 0 < size <= 1):
                                raise ValueError()
                            width, height = portrait.size
                            side = max(1, round(min(width,height) * size))
                            left, top = round(x * width), round(y * height)
                            if left + side > width or top + side > height:
                                raise ValueError()
                            portrait = portrait.crop((left,top,left+side,top+side))
                        except ValueError:
                            abort(400, description='The crop is outside the image. Please adjust it and try again.')
                    portrait.thumbnail((800, 800))
                    output = io.BytesIO()
                    on_white(portrait).save(output, format='JPEG', quality=85)
                    image = output.getvalue()
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            abort(400, description='That image could not be read. Choose a smaller PNG, JPEG, or WebP image.')
    return image


@app.post('/stories/<int:story_id>/notebook')
@login_required
def save_note(story_id):
    owned_story(story_id)
    kind = request.form.get('kind')
    if kind not in ('character', 'idea', 'task'):
        abort(400)
    pictures = pictures_from_form() if kind == 'idea' else []
    # A picture can be an idea by itself.
    title = text_field('title', 150, not pictures) or t('Picture')
    body = text_field('body', 10000, False)
    due = request.form.get('due', '') if kind == 'task' else ''
    if due:
        try:
            due = date.fromisoformat(due).isoformat()
        except ValueError:
            abort(400, description='Choose a valid deadline.')
    done = int(kind == 'task' and request.form.get('done') == 'on')
    urgency = urgency_from_form() if kind == 'task' else 1
    character_ids = selected_characters(story_id) if kind != 'character' else set()
    entry_id = request.form.get('entry_id')
    existing = None
    if entry_id:
        existing = db().execute('SELECT * FROM notebook WHERE id=%s AND story_id=%s AND kind=%s', (entry_id, story_id, kind)).fetchone()
        if existing is None:
            abort(404)
    profile = json.dumps({key: text_field(key, 3000, False) for key, _ in CHARACTER_FIELDS}) if kind == 'character' else '{}'
    image = portrait_from_form(existing['image'] if existing else None) if kind == 'character' else None
    with db().transaction():
        if entry_id:
            cursor = db().execute('UPDATE notebook SET title=%s,body=%s,due=%s,done=%s,urgency=%s WHERE id=%s AND story_id=%s AND kind=%s', (title, body, due, done, urgency, entry_id, story_id, kind))
            if cursor.rowcount != 1:
                abort(404)
        else:
            entry_id = db().execute('INSERT INTO notebook(story_id,kind,title,body,due,done,urgency) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id', (story_id, kind, title, body, due, done, urgency)).fetchone()['id']
        db().execute('UPDATE notebook SET profile=%s,image=%s WHERE id=%s AND story_id=%s', (profile, image, entry_id, story_id))
        set_characters('note_characters', entry_id, character_ids)
        add_pictures(story_id, 'note_id', entry_id, pictures)
    if done and not (existing and existing['done']):
        celebrate(t('Milestone complete'), title)
    return redirect(url_for('story_page', story_id=story_id, _anchor=kind))


@app.get('/stories/<int:story_id>/characters/<int:entry_id>/image')
@login_required
def character_image(story_id, entry_id):
    owned_story(story_id)
    entry = db().execute("SELECT image FROM notebook WHERE id=%s AND story_id=%s AND kind='character'", (entry_id, story_id)).fetchone()
    if not entry or not entry['image']:
        abort(404)
    return app.response_class(entry['image'], mimetype='image/jpeg')


@app.post('/stories/<int:story_id>/timeline')
@login_required
def save_beat(story_id):
    owned_story(story_id)
    title, body = text_field('title', 150), text_field('body', 10000, False)
    chapter_id = request.form.get('chapter_id') or None
    if chapter_id and not db().execute('SELECT id FROM chapters WHERE id=%s AND story_id=%s', (chapter_id, story_id)).fetchone():
        abort(400, description='Choose a chapter from this story.')
    character_ids = selected_characters(story_id)
    allowed = {row['id'] for row in story_characters(story_id)}
    participation = {}
    for character_id in character_ids:
        action = text_field(f'action_{character_id}', 1500, False)
        target = request.form.get(f'target_{character_id}') or None
        if target:
            try:
                target = int(target)
            except ValueError:
                abort(400)
            if target not in allowed:
                abort(400, description='Interaction targets must belong to this story.')
        participation[character_id] = (action, target)
    beat_id = request.form.get('beat_id')
    pictures = pictures_from_form()
    with db().transaction():
        lock_story(story_id)
        if beat_id:
            changed = db().execute('UPDATE timeline SET title=%s,body=%s,chapter_id=%s WHERE id=%s AND story_id=%s', (title, body, chapter_id, beat_id, story_id))
            if changed.rowcount != 1:
                abort(404)
        else:
            beat_id = db().execute('INSERT INTO timeline(story_id,title,body,position,chapter_id) VALUES(%s,%s,%s,COALESCE((SELECT MAX(position)+1 FROM timeline WHERE story_id=%s),0),%s) RETURNING id', (story_id,title,body,story_id,chapter_id)).fetchone()['id']
        set_characters('event_characters', beat_id, character_ids)
        for character_id, (action, target) in participation.items():
            db().execute('UPDATE event_characters SET action=%s,target_id=%s WHERE object_id=%s AND character_id=%s', (action, target, beat_id, character_id))
        add_pictures(story_id, 'event_id', beat_id, pictures)
    return redirect(url_for('story_page', story_id=story_id, _anchor='timeline'))


@app.post('/stories/<int:story_id>/timeline/<int:beat_id>/move')
@login_required
def move_beat(story_id, beat_id):
    owned_story(story_id)
    direction = request.form.get('direction')
    if direction not in ('up','down'):
        abort(400)
    with db().transaction():
        lock_story(story_id)
        current = db().execute('SELECT chapter_id FROM timeline WHERE id=%s AND story_id=%s', (beat_id,story_id)).fetchone()
        if current is None:
            abort(404)
        ids = [row['id'] for row in db().execute('SELECT id FROM timeline WHERE story_id=%s AND chapter_id IS NOT DISTINCT FROM %s ORDER BY position,id', (story_id,current['chapter_id']))]
        if beat_id not in ids:
            abort(404)
        index = ids.index(beat_id)
        neighbor = index + (-1 if direction == 'up' else 1)
        if 0 <= neighbor < len(ids):
            ids[index], ids[neighbor] = ids[neighbor], ids[index]
            db().cursor().executemany('UPDATE timeline SET position=%s WHERE id=%s AND story_id=%s', [(position, item, story_id) for position, item in enumerate(ids)])
    return redirect(url_for('story_page', story_id=story_id, _anchor='timeline'))


@app.get('/stories/<int:story_id>/download')
@login_required
def download_story(story_id):
    story = owned_story(story_id)
    parts = [story['title'], t('By') + ' ' + story['pen_name'] if story['pen_name'] else '', story['description'], t('Genre') + ': ' + t(story['genre']), t('Theme') + ': ' + t(story['theme'])]
    for chapter in db().execute('SELECT * FROM chapters WHERE story_id=%s ORDER BY position,id', (story_id,)):
        parts.extend([chapter['title'], chapter['content']])
    for entry in db().execute('SELECT kind,title,body,due,done,urgency,profile FROM notebook WHERE story_id=%s ORDER BY kind,id', (story_id,)):
        parts.extend([t(entry['kind'].upper()) + ': ' + entry['title'], entry['body'], t('Due') + ': ' + show_date(entry['due']) if entry['due'] else '', t('Urgent') if entry['urgency'] == 2 else '', t('Complete') if entry['done'] else ''])
        profile = json.loads(entry['profile'])
        parts.extend(t(label) + ': ' + (t(profile[key]) if key == 'role' else profile[key]) for key, label in CHARACTER_FIELDS if profile.get(key))
    parts.append(t('STORY TIMELINE'))
    beats = db().execute('SELECT t.*,c.title AS chapter_title FROM timeline t LEFT JOIN chapters c ON c.id=t.chapter_id WHERE t.story_id=%s ORDER BY t.chapter_id IS NOT NULL,c.position,c.id,t.position,t.id', (story_id,)).fetchall()
    casts = linked_characters_for('event_characters', [beat['id'] for beat in beats])
    for number, beat in enumerate(beats, 1):
        cast = casts[beat['id']]
        parts.extend([str(number) + '. ' + beat['title'], t('Chapter') + ': ' + (beat['chapter_title'] or t('Unplaced')), beat['body'], t('Characters') + ': ' + ', '.join(row['title'] for row in cast)])
        parts.extend(row['title'] + ': ' + row['action'] + (' → ' + row['target_title'] if row['target_title'] else '') for row in cast if row['action'] or row['target_title'])
    return app.response_class('\n\n'.join(parts), mimetype='text/plain', headers={'Content-Disposition':'attachment; filename="story-notebook.txt"'})


@app.post('/stories/<int:story_id>/chapters')
@login_required
def create_chapter(story_id):
    owned_story(story_id)
    title = text_field('title', 150)
    event_id = request.form.get('event_id')
    with db().transaction():
        lock_story(story_id)
        if event_id:
            event = db().execute('SELECT id FROM timeline WHERE id=%s AND story_id=%s', (event_id, story_id)).fetchone()
            if event is None:
                abort(404)
        new_id = db().execute('INSERT INTO chapters(story_id,title,position) VALUES(%s,%s,COALESCE((SELECT MAX(position)+1 FROM chapters WHERE story_id=%s),0)) RETURNING id', (story_id, title, story_id)).fetchone()['id']
        if event_id:
            db().execute('UPDATE timeline SET chapter_id=%s,position=0 WHERE id=%s AND story_id=%s', (new_id,event_id,story_id))
    if event_id:
        return redirect(url_for('story_page', story_id=story_id, _anchor='event-' + str(event['id'])))
    return redirect(url_for('chapter_page', chapter_id=new_id))


def owned_chapter(chapter_id):
    chapter = db().execute('SELECT * FROM chapters WHERE id=%s', (chapter_id,)).fetchone()
    if chapter is None:
        abort(404)
    owned_story(chapter['story_id'])
    return chapter


@app.get('/chapters/<int:chapter_id>')
@login_required
def chapter_page(chapter_id):
    chapter = owned_chapter(chapter_id)
    beats = [beat for beat in story_events(chapter['story_id']) if beat['chapter_id'] == chapter_id]
    selected = [row['id'] for row in linked_characters('chapter_characters', chapter_id)]
    cast_ids = set(selected) | {person['id'] for beat in beats for person in beat['characters']} | {person['target_id'] for beat in beats for person in beat['characters'] if person['target_id']}
    characters = story_characters(chapter['story_id'])
    # Text is only needed for chapters whose words were never counted in the browser
    contents = db().execute("SELECT id,title,complete,word_count,CASE WHEN word_count IS NULL THEN content ELSE '' END AS content FROM chapters WHERE story_id=%s ORDER BY position,id", (chapter['story_id'],)).fetchall()
    story = owned_story(chapter['story_id'])
    story = {**story, 'words': sum(map(chapter_words, contents))}
    place = next(i for i, row in enumerate(contents) if row['id'] == chapter_id)
    return render_template('chapter.html', chapter=chapter, words=chapter_words(chapter), story=story, contents=contents, number=place + 1, pictures=story_pictures(chapter['story_id']),
                           previous=contents[place - 1] if place else None, following=contents[place + 1] if place + 1 < len(contents) else None, characters=characters, selected=selected, beats=beats, chapter_cast=[person for person in characters if person['id'] in cast_ids])


@app.post('/chapters/<int:chapter_id>/images')
@login_required
def add_chapter_pictures(chapter_id):
    story_id = owned_chapter(chapter_id)['story_id']
    pictures = pictures_from_form()
    with db().transaction():
        add_pictures(story_id, 'chapter_id', chapter_id, pictures)
    return redirect(url_for('chapter_page', chapter_id=chapter_id, _anchor='pictures'))


@app.post('/chapters/<int:chapter_id>/characters')
@login_required
def save_chapter_characters(chapter_id):
    chapter = owned_chapter(chapter_id)
    ids = selected_characters(chapter['story_id'])
    with db().transaction():
        set_characters('chapter_characters', chapter_id, ids)
    return redirect(url_for('chapter_page', chapter_id=chapter_id))


@app.post('/stories/<int:story_id>/delete')
@login_required
def delete_story(story_id):
    owned_story(story_id)
    # Everything inside the story goes with it (ON DELETE CASCADE).
    db().execute('DELETE FROM stories WHERE id=%s AND user_id=%s', (story_id, owner_id()))
    return redirect(url_for('index'))


@app.post('/chapters/<int:chapter_id>/delete')
@login_required
def delete_chapter(chapter_id):
    story_id = owned_chapter(chapter_id)['story_id']
    with db().transaction():
        lock_story(story_id)
        # Its events are kept: they join the end of Unplaced, in the same order.
        db().execute("""UPDATE timeline SET chapter_id=NULL, position=position+(SELECT COALESCE(MAX(position)+1,0) FROM timeline WHERE story_id=%s AND chapter_id IS NULL)
                        WHERE story_id=%s AND chapter_id=%s""", (story_id, story_id, chapter_id))
        db().execute('DELETE FROM chapters WHERE id=%s AND story_id=%s', (chapter_id, story_id))
    return redirect(url_for('story_page', story_id=story_id, _anchor='chapters'))


@app.post('/stories/<int:story_id>/timeline/<int:beat_id>/delete')
@login_required
def delete_beat(story_id, beat_id):
    owned_story(story_id)
    with db().transaction():
        lock_story(story_id)
        beat = db().execute('DELETE FROM timeline WHERE id=%s AND story_id=%s RETURNING legacy_scene_id', (beat_id, story_id)).fetchone()
        if beat is None:
            abort(404)
        # Otherwise init_db would make the event again from its old scene.
        db().execute('DELETE FROM scenes WHERE id=%s AND story_id=%s', (beat['legacy_scene_id'], story_id))
    return redirect(url_for('story_page', story_id=story_id, _anchor='timeline'))


@app.post('/stories/<int:story_id>/notebook/<int:entry_id>/delete')
@login_required
def delete_note(story_id, entry_id):
    owned_story(story_id)
    entry = db().execute('DELETE FROM notebook WHERE id=%s AND story_id=%s RETURNING kind,due', (entry_id, story_id)).fetchone()
    if entry is None:
        abort(404)
    return back_from_note(story_id, entry, request.form.get('return_to'))


def back_from_note(story_id, entry, page):
    """Return to wherever the button was pressed: a calendar, the home page or the story."""
    month = entry['due'][:7] or None
    if page == 'calendar':
        return redirect(url_for('writing_calendar', month=month))
    if page == 'home':
        return redirect(url_for('index', calendar_month=month, _anchor='home-calendar'))
    return redirect(url_for('story_page', story_id=story_id, _anchor=entry['kind']))


@app.post('/stories/<int:story_id>/notebook/<int:entry_id>/done')
@login_required
def complete_milestone(story_id, entry_id):
    owned_story(story_id)
    done = int(request.form.get('done') == '1')
    entry = db().execute("UPDATE notebook SET done=%s WHERE id=%s AND story_id=%s AND kind='task' RETURNING kind,due,title", (done, entry_id, story_id)).fetchone()
    if entry is None:
        abort(404)
    if done:
        celebrate(t('Milestone complete'), entry['title'])
    return back_from_note(story_id, entry, request.args.get('back'))


@app.post('/stories/<int:story_id>/finish')
@login_required
def finish_story(story_id):
    owned_story(story_id)
    if request.form.get('finished') == '1':
        if not db().execute('SELECT 1 FROM chapters WHERE story_id=%s LIMIT 1', (story_id,)).fetchone():
            abort(400, description='Write a chapter before finishing the book.')
        db().execute("UPDATE stories SET finished_on=%s WHERE id=%s AND finished_on=''", (date.today().isoformat(), story_id))
        celebrate()
    else:
        with db().transaction():
            db().execute("UPDATE stories SET finished_on='' WHERE id=%s", (story_id,))
            db().execute('DELETE FROM trophies WHERE user_id=%s AND key=%s', (owner_id(), f'book-{story_id}'))
    return redirect(url_for('story_page', story_id=story_id))


@app.post('/pen-names/<int:pen_name_id>/delete')
@login_required
def delete_pen_name(pen_name_id):
    if db().execute('DELETE FROM pen_names WHERE id=%s AND user_id=%s', (pen_name_id, owner_id())).rowcount != 1:
        abort(404)
    return redirect(url_for('account_page', _anchor='stage-names'))


@app.post('/api/stories/<int:story_id>/events/order')
@login_required
def order_events(story_id):
    owned_story(story_id)
    data = request.get_json()
    if not isinstance(data, dict) or not isinstance(data.get('groups'), list):
        abort(400)
    valid_chapters = {row['id'] for row in db().execute('SELECT id FROM chapters WHERE story_id=%s', (story_id,))} | {None}
    groups, ids, chapter_ids = [], [], []
    for group in data['groups']:
        if not isinstance(group, dict) or not isinstance(group.get('ids'), list):
            abort(400)
        chapter_id = group.get('chapter_id')
        if chapter_id is not None and type(chapter_id) is not int:
            abort(400)
        if chapter_id not in valid_chapters or any(type(item) is not int for item in group['ids']):
            abort(400)
        groups.append(group)
        chapter_ids.append(chapter_id)
        ids.extend(group['ids'])
    if len(chapter_ids) != len(set(chapter_ids)) or set(chapter_ids) != valid_chapters or len(ids) != len(set(ids)):
        abort(400)
    with db().transaction():
        lock_story(story_id)
        expected = {row['id'] for row in db().execute('SELECT id FROM timeline WHERE story_id=%s', (story_id,))}
        if set(ids) != expected:
            abort(409, description='Events changed in another tab. Reload before moving them.')
        for group in groups:
            for position, event_id in enumerate(group['ids']):
                db().execute('UPDATE timeline SET chapter_id=%s,position=%s WHERE id=%s AND story_id=%s', (group['chapter_id'], position, event_id, story_id))
    return jsonify(saved=True)


@app.post('/api/stories/<int:story_id>/chapters/order')
@login_required
def order_chapters(story_id):
    owned_story(story_id)
    data = request.get_json()
    ids = data.get('ids') if isinstance(data, dict) else None
    if not isinstance(ids, list) or any(type(item) is not int for item in ids) or len(ids) != len(set(ids)):
        abort(400)
    with db().transaction():
        lock_story(story_id)
        expected = {row['id'] for row in db().execute('SELECT id FROM chapters WHERE story_id=%s', (story_id,))}
        if set(ids) != expected:
            abort(409, description='Chapters have changed. Reload before rearranging them.')
        db().cursor().executemany('UPDATE chapters SET position=%s WHERE id=%s AND story_id=%s', [(position, chapter_id, story_id) for position, chapter_id in enumerate(ids)])
    return jsonify(saved=True)


@app.post('/api/chapters/<int:chapter_id>')
@login_required
def save_chapter(chapter_id):
    owned_chapter(chapter_id)
    data = request.get_json()
    if not isinstance(data, dict) or not isinstance(data.get('content'), str) or not isinstance(data.get('title'), str) or not data['title'].strip() or len(data['title']) > 150 or len(data['content']) > 1_000_000 or type(data.get('version')) is not int or type(data.get('complete')) is not bool:
        abort(400)
    words = data.get('words')
    if words is not None and (type(words) is not int or not 0 <= words <= len(data['content'])):
        abort(400)
    with db().transaction():
        cursor = db().execute('UPDATE chapters SET title=%s,content=%s,complete=%s,word_count=%s,version=version+1,updated_at=now() WHERE id=%s AND version=%s', (data['title'].strip(), data['content'], int(data['complete']), words, chapter_id, data['version']))
        if cursor.rowcount != 1:
            return jsonify(error=t('This chapter changed in another tab. Download your draft before reloading.')), 409
    return jsonify(version=data['version'] + 1, cheer=cheer_for(trophies.award(db(), owner_id())))


@app.post('/stories/<int:story_id>/scenes')
@login_required
def create_scene(story_id):
    owned_story(story_id)
    chapter_id = request.form.get('chapter_id') or None
    if chapter_id and not db().execute('SELECT id FROM chapters WHERE id=%s AND story_id=%s', (chapter_id, story_id)).fetchone():
        abort(400)
    with db().transaction():
        lock_story(story_id)
        title, notes = text_field('title', 150), text_field('notes', 2000, False)
        scene_id = db().execute("INSERT INTO scenes(story_id,chapter_id,title,notes,position) VALUES(%s,%s,%s,%s,COALESCE((SELECT MAX(position)+1 FROM scenes WHERE story_id=%s),0)) RETURNING id", (story_id, chapter_id, title, notes, story_id)).fetchone()['id']
        db().execute('INSERT INTO timeline(story_id,title,body,position,chapter_id,legacy_scene_id) VALUES(%s,%s,%s,COALESCE((SELECT MAX(position)+1 FROM timeline WHERE story_id=%s),0),%s,%s)', (story_id,title,notes,story_id,chapter_id,scene_id))
    return redirect(url_for('story_page', story_id=story_id, _anchor='timeline'))


@app.post('/api/stories/<int:story_id>/board')
@login_required
def save_board(story_id):
    owned_story(story_id)
    data = request.get_json()
    if not isinstance(data, dict) or set(data) != {'ideas', 'drafting', 'ready'} or any(not isinstance(v, list) for v in data.values()):
        abort(400)
    ids = [item for column in data.values() for item in column]
    if any(type(item) is not int for item in ids):
        abort(400)
    with db().transaction():
        lock_story(story_id)
        expected = {row['id'] for row in db().execute('SELECT id FROM scenes WHERE story_id=%s', (story_id,))}
        if len(ids) != len(set(ids)) or set(ids) != expected:
            abort(409, description='The scene board changed. Reload before reorganizing it.')
        for stage, items in data.items():
            for position, scene_id in enumerate(items):
                db().execute('UPDATE scenes SET stage=%s,position=%s WHERE id=%s AND story_id=%s', (stage, position, scene_id, story_id))
    return jsonify(saved=True)


@app.errorhandler(psycopg.DataError)
def invalid_value(error):
    # Malformed IDs, numbers too large for a column, or NUL characters in text.
    return error_page(BadRequest('Something in that request was not valid. Please check it and try again.'))


@app.errorhandler(psycopg.OperationalError)
def database_unavailable(error):
    app.logger.error('Database unavailable: %s', type(error).__name__)
    return error_page(ServiceUnavailable('Your stories could not be reached just now. Please try again in a moment.'))


ERROR_MESSAGES = {
    401: 'You have been signed out. Download your draft, then sign in again.',
    404: 'We could not find that page.',
    405: 'We could not find that page.',
    413: 'That upload is too large. Choose fewer or smaller pictures.',
    500: 'Something in the app went wrong. Please try again.',
}


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(409)
@app.errorhandler(413)
@app.errorhandler(500)
def error_page(error):
    message = ERROR_MESSAGES.get(error.code, error.description)
    if request.path.startswith('/api/'):
        return jsonify(error=t(message)), error.code
    return render_template('error.html', message=message), error.code


@app.after_request
def security_headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Referrer-Policy'] = 'same-origin'
    response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data: blob:; frame-ancestors 'none'; form-action 'self'"
    if app.config['SESSION_COOKIE_SECURE']:
        response.headers['Strict-Transport-Security'] = 'max-age=31536000'
    if g.get('clerk_page'):
        # Only the sign-in pages may load Clerk; everything else keeps the strict policy.
        response.headers['Content-Security-Policy'] = clerk_auth.content_security_policy()
    if not request.path.startswith('/static/') and request.endpoint != 'picture':
        response.headers['Cache-Control'] = 'no-store'
    return response


init_db()

if __name__ == '__main__':
    app.run(port=5001)
