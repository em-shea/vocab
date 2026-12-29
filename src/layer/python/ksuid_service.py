import uuid
from datetime import datetime, timezone

# uuid1 counts 100 ns steps from 1582-10-15; this is 1970-01-01 on that clock.
UUID_EPOCH = 0x01b21dd213814000

def uuid6(*args, **kwargs):
    uh = uuid.uuid1(*args, **kwargs).hex
    tlo1 = uh[:5]
    tlo2 = uh[5:8]
    tmid = uh[8:12]
    thig = uh[13:16]
    rest = uh[16:]
    uh6 = thig + tmid + tlo1 + '6' + tlo2 + rest
    return uuid.UUID(hex=uh6)

def generate_ksuid():
    x = uuid6()
    return x

def created_at(ksuid):
    """When an id from generate_ksuid was made, as '2026-12-29T20:00:05Z', or None
    for an id of another kind. uuid6 above keeps uuid1's clock, highest digits first."""
    try:
        value = uuid.UUID(str(ksuid)).hex
        if value[12] != '6':
            return None
        seconds = (int(value[:12] + value[13:16], 16) - UUID_EPOCH) / 10**7
        return datetime.fromtimestamp(seconds, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    except (ValueError, OverflowError, OSError):
        return None
