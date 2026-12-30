import os
import boto3

import api_response
import user_service
import vocab_list_service
import practice_service
import progress_service
import streak_service
import public_profile_service
import heroes_service

table = boto3.resource('dynamodb', region_name=os.environ['AWS_REGION']).Table(os.environ['TABLE_NAME'])


# GET /progress: for each of the signed-in user's lists, how many words it has,
# how many the user has been sent, and how many they are proficient in (rule in
# progress_service.PROFICIENT), the daily streak (streak_service), and the badges
# the user has earned (public_profile_service.badges; the profile's first-steps
# checklist ticks off from these). Read-only.
def lambda_handler(event, context):
    cognito_id = event['requestContext']['authorizer']['claims']['sub']
    try:
        user = user_service.get_single_user(cognito_id)
        zone = practice_service.pick_zone(practice_service.query_zone(event), user.time_zone)
        today = practice_service.local_day(zone)
        items = progress_service.activity_items(table, cognito_id)
        rows = progress_service.get_progress(table, cognito_id, user.subscriptions or [], items, today)
        streak = streak_service.get_streak(items, today, zone)
        names = {l['list_id']: l.get('list_name', '') for l in vocab_list_service.get_vocab_lists_for_user(cognito_id)}
    except Exception as e:
        print(f"Error: failed to work out progress for {cognito_id}")
        print(e)
        return api_response.response(502, "Failed to retrieve progress.")

    for row in rows:
        row['list_name'] = names.get(row['list_id'], '')
    return api_response.response(200, "Successfully retrieved progress.", {
        "lists": rows,
        "proficient_rule": progress_service.PROFICIENT,
        "streak": streak,
        "badges": public_profile_service.badges({'Founding tester': user.founding_tester, 'Public handle': user.public_handle}, items, streak['best'],
                                               heroes_service.opened_or_zero(table, cognito_id)),
    })
