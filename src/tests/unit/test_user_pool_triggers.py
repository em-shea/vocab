"""Tests for the four Cognito custom-auth trigger lambdas (passwordless OTP flow)."""
import json
import os
import time
import unittest
from unittest import mock

import boto3
import jwt
import pytest

import signup_check
from create_auth_challenge.app import lambda_handler as create_auth_challenge
from define_auth_challenge.app import lambda_handler as define_auth_challenge
from pre_sign_up.app import lambda_handler as pre_sign_up
from verify_auth_challenge_response.app import lambda_handler as verify_auth_challenge

# Set by conftest.py before the handlers import.
OTP_SECRET = os.environ['OTP_SECRET_KEY']


class PreSignUpTest(unittest.TestCase):
    def test_auto_confirms_user(self):
        event = pre_sign_up({"response": {}}, "")
        self.assertTrue(event["response"]["autoConfirmUser"])

    @mock.patch.dict(os.environ, {'SIGNUP_CHECK': 'enforce'})
    def test_enforced_with_a_token(self):
        event = pre_sign_up({"request": {"clientMetadata": {"signupToken": signup_check.new_token()}},
                             "response": {}}, "")
        self.assertTrue(event["response"]["autoConfirmUser"])

    @mock.patch.dict(os.environ, {'SIGNUP_CHECK': 'enforce'})
    def test_enforced_without_a_token_refuses_and_counts(self):
        for request in ({}, {"clientMetadata": None}, {"clientMetadata": {"signupToken": "1.x"}}):
            request["userAttributes"] = {"email": "someone@example.com"}
            with mock.patch('builtins.print') as printed, self.assertRaises(Exception):
                pre_sign_up({"request": request, "response": {}}, "")
            line = printed.call_args.args[0]
            self.assertEqual(json.loads(line)["SignUpsBlocked"], 1)
            self.assertNotIn('@', line)


class DefineAuthChallengeTest(unittest.TestCase):
    def _run(self, request):
        return define_auth_challenge({"request": request, "response": {}}, "")

    def test_user_not_found_fails_auth(self):
        response = self._run({"userNotFound": True})["response"]
        self.assertFalse(response["issueTokens"])
        self.assertTrue(response["failAuthentication"])

    def test_no_session_issues_custom_challenge(self):
        response = self._run({"session": []})["response"]
        self.assertFalse(response["issueTokens"])
        self.assertFalse(response["failAuthentication"])
        self.assertEqual(response["challengeName"], "CUSTOM_CHALLENGE")

    def test_correct_code_issues_tokens(self):
        response = self._run({"session": [
            {"challengeName": "CUSTOM_CHALLENGE", "challengeResult": True},
        ]})["response"]
        self.assertTrue(response["issueTokens"])
        self.assertFalse(response["failAuthentication"])

    def test_wrong_code_under_three_attempts_reissues_challenge(self):
        response = self._run({"session": [
            {"challengeName": "CUSTOM_CHALLENGE", "challengeResult": False},
        ]})["response"]
        self.assertFalse(response["issueTokens"])
        self.assertFalse(response["failAuthentication"])
        self.assertEqual(response["challengeName"], "CUSTOM_CHALLENGE")

    def test_three_failed_attempts_fails_auth(self):
        response = self._run({"session": [
            {"challengeName": "CUSTOM_CHALLENGE", "challengeResult": False},
            {"challengeName": "CUSTOM_CHALLENGE", "challengeResult": False},
            {"challengeName": "CUSTOM_CHALLENGE", "challengeResult": False},
        ]})["response"]
        self.assertFalse(response["issueTokens"])
        self.assertTrue(response["failAuthentication"])


# moto: the sign-in email limit counts sends in IdempotencyTable.
@pytest.mark.usefixtures("idempotency_table")
class CreateAuthChallengeTest(unittest.TestCase):

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_first_attempt_generates_and_emails_code(self, send_mock):
        event = create_auth_challenge({
            "userName": "user1",
            "request": {"session": [], "userAttributes": {"email": "e@test.com"}},
            "response": {},
        }, "")
        response = event["response"]

        self.assertEqual(send_mock.call_count, 1)
        answer = response["privateChallengeParameters"]["answer"]
        self.assertTrue(answer)
        # The code the user must supply is echoed into the challenge metadata.
        self.assertEqual(response["challengeMetadata"], answer)
        # Security: the secret code must NOT leak via publicChallengeParameters,
        # which are returned to the unauthenticated client.
        self.assertNotIn("answer", response["publicChallengeParameters"])
        self.assertNotIn(answer, response["publicChallengeParameters"].values())

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_code_carries_an_expiry_and_binds_the_username(self, send_mock):
        event = create_auth_challenge({
            "userName": "user1",
            "request": {"session": [], "userAttributes": {"email": "e@test.com"}},
            "response": {},
        }, "")
        answer = event["response"]["privateChallengeParameters"]["answer"]

        claims = jwt.decode(answer, OTP_SECRET, algorithms=["HS256"])
        self.assertEqual(claims["u"], "user1")
        # Regression: the payload used to be a bare {'u': username} with no exp,
        # so a user's code never changed and never expired.
        self.assertIn("exp", claims)
        self.assertEqual(claims["exp"] - claims["iat"], 600)

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_code_carries_a_six_digit_code_for_typing(self, send_mock):
        event = create_auth_challenge({
            "userName": "user1",
            "request": {"session": [], "userAttributes": {"email": "e@test.com"}},
            "response": {},
        }, "")
        answer = event["response"]["privateChallengeParameters"]["answer"]
        short_code = jwt.decode(answer, OTP_SECRET, algorithms=["HS256"])["c"]

        self.assertRegex(short_code, r"^\d{6}$")
        # The email shows it, and so does the subject line (the notification).
        email_content, subject_code = send_mock.call_args.args[1:]
        self.assertIn(short_code, email_content)
        self.assertEqual(subject_code, short_code)
        self.assertNotIn(short_code, str(event["response"]["publicChallengeParameters"]))

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_each_sign_in_generates_a_different_code(self, send_mock):
        def _new_code():
            event = create_auth_challenge({
                "userName": "user1",
                "request": {"session": [], "userAttributes": {"email": "e@test.com"}},
                "response": {},
            }, "")
            return event["response"]["privateChallengeParameters"]["answer"]

        # The nonce is what stops one intercepted code working forever.
        self.assertNotEqual(_new_code(), _new_code())

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_repeat_attempt_reuses_existing_code(self, send_mock):
        event = create_auth_challenge({
            "userName": "user1",
            "request": {
                "session": [{"challengeMetadata": "CODE123"}],
                "userAttributes": {"email": "e@test.com"},
            },
            "response": {},
        }, "")

        # No new email on retry; the original code is reused.
        self.assertEqual(send_mock.call_count, 0)
        self.assertEqual(event["response"]["privateChallengeParameters"]["answer"], "CODE123")


def _new_session_event(user_name="user1", email="e@test.com"):
    return {
        "userName": user_name,
        "request": {"session": [], "userAttributes": {"email": email}},
        "response": {},
    }


@pytest.mark.usefixtures("idempotency_table")
class SignInEmailLimitTest(unittest.TestCase):
    """At most 5 sign-in emails per 15 minutes and 20 per day, per user."""

    def _start(self, send_mock, now, user_name="user1"):
        with mock.patch('create_auth_challenge.app._limit_clock', return_value=now):
            return create_auth_challenge(_new_session_event(user_name), "")

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_sixth_email_in_fifteen_minutes_is_not_sent(self, send_mock):
        now = 1_800_000_000 - (1_800_000_000 % 900)  # start of a 15-minute window
        for i in range(6):
            self._start(send_mock, now + i)
        self.assertEqual(send_mock.call_count, 5)

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_throttled_response_looks_like_a_real_one(self, send_mock):
        now = 1_800_000_000 - (1_800_000_000 % 900)
        sent = [self._start(send_mock, now + i) for i in range(5)][-1]
        throttled = self._start(send_mock, now + 5)

        self.assertEqual(send_mock.call_count, 5)
        self.assertNotIn("statusCode", throttled)
        self.assertEqual(set(throttled["response"]), set(sent["response"]))
        self.assertEqual(throttled["response"]["publicChallengeParameters"], {"email": "e@test.com"})
        self.assertTrue(throttled["response"]["privateChallengeParameters"]["answer"])

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_next_fifteen_minute_window_sends_again(self, send_mock):
        now = 1_800_000_000 - (1_800_000_000 % 900)
        for i in range(6):
            self._start(send_mock, now + i)
        self._start(send_mock, now + 900)
        self.assertEqual(send_mock.call_count, 6)

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_at_most_twenty_emails_a_day(self, send_mock):
        day = 1_800_000_000 - (1_800_000_000 % 86400)
        # Three tries in each of 10 separate 15-minute windows: 30 attempts.
        for window in range(10):
            for i in range(3):
                self._start(send_mock, day + window * 900 + i)
        self.assertEqual(send_mock.call_count, 20)

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_limit_is_per_user(self, send_mock):
        now = 1_800_000_000 - (1_800_000_000 % 900)
        for i in range(5):
            self._start(send_mock, now + i, user_name="user1")
        self._start(send_mock, now + 5, user_name="user2")
        self.assertEqual(send_mock.call_count, 6)

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_retry_in_the_same_session_does_not_count(self, send_mock):
        now = 1_800_000_000 - (1_800_000_000 % 900)
        for i in range(5):
            self._start(send_mock, now + i)
        with mock.patch('create_auth_challenge.app._limit_clock', return_value=now + 10):
            event = create_auth_challenge({
                "userName": "user1",
                "request": {
                    "session": [{"challengeMetadata": "CODE123"}],
                    "userAttributes": {"email": "e@test.com"},
                },
                "response": {},
            }, "")
        self.assertEqual(event["response"]["privateChallengeParameters"]["answer"], "CODE123")
        self._start(send_mock, now + 11)
        self.assertEqual(send_mock.call_count, 5)

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_counters_expire_through_the_table_ttl(self, send_mock):
        now = 1_800_000_000 - (1_800_000_000 % 900)
        self._start(send_mock, now)
        table = boto3.resource("dynamodb", region_name="us-east-1").Table(os.environ["IDEMPOTENCY_TABLE"])
        items = table.scan()["Items"]
        self.assertEqual(
            sorted(i["Consumer"].split("#")[0] for i in items), ["15m", "day"])
        for item in items:
            self.assertEqual(item["IdempotencyKey"], "signin-email#user1")
            self.assertGreater(int(item["ExpiresAt"]), now)
        # Counters are keyed by user id only: the address never reaches the table.
        self.assertNotIn("e@test.com", str(items))

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_throttle_log_has_user_id_but_not_address_or_code(self, send_mock):
        now = 1_800_000_000 - (1_800_000_000 % 900)
        for i in range(5):
            self._start(send_mock, now + i)
        with mock.patch('builtins.print') as print_mock:
            with mock.patch('create_auth_challenge.app._limit_clock', return_value=now + 5):
                event = create_auth_challenge(_new_session_event(), "")
        code = event["response"]["privateChallengeParameters"]["answer"]
        throttle_lines = [str(c.args[0]) for c in print_mock.call_args_list
                          if "throttled" in str(c.args[0])]
        self.assertEqual(throttle_lines, ["Sign-in email throttled for user user1."])
        for line in throttle_lines:
            self.assertNotIn("e@test.com", line)
            self.assertNotIn(code, line)

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_email_still_sent_if_the_counter_fails(self, send_mock):
        with mock.patch('create_auth_challenge.app.idempotency_table.update_item',
                        side_effect=Exception("DynamoDB down")):
            create_auth_challenge(_new_session_event(), "")
        self.assertEqual(send_mock.call_count, 1)


class VerifyAuthChallengeResponseTest(unittest.TestCase):

    def _code(self, username="user1", ttl=600, key=None, short_code="482913"):
        issued_at = int(time.time())
        return jwt.encode(
            {"u": username, "iat": issued_at, "exp": issued_at + ttl, "jti": "nonce", "c": short_code},
            key or OTP_SECRET,
            algorithm="HS256",
        )

    def _event(self, challenge_answer, expected_answer=None, user_name="user1"):
        return {
            "userPoolId": "us-east-1_testpool",
            "userName": user_name,
            "request": {
                "privateChallengeParameters": {
                    "answer": expected_answer if expected_answer is not None else challenge_answer
                },
                "challengeAnswer": challenge_answer,
                "session": [],
            },
            "response": {},
        }

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_correct_answer_marks_email_verified(self, cognito_mock):
        event = verify_auth_challenge(self._event(self._code()), "")

        self.assertTrue(event["response"]["answerCorrect"])
        self.assertEqual(cognito_mock.admin_update_user_attributes.call_count, 1)

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_incorrect_answer_is_rejected(self, cognito_mock):
        event = verify_auth_challenge(
            self._event("WRONG", expected_answer=self._code()), ""
        )

        self.assertFalse(event["response"]["answerCorrect"])
        self.assertEqual(cognito_mock.admin_update_user_attributes.call_count, 0)

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_expired_code_is_rejected(self, cognito_mock):
        # Matches the challenge exactly, so a plain string compare would accept it.
        # Only decoding the token catches that it has expired.
        expired = self._code(ttl=-1)

        event = verify_auth_challenge(self._event(expired), "")

        self.assertFalse(event["response"]["answerCorrect"])
        self.assertEqual(cognito_mock.admin_update_user_attributes.call_count, 0)

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_code_issued_for_another_user_is_rejected(self, cognito_mock):
        other_users_code = self._code(username="user2")

        event = verify_auth_challenge(
            self._event(other_users_code, user_name="user1"), ""
        )

        self.assertFalse(event["response"]["answerCorrect"])
        self.assertEqual(cognito_mock.admin_update_user_attributes.call_count, 0)

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_code_signed_with_the_wrong_key_is_rejected(self, cognito_mock):
        forged = self._code(key="not-the-real-secret")

        event = verify_auth_challenge(self._event(forged), "")

        self.assertFalse(event["response"]["answerCorrect"])
        self.assertEqual(cognito_mock.admin_update_user_attributes.call_count, 0)

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_empty_answer_is_rejected(self, cognito_mock):
        event = verify_auth_challenge(self._event("", expected_answer=""), "")

        self.assertFalse(event["response"]["answerCorrect"])
        self.assertEqual(cognito_mock.admin_update_user_attributes.call_count, 0)


    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_typed_six_digit_code_is_accepted(self, cognito_mock):
        event = verify_auth_challenge(
            self._event("482913", expected_answer=self._code()), ""
        )

        self.assertTrue(event["response"]["answerCorrect"])
        self.assertEqual(cognito_mock.admin_update_user_attributes.call_count, 1)

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_typed_code_tolerates_surrounding_spaces(self, cognito_mock):
        event = verify_auth_challenge(
            self._event(" 482913 ", expected_answer=self._code()), ""
        )
        self.assertTrue(event["response"]["answerCorrect"])

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_wrong_six_digit_code_is_rejected(self, cognito_mock):
        event = verify_auth_challenge(
            self._event("000000", expected_answer=self._code()), ""
        )

        self.assertFalse(event["response"]["answerCorrect"])
        self.assertEqual(cognito_mock.admin_update_user_attributes.call_count, 0)

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_typed_code_is_rejected_once_its_link_has_expired(self, cognito_mock):
        event = verify_auth_challenge(
            self._event("482913", expected_answer=self._code(ttl=-1)), ""
        )
        self.assertFalse(event["response"]["answerCorrect"])

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_typed_code_is_rejected_when_the_challenge_belongs_to_another_user(self, cognito_mock):
        event = verify_auth_challenge(
            self._event("482913", expected_answer=self._code(username="user2"), user_name="user1"), ""
        )
        self.assertFalse(event["response"]["answerCorrect"])

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_links_sent_before_codes_existed_still_work_but_take_no_typed_code(self, cognito_mock):
        issued_at = int(time.time())
        old_link = jwt.encode(
            {"u": "user1", "iat": issued_at, "exp": issued_at + 600, "jti": "nonce"},
            OTP_SECRET, algorithm="HS256",
        )
        self.assertTrue(verify_auth_challenge(self._event(old_link), "")["response"]["answerCorrect"])
        self.assertFalse(verify_auth_challenge(
            self._event("482913", expected_answer=old_link), ""
        )["response"]["answerCorrect"])


if __name__ == '__main__':
    unittest.main()


class SignInEmailTest(unittest.TestCase):
    """The sign-in email uses the daily email's look (email_v2)."""

    def test_staging_email_links_to_staging_and_uses_new_frame(self):
        from create_auth_challenge.app import assemble_email_contents
        with mock.patch.dict(os.environ, {'STAGE': 'staging'}):
            html = assemble_email_contents('abc.def-ghi_jkl', '482913')
        self.assertIn('https://staging.haohaotiantian.com/verification?code=abc.def-ghi_jkl', html)
        self.assertIn('https://staging.haohaotiantian.com/signin', html)
        self.assertIn('/email/logo.png', html)
        self.assertIn('#FAF5EA', html)
        self.assertNotIn('#ff4c00', html)
        self.assertIn('482913', html)
        self.assertIn('expire in 10 minutes', html)

    def test_prod_email_links_to_prod(self):
        from create_auth_challenge.app import assemble_email_contents
        with mock.patch.dict(os.environ, {'STAGE': 'prod'}):
            html = assemble_email_contents('abc', '482913')
        self.assertIn('https://haohaotiantian.com/verification?code=abc', html)
        self.assertNotIn('staging.', html)


class SignInSecretsNotLoggedTest(unittest.TestCase):
    """The sign-in token and its 6-digit code must never reach CloudWatch: each
    trigger used to print(event), which put a working code in the logs for 10 minutes."""

    def _printed(self, fn, event):
        with mock.patch('builtins.print') as print_mock:
            fn(event, "")
        return ' '.join(' '.join(str(a) for a in c.args) for c in print_mock.call_args_list)

    def _code(self):
        now = int(time.time())
        return jwt.encode({"u": "user1", "iat": now, "exp": now + 600, "jti": "n", "c": "482913"},
                          OTP_SECRET, algorithm="HS256")

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_create_does_not_log_the_code(self, send_mock):
        event = {"userName": "user1", "request": {"session": [], "userAttributes": {"email": "e@test.com"}},
                 "response": {}}
        logged = self._printed(create_auth_challenge, event)
        answer = event["response"]["privateChallengeParameters"]["answer"]
        self.assertNotIn(answer, logged)
        self.assertNotIn(str(jwt.decode(answer, OTP_SECRET, algorithms=["HS256"])["c"]), logged)

    @mock.patch('create_auth_challenge.app.send_notification_email')
    def test_create_retry_does_not_log_the_code(self, send_mock):
        code = self._code()
        event = {"userName": "user1", "response": {}, "request": {
            "userAttributes": {"email": "e@test.com"},
            "session": [{"challengeName": "CUSTOM_CHALLENGE", "challengeResult": False, "challengeMetadata": code}]}}
        self.assertNotIn(code, self._printed(create_auth_challenge, event))

    def test_define_does_not_log_the_code(self):
        code = self._code()
        event = {"userName": "user1", "response": {}, "request": {"session": [
            {"challengeName": "CUSTOM_CHALLENGE", "challengeResult": False, "challengeMetadata": code}]}}
        self.assertNotIn(code, self._printed(define_auth_challenge, event))

    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_verify_does_not_log_the_code(self, cognito_mock):
        code = self._code()
        event = {"userPoolId": "p", "userName": "user1", "response": {}, "request": {
            "privateChallengeParameters": {"answer": code}, "challengeAnswer": "482913", "session": []}}
        logged = self._printed(verify_auth_challenge, event)
        self.assertNotIn(code, logged)
        self.assertNotIn("482913", logged)


class VerifyMarksEmailConfirmedTest(unittest.TestCase):

    def _code(self):
        now = int(time.time())
        return jwt.encode({"u": "user1", "iat": now, "exp": now + 600, "jti": "n", "c": "482913"},
                          OTP_SECRET, algorithm="HS256")

    def _event(self, answer):
        return {"userPoolId": "p", "userName": "user1", "response": {}, "request": {
            "privateChallengeParameters": {"answer": self._code()}, "challengeAnswer": answer, "session": []}}

    @mock.patch('verify_auth_challenge_response.app.table')
    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_correct_code_marks_the_record_confirmed(self, cognito_mock, table_mock):
        verify_auth_challenge(self._event("482913"), "")
        kwargs = table_mock.update_item.call_args.kwargs
        self.assertEqual(kwargs["Key"], {"PK": "USER#user1", "SK": "USER#user1"})
        self.assertEqual(kwargs["ExpressionAttributeValues"], {":t": True})
        # Never creates a partial record for someone who has not signed up yet.
        self.assertEqual(kwargs["ConditionExpression"], "attribute_exists(PK)")

    @mock.patch('verify_auth_challenge_response.app.table')
    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_wrong_code_does_not(self, cognito_mock, table_mock):
        verify_auth_challenge(self._event("000000"), "")
        table_mock.update_item.assert_not_called()

    @mock.patch('verify_auth_challenge_response.app.table')
    @mock.patch('verify_auth_challenge_response.app.cognito_client')
    def test_a_table_error_does_not_fail_the_sign_in(self, cognito_mock, table_mock):
        table_mock.update_item.side_effect = RuntimeError("boom")
        event = verify_auth_challenge(self._event("482913"), "")
        self.assertTrue(event["response"]["answerCorrect"])
