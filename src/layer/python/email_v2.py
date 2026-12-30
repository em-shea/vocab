"""The redesigned daily email (Phase 5, design A "Cards", agreed 2026-11-26).

Canvas: https://claude.ai/artifact/YXK9wx2e9SJ9GjSaEN6E5p

Email clients ignore most modern CSS, so this is table-based HTML with inline
styles, web-safe fonts (Arial; the reader's system font for Chinese) and images
for anything drawn: the 好 mark, the avatar, badges and the woodblock prints.
Images are served by the site under /email/ (frontend v2/public/email/).

Read-only: builds HTML from data the caller passes in.
"""
import html
import urllib.parse
from datetime import date

import cn_definitions

INK = '#1B2140'
PAPER = '#FAF5EA'
RED = '#C93F1F'
BODY = '#3E4257'
MUTED = '#5F6276'
WHITE = '#FFFFFF'
SANS = "Arial, Helvetica, sans-serif"
HANZI = "'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', 'Noto Sans SC', sans-serif"
HANZI_TC = "'PingFang TC', 'Hiragino Sans CNS', 'Microsoft JhengHei', 'Noto Sans TC', sans-serif"

# Rarest first; the email shows up to three.
BADGE_RARITY = ['founding_tester', 'first_hero', 'first_stroke_order', 'first_sentence', 'first_quiz', 'new_user']
# Words in the email, in English and for immersion (中文) mode. The Chinese is
# the site's own wording (vocab-frontend-vue v2/src/locales/cn.js) where the
# site has the same label (Emily, 2026-11-29).
TEXT = {
    'en': {
        'title': "Today's word",
        'streak': '{n}-day streak',
        'streak_zero': 'Start a new streak today',
        'practice_now': 'Practice now',
        'buffer': 'Buffer days: {n}',
        'best': 'Best streak: {n} {days}',
        'rank': 'Weekly rank: {nth}',
        'rank_last': 'Last week: {nth}',
        'leaderboard': 'Leaderboard',
        'join': 'Join the leaderboard',
        'news_off': 'Turn off product announcements',  # one-off news emails only (news_opt_out)
        'start_title': 'Create your profile',
        'start_body': 'Sign in to keep a daily streak, earn badges and join the weekly leaderboard.',
        'start_button': 'Sign in',
        'practice': 'Practice',
        'example': 'Example',
        'profile': 'Your profile',
        # One footer line everywhere, emails and site (Emily, 2026-12-11).
        'tagline': 'Daily Chinese language learning from',
        'manage': 'Manage your lists',
        'unsubscribe': 'Unsubscribe',
        'subject': 'Daily vocab word - {date}',
    },
    'cn': {
        'title': '今日词语',
        'streak': '连续 {n} 天',
        'streak_zero': '今天开始新的连续学习',
        'practice_now': '现在练习',
        'buffer': '备用天数：{n}',
        'best': '最长连续：{n} 天',
        'rank': '本周排名：第 {n} 名',
        'rank_last': '上周排名：第 {n} 名',
        'leaderboard': '排行榜',
        'join': '加入排行榜',
        'news_off': '不再接收产品公告',
        'start_title': '创建你的个人资料',
        'start_body': '登录后即可记录连续学习天数、获得徽章并加入每周排行榜。',
        'start_button': '登录',
        'practice': '练习',
        'example': '例句',
        'profile': '我的个人资料',
        'tagline': '每天一点中文，来自',
        'manage': '更改订阅的词表',
        'unsubscribe': '退订',
        'subject': '今日词语 - {date}',
    },
}
WEEKDAYS_CN = '一二三四五六日'

BADGE_NAMES = {
    'en': {
        'founding_tester': 'Founding Tester',
        'first_hero': 'First hero',
        'first_stroke_order': 'First stroke order',
        'first_sentence': 'First sentence',
        'first_quiz': 'First quiz',
        'new_user': 'New learner',
    },
    'cn': {
        'founding_tester': '首批测试者',
        'first_hero': '第一位好汉',
        'first_stroke_order': '第一次笔顺练习',
        'first_sentence': '第一个句子',
        'first_quiz': '第一次测验',
        'new_user': '新学员',
    },
}


def lang_of(user):
    """'cn' for someone in immersion (中文) mode, otherwise 'en'."""
    return 'cn' if getattr(user, 'language_preference', 'en') == 'cn' else 'en'


def _t(lang):
    return TEXT.get(lang, TEXT['en'])


def date_label(today, lang='en'):
    if lang == 'cn':
        return f'{today.month}月{today.day}日 星期{WEEKDAYS_CN[today.weekday()]}'
    return today.strftime('%a, %b ') + str(today.day)


def subject(today, lang='en'):
    if lang == 'cn':
        return _t(lang)['subject'].format(date=f'{today.year}年{today.month}月{today.day}日')
    return _t(lang)['subject'].format(date=today.strftime('%b. %d, %Y'))


def esc(text):
    return html.escape(str(text or ''), quote=True)


def tag(url, campaign='daily'):
    """Add ?from=email&c=<campaign> to links on the site, so visits from the
    email can be counted. Links to other sites are left as they are."""
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    query += [('from', 'email'), ('c', campaign)]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))


def ordinal(n):
    suffix = 'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')
    return f'{n}{suffix}'


def rarest_badges(badges, limit=3):
    return [b for b in BADGE_RARITY if b in (badges or [])][:limit]


def _link_tag(link):
    """SES click tracking reports this tag with each click (letters, digits, _ and - only)."""
    return f' ses:tags="link:{link}"' if link else ''


def _button(href, text, bg=INK, fg=PAPER, border=None, link=None):
    border_css = f'border: 2px solid {border};' if border else ''
    return (f'<a href="{esc(href)}"{_link_tag(link)} style="display: inline-block; background: {bg}; color: {fg}; '
            f'{border_css} font-family: {SANS}; font-size: 14px; font-weight: bold; '
            f'text-decoration: none; padding: 10px 16px; margin: 3px 2px;">{esc(text)}</a>')


def header(site, today=None, lang='en', link_tag='logo'):
    # Short date, and every cell nowrap: on a phone the long date squeezed the
    # name under the logo (Emily, 2026-11-29). No date (today=None) for one-off
    # emails such as the sign-in link.
    day = date_label(today, lang) if today else ''
    logo_href = tag(site + '/') if link_tag else site + '/'
    return f'''
<tr><td class="ink" style="background: {INK}; padding: 16px 24px;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
    <td width="40" style="vertical-align: middle; white-space: nowrap;">
      <a href="{esc(logo_href)}"{_link_tag(link_tag)} style="text-decoration: none;"><img src="{site}/email/logo.png" width="40" height="40" alt="好" style="display: block; border: 0;"></a>
    </td>
    <td style="vertical-align: middle; white-space: nowrap; padding-left: 10px; font-family: {SANS}; font-size: 18px; font-weight: bold; color: {PAPER};">Haohaotiantian</td>
    <td align="right" style="vertical-align: middle; white-space: nowrap; font-family: {SANS}; font-size: 13px; color: #C9CBD6;">{esc(day)}</td>
  </tr></table>
</td></tr>'''


def joined_on(user):
    """The earliest day we know this person was with us: their account's
    'Date created' or their first list subscription. None if neither is set."""
    days = [str(d)[:10] for d in [getattr(user, 'date_created', None)]
            + [s.date_subscribed for s in (user.subscriptions or [])] if d]
    return min(days) if days else None


def announcement_for(announcement, user, today, lang='en'):
    """Which announcement this person sees. Only people who were already
    subscribed get the main one (e.g. "A new look"); anyone newer gets
    announcement['for_new'] instead, an introduction to the features, or
    nothing if there isn't one (Emily, 2026-11-30). 'Already subscribed'
    means joined before announcement['existing_before'] (YYYY-MM-DD), or
    before today when that isn't set. No known join date counts as existing.

    In 中文 mode, a 'cn' block ({title, message, button_text}) inside the
    announcement or its for_new replaces those fields; without one the English
    shows (Emily, 2026-12-11)."""
    if not announcement:
        return None
    cutoff = announcement.get('existing_before') or today.isoformat()
    joined = joined_on(user)
    if joined is None or joined < cutoff:
        chosen = announcement
    else:
        new = announcement.get('for_new')
        if not new or not new.get('message'):
            return None
        chosen = {'campaign': announcement.get('campaign'), **new}
    if lang == 'cn' and isinstance(chosen.get('cn'), dict):
        chosen = {**chosen, **{k: v for k, v in chosen['cn'].items() if v}}
    return chosen


def wants_news(user):
    """Whether a one-off news email (a launch announcement, an event) may go to
    this user: not if they switched off Product announcements in profile
    settings. The daily email's banner goes to everyone (Emily, 2026-12-10)."""
    return getattr(user, 'feature_updates', True) is not False


def news_opt_out(site, lang='en'):
    """The opt-out line every one-off news email ends with."""
    return paragraph(f'<a href="{esc(site + "/profile-settings#news")}" style="color: inherit;">{esc(TEXT[lang]["news_off"])}</a>',
                     muted=True, size=12, top=16)


def announcement_card(site, announcement):
    """announcement: {'title', 'message', 'button_text', 'button_url', 'campaign'}
    from the day's S3 JSON. Only 'message' is required."""
    if not announcement or not announcement.get('message'):
        return ''
    campaign = announcement.get('campaign') or 'announcement'
    title = announcement.get('title')
    button = ''
    if announcement.get('button_text') and announcement.get('button_url'):
        url = announcement['button_url']
        if url.startswith('/'):
            url = tag(site + url, campaign)
        button = f'<p style="margin: 14px 0 0;">{_button(url, announcement["button_text"], bg=PAPER, fg=INK, border=INK, link='announcement')}</p>'
    title_html = (f'<p style="margin: 0 0 8px; font-family: {SANS}; font-size: 20px; font-weight: bold; color: {WHITE};">{esc(title)}</p>'
                  if title else '')
    return f'''
<tr><td style="padding: 24px 24px 0;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="border-collapse: separate;"><tr>
    <td background="{site}/email/invite-print.jpg" bgcolor="{RED}" style="background-color: {RED}; background-image: url('{site}/email/invite-print.jpg'); background-size: cover; background-position: center; border: 2px solid {INK}; box-shadow: 4px 4px 0 {INK}; padding: 22px 24px;">
      {title_html}
      <p style="margin: 0; font-family: {SANS}; font-size: 15px; line-height: 1.5; color: {WHITE};">{esc(announcement['message'])}</p>
      {button}
    </td>
  </tr></table>
</td></tr>'''


def _stamp(day, lang='en'):
    d = date.fromisoformat(day['date'])
    letter = WEEKDAYS_CN[d.weekday()] if lang == 'cn' else d.strftime('%a')[0]
    status = day['status']
    if status == 'saved':
        # A day covered by a buffer day looks like a practiced one (Emily, 2026-11-27).
        status = 'done'
    if status == 'done':
        # Practiced days are red seals, so even a single one reads as part of the streak.
        style = f'background: {RED}; color: {WHITE};'
    elif status == 'open':
        style = f'border: 2px dashed {PAPER}; color: {PAPER};'
    else:
        style = f'border: 2px solid #4A5070; color: #8A8FA6;'
    size = 30 if status == 'done' else 26
    return (f'<td style="padding-right: 5px;"><div style="width: {size}px; height: {size}px; line-height: {size}px; '
            f'text-align: center; font-family: {SANS}; font-size: 12px; font-weight: bold; {style}">{letter}</div></td>')


def streak_card(site, streak, rank, lang='en', on_board=False, rank_week='this'):
    """Left out entirely for someone with no practice yet. rank is None for
    someone not on the board, or on it but with no practice that week; the
    latter just get the leaderboard link. On Mondays rank_week is 'last'."""
    if not streak or not streak.get('best'):
        return ''
    text = _t(lang)
    current = streak['current']
    stamps = ''.join(_stamp(d, lang) for d in streak['recent'])
    # A streak of 0 reads flat, so invite a new one instead (Emily, 2026-11-29).
    heading = text['streak'].format(n=current) if current else text['streak_zero']
    if rank:
        rank_text = text['rank_last' if rank_week == 'last' else 'rank'].format(n=rank, nth=ordinal(rank))
        rank_line = (f'<span>{esc(rank_text)}</span>'
                     f'</td><td align="right" style="font-family: {SANS}; font-size: 14px;">'
                     f'<a href="{esc(tag(site + "/leaderboard"))}"{_link_tag('leaderboard')} style="color: {PAPER}; font-weight: bold; text-decoration: underline;">{esc(text["leaderboard"])}&nbsp;&rarr;</a>')
    elif on_board:
        # No practice this week, so no rank: a button to practise in its place
        # (Emily, 2026-11-29).
        rank_line = (_button(tag(site + '/profile#today'), text['practice_now'], bg=PAPER, fg=INK, link='practice_now')
                     + f'</td><td align="right" style="padding-top: 10px; font-family: {SANS}; font-size: 14px;">'
                     f'<a href="{esc(tag(site + "/leaderboard"))}"{_link_tag('leaderboard')} style="color: {PAPER}; font-weight: bold; text-decoration: underline;">{esc(text["leaderboard"])}&nbsp;&rarr;</a>')
    else:
        rank_line = (f'<a href="{esc(tag(site + "/leaderboard"))}"{_link_tag('join_leaderboard')} style="color: {PAPER}; font-weight: bold; text-decoration: underline;">'
                     f'{esc(text["join"])}&nbsp;&rarr;</a>')
    # Buffer days only here; the best streak moved to the profile card (Emily, 2026-11-29).
    buffer_line = text['buffer'].format(n=streak.get('buffer') or 0)

    return f'''
<tr><td style="padding: 24px 24px 0;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
    <td class="ink" style="background: {INK}; padding: 20px; vertical-align: top;">
      <p style="margin: 0 0 12px; font-family: {SANS}; font-size: 22px; font-weight: bold; color: {PAPER};">{esc(heading)}</p>
      <table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>{stamps}</tr></table>
      <p style="margin: 12px 0 0; font-family: {SANS}; font-size: 14px; color: #C9CBD6;">{esc(buffer_line)}</p>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top: 12px; border-top: 1px solid #4A5070;"><tr>
        <td style="padding-top: 10px; font-family: {SANS}; font-size: 14px; color: {PAPER};">{rank_line}</td>
      </tr></table>
    </td>
  </tr></table>
</td></tr>'''


def start_card(site, user, lang='en'):
    """For someone with no practice yet (a new subscriber): an invitation to
    sign in and make a profile, in place of the avatar and profile button
    (Emily, 2026-11-30). The sign-in page fills in their email from ?email=."""
    text = _t(lang)
    query = urllib.parse.urlencode({'email': user.email_address, 'next': '/profile'})
    return f'''
<tr><td style="padding: 24px 24px 0;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
    <td class="card" align="center" style="background: {WHITE}; border: 2px solid {INK}; padding: 20px;">
      <p class="ink-text" style="margin: 0; font-family: {SANS}; font-size: 20px; font-weight: bold; color: {INK};">{esc(text['start_title'])}</p>
      <p class="muted-text" style="margin: 8px 0 0; font-family: {SANS}; font-size: 15px; line-height: 1.5; color: {MUTED};">{esc(text['start_body'])}</p>
      <p style="margin: 14px 0 0;">{_button(tag(site + '/signin?' + query), text['start_button'], bg=RED, fg=WHITE, link='sign_in')}</p>
    </td>
  </tr></table>
</td></tr>'''


def profile_card(site, user, badges, streak=None, lang='en'):
    """Avatar, name, best streak, rarest badges and a link to the profile:
    last, above the footer (Emily, 2026-11-29). Someone with no practice yet
    gets start_card() instead."""
    if not streak or not streak.get('best'):
        return start_card(site, user, lang)
    text = _t(lang)
    names = BADGE_NAMES.get(lang, BADGE_NAMES['en'])
    name = user.user_alias if user.user_alias not in (None, '', 'Not set') else None
    avatar = f'<img src="{site}/email/avatar.png" width="40" height="40" alt="" style="display: inline-block; vertical-align: middle; border: 0;">'
    name_html = (f'<span class="ink-text" style="font-family: {HANZI}; font-size: 20px; color: {INK}; vertical-align: middle; padding-left: 8px;">{esc(name)}</span>'
                 if name else '')
    badge_imgs = ''.join(
        f'<img src="{site}/email/badges/{b}.jpg" width="24" height="24" alt="{esc(names[b])}" title="{esc(names[b])}" '
        f'style="display: inline-block; margin: 0 2px;">'
        for b in rarest_badges(badges))
    badge_row = f'<p style="margin: 8px 0 0;">{badge_imgs}</p>' if badge_imgs else ''
    best = (streak or {}).get('best')
    best_row = (f'<p class="muted-text" style="margin: 8px 0 0; font-family: {SANS}; font-size: 14px; color: {MUTED};">'
                f'{esc(text["best"].format(n=best, days="day" if best == 1 else "days"))}</p>') if best else ''
    return f'''
<tr><td style="padding: 24px 24px 0;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
    <td class="card" align="center" style="background: {WHITE}; border: 2px solid {INK}; padding: 20px;">
      <p style="margin: 0;">{avatar}{name_html}</p>
      {best_row}
      {badge_row}
      <p style="margin: 12px 0 0;">{_button(tag(site + '/profile'), text['profile'], link='profile_card')}</p>
    </td>
  </tr></table>
</td></tr>'''


def word_card(site, subscription, word, example=None, lang='en'):
    """One subscribed list's word. `example` is {'zh', 'pinyin', 'en'} or None.
    In immersion (中文) mode the definition is in Chinese where we have one, and
    the example shows no English, as on the site."""
    traditional = subscription.character_set != 'simplified'
    definition = word['definition']
    if lang == 'cn':
        definition = cn_definitions.definition_for(word, traditional) or definition
    hanzi = word['traditional'] if traditional else word['simplified']
    set_mark = '繁' if traditional else '简'
    # One button to today's word card on the profile, in place of quiz /
    # sentence / stroke order (Emily, 2026-11-29).
    button = _button(tag(site + '/profile#today'), _t(lang)['practice'], link='practice')
    return f'''
<tr><td style="padding: 24px 24px 0;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
    <td class="card" align="center" style="background: {WHITE}; border: 2px solid {INK}; padding: 24px;">
      <p class="muted-text" style="margin: 0; font-family: {SANS}; font-size: 12px; font-weight: bold; letter-spacing: 1px; text-transform: uppercase; color: {MUTED};">{esc(subscription.list_name)} · {set_mark}</p>
      <p class="ink-text" style="margin: 6px 0 0; font-family: {HANZI_TC if traditional else HANZI}; font-size: 56px; line-height: 1.2; color: {INK};">{esc(hanzi)}</p>
      <p style="margin: 4px 0 0; font-family: {SANS}; font-size: 20px; color: {RED};">{esc(word['pinyin'])}</p>
      <p class="ink-text" style="margin: 4px 0 0; font-family: {SANS}; font-size: 16px; color: {BODY};">{esc(definition)}</p>
      <p style="margin: 14px 0 0;">{button}</p>
      {_example(example, traditional, lang)}
    </td>
  </tr></table>
</td></tr>'''


def _example(example, traditional, lang='en'):
    # Our own example sentence in place of the YellowBridge / Baidu link
    # (Emily, 2026-11-28): Chinese, pinyin, English, under a thin rule.
    if not example:
        return ''
    return f'''<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top: 16px;"><tr>
        <td style="border-top: 1px solid {MUTED}; padding-top: 12px; text-align: center;">
          <p class="muted-text" style="margin: 0; font-family: {SANS}; font-size: 12px; font-weight: bold; letter-spacing: 1px; text-transform: uppercase; color: {MUTED};">{esc(_t(lang)['example'])}</p>
          <p class="ink-text" style="margin: 6px 0 0; font-family: {HANZI_TC if traditional else HANZI}; font-size: 20px; line-height: 1.4; color: {INK};">{esc(example['zh'])}</p>
          <p style="margin: 2px 0 0; font-family: {SANS}; font-size: 14px; color: {RED};">{esc(example['pinyin'])}</p>
          {'' if lang == 'cn' else f'<p class="ink-text" style="margin: 2px 0 0; font-family: {SANS}; font-size: 14px; color: {BODY};">{esc(example["en"])}</p>'}
        </td>
      </tr></table>'''


def footer(site, unsubscribe_link, lang='en'):
    text = _t(lang)
    return f'''
<tr><td class="muted-text" align="center" style="padding: 28px 24px 32px; font-family: {SANS}; font-size: 13px; line-height: 1.6; color: {MUTED};">
  <p style="margin: 0;">{esc(text['tagline'])} <a href="{esc(tag(site + '/'))}"{_link_tag('footer_site')} style="color: {RED};">haohaotiantian.com</a></p>
  <p style="margin: 0;"><a href="{esc(tag(site + '/profile'))}"{_link_tag('footer_profile')} style="color: {RED};">{esc(text['profile'])}</a> · <a href="{esc(tag(site + '/manage-lists'))}"{_link_tag('manage_lists')} style="color: {RED};">{esc(text['manage'])}</a> · <a ses:no-track href="{esc(unsubscribe_link)}" style="color: {RED};">{esc(text['unsubscribe'])}</a></p>{_english_link(site) if lang == 'cn' else ''}
</td></tr>'''


def _english_link(site):
    """In 中文 emails, a way back in English for anyone who chose 中文 by
    accident (Emily, 2026-12-11). The site saves English to the account
    (?keep=1), so the emails change too; signing in may come first."""
    return (f'\n  <p lang="en" style="margin: 8px 0 0;"><a href="{esc(tag(site + "/profile?lang=en&keep=1"))}"'
            f'{_link_tag("switch_to_english")} style="color: {RED};">Switch these emails to English</a></p>')


def build(site, today, user, word_cards, unsubscribe_link, announcement=None,
          streak=None, rank=None, badges=None, lang='en', on_board=False, rank_week='this'):
    """The whole email. word_cards: the HTML of each word_card(), in order.

    Dark mode (Emily, 2026-11-29): clients that honour prefers-color-scheme or
    [data-ogsc] (Apple Mail, iOS Mail, Outlook) get our own dark theme: deep ink
    page, ink cards with a soft rule, streak card a shade lighter. Gmail on
    Android ignores both and inverts colours itself; for it, the streak card
    and badges no longer carry borders that it turned grey."""
    if not word_cards:
        return None
    body = ''.join([
        header(site, today, lang),
        announcement_card(site, announcement_for(announcement, user, today, lang)),
        streak_card(site, streak, rank, lang, on_board, rank_week),
        ''.join(word_cards),
        profile_card(site, user, badges, streak, lang),
        footer(site, unsubscribe_link, lang),
    ])
    return page(body, _t(lang)['title'], lang)


def page(body, title, lang='en'):
    """The outer frame every email shares: cream page, 600px column, our dark theme."""
    return f'''<!doctype html>
<html lang="{'zh' if lang == 'cn' else 'en'}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark">
<title>{esc(title)}</title>
<style>
:root {{ color-scheme: light dark; supported-color-schemes: light dark; }}
@media (prefers-color-scheme: dark) {{
  .page {{ background: #0F1226 !important; }}
  .card {{ background: {INK} !important; border-color: #4A5070 !important; }}
  .ink-text {{ color: {PAPER} !important; }}
  .muted-text {{ color: #A3A7BC !important; }}
  .card a {{ background: {PAPER} !important; color: {INK} !important; }}
  .ink {{ background: #262D55 !important; }}
}}
[data-ogsc] .page {{ background: #0F1226 !important; }}
[data-ogsc] .card {{ background: {INK} !important; border-color: #4A5070 !important; }}
[data-ogsc] .ink-text {{ color: {PAPER} !important; }}
[data-ogsc] .muted-text {{ color: #A3A7BC !important; }}
</style></head>
<body class="page" style="margin: 0; padding: 0; background: {PAPER};">
<table class="page" role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background: {PAPER};"><tr><td align="center">
<table class="page" role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="width: 100%; max-width: 600px; background: {PAPER};">
{body}
</table>
</td></tr></table>
</body></html>'''


def card(inner, padding=24):
    """A white card with the ink border, as in the daily email."""
    return f'''
<tr><td style="padding: 24px 24px 0;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
    <td class="card" align="center" style="background: {WHITE}; border: 2px solid {INK}; padding: {padding}px;">
      {inner}
    </td>
  </tr></table>
</td></tr>'''


def heading(text):
    return f'<p class="ink-text" style="margin: 0; font-family: {SANS}; font-size: 20px; font-weight: bold; color: {INK};">{esc(text)}</p>'


def paragraph(html_text, muted=False, align='center', size=15, top=12, extra=''):
    """html_text is inserted as is: escape anything from users first."""
    cls, color = ('muted-text', MUTED) if muted else ('ink-text', BODY)
    return (f'<p class="{cls}" style="margin: {top}px 0 0; font-family: {SANS}; font-size: {size}px; '
            f'line-height: 1.5; color: {color}; text-align: {align};{extra}">{html_text}</p>')


def simple_footer(site):
    """Footer for one-off emails (sign-in, feedback): no lists, no unsubscribe."""
    return f'''
<tr><td class="muted-text" align="center" style="padding: 24px 24px 32px; font-family: {SANS}; font-size: 13px; line-height: 1.6; color: {MUTED};">
  <p style="margin: 0;">{esc(TEXT['en']['tagline'])} <a href="{esc(site + '/')}" style="color: {RED};">haohaotiantian.com</a></p>
</td></tr>'''


def simple_email(site, title, cards):
    """A one-off email in the daily email's look: header, cards, short footer."""
    return page(header(site, None, link_tag=None) + ''.join(cards) + simple_footer(site), title)

