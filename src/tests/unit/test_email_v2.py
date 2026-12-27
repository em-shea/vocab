"""The redesigned daily email (email_v2.py) and its assembly in send_daily_email."""
import os
from datetime import date
from unittest import mock

import email_v2
from models import User, Subscription

SITE = 'https://staging.haohaotiantian.com'
LIST_ID = '1ebcad41-197a-6700-95a3-acde48001122'
TODAY = date(2026, 11, 26)


def _sub(char='simplified', name='HSK Level 3', status='subscribed'):
    return Subscription(list_name=name, unique_list_id=f'{LIST_ID}#{char.upper()}', list_id=LIST_ID,
                        character_set=char, status=status, date_subscribed='2026-01-01T00:00:00')


def _user(**kw):
    base = dict(email_address='a@example.com', user_id='u1', character_set_preference='simplified',
                user_alias='小陈', user_alias_pinyin='xiǎo chén', user_alias_emoji='Not set',
                subscriptions=[_sub()], quizzes=[], sentences=[])
    base.update(kw)
    return User(**base)


WORD = {'simplified': '爱护', 'traditional': '愛護', 'pinyin': 'ài hù', 'definition': 'to cherish; <to take care of>'}
STREAK = {'current': 12, 'best': 21, 'buffer': 2, 'recent': [
    {'date': f'2026-11-{d}', 'status': 'done' if d < 26 else 'open', 'actions': 1} for d in range(20, 27)]}


def test_tag_adds_campaign_and_keeps_query():
    assert email_v2.tag(SITE + '/quiz?list_id=x') == SITE + '/quiz?list_id=x&from=email&c=daily'
    assert email_v2.tag(SITE + '/', 'beta') == SITE + '/?from=email&c=beta'


def test_word_card_escapes_and_links():
    card = email_v2.word_card(SITE, _sub(), WORD, None)
    assert '爱护' in card and '&lt;to take care of&gt;' in card
    # One Practice button to today's word card on the profile (Emily, 2026-11-29)
    assert '>Practice</a>' in card and '/profile?from=email&amp;c=daily#today' in card
    assert 'Take quiz' not in card and 'Stroke order' not in card and 'Write a sentence' not in card
    trad = email_v2.word_card(SITE, _sub('traditional'), WORD, None)
    assert '愛護' in trad and '繁' in trad


def test_full_email_with_everything():
    card = email_v2.word_card(SITE, _sub(), WORD, None)
    html = email_v2.build(SITE, TODAY, _user(), [card], SITE + '/unsub?x=1',
                          announcement={'title': 'Help shape the new Haohaotiantian', 'message': 'Lots more planned.',
                                        'button_text': 'Become a founding tester', 'button_url': '/founding-testers',
                                        'campaign': 'founding'},
                          streak=STREAK, rank=4, badges=['new_user', 'first_quiz', 'founding_tester', 'first_sentence'])
    assert 'Thu, Nov 26' in html
    assert '/founding-testers?from=email&amp;c=founding' in html
    assert '12-day streak' in html and 'Buffer days: 2' in html
    # best streak sits on the profile card, below the words (Emily, 2026-11-29)
    assert html.index('爱护') < html.index('Best streak: 21 days') < html.index('profile_card')
    assert 'Weekly rank: 4th' in html and '/leaderboard?from=email' in html
    # three rarest badges, rarest first
    assert html.index('badges/founding_tester') < html.index('badges/first_sentence') < html.index('badges/first_quiz')
    assert 'badges/new_user' not in html
    # streak first, then the word, then the profile card, then the footer
    assert html.index('12-day streak') < html.index('爱护') < html.index('profile_card') < html.index('footer_site')
    assert '小陈' in html and 'This app uses AI.' not in html and '/unsub?x=1' in html


def test_no_streak_card_without_practice_and_join_prompt_without_rank():
    card = email_v2.word_card(SITE, _sub(), WORD, None)
    plain = email_v2.build(SITE, TODAY, _user(), [card], '#')
    assert 'Buffer days' not in plain and 'Your profile' in plain  # footer link only
    # no practice yet: a sign-in invitation in place of the avatar and profile button
    assert 'Create your profile' in plain and 'avatar.png' not in plain
    assert '/signin?email=a%40example.com&amp;next=%2Fprofile&amp;from=email' in plain
    joined = email_v2.build(SITE, TODAY, _user(), [card], '#', streak=STREAK, rank=None, badges=['new_user'])
    assert 'Join the leaderboard' in joined


def test_no_cards_no_email():
    assert email_v2.build(SITE, TODAY, _user(), [], '#') is None


def test_ordinals():
    assert [email_v2.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 101)] == \
        ['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '22nd', '101st']


@mock.patch.dict(os.environ, {'URL': SITE})
def test_assemble_v2_reads_activity_and_rank(dynamodb_table):
    from send_daily_email import app
    dynamodb_table.put_item(Item={'PK': 'USER#u1', 'SK': 'DATE#2026-11-25#QUIZ#q1'})
    user = _user(public_profile=True, public_handle='abcd1234', founding_tester=True)
    with mock.patch.object(app, 'table', dynamodb_table):
        html = app.assemble_v2_content(user, {LIST_ID: [{'word': WORD}]}, None,
                                      {'week': 'this', 'ranks': {'abcd1234': 2}})
    assert 'streak' in html and 'Weekly rank: 2nd' in html and 'badges/founding_tester' in html
    with mock.patch.object(app, 'table', dynamodb_table):
        assert app.assemble_v2_content(_user(subscriptions=[_sub(status='unsubscribed')]), {}, None, {}) is None


def test_links_carry_ses_tags_and_unsubscribe_is_not_tracked():
    import email_v2
    html_out = email_v2.footer('https://example.com', 'https://example.com/unsub?x=1')
    assert 'ses:no-track href="https://example.com/unsub?x=1"' in html_out
    assert 'ses:tags="link:manage_lists"' in html_out
    card = email_v2.announcement_card('https://example.com', {'title': 'T', 'message': 'M', 'button_text': 'Try it now', 'button_url': '/profile', 'campaign': 'new-features'})
    assert 'ses:tags="link:announcement"' in card
    assert 'c=new-features' in card


def test_weekly_ranks_include_a_board_of_one():
    # No 3-person minimum in the email (Emily, 2026-11-27).
    from send_daily_email import app
    ranks = {'week': 'this', 'ranks': {'abcd1234': 1}}
    with mock.patch.object(app.public_profile_service, 'email_ranks', return_value=ranks):
        assert app.get_weekly_ranks() == ranks
    with mock.patch.object(app.public_profile_service, 'email_ranks', side_effect=RuntimeError):
        assert app.get_weekly_ranks() == {'week': 'this', 'ranks': {}}


def test_buffer_day_stamp_looks_like_a_practiced_day():
    import email_v2
    done = email_v2._stamp({'date': '2026-11-25', 'status': 'done'})
    saved = email_v2._stamp({'date': '2026-11-25', 'status': 'saved'})
    assert saved == done


def test_word_card_shows_an_example_sentence():
    ex = {'zh': '请爱护<书>。', 'pinyin': 'Qǐng àihù shū.', 'en': 'Take care of the book.'}
    card = email_v2.word_card(SITE, _sub(), WORD, ex)
    assert '请爱护&lt;书&gt;。' in card and 'Qǐng àihù shū.' in card and 'Take care of the book.' in card
    assert 'yellowbridge' not in card and 'baidu' not in card
    assert 'Example' not in email_v2.word_card(SITE, _sub(), WORD, None)


def test_examples_lookup(tmp_path, monkeypatch):
    import example_sentences
    monkeypatch.setattr(example_sentences, '_data', {'爱护|ài hù': [['爱护环境。', '愛護環境。', 'Àihù huánjìng.', 'Protect the environment.']]})
    assert example_sentences.examples_for({'simplified': '爱护', 'pinyin': 'Ài  Hù'})[0]['zh'] == '爱护环境。'
    assert example_sentences.examples_for({'simplified': '爱护', 'pinyin': 'ài hù'}, traditional=True)[0]['zh'] == '愛護環境。'
    assert example_sentences.examples_for({'simplified': '朋友', 'pinyin': 'péng you'}) == []


def test_immersion_mode_email_is_in_chinese(monkeypatch):
    import cn_definitions
    monkeypatch.setattr(cn_definitions, '_tables', {False: {'爱护|ài hù': '爱惜并保护'}})
    user = _user(language_preference='cn')
    lang = email_v2.lang_of(user)
    ex = {'zh': '请爱护书。', 'pinyin': 'Qǐng àihù shū.', 'en': 'Take care of the book.'}
    card = email_v2.word_card(SITE, _sub(), WORD, ex, lang=lang)
    html = email_v2.build(SITE, TODAY, user, [card], '#', streak=STREAK, rank=4, badges=['founding_tester'], lang=lang)
    assert lang == 'cn' and '<html lang="zh">' in html
    assert '11月26日 星期四' in html and '连续 12 天' in html and '备用天数：2' in html
    assert '最长连续：21 天' in html and '本周排名：第 4 名' in html and '>练习</a>' in html
    assert '爱惜并保护' in html and 'to cherish' not in html
    assert '请爱护书。' in html and 'Take care of the book.' not in html  # no English, as on the site
    assert '>四</div>' in html  # day stamps in Chinese (26 Nov was a Thursday)
    assert '首批测试者' in html and '退订' in html and 'Unsubscribe' not in html
    assert email_v2.subject(TODAY, 'cn') == '今日词语 - 2026年11月26日'
    assert email_v2.subject(TODAY, 'en') == 'Daily vocab word - Nov. 26, 2026'


def test_immersion_keeps_english_definition_when_no_chinese_one(monkeypatch):
    import cn_definitions
    monkeypatch.setattr(cn_definitions, '_tables', {False: {}})
    card = email_v2.word_card(SITE, _sub(), WORD, None, lang='cn')
    assert 'to cherish' in card


def test_cn_definitions_data_covers_hsk_words():
    import cn_definitions
    cn_definitions._tables.clear()
    assert cn_definitions.definition_for({'simplified': '阿姨', 'pinyin': 'Ā  yí', 'definition': 'x'})
    assert cn_definitions.definition_for({'simplified': 'zzz', 'pinyin': 'z'}) == ''



def test_rank_lines():
    # Monday: last week's final rank (Emily, 2026-11-29)
    assert 'Last week: 2nd' in email_v2.streak_card(SITE, STREAK, 2, rank_week='last')
    assert '上周排名：第 2 名' in email_v2.streak_card(SITE, STREAK, 2, 'cn', True, 'last')
    # on the board but no practice that week: no rank, just the leaderboard link
    card = email_v2.streak_card(SITE, STREAK, None, on_board=True)
    assert 'Weekly rank' not in card and 'Join' not in card and '>Leaderboard&nbsp;' in card
    assert '>Practice now</a>' in card and 'link:practice_now' in card
    zero = email_v2.streak_card(SITE, {**STREAK, 'current': 0}, None, 'cn', True)
    assert '开始新的连续' in zero and '连续 0 天' not in zero and '现在练习' in zero
    assert 'Start a new streak today' in email_v2.streak_card(SITE, {**STREAK, 'current': 0}, None)
    assert 'Join the leaderboard' in email_v2.streak_card(SITE, STREAK, None)
    assert email_v2.streak_card(SITE, STREAK, 1).count('<td style="padding-right: 5px;">') == 7


def test_new_look_announcement_only_for_existing_subscribers():
    ann = {'title': 'A new look', 'message': 'Things changed.', 'campaign': 'launch',
           'for_new': {'title': 'Try the features', 'message': 'Sentences and strokes.',
                       'button_text': 'Try it out', 'button_url': '/profile'}}
    card = email_v2.word_card(SITE, _sub(), WORD, None)
    old = _user(date_created='2025-05-01T00:00:00')
    new = _user(date_created=f'{TODAY.isoformat()}T09:00:00',
                subscriptions=[Subscription(list_name='HSK Level 3', unique_list_id='x#SIMPLIFIED', list_id='x',
                                            character_set='simplified', status='subscribed',
                                            date_subscribed=f'{TODAY.isoformat()}T09:00:00')])
    old_html = email_v2.build(SITE, TODAY, old, [card], '#', announcement=ann)
    new_html = email_v2.build(SITE, TODAY, new, [card], '#', announcement=ann)
    assert 'A new look' in old_html and 'Try the features' not in old_html
    assert 'Try the features' in new_html and 'A new look' not in new_html
    assert '/profile?from=email&amp;c=launch' in new_html
    # existing_before moves the line; with no for_new, new people get no announcement
    ann2 = {'message': 'Things changed.', 'existing_before': '2025-01-01'}
    assert 'Things changed.' not in email_v2.build(SITE, TODAY, old, [card], '#', announcement=ann2)
    # no known join date counts as existing
    assert email_v2.announcement_for(ann, _user(subscriptions=[]), TODAY) is ann


def test_banner_goes_to_everyone_and_the_switch_only_stops_one_off_news():
    """Product announcements off skips one-off news emails, not the daily
    banner (Emily, 2026-12-10)."""
    ann = {'title': 'A new look', 'message': 'Things changed.', 'campaign': 'launch'}
    card = email_v2.word_card(SITE, _sub(), WORD, None)
    off = email_v2.build(SITE, TODAY, _user(feature_updates=False), [card], '#', announcement=ann)
    assert 'Things changed.' in off and 'Turn off product announcements' not in off
    assert email_v2.wants_news(_user()) and not email_v2.wants_news(_user(feature_updates=False))
    line = email_v2.news_opt_out(SITE, 'cn')
    assert '不再接收产品公告' in line and SITE + '/profile-settings#news' in line


def test_announcement_in_chinese_mode_uses_its_cn_block():
    """中文 mode shows the cn wording; without it, the English (2026-12-11)."""
    ann = {'title': 'A new look', 'message': 'Things changed.', 'button_text': 'Try it', 'button_url': '/profile',
           'campaign': 'launch', 'existing_before': '2099-01-01',
           'cn': {'title': '全新改版', 'message': '变化很多。', 'button_text': '试试'},
           'for_new': {'title': 'Start', 'message': 'Practice.', 'button_text': 'Go', 'button_url': '/profile',
                       'cn': {'title': '开始', 'message': '练习。', 'button_text': '去'}}}
    cn = email_v2.announcement_for(ann, _user(), TODAY, 'cn')
    assert (cn['title'], cn['message'], cn['button_text'], cn['button_url']) == ('全新改版', '变化很多。', '试试', '/profile')
    assert email_v2.announcement_for(ann, _user(), TODAY)['title'] == 'A new look'
    newer = {**ann, 'existing_before': '2000-01-01'}
    assert email_v2.announcement_for(newer, _user(), TODAY, 'cn')['message'] == '练习。'
    plain = {k: v for k, v in ann.items() if k != 'cn'}
    assert email_v2.announcement_for(plain, _user(), TODAY, 'cn')['title'] == 'A new look'


def test_chinese_emails_end_with_a_switch_to_english_link():
    """For anyone who chose 中文 by accident (Emily, 2026-12-11)."""
    card = email_v2.word_card(SITE, _sub(), WORD, None, lang='cn')
    cn = email_v2.build(SITE, TODAY, _user(language_preference='cn'), [card], '#', lang='cn')
    assert 'Switch these emails to English' in cn and '/profile?lang=en&amp;keep=1' in cn
    en = email_v2.build(SITE, TODAY, _user(), [email_v2.word_card(SITE, _sub(), WORD, None)], '#')
    assert 'Switch these emails to English' not in en


def test_first_hero_badge_has_its_picture_and_name():
    for lang, name in (('en', 'First hero'), ('cn', '第一位好汉')):
        html = email_v2.build(SITE, TODAY, _user(), [email_v2.word_card(SITE, _sub(), WORD, None)], '#',
                              streak=STREAK, rank=None, badges=['new_user', 'first_hero'], lang=lang)
        assert 'badges/first_hero.jpg' in html and f'alt="{name}"' in html
