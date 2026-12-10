"""Put every existing user on the leaderboard and give anyone without a profile
name a random one (Emily, 2026-12-10: everyone is public, no switch; everyone
gets a name and can change it in profile settings).

Usage (on your laptop, after `awsp em`):
    python scripts/make_everyone_public.py staging            # dry run
    python scripts/make_everyone_public.py staging --apply
    python scripts/make_everyone_public.py prod               # then prod, at cutover

What it writes, per user item (PK = SK = USER#<sub>), nothing else:
- 'User alias' and 'User alias pinyin', only when the name is missing or
  'Not set' (conditional, so a name set meanwhile is never overwritten).
- 'Public profile' = true, and 'Public handle' if the user has none yet.
- The leaderboard pointer item PK = SK = PUBLIC#<handle> ('Cognito id',
  'Public profile', GSI1PK 'PUBLIC'), created or switched on. A handle already
  taken by someone else is never touched; a new one is drawn instead.
Nothing is deleted or replaced. Without --apply it only prints what it would do.
Safe to run again: users already public and named are skipped.
"""
import json
import os
import random
import secrets
import sys

import boto3
from boto3.dynamodb.conditions import Key

HANDLE_ALPHABET = 'abcdefghjkmnpqrstuvwxyz23456789'  # same as public_profile_service
HANDLE_LENGTH = 8
NAMES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src', 'layer', 'python', 'profile_names.json')


def new_handle():
    return ''.join(secrets.choice(HANDLE_ALPHABET) for _ in range(HANDLE_LENGTH))


def unnamed(item):
    return str(item.get('User alias', '')).strip() in ('', 'Not set')


def users(table):
    kwargs = {'IndexName': 'GSI1', 'KeyConditionExpression': Key('GSI1PK').eq('USER')}
    while True:
        page = table.query(**kwargs)
        for item in page['Items']:
            if item.get('SK') == item.get('PK'):  # subscriptions share GSI1PK 'USER'
                yield item
        if 'LastEvaluatedKey' not in page:
            break
        kwargs['ExclusiveStartKey'] = page['LastEvaluatedKey']


def give_name(table, pk, name):
    try:
        table.update_item(
            Key={'PK': pk, 'SK': pk},
            UpdateExpression='SET #a = :a, #p = :p',
            ConditionExpression='attribute_exists(PK) AND (attribute_not_exists(#a) OR #a = :not_set OR #a = :empty)',
            ExpressionAttributeNames={'#a': 'User alias', '#p': 'User alias pinyin'},
            ExpressionAttributeValues={':a': name['character'], ':p': name['pinyin'], ':not_set': 'Not set', ':empty': ''},
        )
        return True
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        return False  # named meanwhile


def make_public(table, item):
    """The same writes as public_profile_service.set_public(True)."""
    cognito_id = item['PK'][len('USER#'):]
    handle = item.get('Public handle')
    for _ in range(5):
        candidate = handle or new_handle()
        try:
            table.update_item(
                Key={'PK': 'PUBLIC#' + candidate, 'SK': 'PUBLIC#' + candidate},
                UpdateExpression='SET #c = :c, #p = :p, GSI1PK = :g, GSI1SK = :gs',
                ConditionExpression='attribute_not_exists(PK) OR #c = :c',
                ExpressionAttributeNames={'#c': 'Cognito id', '#p': 'Public profile'},
                ExpressionAttributeValues={':c': cognito_id, ':p': True, ':g': 'PUBLIC', ':gs': 'PUBLIC#' + candidate},
            )
            handle = candidate
            break
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            if handle:
                raise RuntimeError(f'{cognito_id}: stored handle {handle} belongs to someone else')
    else:
        raise RuntimeError(f'{cognito_id}: could not find a free handle')
    table.update_item(
        Key={'PK': item['PK'], 'SK': item['PK']},
        UpdateExpression='SET #p = :p, #h = if_not_exists(#h, :h)',
        ConditionExpression='attribute_exists(PK)',
        ExpressionAttributeNames={'#p': 'Public profile', '#h': 'Public handle'},
        ExpressionAttributeValues={':p': True, ':h': handle},
    )
    return handle


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    apply = '--apply' in sys.argv
    if len(args) != 1 or args[0] not in ('staging', 'prod'):
        sys.exit(__doc__)
    table = boto3.resource('dynamodb', region_name='us-east-1').Table(f'VocabAppTable-{args[0]}')
    with open(NAMES_PATH, encoding='utf-8') as fh:
        names = json.load(fh)

    counts = {'users': 0, 'named': 0, 'made public': 0, 'already done': 0}
    for item in users(table):
        counts['users'] += 1
        pk = item['PK']
        needs_name = unnamed(item)
        needs_public = item.get('Public profile') is not True
        if not needs_name and not needs_public:
            counts['already done'] += 1
            continue
        if needs_name:
            name = random.choice(names)
            if not apply:
                print(f'would name     {pk} {name["character"]}')
                counts['named'] += 1
            elif give_name(table, pk, name):
                print(f'named          {pk} {name["character"]}')
                counts['named'] += 1
        if needs_public:
            if apply:
                handle = make_public(table, item)
                print(f'made public    {pk} {handle}')
            else:
                print(f'would publish  {pk} {item.get("Public handle") or "(new handle)"}')
            counts['made public'] += 1

    print('\n' + ', '.join(f'{k}: {v}' for k, v in counts.items()))
    if not apply:
        print('Dry run. Add --apply to write.')


if __name__ == '__main__':
    main()
