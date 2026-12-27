"""Keeps bots from signing up (December 2026).

About 40 sign-ups a day used addresses whose owners never asked: each one sent a
stranger a sign-in email. They came from over 100 IP addresses, so a limit per
address would not help, but nearly all claimed a browser that cannot run this
site (Camino, Internet Explorer 6) or one that wraps its name in quotation marks.
From 13 to 27 December the rule below refuses 378 of 379 sign-ups that were
never confirmed, and nobody who went on to practice.

1. The subscribe form asks GET /signup_token. The answer is a token, unless the
   request's User-Agent is not a browser that could be showing the form.
2. The form passes the token to Cognito sign-up as ClientMetadata, and the
   PreSignUp trigger refuses a sign-up without a valid one, so no account is made
   and no email goes out. Calling Cognito directly is refused the same way.

This is a filter, not a CAPTCHA: a bot that sends a current User-Agent and fetches
a token gets through. The SignUpsBlocked and UnconfirmedSignUps metrics on the
dashboard show whether that starts to happen.
"""
import hashlib
import hmac
import os
import re
import time

METADATA_KEY = 'signupToken'
TOKEN_TTL_SECONDS = 600
# Oldest versions that can run the site, with some room to spare.
MIN_CHROME = 80
MIN_FIREFOX = 78
MIN_WEBKIT = 605


def plausible_browser(user_agent):
    """Whether this User-Agent could be a browser showing the subscribe form."""
    ua = user_agent or ''
    if not ua or ua[0] in '"\'' or 'Headless' in ua:
        return False
    # Edge, Opera, Samsung Internet and Android's in-app browsers all say Chrome.
    chrome = re.search(r'(?:Chrome|Chromium|CriOS)/(\d+)', ua)
    if chrome:
        return int(chrome[1]) >= MIN_CHROME
    firefox = re.search(r'(?:Firefox|FxiOS)/(\d+)', ua)
    if firefox:
        return int(firefox[1]) >= MIN_FIREFOX
    # Safari, and in-app browsers on Apple devices, which may not say Safari.
    webkit = re.search(r'AppleWebKit/(\d+)', ua)
    return bool(webkit and int(webkit[1]) >= MIN_WEBKIT and re.search(r'iPhone|iPad|iPod|Macintosh', ua))


def _sign(issued_at):
    # The 'signup-token:' prefix keeps this apart from the sign-in codes, which
    # are signed with the same secret.
    return hmac.new(os.environ['OTP_SECRET_KEY'].encode(), f'signup-token:{issued_at}'.encode(),
                    hashlib.sha256).hexdigest()


def new_token():
    issued_at = str(int(time.time()))
    return f'{issued_at}.{_sign(issued_at)}'


def valid_token(token):
    issued_at, _, signature = str(token or '').partition('.')
    if not re.fullmatch(r'[0-9]{1,12}', issued_at):
        return False
    if not hmac.compare_digest(signature.encode(), _sign(issued_at).encode()):
        return False
    return 0 <= time.time() - int(issued_at) <= TOKEN_TTL_SECONDS
