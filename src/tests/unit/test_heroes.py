"""Earning heroes: a hero every three practice days, the first from Getting started."""
import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

import heroes_service
import turn_on_heroes
from boto3.dynamodb.conditions import Key
from heroes.app import lambda_handler
from heroes_service import ORDER, sync
from user_service import get_single_user_with_activity

USER = 'user-1'
PK = f'USER#{USER}'
START = date(2026, 12, 26)


@pytest.fixture
def table(dynamodb_table, monkeypatch):
    monkeypatch.setenv('HEROES_FROM', START.isoformat())
    dynamodb_table.put_item(Item={'PK': PK, 'SK': PK, 'Email address': 'a@b.com', 'GSI1PK': 'USER', 'GSI1SK': PK})
    return dynamodb_table


def day(n):
    """Day n of heroes: 0 is the launch day, negative is before it."""
    return START + timedelta(days=n)


def practice(table, n, kind='QUIZ', id='x', written=None):
    item = {'PK': PK, 'SK': f'DATE#{day(n)}#{kind}#{id}', 'Date created': str(day(n))}
    if kind == 'SENTENCE':
        item['Sentence'] = '我爱你。'
    if written is not None:
        item['Date written'] = f'{day(written)}T10:00:00+00:00'
    table.put_item(Item=item)


def getting_started(table, n):
    for kind in ('QUIZ', 'SENTENCE', 'WRITING'):
        practice(table, n, kind)


def names(result):
    return [h['hero'] for h in result['heroes']]


def hero_items(table):
    return table.query(KeyConditionExpression=Key('PK').eq(PK) & Key('SK').begins_with('HERO#'))['Items']


def test_nothing_happens_while_heroes_are_off(table, monkeypatch):
    monkeypatch.setenv('HEROES_FROM', '')
    getting_started(table, 0)
    assert sync(table, USER, day(0)) == {'enabled': False}
    monkeypatch.setenv('HEROES_FROM', str(day(1)))  # a launch day still to come
    assert sync(table, USER, day(0)) == {'enabled': False}
    assert hero_items(table) == []


def test_first_hero_after_three_practice_days(table):
    for n in range(2):
        practice(table, n)
        r = sync(table, USER, day(n))
        assert names(r) == [] and r['next'] == {'days': n + 1, 'days_needed': 3, 'days_left': 2 - n, 'first': True}
    practice(table, 2)
    r = sync(table, USER, day(2))
    assert names(r) == ['lin-chong'] and r['earned_today'] and r['unopened'] == 1
    assert r['next']['days'] == 0


def test_finishing_getting_started_brings_the_first_hero_once(table):
    getting_started(table, 0)
    r = sync(table, USER, day(0))
    assert names(r) == ['lin-chong'] and r['earned_today'] and r['next']['days'] == 0
    for n in range(1, 3):
        practice(table, n)
        r = sync(table, USER, day(n))
        assert names(r) == ['lin-chong'] and r['next']['days'] == n and not r['earned_today']
    practice(table, 3)
    assert names(sync(table, USER, day(3))) == ['lin-chong', 'lu-zhishen']


def test_finishing_getting_started_after_the_first_hero_adds_nothing(table):
    for n in range(3):
        practice(table, n)
        sync(table, USER, day(n))
    practice(table, 3, 'SENTENCE')
    practice(table, 3, 'WRITING')
    r = sync(table, USER, day(3))
    assert names(r) == ['lin-chong'] and r['next']['days'] == 1


def test_an_empty_sentence_does_not_finish_getting_started(table):
    practice(table, 0)
    practice(table, 0, 'WRITING')
    table.put_item(Item={'PK': PK, 'SK': f'DATE#{day(0)}#SENTENCE#e', 'Sentence': ' '})
    assert names(sync(table, USER, day(0))) == []


def test_missed_days_and_extra_practice_change_nothing(table):
    for id in 'abc':
        practice(table, 0, id=id)
    assert sync(table, USER, day(0))['next']['days'] == 1
    r = sync(table, USER, day(20))
    assert r['next']['days'] == 1 and not r['practiced_today']
    practice(table, 20)
    assert sync(table, USER, day(20))['next']['days'] == 2


def test_repeating_a_request_never_counts_or_grants_twice(table):
    getting_started(table, 0)
    first = sync(table, USER, day(0))
    items = hero_items(table)
    assert sync(table, USER, day(0)) == first
    assert hero_items(table) == items


def test_two_requests_at_once_grant_one_hero(table, monkeypatch):
    getting_started(table, 0)
    real = heroes_service._put_new

    def other_request_first(t, item):
        monkeypatch.setattr(heroes_service, '_put_new', real)
        sync(t, USER, day(0))
        real(t, item)

    monkeypatch.setattr(heroes_service, '_put_new', other_request_first)
    sync(table, USER, day(0))
    assert names(sync(table, USER, day(0))) == ['lin-chong']


def test_practicing_the_same_word_again_keeps_the_earlier_day(table):
    # set_writing files practice under the word's date and rewrites the same item.
    practice(table, 0, 'WRITING', written=0)
    sync(table, USER, day(0))
    practice(table, 0, 'WRITING', written=1)
    assert sync(table, USER, day(1))['next']['days'] == 2


def test_redoing_a_getting_started_step_does_not_move_the_first_hero(table):
    getting_started(table, 0)
    sync(table, USER, day(0))
    practice(table, 1)
    sync(table, USER, day(1))
    practice(table, 0, 'WRITING', written=2)
    assert sync(table, USER, day(2))['next']['days'] == 2


@pytest.mark.parametrize('past_days, heroes', [(2, 0), (3, 1), (5, 1), (6, 2), (9, 3), (40, 3)])
def test_past_practice_gives_up_to_three_heroes(table, past_days, heroes):
    for n in range(past_days):
        practice(table, -1 - n)
    r = sync(table, USER, day(0))
    assert names(r) == ORDER[:heroes] and r['unopened'] == heroes and r['next']['days'] == 0


def test_getting_started_finished_before_launch_gives_one_hero(table):
    getting_started(table, -1)
    r = sync(table, USER, day(0))
    assert names(r) == ['lin-chong'] and r['next']['days'] == 0
    getting_started(table, 0)
    r = sync(table, USER, day(0))
    assert names(r) == ['lin-chong'] and r['next']['days'] == 1


def test_past_credit_is_fixed_the_first_time(table):
    sync(table, USER, day(0))
    for n in range(12):  # e.g. a sentence filed under an older word's date
        practice(table, -1 - n)
    assert names(sync(table, USER, day(0))) == []


def test_having_every_hero_and_then_one_is_added(table, monkeypatch):
    getting_started(table, 0)
    for n in range(1, 55):
        practice(table, n)
    r = sync(table, USER, day(54))
    assert names(r) == ORDER and r['all_joined'] and r['total'] == 17
    monkeypatch.setattr(heroes_service, 'ORDER', ORDER[:7] + ['bai-sheng'] + ORDER[7:])
    r = sync(table, USER, day(55))
    assert len(r['heroes']) == 18 and 'bai-sheng' in names(r) and r['unopened'] == 18


def test_a_hero_taken_out_for_now_stays_with_whoever_has_him(table, monkeypatch):
    getting_started(table, 0)
    monkeypatch.setattr(heroes_service, 'ORDER', ['yan-qing'] + ORDER)
    monkeypatch.setattr(heroes_service, 'RESTING', [])
    assert names(sync(table, USER, day(0))) == ['yan-qing']
    monkeypatch.setattr(heroes_service, 'ORDER', ORDER)
    monkeypatch.setattr(heroes_service, 'RESTING', ['yan-qing'])
    assert 'yan-qing' not in ORDER
    r = sync(table, USER, day(0))
    assert names(r) == ['yan-qing'] and r['total'] == 18
    assert heroes_service.open_hero(table, USER, 'yan-qing')


def test_a_shorter_wait_keeps_the_heroes_and_days_already_counted(table, monkeypatch):
    monkeypatch.setattr(heroes_service, 'DAYS_PER_HERO', 4)
    getting_started(table, 0)
    for n in range(1, 8):
        practice(table, n)
    r = sync(table, USER, day(7))
    assert names(r) == ORDER[:2] and r['next']['days'] == 3
    monkeypatch.setattr(heroes_service, 'DAYS_PER_HERO', 3)
    r = sync(table, USER, day(7))
    assert names(r) == ORDER[:3] and r['next']['days'] == 1


def test_changing_the_order_never_takes_a_hero_away(table, monkeypatch):
    getting_started(table, 0)
    sync(table, USER, day(0))
    monkeypatch.setattr(heroes_service, 'ORDER', ['song-jiang', 'du-qian'])
    assert names(sync(table, USER, day(1))) == ['lin-chong']


def _event(method, body=None):
    return {'httpMethod': method, 'body': body, 'requestContext': {'authorizer': {'claims': {'sub': USER}}}}


def _data(response, status=200):
    assert response['statusCode'] == status, response
    return json.loads(response['body'])['data']


def test_opening_heroes_through_the_api(table, monkeypatch):
    monkeypatch.setenv('HEROES_FROM', '2020-01-10')
    for n in range(8):
        table.put_item(Item={'PK': PK, 'SK': f'DATE#2020-01-0{n + 1}#QUIZ#x'})
    assert _data(lambda_handler(_event('GET'), ''))['unopened'] == 2
    r = _data(lambda_handler(_event('POST', '{"hero": "lu-zhishen"}'), ''))
    assert r['unopened'] == 1 and [h['opened'] for h in r['heroes']] == [False, True]
    opened = [i for i in hero_items(table) if i['SK'] == 'HERO#lu-zhishen']
    _data(lambda_handler(_event('POST', '{"hero": "lu-zhishen"}'), ''))
    assert [i for i in hero_items(table) if i['SK'] == 'HERO#lu-zhishen'] == opened


@pytest.mark.parametrize('body, status', [
    ('{"hero": "song-wan"}', 404), ('{"hero": "PROGRESS"}', 404), ('{}', 400), ('[]', 400), ('no', 400), (None, 400)])
def test_opening_something_else_is_refused(table, body, status):
    sync(table, USER, day(0))
    before = hero_items(table)
    assert lambda_handler(_event('POST', body), '')['statusCode'] == status
    assert hero_items(table) == before


def test_saving_practice_counts_the_day_and_a_hero_error_never_fails_it(table, monkeypatch):
    from set_writing.app import lambda_handler as save
    monkeypatch.setenv('HEROES_FROM', '2020-01-01')
    event = _event('POST', json.dumps({'list_id': 'L', 'word_id': 'W', 'characters': '爱'}))
    assert save(event, '')['statusCode'] == 200
    assert [i['SK'] for i in hero_items(table)] == ['HERO#PROGRESS']

    def broken(*a, **k):
        raise RuntimeError('boom')
    monkeypatch.setattr(heroes_service, 'sync', broken)
    assert save(event, '')['statusCode'] == 200


def test_every_function_that_needs_it_has_the_launch_day_in_the_template():
    template = (Path(__file__).parents[3] / 'template.yaml').read_text()
    blocks = re.split(r'\n  (?=[A-Za-z0-9]+:\n    Type:)', template)
    values = {b.split(':')[0]: re.search(r'HEROES_FROM: (.*)', b) for b in blocks
              if re.search(r'CodeUri: src/(heroes|set_quiz_results|set_sentence|set_writing|set_user_data|get_leaderboard)\n', b)}
    assert len(values) == 6 and all(values.values())
    assert len({m.group(1) for m in values.values()}) == 1


def test_hero_items_do_not_disturb_the_user_record(table):
    getting_started(table, 0)
    sync(table, USER, day(0))
    assert get_single_user_with_activity(USER, 10000).email_address == 'a@b.com'


def test_turning_heroes_on_and_off_for_one_person(table, monkeypatch):
    monkeypatch.setenv('HEROES_FROM', '')
    getting_started(table, 0)
    turn_on_heroes.set_heroes(table, ['A@b.com\n', 'nobody@b.com'], True, False, str(day(0)))
    assert sync(table, USER, day(0)) == {'enabled': False}  # dry run
    turn_on_heroes.set_heroes(table, ['A@b.com'], True, True, str(day(0)))
    assert names(sync(table, USER, day(0))) == ['lin-chong']
    turn_on_heroes.set_heroes(table, ['A@b.com'], False, True)
    assert sync(table, USER, day(0)) == {'enabled': False}
    assert len(hero_items(table)) == 2  # still stored
    user = table.get_item(Key={'PK': PK, 'SK': PK})['Item']
    assert user == {'PK': PK, 'SK': PK, 'Email address': 'a@b.com', 'GSI1PK': 'USER', 'GSI1SK': PK, 'Heroes from': ''}


def test_turning_heroes_off_and_on_again_carries_on_where_it_was(table, monkeypatch):
    monkeypatch.setenv('HEROES_FROM', '')
    turn_on_heroes.set_heroes(table, ['a@b.com'], True, True, str(day(0)))
    getting_started(table, 0)
    practice(table, 1)
    sync(table, USER, day(1))
    turn_on_heroes.set_heroes(table, ['a@b.com'], False, True)
    turn_on_heroes.set_heroes(table, ['a@b.com'], True, True, str(day(5)))
    practice(table, 5)
    r = sync(table, USER, day(5))
    assert names(r) == ['lin-chong'] and r['next']['days'] == 2
