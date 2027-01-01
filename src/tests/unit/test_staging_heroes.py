"""The staging-only script that moves heroes along for a test account."""

import pytest
from boto3.dynamodb.conditions import Key

import staging_heroes
from heroes_service import ORDER, sync, open_hero

USER, PK = 'user-1', 'USER#user-1'


@pytest.fixture
def table(dynamodb_table, monkeypatch):
    monkeypatch.setenv('HEROES_FROM', '2020-01-01')
    for pk in (PK, 'USER#other'):
        dynamodb_table.put_item(Item={'PK': pk, 'SK': pk, 'Email address': 'a@b.com'})
        dynamodb_table.put_item(Item={'PK': pk, 'SK': 'DATE#2020-01-02#QUIZ#x'})
        dynamodb_table.put_item(Item={'PK': pk, 'SK': 'HERO#yan-qing', 'Earned on': '2020-01-01'} if pk != PK else {'PK': pk, 'SK': 'LIST#L'})
    return dynamodb_table


def names(table):
    return [h['hero'] for h in sync(table, USER)['heroes']]


def test_give_adds_heroes_each_time(table):
    staging_heroes.give(table, PK, 2)
    assert names(table) == ORDER[:2]
    staging_heroes.give(table, PK, 1)
    assert names(table) == ORDER[:3]
    staging_heroes.give(table, PK, 50)
    assert names(table) == ORDER


def test_unopen_puts_heroes_back_in_the_inbox(table):
    staging_heroes.give(table, PK, 2)
    open_hero(table, USER, 'lin-chong')
    assert sync(table, USER)['unopened'] == 1
    staging_heroes.unopen(table, PK)
    assert sync(table, USER)['unopened'] == 2


def test_reset_deletes_only_that_accounts_hero_items_and_starts_from_today(table):
    staging_heroes.give(table, PK, 3)
    for n in range(3, 9):
        table.put_item(Item={'PK': PK, 'SK': f'DATE#2020-01-0{n}#QUIZ#x'})
    staging_heroes.reset(table, PK, '2020-01-09')
    assert names(table) == []  # the days before the reset don't count again
    for n in range(3, 9):
        table.delete_item(Key={'PK': PK, 'SK': f'DATE#2020-01-0{n}#QUIZ#x'})
    left = lambda pk: [i['SK'] for i in table.query(KeyConditionExpression=Key('PK').eq(pk))['Items']]
    assert left(PK) == ['DATE#2020-01-02#QUIZ#x', 'HERO#PROGRESS', 'LIST#L', PK]
    assert left('USER#other') == ['DATE#2020-01-02#QUIZ#x', 'HERO#yan-qing', 'USER#other']
