# Heroes

`GET /heroes`: the signed-in user's heroes and their progress to the next one.
`POST /heroes` with `{"hero": "lin-chong"}`: that hero has been revealed. Returns the same as `GET`, or 404 if they haven't earned that hero.

The rules are at the top of `src/layer/python/heroes_service.py`. While heroes are off for a user, `data` is `{"enabled": false}`.

```json
{
  "enabled": true,
  "heroes": [{"hero": "lin-chong", "earned_on": "2026-12-26", "opened": true}],
  "unopened": 0,
  "total": 18,
  "all_joined": false,
  "next": {"days": 1, "days_needed": 3, "days_left": 2, "first": false},
  "earned_today": false,
  "practiced_today": true
}
```

- `next.days_needed` is 3, or 1 for someone who finished Getting started before heroes launched and has no hero yet: their first practice brings one.
- `started_on`: the day heroes started for this account (launch day for everyone, or earlier for someone they were turned on for). The app announces heroes only to people who joined before it.
- `earned_today`: show the bar as full; `next.days` has already gone back to 0.
- `all_joined`: they have every hero so far. Practice days keep counting toward heroes added later.
