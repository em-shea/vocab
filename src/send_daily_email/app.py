import os
import json
import boto3
import urllib.parse
from random import randint
from datetime import datetime, timezone
from botocore.exceptions import ClientError

import delivery_service
import user_service
import list_word_service
import review_word_service
import practice_service
import progress_service
import streak_service
import public_profile_service
import heroes_service
import email_v2
import example_sentences
from email_message import send_html_email

# region_name specified in order to mock in unit tests
ses_client = boto3.client('ses', region_name=os.environ['AWS_REGION'])
table = boto3.resource('dynamodb', region_name=os.environ['AWS_REGION']).Table(os.environ['TABLE_NAME'])
idempotency_table = boto3.resource('dynamodb', region_name=os.environ['AWS_REGION']).Table(os.environ['IDEMPOTENCY_TABLE'])

CONSUMER = 'SendEmail'


def lambda_handler(event, context):
    """Runs every 15 minutes: emails everyone who has just reached 9 am, or whom an
    earlier run this morning missed (delivery_service)."""
    now = datetime.now(timezone.utc)
    due = []
    for user in user_service.get_all_users():
        day = delivery_service.due_day(user, now) if gets_email(user) else None
        if day and not delivery_service.was_sent(idempotency_table, user, day, CONSUMER):
            due.append((user, day))
    if not due:
        print('Nobody is due an email now.')
        return

    # EMAIL_DESIGN 'v2' is the redesign (email_v2.py), on both stages since cutover.
    v2 = os.environ.get('EMAIL_DESIGN') == 'v2'
    contents = {}
    email_counter = 0
    for user, day in due:
        # Everything for one user is inside the try: a failure for one must not stop
        # the loop for everyone else.
        try:
            if day not in contents:
                contents[day] = day_content(day, v2)
            todays_words, announcement, ranks = contents[day]
            if v2:
                email_content = assemble_v2_content(user, todays_words, announcement, ranks, day)
            else:
                email_content = assemble_html_content(user, todays_words, announcement)
            if email_content is None:
                print(f"No words for any of this user's lists today, skipping - {user.user_id}.")
                continue
            if not delivery_service.claim(idempotency_table, user, day, CONSUMER):
                continue
            campaign = ((announcement or {}).get('campaign') or 'daily') if v2 else None
            try:
                send_email(user, email_content, campaign, v2=v2, day=day)
            except ClientError:
                # SES refused it, so nothing went out: let the next run try again.
                # Any other error may have come after it was sent, so the claim stays.
                delivery_service.release(idempotency_table, user, day, CONSUMER)
                raise
            email_counter += 1
        except Exception as e:
            print(f"Error: Failed to send email - {user.user_id}.")
            print(e)

    print(f"{email_counter} emails sent.")


def gets_email(user):
    """Subscribed to something, not switched to push, and the address confirmed."""
    return (any(s.status == 'subscribed' for s in user.subscriptions)
            and gets_daily_email(user) and getattr(user, 'email_confirmed', True))


def day_content(day, v2):
    """What everyone's email for a date shares: words, announcement and ranks."""
    if v2:
        return get_daily_words(day), get_announcement_data(day), get_weekly_ranks(day)
    return get_daily_words(day), get_announcement(day), None

def get_announcement(day=None):

    file_name = (day or datetime.today()).strftime('%Y-%m-%d') + ".json"

    s3 = boto3.client('s3')

    announcement_file_message = ""

    # An announcement is optional, so any failure here degrades to "no announcement"
    # rather than taking down the day's send (this function has MaximumRetryAttempts: 0)
    try:
        s3_file = s3.get_object(Bucket=os.environ['ANNOUNCEMENTS_BUCKET'], Key=file_name)
        s3_file_content = s3_file['Body'].read().decode('utf-8')
        json_content = json.loads(s3_file_content)
        announcement_file_message = json_content['message']

        # We have an html template file packaged with this function's code which we read here
        # To run unit tests for this function, we need to specify an absolute file path
        abs_dir = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(abs_dir, 'announcements.html')) as fh:
            announcement_html = fh.read()
    except Exception as e:
        print('No announcement rendered for today: ', e)
        return None

    announcement_html = announcement_html.replace("{announcement_message}", announcement_file_message)
    return announcement_html

def get_announcement_data(day=None):
    """The day's announcement JSON for the v2 email: 'message' and optionally
    'title', 'button_text', 'button_url' (a /path on the site) and 'campaign'."""
    file_name = (day or datetime.today()).strftime('%Y-%m-%d') + ".json"
    try:
        s3_file = boto3.client('s3').get_object(Bucket=os.environ['ANNOUNCEMENTS_BUCKET'], Key=file_name)
        data = json.loads(s3_file['Body'].read().decode('utf-8'))
        return data if data.get('message') else None
    except Exception as e:
        print('No announcement for today: ', e)
        return None

def get_weekly_ranks(day=None):
    """{'week': 'this' | 'last', 'ranks': handle -> rank}: this week so far,
    or last week's final ranks on a Monday. Only people who practised that
    week have a rank, and there is no 3-person minimum in the email. Read-only,
    once per run and date. East of the UK, Monday's email goes out before last
    week has ended everywhere, so its ranks can still move a little."""
    try:
        return public_profile_service.email_ranks(table, day)
    except Exception as e:
        print('Leaderboard unavailable for the email: ', e)
        return {'week': 'this', 'ranks': {}}

def pick_word(subscription, todays_words):
    """Today's word for a subscription and its first example sentence (or
    None when we have none), or None when there is no word."""
    todays_list_words = todays_words.get(subscription.list_id) or []
    if len(todays_list_words) == 0:
        print(f"No word set today for list {subscription.list_id}, skipping.")
        return None
    word = todays_list_words[0].get('word')
    if word is None:
        return None
    examples = example_sentences.examples_for(word, subscription.character_set == 'traditional')
    return word, (examples[0] if examples else None)

def assemble_v2_content(user, todays_words, announcement, ranks, day=None):
    day = day or datetime.now(timezone.utc).date()
    site = os.environ['URL']
    lang = email_v2.lang_of(user)  # immersion (中文) mode gets the email in Chinese
    cards = []
    for subscription in user.subscriptions:
        if subscription.status != 'subscribed':
            continue
        picked = pick_word(subscription, todays_words)
        if picked:
            cards.append(email_v2.word_card(site, subscription, *picked, lang=lang))
    if not cards:
        return None

    items = progress_service.activity_items(table, user.user_id)
    zone = practice_service.pick_zone(user.time_zone)
    streak = streak_service.get_streak(items, practice_service.local_day(zone), zone) if items else None
    # For the First hero badge, once heroes launch for everyone.
    heroes = (heroes_service.opened_or_zero(table, user.user_id)
              if heroes_service.on_for_everyone(day) else 0)
    badges = public_profile_service.badges({'Founding tester': user.founding_tester, 'Public handle': user.public_handle}, items,
                                           streak['best'] if streak else 0,
                                           heroes)
    on_board = bool(user.public_profile and user.public_handle)
    rank = (ranks or {}).get('ranks', {}).get(user.public_handle) if on_board else None
    week = (ranks or {}).get('week', 'this')

    first = user.subscriptions[0]
    unsubscribe = (f"{site}/unsub?list={first.list_id}&char={first.character_set}"
                   f"&email={urllib.parse.quote_plus(user.email_address)}")
    return email_v2.build(site, day, user, cards, unsubscribe,
                          announcement=announcement, streak=streak, rank=rank, badges=badges, lang=lang,
                          on_board=on_board, rank_week=week)

def get_daily_words(day):
    print('getting daily words...')
    todays_words = review_word_service.get_review_words(list_id=None, date_range=0, today=day)
    print("words: ", dict(todays_words))
    return dict(todays_words)

def assemble_html_content(user, todays_words, todays_announcement):

    # Appends multiple words into the same email
    # TODO: Order the lists in some way?
    word_content = ""
    for subscription in user.subscriptions:
        if subscription.status == 'subscribed':
            word_content = word_content + assemble_word_html_content(user.email_address, subscription, todays_words)

    # Every subscribed list came back empty - send nothing rather than an email with no words
    if word_content == "":
        return None

    # Open HTML template file
    # To run unit tests, we need to specify an absolute file path
    abs_dir = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(abs_dir, 'email_template.html')) as fh:
        email_template = fh.read()

    # Get first list user is subscribed to and use in unsub link
    url = os.environ['URL']
    email_contents = email_template.replace("{unsubscribe_link}", f"{url}/unsub?list=" + user.subscriptions[0].list_id + "&char=" + user.subscriptions[0].character_set + "&email=" + urllib.parse.quote_plus(user.email_address))
    email_contents = email_contents.replace("{signin_link}", f"{url}/signin?email=" + urllib.parse.quote_plus(user.email_address))

    email_contents = email_contents.replace("{word_contents}", word_content)

    if todays_announcement is not None:
        email_contents = email_contents.replace("{announcement_slot}", todays_announcement)
    else:
        email_contents = email_contents.replace("{announcement_slot}", "")

    return email_contents

def assemble_word_html_content(user_email, subscription, todays_words):
    print('assembling word content...')
    print('list subscription: ', subscription)

    url = os.environ['URL']
    # A list can legitimately have no word today (SetTodaysWords skipped or failed for
    # it, or the list was created after the job ran). Omit that list from the email
    # rather than raising - this loop has no retry.
    todays_list_words = todays_words.get(subscription.list_id) or []
    if len(todays_list_words) == 0:
        print(f"No word set today for list {subscription.list_id}, skipping.")
        return ""

    word = todays_list_words[0].get('word')
    print('selected word, ', word)
    if word is None:
        return ""
    else:
        # Select simplified or traditional character 
        if subscription.character_set == "simplified":
            selected_word = word["simplified"]
        else:
            selected_word = word["traditional"]

        # Hard coding list names and sentence URLs before list database refactor
        if subscription.list_name in ['HSK Level 1', 'HSK Level 2', 'HSK Level 3']:
            example_link = "https://www.yellowbridge.com/chinese/sentsearch.php?word=" + selected_word
        else:
            example_link = "https://fanyi.baidu.com/#zh/en/" + selected_word
        
        abs_dir = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(abs_dir, 'word_template.html')) as fh:
            word_template = fh.read()

        # Hard coding HSK level before list database refactor
        hsk_level = subscription.list_name[-1]

        word_contents = word_template.replace("{word}", selected_word)
        word_contents = word_contents.replace("{pronunciation}", word["pinyin"])
        word_contents = word_contents.replace("{definition}", word["definition"])
        word_contents = word_contents.replace("{link}", example_link)
        word_contents = word_contents.replace("{list}", subscription.list_name)
        word_contents = word_contents.replace("{quiz_link}", f"{url}/quiz?list_id=" + subscription.list_id + "&date_range=30&ques=10&char=" + subscription.character_set)
        word_contents = word_contents.replace("{review_link}", f"{url}/review?list_id=" + subscription.list_id + "&date_range=30&char=" + subscription.character_set)

    return word_contents

def gets_daily_email(user):
    """False once the learner swapped the daily email for push notifications
    (models.User.daily_email). Records without the attribute get the email."""
    return getattr(user, 'daily_email', True) is not False


def send_email(user, email_content, campaign=None, v2=False, day=None):
    day = day or datetime.now(timezone.utc).date()

    if v2:
        subject = email_v2.subject(day, email_v2.lang_of(user))
    else:
        subject = "Daily vocab word - " + day.strftime('%b. %d, %Y')
    return send_html_email(
        ses_client,
        "Haohaotiantian <vocab@haohaotiantian.com>",
        user.email_address,
        subject,
        email_content,
        bulk=True,
        configuration_set=os.environ.get('SES_CONFIGURATION_SET') or None,
        campaign=campaign,
    )
