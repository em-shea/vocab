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

# How long an emailed sign-in code stays valid.
OTP_TTL_SECONDS = 600

def lambda_handler(event, context):

    response = event.get('response')
    print(response)
    request = event.get('request')
    session = request.get('session')
    user_email = request.get('userAttributes').get('email')

    # Generate a sign-in code if this is the first attempt
    if (not session) or len(session) == 0:
        secret_login_code = generate_login_code(event)
        try:
            short_code = short_code_of(secret_login_code)
            email_content = assemble_email_contents(secret_login_code, short_code)
            send_notification_email(user_email, email_content, short_code)
        except Exception as e:
            print(f"Error: Failed to send sign-in code - { user_email }.")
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

    print(event)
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
