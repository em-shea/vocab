import os
import re
import jwt
import hmac
import boto3
from botocore.exceptions import ClientError

cognito_client = boto3.client('cognito-idp', region_name=os.environ['AWS_REGION'])
table = boto3.resource('dynamodb', region_name=os.environ['AWS_REGION']).Table(os.environ['TABLE_NAME'])

def lambda_handler(event, context):

    response = event.get('response')
    request = event.get('request')
    session = request.get('session')

    expectedAnswer = request.get('privateChallengeParameters').get('answer')
    challengeAnswer = request.get('challengeAnswer')
    user_name = event.get('userName')

    if is_answer_valid(expectedAnswer, challengeAnswer, user_name):
        user_pool_id = event.get('userPoolId')

        attribute_update_response = cognito_client.admin_update_user_attributes(
            UserPoolId=user_pool_id,
            Username=user_name,
            UserAttributes=[
                {
                    'Name': 'email_verified',
                    'Value': 'true'
                }
            ]
        )
        mark_email_confirmed(user_name)
        response.update({
            'answerCorrect': True
        })
    else:
        response.update({
            'answerCorrect': False
        })

    # Never print(event): it carries the sign-in token and code (privateChallengeParameters,
    # challengeMetadata, challengeAnswer), which would let anyone who can read the logs
    # sign in as this user for the next 10 minutes.
    print({'trigger': event.get('triggerSource'), 'user': event.get('userName'),
            'answerCorrect': event.get('response', {}).get('answerCorrect')})
    return event

def mark_email_confirmed(user_name):
    """Records that the address is the learner's own (models.User.email_confirmed),
    so the daily email can start. Only updates an existing user record: a brand new
    learner may sign in before their record is created, and set_last_login covers
    that case. Never fails the sign-in."""
    try:
        table.update_item(
            Key={'PK': 'USER#' + user_name, 'SK': 'USER#' + user_name},
            UpdateExpression='set #c = :t',
            ConditionExpression='attribute_exists(PK)',
            ExpressionAttributeNames={'#c': 'Email confirmed'},
            ExpressionAttributeValues={':t': True},
        )
    except ClientError as e:
        if e.response['Error']['Code'] != 'ConditionalCheckFailedException':
            print(f"Error: Failed to mark email confirmed - user {user_name}: {e}")
    except Exception as e:
        print(f"Error: Failed to mark email confirmed - user {user_name}: {e}")

def is_answer_valid(expected_answer, challenge_answer, user_name):

    if not expected_answer or not challenge_answer:
        return False

    challenge_answer = str(challenge_answer).strip()

    # The 6-digit code typed by hand. It is read from the signed token issued
    # for *this* challenge session, so decoding that token also enforces the
    # expiry and the username, exactly as for the link.
    if re.fullmatch(r'\d{6}', challenge_answer):
        claims = decode_code(expected_answer, user_name)
        if not claims or not claims.get('c'):
            return False
        return hmac.compare_digest(str(claims['c']), challenge_answer)

    # Binds the answer to the code issued for *this* challenge session.
    # Constant-time compare because this is a secret comparison.
    if not hmac.compare_digest(str(expected_answer), challenge_answer):
        return False

    # The comparison above treats the code as an opaque string, so on its own it
    # would happily accept an expired code. Decode it so the exp claim set by
    # create_auth_challenge is actually enforced.
    return decode_code(challenge_answer, user_name) is not None

def decode_code(code, user_name):
    """The claims of a sign-in token signed by create_auth_challenge for this
    user and not yet expired, or None."""
    try:
        claims = jwt.decode(code, os.environ['OTP_SECRET_KEY'], algorithms=["HS256"])
    except jwt.InvalidTokenError as e:
        print('Rejected sign-in code: ', e)
        return None

    # A validly signed code issued for a different user must not sign this one in.
    if claims.get('u') != user_name:
        print('Rejected sign-in code: username does not match the code')
        return None

    return claims
