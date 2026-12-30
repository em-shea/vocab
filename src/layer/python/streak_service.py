"""Daily streak, worked out from the user's dated activity items (read-only).

Basic rules before heroes launch (Emily, 2026-11-24):
- A day counts when the user does at least one thing: saves a quiz, writes a
  sentence or practices stroke order. Days are the learner's own calendar days
  (Emily, 2026-12-29; practice_service). Before that they were UTC dates, and
  those stay as they were.
- Each extra thing done on a day, beyond the first, banks one buffer day, up
  to BUFFER_MAX.
- A missed day spends one buffer day and the streak carries on. The saved day
  counts towards the streak, so the number matches the unbroken run of red
  seals in the email and on the site (Emily, 2026-11-29; until then saved days
  kept the streak alive without adding to it). A missed day with no buffer ends
  the streak.
- One missed day between two in different time zones costs nothing: flying east
  over the date line skips a date. It also covers the move from UTC days.
- Today with nothing done yet is still open, so it doesn't break the streak.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from practice_service import DAY_PREFIX

BUFFER_MAX = 3
RECENT_DAYS = 7
MARKERS = ('#QUIZ#', '#SENTENCE#', '#WRITING#')


def action_day(item):
    """The UTC day the user did it. Sentences can be filed under an earlier
    word's date, so 'Date written' wins when it is there."""
    written = str(item.get('Date written') or '')[:10]
    if len(written) == 10:
        return written
    parts = item.get('SK', '').split('#')
    return parts[1][:10] if len(parts) > 1 else ''


def practice_day(item):
    """The learner's own day for a practice item. Items from before 2026-12-29 have
    only a UTC day (practice_service)."""
    return str(item.get('Practice day') or '') or action_day(item)


def _done(items):
    """{day: keys of what was done}, {day: time zones it was done in}."""
    done, zones = defaultdict(set), defaultdict(set)
    for item in items:
        sk = item.get('SK', '')
        if sk.startswith(DAY_PREFIX):
            day = sk[len(DAY_PREFIX):]
            done[day] |= set(item.get('Done') or ())
            zones[day] |= set(item.get('Time zones') or ())
            continue
        if not any(m in sk for m in MARKERS):
            continue
        if '#SENTENCE#' in sk and not str(item.get('Sentence', '')).strip():
            continue
        day = practice_day(item)
        if day:
            # The same key as in the day's own item, so nothing counts twice.
            done[day].add(sk)
            zones[day].add(item.get('Time zone') or 'UTC')
    return done, zones


def actions_per_day(items):
    return Counter({day: len(keys) for day, keys in _done(items)[0].items() if keys})


def current_day(days, today):
    """Today, or tomorrow's date if practice is already saved under it: someone who
    flew west over the date line has done a day that hasn't come round here yet."""
    tomorrow = today + timedelta(days=1)
    return tomorrow if tomorrow.isoformat() in days else today


def get_streak(items, today=None, zone=None):
    """`today` is the learner's date and `zone` where they are now."""
    today = today or datetime.now(timezone.utc).date()
    done, zones = _done(items)
    counts = {day: len(keys) for day, keys in done.items() if keys}
    today = current_day(counts, today)
    days = sorted(d for d in counts if d <= today.isoformat())

    def changed_zone(day):
        """One day missed between two that were in different time zones."""
        before, after = ((day + timedelta(days=n)).isoformat() for n in (-1, 1))
        there = zones.get(after) if counts.get(after) else ({zone} if zone and after == today.isoformat() else None)
        return bool(counts.get(before) and there and zones[before] != there)

    status = {}
    current = best = buffer = 0
    if days:
        day = date.fromisoformat(days[0])
        while day <= today:
            key = day.isoformat()
            n = counts.get(key, 0)
            if n:
                current += 1
                buffer = min(BUFFER_MAX, buffer + n - 1)
                status[key] = 'done'
            elif day == today:
                status[key] = 'open'
            elif current and changed_zone(day):
                current += 1  # costs no buffer day
                status[key] = 'saved'
            elif current and buffer:
                buffer -= 1
                current += 1
                status[key] = 'saved'
            else:
                current = buffer = 0
                status[key] = 'missed'
            best = max(best, current)
            day += timedelta(days=1)

    recent = []
    for back in range(RECENT_DAYS - 1, -1, -1):
        key = (today - timedelta(days=back)).isoformat()
        recent.append({
            'date': key,
            'actions': counts.get(key, 0),
            'status': status.get(key, 'open' if back == 0 else 'missed'),
        })

    return {
        'current': current,
        'best': best,
        'buffer': buffer,
        'buffer_max': BUFFER_MAX,
        'today': today.isoformat(),
        'today_done': counts.get(today.isoformat(), 0) > 0,
        'recent': recent,
    }
