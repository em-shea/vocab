import os
import json
import random
import boto3

import practice_service
import vocab_list_service

import sys
sys.path.append('../tests/')

table = boto3.resource('dynamodb', region_name=os.environ['AWS_REGION']).Table(os.environ['TABLE_NAME'])

# Subscription writes shared by the two entry points:
#
#   POST /set_subs      - public, sign-up only. Creates a user that does not yet
#                         exist and gives it its initial subscriptions. It cannot
#                         touch an existing user, because the caller's identity
#                         arrives in the request body and is unverifiable.
#   POST /subscriptions - Cognito-authorized. Changes an existing user's
#                         subscriptions, taking the identity from the verified
#                         token claims rather than the body.


# Every new user starts with a profile name picked at random from the same 101
# names the profile settings offer; they can change it there (Emily, 2026-12-10).
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'profile_names.json'), encoding='utf-8') as _fh:
    PROFILE_NAMES = json.load(_fh)


def random_profile_name():
    """{'character', 'pinyin'} for a new user's starting profile name."""
    return random.choice(PROFILE_NAMES)


class UserAlreadyExists(Exception):
    """Raised when sign-up is attempted for a user that already exists."""


def create_user(date, cognito_id, email_address, character_set_preference, time_zone=None):
    """Create a user, or raise UserAlreadyExists.

    The condition expression is what makes the public sign-up path safe: a caller
    supplying someone else's cognito_id cannot overwrite that user's record.
    """
    name = random_profile_name()
    try:
        return table.put_item(
            Item = {
                    'PK': "USER#" + cognito_id,
                    'SK': "USER#" + cognito_id,
                    'Email address': email_address,
                    'Date created': date,
                    'Last login': date,
                    # Set true when they first sign in with an emailed code (models.User.email_confirmed).
                    'Email confirmed': False,
                    'Character set preference': character_set_preference,
                    'User alias': name['character'],
                    'User alias pinyin': name['pinyin'],
                    'User alias emoji': "Not set",
                    'GSI1PK': "USER",
                    'GSI1SK': "USER#" + cognito_id,
                    # For the 9 am send, from the first day (delivery_service).
                    **({'Time zone': time_zone} if practice_service.valid_zone(time_zone) else {}),
                },
                ConditionExpression = "attribute_not_exists(PK)"
            )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        raise UserAlreadyExists(cognito_id)


def subscribe(date, cognito_id, subscription):

    # Creates the subscription, or re-subscribes an existing one. 'Date subscribed'
    # is kept from the first time (if_not_exists): saving the whole set of lists
    # from Manage lists used to reset it to today for every list, which would make
    # "words seen since you subscribed" (GET /progress) start over. Other fields
    # are set as before; nothing is removed.
    unique = subscription['list_id'] + "#" + subscription['character_set'].upper()
    response = table.update_item(
        Key={'PK': "USER#" + cognito_id, 'SK': "LIST#" + unique},
        UpdateExpression=(
            "SET #ln = :ln, #st = :st, #cs = :cs, GSI1PK = :g1pk, GSI1SK = :g1sk, "
            "#ds = if_not_exists(#ds, :date)"
        ),
        ExpressionAttributeNames={
            '#ln': 'List name', '#st': 'Status', '#cs': 'Character set', '#ds': 'Date subscribed',
        },
        ExpressionAttributeValues={
            ':ln': subscription['list_name'],
            ':st': 'subscribed',
            ':cs': subscription['character_set'],
            ':g1pk': "USER",
            ':g1sk': "USER#" + cognito_id + "#LIST#" + unique,
            ':date': date,
        },
    )

    return response


def unsubscribe(date, cognito_id, subscription):

    response = table.update_item(
        Key = {
            "PK": "USER#" + cognito_id,
            "SK": "LIST#" + subscription.list_id + "#" + subscription.character_set.upper()
        },
        UpdateExpression = "set #s = :status, #d = :date",
        ExpressionAttributeValues = {
            ":status": "unsubscribed",
            ":date": date
        },
        ExpressionAttributeNames = {
            "#s": "Status",
            "#d": "Date unsubscribed"
        },
        ReturnValues = "UPDATED_NEW"
        )

    return response


def readable_list_ids(cognito_id=None):
    """List ids this caller may subscribe to.

    Anonymous sign-up may only reach public lists. A signed-in user may also reach
    their own private lists. Without this check a caller could subscribe themselves
    to somebody else's private list and receive its words by email.
    """
    if cognito_id is None:
        lists = vocab_list_service.get_public_vocab_lists()
    else:
        lists = vocab_list_service.get_vocab_lists_for_user(cognito_id)
    return {l['list_id'] for l in lists}


def reject_unreadable_lists(subscriptions, cognito_id=None):
    """Return the ids in `subscriptions` the caller is not allowed to subscribe to."""
    allowed = readable_list_ids(cognito_id)
    return sorted({s['list_id'] for s in subscriptions} - allowed)


def reconcile_subscriptions(date, cognito_id, desired_subscriptions, existing_subscriptions):
    """Make the user's subscriptions match `desired_subscriptions` exactly.

    Subscribes everything desired (idempotent - PutItem overwrites), then
    unsubscribes anything currently subscribed that is not in the desired set.
    """
    desired_unique_ids = [
        s['list_id'] + "#" + s['character_set'].upper() for s in desired_subscriptions
    ]

    for subscription in desired_subscriptions:
        subscribe(date, cognito_id, subscription)

    for existing in existing_subscriptions:
        if existing.unique_list_id not in desired_unique_ids and existing.status == "subscribed":
            unsubscribe(date, cognito_id, existing)
