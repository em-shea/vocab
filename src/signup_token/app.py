import api_response
import signup_check


# GET /signup_token - public. The subscribe form asks for this just before signing
# someone up; see signup_check for what it is for. Reads and writes nothing.
def lambda_handler(event, context):
    # The User-Agent API Gateway received, not anything the page reports.
    user_agent = ((event.get('requestContext') or {}).get('identity') or {}).get('userAgent')
    if not signup_check.plausible_browser(user_agent):
        return api_response.response(403, "Unsupported browser.")
    return api_response.response(200, "Token issued.", {'token': signup_check.new_token()})
