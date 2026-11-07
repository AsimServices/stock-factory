"""One-time Google Drive OAuth setup. Run this ON YOUR PC (it opens a browser):

    uv run --no-project --python 3.12 --with google-auth-oauthlib python cloud/tools/drive_auth.py

Before running (Google Cloud console, see cloud/README.md section 1.1):
  1. Create/pick a project, enable the "Google Drive API".
  2. Configure the OAuth consent screen and PUBLISH it to "In production"
     (a consent screen left in "Testing" expires refresh tokens after 7 days).
  3. Create an OAuth client of type "Desktop app"; note its client id/secret
     (or download the client_secret_*.json and pass it with --client-json).

The script prints the three lines to paste into cloud/.env:
GOOGLE_OAUTH_CLIENT_ID / GOOGLE_OAUTH_CLIENT_SECRET / GOOGLE_REFRESH_TOKEN.
No secret is stored anywhere else.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Full drive scope: the worker must create folders and upload into folders the
# app did not create (drive.file would only see its own files).
SCOPES = ["https://www.googleapis.com/auth/drive"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Produce a Google Drive refresh token")
    parser.add_argument("--client-json", default="",
                        help="path to the downloaded client_secret_*.json (optional)")
    args = parser.parse_args()

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print("ERROR: google-auth-oauthlib is required; run exactly:\n"
              "  uv run --no-project --python 3.12 --with google-auth-oauthlib "
              "python cloud/tools/drive_auth.py")
        sys.exit(1)

    if args.client_json:
        config = json.loads(Path(args.client_json).read_text(encoding="utf-8"))
    else:
        print("Paste the OAuth Desktop client credentials from the Google Cloud console.")
        client_id = input("Client ID: ").strip()
        client_secret = input("Client secret: ").strip()
        if not client_id or not client_secret:
            print("ERROR: both values are required")
            sys.exit(1)
        config = {"installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }}

    flow = InstalledAppFlow.from_client_config(config, SCOPES)
    # access_type=offline + consent prompt guarantee a refresh token is issued.
    credentials = flow.run_local_server(
        port=0, access_type="offline", prompt="consent",
        authorization_prompt_message="Opening your browser for Google sign-in ...")

    if not credentials.refresh_token:
        print("ERROR: Google did not return a refresh token. Remove the app's access at "
              "https://myaccount.google.com/permissions and run this again.")
        sys.exit(1)

    installed = config.get("installed") or config.get("web") or {}
    print("\nSuccess! Paste these three lines into cloud/.env:\n")
    print(f"GOOGLE_OAUTH_CLIENT_ID={installed.get('client_id', '')}")
    print(f"GOOGLE_OAUTH_CLIENT_SECRET={installed.get('client_secret', '')}")
    print(f"GOOGLE_REFRESH_TOKEN={credentials.refresh_token}")
    print("\nReminder: the OAuth consent screen must be 'In production', or this "
          "refresh token will stop working after 7 days.")


if __name__ == "__main__":
    main()
