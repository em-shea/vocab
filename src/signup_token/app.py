import api_response
import signup_check


# GET /signup_token - public. The subscribe form asks for this just before signing
# someone up; see signup_check for what it is for. Reads and writes nothing.
def lambda_handler(event, context):
    # The User-Agent as sent, not anything the page reports. Both copies have to pass:
    # API Gateway drops quotation marks around the one in 'identity', and those
    # marks are how many of the bots give themselves away.
    identity = (event.get('requestContext') or {}).get('identity') or {}
    sent = [v for k, v in (event.get('headers') or {}).items() if k.lower() == 'user-agent']
    if not all(signup_check.plausible_browser(ua) for ua in [identity.get('userAgent'), *sent]):
        return api_response.response(403, "Unsupported browser.")
    return api_response.response(200, "Token issued.", {'token': signup_check.new_token()})
