"""Correct HSK word records whose dictionary entry was wrong (2026-11-29).

Usage (on your laptop, after `awsp em`):
    python scripts/fix_word_entries.py staging            # dry run
    python scripts/fix_word_entries.py staging --apply
    python scripts/fix_word_entries.py prod --apply

The fixes are in scripts/word_fixes.json (a copy of v2/scripts/word-fixes.json
in vocab-frontend-vue): 尽量 (HSK 5), 扛, 馋 and 兴隆.

Writes only two attributes inside one word record each: `Word.Pinyin` and
`Word.Definition` on the LIST#<HSK list> / WORD#<id> item. update_item with a
condition that the record still has the old pinyin, so it never creates an
item, never touches a record someone has already changed, and is safe to run
twice. Nothing is deleted. Words already sent (DATESENT# copies, quiz results)
keep the old text as history; the site and email still find their example
sentences and Chinese definitions under the old pinyin.
"""
import json
import os
import sys

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

HERE = os.path.dirname(os.path.abspath(__file__))
FIXES = json.load(open(os.path.join(HERE, 'word_fixes.json'), encoding='utf-8'))
LISTS = json.load(open(os.path.join(HERE, '..', 'seed', 'vocab_lists.json'), encoding='utf-8'))
LIST_BY_LEVEL = {int(l['list_name'].rsplit(' ', 1)[1]): l['list_id'] for l in LISTS if l['list_name'].startswith('HSK Level ')}


def plan(table):
    """[(fix, item)] for every word record that still carries an old entry."""
    found = []
    for fix in FIXES:
        kwargs = {'KeyConditionExpression': Key('PK').eq('LIST#' + LIST_BY_LEVEL[fix['level']]) & Key('SK').begins_with('WORD#')}
        while True:
            page = table.query(**kwargs)
            for item in page['Items']:
                word = item.get('Word', {})
                if word.get('Simplified') == fix['word'] and word.get('Pinyin') == fix['old']['pinyin'] \
                        and word.get('Definition') != fix['new']['english']:
                    found.append((fix, item))
            if 'LastEvaluatedKey' not in page:
                break
            kwargs['ExclusiveStartKey'] = page['LastEvaluatedKey']
    return found


def apply(table, found):
    done = 0
    for fix, item in found:
        try:
            table.update_item(
                Key={'PK': item['PK'], 'SK': item['SK']},
                UpdateExpression='SET #w.#p = :p, #w.#d = :d',
                ConditionExpression='#w.#p = :old',
                ExpressionAttributeNames={'#w': 'Word', '#p': 'Pinyin', '#d': 'Definition'},
                ExpressionAttributeValues={':p': fix['new']['pinyin'], ':d': fix['new']['english'], ':old': fix['old']['pinyin']},
            )
            done += 1
        except ClientError as e:
            if e.response['Error']['Code'] != 'ConditionalCheckFailedException':
                raise
            print(f"  changed since read, skipped: {item['PK']} {item['SK']}")
    return done


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if len(args) != 1 or args[0] not in ('staging', 'prod'):
        sys.exit(__doc__)
    table = boto3.resource('dynamodb', region_name='us-east-1').Table(f'VocabAppTable-{args[0]}')
    found = plan(table)
    for fix, item in found:
        w = item['Word']
        print(f"{item['PK']} {item['SK']}: {w['Simplified']} {w.get('Pinyin')} / {w.get('Definition')}")
        print(f"    -> {fix['new']['pinyin']} / {fix['new']['english']}")
    if not found:
        print('Nothing to fix: every record already has the corrected entry.')
    elif '--apply' in sys.argv:
        print(f'{apply(table, found)} of {len(found)} records updated.')
    else:
        print(f'{len(found)} records would change. Run again with --apply to write.')


if __name__ == '__main__':
    main()
