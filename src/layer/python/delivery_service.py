"""Who gets the day's word now, by email or push (Emily, 2026-12-29).

SendDailyEmail and SendDailyPush run every 15 minutes, because some time zones are
30 or 45 minutes off the hour. Each run sends to people whose own clock is between
SEND_HOUR and GIVE_UP_HOUR and who haven't had that date's word yet, so someone a
failed run missed is picked up by the next one.

A send is claimed in the idempotency table before it goes, one item per person,
date and channel, so overlapping runs or a flight west can't send it twice.
Nothing is written to the user records.
"""
import time

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import practice_service

SEND_HOUR = 9
GIVE_UP_HOUR = 12
# For people who have never opened the app since it began noting time zones.
DEFAULT_ZONE = 'America/New_York'
KEEP_CLAIMS_SECONDS = 30 * 24 * 60 * 60


def due_day(user, now=None):
    """The date (theirs) whose word this person should get now, or None."""
    zone = practice_service.pick_zone(getattr(user, 'time_zone', None), DEFAULT_ZONE)
    local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(zone))
    return local.date() if SEND_HOUR <= local.hour < GIVE_UP_HOUR else None


def _key(user, day, consumer):
    return {'IdempotencyKey': f'{user.user_id}#{day.isoformat()}', 'Consumer': consumer}


def was_sent(idempotency_table, user, day, consumer):
    return 'Item' in idempotency_table.get_item(Key=_key(user, day, consumer), ConsistentRead=True)


def claim(idempotency_table, user, day, consumer):
    """True if this run may send; False if another already has."""
    try:
        idempotency_table.put_item(
            Item={**_key(user, day, consumer), 'Date': datetime.now(timezone.utc).isoformat(),
                  'ExpiresAt': int(time.time()) + KEEP_CLAIMS_SECONDS},
            ConditionExpression='attribute_not_exists(IdempotencyKey)')
        return True
    except idempotency_table.meta.client.exceptions.ConditionalCheckFailedException:
        return False


def release(idempotency_table, user, day, consumer):
    """Give a claim back when nothing was sent, so the next run tries again."""
    idempotency_table.delete_item(Key=_key(user, day, consumer))
