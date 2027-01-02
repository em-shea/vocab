"""Earning heroes (Emily, 2026-12-26).

- A hero arrives every DAYS_PER_HERO practice days. A practice day is the learner's own day
  with at least one quiz, sentence or stroke order practice, like the streak.
  Missed days change nothing.
- The first hero comes from finishing Getting started (one quiz, one sentence
  and one stroke order practice), or after DAYS_PER_HERO practice days,
  whichever is first. Counting toward the next one starts on the next day.
- Everyone starts with no heroes (Emily, 2027-01-01): practice from before heroes
  launched earns none. Someone who had already finished Getting started gets
  their first at their first practice after launch.
- Everyone gets the heroes in ORDER. When someone has them all, their practice
  days keep counting toward heroes added later.

Heroes are on for a user from the 'Heroes from' date on their user item
(scripts/turn_on_heroes.py), otherwise from HEROES_FROM (template.yaml) for
everyone. With neither, nothing here reads further or writes anything.

Items written, all under the user's PK, only ever added to:
- SK HERO#<hero>: 'Earned on', and 'Opened at' once revealed. Written once, so a
  later change to the rules or the order can't take a hero away.
- SK HERO#PROGRESS: 'Practice days' (a set), 'Started on', 'First hero on' and
  'Past credit' (heroes given without practice: 0 for everyone now, more on
  staging accounts from before 2027-01-01 or moved along by staging_heroes.py).
  The days are kept here because practicing the same word again replaces its
  earlier activity item, which would make a past practice day disappear.
"""
import os
from datetime import date, datetime, timezone

from boto3.dynamodb.conditions import Key

import dynamodb_service
import practice_service
import progress_service
import streak_service

DAYS_PER_HERO = 3  # Emily, 2026-12-27; was 4

# The order heroes arrive in (Emily, 2026-12-27): well-known, varied stories first,
# not the novel's joining order. Similar stories are kept apart: the treasure
# robbery (Wu Yong, Gongsun Sheng, Liu Tang, the three Ruans) and the first
# chiefs (Du Qian, Song Wan). Each learner's next hero is the first one here they
# don't have yet, so a change here never takes a hero away.
ORDER = [
    'lin-chong', 'lu-zhishen', 'hu-sanniang', 'wu-yong', 'wu-song', 'song-jiang',
    'yan-qing', 'li-kui', 'zhu-gui', 'ruan-xiaoqi', 'hua-rong', 'du-qian',
    'gongsun-sheng', 'ruan-xiaowu', 'qin-ming', 'liu-tang', 'song-wan', 'ruan-xiaoer',
]

STEP_MARKERS = ('#QUIZ#', '#SENTENCE#', '#WRITING#')
PREFIX = 'HERO#'
PROGRESS_SK = PREFIX + 'PROGRESS'


def start_day(user_item, today):
    """The day heroes began for this user, or None if they are not on."""
    value = str((user_item or {}).get('Heroes from') or os.environ.get('HEROES_FROM') or '')
    try:
        start = date.fromisoformat(value)
    except ValueError:
        return None
    return start.isoformat() if start <= today else None


def steps_done_on(items, today):
    """The day the last Getting started step was first done, or None."""
    first = {}
    for item in items:
        kind = next((m for m in STEP_MARKERS if m in item.get('SK', '')), None)
        if not kind or not streak_service.actions_per_day([item]):
            continue
        day = streak_service.practice_day(item)
        if day <= today:
            first[kind] = min(day, first.get(kind, day))
    return max(first.values()) if len(first) == len(STEP_MARKERS) else None


def work_out(days, start, steps_on, credit=0, first_on=None):
    """Which days earned a hero, and how far along the next one is. `credit` and
    `first_on` are the stored values; a stored `first_on` wins over working it
    out again."""
    new = sorted(d for d in days if d >= start)
    earned = [start] * credit
    if not credit:
        if not first_on:
            # Getting started finished before launch counts from the first practice since.
            candidates = [steps_on] if steps_on and steps_on >= start else new[:1] if steps_on else []
            candidates += new[DAYS_PER_HERO - 1:DAYS_PER_HERO]
            first_on = min(candidates) if candidates else None
        if first_on:
            earned = [first_on]
            new = [d for d in new if d > first_on]
    if earned:
        earned += new[DAYS_PER_HERO - 1::DAYS_PER_HERO]
    return {'first_on': first_on, 'earned': earned,
            'days': len(new) % DAYS_PER_HERO}


def on_for_everyone(today):
    """Whether heroes have launched (HEROES_FROM), not just for chosen people."""
    return start_day(None, today) is not None


def count_opened(table, cognito_id):
    """How many heroes someone has revealed: the number their gallery shows.
    Read-only."""
    items = dynamodb_service.query_all_pages(
        table, KeyConditionExpression=Key('PK').eq('USER#' + cognito_id) & Key('SK').begins_with(PREFIX))
    return sum(1 for i in items if i['SK'] != PROGRESS_SK and i.get('Opened at'))


def opened_or_zero(table, cognito_id):
    """count_opened for screens and emails that heroes must never break: 0 if
    it can't be read."""
    try:
        return count_opened(table, cognito_id)
    except Exception as e:
        print(f"Warning: heroes not counted - {cognito_id}.")
        print(e)
        return 0


def _put_new(table, item):
    try:
        table.put_item(Item=item, ConditionExpression='attribute_not_exists(PK)')
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        pass  # another request granted it first


def sync(table, cognito_id, today=None, zone=None):
    """Record today's progress, grant any hero that is due and return where the
    user stands. Safe to repeat: the same day or hero is never counted twice.
    Days are the learner's own; `zone` is where they are now, if the app said."""
    pk = 'USER#' + cognito_id
    user = table.get_item(Key={'PK': pk, 'SK': pk}).get('Item')
    today = today or practice_service.local_day(practice_service.pick_zone(zone, (user or {}).get('Time zone')))
    start = start_day(user, today)
    if not user or not start:
        return {'enabled': False}

    items = progress_service.activity_items(table, cognito_id)
    counts = streak_service.actions_per_day(items)
    today = streak_service.current_day(counts, today).isoformat()
    saved = {i['SK']: i for i in dynamodb_service.query_all_pages(
        table, ConsistentRead=True,
        KeyConditionExpression=Key('PK').eq(pk) & Key('SK').begins_with(PREFIX))}
    progress = saved.pop(PROGRESS_SK, {})
    # The first start day is kept, so turning heroes off and on again (or a
    # different launch day) doesn't change what has already been counted.
    start = progress.get('Started on') or start
    saved_days = set(progress.get('Practice days') or ())
    days = saved_days | {d for d in counts if d <= today}

    credit = progress.get('Past credit')
    steps_on = steps_done_on(items, today)
    result = work_out(days, start, steps_on, int(credit or 0), progress.get('First hero on'))

    sets, values = [], {}
    if credit is None:
        sets += ['#c = if_not_exists(#c, :c)', '#s = if_not_exists(#s, :s)']
        values.update({':c': 0, ':s': start})
    if result['first_on'] and not progress.get('First hero on'):
        sets.append('#f = if_not_exists(#f, :f)')
        values[':f'] = result['first_on']
    expression = 'SET ' + ', '.join(sets) if sets else ''
    if days - saved_days:
        expression += ' ADD #d :d'
        values[':d'] = days - saved_days
    if expression:
        names = {'#c': 'Past credit', '#s': 'Started on', '#f': 'First hero on', '#d': 'Practice days'}
        table.update_item(
            Key={'PK': pk, 'SK': PROGRESS_SK}, UpdateExpression=expression.strip(),
            ExpressionAttributeNames={k: v for k, v in names.items() if k in expression},
            ExpressionAttributeValues=values)

    owned = {sk[len(PREFIX):]: item for sk, item in saved.items()}
    waiting = [h for h in ORDER if h not in owned]
    for earned_on in result['earned'][len(owned):]:
        if not waiting:
            break
        hero = waiting.pop(0)
        owned[hero] = {'PK': pk, 'SK': PREFIX + hero, 'Earned on': earned_on,
                       'Granted at': datetime.now(timezone.utc).isoformat()}
        _put_new(table, owned[hero])

    rank = {h: i for i, h in enumerate(ORDER)}
    heroes = sorted(({'hero': h, 'earned_on': i['Earned on'], 'opened': bool(i.get('Opened at'))}
                     for h, i in owned.items()),
                    key=lambda h: (h['earned_on'], rank.get(h['hero'], len(ORDER))))
    # Getting started already done and no hero yet: the next practice brings one.
    needed = 1 if steps_on and not heroes else DAYS_PER_HERO
    done = result['days'] if needed == DAYS_PER_HERO else 0
    return {
        'enabled': True,
        # When heroes started for this person. The app tells only people who joined
        # before then that heroes are new.
        'started_on': start,
        'heroes': heroes,
        'unopened': sum(not h['opened'] for h in heroes),
        'total': len(ORDER),
        'all_joined': not waiting,
        'next': {
            'days': done,
            'days_needed': needed,
            'days_left': needed - done,
            # Until the first hero, finishing Getting started brings one sooner.
            'first': not heroes,
        },
        'earned_today': any(h['earned_on'] == today for h in heroes),
        'practiced_today': today in days,
    }


def sync_after_practice(table, cognito_id, zone=None):
    """Count the practice just saved. Never fails the save."""
    try:
        sync(table, cognito_id, zone=zone)
    except Exception as e:
        print(f"Warning: heroes not updated - {cognito_id}.")
        print(e)


def open_hero(table, cognito_id, hero):
    """Mark a hero as revealed. False if the user hasn't earned that hero."""
    if hero not in ORDER:
        return False
    try:
        table.update_item(
            Key={'PK': 'USER#' + cognito_id, 'SK': PREFIX + hero},
            UpdateExpression='SET #o = if_not_exists(#o, :now)',
            ConditionExpression='attribute_exists(PK)',
            ExpressionAttributeNames={'#o': 'Opened at'},
            ExpressionAttributeValues={':now': datetime.now(timezone.utc).isoformat()})
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        return False
    return True
