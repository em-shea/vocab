"""Practice counts on the learner's own calendar day (practice_service, Emily, 2026-12-29)."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest
from boto3.dynamodb.conditions import Key

import heroes_service
import practice_service
import public_profile_service
import user_service
from practice_service import local_day, pick_zone, valid_zone
from progress_service import activity_items
from set_user_data.app import NothingToUpdate, update_user_data
from streak_service import actions_per_day, get_streak

PK = 'USER#u1'
LA, LONDON, SYDNEY, TOKYO = 'America/Los_Angeles', 'Europe/London', 'Australia/Sydney', 'Asia/Tokyo'


def utc(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def practice(table, when, zone, id=None, filed=None):
    """One stroke order practice saved at a UTC moment."""
    now = utc(when)
    filed = filed or when[:10]
    practice_service.save(table, {'PK': PK, 'SK': f'DATE#{filed}#WRITING#L1#{id or when}',
                                  'Date written': now.isoformat()}, zone, now=now)


def legacy(table, day, id='old'):
    table.put_item(Item={'PK': PK, 'SK': f'DATE#{day}#WRITING#L1#{id}', 'Date written': f'{day}T12:00:00+00:00'})


def streak(table, when, zone):
    return get_streak(activity_items(table, 'u1'), local_day(zone, utc(when)), zone)


def statuses(s, n):
    return [d['status'] for d in s['recent'][-n:]]


@pytest.fixture
def table(dynamodb_table):
    dynamodb_table.put_item(Item={'PK': PK, 'SK': PK, 'Email address': 'a@b.com', 'GSI1PK': 'USER', 'GSI1SK': PK})
    return dynamodb_table


def test_the_day_is_the_one_where_the_learner_is():
    assert local_day(LA, utc('2026-12-30T07:30')) == date(2026, 12, 29)   # 11:30 pm on the 29th
    assert local_day(TOKYO, utc('2026-12-29T22:00')) == date(2026, 12, 30)  # 7 am on the 30th
    assert local_day(LONDON, utc('2026-07-01T23:30')) == date(2026, 7, 2)   # summer time


def test_nights_the_clocks_change():
    # London, 25 October 2026 has 25 hours; 28 March 2027 has 23.
    assert local_day(LONDON, utc('2026-10-24T23:30')) == date(2026, 10, 25)
    assert local_day(LONDON, utc('2026-10-25T23:30')) == date(2026, 10, 25)
    assert local_day(LONDON, utc('2027-03-28T22:30')) == date(2027, 3, 28)
    assert local_day(LONDON, utc('2027-03-28T23:30')) == date(2027, 3, 29)


def test_unknown_zones_fall_back():
    for bad in (None, '', 'Mars/Base', 'America', '../../etc/passwd', '/etc/localtime', 5, 'x' * 100, '+05:30'):
        assert not valid_zone(bad), bad
    assert pick_zone('Mars/Base', TOKYO) == TOKYO
    assert pick_zone(None, None) == 'UTC'


def test_evenings_in_california_are_their_own_days(table):
    for when in ('2026-12-28T07:30', '2026-12-28T23:00', '2026-12-30T07:30'):  # 27th 11:30 pm, 28th 3 pm, 29th 11:30 pm
        practice(table, when, LA)
    s = streak(table, '2026-12-30T07:45', LA)
    assert (s['current'], s['today'], s['today_done']) == (3, '2026-12-29', True)


def test_practicing_the_same_word_again_keeps_the_earlier_day(table):
    practice(table, '2026-12-28T10:00', LONDON, id='w1', filed='2026-12-28')
    practice(table, '2026-12-29T10:00', LONDON, id='w1', filed='2026-12-28')
    assert streak(table, '2026-12-29T11:00', LONDON)['current'] == 2


def test_replacing_practice_from_before_the_switch_keeps_its_day(table):
    legacy(table, '2026-12-28', 'w1')
    practice(table, '2026-12-29T10:00', LONDON, id='w1', filed='2026-12-28')
    assert actions_per_day(activity_items(table, 'u1')) == {'2026-12-28': 1, '2026-12-29': 1}


def test_saving_the_same_thing_twice_in_a_day_counts_once(table):
    for when in ('2026-12-29T10:00', '2026-12-29T11:00'):
        practice(table, when, LONDON, id='w1', filed='2026-12-29')
    assert actions_per_day(activity_items(table, 'u1')) == {'2026-12-29': 1}


def test_flying_west_counts_one_long_day_once(table):
    practice(table, '2026-12-29T09:00', LONDON)
    practice(table, '2026-12-30T01:00', 'America/New_York')  # 8 pm, still the 29th
    s = streak(table, '2026-12-30T01:30', 'America/New_York')
    assert (s['current'], s['today']) == (1, '2026-12-29')


def test_flying_east_over_the_date_line_costs_no_buffer_day(table):
    practice(table, '2026-12-28T05:00', LA)  # the 27th
    practice(table, '2026-12-29T05:00', LA)  # the 28th, then a night flight
    # Landed on the 30th and not practiced yet: the 29th never happened.
    s = streak(table, '2026-12-29T22:00', SYDNEY)
    assert (s['today'], s['current'], s['buffer'], statuses(s, 3)) == ('2026-12-30', 3, 0, ['done', 'saved', 'open'])
    practice(table, '2026-12-29T23:00', SYDNEY)
    s = streak(table, '2026-12-29T23:30', SYDNEY)
    assert (s['current'], s['buffer'], statuses(s, 3)) == (4, 0, ['done', 'saved', 'done'])


def test_two_missed_days_are_not_covered_by_a_flight(table):
    practice(table, '2026-12-27T05:00', LA)  # the 26th
    practice(table, '2026-12-29T23:00', SYDNEY)  # the 30th
    assert streak(table, '2026-12-29T23:30', SYDNEY)['current'] == 1


def test_a_missed_day_at_home_still_breaks_the_streak(table):
    practice(table, '2026-12-27T10:00', LONDON)
    practice(table, '2026-12-29T10:00', LONDON)
    assert streak(table, '2026-12-29T11:00', LONDON)['current'] == 1


def test_flying_west_over_the_date_line_keeps_the_day_already_done(table):
    practice(table, '2026-12-28T23:00', SYDNEY)  # the 29th
    practice(table, '2026-12-29T23:00', SYDNEY)  # the 30th
    s = streak(table, '2026-12-30T06:00', LA)  # the 29th again
    assert (s['current'], s['today_done']) == (2, True)


def test_the_move_from_utc_days_breaks_no_streak(table):
    # 8 am in Tokyo was the day before in UTC.
    legacy(table, '2026-12-27')
    legacy(table, '2026-12-28', 'b')  # 8 am on the 29th in Tokyo
    practice(table, '2026-12-29T23:00', TOKYO)  # 8 am on the 30th
    s = streak(table, '2026-12-29T23:30', TOKYO)
    assert (s['current'], s['buffer']) == (4, 0)


def test_heroes_count_the_learners_days(table, monkeypatch):
    monkeypatch.setenv('HEROES_FROM', '2026-12-26')
    # Two UTC days, one evening in California: the 28th.
    for when in ('2026-12-28T23:00', '2026-12-29T07:30'):
        practice(table, when, LA)
    r = heroes_service.sync(table, 'u1', date(2026, 12, 28))
    assert (r['next']['days'], r['practiced_today']) == (1, True)
    assert heroes_service.sync(table, 'u1', date(2026, 12, 29))['practiced_today'] is False


def test_the_leaderboard_week_uses_the_learners_days(table):
    practice(table, '2026-12-28T05:00', LA)  # Sunday evening there, Monday in UTC
    items = activity_items(table, 'u1')
    monday = date(2026, 12, 28)
    assert public_profile_service.week_activity(items, monday)['active_days'] == 0
    assert public_profile_service.week_activity(items, date(2026, 12, 27), date(2026, 12, 21))['active_days'] == 1


def test_an_older_app_sends_no_zone_so_the_accounts_is_used(table):
    update_user_data('u1', {'time_zone': LA})
    practice(table, '2026-12-30T07:30', None)
    assert actions_per_day(activity_items(table, 'u1')) == {'2026-12-29': 1}
    with pytest.raises(NothingToUpdate):
        update_user_data('u1', {'time_zone': 'Mars/Base'})


def test_practice_days_do_not_disturb_the_user_record(table):
    update_user_data('u1', {'time_zone': LA})
    practice(table, '2026-12-29T10:00', LA)
    items = table.query(KeyConditionExpression=Key('PK').eq(PK))['Items']
    user = user_service._format_user_data(items)
    assert (user.time_zone, len(user.writings)) == (LA, 1)


def test_a_problem_with_the_day_record_never_loses_the_practice(table, monkeypatch):
    class Broken:
        def __getattr__(self, name):
            if name == 'update_item':
                raise RuntimeError('throttled')
            return getattr(table, name)

    practice_service.save(Broken(), {'PK': PK, 'SK': 'DATE#2026-12-29#WRITING#L1#w'}, LONDON, now=utc('2026-12-29T10:00'))
    assert actions_per_day(activity_items(table, 'u1')) == {'2026-12-29': 1}


def test_saving_through_each_endpoint_stamps_the_day(table):
    from set_quiz_results.app import lambda_handler as quiz
    from set_sentence.app import lambda_handler as sentence
    from set_writing.app import lambda_handler as writing
    word = {'Word id': 'w'}
    bodies = [
        (quiz, {'quiz_data': [], 'list_id': 'L1', 'character_set': 'simplified', 'question_quantity': 5, 'correct_answers': 5}),
        (sentence, {'sentence_id': '', 'sentence': '我爱你。', 'list_id': 'L1', 'character_set': 'simplified', 'word': word}),
        (writing, {'list_id': 'L1', 'word_id': 'w', 'characters': '爱'}),
    ]
    for handler, body in bodies:
        event = {'body': json.dumps({**body, 'time_zone': SYDNEY}), 'requestContext': {'authorizer': {'claims': {'sub': 'u1'}}}}
        assert handler(event, None)['statusCode'] == 200
    items = activity_items(table, 'u1')
    saved = [i for i in items if i['SK'].startswith('DATE#')]
    assert len(saved) == 3 and all(i['Time zone'] == SYDNEY for i in saved)
    days = [i for i in items if i['SK'].startswith('DAY#')]
    assert sum(len(d['Done']) for d in days) == 3


def test_tomorrows_word_stays_hidden_until_it_is_tomorrow_there(table):
    """The next day's words are stored early; every reader stops at the learner's date."""
    from get_review_words.app import lambda_handler as review
    from progress_service import sent_word_ids
    from review_word_service import get_review_words
    today = datetime.now(timezone.utc).date()
    for n in (-1, 0, 1):
        day = (today + timedelta(days=n)).isoformat()
        table.put_item(Item={'PK': 'LIST#L1', 'SK': f'DATESENT#{day}', 'Word': {'Word id': f'w{n}', 'Simplified': '你'}})
    lists = [{'list_id': 'L1'}]
    dates = lambda d: [w['date_sent'] for w in get_review_words('L1', 7, lists, today=d)['L1']]
    assert dates(None)[-1] == today.isoformat() and len(dates(None)) == 2
    assert len(dates(today - timedelta(days=1))) == 1 and len(dates(today + timedelta(days=1))) == 3
    assert set(sent_word_ids(table, 'L1', '')) == {'w-1', 'w0'}
    assert set(sent_word_ids(table, 'L1', '', today + timedelta(days=1))) == {'w-1', 'w0', 'w1'}

    with pytest.MonkeyPatch.context() as m:
        m.setattr('vocab_list_service.get_public_vocab_lists', lambda: lists)
        for zone in ('Pacific/Kiritimati', 'Pacific/Pago_Pago', None):
            event = {'queryStringParameters': {'list_id': 'L1', 'date_range': '30', **({'tz': zone} if zone else {})}}
            words = json.loads(review(event, None)['body'])['L1']
            assert words[-1]['date_sent'] == local_day(zone).isoformat()


def test_sign_up_keeps_the_time_zone(dynamodb_table):
    import subscription_service
    for uid, zone, kept in (('a', TOKYO, TOKYO), ('b', 'Mars/Base', None), ('c', None, None)):
        subscription_service.create_user('2026-12-29', uid, f'{uid}@b.com', 'simplified', zone)
        assert dynamodb_table.get_item(Key={'PK': f'USER#{uid}', 'SK': f'USER#{uid}'})['Item'].get('Time zone') == kept
