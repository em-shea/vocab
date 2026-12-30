"""Correct HSK word records whose dictionary entry was wrong.

Usage (on your laptop, after `awsp em`):
    python scripts/fix_word_entries.py staging            # dry run
    python scripts/fix_word_entries.py staging --apply
    python scripts/fix_word_entries.py prod               # dry run
    python scripts/fix_word_entries.py prod --apply

The fixes are in scripts/word_fixes.json (a copy of v2/scripts/word-fixes.json
in vocab-frontend-vue): 4 from 2026-11-29 and 42 from 2026-12-26.

Writes only two attributes inside one word record each: `Word.Pinyin` and
`Word.Definition` on the LIST#<HSK list> / WORD#<id> item. update_item with a
condition that the record is still as it was read, so it never creates an
item, never touches a record someone has already changed, and is safe to run
twice. Nothing is deleted. --apply first saves the old values to
word_fixes_before_<stage>_<time>.json in the current folder. Words already
sent (DATESENT# copies, quiz results) keep the old text as history; the site
and email still find their example sentences and Chinese definitions under the
old pinyin.
"""
import json
import os
import sys
import time

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

HERE = os.path.dirname(os.path.abspath(__file__))
FIXES = json.load(open(os.path.join(HERE, 'word_fixes.json'), encoding='utf-8'))
LISTS = json.load(open(os.path.join(HERE, '..', 'seed', 'vocab_lists.json'), encoding='utf-8'))
LIST_BY_LEVEL = {int(l['list_name'].rsplit(' ', 1)[1]): l['list_id'] for l in LISTS if l['list_name'].startswith('HSK Level ')}


def _records(table, level):
    kwargs = {'KeyConditionExpression': Key('PK').eq('LIST#' + LIST_BY_LEVEL[level]) & Key('SK').begins_with('WORD#')}
    while True:
        page = table.query(**kwargs)
        yield from page['Items']
        if 'LastEvaluatedKey' not in page:
            return
        kwargs['ExclusiveStartKey'] = page['LastEvaluatedKey']


def plan(table):
    """[(fix, item)] for every word record that still carries an old entry."""
    found = []
    for level in sorted({f['level'] for f in FIXES}):
        fixes = [f for f in FIXES if f['level'] == level]
        for item in _records(table, level):
            word = item.get('Word', {})
            for fix in fixes:
                if word.get('Simplified') == fix['word'] and word.get('Pinyin') == fix['old']['pinyin'] \
                        and word.get('Definition') != fix['new']['english']:
                    found.append((fix, item))
    return found


def unmatched(table, found):
    """Fixes with neither an old record to correct nor an already corrected one."""
    planned = {(f['word'], f['level']) for f, _ in found}
    missing = []
    for level in sorted({f['level'] for f in FIXES}):
        done = {(w.get('Simplified'), w.get('Pinyin'), w.get('Definition')) for w in (i.get('Word', {}) for i in _records(table, level))}
        missing += [f for f in FIXES if f['level'] == level and (f['word'], level) not in planned
                    and (f['word'], f['new']['pinyin'], f['new']['english']) not in done]
    return missing


def save_before(found, stage):
    path = f"word_fixes_before_{stage}_{time.strftime('%Y%m%d-%H%M%S')}.json"
    rows = [{'PK': i['PK'], 'SK': i['SK'], 'Simplified': i['Word']['Simplified'],
             'Pinyin': i['Word'].get('Pinyin'), 'Definition': i['Word'].get('Definition')} for _, i in found]
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=1)
    return path


def apply(table, found):
    done = 0
    for fix, item in found:
        try:
            table.update_item(
                Key={'PK': item['PK'], 'SK': item['SK']},
                UpdateExpression='SET #w.#p = :p, #w.#d = :d',
                ConditionExpression='#w.#p = :oldp AND #w.#d = :oldd',
                ExpressionAttributeNames={'#w': 'Word', '#p': 'Pinyin', '#d': 'Definition'},
                ExpressionAttributeValues={':p': fix['new']['pinyin'], ':d': fix['new']['english'],
                                           ':oldp': item['Word']['Pinyin'], ':oldd': item['Word'].get('Definition')},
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
    for fix in unmatched(table, found):
        print(f"NOT FOUND, nothing written: {fix['word']} {fix['old']['pinyin']} (HSK {fix['level']})")
    if not found:
        print('Nothing to fix.')
    elif '--apply' in sys.argv:
        print(f'Old values saved to {save_before(found, args[0])}')
        print(f'{apply(table, found)} of {len(found)} records updated.')
    else:
        print(f'{len(found)} records would change. Run again with --apply to write.')


if __name__ == '__main__':
    main()
