# Quickstart

## Deploy order

1. Push this repository first. The next hourly run publishes `athlete_id` and
   `photo_url`; the deployed web app ignores the new fields.
2. Then push strava-app spec 003, which displays the photos.

The first run after deploy refreshes every athlete's photo once (one request per
athlete); later runs add about one request per athlete per day.

## Optional: check what Strava's default photo looks like in your data

This counts the shapes of `athlete.profile` in `tokens.json` without printing any
value. Run it from this directory with the Function's settings exported. It only
reads.

```bash
python - <<'PY'
from collections import Counter
import main_script

main_script.init_clients()
records = main_script.parse_token_records(main_script.token_blob_client.download_blob().readall())
shapes = Counter()
for record in records:
    athlete = record.get("athlete") if isinstance(record, dict) else None
    value = athlete.get("profile") if isinstance(athlete, dict) else None
    if not isinstance(value, str) or not value:
        shapes["missing"] += 1
    elif not value.startswith("https://"):
        shapes["relative or non-https (treated as no photo)"] += 1
    elif main_script.usable_photo_url(value) is None:
        shapes["https default placeholder (treated as no photo)"] += 1
    else:
        shapes["usable https photo"] += 1
print(dict(shapes))
PY
```

If you see many "usable https photo" values that nonetheless show Strava's generic
picture in the browser, report the URL shape (not the full URL) so the placeholder
rule can be extended.
