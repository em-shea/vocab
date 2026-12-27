import json
import time
from unittest import mock

import pytest

import signup_check
from signup_token.app import lambda_handler

CHROME = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36'

REAL = [
    CHROME,
    'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Mobile Safari/537.36',
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.2 Mobile/15E148 Safari/604.1',
    # An in-app browser on an iPhone (no "Safari"), Chrome and Firefox on an iPhone.
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148',
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/158.0.0.0 Mobile/15E148 Safari/604.1',
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) FxiOS/150.0 Mobile/15E148 Safari/605.1.15',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.3 Safari/605.1.15',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:162.0) Gecko/20100101 Firefox/162.0',
    'Mozilla/5.0 (Android 17; Mobile; rv:162.0) Gecko/162.0 Firefox/162.0',
]
# The kinds seen on the bot sign-ups.
FAKE = [
    None, '', 'python-requests/2.32', f'"{CHROME}"', CHROME.replace('Chrome/', 'HeadlessChrome/'),
    'Mozilla/5.0 (Macintosh; U; PPC Mac OS X Mach-O; en-US; rv:1.8.0.1) Gecko/20060307 Camino/1.0',
    'Mozilla/5.0 (Macintosh; U; PPC Mac OS X 10.4; en; rv:1.9.2.24) Gecko/20111114 Camino/2.1 (like Firefox/3.6.24)',
    'Mozilla/4.0 (compatible; MSIE 6.0; AOL 7.0; Windows NT 5.0)',
    'Mozilla/5.0 (X11; U; Linux; pt-PT) AppleWebKit/523.15 (KHTML, like Gecko, Safari/419.3)  Arora/0.4',
]


def ask(user_agent):
    # As API Gateway sends it: 'identity' has lost any quotation marks.
    result = lambda_handler({'headers': {'User-Agent': user_agent} if user_agent else None,
                             'requestContext': {'identity': {'userAgent': (user_agent or '').strip('"') or None}}}, None)
    return result['statusCode'], json.loads(result['body'])['data']


@pytest.mark.parametrize('user_agent', REAL)
def test_real_browsers_get_a_token(user_agent):
    status, data = ask(user_agent)
    assert status == 200
    assert signup_check.valid_token(data['token'])


@pytest.mark.parametrize('user_agent', FAKE)
def test_others_do_not(user_agent):
    assert ask(user_agent) == (403, None)


def test_token_expires_and_cannot_be_changed():
    token = signup_check.new_token()
    issued_at, signature = token.split('.')
    assert not signup_check.valid_token(f'{int(issued_at) + 1}.{signature}')
    for bad in (None, '', 'x', '.', issued_at, f'{issued_at}.', f'{issued_at}.é', f'²³.{signature}'):
        assert not signup_check.valid_token(bad)
    with mock.patch('signup_check.time.time', return_value=time.time() + 601):
        assert not signup_check.valid_token(token)
