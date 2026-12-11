#!/usr/bin/env bash
# Staging daily email test (2026-12-11). Run from the repo root after `awsp em`:
#     bash scripts/staging_email_test.sh you@example.com [another@example.com]
# 1. Sends every sample daily email, with the new-features announcement, to the
#    addresses given ("[Test] <sample>" subjects; nothing in DynamoDB is touched).
# 2. Uploads the announcement to the STAGING announcements bucket, dated for
#    the next 20:00 UTC send, so the real staging daily email carries it.
#    Staging only; prod is never touched. Writes one S3 object.
set -euo pipefail
[ $# -ge 1 ] || { sed -n 2,9p "$0"; exit 1; }
PY=${PY:-.venv/bin/python}
FILE=docs/announcements/new-features.json

"$PY" scripts/send_test_emails.py "$@" --announcement "$FILE" --send

BUCKET=hhtt-email-announcements-staging  # template.yaml: hhtt-email-announcements-${Stage}
# The daily email goes at 20:00 UTC: after that, use tomorrow's date.
if [ "$(date -u +%H)" -ge 20 ]; then
  DAY=$(date -u -v+1d +%F 2>/dev/null || date -u -d tomorrow +%F)
else
  DAY=$(date -u +%F)
fi
echo "Uploading $FILE to s3://$BUCKET/$DAY.json (staging)"
aws s3 cp "$FILE" "s3://$BUCKET/$DAY.json" --content-type application/json
