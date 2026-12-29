import os
import unittest
from datetime import datetime, timezone
from unittest import mock

import pytest
from botocore.exceptions import ClientError

from models import User, Subscription
from send_daily_email.app import (
    lambda_handler, assemble_html_content, assemble_word_html_content, get_announcement,
)

LIST_ID = "1ebcad41-197a-6700-95a3-acde48001122"


def _subscription(status, list_id=LIST_ID, list_name="HSK Level 6"):
    return Subscription(
        list_name=list_name,
        unique_list_id=list_id + "#TRADITIONAL",
        list_id=list_id,
        character_set="traditional",
        status=status,
        date_subscribed="2021-06-16T23:06:48.646688",
    )


def _todays_word():
    return {
        "word": {
            "simplified": "前面", "traditional": "前面", "pinyin": "qián miàn",
            "definition": "in front", "audio_file_key": "", "difficulty_level": "Advanced",
            "hsk_level": "6",
        }
    }


def _user(email, subscriptions):
    return User(
        email_address=email,
        user_id=email,
        character_set_preference="traditional",
        user_alias="Not set",
        user_alias_pinyin="Not set",
        user_alias_emoji="Not set",
        subscriptions=subscriptions,
        quizzes=[],
        sentences=[],
    )


NINE_IN_NEW_YORK = datetime(2026, 12, 30, 14, 0, tzinfo=timezone.utc)
SENT = 'send_daily_email.app.send_email'


@pytest.fixture
def send(idempotency_table, monkeypatch):
    """run(users, now): one run of the function at that moment; returns who was emailed."""
    monkeypatch.delenv('EMAIL_DESIGN', raising=False)

    def run(users, now=NINE_IN_NEW_YORK, words=None, error=None):
        words = {LIST_ID: [_todays_word()]} if words is None else words
        clock = mock.Mock(wraps=datetime)
        clock.now.return_value = now
        with mock.patch('send_daily_email.app.datetime', clock), \
             mock.patch('user_service.get_all_users', return_value=users), \
             mock.patch('send_daily_email.app.get_daily_words', return_value=words) as get_words, \
             mock.patch('send_daily_email.app.get_announcement', return_value=None), \
             mock.patch(SENT, side_effect=error) as send_email:
            lambda_handler({}, "")
        run.days = [c.args[0].isoformat() for c in get_words.call_args_list]
        return [c.args[0].email_address for c in send_email.call_args_list]
    return run


def _in(zone, email=None):
    user = _user(email or f'{zone}@test.com', [_subscription("subscribed")])
    user.time_zone = zone
    return user


def test_people_get_the_word_at_nine_where_they_are(send):
    users = [_in('Europe/London', 'uk'), _in('Asia/Tokyo', 'jp'), _in('Asia/Kathmandu', 'np'), _in(None, 'unknown')]
    at = lambda h, m=0: datetime(2026, 12, 30, h, m, tzinfo=timezone.utc)
    assert send(users, at(0)) == ['jp']            # 9:00 in Tokyo
    assert send(users, at(3)) == []                # 8:45 in Kathmandu
    assert send(users, at(3, 15)) == ['np']        # 9:00 in Kathmandu
    assert send(users, at(8, 45)) == []
    assert send(users, at(9)) == ['uk']
    assert send(users, at(14)) == ['unknown']      # 9:00 in New York


def test_the_word_is_the_one_for_their_own_date(send):
    # 20:00 UTC on the 30th is 9 am on the 31st in Auckland.
    assert send([_in('Pacific/Auckland')], datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc)) == ['Pacific/Auckland@test.com']
    assert send.days == ['2026-12-31']


def test_nobody_gets_the_same_day_twice(send):
    user = _in(None)
    assert len(send([user])) == 1
    assert send([user], datetime(2026, 12, 30, 14, 15, tzinfo=timezone.utc)) == []
    user.time_zone = 'America/Los_Angeles'  # flew west: 9 am comes round again
    assert send([user], datetime(2026, 12, 30, 17, 0, tzinfo=timezone.utc)) == []
    assert len(send([user], datetime(2026, 12, 31, 17, 0, tzinfo=timezone.utc))) == 1


def test_a_missed_run_is_caught_up_until_noon(send):
    assert len(send([_in(None, 'a')], datetime(2026, 12, 30, 16, 45, tzinfo=timezone.utc))) == 1  # 11:45
    assert send([_in(None, 'b')], datetime(2026, 12, 30, 17, 0, tzinfo=timezone.utc)) == []       # noon


def test_a_refused_email_is_tried_again_but_an_unclear_failure_is_not(send):
    refused = ClientError({'Error': {'Code': 'Throttling', 'Message': 'slow down'}}, 'SendRawEmail')
    later = datetime(2026, 12, 30, 14, 15, tzinfo=timezone.utc)
    assert len(send([_in(None, 'a')], error=refused)) == 1
    assert send([_in(None, 'a')], later) == ['a']
    assert len(send([_in(None, 'b')], error=TimeoutError())) == 1  # may have gone out
    assert send([_in(None, 'b')], later) == []


def test_who_is_left_out(send):
    lapsed = _user("lapsed", [_subscription("unsubscribed")])
    pushed = _user("push", [_subscription("subscribed")])
    pushed.daily_email = False
    # Sign-up is public: an address goes on the daily email only once its owner has
    # signed in with a code. Older records (no attribute) still get it.
    unconfirmed = _user("bot-signup", [_subscription("subscribed")])
    unconfirmed.email_confirmed = False
    assert send([lapsed, pushed, unconfirmed, _user("older", [_subscription("subscribed")])]) == ["older"]


def test_one_user_with_a_wordless_list_does_not_stop_the_send(send):
    # Previously a KeyError outside the per-user try/except ended everyone's send.
    wordless = _user("wordless", [_subscription("subscribed", list_id="no-word-today", list_name="My list")])
    assert send([wordless, _user("fine", [_subscription("subscribed")])]) == ["fine"]


class AssembleEmailContentTest(unittest.TestCase):

    def test_subscription_with_no_word_today_is_omitted(self):
        content = assemble_word_html_content(
            "test@test.com", _subscription("subscribed", list_id="no-word-today"), {}
        )
        self.assertEqual(content, "")

    def test_subscription_with_an_empty_word_list_is_omitted(self):
        content = assemble_word_html_content(
            "test@test.com", _subscription("subscribed"), {LIST_ID: []}
        )
        self.assertEqual(content, "")

    def test_returns_none_when_no_subscribed_list_has_a_word(self):
        user = _user("test@test.com", [_subscription("subscribed")])

        # No email is better than an email with an empty word slot.
        self.assertIsNone(assemble_html_content(user, {}, None))

    def test_renders_the_word_when_one_is_set(self):
        user = _user("test@test.com", [_subscription("subscribed")])

        content = assemble_html_content(user, {LIST_ID: [_todays_word()]}, None)

        self.assertIn("前面", content)
        self.assertIn("qián miàn", content)
        # Announcement slot is emptied rather than left as a placeholder.
        self.assertNotIn("{announcement_slot}", content)


class GetAnnouncementTest(unittest.TestCase):

    def _s3_body(self, payload):
        return {"Body": mock.Mock(read=mock.Mock(return_value=payload.encode("utf-8")))}

    @mock.patch('boto3.client')
    def test_renders_the_packaged_announcements_template(self, boto_client_mock):
        boto_client_mock.return_value.get_object.return_value = self._s3_body(
            '{"message": "Site maintenance Friday"}'
        )

        announcement = get_announcement()

        # Regression: this used to open a nonexistent 'announcements_template.html'
        # and raise before any email was sent.
        self.assertIsNotNone(announcement)
        self.assertIn("Site maintenance Friday", announcement)

    @mock.patch('boto3.client')
    def test_returns_none_when_no_announcement_file_exists(self, boto_client_mock):
        boto_client_mock.return_value.get_object.side_effect = Exception("NoSuchKey")

        self.assertIsNone(get_announcement())

    @mock.patch('boto3.client')
    def test_malformed_announcement_degrades_to_none(self, boto_client_mock):
        boto_client_mock.return_value.get_object.return_value = self._s3_body("not json")

        # A bad announcement file must not take down the day's send.
        self.assertIsNone(get_announcement())


if __name__ == '__main__':
    unittest.main()
