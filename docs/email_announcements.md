# Email Announcements

To include an announcement (new feature release, etc.) in a weekly email, upload a file to the S3 announcements bucket (referred to as VocabAnnouncementsBucket in SAM). 

The file(s) should be titled the date you want to publish the announcements in this format: 2020-07-10.json

The file contents should look like this:

{
  "message": "Check out this new feature!"
}

Note that dates are processed as UTC, for example at 5PM PST it will technically be the next day in UTC.

## Existing vs. new subscribers (redesigned email)

The redesigned email can show a different card to people who have only just joined, so a "new look" message goes only to people who knew the old one:

{
  "title": "A new look and new ways to study",
  "message": "Write your own sentences with each day's word, ...",
  "button_text": "Try it now",
  "button_url": "/profile",
  "campaign": "launch",
  "existing_before": "2026-12-01",
  "for_new": {
    "title": "Put your daily words into practice",
    "message": "Write your own sentences with each day's word, ...",
    "button_text": "Try it out",
    "button_url": "/profile"
  }
}

- People who joined (account created or first list subscribed) before `existing_before` get the main announcement. Without `existing_before`, the cutoff is the email's own date.
- Everyone who joined later gets `for_new`, or no announcement if there is no `for_new`. Its clicks count under the same `campaign`.
- Someone with no join date on record counts as existing.

## 中文 (immersion) mode

Add a `cn` block with `title`, `message` and `button_text` to the announcement, and to `for_new`, to show Chinese to people in 中文 mode. Fields it leaves out, and announcements without one, show in English. Every Chinese string goes through the Chinese reviewer first (`chinese-reviewer.md` in the Project).

## Brand-new subscribers

`for_new` is for people who joined after `existing_before`. They never saw the old site, so it should be a push to start practicing (a streak, badges), not "what's new". `docs/announcements/new-features.json` is the launch example.
