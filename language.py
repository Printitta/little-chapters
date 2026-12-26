"""English and Thai text, dates and month names. English is written in the code; Thai is in translations/th.json."""
import json
from datetime import date
from pathlib import Path

from flask import has_request_context, request

LANGUAGES = {'en': 'EN', 'th': 'ไทย'}
_files = json.loads((Path(__file__).parent / 'translations' / 'th.json').read_text(encoding='utf-8'))
JS_TEXT = _files['scripts']
THAI = {**_files['pages'], **JS_TEXT}
MONTHS = {
    'en': ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'],
    'th': ['มกราคม', 'กุมภาพันธ์', 'มีนาคม', 'เมษายน', 'พฤษภาคม', 'มิถุนายน', 'กรกฎาคม', 'สิงหาคม', 'กันยายน', 'ตุลาคม', 'พฤศจิกายน', 'ธันวาคม'],
}
SHORT_MONTHS = {
    'en': [name[:3] for name in MONTHS['en']],
    'th': ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.'],
}


def current_language():
    chosen = request.cookies.get('lang') if has_request_context() else None
    return chosen if chosen in LANGUAGES else 'en'


def t(text, **values):
    if current_language() == 'th':
        text = THAI.get(text, text)
    return text.format(**values) if values else text


def initial(name):
    """First letter for an avatar. Thai vowels written before a consonant do not stand alone."""
    return (name.lstrip('เแโใไ') or name)[:1].upper()


def show_year(year):
    # Thai calendars use the Buddhist era, 543 years ahead.
    return str(int(year) + 543) if current_language() == 'th' else str(year)


def month_title(year, month):
    return f'{MONTHS[current_language()][month - 1]} {show_year(year)}'


def date_leaf(value):
    """Month and day for the tear-off calendar page beside a milestone."""
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return None
    return SHORT_MONTHS[current_language()][day.month - 1], day.day


def time_left(value):
    """How close a deadline is, in words, and the style that goes with it."""
    try:
        days = (date.fromisoformat(value) - date.today()).days
    except ValueError:
        return '', ''
    if days < 0:
        return t('Overdue'), 'overdue'
    if days < 2:
        return t('Due tomorrow') if days else t('Due today'), 'soon'
    if days <= 14:
        return t('{n} days left', n=days), 'soon' if days <= 3 else ''
    return t('Due'), ''


def show_date(value):
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return value
    return f'{day.day} {SHORT_MONTHS[current_language()][day.month - 1]} {show_year(day.year)}'
