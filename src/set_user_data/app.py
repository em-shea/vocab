import os
import json
import boto3
from boto3.dynamodb.conditions import Key

import practice_service
import public_profile_service

table = boto3.resource('dynamodb', region_name=os.environ['AWS_REGION']).Table(os.environ['TABLE_NAME'])

# For a given user (requires sign-in), update user metadata
def lambda_handler(event, context):

    cognito_user_id = event['requestContext']['authorizer']['claims']['sub']
    print('user id',cognito_user_id)

    body = json.loads(event["body"])

    error_message = {
        'statusCode': 502,
        'headers': {
            'Access-Control-Allow-Methods': 'POST,OPTIONS',
            'Access-Control-Allow-Origin': '*',
        },
        'body': '{"success" : false}'
    }

    try:
        updated = update_user_data(cognito_user_id, body)
    except NothingToUpdate:
        print(f"No recognised fields to update - {cognito_user_id}.")
        return {
            'statusCode': 400,
            'headers': {
                'Access-Control-Allow-Methods': 'POST,OPTIONS',
                'Access-Control-Allow-Origin': '*',
            },
            'body': '{"success" : false, "message" : "No recognised fields to update."}'
        }
    except Exception as e:
        print(f"Error: Failed to update user data - {cognito_user_id}.")
        print(e)
        return error_message

    # A new profile name shows on the leaderboard at once (2026-12-10).
    if 'user_alias' in body:
        try:
            public_profile_service.update_my_row(table, cognito_user_id)
        except Exception as e:
            print(f"Warning: leaderboard row not updated - {cognito_user_id}.")
            print(e)

    return {
            'statusCode': 200,
            'headers': {
                'Access-Control-Allow-Methods': 'POST,OPTIONS',
                'Access-Control-Allow-Origin': '*',
            },
            'body': '{"success" : true}'
        }

class NothingToUpdate(Exception):
    """Raised when a request carries no field this endpoint knows how to set."""


# Request field -> DynamoDB attribute. Anything not listed here is ignored, so a
# caller cannot write arbitrary attributes onto a user record.
UPDATABLE_FIELDS = {
    'user_alias': 'User alias',
    'user_alias_pinyin': 'User alias pinyin',
    'user_alias_emoji': 'User alias emoji',
    'character_set_preference': 'Character set preference',
    'language_preference': 'Language preference',
    'feature_updates': 'Feature updates',
    'daily_email': 'Daily email',
    'quiz_settings': 'Quiz settings',
    'time_zone': 'Time zone',
}

# Guard against a typo or a bad client writing something unexpected.
ALLOWED_VALUES = {
    'character_set_preference': {'simplified', 'traditional'},
    'language_preference': {'en', 'cn'},
}
# Fields that must be true or false (not 1, 0 or a string).
BOOLEAN_FIELDS = {'feature_updates', 'daily_email'}

# The quiz page's choices (vocab-frontend-vue: v2/src/lib/quiz.js, RANGES and LENGTHS).
QUIZ_RANGES = {7, 14, 30}
QUIZ_LENGTHS = {5, 10, 20}


def valid_quiz_settings(value):
    """All four settings, each one the quiz page offers, and nothing else."""
    if not isinstance(value, dict) or set(value) != {'list_id', 'date_range', 'question_quantity', 'writing'}:
        return False
    return (
        isinstance(value['list_id'], str) and 0 < len(value['list_id']) <= 64
        and type(value['date_range']) is int and value['date_range'] in QUIZ_RANGES
        and type(value['question_quantity']) is int and value['question_quantity'] in QUIZ_LENGTHS
        and isinstance(value['writing'], bool)
    )


def update_user_data(cognito_user_id, body):
    """Update whichever known fields the request carries.

    Previously this required all four fields on every call and raised KeyError
    otherwise, so it could only ever be used by the full profile form. The
    preferences switch sends language and character set alone, so the update is
    now built from whatever is present.
    """
    names, values, assignments = {}, {}, []

    for i, (field, attribute) in enumerate(UPDATABLE_FIELDS.items()):
        if field not in body:
            continue
        value = body[field]
        if field in BOOLEAN_FIELDS and not isinstance(value, bool):
            print(f"Ignoring {field}: {value!r} is not true or false.")
            continue
        if field == 'quiz_settings' and not valid_quiz_settings(value):
            print(f"Ignoring {field}: not settings the quiz page offers.")
            continue
        if field == 'time_zone' and not practice_service.valid_zone(value):
            print(f"Ignoring {field}: not a time zone.")
            continue
        allowed = ALLOWED_VALUES.get(field)
        if allowed and value not in allowed:
            print(f"Ignoring {field}: {value!r} is not one of {sorted(allowed)}.")
            continue
        names[f'#f{i}'] = attribute
        values[f':v{i}'] = value
        assignments.append(f'#f{i} = :v{i}')

    if not assignments:
        raise NothingToUpdate()

    return table.update_item(
        Key={
            'PK': "USER#" + cognito_user_id,
            'SK': "USER#" + cognito_user_id
        },
        UpdateExpression='set ' + ', '.join(assignments),
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
        ReturnValues="UPDATED_NEW"
    )