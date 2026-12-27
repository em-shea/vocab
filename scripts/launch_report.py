"""How the site is doing since launch: email clicks, practice, sign-ins, sign-ups.

Usage (on your laptop):
    AWS_PROFILE=em ~/Documents/github/vocab/.venv/bin/python scripts/launch_report.py
    ... launch_report.py --exclude you@example.com   # leave out your own account(s), comma-separated
    ... launch_report.py --who                       # also list who clicked (email addresses)
    ... launch_report.py --since 2026-12-13 --stage prod

READ-ONLY: only DynamoDB Query/Scan and SES GetSendStatistics. It writes nothing.
Without --who the output has no email addresses, so it is safe to paste elsewhere.
All days are UTC.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

import boto3
from boto3.dynamodb.conditions import Key

REGION = 'us-east-1'
BASELINE_DAYS = 14
SENTENCE_LOOKBACK = 60   # a sentence can be filed under an earlier word's date
KINDS = {'#QUIZ#': 'quiz', '#SENTENCE#': 'sentence', '#WRITING#': 'stroke order'}


def pages(call, **kwargs):
    while True:
        page = call(**kwargs)
        yield from page.get('Items', [])
        if 'LastEvaluatedKey' not in page:
            return
        kwargs['ExclusiveStartKey'] = page['LastEvaluatedKey']


def parse_time(text):
    return datetime.fromisoformat(text.split('#')[0].replace('Z', '+00:00'))


def scanner_messages(clicks):
    """Messages where 3+ different links were opened within 10 seconds: most
    likely a mail security scanner, not a person."""
    by_message = defaultdict(list)
    for c in clicks:
        by_message[(c['Email'], c['ClickedAt'].split('#')[-1])].append(c)
    found = set()
    for key, items in by_message.items():
        items.sort(key=lambda c: c['ClickedAt'])
        for i, first in enumerate(items):
            start = parse_time(first['ClickedAt'])
            near = {c.get('Link') or c.get('Url') for c in items[i:]
                    if parse_time(c['ClickedAt']) - start <= timedelta(seconds=10)}
            if len(near) >= 3:
                found.add(key)
                break
    return found


def activity(item):
    """(UTC day, kind) for a practice item, or None. Same rules as streak_service."""
    sk = item['SK']
    kind = next((k for marker, k in KINDS.items() if marker in sk), None)
    if not kind or (kind == 'sentence' and not str(item.get('Sentence', '')).strip()):
        return None
    written = str(item.get('Date written') or '')[:10]
    return (written if len(written) == 10 else sk.split('#')[1][:10]), kind


def heading(text):
    print(f'\n{text}\n' + '-' * len(text))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--stage', default='prod', choices=['prod', 'staging'])
    p.add_argument('--since', default='2026-12-13')
    p.add_argument('--exclude', default='')
    p.add_argument('--who', action='store_true')
    args = p.parse_args()
    launch = date.fromisoformat(args.since)
    today = datetime.now(timezone.utc).date()
    if launch > today:
        p.error('--since is in the future')
    skip = {e.strip().lower() for e in args.exclude.split(',') if e.strip()}
    since = launch.isoformat()
    baseline = launch - timedelta(days=BASELINE_DAYS)

    db = boto3.resource('dynamodb', region_name=REGION)
    table = db.Table(f'VocabAppTable-{args.stage}')

    print(f'Haohaotiantian {args.stage}, {since} to {today} UTC'
          f' (today is partial; excluded accounts: {len(skip)})')

    # Users and subscriptions
    users, subs = {}, defaultdict(list)
    for item in pages(table.query, IndexName='GSI1', KeyConditionExpression=Key('GSI1PK').eq('USER')):
        if item['SK'].startswith('USER#'):
            users[item['PK']] = item
        elif item['SK'].startswith('LIST#'):
            subs[item['PK']].append(item)
    email_of = {pk: str(u.get('Email address', '')).lower() for pk, u in users.items()}
    users = {pk: u for pk, u in users.items() if email_of[pk] not in skip}
    # Signed up but never signed in with the emailed code: mostly bots, and not sent
    # the daily email. Counted on their own line and left out of the rest.
    unconfirmed = {pk for pk, u in users.items() if u.get('Email confirmed', True) is False}
    unconfirmed_new = sum(1 for pk in unconfirmed if str(users[pk].get('Date created', ''))[:10] >= since)
    users = {pk: u for pk, u in users.items() if pk not in unconfirmed}
    subscribed = {pk for pk in users if any(s.get('Status') == 'subscribed' for s in subs[pk])}
    mailed = {pk for pk in subscribed if users[pk].get('Daily email', True) is not False}
    new = {pk for pk, u in users.items() if str(u.get('Date created', ''))[:10] >= since}
    left = {pk for pk in users if pk not in subscribed
            and any(str(s.get('Date unsubscribed', ''))[:10] >= since for s in subs[pk])}
    signed_in = {pk for pk, u in users.items() if str(u.get('Last login', ''))[:10] >= since}

    heading('People')
    print(f'Subscribed to at least one list now: {len(subscribed)} ({len(mailed)} by daily email)')
    print(f'New accounts since launch:           {len(new)} (and {unconfirmed_new} never confirmed, left out)')
    print(f'Unsubscribed from everything:        {len(left)}')
    print(f'Last login on or after launch day:   {len(signed_in)} ({len(signed_in - new)} existing accounts)')

    # Email sends and clicks
    heading('Daily email clicks')
    clicks = [c for c in pages(db.Table(f'VocabEmailClicks-{args.stage}').scan)
              if c['ClickedAt'][:10] >= since and c['Email'] not in skip]
    scanners = scanner_messages(clicks)
    real = [c for c in clicks if (c['Email'], c['ClickedAt'].split('#')[-1]) not in scanners]
    people = {c['Email'] for c in real}
    rate = f' ({len(people) / len(mailed):.1%} of current email subscribers)' if mailed else ''
    print(f'Clicks: {len(real)} from {len(people)} people{rate}')
    print(f'Left out as likely mail scanners: {len(clicks) - len(real)} clicks, {len(scanners)} emails')
    for title, field in (('link', 'Link'), ('campaign', 'Campaign')):
        print(f'\nBy {title}: clicks / people')
        count, who = Counter(), defaultdict(set)
        for c in real:
            name = c.get(field) or '(none)'
            count[name] += 1
            who[name].add(c['Email'])
        for name, n in count.most_common():
            print(f'  {name:<20}{n:>5} /{len(who[name]):>4}')
    by_day = defaultdict(list)
    for c in real:
        by_day[c['ClickedAt'][:10]].append(c['Email'])
    print('\nBy day clicked: clicks / people')
    for n in range((today - launch).days + 1):
        d = (launch + timedelta(days=n)).isoformat()
        print(f'  {d}{len(by_day[d]):>6} /{len(set(by_day[d])):>4}')

    try:
        points = boto3.client('ses', region_name=REGION).get_send_statistics()['SendDataPoints']
        # Each point is a 15-minute bucket labelled by its start time, and the bucket
        # boundaries shift with the minute you call (call at 20:42 and they start at
        # :12/:27/:42/:57). The 20:00 send therefore lands in a bucket starting anywhere
        # from 19:46 to 20:00, so count every bucket starting 19:45-20:59.
        sent, other = defaultdict(Counter), defaultdict(Counter)
        for pt in points:
            t = pt['Timestamp'].astimezone(timezone.utc)
            if t.date() < launch:
                continue
            minute = t.hour * 60 + t.minute
            bucket = sent if 19 * 60 + 45 <= minute < 21 * 60 else other
            for k in ('DeliveryAttempts', 'Bounces', 'Complaints', 'Rejects'):
                bucket[t.date().isoformat()][k] += pt[k]
        print('\nSES, whole AWS account (staging included): sent / bounced / complaints')
        print('  daily send = 19:45-21:00 UTC, other = rest of the day (sign-ups, tests, etc.)')
        print(f"  {'day':<12}{'daily send':>18}{'other':>20}")
        for d in sorted(set(sent) | set(other)):
            s, o = sent[d], other[d]
            print(f"  {d:<12}{s['DeliveryAttempts']:>6} /{s['Bounces']:>4} /{s['Complaints']:>3}"
                  f"      {o['DeliveryAttempts']:>6} /{o['Bounces']:>4} /{o['Complaints']:>3}")
    except Exception as e:
        print(f'\nSES send numbers unavailable: {type(e).__name__}')

    # Practice
    actions, active = Counter(), defaultdict(set)
    start = 'DATE#' + (baseline - timedelta(days=SENTENCE_LOOKBACK)).isoformat()
    for pk in users:
        for item in pages(table.query, KeyConditionExpression=Key('PK').eq(pk) & Key('SK').between(start, 'DATE#~')):
            found = activity(item)
            if found and baseline.isoformat() <= found[0] <= today.isoformat():
                actions[found] += 1
                active[found[0]].add(pk)

    heading(f'Practice saved, signed in only ({BASELINE_DAYS} days before launch for comparison)')
    print(f"{'day':<12}{'people':>7}" + ''.join(f'{k:>14}' for k in KINDS.values()))
    for n in range((today - baseline).days + 1):
        d = (baseline + timedelta(days=n)).isoformat()
        if d == since:
            print('-- launch --')
        print(f'{d:<12}{len(active[d]):>7}' + ''.join(f'{actions[(d, k)]:>14}' for k in KINDS.values()))
    after = set().union(*(active[d] for d in list(active) if d >= since))
    before = set().union(*(active[d] for d in list(active) if d < since))
    print(f'People who practiced: {len(before)} in the {BASELINE_DAYS} days before, '
          f'{len(after)} in the {(today - launch).days + 1} days since')

    heading('From email click to practice')
    clicked = {pk for pk in users if email_of[pk] in people}
    print(f'Clicked: {len(clicked)}   also logged in: {len(clicked & signed_in)}   also practiced: {len(clicked & after)}')
    print('(Same person did both since launch; it does not prove the click led to it.)')

    if args.who:
        heading('Who clicked')
        practiced = {email_of[pk] for pk in after}
        for email in sorted(people):
            links = Counter(c.get('Link') or '(none)' for c in real if c['Email'] == email)
            print(f"  {email}{'  [practiced]' if email in practiced else ''}: "
                  + ', '.join(f'{k} x{v}' for k, v in links.most_common()))


if __name__ == '__main__':
    main()
