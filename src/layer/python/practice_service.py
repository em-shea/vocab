"""Saving practice under the learner's own calendar day (Emily, 2026-12-29).

There are two kinds of day. A word's day is the date it was sent, the same for
everyone (UTC); quizzes, sentences and stroke order practice keep it in their
keys. A practice day is the date where the learner was when they practiced: the
streak, heroes and the leaderboard count those.

The practice day is worked out here from the server's clock and the zone the app
sends, saved, and never worked out again, so traveling can't change the past.
It is kept in two places:
- on the practice item, as 'Practice day' and 'Time zone'
- on one item per learner and day, SK DAY#<date>, with 'Done' (a set of the keys
  of what was practiced) and 'Time zones'. Practicing the same word again
  replaces its practice item; this keeps the earlier day.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

UTC = 'UTC'
DAY_PREFIX = 'DAY#'


def valid_zone(name):
    """True for a zone name we can use, such as 'Europe/London'."""
    if not isinstance(name, str) or not 0 < len(name) <= 64:
        return False
    try:
        ZoneInfo(name)
        return True
    except Exception:  # unknown, malformed, or a folder of zones ('America')
        return False


def pick_zone(*names):
    """The first usable name, else UTC."""
    return next((n for n in names if valid_zone(n)), UTC)


def local_day(zone, now=None):
    """The date in this zone now."""
    return (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(pick_zone(zone))).date()


def query_zone(event):
    """The zone the app sent with a GET request, if any."""
    return (event.get('queryStringParameters') or {}).get('tz')


def _stored_zone(table, pk):
    return (table.get_item(Key={'PK': pk, 'SK': pk}).get('Item') or {}).get('Time zone')


def save(table, item, zone=None, counts=True, now=None):
    """Put a practice item, stamped with the learner's day. `zone` is what the app
    sent; without it (an older app), the account's, else UTC. `counts` is False for
    something that isn't practice, such as an empty sentence. Returns the zone."""
    zone = zone if valid_zone(zone) else pick_zone(_stored_zone(table, item['PK']))
    day = local_day(zone, now).isoformat()
    response = table.put_item(Item={**item, 'Practice day': day, 'Time zone': zone}, ReturnValues='ALL_OLD')

    replaced = response.get('Attributes')
    if replaced and not replaced.get('Practice day'):
        # From before practice days: keep its day, which this save just replaced.
        import streak_service
        if streak_service.actions_per_day([replaced]):
            _add(table, item, streak_service.action_day(replaced), UTC)
    if counts:
        _add(table, item, day, zone)
    return zone


def _add(table, item, day, zone):
    """Never fails the save: the practice item itself has the day too."""
    try:
        table.update_item(
            Key={'PK': item['PK'], 'SK': DAY_PREFIX + day},
            UpdateExpression='ADD #d :d, #z :z',
            ExpressionAttributeNames={'#d': 'Done', '#z': 'Time zones'},
            ExpressionAttributeValues={':d': {item['SK']}, ':z': {zone}},
        )
    except Exception as e:
        print(f"Warning: practice day not updated - {item['PK']} {day}.")
        print(e)
