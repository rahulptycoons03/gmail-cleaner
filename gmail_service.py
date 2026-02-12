"""Gmail API wrapper – uses batch requests for maximum performance."""

import email.utils
from datetime import datetime, timezone

from googleapiclient.discovery import build
from googleapiclient.http import BatchHttpRequest
from google.oauth2.credentials import Credentials


class GmailService:
    """Wraps the Gmail API with batch operations for speed."""

    BATCH_SIZE = 100  # Gmail API batch limit per request

    def __init__(self, credentials_dict: dict):
        self._creds = Credentials(
            token=credentials_dict["token"],
            refresh_token=credentials_dict.get("refresh_token"),
            token_uri=credentials_dict.get("token_uri", "https://oauth2.googleapis.com/token"),
            client_id=credentials_dict.get("client_id"),
            client_secret=credentials_dict.get("client_secret"),
        )
        self.service = build("gmail", "v1", credentials=self._creds,
                             cache_discovery=True, static_discovery=False)

    def get_user_email(self) -> str:
        profile = self.service.users().getProfile(userId="me").execute()
        return profile.get("emailAddress", "")

    def fetch_message_ids(self, query: str, max_results: int = 0) -> list[str]:
        """Fast: only collect message IDs matching a query (no metadata fetch)."""
        all_ids = []
        page_token = None

        while True:
            kwargs = {"userId": "me", "q": query, "maxResults": 500}
            if page_token:
                kwargs["pageToken"] = page_token

            results = self.service.users().messages().list(**kwargs).execute()
            for m in results.get("messages", []):
                all_ids.append(m["id"])

            if max_results > 0 and len(all_ids) >= max_results:
                return all_ids[:max_results]

            page_token = results.get("nextPageToken")
            if not page_token:
                break

        return all_ids

    def fetch_unread_emails(self, query: str = "is:unread -in:drafts", max_results: int = 0) -> list[dict]:
        """
        Fetch unread emails using batch requests (100 per HTTP call).
        Set max_results=0 to fetch ALL matching emails.
        """
        # 1. Collect all message IDs (lightweight list calls)
        all_stubs = []
        page_token = None

        while True:
            kwargs = {"userId": "me", "q": query, "maxResults": 500}
            if page_token:
                kwargs["pageToken"] = page_token

            results = self.service.users().messages().list(**kwargs).execute()
            all_stubs.extend(results.get("messages", []))

            if max_results > 0 and len(all_stubs) >= max_results:
                all_stubs = all_stubs[:max_results]
                break

            page_token = results.get("nextPageToken")
            if not page_token:
                break

        if not all_stubs:
            return []

        # 2. Batch-fetch metadata (100 at a time in a single HTTP request)
        emails = []

        for chunk_start in range(0, len(all_stubs), self.BATCH_SIZE):
            chunk = all_stubs[chunk_start:chunk_start + self.BATCH_SIZE]
            batch = self.service.new_batch_http_request()

            def _make_callback(idx):
                def _callback(request_id, response, exception):
                    if exception is None and response:
                        emails.append(self._parse_message(response))
                return _callback

            for i, stub in enumerate(chunk):
                req = self.service.users().messages().get(
                    userId="me", id=stub["id"], format="metadata",
                    metadataHeaders=["From", "Subject", "Date", "In-Reply-To", "References"],
                )
                batch.add(req, callback=_make_callback(i))

            batch.execute()

        return emails

    def batch_check_replies(self, thread_ids: list[str]) -> dict[str, bool]:
        """Check reply status for multiple threads using batch requests."""
        if not thread_ids:
            return {}

        results = {tid: False for tid in thread_ids}
        unique_ids = list(set(thread_ids))

        for chunk_start in range(0, len(unique_ids), self.BATCH_SIZE):
            chunk = unique_ids[chunk_start:chunk_start + self.BATCH_SIZE]
            batch = self.service.new_batch_http_request()

            def _make_callback(tid):
                def _callback(request_id, response, exception):
                    if exception is None and response:
                        messages = response.get("messages", [])
                        if len(messages) > 1:
                            for msg in messages:
                                if "SENT" in msg.get("labelIds", []):
                                    results[tid] = True
                                    break
                return _callback

            for tid in chunk:
                req = self.service.users().threads().get(
                    userId="me", id=tid, format="metadata",
                    metadataHeaders=["From"],
                )
                batch.add(req, callback=_make_callback(tid))

            batch.execute()

        return results

    def trash_message(self, message_id: str) -> bool:
        try:
            self.service.users().messages().trash(userId="me", id=message_id).execute()
            return True
        except Exception:
            return False

    def batch_trash_messages(self, message_ids: list[str]) -> dict:
        """Trash multiple messages using batch requests."""
        success = []
        failed = []

        for chunk_start in range(0, len(message_ids), self.BATCH_SIZE):
            chunk = message_ids[chunk_start:chunk_start + self.BATCH_SIZE]
            batch = self.service.new_batch_http_request()

            def _make_callback(msg_id):
                def _callback(request_id, response, exception):
                    if exception is None:
                        success.append(msg_id)
                    else:
                        failed.append(msg_id)
                return _callback

            for msg_id in chunk:
                req = self.service.users().messages().trash(userId="me", id=msg_id)
                batch.add(req, callback=_make_callback(msg_id))

            batch.execute()

        return {"success": success, "failed": failed}

    # ── Internal helpers ──────────────────────────────────────────────

    def _parse_message(self, msg: dict) -> dict:
        headers = {
            h["name"]: h["value"]
            for h in msg.get("payload", {}).get("headers", [])
        }

        date_str = headers.get("Date", "")
        parsed_date = None
        if date_str:
            try:
                parsed_tuple = email.utils.parsedate_to_datetime(date_str)
                parsed_date = parsed_tuple.astimezone(timezone.utc)
            except Exception:
                parsed_date = None

        return {
            "message_id": msg["id"],
            "thread_id": msg["threadId"],
            "sender": headers.get("From", "Unknown"),
            "subject": headers.get("Subject", "(no subject)"),
            "snippet": msg.get("snippet", ""),
            "date": parsed_date,
            "labels": msg.get("labelIds", []),
            "has_in_reply_to": bool(headers.get("In-Reply-To")),
        }
