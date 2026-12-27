"""Publishes yesterday's user numbers as CloudWatch metrics for the dashboard.

Runs once a day just after midnight UTC and writes one log line in CloudWatch
embedded metric format (EMF); CloudWatch turns it into metrics in the
Haohaotiantian namespace, one per name below, with a Stage dimension. Nothing
else is written. The numbers use the same rules as scripts/launch_report.py.

Metrics are timestamped at 23:59:59 UTC of the day they describe, so a 1-day
period on the dashboard puts each value on the right day. Not earlier in the day:
CloudWatch can take up to 48 hours to return data points stamped more than 24
hours before they were sent, and noon of yesterday is already 12 hours past that
line by the 00:30 run.

Totals (as of the run):  ConfirmedSubscribers, ConfirmedEmailSubscribers
For the day before:      ConfirmedSignUps, UnconfirmedSignUps, Unsubscribed,
                         PeopleSignedIn, PeoplePracticed, QuizzesSaved,
                         SentencesSaved, StrokeOrderSaved, EmailClicks, PeopleClicked

Someone who signed up but never signed in with the emailed code ('Email confirmed'
false; mostly bots) is counted only in UnconfirmedSignUps. Until 2026-12-27 the
metrics Subscribers, EmailSubscribers, NewAccounts and SignedIn included them; the
new names keep those numbers off the same lines.
"""
import json
import os
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone

import boto3
from boto3.dynamodb.conditions import Attr, Key

from streak_service import MARKERS, action_day

NAMESPACE = 'Haohaotiantian'
KINDS = {'#QUIZ#': 'QuizzesSaved', '#SENTENCE#': 'SentencesSaved', '#WRITING#': 'StrokeOrderSaved'}
# A sentence can be filed under an earlier word's date, so look back this far.
SENTENCE_LOOKBACK_DAYS = 60

dynamodb = boto3.resource('dynamodb', region_name=os.environ['AWS_REGION'])
table = dynamodb.Table(os.environ['TABLE_NAME'])
clicks_table = dynamodb.Table(os.environ['CLICKS_TABLE'])


def pages(call, **kwargs):
    while True:
        page = call(**kwargs)
        yield from page.get('Items', [])
        if 'LastEvaluatedKey' not in page:
            return
        kwargs['ExclusiveStartKey'] = page['LastEvaluatedKey']


def lambda_handler(event, context):
    today = datetime.now(timezone.utc).date()
    day = (today - timedelta(days=1)).isoformat()
    values = user_metrics(day)
    values.update(click_metrics(day))
    print(json.dumps(emf(values, day)))
    return values


def user_metrics(day):
    users, subs = {}, defaultdict(list)
    for item in pages(table.query, IndexName='GSI1', KeyConditionExpression=Key('GSI1PK').eq('USER')):
        if item['SK'].startswith('USER#'):
            users[item['PK']] = item
        elif item['SK'].startswith('LIST#'):
            subs[item['PK']].append(item)

    # As send_daily_email: only an explicit False is unconfirmed.
    confirmed = {pk for pk, u in users.items() if u.get('Email confirmed', True) is not False}
    created = {pk for pk, u in users.items() if str(u.get('Date created', ''))[:10] == day}
    subscribed = {pk for pk in confirmed if any(s.get('Status') == 'subscribed' for s in subs[pk])}
    values = {
        'ConfirmedSubscribers': len(subscribed),
        'ConfirmedEmailSubscribers': sum(1 for pk in subscribed if users[pk].get('Daily email', True) is not False),
        'ConfirmedSignUps': len(created & confirmed),
        'UnconfirmedSignUps': len(created - confirmed),
        'Unsubscribed': sum(1 for pk in confirmed
                            if any(str(s.get('Date unsubscribed', ''))[:10] == day for s in subs[pk])),
        # Signing up sets 'Last login' too, so unconfirmed accounts are left out.
        'PeopleSignedIn': sum(1 for pk in confirmed if str(users[pk].get('Last login', ''))[:10] == day),
        'PeoplePracticed': 0,
        **{name: 0 for name in KINDS.values()},
    }

    start = 'DATE#' + (datetime.fromisoformat(day).date() - timedelta(days=SENTENCE_LOOKBACK_DAYS)).isoformat()
    for pk in users:
        practiced = False
        for item in pages(table.query, KeyConditionExpression=Key('PK').eq(pk) & Key('SK').between(start, 'DATE#~')):
            kind = practice_kind(item)
            if kind and action_day(item) == day:
                values[kind] += 1
                practiced = True
        values['PeoplePracticed'] += practiced
    return values


def practice_kind(item):
    """The metric a practice item counts toward, or None. Same rules as streak_service."""
    sk = item.get('SK', '')
    if not any(m in sk for m in MARKERS):
        return None
    if '#SENTENCE#' in sk and not str(item.get('Sentence', '')).strip():
        return None
    return next(name for marker, name in KINDS.items() if marker in sk)


def click_metrics(day):
    clicks = list(pages(clicks_table.scan, FilterExpression=Attr('ClickedAt').begins_with(day)))
    scanners = scanner_messages(clicks)
    real = [c for c in clicks if message_of(c) not in scanners]
    return {'EmailClicks': len(real), 'PeopleClicked': len({c['Email'] for c in real})}


def message_of(click):
    return click['Email'], click['ClickedAt'].split('#')[-1]


def parse_time(text):
    return datetime.fromisoformat(text.split('#')[0].replace('Z', '+00:00'))


def scanner_messages(clicks):
    """Messages where 3+ different links were opened within 10 seconds: most
    likely a mail security scanner, not a person."""
    by_message = defaultdict(list)
    for c in clicks:
        by_message[message_of(c)].append(c)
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


def emf(values, day):
    end_of_day = datetime.combine(datetime.fromisoformat(day).date(), time(23, 59, 59), tzinfo=timezone.utc)
    return {
        '_aws': {
            'Timestamp': int(end_of_day.timestamp() * 1000),
            'CloudWatchMetrics': [{
                'Namespace': NAMESPACE,
                'Dimensions': [['Stage']],
                'Metrics': [{'Name': name, 'Unit': 'Count'} for name in values],
            }],
        },
        'Stage': os.environ['STAGE'],
        'Day': day,
        **values,
    }
