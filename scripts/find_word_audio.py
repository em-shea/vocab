"""Print the audio URL ('Audio file key') stored for a word. Read-only.

Usage (on your laptop, after `awsp em`):
    python scripts/find_word_audio.py prod 爱护

Used to fill in the home page's example email (AIHU_AUDIO in
v2/src/components/home/DailyEmail.vue in the frontend repo).
"""
import sys

import boto3
from boto3.dynamodb.conditions import Attr


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ('staging', 'prod'):
        sys.exit(__doc__)
    stage, word = sys.argv[1], sys.argv[2]
    table = boto3.resource('dynamodb', region_name='us-east-1').Table(f'VocabAppTable-{stage}')
    found = []
    kwargs = {'FilterExpression': Attr('Word.Simplified').eq(word) & Attr('SK').begins_with('WORD#'),
              'ProjectionExpression': 'PK, SK, #w.#a',
              'ExpressionAttributeNames': {'#w': 'Word', '#a': 'Audio file key'}}
    while True:
        page = table.scan(**kwargs)
        found += page['Items']
        if 'LastEvaluatedKey' not in page:
            break
        kwargs['ExclusiveStartKey'] = page['LastEvaluatedKey']
    if not found:
        sys.exit(f'No word {word} on {stage}.')
    for item in found:
        print(item['PK'], item['SK'], item.get('Word', {}).get('Audio file key') or '(no audio)')


if __name__ == '__main__':
    main()
