"""Move heroes along for a test account. STAGING ONLY: it has no prod option.

Usage (on your laptop, after `awsp em`):
    python scripts/staging_heroes.py you@example.com                # where they stand
    python scripts/staging_heroes.py you@example.com --give 2       # two more heroes in the inbox
    python scripts/staging_heroes.py you@example.com --unopen       # put every hero back in the inbox
    python scripts/staging_heroes.py you@example.com --reset        # start again from nothing

--give and --unopen change only that account's HERO# items. --reset deletes
that account's HERO# items and nothing else, then starts counting from today, as
if heroes had launched today. Practice already done today counts. Reload the
site afterwards.
"""
import argparse
import os
import sys

import boto3
from boto3.dynamodb.conditions import Key

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'layer', 'python'))
import heroes_service  # noqa: E402
import practice_service  # noqa: E402
from turn_on_heroes import find_users  # noqa: E402


def hero_items(table, pk):
    return table.query(KeyConditionExpression=Key('PK').eq(pk) & Key('SK').begins_with(heroes_service.PREFIX))['Items']


def heroes_of(items):
    return [i for i in items if i['SK'] != heroes_service.PROGRESS_SK]


def give(table, pk, count):
    """Raise the past-practice credit, so `count` more join (or
    more, if practice days since the start have earned some too)."""
    owned = len(heroes_of(hero_items(table, pk)))
    if not owned:
        # With no hero yet, the first is one of the ones given.
        heroes_service.sync(table, pk[len('USER#'):])
        owned = len(heroes_of(hero_items(table, pk)))
    table.update_item(
        Key={'PK': pk, 'SK': heroes_service.PROGRESS_SK},
        UpdateExpression='SET #c = :c', ExpressionAttributeNames={'#c': 'Past credit'},
        ExpressionAttributeValues={':c': owned + count})
    heroes_service.sync(table, pk[len('USER#'):])


def unopen(table, pk):
    for item in heroes_of(hero_items(table, pk)):
        table.update_item(Key={'PK': pk, 'SK': item['SK']}, UpdateExpression='REMOVE #o',
                          ExpressionAttributeNames={'#o': 'Opened at'})


def reset(table, pk, today):
    for item in hero_items(table, pk):
        table.delete_item(Key={'PK': pk, 'SK': item['SK']}, ConditionExpression='begins_with(SK, :h)',
                          ExpressionAttributeValues={':h': heroes_service.PREFIX})
    # Otherwise every practice day since staging's launch day would count again.
    table.put_item(Item={'PK': pk, 'SK': heroes_service.PROGRESS_SK, 'Started on': today, 'Past credit': 0})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('email')
    what = parser.add_mutually_exclusive_group()
    what.add_argument('--give', type=int, metavar='N')
    what.add_argument('--unopen', action='store_true')
    what.add_argument('--reset', action='store_true')
    args = parser.parse_args()

    os.environ.setdefault('HEROES_FROM', '2026-12-26')  # as template.yaml has it for staging
    table = boto3.resource('dynamodb', region_name='us-east-1').Table('VocabAppTable-staging')
    email = args.email.strip().lower()
    user = find_users(table, {email}).get(email)
    if not user:
        sys.exit(f'No staging account for {email}')
    pk = user['PK']
    if args.give:
        give(table, pk, args.give)
    elif args.unopen:
        unopen(table, pk)
    elif args.reset:
        reset(table, pk, practice_service.local_day(practice_service.pick_zone(None, user.get('Time zone'))).isoformat())
    items = hero_items(table, pk)
    for item in sorted(heroes_of(items), key=lambda i: heroes_service.ORDER.index(i['SK'][len(heroes_service.PREFIX):])):
        print(f"{item['SK'][len(heroes_service.PREFIX):]:<16}{'opened' if item.get('Opened at') else 'in the inbox'}")
    if not heroes_of(items):
        print('No heroes yet.')


if __name__ == '__main__':
    main()
