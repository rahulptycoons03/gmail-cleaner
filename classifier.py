"""Rule-based email relevance classifier — no LLM needed."""

import re

# ── Junk patterns ────────────────────────────────────────────────────

JUNK_SENDER_PATTERNS = [
    r"noreply@", r"no-reply@", r"no_reply@",
    r"mailer-daemon@", r"postmaster@",
    r"marketing@", r"promo@", r"promotions@",
    r"newsletter@", r"news@", r"digest@",
    r"notifications?@", r"notify@", r"alert@",
    r"updates?@", r"info@", r"support@",
    r"hello@", r"team@", r"campaign",
    r"bounce@", r"bulk@", r"subscribe",
    r"invitationtoapply", r"jobs-noreply",
]

JUNK_SENDER_DOMAINS = [
    "linkedin.com", "facebookmail.com", "twitter.com", "x.com",
    "quora.com", "medium.com", "substack.com",
    "mailchimp.com", "sendgrid.net", "amazonses.com",
    "constantcontact.com", "hubspot.com", "salesforce.com",
    "marketo.com", "mailgun.org", "sendinblue.com",
    "indeed.com", "glassdoor.com", "naukri.com",
    "udemy.com", "coursera.org", "skillshare.com",
    "groupon.com", "swiggy.in", "zomato.com",
    "flipkart.com", "myntra.com", "ajio.com",
    "cred.club", "paytm.com", "phonepe.com",
    "spotify.com", "netflix.com", "youtube.com",
    "discord.com", "slack.com", "notion.so",
    "producthunt.com", "hackernews.com",
    "trustpilot.com", "g2.com",
]

JUNK_SUBJECT_KEYWORDS = [
    r"unsubscribe", r"opt.?out", r"manage.?preferences",
    r"weekly digest", r"daily digest", r"newsletter",
    r"limited.?time", r"exclusive offer", r"special deal",
    r"% off", r"discount", r"coupon", r"promo code",
    r"free trial", r"upgrade now", r"act now",
    r"don'?t miss", r"last chance", r"hurry",
    r"new jobs?", r"job alert", r"job recommendation",
    r"invitation to apply", r"jobs for you",
    r"we found .* for you", r"picked for you",
    r"trending", r"top stories", r"what'?s new",
    r"verify your email", r"confirm your",
    r"your .* statement", r"billing update",
]

JUNK_SNIPPET_KEYWORDS = [
    r"unsubscribe", r"view in browser", r"view online",
    r"email preferences", r"opt.?out",
    r"you are receiving this", r"you received this",
    r"this email was sent to",
    r"manage your notifications",
    r"to stop receiving",
]

# ── Important patterns ───────────────────────────────────────────────

IMPORTANT_SUBJECT_KEYWORDS = [
    r"urgent", r"asap", r"immediately",
    r"action required", r"response needed",
    r"password reset", r"security alert",
    r"suspicious .* activity", r"unauthorized",
    r"payment received", r"payment failed",
    r"invoice", r"receipt",
    r"interview", r"offer letter",
    r"court", r"legal notice", r"subpoena",
    r"two.?factor", r"2fa", r"otp", r"verification code",
]

IMPORTANT_SENDER_PATTERNS = [
    r"@google\.com$", r"@apple\.com$", r"@microsoft\.com$",
    r"@.*\.gov", r"@.*\.edu",
    r"@.*bank", r"@.*\.ac\.",
    r"security@", r"abuse@",
]

# ── Likely junk patterns ─────────────────────────────────────────────

LIKELY_JUNK_SUBJECT_KEYWORDS = [
    r"new comment", r"new follower", r"new connection",
    r"someone viewed", r"profile view",
    r"invitation", r"invite",
    r"review your", r"rate your",
    r"survey", r"feedback",
    r"webinar", r"event",
    r"new episode", r"new post",
    r"notification",
]


class EmailClassifier:
    """Classifies emails using rule-based heuristics."""

    def __init__(self, **kwargs):
        """Accept any kwargs for backward compatibility (ignores api_key, model)."""
        pass

    def classify_email(
        self, sender: str, subject: str, snippet: str, is_replied: bool
    ) -> dict:
        """
        Classify a single email using pattern matching.

        Returns: {"classification": str, "reason": str}
        """
        sender_lower = sender.lower()
        subject_lower = subject.lower()
        snippet_lower = snippet.lower()

        score = 0  # negative = junk, positive = important
        reasons = []

        # ── If user replied, strongly lean toward relevant ────────
        if is_replied:
            score += 50
            reasons.append("User replied in thread")

        # ── Check important patterns first ────────────────────────
        for pattern in IMPORTANT_SUBJECT_KEYWORDS:
            if re.search(pattern, subject_lower):
                score += 30
                reasons.append(f"Important keyword in subject: {pattern}")
                break

        for pattern in IMPORTANT_SENDER_PATTERNS:
            if re.search(pattern, sender_lower):
                score += 20
                reasons.append(f"Important sender pattern: {pattern}")
                break

        # ── Check junk sender patterns ────────────────────────────
        for pattern in JUNK_SENDER_PATTERNS:
            if re.search(pattern, sender_lower):
                score -= 20
                reasons.append(f"Junk sender pattern: {pattern}")
                break

        # ── Check junk sender domains ─────────────────────────────
        for domain in JUNK_SENDER_DOMAINS:
            if domain in sender_lower:
                score -= 15
                reasons.append(f"Known bulk sender domain: {domain}")
                break

        # ── Check junk subject keywords ───────────────────────────
        junk_subject_hits = 0
        for pattern in JUNK_SUBJECT_KEYWORDS:
            if re.search(pattern, subject_lower):
                junk_subject_hits += 1
                if junk_subject_hits == 1:
                    reasons.append(f"Junk keyword in subject")
        score -= junk_subject_hits * 10

        # ── Check junk snippet keywords ───────────────────────────
        for pattern in JUNK_SNIPPET_KEYWORDS:
            if re.search(pattern, snippet_lower):
                score -= 15
                reasons.append(f"Bulk email indicator in preview")
                break

        # ── Check likely junk patterns ────────────────────────────
        for pattern in LIKELY_JUNK_SUBJECT_KEYWORDS:
            if re.search(pattern, subject_lower):
                score -= 5
                reasons.append(f"Notification-style subject")
                break

        # ── Personal email heuristics (positive signals) ──────────
        # Short sender name (likely a person, not a brand)
        sender_name = sender.split("<")[0].strip().strip('"')
        if sender_name and len(sender_name.split()) <= 3 and not any(
            c in sender_name.lower() for c in ["team", "support", "newsletter", "noreply", "notification"]
        ):
            score += 5
            reasons.append("Sender looks like a person")

        # ── Determine classification ──────────────────────────────
        if score >= 30:
            classification = "important"
        elif score >= 5:
            classification = "relevant"
        elif score >= -10:
            classification = "likely_junk"
        else:
            classification = "junk"

        # Build reason string
        reason = reasons[0] if reasons else "No strong signals detected"
        if len(reasons) > 1:
            reason = "; ".join(reasons[:3])

        return {"classification": classification, "reason": reason}

    def classify_batch(self, emails: list[dict]) -> list[dict]:
        """Classify a list of email dicts."""
        return [
            self.classify_email(
                sender=e.get("sender", "Unknown"),
                subject=e.get("subject", "(no subject)"),
                snippet=e.get("snippet", ""),
                is_replied=e.get("is_replied", False),
            )
            for e in emails
        ]
