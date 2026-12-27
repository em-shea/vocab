# Sign-up token

`GET /signup_token`: public. The subscribe form calls it just before signing someone up and passes `data.token` to Cognito's sign-up as `ClientMetadata.signupToken`. Valid for 10 minutes. 403 if the request's User-Agent isn't a browser that can run the site.

The PreSignUp trigger refuses a sign-up without a valid token when its `SIGNUP_CHECK` is `enforce`; with `log` it only counts them (`SignUpsBlocked` on the dashboard). The reasons are at the top of `src/layer/python/signup_check.py`.
