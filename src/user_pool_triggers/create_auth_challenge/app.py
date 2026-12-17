import os
import jwt
import time
import uuid
import boto3
import secrets
import urllib.parse

import email_v2

from email_message import send_html_email

ses_client = boto3.client('ses', region_name=os.environ['AWS_REGION'])
idempotency_table = boto3.resource('dynamodb', region_name=os.environ['AWS_REGION']).Table(os.environ['IDEMPOTENCY_TABLE'])

# How long an emailed sign-in code stays valid.
OTP_TTL_SECONDS = 600

# Per-user limit on sign-in code emails.
#
# Every InitiateAuth starts a new session and, without a limit, sends one SES
# email. In December 2026 one account got 222 of them in two days, up to 80 in
# two minutes, from something calling the sign-in flow over and over.
#
# A user gets at most 5 emails per 15-minute window and 20 per UTC day. Each new
# session adds one to a counter per window in IdempotencyTable (key
# "signin-email#<user id>", Consumer "15m#<window start>" / "day#<date>"); the
# items carry ExpiresAt, the table's TTL attribute, so they clean themselves up.
# Windows are fixed, not sliding, so up to 10 can go out across one 15-minute
# boundary; that is fine for this purpose. Attempts over the limit still count.
#
# Over the limit, no email is sent but the challenge is returned as usual, so the
# caller cannot tell a throttled send from a real one (and cannot use the
# difference to learn which addresses have accounts). A real user who hits the
# limit can still use the last code they got, until it expires.
#
# If the counter cannot be read or written, the email is sent anyway: a DynamoDB
# problem should not stop people signing in.
SIGNIN_EMAIL_LIMITS = (
    # (window name, window length in seconds, most emails per window)
    ('15m', 15 * 60, 5),
    ('day', 24 * 60 * 60, 20),
)
SIGNIN_EMAIL_KEY_PREFIX = 'signin-email#'

def lambda_handler(event, context):

    response = event.get('response')
    request = event.get('request')
    session = request.get('session')
    user_email = request.get('userAttributes').get('email')

    # Generate a sign-in code if this is the first attempt
    if (not session) or len(session) == 0:
        secret_login_code = generate_login_code(event)
        user_id = event.get('userName')
        try:
            if signin_email_allowed(user_id):
                short_code = short_code_of(secret_login_code)
                email_content = assemble_email_contents(secret_login_code, short_code)
                send_notification_email(user_email, email_content, short_code)
            else:
                # Same response as a real send (see SIGNIN_EMAIL_LIMITS).
                # Log only the user id: never the address or the code.
                print(f"Sign-in email throttled for user {user_id}.")
        except Exception as e:
            print(f"Error: Failed to send sign-in code - user {event.get('userName')}.")
            print(e)
            return {
                'statusCode': 502,
                'headers': {
                    'Access-Control-Allow-Methods': 'POST,OPTIONS',
                    'Access-Control-Allow-Origin': '*',
                },
                'body': '{"success" : false}'
            }
    # If this is a 2nd or 3rd attempt, reuse existing code
    # to give the user a chance if they accidentally miskeyed the code
    else: 
        previous_challenge = session[0]
        secret_login_code = previous_challenge.get('challengeMetadata')
    
    response.update({
        'privateChallengeParameters': {'answer': secret_login_code},
        'challengeMetadata': secret_login_code,
        # publicChallengeParameters is returned to the (unauthenticated) client that
        # started the auth flow, so it must NOT contain the secret login code — that
        # code is delivered only via email. Exposing it here would let any caller
        # obtain the code without access to the inbox, defeating passwordless auth.
        'publicChallengeParameters': {
            'email': user_email
        }
    })

    # Never print(event): it carries the sign-in token and code (privateChallengeParameters,
    # challengeMetadata, challengeAnswer), which would let anyone who can read the logs
    # sign in as this user for the next 10 minutes.
    print({'trigger': event.get('triggerSource'), 'user': event.get('userName'),
            'attempt': len(session or []) + 1})
    return event

def generate_login_code(event):

    # user_pool_id = event.get('userPoolId')
    username = event.get('userName')
    key = os.environ['OTP_SECRET_KEY']
    issued_at = int(time.time())

    # The 6-digit code is for typing by hand. An app added to an iPhone's Home
    # Screen keeps its own storage, apart from Safari, and emailed links always
    # open in Safari or the mail app's browser, so the link can never finish a
    # sign-in the installed app started. Typing the code into the app can.
    # It rides inside the signed token, so a retry that reuses the token (see
    # above) reuses the code, and verify_auth_challenge_response reads it back
    # from the token. Three wrong tries end the session (define_auth_challenge).
    short_code = f"{secrets.randbelow(10**6):06d}"

    # The payload was previously just {'u': username}, which is constant per user:
    # every sign-in produced the identical code, and with no exp claim that code
    # stayed valid forever. The nonce makes each code single-use in practice and
    # exp bounds its lifetime (enforced in verify_auth_challenge_response).
    encoded = jwt.encode({
        # 'user_pool_id': user_pool_id,
        'u' : username,
        'iat': issued_at,
        'exp': issued_at + OTP_TTL_SECONDS,
        'jti': str(uuid.uuid4()),
        'c': short_code
        }, key, algorithm="HS256")

    # Deliberately not logged - this is the secret the user receives by email
    return encoded

def _limit_clock():
    """Current time for the sign-in email limit (its own so tests can move it)."""
    return int(time.time())


def signin_email_allowed(user_id):
    """Count one sign-in email for user_id; False if it would go over a limit.

    See SIGNIN_EMAIL_LIMITS for the limits and why. Attempts are counted even
    when no email goes, so a caller that keeps going stays blocked until the
    window ends. Fails open: if DynamoDB errors, the email goes.
    """
    if not user_id:
        return True
    now = _limit_clock()
    allowed = True
    try:
        for name, length, limit in SIGNIN_EMAIL_LIMITS:
            window_start = now - (now % length)
            result = idempotency_table.update_item(
                Key={
                    'IdempotencyKey': SIGNIN_EMAIL_KEY_PREFIX + user_id,
                    'Consumer': f'{name}#{window_start}',
                },
                UpdateExpression='ADD SendCount :one SET ExpiresAt = if_not_exists(ExpiresAt, :expires)',
                ExpressionAttributeValues={
                    ':one': 1,
                    # Kept a window past its end; DynamoDB TTL deletes it later.
                    ':expires': window_start + 2 * length,
                },
                ReturnValues='UPDATED_NEW',
            )
            if int(result['Attributes']['SendCount']) > limit:
                allowed = False
    except Exception as e:
        print(f"Sign-in email limit check failed for user {user_id}; sending anyway.")
        print(e)
        return True
    return allowed

SITES = {
    'staging': 'https://staging.haohaotiantian.com',
    'prod': 'https://haohaotiantian.com',
}


def short_code_of(secret_login_code):
    """The 6-digit code carried in a sign-in token this Lambda signed."""
    claims = jwt.decode(secret_login_code, os.environ['OTP_SECRET_KEY'], algorithms=["HS256"])
    return claims['c']


def assemble_email_contents(secret_login_code, short_code):
    """The sign-in email, in the daily email's look (email_v2)."""
    site = SITES[os.environ["STAGE"]]
    login_link = site + '/verification?code=' + urllib.parse.quote(secret_login_code, safe='')
    # The code is a JWT (letters, digits, '-', '_', '.'), so quoting leaves it unchanged.
    inner = (
        email_v2.heading('Sign in to Haohaotiantian')
        + f'<p style="margin: 16px 0 0;">{email_v2._button(login_link, "Sign in", bg=email_v2.RED, fg=email_v2.WHITE)}</p>'
        + email_v2.paragraph('Or type this code into the Haohaotiantian app:', top=20)
        + email_v2.paragraph(
            email_v2.esc(short_code), size=32, top=8,
            extra=" font-family: 'Courier New', Courier, monospace; font-weight: bold; letter-spacing: 6px;")
        + email_v2.paragraph('The link and code expire in 10 minutes.', muted=True, size=14, top=16)
        + email_v2.paragraph(
            f'Link expired? <a href="{email_v2.esc(site + "/signin")}" style="color: {email_v2.RED};">Get a new one</a>.',
            muted=True, size=14, top=4)
        + email_v2.paragraph("Didn't ask to sign in? You can ignore this email.", muted=True, size=14, top=4)
    )
    return email_v2.simple_email(site, 'Sign in to Haohaotiantian', [email_v2.card(inner)])

def send_notification_email(user_email, email_content, short_code):

    # The code in the subject shows in the phone's notification, so it can be
    # typed into the app without opening the email.
    subject_line = f"Your Haohaotiantian sign-in code is {short_code}"
    return send_html_email(
        ses_client,
        "Haohaotiantian <signin@haohaotiantian.com>",
        user_email,
        subject_line,
        email_content,
    )
