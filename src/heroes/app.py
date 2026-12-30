import os
import json
import boto3

import api_response
import heroes_service
import practice_service
import public_profile_service

table = boto3.resource('dynamodb', region_name=os.environ['AWS_REGION']).Table(os.environ['TABLE_NAME'])


# GET /heroes: the signed-in user's heroes, how many are waiting to be opened and
# the days toward the next one. {"enabled": false} while heroes are off for them.
# POST /heroes {"hero": "lin-chong"}: that hero has been revealed. Returns the same.
# Kept apart from GET /progress so a problem here can't break the profile.
def lambda_handler(event, context):
    cognito_id = event['requestContext']['authorizer']['claims']['sub']
    try:
        if event.get('httpMethod') == 'POST':
            try:
                hero = json.loads(event.get('body') or '{}').get('hero')
            except (AttributeError, ValueError):
                return api_response.response(400, "Body must be a JSON object.")
            if not hero or not isinstance(hero, str):
                return api_response.response(400, "Missing: hero.")
            if not heroes_service.open_hero(table, cognito_id, hero):
                return api_response.response(404, "This hero hasn't joined you yet.")
            try:
                public_profile_service.update_my_row(table, cognito_id)
            except Exception as e:  # the 15-minute rebuild catches up
                print(f"Warning: leaderboard row not updated - {cognito_id}.")
                print(e)
        return api_response.response(200, "Successfully retrieved heroes.", 
                                     heroes_service.sync(table, cognito_id, zone=practice_service.query_zone(event)))
    except Exception as e:
        print(f"Error: failed to work out heroes for {cognito_id}")
        print(e)
        return api_response.response(502, "Failed to retrieve heroes.")
