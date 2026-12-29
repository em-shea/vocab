"""Opt-in public profiles, badges and the weekly leaderboard (Emily, 2026-11-25).

Everyone is public from sign-up (Emily, 2026-12-10; it was opt-in before):
set_subscriptions calls set_public(True), and scripts/make_everyone_public.py
switched on everyone who signed up earlier. There is no switch in the app.

Items written (new, nothing existing is replaced or deleted):
- On the user item (PK = SK = USER#<sub>): 'Public profile' (bool) and
  'Public handle' (random, set once and kept).
- A pointer item PK = SK = PUBLIC#<handle> with 'Cognito id' and 'Public profile',
  and GSI1PK = 'PUBLIC' so the leaderboard can list every public profile through
  the existing GSI1 index. Turning the profile off sets 'Public profile' false
  on both; the items stay.

What a public page shows: profile name (the chosen name, never the email), the
month they joined, streak, badges and this week's activity. Badges are worked
out on read from activity, so
there is nothing else to store. The one exception:
'Founding tester' on the user item, set only by scripts/grant_founding_tester.py.
"""
import json
import secrets
from datetime import datetime, timedelta, timezone

from boto3.dynamodb.conditions import Key

import dynamodb_service
import heroes_service
import practice_service
import progress_service
import streak_service

HANDLE_ALPHABET = 'abcdefghjkmnpqrstuvwxyz23456789'  # no 0/o, 1/l/i
HANDLE_LENGTH = 8
LEADERBOARD_SIZE = 50

# Order is the order shown on the page (Emily, 2026-11-25).
BADGES = [
    'founding_tester',
    'new_user',
    'first_quiz',
    'first_sentence',
    'first_stroke_order',
    'first_hero',  # Emily, 2026-12-27
]


def new_handle():
    return ''.join(secrets.choice(HANDLE_ALPHABET) for _ in range(HANDLE_LENGTH))


def _user_item(table, cognito_id):
    key = 'USER#' + cognito_id
    return table.get_item(Key={'PK': key, 'SK': key}).get('Item')


def _pointer_key(handle):
    return {'PK': 'PUBLIC#' + handle, 'SK': 'PUBLIC#' + handle}


def set_public(table, cognito_id, public):
    """Switch the user's public profile on or off. Returns {'public', 'handle'}."""
    user = _user_item(table, cognito_id)
    if not user:
        raise LookupError(cognito_id)

    handle = user.get('Public handle')
    for _ in range(5):
        candidate = handle or new_handle()
        try:
            # Claim (or update our own) pointer; never take over someone else's handle.
            table.update_item(
                Key=_pointer_key(candidate),
                UpdateExpression='SET #c = :c, #p = :p, GSI1PK = :g, GSI1SK = :gs',
                ConditionExpression='attribute_not_exists(PK) OR #c = :c',
                ExpressionAttributeNames={'#c': 'Cognito id', '#p': 'Public profile'},
                ExpressionAttributeValues={':c': cognito_id, ':p': bool(public),
                                           ':g': 'PUBLIC', ':gs': 'PUBLIC#' + candidate},
            )
            handle = candidate
            break
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            if handle:  # our stored handle belongs to someone else: should never happen
                raise
    else:
        raise RuntimeError('Could not find a free handle')

    table.update_item(
        Key={'PK': 'USER#' + cognito_id, 'SK': 'USER#' + cognito_id},
        UpdateExpression='SET #p = :p, #h = if_not_exists(#h, :h)',
        ConditionExpression='attribute_exists(PK)',
        ExpressionAttributeNames={'#p': 'Public profile', '#h': 'Public handle'},
        ExpressionAttributeValues={':p': bool(public), ':h': handle},
    )
    return {'public': bool(public), 'handle': handle}


def badges(user_item, items, best_streak, heroes=0):
    """The badges earned. `heroes` is how many heroes they have revealed."""
    kinds = set()
    for item in items:
        sk = item.get('SK', '')
        if '#QUIZ#' in sk:
            kinds.add('quiz')
        elif '#SENTENCE#' in sk and str(item.get('Sentence', '')).strip():
            kinds.add('sentence')
        elif '#WRITING#' in sk:
            kinds.add('writing')
    earned = {
        'founding_tester': bool(user_item.get('Founding tester')),
        # Automatic: everyone with an account has it.
        'new_user': True,
        'first_quiz': 'quiz' in kinds,
        'first_sentence': 'sentence' in kinds,
        'first_stroke_order': 'writing' in kinds,
        'first_hero': heroes > 0,
    }
    return [b for b in BADGES if earned[b]]


def week_start(today):
    """Monday of today's week (UTC)."""
    return today - timedelta(days=today.weekday())


def week_activity(items, today, start=None):
    """Active days and activities from start (default: this Monday) to today."""
    start = (start or week_start(today)).isoformat()
    end = today.isoformat()
    counts = streak_service.actions_per_day(items)
    days = {d: n for d, n in counts.items() if start <= d <= end}
    return {'active_days': len(days), 'actions': sum(days.values())}


def _name(user_item):
    alias = user_item.get('User alias', 'Not set')
    pinyin = user_item.get('User alias pinyin', 'Not set')
    return (None if alias in ('', 'Not set') else alias,
            None if pinyin in ('', 'Not set') else pinyin)


def summary(table, handle, cognito_id, today):
    user = _user_item(table, cognito_id)
    if not user or not user.get('Public profile'):
        return None
    items = progress_service.activity_items(table, cognito_id)
    # The streak goes by their own today; the week by the learners' own days, as
    # they were saved, against one shared Monday to Sunday.
    zone = practice_service.pick_zone(user.get('Time zone'))
    streak = streak_service.get_streak(items, practice_service.local_day(zone), zone)
    name, pinyin = _name(user)
    # Left out until heroes launch for everyone, so the site shows no column.
    heroes = ({'heroes': heroes_service.count_opened(table, cognito_id)}
              if heroes_service.on_for_everyone(today) else {})
    return {
        **heroes,
        'handle': handle,
        'name': name,
        'name_pinyin': pinyin,
        'joined': str(user.get('Date created') or '')[:7] or None,
        'streak': {'current': streak['current'], 'best': streak['best']},
        'badges': badges(user, items, streak['best'], heroes.get('heroes', 0)),
        'week': week_activity(items, today),
        # Monday to Sunday before this week; used for last week's top 3.
        '_last_week': week_activity(items, week_start(today) - timedelta(days=1),
                                    week_start(today) - timedelta(days=7)),
    }


def get_public_profile(table, handle, today=None):
    """The public view of one profile, or None if it doesn't exist or isn't public."""
    today = today or datetime.now(timezone.utc).date()
    if not handle or len(handle) > 32:
        return None
    pointer = table.get_item(Key=_pointer_key(handle)).get('Item')
    if not pointer or not pointer.get('Public profile'):
        return None
    profile = summary(table, handle, pointer['Cognito id'], today)
    if profile:
        profile.pop('_last_week', None)
    return profile


def _rank(rows, week_key):
    rows = [r for r in rows if r[week_key]['active_days'] > 0] if week_key == '_last_week' else list(rows)
    rows.sort(key=lambda r: (-r[week_key]['active_days'], -r[week_key]['actions'],
                             -r['streak']['current'], r['handle']))
    return rows


def _rows(table, today):
    pointers = dynamodb_service.query_all_pages(
        table, IndexName='GSI1', KeyConditionExpression=Key('GSI1PK').eq('PUBLIC'),
    )
    rows = []
    for p in pointers:
        if not p.get('Public profile'):
            continue
        handle = p.get('GSI1SK', '')[len('PUBLIC#'):]
        row = summary(table, handle, p['Cognito id'], today)
        if row:
            rows.append(row)
    return rows


def email_ranks(table, today=None):
    """handle -> rank for the daily email, with no size cap. On Mondays it is
    last week's final rank, since this week has barely started; other days,
    this week so far. Only people who practised that week get a rank
    (Emily, 2026-11-29). Returns {'week': 'this' | 'last', 'ranks': {...}}.
    Read-only."""
    today = today or datetime.now(timezone.utc).date()
    key = '_last_week' if today.weekday() == 0 else 'week'
    rows = [r for r in _rows(table, today) if r[key]['active_days'] > 0]
    ranked = _rank(rows, key)
    return {'week': 'last' if key == '_last_week' else 'this',
            'ranks': {r['handle']: i for i, r in enumerate(ranked, 1)}}


# The leaderboard is built from every public user's activity (everyone since
# 2026-12-10), so its rows are cached in one item instead of being rebuilt per
# visit. GetLeaderboard rebuilds the item on a schedule (every 15 minutes); a
# visit rebuilds only if it is missing, from another UTC day (a new day can
# start a new week) or older than CACHE_MAX_AGE. Saving practice or a new
# profile name updates that person's own row at once (update_my_row), so you
# see your new ranking straight away (Emily, 2026-12-10).
CACHE_KEY = {'PK': 'CACHE#LEADERBOARD', 'SK': 'CACHE#LEADERBOARD'}
CACHE_MAX_AGE = timedelta(hours=1)
CACHE_MAX_BYTES = 350_000  # DynamoDB items stop at 400 KB


def _counts(row):
    """Rows with no activity this week or last and no current streak can't
    place above anyone, so the cache leaves them out to stay small."""
    return row['week']['active_days'] or row['_last_week']['active_days'] or row['streak']['current']


def _write_cache(table, rows, today, now, version, expect=None):
    """Store the rows as version `version`; with `expect`, only if the item is
    still at that version (so two row updates never overwrite each other)."""
    body = json.dumps([r for r in rows if _counts(r)], ensure_ascii=False)
    if len(body.encode('utf-8')) > CACHE_MAX_BYTES:
        raise ValueError('leaderboard cache too large')
    item = {**CACHE_KEY, 'Day': today.isoformat(), 'Built at': now.isoformat(), 'Rows': body, 'Version': version}
    if expect is None:
        table.put_item(Item=item)
    else:
        table.put_item(Item=item, ConditionExpression='#v = :v',
                       ExpressionAttributeNames={'#v': 'Version'}, ExpressionAttributeValues={':v': expect})


def refresh_leaderboard(table, today=None, now=None):
    """Rebuild every row and store them as the cache item. Writes only that item."""
    now = now or datetime.now(timezone.utc)
    today = today or now.date()
    old = table.get_item(Key=CACHE_KEY).get('Item') or {}
    rows = _rows(table, today)
    # Counting up makes a row update that read the old version fail and retry.
    _write_cache(table, rows, today, now, int(old.get('Version', 0)) + 1)
    return _board(rows, today)


def get_leaderboard(table, today=None, now=None):
    """This week's leaderboard, from the cached rows when they are fresh enough."""
    now = now or datetime.now(timezone.utc)
    today = today or now.date()
    cached = table.get_item(Key=CACHE_KEY).get('Item')
    if cached and cached.get('Day') == today.isoformat():
        try:
            if now - datetime.fromisoformat(cached['Built at']) <= CACHE_MAX_AGE:
                return _board(json.loads(cached['Rows']), today)
        except (KeyError, ValueError):
            pass
    try:
        return refresh_leaderboard(table, today, now)
    except (table.meta.client.exceptions.ClientError, ValueError):
        # No write access, a throttle or too big: still answer, just uncached.
        return build_leaderboard(table, today)


def update_my_row(table, cognito_id, today=None):
    """Recompute one person's row in the cached leaderboard. Called after they
    save practice, change their name or reveal a hero. No cache for today means nothing to
    update: the next visit rebuilds it with this person included. Writes only
    the cache item."""
    today = today or datetime.now(timezone.utc).date()
    user = _user_item(table, cognito_id)
    handle = (user or {}).get('Public handle')
    if not handle or not user.get('Public profile'):
        return False
    for _ in range(3):
        cached = table.get_item(Key=CACHE_KEY).get('Item')
        if not cached or cached.get('Day') != today.isoformat():
            return False
        rows = [r for r in json.loads(cached['Rows']) if r['handle'] != handle]
        mine = summary(table, handle, cognito_id, today)
        if mine:
            rows.append(mine)
        try:
            version = int(cached['Version'])
            _write_cache(table, rows, today, datetime.fromisoformat(cached['Built at']), version + 1, expect=version)
            return True
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            continue  # someone else updated it first; read again
    return False


def build_leaderboard(table, today=None):
    """The leaderboard straight from the table, with no cache."""
    today = today or datetime.now(timezone.utc).date()
    return _board(_rows(table, today), today)


def _board(rows, today):
    """Every public profile ranked for this week (Monday to today, UTC): active
    days, then activities, then current streak. Also last week's top 3
    (Monday to Sunday before), for showing on Mondays. Read-only."""
    # Only people who practiced this week or last, or have a streak going:
    # with everyone public, the rest would be a long tail of zeros (2026-12-10).
    rows = [r for r in rows if _counts(r)]
    last_week = []
    for i, row in enumerate(_rank(rows, '_last_week')[:3], 1):
        entry = {k: v for k, v in row.items() if k not in ('week', '_last_week')}
        last_week.append({**entry, 'week': row['_last_week'], 'rank': i})

    ranked = _rank(rows, 'week')[:LEADERBOARD_SIZE]
    entries = []
    for i, row in enumerate(ranked, 1):
        row = {k: v for k, v in row.items() if k != '_last_week'}
        row['rank'] = i
        entries.append(row)
    start = week_start(today)
    return {'week_start': start.isoformat(), 'today': today.isoformat(),
            'last_week_start': (start - timedelta(days=7)).isoformat(),
            'entries': entries, 'last_week': last_week}
