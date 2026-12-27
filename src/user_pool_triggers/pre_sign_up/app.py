import json
import os
import time

import signup_check


def lambda_handler(event, context):

    # Bots are refused here, before the account exists and before any email is
    # sent. See signup_check. SIGNUP_CHECK is 'enforce' or 'log': 'log' only counts
    # them, for while the live site doesn't send a token yet.
    metadata = (event.get('request') or {}).get('clientMetadata') or {}
    if not signup_check.valid_token(metadata.get(signup_check.METADATA_KEY)):
        enforce = os.environ.get('SIGNUP_CHECK') == 'enforce'
        count_blocked(enforce)
        if enforce:
            raise Exception('Sign-up check failed.')

    response = event.get('response')
    response.update({
        'autoConfirmUser': True
    })

    # Not print(event): it holds the new user's email address.
    return event


def count_blocked(enforced):
    """One log line CloudWatch turns into the SignUpsBlocked metric (embedded metric format)."""
    print(json.dumps({
        '_aws': {
            'Timestamp': int(time.time() * 1000),
            'CloudWatchMetrics': [{
                'Namespace': 'Haohaotiantian',
                'Dimensions': [['Stage']],
                'Metrics': [{'Name': 'SignUpsBlocked', 'Unit': 'Count'}],
            }],
        },
        'Stage': os.environ.get('STAGE', ''),
        'SignUpsBlocked': 1,
        'enforced': enforced,
    }))
