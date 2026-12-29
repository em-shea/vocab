import os
import json
import boto3
import datetime
from boto3.dynamodb.conditions import Key

import api_response
import heroes_service
import practice_service
import public_profile_service
import ksuid_service

table = boto3.resource('dynamodb', region_name=os.environ['AWS_REGION']).Table(os.environ['TABLE_NAME'])

# Put a quiz results record
def lambda_handler(event, context):
    cognito_id = event['requestContext']['authorizer']['claims']['sub']
    body = json.loads(event["body"])

    # Simple date format so that only one quiz result is saved per day
    # date = str(datetime.datetime.now().isoformat())
    date = datetime.datetime.now().strftime('%Y-%m-%d')

    body["quiz_id"] = generate_quiz_id()

    try:
        zone = put_quiz_result(cognito_id, body, date)
    except Exception as e:
        print(f"Error: Failed to put quiz result - {body}")
        print(e)
        return api_response.response(502, f"Failed to put quiz results record.")

    _update_leaderboard_row(cognito_id)
    heroes_service.sync_after_practice(table, cognito_id, zone)
    return api_response.response(200, f"Successfully put quiz results record.")

def generate_quiz_id():
    quiz_id = str(ksuid_service.generate_ksuid())
    return quiz_id

def put_quiz_result(cognito_id, body, date):

    # Convert percentage floats to decimals
    data = {
                'PK': "USER#" + cognito_id,
                'SK': "DATE#" + date + "#QUIZ#" + body['quiz_id'],
                'Quiz id': body['quiz_id'],
                'Quiz data': body['quiz_data'],
                'Date created': date,
                'Saved at': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                'List id': body['list_id'],
                'Character set': body['character_set'],
                'Question quantity': body['question_quantity'],
                'Correct answers': body['correct_answers'],
                'GSI1PK': "DATE#" + date,
                'GSI1SK': "QUIZ#" + body['quiz_id']
            }

    # date is the UTC day; the learner's own day is added here.
    return practice_service.save(table, data, body.get('time_zone'))


def _update_leaderboard_row(cognito_id):
    """Show this person's new ranking at once (2026-12-10). Never fails the save."""
    try:
        public_profile_service.update_my_row(table, cognito_id)
    except Exception as e:
        print(f"Warning: leaderboard row not updated - {cognito_id}.")
        print(e)
