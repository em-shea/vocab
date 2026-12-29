import os
import boto3
from random import randint
from datetime import datetime, timedelta, timezone

import list_word_service
import user_service
import vocab_list_service

table = boto3.resource('dynamodb', region_name=os.environ['AWS_REGION']).Table(os.environ['TABLE_NAME'])

# Runs every hour and fills in what is missing: a word for every list for today and
# tomorrow (UTC). A date starts at 10:00 UTC the day before in the first time zone,
# so its words have to be there well ahead (Emily, 2026-12-29: people get the word
# at 9 am their time). A word already set is never changed. Emails and push are sent
# by their own schedules (delivery_service).
def lambda_handler(event, context):
    today = datetime.now(timezone.utc).date()
    lists = get_lists_needing_a_daily_word()
    for day in (today, today + timedelta(days=1)):
        missing = [l for l in lists if not has_word(l['list_id'], day)]
        if missing:
            store_words(set_daily_words(missing), day)

def has_word(list_id, day):
    return 'Item' in table.get_item(Key={'PK': 'LIST#' + list_id, 'SK': 'DATESENT#' + day.isoformat()})

def set_daily_words(lists):
    """A random word for each list."""
    todays_words = {}

    for list in lists:
        try:
            all_words = list_word_service.get_words_in_list(list['list_id'])
            random_number = randint(0,len(all_words)-1)
            random_word = all_words[random_number]
            todays_words[list['list_id']] = random_word
        except Exception as e:
            todays_words[list['list_id']] = None
            print(e)

    print('daily words: ', todays_words)
    return todays_words

def get_lists_needing_a_daily_word():
    """Curated lists, plus user lists that someone is actually subscribed to.

    This job does one full-list query and one write per list in a 128MB/120s
    function. Curated lists are always included so the public home page and the
    sample endpoint stay populated even with no subscribers; user-created lists
    are only worth a daily word once somebody reads them, which keeps the fan-out
    bounded by demand rather than by how many lists have ever been uploaded.
    """
    all_lists = vocab_list_service.get_vocab_lists()

    try:
        subscribed_list_ids = user_service.get_subscribed_list_ids()
    except Exception as e:
        # Degrade to setting a word for every list rather than skipping lists that
        # may well have subscribers
        print('Error: Failed to read subscribed lists, falling back to all lists.')
        print(e)
        return all_lists

    lists_needing_a_word = [
        l for l in all_lists
        if l['created_by'] == vocab_list_service.CREATED_BY_ADMIN
        or l['list_id'] in subscribed_list_ids
    ]

    print(f"{len(lists_needing_a_word)} of {len(all_lists)} lists need a word today.")
    return lists_needing_a_word

def store_words(todays_words, day):

    for list_id, word_item in todays_words.items():
        if not word_item:
            continue  # an empty list
        date = day.isoformat()
        word_body = word_item['word']
        # TODO: move removing 'WORD#' on word_id into the list_word_service
        word_body['Word id'] = word_item['word_id'].split('#')[1]

        try:
            table.put_item(
                Item={
                    'PK': 'LIST#' + list_id,
                    'SK': 'DATESENT#' + date,
                    'Word': word_body,
                    'GSI1PK': 'DATESENT#' + date,
                    'GSI1SK': 'LIST#' + list_id
                },
                ConditionExpression='attribute_not_exists(PK)'
            )
            print('stored word: ', date, word_body)
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            print('word already set: ', date, list_id)
        except Exception as e:
            print('Error: Failed to store todays word: ', word_body)
            print(e)
