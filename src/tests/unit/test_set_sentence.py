import json

import unittest
from unittest import mock

from datetime import date, timedelta, timezone, datetime

from set_sentence.app import lambda_handler, sentence_date, MAX_DAYS_BACK

def mocked_update_sentence(cognito_id, body, date):
    return

class SetSentenceTest(unittest.TestCase):

    @mock.patch('set_sentence.app.update_sentence', side_effect=mocked_update_sentence)
    def test_create_new_sentence(self, update_sentence_mock):

        event_body = {
            "list_id": "123",
            "character_set": "simplified",
            "sentence": "我喜欢学习汉语。",
            "sentence_id":""
        }
        response = lambda_handler(self.sub_apig_event(json.dumps(event_body)), "")
        body = json.loads(response["body"])

        self.assertEqual(update_sentence_mock.call_count, 1)
        self.assertEqual(response["statusCode"], 200)
        self.assertTrue(body["success"])
        # An empty sentence_id triggers server-side id generation.
        saved_body = update_sentence_mock.call_args.args[1]
        self.assertNotEqual(saved_body["sentence_id"], "")

    @mock.patch('set_sentence.app.update_sentence', side_effect=mocked_update_sentence)
    def test_update_existing_sentence(self, update_sentence_mock):

        event_body = {
            "list_id": "123",
            "character_set": "simplified",
            "sentence_id":"123",
            "sentence": "我喜欢学习汉语。"
        }
        response = lambda_handler(self.sub_apig_event(json.dumps(event_body)), "")

        self.assertEqual(update_sentence_mock.call_count, 1)
        self.assertEqual(response["statusCode"], 200)
        # An existing sentence_id is preserved, not regenerated.
        saved_body = update_sentence_mock.call_args.args[1]
        self.assertEqual(saved_body["sentence_id"], "123")


    @mock.patch('set_sentence.app.update_sentence', side_effect=mocked_update_sentence)
    def test_past_word_is_filed_under_its_own_date(self, update_sentence_mock):
        # get_user_activity pairs a sentence with its word by date and word id,
        # so a sentence for an earlier word must carry that word's date.
        word_date = (datetime.now(timezone.utc).date() - timedelta(days=3)).isoformat()
        event_body = {"list_id": "123", "character_set": "simplified", "sentence": "我喜欢学习汉语。",
                      "sentence_id": "abc", "date": word_date}
        response = lambda_handler(self.sub_apig_event(json.dumps(event_body)), "")
        body = json.loads(response["body"])

        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(update_sentence_mock.call_args.args[2], word_date)
        self.assertEqual(body["data"], {"sentence_id": "abc", "date": word_date})

    @mock.patch('set_sentence.app.update_sentence', side_effect=mocked_update_sentence)
    def test_no_date_means_today(self, update_sentence_mock):
        event_body = {"list_id": "123", "character_set": "simplified", "sentence": "好。", "sentence_id": "abc"}
        lambda_handler(self.sub_apig_event(json.dumps(event_body)), "")
        self.assertEqual(update_sentence_mock.call_args.args[2], datetime.now(timezone.utc).date().isoformat())

    @mock.patch('set_sentence.app.update_sentence', side_effect=mocked_update_sentence)
    def test_bad_dates_are_refused_and_nothing_is_saved(self, update_sentence_mock):
        today = datetime.now(timezone.utc).date()
        # Tomorrow is fine: it has already begun east of UTC.
        for bad in [(today + timedelta(days=2)).isoformat(),
                    (today - timedelta(days=MAX_DAYS_BACK + 1)).isoformat(),
                    "21/11/2026", "yesterday"]:
            event_body = {"list_id": "123", "character_set": "simplified", "sentence": "好。", "sentence_id": "abc", "date": bad}
            response = lambda_handler(self.sub_apig_event(json.dumps(event_body)), "")
            self.assertEqual(response["statusCode"], 400, bad)
        self.assertEqual(update_sentence_mock.call_count, 0)

    def test_sentence_date_limits(self):
        today = date(2026, 11, 21)
        self.assertEqual(sentence_date(None, today), "2026-11-21")
        self.assertEqual(sentence_date("2026-11-21", today), "2026-11-21")
        self.assertEqual(sentence_date("2026-10-22", today), "2026-10-22")
        with self.assertRaises(ValueError):
            sentence_date("2026-10-21", today)

    def sub_apig_event(self, event_body):
        return {
            "resource":"/sentence",
            "path":"/sentence",
            "body":event_body,
            "httpMethod":"POST",
            "headers":{
                "Accept":"application/json, text/plain, */*",
                "accept-encoding":"gzip, deflate, br",
                "Accept-Language":"en-US,en;q=0.9,zh-CN;q=0.8,zh-HK;q=0.7,zh-MO;q=0.6,zh;q=0.5",
                "Authorization":"eyJraWQiOiJq1231235fOwKv46JpjurGKzvma17eqCoaw",
                "CloudFront-Forwarded-Proto":"https",
                "CloudFront-Is-Desktop-Viewer":"true",
                "CloudFront-Is-Mobile-Viewer":"false",
                "CloudFront-Is-SmartTV-Viewer":"false",
                "CloudFront-Is-Tablet-Viewer":"false",
                "CloudFront-Viewer-Country":"IE",
                "Host":"api.haohaotiantian.com",
                "origin":"http://localhost:8080",
                "Referer":"http://localhost:8080/",
                "sec-ch-ua":"\" Not;A Brand\";v=\"99\", \"Google Chrome\";v=\"91\", \"Chromium\";v=\"91\"",
                "sec-ch-ua-mobile":"?0",
                "sec-fetch-dest":"empty",
                "sec-fetch-mode":"cors",
                "sec-fetch-site":"cross-site",
                "User-Agent":"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.114 Safari/537.36",
                "Via":"2.0 f8591238.cloudfront.net (CloudFront)",
                "X-Amz-Cf-Id":"rex4fmbUq5pvK123fj5bGvpw==",
                "X-Amzn-Trace-Id":"Root=1-60e123b7e7b70",
                "X-Forwarded-For":"123",
                "X-Forwarded-Port":"123",
                "X-Forwarded-Proto":"https"
            },
            "multiValueHeaders":{
                "Accept":[
                    "application/json, text/plain, */*"
                ],
                "accept-encoding":[
                    "gzip, deflate, br"
                ],
                "Accept-Language":[
                    "en-US,en;q=0.9,zh-CN;q=0.8,zh-HK;q=0.7,zh-MO;q=0.6,zh;q=0.5"
                ],
                "Authorization":[
                    "eyJraWQiOiJqVmhFdEN4Y123vZ25pdG123GKzvma17eqCoaw"
                ],
                "CloudFront-Forwarded-Proto":[
                    "https"
                ],
                "CloudFront-Is-Desktop-Viewer":[
                    "true"
                ],
                "CloudFront-Is-Mobile-Viewer":[
                    "false"
                ],
                "CloudFront-Is-SmartTV-Viewer":[
                    "false"
                ],
                "CloudFront-Is-Tablet-Viewer":[
                    "false"
                ],
                "CloudFront-Viewer-Country":[
                    "IE"
                ],
                "Host":[
                    "api.haohaotiantian.com"
                ],
                "origin":[
                    "http://localhost:8080"
                ],
                "Referer":[
                    "http://localhost:8080/"
                ],
                "sec-ch-ua":[
                    "\" Not;A Brand\";v=\"99\", \"Google Chrome\";v=\"91\", \"Chromium\";v=\"91\""
                ],
                "sec-ch-ua-mobile":[
                    "?0"
                ],
                "sec-fetch-dest":[
                    "empty"
                ],
                "sec-fetch-mode":[
                    "cors"
                ],
                "sec-fetch-site":[
                    "cross-site"
                ],
                "User-Agent":[
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.114 Safari/537.36"
                ],
                "Via":[
                    "2.0 123.cloudfront.net (CloudFront)"
                ],
                "X-Amz-Cf-Id":[
                    "rex4fmbU123BVnGAOV9sfj5bGvpw=="
                ],
                "X-Amzn-Trace-Id":[
                    "Root=1-60e6d123b70"
                ],
                "X-Forwarded-For":[
                    "123"
                ],
                "X-Forwarded-Port":[
                    "443"
                ],
                "X-Forwarded-Proto":[
                    "https"
                ]
            },
            "queryStringParameters":"None",
            "multiValueQueryStringParameters":"None",
            "pathParameters":"None",
            "stageVariables":"None",
            "requestContext":{
                "resourceId":"123",
                "authorizer":{
                    "claims":{
                        "sub":"123123123",
                        "aud":"123123",
                        "email_verified":"true",
                        "event_id":"cc6a7b68-e1bc-417b-9344-123",
                        "token_use":"id",
                        "auth_time":"1625312024",
                        "iss":"https://cognito-idp.us-east-1.amazonaws.com/us-east-1_123",
                        "cognito:username":"123123123",
                        "exp":"Thu Jul 08 11:38:59 UTC 2021",
                        "iat":"Thu Jul 08 10:38:59 UTC 2021",
                        "email":"test@email.com"
                    }
                },
                "resourcePath":"/user_data",
                "httpMethod":"GET",
                "extendedRequestId":"CJZWoF123FT_Q=",
                "requestTime":"08/Jul/2021:10:38:59 +0000",
                "path":"/user_data",
                "accountId":"123",
                "protocol":"HTTP/1.1",
                "stage":"Prod",
                "domainPrefix":"api",
                "requestTimeEpoch":123,
                "requestId":"11875c1237fec0aab",
                "identity":{
                    "cognitoIdentityPoolId":"None",
                    "accountId":"None",
                    "cognitoIdentityId":"None",
                    "caller":"None",
                    "sourceIp":"54",
                    "principalOrgId":"None",
                    "accessKey":"None",
                    "cognitoAuthenticationType":"None",
                    "cognitoAuthenticationProvider":"None",
                    "userArn":"None",
                    "userAgent":"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.114 Safari/537.36",
                    "user":"None"
                },
                "domainName":"api.haohaotiantian.com",
                "apiId":"123"
            },
            "isBase64Encoded":False
            }

    if __name__ == '__main__':
        unittest.main()