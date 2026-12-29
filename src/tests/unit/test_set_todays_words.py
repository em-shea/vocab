import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import pytest

from set_todays_words.app import (
    lambda_handler, set_daily_words, store_words, get_lists_needing_a_daily_word,
)

USER_LIST_ID = "user-list-1"


def _user_list_item(list_id=USER_LIST_ID, created_by="USER#abc"):
    return {
        "PK": "LIST#" + list_id,
        "SK": "METADATA",
        "List name": "My list",
        "List difficulty level": "Beginner",
        "Date created": "2026-01-01T00:00:00",
        "Created by": created_by,
        "Visibility": "private",
        "GSI1PK": "LIST",
        "GSI1SK": "LIST#" + list_id,
    }


def _subscription_item(list_id, uid="abc", status="subscribed"):
    return {
        "PK": f"USER#{uid}",
        "SK": f"LIST#{list_id}#SIMPLIFIED",
        "GSI1PK": "USER",
        "GSI1SK": f"USER#{uid}#LIST#{list_id}#SIMPLIFIED",
        "List name": "My list",
        "Status": status,
        "Character set": "simplified",
        "Date subscribed": "2026-01-01T00:00:00",
    }


def _sent(table, day):
    return {i['PK']: i['Word']['Simplified'] for i in table.scan()['Items'] if i['SK'] == f'DATESENT#{day}'}


@mock.patch('list_word_service.get_words_in_list')
def test_today_and_tomorrow_are_filled_in_and_never_changed(get_words_mock, seeded_vocab_lists, dynamodb_table):
    """Tomorrow starts at 10:00 UTC today in the first time zone, so it is set early."""
    today = datetime.now(timezone.utc).date()
    days = [(today + timedelta(days=n)).isoformat() for n in (0, 1)]
    get_words_mock.return_value = [{"list_id": "LIST#x", "word_id": "WORD#1", "word": {"Simplified": "你"}}]
    lambda_handler({}, "")
    assert all(len(_sent(dynamodb_table, d)) == len(seeded_vocab_lists) for d in days)

    # The next hour: other words come up, but nothing set is replaced.
    get_words_mock.return_value = [{"list_id": "LIST#x", "word_id": "WORD#2", "word": {"Simplified": "好"}}]
    get_words_mock.reset_mock()
    lambda_handler({}, "")
    assert get_words_mock.call_count == 0
    store_words({'x': {"word_id": "WORD#2", "word": {"Simplified": "好"}}}, today)
    store_words({'x': {"word_id": "WORD#1", "word": {"Simplified": "你"}}}, today)
    assert _sent(dynamodb_table, days[0])['LIST#x'] == '好'


def test_an_empty_list_does_not_stop_the_others(dynamodb_table):
    today = datetime.now(timezone.utc).date()
    store_words({'empty': None, 'x': {"word_id": "WORD#1", "word": {"Simplified": "你"}}}, today)
    assert _sent(dynamodb_table, today.isoformat()) == {'LIST#x': '你'}


@mock.patch('list_word_service.get_words_in_list')
def test_set_daily_words_picks_one_word_per_list(get_words_mock, seeded_vocab_lists):
    get_words_mock.return_value = [
        {"list_id": "LIST#x", "word_id": "WORD#1", "word": {"Simplified": "你"}},
        {"list_id": "LIST#x", "word_id": "WORD#2", "word": {"Simplified": "好"}},
    ]

    todays_words = set_daily_words(get_lists_needing_a_daily_word())

    # One entry per curated list.
    assert len(todays_words) == len(seeded_vocab_lists)
    for word in todays_words.values():
        assert word["word_id"] in ("WORD#1", "WORD#2")


@mock.patch('list_word_service.get_words_in_list', return_value=[])
def test_set_daily_words_handles_empty_list(get_words_mock, seeded_vocab_lists):
    # An empty word list must not raise; the list maps to None.
    todays_words = set_daily_words(get_lists_needing_a_daily_word())

    assert len(todays_words) == len(seeded_vocab_lists)
    assert all(word is None for word in todays_words.values())


def test_curated_lists_always_get_a_word(seeded_vocab_lists, dynamodb_table):
    """No subscribers at all, but the public lists still need words for the home page."""
    lists = get_lists_needing_a_daily_word()

    assert len(lists) == len(seeded_vocab_lists)


def test_unsubscribed_user_list_is_skipped(seeded_vocab_lists, dynamodb_table):
    """The fan-out is bounded by demand, not by how many lists exist."""
    dynamodb_table.put_item(Item=_user_list_item())

    list_ids = {l['list_id'] for l in get_lists_needing_a_daily_word()}

    assert USER_LIST_ID not in list_ids
    assert len(list_ids) == len(seeded_vocab_lists)


def test_subscribed_user_list_gets_a_word(seeded_vocab_lists, dynamodb_table):
    dynamodb_table.put_item(Item=_user_list_item())
    dynamodb_table.put_item(Item=_subscription_item(USER_LIST_ID))

    list_ids = {l['list_id'] for l in get_lists_needing_a_daily_word()}

    assert USER_LIST_ID in list_ids


def test_user_list_with_only_lapsed_subscribers_is_skipped(seeded_vocab_lists, dynamodb_table):
    dynamodb_table.put_item(Item=_user_list_item())
    dynamodb_table.put_item(Item=_subscription_item(USER_LIST_ID, status="unsubscribed"))

    list_ids = {l['list_id'] for l in get_lists_needing_a_daily_word()}

    assert USER_LIST_ID not in list_ids


@mock.patch('user_service.get_subscribed_list_ids', side_effect=Exception("DynamoDB unavailable"))
def test_falls_back_to_all_lists_if_subscriptions_cannot_be_read(sub_mock, seeded_vocab_lists, dynamodb_table):
    """Better to set an unneeded word than to skip a list that has readers."""
    dynamodb_table.put_item(Item=_user_list_item())

    list_ids = {l['list_id'] for l in get_lists_needing_a_daily_word()}

    assert USER_LIST_ID in list_ids


if __name__ == '__main__':
    unittest.main()
