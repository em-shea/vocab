import json
import os
from datetime import datetime, timedelta, timezone
from unittest import mock

import boto3
import pytest

os.environ.setdefault('CLICKS_TABLE', 'VocabEmailClicks-test')

TODAY = datetime.now(timezone.utc).date()
DAY = (TODAY - timedelta(days=1)).isoformat()
BEFORE = (TODAY - timedelta(days=5)).isoformat()


@pytest.fixture
def clicks_table(aws):
    boto3.client('dynamodb', region_name='us-east-1').create_table(
        TableName=os.environ['CLICKS_TABLE'],
        AttributeDefinitions=[{'AttributeName': 'Email', 'AttributeType': 'S'},
                              {'AttributeName': 'ClickedAt', 'AttributeType': 'S'}],
        KeySchema=[{'AttributeName': 'Email', 'KeyType': 'HASH'},
                   {'AttributeName': 'ClickedAt', 'KeyType': 'RANGE'}],
        BillingMode='PAY_PER_REQUEST',
    )
    return boto3.resource('dynamodb', region_name='us-east-1').Table(os.environ['CLICKS_TABLE'])


def user(table, uid, email, created, last_login=None, daily_email=True, confirmed=None):
    extra = {} if confirmed is None else {'Email confirmed': confirmed}
    table.put_item(Item={**extra, 'PK': f'USER#{uid}', 'SK': f'USER#{uid}', 'GSI1PK': 'USER', 'GSI1SK': f'USER#{uid}',
                         'Email address': email, 'Date created': created,
                         'Last login': last_login or created, 'Daily email': daily_email})


def sub(table, uid, status, unsubscribed=None):
    item = {'PK': f'USER#{uid}', 'SK': 'LIST#l1#SIMPLIFIED', 'GSI1PK': 'USER', 'GSI1SK': f'LIST#{uid}',
            'Status': status}
    if unsubscribed:
        item['Date unsubscribed'] = unsubscribed
    table.put_item(Item=item)


def practice(table, uid, sk, **extra):
    table.put_item(Item={'PK': f'USER#{uid}', 'SK': sk, **extra})


def click(table, email, at, link, message='m1'):
    table.put_item(Item={'Email': email, 'ClickedAt': f'{at}#{message}', 'Link': link})


def run():
    from publish_user_metrics import app
    with mock.patch('builtins.print') as print_mock:
        values = app.lambda_handler({}, None)
    return values, json.loads(print_mock.call_args.args[0])


def test_counts_yesterday(dynamodb_table, clicks_table):
    t = dynamodb_table
    user(t, 'a', 'a@x.com', f'{BEFORE}T10:00:00', last_login=f'{DAY}T09:00:00')
    sub(t, 'a', 'subscribed')
    user(t, 'b', 'b@x.com', f'{DAY}T08:00:00', daily_email=False)
    sub(t, 'b', 'subscribed')
    user(t, 'c', 'c@x.com', f'{BEFORE}T10:00:00')
    sub(t, 'c', 'unsubscribed', unsubscribed=f'{DAY}T12:00:00')

    # Signed up but never confirmed: only in UnconfirmedSignUps.
    user(t, 'bot', 'bot@x.com', f'{DAY}T08:00:00', confirmed=False)
    sub(t, 'bot', 'subscribed')
    user(t, 'bot2', 'bot2@x.com', f'{BEFORE}T08:00:00', confirmed=False)
    sub(t, 'bot2', 'unsubscribed', unsubscribed=f'{DAY}T12:00:00')
    user(t, 'd', 'd@x.com', f'{BEFORE}T08:00:00', confirmed=True)
    sub(t, 'd', 'subscribed')

    practice(t, 'a', f'DATE#{DAY}#QUIZ#1')
    practice(t, 'a', f'DATE#{DAY}#QUIZ#2')
    practice(t, 'a', f'DATE#{DAY}#WRITING#1')
    # A sentence filed under an older word's date counts on the day it was written.
    practice(t, 'b', f'DATE#{BEFORE}#SENTENCE#1', Sentence='我很好', **{'Date written': f'{DAY}T10:00:00'})
    # An empty sentence and practice on another day don't count.
    practice(t, 'c', f'DATE#{DAY}#SENTENCE#2', Sentence=' ')
    practice(t, 'c', f'DATE#{BEFORE}#QUIZ#3')

    click(clicks_table, 'a@x.com', f'{DAY}T20:05:00Z', 'practice')
    click(clicks_table, 'a@x.com', f'{DAY}T21:00:00Z', 'announcement')
    # A scanner opening 3 links within 10 seconds is left out.
    for i, link in enumerate(['practice', 'announcement', 'logo']):
        click(clicks_table, 'c@x.com', f'{DAY}T20:01:0{i}Z', link, message='m2')
    click(clicks_table, 'b@x.com', f'{BEFORE}T20:05:00Z', 'practice')

    values, line = run()

    assert values == {
        'ConfirmedSubscribers': 3, 'ConfirmedEmailSubscribers': 2, 'ConfirmedSignUps': 1,
        'UnconfirmedSignUps': 1, 'Unsubscribed': 1, 'PeopleSignedIn': 2,
        'PeoplePracticed': 2, 'QuizzesSaved': 2, 'SentencesSaved': 1, 'StrokeOrderSaved': 1,
        'EmailClicks': 2, 'PeopleClicked': 1,
    }
    for name, value in values.items():
        assert line[name] == value


def test_emf_line_shape(dynamodb_table, clicks_table):
    _, line = run()
    meta = line['_aws']['CloudWatchMetrics'][0]
    assert meta['Namespace'] == 'Haohaotiantian'
    assert meta['Dimensions'] == [['Stage']]
    assert {m['Name'] for m in meta['Metrics']} >= {'ConfirmedSubscribers', 'PeoplePracticed', 'EmailClicks'}
    assert line['Stage'] == os.environ['STAGE']
    # End of the day it describes: on the right day, and under 24 hours old when the
    # 00:30 run sends it (older points can take CloudWatch up to 48 hours to show).
    assert datetime.fromtimestamp(line['_aws']['Timestamp'] / 1000, timezone.utc).isoformat() == f'{DAY}T23:59:59+00:00'


def test_no_email_addresses_logged(dynamodb_table, clicks_table):
    user(dynamodb_table, 'a', 'a@x.com', f'{DAY}T08:00:00')
    click(clicks_table, 'a@x.com', f'{DAY}T20:05:00Z', 'practice')
    _, line = run()
    assert '@' not in json.dumps(line)
