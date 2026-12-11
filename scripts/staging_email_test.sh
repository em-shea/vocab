#!/usr/bin/env bash
# Staging daily email test (2026-12-11). Run from the repo root after `awsp em`:
#     bash scripts/staging_email_test.sh you@example.com [another@example.com]
# 1. Sends every sample daily email, with the new-features announcement, to the
#    addresses given ("[Test] <sample>" subjects; nothing in DynamoDB is touched).
# 2. Uploads the announcement to the STAGING announcements bucket for today's
#    UTC date, so tonight's real staging daily email (20:00 UTC) carries it.
#    Staging only; prod is never touched. Writes one S3 object.
set -euo pipefail
[ $# -ge 1 ] || { sed -n 2,9p "$0"; exit 1; }
PY=${PY:-.venv/bin/python}
FILE=docs/announcements/new-features.json

"$PY" scripts/send_test_emails.py "$@" --announcement "$FILE" --send

BUCKET=hhtt-email-announcements-staging  # template.yaml: hhtt-email-announcements-${Stage}
DAY=$(date -u +%F)
echo "Uploading $FILE to s3://$BUCKET/$DAY.json (staging)"
aws s3 cp "$FILE" "s3://$BUCKET/$DAY.json" --content-type application/json
