"""
Gmail Rejection Email Scanner
Scans your Gmail for job application rejection emails using the Gmail API.

SETUP INSTRUCTIONS:
1. Go to https://console.cloud.google.com/
2. Create a new project (or select an existing one)
3. Enable the Gmail API:
   - Go to "APIs & Services" > "Library"
   - Search for "Gmail API" and click "Enable"
4. Create OAuth credentials:
   - Go to "APIs & Services" > "Credentials"
   - Click "Create Credentials" > "OAuth client ID"
   - If prompted, configure the OAuth consent screen first:
     * Choose "External" user type
     * Fill in app name (e.g. "Email Scanner") and your email
     * Add your email as a test user
     * No scopes needed on that page
   - Then create OAuth client ID:
     * Application type: "Desktop app"
     * Name: anything you want
   - Download the JSON file
   - Rename it to "credentials.json" and place it in the same folder as this script
5. Run: python gmail_rejection_scanner.py
"""

import os
import sys
import base64
import re
import io
from collections import defaultdict

# Fix Windows console encoding
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CREDENTIALS_FILE = os.path.join(SCRIPT_DIR, "credentials.json")
TOKEN_FILE = os.path.join(SCRIPT_DIR, "token.json")

# Search queries designed to catch common rejection email patterns
REJECTION_QUERIES = [
    'subject:("unfortunately" "application")',
    'subject:("not selected")',
    'subject:("not moving forward")',
    'subject:("application" "update") "unfortunately"',
    'subject:("application" "status") "regret"',
    '"we have decided to move forward with other candidates"',
    '"we will not be moving forward"',
    '"we have chosen to pursue other candidates"',
    '"after careful consideration" "not"',
    '"we regret to inform you"',
    '"position has been filled"',
    '"decided not to move forward"',
    '"unfortunately" "not a match"',
    '"we appreciate your interest" "however"',
    '"will not be proceeding"',
    '"other candidates whose experience"',
    '"not be able to offer you"',
]


def authenticate():
    """Authenticate with Gmail API using OAuth2."""
    creds = None

    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print("Refreshing expired token...")
            creds.refresh(Request())
        else:
            if not os.path.exists(CREDENTIALS_FILE):
                print(f"ERROR: '{CREDENTIALS_FILE}' not found!")
                print("\nPlease follow the setup instructions at the top of this script.")
                sys.exit(1)

            print("Opening browser for Google sign-in...")
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, "w") as token:
            token.write(creds.to_json())
        print("Authentication successful!\n")

    return creds


def search_emails(service, query):
    """Search Gmail and return list of message IDs."""
    message_ids = set()
    page_token = None

    while True:
        results = (
            service.users()
            .messages()
            .list(userId="me", q=query, pageToken=page_token, maxResults=500)
            .execute()
        )

        messages = results.get("messages", [])
        for msg in messages:
            message_ids.add(msg["id"])

        page_token = results.get("nextPageToken")
        if not page_token:
            break

    return message_ids


def get_message_details(service, msg_id):
    """Get subject, sender, and date from a message."""
    msg = (
        service.users()
        .messages()
        .get(userId="me", id=msg_id, format="metadata", metadataHeaders=["Subject", "From", "Date"])
        .execute()
    )

    headers = msg.get("payload", {}).get("headers", [])
    details = {}
    for header in headers:
        name = header["name"].lower()
        if name in ("subject", "from", "date"):
            details[name] = header["value"]

    return details


def extract_company(from_header):
    """Try to extract company name from the From header."""
    if not from_header:
        return "Unknown"

    # Try to get the display name part
    match = re.match(r'"?([^"<]+)"?\s*<', from_header)
    if match:
        name = match.group(1).strip()
        # Filter out generic names
        generic = ["no-reply", "noreply", "donotreply", "careers", "recruiting", "talent", "hr", "hiring"]
        if not any(g in name.lower() for g in generic):
            return name

    # Fall back to domain
    match = re.search(r"@([\w.-]+)", from_header)
    if match:
        domain = match.group(1)
        # Remove common suffixes
        company = domain.split(".")[0]
        return company.capitalize()

    return from_header


def main():
    print("=" * 60)
    print("  Gmail Job Rejection Email Scanner")
    print("=" * 60)
    print()

    creds = authenticate()
    service = build("gmail", "v1", credentials=creds)

    print("Scanning your Gmail for rejection emails...")
    print(f"Running {len(REJECTION_QUERIES)} search queries...\n")

    all_message_ids = set()
    for i, query in enumerate(REJECTION_QUERIES, 1):
        print(f"  [{i}/{len(REJECTION_QUERIES)}] Searching: {query[:60]}...")
        ids = search_emails(service, query)
        all_message_ids.update(ids)

    print(f"\nFound {len(all_message_ids)} potential rejection emails.")

    if not all_message_ids:
        print("\nNo rejection emails found! Either you haven't received any,")
        print("or they may use unusual phrasing not covered by the search queries.")
        return

    print("Fetching email details...\n")

    rejections = []
    for i, msg_id in enumerate(all_message_ids, 1):
        if i % 10 == 0 or i == 1:
            print(f"  Processing {i}/{len(all_message_ids)}...")
        details = get_message_details(service, msg_id)
        details["company"] = extract_company(details.get("from", ""))
        rejections.append(details)

    # Sort by date (most recent first)
    rejections.sort(key=lambda x: x.get("date", ""), reverse=True)

    # Group by company
    by_company = defaultdict(list)
    for r in rejections:
        by_company[r["company"]].append(r)

    # Print results
    print("\n" + "=" * 60)
    print(f"  RESULTS: {len(rejections)} rejection emails found")
    print(f"  From {len(by_company)} different companies/senders")
    print("=" * 60)

    print("\n--- All Rejection Emails (most recent first) ---\n")
    for i, r in enumerate(rejections, 1):
        print(f"  {i}. [{r.get('date', 'No date')[:16]}]")
        print(f"     From: {r.get('from', 'Unknown')[:70]}")
        print(f"     Subject: {r.get('subject', 'No subject')[:70]}")
        print()

    print("--- Companies ---\n")
    for company in sorted(by_company.keys()):
        count = len(by_company[company])
        print(f"  {company}: {count} email(s)")

    print(f"\n{'=' * 60}")
    print(f"  Total rejection emails: {len(rejections)}")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()
