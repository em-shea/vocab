"""Sample daily emails for checking the design (email_v2.py) by eye.

Used by scripts/send_test_emails.py (sends them to your own inboxes),
scripts/render_email_previews.py (screenshots) and the unit tests.
Builds HTML only: no database reads, no sends.
"""
import json
from datetime import date

import email_v2
import example_sentences
from models import User, Subscription

LIST_ID = '1ebcad41-197a-6700-95a3-acde48001122'
TODAY = date(2026, 11, 27)

WORDS = {
    'simplified': {'simplified': '爱护', 'traditional': '愛護', 'pinyin': 'ài hù', 'definition': 'to cherish; to take good care of'},
    'traditional': {'simplified': '龙', 'traditional': '龍', 'pinyin': 'lóng', 'definition': 'dragon'},
    'long': {'simplified': '一举两得', 'traditional': '一舉兩得', 'pinyin': 'yì jǔ liǎng dé',
             'definition': 'to kill two birds with one stone; one move, two gains; to achieve two things at once'},
}

# The real launch banner (docs/announcements/new-features.json), campaign "test".
ANNOUNCEMENT = {
    "title": "A new look and new ways to study",
    "message": "Write your own sentences with each day's word, learn to write every character stroke by stroke, and keep a daily streak.",
    "button_text": "Try it now",
    "button_url": "/profile",
    "campaign": "test",
    "cn": {
        "title": "全新改版，更多学习方式",
        "message": "用每天的词语造句，一笔一画学写汉字，还能保持连续学习。",
        "button_text": "马上试试"
    },
    "for_new": {
        "title": "Start your streak today",
        "message": "Take a quick quiz on today's words, write a sentence, or learn to write the characters. Practice each day to build a streak and collect badges.",
        "button_text": "Start practicing",
        "button_url": "/profile",
        "cn": {
            "title": "今天就开始你的连续学习",
            "message": "做个小测验，用今天的词语造句，或者学写汉字。每天练习，就能保持连续学习、收集徽章。",
            "button_text": "开始练习"
        }
    }
}


def _streak(current, best, buffer=0, today_done=False):
    recent = []
    for i, d in enumerate(range(21, 28)):
        # The current streak counts today only once today is done.
        done_before_today = current - 1 if today_done else current
        if d == 27:
            status = 'done' if today_done else 'open'
        elif i >= 6 - done_before_today:
            status = 'done'
        else:
            status = 'missed'
        recent.append({'date': f'2026-11-{d}', 'status': status, 'actions': 1})
    return {'current': current, 'best': best, 'buffer': buffer, 'recent': recent}


def _sub(char='simplified', name='HSK Level 3', since='2026-01-01T00:00:00'):
    return Subscription(list_name=name, unique_list_id=f'{LIST_ID}#{char.upper()}', list_id=LIST_ID,
                        character_set=char, status='subscribed', date_subscribed=since)


def _user(alias='小陈', subs=None, language_preference='en', joined='2025-03-01T00:00:00'):
    return User(date_created=joined, email_address='sample@example.com', user_id='sample', character_set_preference='simplified',
                user_alias=alias, user_alias_pinyin='', user_alias_emoji='Not set',
                subscriptions=subs or [_sub()], quizzes=[], sentences=[],
                language_preference=language_preference)


def samples(site, announcement=ANNOUNCEMENT):
    """{name: html} for each case worth checking."""
    def card(sub, word, lang='en'):
        # Each word's own first example, in the list's character set, as the
        # real email picks it (send_daily_email); the samples used one 爱护
        # sentence for every word (Emily noticed, 2026-12-11).
        examples = example_sentences.examples_for(word, sub.character_set == 'traditional')
        return email_v2.word_card(site, sub, word, lang=lang, example=examples[0] if examples else None)

    def build(user, cards, **kw):
        return email_v2.build(site, TODAY, user, cards, site + '/unsub?email=sample%40example.com',
                              announcement=announcement, **kw)

    return {
        'everything': build(_user(), [card(_sub(), WORDS['simplified'])],
                            streak=_streak(5, 21, buffer=2), rank=2,
                            badges=['new_user', 'first_quiz', 'founding_tester', 'first_sentence', 'first_stroke_order']),
        'new-subscriber': build(_user(alias='Not set', joined=f'{TODAY.isoformat()}T08:00:00',
                                      subs=[_sub(since=f'{TODAY.isoformat()}T08:00:00')]), [card(_sub(), WORDS['simplified'])]),
        'not-on-leaderboard': build(_user(alias='小黄'),
                                    [card(_sub(), WORDS['simplified'])],
                                    streak=_streak(4, 12, buffer=1), rank=None, badges=['new_user', 'first_quiz']),
        'two-lists-traditional': build(_user(subs=[_sub('traditional', 'HSK Level 1'), _sub('simplified', 'HSK Level 6')]),
                                       [card(_sub('traditional', 'HSK Level 1'), WORDS['traditional']),
                                        card(_sub('simplified', 'HSK Level 6'), WORDS['long'])],
                                       streak=_streak(7, 7, today_done=True), rank=11,
                                       badges=['new_user', 'first_quiz']),
        'no-announcement': email_v2.build(site, TODAY, _user(), [card(_sub(), WORDS['simplified'])],
                                          site + '/unsub', streak=_streak(3, 9), rank=1,
                                          badges=['new_user', 'first_quiz', 'first_sentence']),
        # On the leaderboard, no practice this week: no rank, a Practice now button
        # and 'Start a new streak today' (Emily, 2026-11-29).
        'no-practice-this-week': build(_user(alias='小金'), [card(_sub(), WORDS['simplified'])],
                                       streak=_streak(0, 9), rank=None, badges=['first_quiz', 'new_user'],
                                       on_board=True),
        'monday-last-week-rank': email_v2.build(site, date(2026, 11, 30), _user(), [card(_sub(), WORDS['simplified'])],
                                                site + '/unsub', streak=_streak(5, 21, buffer=2), rank=2,
                                                badges=['founding_tester'], on_board=True, rank_week='last'),
        'immersion': email_v2.build(site, TODAY, _user(language_preference='cn'),
                                    [card(_sub(), WORDS['simplified'], 'cn')], site + '/unsub',
                                    streak=_streak(6, 6, buffer=3, today_done=True), rank=3,
                                    badges=['founding_tester', 'first_sentence', 'first_quiz'],
                                    on_board=True, lang='cn'),
    }


def load_announcement(path):
    with open(path) as f:
        return json.load(f)
