import json
import datetime
import practice_service
import user_service
import review_word_service
from dataclasses import asdict
from models import User, Subscription, Quiz, Sentence
from datetime import datetime, timedelta

# For a given user (requires sign-in), return their metadata, subscribed lists, and the past two weeks of quizzes and sentences
def lambda_handler(event, context):
    # print('event', event)
    cognito_id = event['requestContext']['authorizer']['claims']['sub']
    # print('user id',cognito_id)
    date_range = 10
    
    user_data = user_service.get_single_user_with_activity(cognito_id, date_range)
    # print('user activity: ', user_data)

    # Create array of dates since date_range
    today = practice_service.local_day(practice_service.pick_zone(practice_service.query_zone(event), user_data.time_zone))
    dates = []
    for i in range(date_range):
        dates.append(today - timedelta(days=i))
    # print('dates: ', dates)

    # Query for recent words for each list the user is subscribed to
    user_recent_words = []
    for list in user_data.subscriptions:
       recent_words_for_list = review_word_service.get_review_words(list.list_id, date_range, today=today)
    #    print('recent words for list: ', recent_words_for_list)
       for word in recent_words_for_list[list.list_id]:
           user_recent_words.append(word)
    # print('user recent words: ', user_recent_words)

    # Loop through dates, then loop through words, sentences, quizzes
    # Add words and sentence
    user_activity = {}
    for date in dates:
        date_key = date.strftime('%Y-%m-%d')
        user_activity[date_key] = {}
        user_activity[date_key]['review_words'] = []
        for word in user_recent_words:
            if word['date_sent'] != date_key:
                continue
            # Copy so the sentence is attached to this date's entry only, not to the
            # shared word from user_recent_words
            word_entry = dict(word)
            for sentence in user_data.sentences:
                if sentence.date_created == date_key and sentence.word.word_id == word['word']['word_id']:
                    word_entry['sentence'] = asdict(sentence)
            # Handwriting practice: true once the word's characters were practised.
            word_entry['written'] = any(
                w.date_created == date_key and w.word_id == word['word']['word_id'] and w.list_id == word.get('list_id')
                for w in (user_data.writings or [])
            )
            user_activity[date_key]['review_words'].append(word_entry)
        for quiz in user_data.quizzes:
            if quiz.date_created == date_key:
                user_activity[date_key]['quiz'] = asdict(quiz)
    print('user activity: ', user_activity)
    
    user_data_dict = asdict(user_data)
    # print('user data dict: ', user_data_dict)
    user_data_dict['activity'] = user_activity
    # Remove quizzes and sentences from user_data_dict
    user_data_dict.pop('quizzes')
    user_data_dict.pop('sentences')
    user_data_dict.pop('writings', None)

    print('user: ', user_data_dict)
    return {
        'statusCode': 200,
        'headers': {
            'Access-Control-Allow-Methods': 'GET,OPTIONS',
            'Access-Control-Allow-Origin': '*',
        },
        'body': json.dumps(user_data_dict)
    }