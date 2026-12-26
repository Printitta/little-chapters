import re
import io
import json
from PIL import Image
import atexit
import base64
import os
import sqlite3
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

# Set before importing app, so the real database and Clerk keys in .env are never used by tests.
if os.environ.get('TEST_DATABASE_URL'):
    os.environ['DATABASE_URL'] = os.environ['TEST_DATABASE_URL']
else:
    import pixeltable_pgserver as pgserver
    # A short path: Unix socket paths have a length limit.
    postgres_dir = tempfile.TemporaryDirectory(prefix='lc-pg-')
    postgres = pgserver.get_server(postgres_dir.name, cleanup_mode='stop')
    os.environ['DATABASE_URL'] = postgres.get_uri()
os.environ['CLERK_PUBLISHABLE_KEY'] = 'pk_test_' + base64.b64encode(b'example.clerk.accounts.dev$').decode()
os.environ['CLERK_SECRET_KEY'] = 'sk_test_not_a_real_key'
os.environ['APP_ORIGINS'] = 'http://localhost:5001'

import clerk_auth
from app import CHARACTER_FIELDS, CHARACTER_ROLES, GENRES, THEMES, app, db, init_db
from artwork import cover_art, thickness
from language import JS_TEXT, THAI, initial
from migrate_sqlite import migrate

atexit.register(lambda: 'db_pool' in app.extensions and app.extensions['db_pool'].close())

class AppTestCase(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True)
        with app.app_context():
            db().execute('TRUNCATE users,pen_names,stories,chapters,scenes,notebook,timeline,event_characters,note_characters,chapter_characters RESTART IDENTITY CASCADE')
        # No test may contact Clerk; those that need an answer set one.
        for name, value in [('end_session', None), ('session_active', True)]:
            patcher = mock.patch.object(clerk_auth, name, return_value=value)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        self.client = app.test_client()

    def token(self, client=None):
        response = (client or self.client).get('/no-such-page')  # any page works; this one never redirects
        return re.search(r'name="csrf-token" content="([^"]+)"', response.text).group(1)

    def post(self, path, data, client=None):
        client = client or self.client
        return client.post(path, data={**data, 'csrf_token':self.token(client)})

    def api(self, path, data, client=None):
        client = client or self.client
        return client.post(path, json=data, headers={'X-CSRFToken':self.token(client)})

    def register(self, email='writer@example.com', client=None):
        """Sign in as the writer Clerk would report for this email."""
        profile = {'clerk_id':'user_'+email, 'session_id':'sess_'+email, 'email':email, 'name':'Writer'}
        with mock.patch.object(clerk_auth, 'verify', return_value=profile):
            response = self.api('/auth/clerk', {}, client)
        self.assertEqual(response.status_code, 200)
        return response

    def setup_story(self):
        self.register()
        self.post('/stories', {'title':'A story', 'goal':'100'})
        self.post('/stories/1/chapters', {'title':'The beginning'})


class WorkspaceTests(AppTestCase):
    def test_home_calendar_uses_existing_planner_entries(self):
        self.setup_story()
        self.post('/stories/1/notebook',{'kind':'task','title':'Existing outline','body':'Remember the reveal','due':'2027-04-12'})
        page=self.client.get('/?calendar_month=2027-04').text
        self.assertIn('id="home-calendar"',page)
        self.assertIn('Existing outline',page)
        self.assertIn('Remember the reveal',page)
        self.assertIn('data-calendar-day="2027-04-12"',page)
        self.assertIn('data-calendar-details="2027-04-12"',page)
        self.assertIn('Double-click',page)
        response=self.post('/calendar',{'story_id':'1','title':'Day details','body':'Revise the confrontation','due':'2027-04-12','return_home':'1'})
        self.assertIn('calendar_month=2027-04',response.location)
        self.assertIn('#home-calendar',response.location)
        for path in ['/?calendar_month=2027-04','/calendar?month=2027-04','/stories/1']:
            self.assertIn('Revise the confrontation',self.client.get(path).text)
        self.post('/stories/1/notebook',{'kind':'task','entry_id':'2','title':'Day details updated','body':'Revised plan','due':'2027-05-01','done':'on'})
        self.client.get('/stories/1')  # shows the celebration once
        self.assertNotIn('Day details updated',self.client.get('/?calendar_month=2027-04').text)
        self.assertIn('Revised plan',self.client.get('/?calendar_month=2027-05').text)
        other=app.test_client()
        self.register('home-calendar-other@example.com',other)
        self.assertNotIn('Revised plan',other.get('/?calendar_month=2027-05').text)
        with app.app_context():
            self.assertEqual(db().execute("SELECT COUNT(*) AS count FROM notebook WHERE kind='task'").fetchone()['count'],2)

    def test_calendar_months_planner_sync_and_privacy(self):
        self.assertEqual(self.client.get('/calendar').status_code,200)
        self.post('/stories',{'title':'Calendar story','goal':'100'})
        result=self.post('/calendar',{'story_id':'1','title':'Leap day writing','due':'2028-02-29','body':'Finish the opening'})
        self.assertEqual(result.status_code,302)
        self.assertIn('month=2028-02',result.location)
        page=self.client.get('/calendar?month=2028-02').text
        self.assertIn('February 2028',page)
        self.assertNotIn('Jump to month',page)
        self.assertIn('data-picker-year',page)
        self.assertIn('href="/calendar?month=2028-12"',page)
        self.assertIn('Leap day writing',page)
        self.assertIn('month=2028-01',page)
        self.assertIn('month=2028-03',page)
        self.assertNotIn('Leap day writing',self.client.get('/calendar?month=2028-03').text)
        self.assertIn('Leap day writing',self.client.get('/stories/1').text)
        self.post('/stories/1/notebook',{'entry_id':'1','kind':'task','title':'Leap day writing','due':'2028-03-01','done':'on'})
        self.client.get('/stories/1')  # shows the celebration once
        self.assertNotIn('Leap day writing',self.client.get('/calendar?month=2028-02').text)
        march=self.client.get('/calendar?month=2028-03').text
        self.assertIn('Leap day writing',march)
        self.assertIn('Complete ·',march)
        self.assertEqual(self.post('/calendar',{'story_id':'1','title':'Invalid','due':'2027-02-29'}).status_code,400)
        for month in ['bad','2028-13','0000-01']:
            self.assertEqual(self.client.get('/calendar?month='+month).status_code,400)
        self.assertEqual(self.client.get('/calendar?month=0001-01').status_code,200)
        self.assertEqual(self.client.get('/calendar?month=9999-12').status_code,200)
        self.register()
        other=app.test_client()
        self.register('calendar-other@example.com',other)
        self.assertNotIn('Leap day writing',other.get('/calendar?month=2028-03').text)
        self.assertEqual(self.post('/calendar',{'story_id':'1','title':'Intruder','due':'2028-03-01'},other).status_code,404)
        self.assertIn('Leap day writing',self.client.get('/calendar?month=2028-03').text)

    def test_personal_dashboard_is_account_specific(self):
        guest_page=self.client.get('/').text
        self.assertNotIn('Your personal writing dashboard',guest_page)
        self.assertNotIn('id="home-calendar"',guest_page)
        self.setup_story()
        self.api('/api/chapters/1', {'title':'My unfinished draft','content':'One two three','complete':False,'version':0})
        self.post('/stories/1/notebook', {'kind':'task','title':'My overdue milestone','due':'2000-01-01'})
        self.post('/stories/1/notebook', {'kind':'task','title':'Finished milestone','due':'2000-01-02','done':'on'})
        other=app.test_client()
        self.register('other-writer@example.com',other)
        self.post('/stories',{'title':'Other private story','goal':'100'},other)
        self.post('/stories/2/notebook',{'kind':'task','title':'Other private deadline','due':'2099-01-01'},other)
        self.client.get('/stories/1')  # shows the celebration once
        page=self.client.get('/').text
        self.assertIn('Your personal writing dashboard',page)
        self.assertIn('id="home-calendar"',page)
        self.assertIn('My unfinished draft',page)
        self.assertIn('My overdue milestone',page)
        self.assertIn('Overdue',page)
        self.assertIn('>3</strong> of 100 words',page)
        self.assertNotIn('Finished milestone',page)
        self.assertNotIn('Other private',page)
        self.assertNotIn('other-writer@example.com',page)
        other_page=other.get('/').text
        self.assertNotIn('My overdue milestone',other_page)
        self.assertNotIn('My unfinished draft',other_page)
        self.post('/logout',{})
        self.assertNotIn('Your personal writing dashboard',self.client.get('/').text)

    def test_chapter_reordering_persistence_and_authorization(self):
        self.client.get('/')
        self.post('/stories', {'title':'Order test','goal':'100'})
        for title in ['Opening','Middle','Finale']:
            self.post('/stories/1/chapters', {'title':title})
        self.post('/stories/1/timeline',{'title':'Final event','chapter_id':'3'})
        self.assertEqual(self.api('/api/stories/1/chapters/order',{'ids':[3,1,2]}).status_code,200)
        self.assertEqual(self.api('/api/stories/1/chapters/order',{'ids':[1,1,2]}).status_code,400)
        self.assertEqual(self.api('/api/stories/1/chapters/order',{'ids':[1,2,999]}).status_code,409)
        outsider=app.test_client()
        self.register('outsider@example.com',outsider)
        self.assertEqual(self.api('/api/stories/1/chapters/order',{'ids':[3,1,2]},outsider).status_code,404)
        self.register()
        self.post('/stories/1/chapters', {'title':'Epilogue'})
        with app.app_context():
            rows=db().execute('SELECT title FROM chapters WHERE story_id=1 ORDER BY position,id').fetchall()
            self.assertEqual([row['title'] for row in rows],['Finale','Opening','Middle','Epilogue'])
            self.assertEqual(db().execute('SELECT chapter_id FROM timeline').fetchone()['chapter_id'],3)
        exported=self.client.get('/stories/1/download').text
        self.assertLess(exported.index('Finale'),exported.index('Opening'))
        page=self.client.get('/stories/1').text
        self.assertIn('data-chapter-drag',page)
        self.assertIn('data-add-event',page)

    def test_portrait_crop_and_invalid_crop_preserves_image(self):
        self.setup_story()
        picture=Image.new('RGB',(100,50),'red')
        picture.paste('blue',(50,0,100,50))
        upload=io.BytesIO()
        picture.save(upload,format='PNG')
        upload.seek(0)
        response=self.post('/stories/1/notebook',{'kind':'character','title':'Cropped portrait','image':(upload,'two-colors.png'),'crop_mode':'1','crop_x':'0.5','crop_y':'0','crop_size':'1'})
        self.assertEqual(response.status_code,302)
        saved=self.client.get('/stories/1/characters/1/image').data
        with Image.open(io.BytesIO(saved)) as cropped:
            self.assertEqual(cropped.size,(50,50))
            red,green,blue=cropped.getpixel((25,25))
            self.assertGreater(blue,240)
            self.assertLess(red,10)
        for x in ['nan','inf','1','-1']:
            response=self.post('/stories/1/notebook',{'kind':'character','entry_id':'1','title':'Cropped portrait','crop_mode':'1','crop_x':x,'crop_y':'0','crop_size':'1'})
            self.assertEqual(response.status_code,400)
            self.assertEqual(self.client.get('/stories/1/characters/1/image').data,saved)
        response=self.post('/stories/1/notebook',{'kind':'character','entry_id':'1','title':'Cropped portrait','crop_mode':'1','crop_x':'0.25','crop_y':'0.25','crop_size':'0.5'})
        self.assertEqual(response.status_code,302)
        with Image.open(io.BytesIO(self.client.get('/stories/1/characters/1/image').data)) as cropped:
            self.assertEqual(cropped.size,(25,25))

    def test_story_choices_interactions_and_new_chapter_drop(self):
        self.client.get('/')
        self.post('/stories', {'title':'Letters','goal':'200','genre':'Mystery','theme':'Family & friendship'})
        for name in ['Mira','Rowan']:
            self.post('/stories/1/notebook', {'kind':'character','title':name,'role':'Main character'})
        self.post('/stories/1/timeline', {'title':'A secret','characters':['1','2'],'action_1':'Hides the letter','target_1':'2','action_2':'Searches the house'})
        result = self.post('/stories/1/chapters', {'title':'The letter','event_id':'1'})
        self.assertEqual(result.status_code,302)
        self.assertIn('#event-1',result.location)
        page = self.client.get('/chapters/1').text
        self.assertIn('index-card',page)
        self.assertIn('cast-card',page)
        self.assertIn('Hides the letter',page)
        self.assertIn('Rowan',page)
        self.assertEqual(self.post('/stories/1/chapters',{'title':'Invalid','event_id':'999'}).status_code,404)
        self.post('/stories',{'title':'Elsewhere','goal':'100'})
        self.post('/stories/2/notebook',{'title':'Outsider','kind':'character'})
        self.assertEqual(self.post('/stories/1/timeline',{'title':'Invalid','characters':['1'],'target_1':'3'}).status_code,400)
        self.assertEqual(self.post('/stories/2/chapters',{'title':'Intrusion','event_id':'1'}).status_code,404)
        self.assertEqual(self.post('/stories',{'title':'Invalid','goal':'100','theme':'bad-value'}).status_code,400)
        self.register()
        with app.app_context():
            story = db().execute('SELECT * FROM stories WHERE id=1').fetchone()
            self.assertEqual(story['genre'],'Mystery')
            self.assertEqual(story['theme'],'Family & friendship')
            involvement = db().execute('SELECT e.action,n.title FROM event_characters e JOIN notebook n ON n.id=e.target_id WHERE e.action=%s',('Hides the letter',)).fetchone()
            self.assertEqual(involvement['title'],'Rowan')
            self.assertEqual(db().execute('SELECT COUNT(*) AS count FROM chapters').fetchone()['count'],1)
        self.assertIn('Hides the letter → Rowan', self.client.get('/stories/1/download').text)

    def test_connected_board_order_cast_and_guest_transfer(self):
        self.client.get('/')
        self.post('/stories', {'title':'Linked story','goal':'100'})
        for title in ['Beginning','Ending']:
            self.post('/stories/1/chapters', {'title':title})
        self.post('/stories/1/notebook', {'kind':'character','title':'Mira'})
        self.post('/stories/1/notebook', {'kind':'idea','title':'A question','characters':['1']})
        for title in ['Letter','Departure','Return']:
            self.post('/stories/1/timeline', {'title':title,'chapter_id':'1','characters':['1']})
        groups = [{'chapter_id':None,'ids':[]},{'chapter_id':1,'ids':[2,1]},{'chapter_id':2,'ids':[3]}]
        self.assertEqual(self.api('/api/stories/1/events/order', {'groups':groups}).status_code,200)
        self.post('/chapters/2/characters', {'characters':['1']})
        page = self.client.get('/chapters/2').text
        self.assertIn('#event-3', page)
        self.assertIn('#character-1', page)
        self.assertNotIn('#event-2', page)
        story = self.client.get('/stories/1').text
        self.assertNotIn('The idea garden', story)
        self.assertIn('chapter-timeline', story)
        self.assertIn('href="/chapters/2"', story)
        self.assertEqual(self.api('/api/stories/1/events/order', {'groups':[{'chapter_id':None,'ids':[999]}]}).status_code,400)
        self.post('/stories', {'title':'Foreign story','goal':'100'})
        self.post('/stories/2/notebook', {'kind':'character','title':'Foreign person'})
        self.post('/stories/2/chapters', {'title':'Foreign chapter'})
        self.assertEqual(self.post('/stories/1/timeline', {'title':'Wrong chapter','chapter_id':'3'}).status_code,400)
        self.assertEqual(self.post('/stories/1/timeline', {'title':'Wrong cast','characters':['3']}).status_code,400)
        self.assertEqual(self.post('/chapters/1/characters', {'characters':['3']}).status_code,400)
        self.register()
        with app.app_context():
            events = db().execute('SELECT * FROM timeline WHERE chapter_id=1 ORDER BY position,id').fetchall()
            self.assertEqual([row['title'] for row in events],['Departure','Letter'])
            self.assertEqual(db().execute('SELECT COUNT(*) AS count FROM event_characters').fetchone()['count'],3)
            self.assertEqual(db().execute('SELECT COUNT(*) AS count FROM note_characters').fetchone()['count'],1)
            self.assertEqual(db().execute('SELECT COUNT(*) AS count FROM chapter_characters').fetchone()['count'],1)

    def test_old_scenes_migrate_once(self):
        self.setup_story()
        with app.app_context():
            db().execute("INSERT INTO scenes(story_id,chapter_id,title,notes) VALUES(1,1,'Old scene','Keep this')")
            init_db()
            init_db()
            rows = db().execute("SELECT * FROM timeline WHERE title='Old scene'").fetchall()
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['chapter_id'],1)
            self.assertEqual(rows[0]['body'],'Keep this')

    def test_portrait_fields_and_timeline_transfer(self):
        self.client.get('/')
        self.post('/stories', {'title':'New world','goal':'100'})
        picture = io.BytesIO()
        Image.new('RGB', (10,10), 'blue').save(picture, format='PNG')
        picture.seek(0)
        result = self.post('/stories/1/notebook', {'kind':'character','title':'Mira','body':'Earlier notes','want':'Find home','fear':'The sea','image':(picture,'portrait.png')})
        self.assertEqual(result.status_code,302)
        self.assertEqual(self.client.get('/stories/1/characters/1/image').mimetype,'image/jpeg')
        for title in ['The letter','The journey','The return']:
            self.post('/stories/1/timeline', {'title':title,'body':'A turning point'})
        self.post('/stories/1/timeline/3/move', {'direction':'up'})
        self.post('/stories/1/timeline/3/move', {'direction':'up'})
        page = self.client.get('/stories/1').text
        self.assertIn('Find home',page)
        self.assertIn('Earlier notes',page)
        stranger = app.test_client()
        stranger.get('/')
        self.assertEqual(stranger.get('/stories/1/characters/1/image').status_code,404)
        self.assertEqual(self.post('/stories/1/timeline/1/move',{'direction':'up'},stranger).status_code,404)
        self.assertEqual(self.post('/stories/1/notebook',{'kind':'character','title':'Invalid','image':(io.BytesIO(b'not an image'),'bad.png')}).status_code,400)
        self.register()
        with app.app_context():
            entry = db().execute('SELECT * FROM notebook').fetchone()
            self.assertEqual(json.loads(entry['profile'])['want'],'Find home')
            self.assertTrue(entry['image'])
            beats = db().execute('SELECT title FROM timeline ORDER BY position,id').fetchall()
            self.assertEqual([b['title'] for b in beats],['The return','The letter','The journey'])
        export = self.client.get('/stories/1/download').text
        self.assertIn('What they want: Find home',export)
        self.assertLess(export.index('The return'),export.index('The letter'))
        self.post('/stories/1/notebook',{'kind':'character','entry_id':'1','title':'Mira','want':'Stay home','body':'Earlier notes','remove_image':'on'})
        self.assertEqual(self.client.get('/stories/1/characters/1/image').status_code,404)

    def test_private_data_and_relations(self):
        self.setup_story()
        self.post('/stories/1/scenes', {'title':'Opening', 'chapter_id':'1'})
        stranger = app.test_client()
        self.register('other@example.com', stranger)
        self.assertNotIn('A story', stranger.get('/').text)
        for path in ['/stories/1', '/chapters/1']:
            self.assertEqual(stranger.get(path).status_code,404)
        self.assertEqual(self.api('/api/chapters/1', {}, stranger).status_code,404)
        self.assertEqual(self.api('/api/stories/1/board', {}, stranger).status_code,404)
        self.assertEqual(self.post('/stories/1/scenes', {'title':'Intruder'}, stranger).status_code,404)
        self.post('/stories', {'title':'Other story','goal':'50'}, stranger)
        self.assertEqual(self.post('/stories/2/scenes', {'title':'Wrong chapter','chapter_id':'1'}, stranger).status_code,400)

    def test_guest_workspace_and_registration_transfer(self):
        self.assertIn('Your bookshelf', self.client.get('/').text)
        self.client.get('/try')
        self.post('/stories', {'title':'Guest novel','goal':'100'})
        self.post('/stories/1/chapters', {'title':'Opening'})
        self.assertEqual(self.api('/api/chapters/1', {'title':'Opening','content':'Guest draft words','complete':True,'version':0}).status_code,200)
        self.post('/stories/1/scenes', {'title':'A spark','chapter_id':'1'})
        self.api('/api/stories/1/board', {'ideas':[], 'drafting':[], 'ready':[1]})
        other = app.test_client()
        other.get('/try')
        self.assertNotIn('Guest novel', other.get('/').text)
        self.assertEqual(other.get('/chapters/1').status_code,404)
        self.assertIn('Download draft', self.client.get('/chapters/1').text)
        with app.app_context():
            self.assertEqual(db().execute('SELECT COUNT(*) AS count FROM stories s JOIN users u ON u.id=s.user_id WHERE NOT u.guest').fetchone()['count'],0)
        self.register()
        self.assertIn('Guest novel', self.client.get('/').text)
        self.assertIn('Guest draft words', self.client.get('/chapters/1').text)
        with app.app_context():
            scene = db().execute('SELECT * FROM scenes').fetchone()
            self.assertEqual(scene['stage'], 'ready')
            self.assertEqual(scene['chapter_id'], 1)

    def test_guest_drafts_transfer_to_existing_account(self):
        self.register()
        self.post('/stories', {'title':'Existing story','goal':'100'})
        self.post('/logout', {})
        self.client.get('/try')
        self.post('/stories', {'title':'Guest story','goal':'100'})
        self.register()
        page = self.client.get('/').text
        self.assertIn('Existing story', page)
        self.assertIn('Guest story', page)

    def test_notebook_deadlines_export_and_transfer(self):
        self.client.get('/')
        self.post('/stories', {'title':'Notebook story','goal':'100'})
        for kind in ['character','idea','task']:
            self.assertEqual(self.post('/stories/1/notebook', {'kind':kind,'title':kind,'body':'Private notes','due':'2026-12-30'}).status_code,302)
        self.assertEqual(self.post('/stories/1/notebook', {'kind':'task','title':'Bad date','due':'2026-02-30'}).status_code,400)
        self.post('/stories/1/notebook', {'kind':'task','entry_id':'3','title':'Finish draft','body':'Updated','due':'2027-01-01','done':'on'})
        self.assertRegex(self.client.get('/stories/1').text, r'class="entry-status">.*?Done</span> · <time')
        download = self.client.get('/stories/1/download')
        self.assertIn('attachment', download.headers['Content-Disposition'])
        self.assertIn('Private notes', download.text)
        stranger = app.test_client()
        stranger.get('/')
        self.assertEqual(stranger.get('/stories/1/download').status_code,404)
        self.assertEqual(self.post('/stories/1/notebook', {'kind':'idea','title':'Intruder'}, stranger).status_code,404)
        self.register()
        with app.app_context():
            self.assertEqual(db().execute('SELECT COUNT(*) AS count FROM notebook').fetchone()['count'],3)
            row = db().execute("SELECT * FROM notebook WHERE kind='task'").fetchone()
            self.assertEqual(row['due'],'2027-01-01')
            self.assertEqual(row['done'],1)

    def test_autosave_conflict_progress_and_login(self):
        self.setup_story()
        data = {'title':'First chapter', 'content':'One two three', 'complete':True, 'version':0}
        self.assertEqual(self.api('/api/chapters/1',data).json['version'], 1)
        self.assertEqual(self.api('/api/chapters/1',data).status_code,409)
        self.assertIn('3 words', self.client.get('/').text)
        self.assertIn('1/1 chapters', self.client.get('/').text)
        self.post('/logout', {})
        self.assertEqual(self.client.get('/chapters/1').status_code,302)
        self.assertEqual(self.api('/api/chapters/1',data).status_code,401)
        self.register()
        self.assertIn('One two three', self.client.get('/chapters/1').text)

    def test_board_order_persistence_and_invalid_payload(self):
        self.setup_story()
        for title in ['First','Second','Third']:
            self.post('/stories/1/scenes', {'title':title})
        board = {'ideas':[3,1], 'drafting':[2], 'ready':[]}
        self.assertEqual(self.api('/api/stories/1/board',board).status_code,200)
        with app.app_context():
            rows = db().execute('SELECT id FROM scenes WHERE stage=%s ORDER BY position',('ideas',)).fetchall()
            self.assertEqual([r['id'] for r in rows], [3,1])
        self.assertEqual(self.api('/api/stories/1/board',{'ideas':[1,1,3],'drafting':[],'ready':[]}).status_code,409)
        self.assertEqual(self.api('/api/stories/1/board',{'ideas':[999],'drafting':[],'ready':[]}).status_code,409)
        self.assertEqual(self.client.get('/stories/1').status_code,200)

    def test_csrf_validation_and_html_escaping(self):
        self.assertEqual(self.client.post('/auth/clerk', data={'email':'x@y.com'}).status_code,400)
        self.setup_story()
        self.assertEqual(self.post('/stories',{'title':'Bad','goal':'0'}).status_code,400)
        self.post('/stories/1/scenes',{'title':'<script>alert(1)</script>'})
        self.assertNotIn('<script>alert(1)</script>', self.client.get('/stories/1').text)
        self.assertIn('&lt;script&gt;', self.client.get('/stories/1').text)


class StageNameTests(AppTestCase):
    def names(self, user_id):
        with app.app_context():
            return [row['name'] for row in db().execute('SELECT name FROM pen_names WHERE user_id=%s ORDER BY id', (user_id,))]

    def test_prompt_after_first_sign_in(self):
        self.assertEqual(self.client.get('/stage-name').status_code, 302)
        self.assertEqual(self.register().json['redirect'], '/stage-name')
        self.assertIn('What name do you write under?', self.client.get('/stage-name').text)
        self.assertEqual(self.post('/stage-name', {'pen_name':'   '}).status_code, 400)
        self.post('/stage-name', {'pen_name':'  Mira   Vale '})
        self.assertEqual(self.names(1), ['Mira Vale'])
        self.assertEqual(self.register().json['redirect'], '/')
        other = app.test_client()
        self.register('skips@example.com', other)
        self.post('/stage-name', {'skip':'1'}, other)
        self.assertEqual(self.register('skips@example.com', other).json['redirect'], '/')

    def test_choose_or_type_when_creating_and_group_shelf(self):
        self.register()
        self.post('/stories', {'title':'Plain story','goal':'100'})
        self.assertNotIn('shelf-name">No stage name', self.client.get('/').text)
        self.post('/stories', {'title':'Zed one','goal':'100','pen_name_id':'new','pen_name':'Zed Quill'})
        self.post('/stories', {'title':'Zed two','goal':'100','pen_name_id':'1'})
        self.post('/stories', {'title':'Ana one','goal':'100','pen_name_id':'new','pen_name':'Ana Reed'})
        self.post('/stories', {'title':'Zed three','goal':'100','pen_name_id':'new','pen_name':'zed quill'})
        self.assertEqual(self.names(1), ['Zed Quill','Ana Reed'])
        shelf = self.client.get('/').text.split('id="new-story"')[0].split('id="bookshelf"')[1]
        order = [shelf.index(text) for text in ['shelf-name">Ana Reed','<strong>Ana one','shelf-name">Zed Quill','<strong>Zed three','<strong>Zed two','<strong>Zed one','shelf-name">No stage name','<strong>Plain story']]
        self.assertEqual(order, sorted(order))
        self.assertIn('volume-author">Zed Quill', shelf)
        self.assertIn('by Zed Quill', self.client.get('/stories/2').text)
        self.assertIn('By Zed Quill', self.client.get('/stories/2/download').text)
        self.assertEqual(self.post('/stories', {'title':'No name','goal':'100','pen_name_id':'new'}).status_code, 400)
        with app.app_context():
            self.assertEqual(db().execute('SELECT COUNT(*) AS count FROM stories').fetchone()['count'], 5)

    def test_change_rename_and_privacy(self):
        self.setup_story()
        self.post('/stories/1/pen-name', {'pen_name_id':'new','pen_name':'Mira Vale'})
        self.assertIn('by Mira Vale', self.client.get('/stories/1').text)
        self.post('/pen-names', {'pen_name':'Other Me'})
        self.assertEqual(self.post('/pen-names/1', {'pen_name':'other me'}).status_code, 400)
        self.post('/pen-names/1', {'pen_name':'M. Vale'})
        self.assertIn('by M. Vale', self.client.get('/stories/1').text)
        other = app.test_client()
        self.register('other@example.com', other)
        self.assertNotIn('M. Vale', other.get('/').text)
        self.assertEqual(self.post('/pen-names/1', {'pen_name':'Stolen'}, other).status_code, 404)
        self.assertEqual(self.post('/stories/1/pen-name', {'pen_name_id':''}, other).status_code, 404)
        self.assertEqual(self.post('/stories', {'title':'Borrowed','goal':'1','pen_name_id':'1'}, other).status_code, 400)
        self.post('/stories/1/pen-name', {'pen_name_id':''})
        self.assertIn('No stage name', self.client.get('/stories/1').text)

    def test_guest_stage_names_merge_on_sign_in(self):
        self.register()
        self.post('/pen-names', {'pen_name':'Mira Vale'})
        guest = app.test_client()
        guest.get('/')
        self.post('/stories', {'title':'Guest A','goal':'1','pen_name_id':'new','pen_name':'mira vale'}, guest)
        self.post('/stories', {'title':'Guest B','goal':'1','pen_name_id':'new','pen_name':'New Name'}, guest)
        self.register(client=guest)
        self.assertEqual(self.names(1), ['Mira Vale','New Name'])
        with app.app_context():
            rows = db().execute('SELECT s.title,p.name FROM stories s JOIN pen_names p ON p.id=s.pen_name_id AND p.user_id=s.user_id ORDER BY s.id').fetchall()
        self.assertEqual([(row['title'],row['name']) for row in rows], [('Guest A','Mira Vale'),('Guest B','New Name')])


class AccountTests(AppTestCase):
    def photo(self):
        upload = io.BytesIO()
        Image.new('RGB', (40, 40), 'red').save(upload, format='PNG')
        upload.seek(0)
        return upload

    def test_edit_personal_information(self):
        self.assertEqual(self.client.get('/account').status_code, 302)
        self.register()
        self.assertIn('href="/account"', self.client.get('/').text)
        self.assertEqual(self.client.get('/account/photo').status_code, 404)
        response = self.post('/account', {'name':' Mira  Vale ','bio':'Writes <b>sea</b> stories','image':(self.photo(),'me.png')})
        self.assertIn('/account', response.location)
        page = self.client.get('/account').text
        self.assertIn('Mira Vale', page)
        self.assertIn('Writes &lt;b&gt;sea&lt;/b&gt; stories', page)
        self.assertEqual(self.client.get('/account/photo').mimetype, 'image/jpeg')
        self.register()
        self.assertIn('Welcome back, Mira Vale.', self.client.get('/').text)
        self.assertEqual(self.post('/account', {'name':' '}).status_code, 400)
        self.assertEqual(self.post('/account', {'name':'Mira','image':(io.BytesIO(b'no'),'x.png')}).status_code, 400)
        self.assertEqual(self.client.get('/account/photo').status_code, 200)
        other = app.test_client()
        self.register('other@example.com', other)
        self.assertEqual(other.get('/account/photo').status_code, 404)
        self.assertNotIn('Mira Vale', other.get('/account').text)
        self.post('/account', {'name':'Mira','remove_image':'on'})
        self.assertEqual(self.client.get('/account/photo').status_code, 404)

    def test_cover_art_and_threads(self):
        self.assertEqual(cover_art('Romance', 3), cover_art('Romance', 3))
        self.assertEqual(len({cover_art(genre, 1) for genre in GENRES}), len(GENRES))
        self.assertEqual([thickness(n) for n in [0, 2000, 10000, 30000, 60000]], [1, 2, 3, 4, 5])
        self.setup_story()
        self.assertNotIn('data-threads', self.client.get('/stories/1').text)
        self.post('/stories/1/chapters', {'title':'Second'})
        for name in ['Ines', 'Rowan', 'Away']:
            self.post('/stories/1/notebook', {'kind':'character','title':name})
        for title, chapter, cast in [('Late', '2', ['2']), ('Early', '1', ['1', '2']), ('Loose', '', ['3']), ('Quiet', '2', [])]:
            self.post('/stories/1/timeline', {'title':title,'chapter_id':chapter,'characters':cast})
        page = self.client.get('/stories/1').text
        self.assertIn('data-threads', page)
        threads = page[page.index('data-threads'):]
        threads = threads[:threads.index('</svg></div></section>')]
        self.assertEqual(threads.count('class="thread color-'), 2)
        self.assertNotIn('Loose', threads)
        self.assertNotIn('Away', threads)
        self.assertLess(threads.index('Early'), threads.index('Late'))
        self.assertNotIn('nan', threads)


class WritingDeskTests(AppTestCase):
    def test_contents_totals_and_neighbours(self):
        self.setup_story()
        for title in ['Second <i>', 'Third']:
            self.post('/stories/1/chapters', {'title':title})
        for number, words in [(1, 5), (2, 3)]:
            self.api(f'/api/chapters/{number}', {'title':f'Part {number}','content':'one two three four five','complete':number == 1,'version':0,'words':words})
        page = self.client.get('/chapters/2').text
        self.assertIn('Chapter 2', page)
        self.assertIn('id="story-words">8<', page)
        self.assertIn('data-other="5"', page)
        self.assertIn('href="/chapters/1" rel="prev"', page)
        self.assertIn('href="/chapters/3" rel="next"', page)
        self.assertEqual(page.count('class="done-mark"'), 1)
        self.assertEqual(page.count('aria-current="page"'), 1)
        self.assertNotIn('rel="prev"', self.client.get('/chapters/1').text)
        self.assertNotIn('rel="next"', self.client.get('/chapters/3').text)


class DeleteTests(AppTestCase):
    def count(self, table):
        with app.app_context():
            return db().execute(f'SELECT COUNT(*) AS count FROM {table}').fetchone()['count']

    def fill(self):
        self.register()
        self.post('/stories', {'title':'Doomed','goal':'100','pen_name_id':'new','pen_name':'Zed'})
        for title in ['One', 'Two']:
            self.post('/stories/1/chapters', {'title':title})
        for title in ['Ines', 'Rowan']:
            self.post('/stories/1/notebook', {'kind':'character','title':title})
        self.post('/stories/1/notebook', {'kind':'idea','title':'Lamp','characters':['1']})
        self.post('/stories/1/notebook', {'kind':'task','title':'Draft','due':'2026-12-30'})
        for title, chapter in [('Loose', ''), ('A', '1'), ('B', '1')]:
            self.post('/stories/1/timeline', {'title':title,'chapter_id':chapter,'characters':['1','2'],'target_2':'1'})

    def test_milestone_urgency_and_time_left(self):
        self.register()
        self.setup_story()
        day = lambda n: (date.today() + timedelta(days=n)).isoformat()
        for number, title in [(1, 'Tomorrow'), (9, 'Nine days'), (40, 'Later')]:
            self.post('/stories/1/notebook', {'kind':'task','title':title,'due':day(number)})
        self.post('/calendar', {'story_id':'1','title':'Pressing','due':day(60),'urgency':'2'})
        page = self.client.get('/stories/1').text
        for text in ['Due tomorrow', '9 days left', 'is-urgent']:
            self.assertIn(text, page)
        home = self.client.get('/').text
        coming = home[home.index('writer-deadlines'):]
        self.assertLess(coming.index('Pressing'), coming.index('Tomorrow'))
        self.assertIn('Urgent', self.client.get('/stories/1/download').text)
        self.assertEqual(self.post('/stories/1/notebook', {'kind':'task','title':'Bad','urgency':'9'}).status_code, 400)
        self.post('/stories/1/notebook', {'kind':'task','entry_id':'4','title':'Pressing','due':day(60),'urgency':'0'})
        page = self.client.get('/stories/1').text
        self.assertNotIn('is-urgent', page)
        self.assertIn('class="urgency">No rush', page)

    def test_delete_each_item(self):
        self.fill()
        self.assertEqual(self.post('/chapters/1/delete', {}).status_code, 302)
        with app.app_context():
            self.assertEqual([row['title'] for row in db().execute('SELECT title FROM timeline WHERE chapter_id IS NULL ORDER BY position,id')], ['Loose','A','B'])
        self.assertEqual(self.client.get('/chapters/1').status_code, 404)
        self.assertEqual(self.post('/stories/1/notebook/1/delete', {}).status_code, 302)
        self.assertEqual((self.count('event_characters'), self.count('note_characters')), (3, 0))
        self.assertEqual(self.client.get('/stories/1').status_code, 200)
        self.post('/stories/1/timeline/1/delete', {})
        self.assertEqual(self.count('timeline'), 2)
        self.assertEqual(self.post('/stories/1/timeline/1/delete', {}).status_code, 404)
        self.post('/pen-names/1/delete', {})
        self.assertEqual((self.count('pen_names'), self.count('stories')), (0, 1))
        self.post('/stories/1/delete', {})
        self.assertEqual([self.count(table) for table in ['stories','chapters','timeline','notebook','event_characters']], [0] * 5)

    def test_delete_milestone_from_calendars(self):
        self.fill()
        for page in ['/calendar?month=2026-12', '/?calendar_month=2026-12', '/stories/1']:
            text = self.client.get(page).text
            self.assertIn('data-delete="/stories/1/notebook/4/delete"', text)
            self.assertNotIn('//delete', text)
        self.assertIn('/calendar?month=2026-12', self.post('/stories/1/notebook/4/delete', {'return_to':'calendar'}).location)
        self.post('/stories/1/notebook', {'kind':'task','title':'Again','due':'2026-12-30'})
        self.assertIn('/?calendar_month=2026-12', self.post('/stories/1/notebook/5/delete', {'return_to':'home'}).location)
        self.assertEqual(self.count('notebook'), 3)

    def test_deleted_old_scene_stays_deleted(self):
        self.setup_story()
        self.post('/stories/1/scenes', {'title':'Opening'})
        self.post('/stories/1/timeline/1/delete', {})
        init_db()
        self.assertEqual(self.count('timeline'), 0)

    def test_cannot_delete_for_others_or_without_token(self):
        self.fill()
        other = app.test_client()
        self.register('other@example.com', other)
        self.post('/stories', {'title':'Theirs','goal':'1'}, other)
        paths = ['/stories/1/delete', '/chapters/1/delete', '/stories/1/timeline/1/delete', '/stories/1/notebook/1/delete', '/stories/2/notebook/1/delete', '/stories/2/timeline/1/delete', '/pen-names/1/delete']
        for path in paths:
            self.assertEqual(self.post(path, {}, other).status_code, 404, path)
            self.assertEqual(self.client.get(path).status_code, 405, path)
            self.assertEqual(self.client.post(path).status_code, 400, path)
        self.assertEqual([self.count(table) for table in ['stories','chapters','timeline','notebook','pen_names']], [2, 2, 3, 4, 1])


class PictureTests(AppTestCase):
    def file(self, size=(2400, 1200), kind='PNG', mode='RGB'):
        upload = io.BytesIO()
        Image.new(mode, size).save(upload, format=kind)
        upload.seek(0)
        return upload, 'picture.' + kind.lower()

    def images(self):
        with app.app_context():
            return db().execute('SELECT id,note_id,event_id,chapter_id FROM images ORDER BY id').fetchall()

    def test_pictures_on_ideas_events_and_chapters(self):
        self.setup_story()
        self.assertEqual(self.post('/stories/1/notebook', {'kind':'idea','title':''}).status_code, 400)
        self.post('/stories/1/notebook', {'kind':'idea','title':'','pictures':[self.file(), self.file(kind='WEBP')]})
        self.post('/stories/1/timeline', {'title':'Storm','chapter_id':'1','pictures':[self.file(mode='RGBA')]})
        self.assertIn('/chapters/1', self.post('/chapters/1/images', {'pictures':[self.file(kind='JPEG')]}).location)
        self.assertEqual([(row['note_id'], row['event_id'], row['chapter_id']) for row in self.images()], [(1,None,None),(1,None,None),(None,1,None),(None,None,1)])
        page = self.client.get('/stories/1').text
        for number in (1, 2, 3):
            self.assertIn(f'/images/{number}/small', page)
        chapter = self.client.get('/chapters/1').text
        self.assertIn('/images/3/small', chapter)
        self.assertIn('/images/4/small', chapter)
        for path, side in [('/images/1', 1600), ('/images/1/small', 520)]:
            with Image.open(io.BytesIO(self.client.get(path).data)) as picture:
                self.assertEqual((picture.format, picture.width), ('JPEG', side))
        with Image.open(io.BytesIO(self.client.get('/images/3').data)) as picture:
            self.assertEqual(picture.getpixel((5, 5)), (255, 255, 255))
        # Saving again without new files keeps the pictures
        self.post('/stories/1/timeline', {'title':'Storm','beat_id':'1','chapter_id':'1'})
        self.assertEqual(len(self.images()), 4)
        self.assertIn('/chapters/1', self.post('/images/3/delete', {'return_to':'chapter'}).location)
        self.assertIn('/stories/1#idea', self.post('/images/2/delete', {}).location)
        self.post('/chapters/1/delete', {})
        self.post('/stories/1/notebook/1/delete', {})
        self.assertEqual(self.images(), [])

    def test_picture_limits_and_privacy(self):
        self.setup_story()
        self.assertEqual(self.post('/chapters/1/images', {'pictures':[(io.BytesIO(b'<svg></svg>'), 'x.png')]}).status_code, 400)
        self.assertEqual(self.post('/chapters/1/images', {'pictures':[self.file((9, 9), 'GIF')]}).status_code, 400)
        self.post('/chapters/1/images', {'pictures':[self.file((9, 9)) for _ in range(8)]})
        self.assertEqual(self.post('/chapters/1/images', {'pictures':[self.file((9, 9))]}).status_code, 400)
        self.assertEqual(len(self.images()), 8)
        first = self.client.get('/images/1')
        self.assertEqual(first.headers['Cache-Control'], 'private, no-cache')
        self.assertEqual(self.client.get('/images/1', headers={'If-None-Match': first.headers['ETag']}).status_code, 304)
        stranger = app.test_client()
        self.register('other@example.com', stranger)
        for path in ['/images/1', '/images/1/small']:
            self.assertEqual(stranger.get(path, headers={'If-None-Match': first.headers['ETag']}).status_code, 404)
        self.assertEqual(self.post('/images/1/delete', {}, stranger).status_code, 404)
        self.assertEqual(self.post('/chapters/1/images', {'pictures':[self.file((9, 9))]}, stranger).status_code, 404)
        self.assertEqual(len(self.images()), 8)


class QualityCheckTests(AppTestCase):
    """Problems found while checking the whole app by hand."""
    def test_chapter_left_open_for_a_day_still_saves(self):
        self.setup_story()
        token, now = self.token(), time.time
        with mock.patch('itsdangerous.timed.time.time', lambda: now() + 86400):
            result = self.client.post('/api/chapters/1', json={'title':'T','content':'Long evening','complete':False,'version':0}, headers={'X-CSRFToken':token})
        self.assertEqual(result.status_code, 200)

    def test_portraits_from_phones_and_with_transparency(self):
        self.setup_story()
        for number, (mode, color, kind) in enumerate([('RGBA', (0, 0, 0, 0), 'PNG'), ('RGB', 'white', 'MPO'), ('CMYK', (0, 0, 0, 0), 'JPEG')], 1):
            picture = io.BytesIO()
            Image.new(mode, (20, 20), color).save(picture, format=kind)
            picture.seek(0)
            self.assertEqual(self.post('/stories/1/notebook', {'kind':'character','title':kind,'image':(picture, 'a.jpg')}).status_code, 302, kind)
            saved = Image.open(io.BytesIO(self.client.get(f'/stories/1/characters/{number}/image').data))
            self.assertGreater(min(saved.getpixel((5, 5))), 240, kind)
        other = io.BytesIO()
        Image.new('RGB', (20, 20)).save(other, format='GIF')
        other.seek(0)
        self.assertEqual(self.post('/stories/1/notebook', {'kind':'character','title':'GIF','image':(other, 'a.png')}).status_code, 400)

    def test_continue_writing_shows_the_last_three_books_edited(self):
        self.register()
        for number, title in enumerate(['A', 'B', 'C', 'D'], 1):
            self.post('/stories', {'title':title,'goal':'100'})
            self.post(f'/stories/{number}/chapters', {'title':'One'})
        for title in ['Two', 'Three']:
            self.post('/stories/1/chapters', {'title':title})  # chapters 5 and 6
        resume = lambda: re.findall(r'href="/chapters/(\d+)"', re.search(r'<section class="resume".*?</section>', self.client.get('/').text, re.S).group())
        save = lambda chapter, version, complete=False: self.assertEqual(self.api(f'/api/chapters/{chapter}', {'title':'T','content':'words','complete':complete,'version':version}).status_code, 200)
        for chapter in [1, 2, 3, 4]:
            save(chapter, 0)
        self.assertEqual(resume(), ['4', '3', '2'])
        save(6, 0, True)  # the third chapter of the oldest book, even when ticked complete
        self.assertEqual(resume(), ['6', '4', '3'])
        self.post('/stories/1/finish', {'finished':'1'})
        self.assertEqual(resume(), ['4', '3', '2'])
        with app.app_context():
            db().execute("UPDATE chapters SET updated_at='2026-01-01'")  # edited before edits were recorded
            db().execute("UPDATE stories SET finished_on=''")
        self.assertEqual(resume(), ['4', '3', '2'])
        with app.app_context():
            db().execute('DELETE FROM stories WHERE id>1')
        self.assertEqual(resume(), ['6'])

    def test_language_choice_never_leaves_the_site(self):
        for address in ['/\t/example.com', '/\n/example.com', '//example.com', '/\\example.com', 'https://example.com']:
            self.assertEqual(self.post('/language', {'lang':'en','next':address}).location, '/')

    def test_every_error_has_a_page_with_a_way_back(self):
        result = self.client.get('/stories')
        self.assertEqual(result.status_code, 405)
        self.assertIn('Back to your bookshelf', result.text)
        with mock.patch.dict(app.config, TESTING=False, PROPAGATE_EXCEPTIONS=False), mock.patch('app.calendar_data', side_effect=RuntimeError('private detail')), self.assertLogs(app.logger, 'ERROR'):
            result = self.client.get('/calendar')
        self.assertEqual(result.status_code, 500)
        self.assertIn('Back to your bookshelf', result.text)
        self.assertNotIn('private detail', result.text)


class TrophyTests(AppTestCase):
    def keys(self, user=1):
        with app.app_context():
            return [row['key'] for row in db().execute('SELECT key FROM trophies WHERE user_id=%s ORDER BY key', (user,))]

    def test_complete_and_reopen_milestone(self):
        self.setup_story()
        self.post('/stories/1/notebook', {'kind':'task','title':'Outline','due':'2026-12-30'})
        self.post('/stories/1/notebook', {'kind':'idea','title':'Not a task'})
        for page in ['/stories/1', '/calendar?month=2026-12', '/?calendar_month=2026-12']:
            self.assertIn('/stories/1/notebook/1/done', self.client.get(page).text)
        self.assertIn('/calendar?month=2026-12', self.post('/stories/1/notebook/1/done?back=calendar', {'done':'1'}).location)
        page = self.client.get('/stories/1').text
        self.assertIn('"First milestone"', page)
        self.assertIn('"note": "Outline"', page)
        self.assertNotIn('"First milestone"', self.client.get('/stories/1').text)
        self.assertEqual(self.keys(), ['milestones-1'])
        self.assertIn('calendar_month=2026-12', self.post('/stories/1/notebook/1/done?back=home', {'done':'0'}).location)
        self.client.get('/stories/1')
        self.post('/stories/1/notebook/1/done', {'done':'1'})
        page = self.client.get('/stories/1').text
        self.assertIn('"heading": "Milestone complete"', page)
        self.assertIn('"small": true', page)
        self.assertEqual(self.post('/stories/1/notebook/2/done', {'done':'1'}).status_code, 404)
        stranger = app.test_client()
        self.register('other@example.com', stranger)
        self.assertEqual(self.post('/stories/1/notebook/1/done', {'done':'0'}, stranger).status_code, 404)
        self.assertEqual(self.post('/stories/1/finish', {'finished':'1'}, stranger).status_code, 404)

    def test_words_chapters_and_finished_book(self):
        self.register()
        self.post('/stories', {'title':'Tide </script><b>','goal':'100'})
        self.assertEqual(self.post('/stories/1/finish', {'finished':'1'}).status_code, 400)
        self.post('/stories/1/chapters', {'title':'One'})
        saved = self.api('/api/chapters/1', {'title':'One','content':'word ' * 1000,'complete':True,'version':0,'words':1000}).json
        self.assertEqual([trophy['name'] for trophy in saved['cheer']['trophies']], ['First thousand', 'First chapter'])
        self.assertIsNone(self.api('/api/chapters/1', {'title':'One','content':'word ' * 1000,'complete':True,'version':1,'words':1000}).json['cheer'])
        self.post('/stories/1/finish', {'finished':'1'})
        page = self.client.get('/stories/1').text
        self.assertIn('Finished on', page)
        self.assertIn('class="seal"', page)
        self.assertNotIn('</script><b>', page)
        self.post('/stories/1/finish', {'finished':'0'})
        self.assertNotIn('book-1', self.keys())
        self.post('/stories/1/finish', {'finished':'1'})
        self.post('/stories/1/delete', {})
        self.assertEqual(self.keys(), ['book-1', 'chapters-1', 'words-1000'])
        home = self.client.get('/').text
        self.assertIn('Book finished', home)
        self.assertIn('0 of 10,000', home)

    def test_trophy_page(self):
        guest = self.client.get('/trophies').text
        self.assertIn('Sign in to keep your trophies', guest)
        self.assertEqual(guest.count('trophy-art locked'), 10)
        home = self.client.get('/').text
        self.assertIn('Why sign in?', home)
        self.assertIn('href="/trophies"', home)
        self.assertIn('Why sign in?', self.client.get('/auth/login').text)
        self.setup_story()
        page = self.client.get('/trophies').text
        self.assertIn('Your first book', page)
        self.assertNotIn('Sign in to keep your trophies', page)
        self.assertNotIn('Why sign in?', self.client.get('/').text)
        self.assertEqual(page.count('trophy-art locked'), 10)
        self.api('/api/chapters/1', {'title':'One','content':'a','complete':True,'version':0,'words':1})
        self.post('/stories/1/finish', {'finished':'1'})
        page = self.client.get('/trophies').text
        self.assertEqual(page.count('trophy-art locked'), 8)
        self.assertIn('<strong>A story</strong>', page)
        self.assertIn('href="/trophies"', self.client.get('/').text)
        stranger = app.test_client()
        self.register('other@example.com', stranger)
        self.assertNotIn('A story', stranger.get('/trophies').text)

    def test_guest_trophies_follow_into_the_account(self):
        self.client.get('/')
        self.post('/stories', {'title':'Guest story','goal':'100'})
        self.post('/stories/1/chapters', {'title':'One'})
        self.api('/api/chapters/1', {'title':'One','content':'a','complete':True,'version':0,'words':1})
        self.assertEqual(self.keys(), ['chapters-1'])
        self.register()
        self.assertEqual(self.keys(2), ['chapters-1'])


class LanguageTests(AppTestCase):
    def thai(self, client=None):
        (client or self.client).set_cookie('lang', 'th')

    def test_every_text_has_a_thai_translation(self):
        used = set()
        for path in [*Path('templates').glob('*.html'), Path('app.py'), Path('clerk_auth.py'), Path('static/app.js'), Path('static/auth.js'), Path('static/account.js')]:
            if path.name == 'welcome.html':
                continue  # not used by any page
            source = path.read_text()
            used |= {double or single for double, single in re.findall(r"""\bt\((?:"([^"]+)"|'([^']+)')""", source)}
            used |= {text for text in re.findall(r"""(?:description=|SignInError\()'([^']+)'""", source)}
        used |= {text for _, text in CHARACTER_FIELDS} | set(CHARACTER_ROLES + GENRES + THEMES)
        self.assertGreater(len(used), 200)
        self.assertEqual(sorted(used - set(THAI)), [])
        for english, thai in THAI.items():
            self.assertEqual(set(re.findall(r'{\w+}', english)), set(re.findall(r'{\w+}', thai)), english)
        for path in [Path('static/app.js'), Path('static/auth.js'), Path('static/account.js')]:
            self.assertLessEqual(set(re.findall(r"\bt\('([^']+)'", path.read_text())), set(JS_TEXT))

    def test_switching_language(self):
        response = self.post('/language', {'lang':'th','next':'/calendar?month=2028-02'})
        self.assertEqual(response.location, '/calendar?month=2028-02')
        page = self.client.get('/calendar?month=2028-02').text
        self.assertIn('<html lang="th">', page)
        self.assertIn('กุมภาพันธ์ 2571', page)
        self.post('/language', {'lang':'en'})
        self.assertIn('February 2028', self.client.get('/calendar?month=2028-02').text)
        for bad in ['https://evil.example', '//evil.example', '/\\\\evil.example']:
            self.assertEqual(self.post('/language', {'lang':'th','next':bad}).location, '/')
        self.assertEqual(self.post('/language', {'lang':'xx'}).status_code, 400)

    def test_thai_pages_and_saved_values(self):
        self.register()
        self.thai()
        self.post('/stories', {'title':'เรื่องของปลา','goal':'5000','genre':'Romance','theme':'Love & connection'})
        self.post('/stories/1/notebook', {'kind':'character','title':'ปลา','role':'Main character'})
        self.post('/stories/1/notebook', {'kind':'task','title':'ร่างแรก','due':'2027-01-05'})
        self.post('/stories/1/chapters', {'title':'บทแรก'})
        page = self.client.get('/').text
        for text in ['โรแมนติก','ความรักและความผูกพัน','ยินดีต้อนรับกลับมา Writer','5 ม.ค. 2570']:
            self.assertIn(text, page)
        self.assertIn('ตัวเอก', self.client.get('/stories/1').text)
        self.assertIn('ไม่พบหน้าที่ต้องการ', self.client.get('/stories/99').text)
        for path in ['/stories/1','/chapters/1','/calendar','/stage-name','/stories/1/download']:
            self.assertEqual(self.client.get(path).status_code, 200)
        self.client.set_cookie('lang', 'en')
        self.assertIn('Main character', self.client.get('/stories/1').text)
        self.assertIn('5 Jan 2027', self.client.get('/').text)

    def test_avatar_initials(self):
        self.assertEqual([initial(name) for name in ['เนม','ปลา','ines','เ']], ['น','ป','I','เ'])

    def test_browser_word_count_is_used(self):
        self.setup_story()
        chapter = {'title':'บทแรก','content':'ฉันรักการเขียนนิยาย','complete':False}
        self.assertEqual(self.api('/api/chapters/1', {**chapter,'version':0}).status_code, 200)
        self.assertIn('>1 words', self.client.get('/stories/1').text)
        self.assertEqual(self.api('/api/chapters/1', {**chapter,'version':1,'words':5}).status_code, 200)
        self.assertIn('>5 words', self.client.get('/stories/1').text)
        self.assertIn('<span>5 words', self.client.get('/').text)
        for bad in [-1, 10**6, 'x', True]:
            self.assertEqual(self.api('/api/chapters/1', {**chapter,'version':2,'words':bad}).status_code, 400)


class SignInTests(AppTestCase):
    """Clerk verification, account matching and guest rows."""

    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.public = cls.key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()

    def clerk_token(self, key=None, **changes):
        now = int(time.time())
        claims = {'sub':'user_1','sid':'sess_1','azp':'http://localhost:5001','iat':now,'nbf':now-5,'exp':now+60,**changes}
        return jwt.encode({k:v for k,v in claims.items() if v is not None}, key or self.key, algorithm='RS256', headers={'kid':'test'})

    def exchange(self, token, verified='verified', client=None):
        client = client or self.client
        email = SimpleNamespace(id='email_1', email_address='Writer@Example.com', verification=SimpleNamespace(status=verified))
        user = SimpleNamespace(first_name='Mira', last_name=None, username=None, primary_email_address_id='email_1', email_addresses=[email])
        clerk = mock.MagicMock()
        clerk.__enter__.return_value.users.get.return_value = user
        headers = {'X-CSRFToken':self.token(client)}
        if token:
            headers['Authorization'] = 'Bearer '+token
        with mock.patch('clerk_backend_api.security.verifytoken._get_remote_jwt_key', return_value=self.public), mock.patch.object(clerk_auth, 'client', return_value=clerk):
            return client.post('/auth/clerk', headers=headers)

    def test_valid_token_signs_in(self):
        response = self.exchange(self.clerk_token())
        self.assertEqual(response.json, {'redirect':'/stage-name'})
        page = self.client.get('/').text
        self.assertIn('Welcome back, Mira.', page)
        self.assertIn('writer@example.com', self.client.get('/account').text)

    def test_bad_tokens_are_rejected(self):
        now = int(time.time())
        stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        tokens = {'missing':None, 'garbage':'abc', 'expired':self.clerk_token(iat=now-200,nbf=now-200,exp=now-100),
                  'other site':self.clerk_token(azp='https://evil.example'), 'no origin':self.clerk_token(azp=None),
                  'forged':self.clerk_token(key=stranger), 'pending':self.clerk_token(sts='pending'),
                  'unsigned':jwt.encode({'sub':'user_1','sid':'sess_1','azp':'http://localhost:5001','exp':now+60}, None, algorithm='none')}
        for name, token in tokens.items():
            with self.subTest(name):
                self.assertEqual(self.exchange(token).status_code, 401)
                self.assertNotIn('action="/logout"', self.client.get('/').text)
        self.assertEqual(self.exchange(self.clerk_token(), verified='unverified').status_code, 403)
        with app.app_context():
            self.assertEqual(db().execute('SELECT COUNT(*) AS count FROM users').fetchone()['count'], 0)

    def test_sign_in_needs_csrf_token(self):
        self.assertEqual(self.client.post('/auth/clerk', headers={'Authorization':'Bearer '+self.clerk_token()}).status_code, 400)

    def test_imported_account_is_claimed_once(self):
        with app.app_context():
            db().execute("INSERT INTO users(name,email) VALUES('Old name','writer@example.com')")
            db().execute("INSERT INTO stories(user_id,title) VALUES(1,'Imported story')")
        self.register()
        self.assertIn('Imported story', self.client.get('/').text)
        profile = {'clerk_id':'user_someone_else','session_id':'s','email':'writer@example.com','name':'Other'}
        other = app.test_client()
        with mock.patch.object(clerk_auth, 'verify', return_value=profile):
            self.api('/auth/clerk', {}, other)
        self.assertNotIn('Imported story', other.get('/').text)

    def test_ended_clerk_session_signs_out(self):
        self.setup_story()
        def expire():
            with self.client.session_transaction() as saved:
                saved['clerk_checked'] = 0
        expire()
        self.session_active.return_value = None
        self.assertEqual(self.client.get('/stories/1').status_code, 200)
        expire()
        self.session_active.return_value = False
        self.assertEqual(self.client.get('/stories/1').status_code, 302)

    def test_logout_ends_clerk_session(self):
        self.register()
        response = self.post('/logout', {})
        self.end_session.assert_called_once_with('sess_writer@example.com')
        self.assertIn('signed_out=1', response.location)

    def test_only_sign_in_pages_allow_clerk(self):
        page = self.client.get('/auth/login')
        self.assertIn('https://example.clerk.accounts.dev/npm/@clerk/clerk-js@6', page.text)
        self.assertIn('https://example.clerk.accounts.dev', page.headers['Content-Security-Policy'])
        self.assertNotIn('sk_test', page.text)
        self.assertNotIn('clerk', self.client.get('/').headers['Content-Security-Policy'])
        with mock.patch.dict(os.environ, {'CLERK_PUBLISHABLE_KEY':''}):
            self.assertIn('Sign-in has not been set up yet', self.client.get('/auth/login').text)

    def test_guest_rows_are_lazy_and_expire(self):
        def users():
            with app.app_context():
                return db().execute('SELECT COUNT(*) AS count FROM users').fetchone()['count']
        self.client.get('/')
        self.assertEqual(users(), 0)
        self.post('/stories', {'title':'Forgotten','goal':'100'})
        self.assertEqual(users(), 1)
        with app.app_context():
            db().execute("UPDATE users SET last_seen=now()-interval '8 days'")
        other = app.test_client()
        other.get('/')
        self.post('/stories', {'title':'Fresh','goal':'100'}, other)
        self.assertEqual(users(), 1)
        self.assertNotIn('Forgotten', self.client.get('/').text)
        self.assertIn('Fresh', other.get('/').text)

    def test_malformed_values_are_not_server_errors(self):
        self.setup_story()
        self.assertEqual(self.post('/stories/1/timeline', {'title':'Bad','chapter_id':'abc'}).status_code, 400)
        self.assertEqual(self.post('/stories/1/notebook', {'kind':'idea','title':'nul\x00'}).status_code, 400)
        self.assertIn(self.client.get('/stories/99999999999999999999999').status_code, (400, 404))
        self.assertEqual(self.client.get('/stories/1').status_code, 200)

    def test_sqlite_migration(self):
        old = sqlite3.connect(':memory:')
        old.executescript("""
            CREATE TABLE users(id INTEGER PRIMARY KEY,name,email,password);
            CREATE TABLE stories(id INTEGER PRIMARY KEY,user_id,title,description,goal,genre,theme);
            CREATE TABLE chapters(id INTEGER PRIMARY KEY,story_id,title,content,complete,version,position);
            CREATE TABLE scenes(id INTEGER PRIMARY KEY,story_id,chapter_id,title,notes,stage,position);
            CREATE TABLE notebook(id INTEGER PRIMARY KEY,story_id,kind,title,body,due,done,profile,image BLOB);
            CREATE TABLE timeline(id INTEGER PRIMARY KEY,story_id,title,body,position,chapter_id,legacy_scene_id);
            CREATE TABLE event_characters(object_id,character_id,action,target_id);
            CREATE TABLE note_characters(object_id,character_id);
            CREATE TABLE chapter_characters(object_id,character_id);
            INSERT INTO users VALUES(4,'Old','Writer@example.com','hash');
            INSERT INTO stories VALUES(9,4,'Moved story','',500,'Mystery','');
            INSERT INTO chapters VALUES(20,9,'Moved chapter','Some old words',0,3,0);
            INSERT INTO scenes VALUES(5,9,20,'Scene','Note','ideas',0);
            INSERT INTO notebook VALUES(30,9,'character','Mira','','',0,'{}',X'FFD8'),(31,9,'character','Rowan','','',0,'{}',NULL);
            INSERT INTO timeline VALUES(40,9,'Scene','Note',0,20,5);
            INSERT INTO event_characters VALUES(40,30,'Hides it',31);
            INSERT INTO chapter_characters VALUES(20,30);
        """)
        with app.app_context():
            result = migrate(old, db())
            self.assertEqual((result['users'],result['chapters'],result['notebook'],result['event_characters']), (1,1,2,1))
            with self.assertRaises(SystemExit):
                migrate(old, db())
            init_db()
            self.assertEqual(db().execute('SELECT COUNT(*) AS count FROM timeline').fetchone()['count'], 1)
        self.register()
        self.assertIn('Moved story', self.client.get('/').text)
        self.assertIn('Hides it → Rowan', self.client.get('/stories/1/download').text)
        self.assertEqual(self.client.get('/stories/1/characters/1/image').data, b'\xff\xd8')


if __name__ == '__main__':
    unittest.main()
