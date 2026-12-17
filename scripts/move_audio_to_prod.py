"""Move prod's pronunciation audio off the staging bucket (2026-12-17).

Usage (on your laptop, after `awsp em`):
    python scripts/move_audio_to_prod.py            # dry run: counts only, writes nothing
    python scripts/move_audio_to_prod.py --apply

Prod word records were seeded from staging, so every audio URL in
VocabAppTable-prod points at
https://s3.us-east-1.amazonaws.com/vocab-audio-staging/audio/... That bucket
belongs to the vocab-staging stack, so cleaning up staging would break prod
audio.

With --apply the script:
  1. copies every referenced object from vocab-audio-staging to vocab-audio-prod
     (server-side copy, same key; objects already in the prod bucket are skipped),
  2. checks every referenced key is now in vocab-audio-prod, and stops if not,
  3. rewrites the URLs in prod items: word list items (LIST#/WORD#), sent words
     (LIST#/DATESENT#), saved sentences (USER#/DATE# with a Word map) and quiz
     results (USER#/QUIZ# and USER#/DATE# with Quiz data).

Each item is updated with update_item on only the attributes that hold a URL,
conditional on that attribute still being what was read, so a record someone
changed in the meantime is skipped, not overwritten. Safe to run twice. Nothing
is deleted from either bucket.
"""
import sys

import boto3
from botocore.exceptions import ClientError

REGION = 'us-east-1'
TABLE = 'VocabAppTable-prod'
SOURCE_BUCKET = 'vocab-audio-staging'
DEST_BUCKET = 'vocab-audio-prod'
URL_BASE = f'https://s3.{REGION}.amazonaws.com/'


def prefix(bucket):
    return f'{URL_BASE}{bucket}/'


def urls_in(value, old_prefix):
    """Every string inside value (nested maps and lists) that starts with old_prefix."""
    if isinstance(value, dict):
        return [u for v in value.values() for u in urls_in(v, old_prefix)]
    if isinstance(value, list):
        return [u for v in value for u in urls_in(v, old_prefix)]
    if isinstance(value, str) and value.startswith(old_prefix):
        return [value]
    return []


def rewrite(value, old_prefix, new_prefix):
    """value with old_prefix swapped for new_prefix in every nested string that starts with it."""
    if isinstance(value, dict):
        return {k: rewrite(v, old_prefix, new_prefix) for k, v in value.items()}
    if isinstance(value, list):
        return [rewrite(v, old_prefix, new_prefix) for v in value]
    if isinstance(value, str) and value.startswith(old_prefix):
        return new_prefix + value[len(old_prefix):]
    return value


def find_items(table, old_prefix):
    """[(item, {attribute: [urls]})] for every item holding a URL under old_prefix."""
    found = []
    kwargs = {}
    while True:
        page = table.scan(**kwargs)
        for item in page['Items']:
            hits = {k: urls_in(v, old_prefix) for k, v in item.items() if k not in ('PK', 'SK')}
            hits = {k: v for k, v in hits.items() if v}
            if hits:
                found.append((item, hits))
        if 'LastEvaluatedKey' not in page:
            break
        kwargs['ExclusiveStartKey'] = page['LastEvaluatedKey']
    return found


def keys_in(s3, bucket, key_prefix='audio/'):
    keys = set()
    for page in s3.get_paginator('list_objects_v2').paginate(Bucket=bucket, Prefix=key_prefix):
        keys.update(o['Key'] for o in page.get('Contents', []))
    return keys


def object_keys(found, old_prefix):
    return sorted({u[len(old_prefix):] for _, hits in found for urls in hits.values() for u in urls})


def copy_objects(s3, keys, source_bucket, dest_bucket):
    """Server-side copy of keys not already in dest_bucket. Returns how many were copied."""
    existing = keys_in(s3, dest_bucket)
    todo = [k for k in keys if k not in existing]
    for i, key in enumerate(todo, 1):
        s3.copy_object(Bucket=dest_bucket, Key=key, CopySource={'Bucket': source_bucket, 'Key': key})
        if i % 500 == 0:
            print(f'  copied {i} of {len(todo)}')
    return len(todo)


def rewrite_items(table, found, old_prefix, new_prefix):
    """Point every found item at new_prefix. Returns (updated, skipped)."""
    updated = skipped = 0
    for item, hits in found:
        names, values, sets, conds = {}, {}, [], []
        for i, attr in enumerate(sorted(hits)):
            names[f'#a{i}'] = attr
            values[f':new{i}'] = rewrite(item[attr], old_prefix, new_prefix)
            values[f':old{i}'] = item[attr]
            sets.append(f'#a{i} = :new{i}')
            conds.append(f'#a{i} = :old{i}')
        try:
            table.update_item(
                Key={'PK': item['PK'], 'SK': item['SK']},
                UpdateExpression='SET ' + ', '.join(sets),
                ConditionExpression=' AND '.join(conds),
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
            )
            updated += 1
        except ClientError as e:
            if e.response['Error']['Code'] != 'ConditionalCheckFailedException':
                raise
            skipped += 1
            print(f"  changed since read, skipped: {item['PK']} {item['SK']}")
        if (updated + skipped) % 1000 == 0:
            print(f'  {updated + skipped} of {len(found)} items done')
    return updated, skipped


def describe(item):
    pk, sk = item['PK'].split('#', 1)[0], item['SK'].split('#', 1)[0]
    if sk == 'DATE' and 'Quiz data' in item:
        return 'USER#/DATE# (quiz result)'
    if sk == 'DATE':
        return 'USER#/DATE# (saved sentence)'
    return f'{pk}#/{sk}#'


def run(table, s3, apply, source_bucket=SOURCE_BUCKET, dest_bucket=DEST_BUCKET):
    old_prefix, new_prefix = prefix(source_bucket), prefix(dest_bucket)
    found = find_items(table, old_prefix)
    keys = object_keys(found, old_prefix)
    counts = {}
    for item, _ in found:
        counts[describe(item)] = counts.get(describe(item), 0) + 1
    in_source = keys_in(s3, source_bucket)
    in_dest = keys_in(s3, dest_bucket)
    missing = [k for k in keys if k not in in_source and k not in in_dest]

    print(f'Items in {table.name} pointing at {source_bucket}: {len(found)}')
    for kind, n in sorted(counts.items()):
        print(f'  {n:6d}  {kind}')
    print(f'URLs: {sum(len(u) for _, h in found for u in h.values())}; distinct objects: {len(keys)}')
    print(f'Objects already in {dest_bucket}: {sum(k in in_dest for k in keys)}; '
          f'to copy: {sum(k not in in_dest and k not in missing for k in keys)}')
    if missing:
        print(f'In neither bucket (URLs still rewritten, nothing to copy): {len(missing)}, e.g. {missing[:3]}')

    if not found:
        print('Nothing to do.')
        return
    if not apply:
        print('Dry run: nothing written. Run again with --apply to copy and rewrite.')
        return

    print(f'Copying to {dest_bucket}...')
    print(f'{copy_objects(s3, [k for k in keys if k not in missing], source_bucket, dest_bucket)} objects copied.')
    in_dest = keys_in(s3, dest_bucket)
    not_copied = [k for k in keys if k not in in_dest and k not in missing]
    if not_copied:
        sys.exit(f'{len(not_copied)} objects did not reach {dest_bucket}, e.g. {not_copied[:3]}. No items rewritten.')
    print('Rewriting item URLs...')
    updated, skipped = rewrite_items(table, found, old_prefix, new_prefix)
    print(f'{updated} items updated, {skipped} skipped.')


def main():
    if any(a not in ('--apply', '--dry-run') for a in sys.argv[1:]):
        sys.exit(__doc__)
    table = boto3.resource('dynamodb', region_name=REGION).Table(TABLE)
    s3 = boto3.client('s3', region_name=REGION)
    run(table, s3, apply='--apply' in sys.argv)


if __name__ == '__main__':
    main()
