"""Create, show or delete the app's Strava webhook subscription (spec 013).

Strava allows one subscription per app. Run it from your own computer with the
same STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET as the Function, and, for
`create`, the STRAVA_WEBHOOK_VERIFY_TOKEN already saved in the Function App:

    python manage_webhook_subscription.py create https://<function-app>/api/strava/webhook
    python manage_webhook_subscription.py show
    python manage_webhook_subscription.py delete <subscription id>

`create` makes Strava call the receiver at once to check the verify token, so
deploy the Function and save the setting first. Save the printed ID as
STRAVA_WEBHOOK_SUBSCRIPTION_ID in the Function App.
"""

import os
import sys

import requests

URL = "https://www.strava.com/api/v3/push_subscriptions"


def setting(name):
    value = os.getenv(name)
    if not value:
        sys.exit(f"Set the {name} environment variable first.")
    return value


def credentials():
    return {'client_id': setting('STRAVA_CLIENT_ID'),
            'client_secret': setting('STRAVA_CLIENT_SECRET')}


def main(argv):
    command = argv[1] if len(argv) > 1 else ''
    if command == 'create' and len(argv) == 3:
        response = requests.post(URL, data=dict(
            credentials(), callback_url=argv[2],
            verify_token=setting('STRAVA_WEBHOOK_VERIFY_TOKEN')), timeout=30)
    elif command == 'show' and len(argv) == 2:
        response = requests.get(URL, params=credentials(), timeout=30)
    elif command == 'delete' and len(argv) == 3:
        response = requests.delete(f"{URL}/{argv[2]}", params=credentials(), timeout=30)
    else:
        sys.exit(__doc__)
    print(response.status_code, response.text)
    if command == 'create' and response.ok:
        print(f"Save STRAVA_WEBHOOK_SUBSCRIPTION_ID={response.json().get('id')} in the Function App.")
    return 0 if response.ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
