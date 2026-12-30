"""Turn heroes on early for chosen people, before the launch for everyone.

Usage (on your laptop, after `awsp em`):
    python scripts/turn_on_heroes.py prod emails.txt            # dry run
    python scripts/turn_on_heroes.py prod emails.txt --apply
    python scripts/turn_on_heroes.py prod emails.txt --off --apply

emails.txt: one email address per line.

Writes only one attribute, 'Heroes from', on each matching user item: today's
UTC date to turn heroes on (kept if they already have one), or an empty value
with --off. update_item with attribute_exists, so it never creates a user.
Nothing is deleted: heroes already earned stay stored while heroes are off.
--off has no effect once HEROES_FROM in template.yaml is on for everyone.
Without --apply it only prints who would change.
"""
import sys
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.conditions import Key


def find_users(table, wanted):
    found = {}
    kwargs = {'IndexName': 'GSI1', 'KeyConditionExpression': Key('GSI1PK').eq('USER')}
    while True:
        page = table.query(**kwargs)
        for item in page['Items']:
            email = str(item.get('Email address', '')).lower()
            if item.get('SK') == item.get('PK') and email in wanted:
                found[email] = item
        if 'LastEvaluatedKey' not in page:
            return found
        kwargs['ExclusiveStartKey'] = page['LastEvaluatedKey']


def set_heroes(table, emails, on, apply, today=None):
    today = today or datetime.now(timezone.utc).date().isoformat()
    wanted = {e.strip().lower() for e in emails if e.strip()}
    found = find_users(table, wanted)
    for email in sorted(wanted):
        user = found.get(email)
        if not user:
            print(f'not found   {email}')
            continue
        value = (user.get('Heroes from') or today) if on else ''
        if apply:
            table.update_item(
                Key={'PK': user['PK'], 'SK': user['PK']},
                UpdateExpression='SET #h = :h',
                ConditionExpression='attribute_exists(PK)',
                ExpressionAttributeNames={'#h': 'Heroes from'},
                ExpressionAttributeValues={':h': value})
        print(f"{'' if apply else 'would be '}{'on from ' + value if on else 'off'}   {email}")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    apply = '--apply' in sys.argv
    if len(args) != 2 or args[0] not in ('staging', 'prod'):
        sys.exit(__doc__)
    table = boto3.resource('dynamodb', region_name='us-east-1').Table(f'VocabAppTable-{args[0]}')
    set_heroes(table, open(args[1]), '--off' not in sys.argv, apply)
    if not apply:
        print('\nDry run. Add --apply to write.')


if __name__ == '__main__':
    main()
