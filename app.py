"""Gmail Cleaner – Flask web application."""

from flask import Flask, redirect, request, session, url_for, render_template, jsonify
from google_auth_oauthlib.flow import Flow

from config import Config
from models import db, ScannedEmail
from gmail_service import GmailService
from classifier import EmailClassifier

# Allow HTTP for local development (OAuth2 requires HTTPS in production)
import os
os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"


def _friendly_error(e: Exception) -> str:
    """Convert raw exceptions into messages a non-technical user can understand."""
    msg = str(e)
    if "403" in msg and "access" in msg.lower():
        return "We lost access to your Gmail. Please sign out and sign back in."
    if "403" in msg and ("not been used" in msg or "disabled" in msg):
        return "Gmail access is not turned on yet. Please go back to Setup and complete Step 1."
    if "429" in msg or "quota" in msg.lower():
        return "Google is temporarily limiting our requests. Please wait a minute and try again."
    if "404" in msg:
        return "Some emails were moved or deleted while we were working. Please try again."
    if "401" in msg or "invalid_grant" in msg.lower():
        return "Your login session expired. Please sign out and sign back in."
    if "network" in msg.lower() or "connection" in msg.lower() or "timeout" in msg.lower():
        return "Can't reach Google right now. Please check your internet connection and try again."
    # Fallback: shorten technical messages
    if len(msg) > 150:
        return "Something went wrong. Please try signing out and back in. If the problem continues, restart the app."
    return msg

app = Flask(__name__)
app.config.from_object(Config)

db.init_app(app)

with app.app_context():
    db.create_all()


# ── Helper: build Google OAuth2 Flow ─────────────────────────────────

def _build_oauth_flow() -> Flow:
    client_config = {
        "web": {
            "client_id": Config.GOOGLE_CLIENT_ID,
            "client_secret": Config.GOOGLE_CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [Config.GOOGLE_REDIRECT_URI],
        }
    }
    flow = Flow.from_client_config(
        client_config,
        scopes=Config.GOOGLE_SCOPES,
        redirect_uri=Config.GOOGLE_REDIRECT_URI,
    )
    return flow


# ── Helper: check if app is configured ────────────────────────────────

def _is_configured():
    return bool(Config.GOOGLE_CLIENT_ID and Config.GOOGLE_CLIENT_SECRET
                and Config.GOOGLE_CLIENT_ID != "your-google-client-id.apps.googleusercontent.com")


# ── Routes: Setup Wizard ─────────────────────────────────────────────

@app.route("/setup", methods=["GET", "POST"])
def setup():
    if request.method == "POST":
        client_id = request.form.get("client_id", "").strip()
        client_secret = request.form.get("client_secret", "").strip()

        if not client_id or not client_secret:
            return render_template("setup.html", error="Both fields are required.",
                                   client_id=client_id, client_secret=client_secret)

        # Generate a secret key if needed
        import secrets
        env_path = os.path.join(os.path.dirname(__file__), ".env")

        lines = []
        lines.append(f"FLASK_SECRET_KEY={secrets.token_hex(24)}")
        lines.append(f"GOOGLE_CLIENT_ID={client_id}")
        lines.append(f"GOOGLE_CLIENT_SECRET={client_secret}")
        lines.append(f"OPENAI_API_KEY=not-needed")

        with open(env_path, "w") as f:
            f.write("\n".join(lines) + "\n")

        # Reload config
        from dotenv import load_dotenv
        load_dotenv(override=True)
        Config.GOOGLE_CLIENT_ID = client_id
        Config.GOOGLE_CLIENT_SECRET = client_secret
        Config.SECRET_KEY = lines[0].split("=", 1)[1]
        app.config.from_object(Config)

        return redirect(url_for("index"))

    return render_template("setup.html", error=None,
                           client_id=Config.GOOGLE_CLIENT_ID if _is_configured() else "",
                           client_secret=Config.GOOGLE_CLIENT_SECRET if _is_configured() else "")


# ── Routes: Authentication ───────────────────────────────────────────

@app.route("/")
def index():
    if not _is_configured():
        return redirect(url_for("setup"))
    if "credentials" in session:
        return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.route("/login")
def login():
    flow = _build_oauth_flow()
    auth_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    session["oauth_state"] = state
    return redirect(auth_url)


@app.route("/oauth2callback")
def oauth2callback():
    flow = _build_oauth_flow()
    flow.fetch_token(authorization_response=request.url)

    credentials = flow.credentials
    session["credentials"] = {
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri,
        "client_id": credentials.client_id,
        "client_secret": credentials.client_secret,
    }

    # Fetch and store user email
    gmail = GmailService(session["credentials"])
    session["user_email"] = gmail.get_user_email()

    # Auto-start scanning on first login
    return redirect(url_for("dashboard", auto_scan="true"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


# ── Routes: Dashboard ────────────────────────────────────────────────

@app.route("/dashboard")
def dashboard():
    if "credentials" not in session:
        return redirect(url_for("index"))

    user_email = session.get("user_email", "")

    emails = (
        ScannedEmail.query
        .filter_by(user_email=user_email, is_trashed=False)
        .order_by(ScannedEmail.date.desc())
        .all()
    )

    stats = {
        "total": len(emails),
        "junk": sum(1 for e in emails if e.classification == "junk"),
        "likely_junk": sum(1 for e in emails if e.classification == "likely_junk"),
        "relevant": sum(1 for e in emails if e.classification == "relevant"),
        "important": sum(1 for e in emails if e.classification == "important"),
        "pending": sum(1 for e in emails if e.classification == "pending"),
    }

    return render_template("dashboard.html", emails=emails, stats=stats, user_email=user_email)


# ── Routes: Scan ─────────────────────────────────────────────────────

@app.route("/scan", methods=["POST"])
def scan_emails():
    """Fetch unread emails, check replies, classify with rules, and cache results."""
    if "credentials" not in session:
        return jsonify({"error": "Not authenticated"}), 401

    user_email = session.get("user_email", "")

    try:
        # 1. Fetch unread emails from Gmail (concurrent)
        gmail = GmailService(session["credentials"])
        raw_emails = gmail.fetch_unread_emails(
            query=Config.GMAIL_QUERY,
            max_results=Config.MAX_EMAILS_PER_SCAN,
        )

        # 2. Filter out already-scanned emails
        new_emails = []
        for email_data in raw_emails:
            existing = ScannedEmail.query.filter_by(message_id=email_data["message_id"]).first()
            if not existing:
                new_emails.append(email_data)

        # 3. Batch check replies for all new emails (concurrent)
        thread_ids = list({e["thread_id"] for e in new_emails})
        reply_map = gmail.batch_check_replies(thread_ids) if thread_ids else {}

        # 4. Classify and save
        classifier = EmailClassifier()
        new_count = 0
        BATCH_SIZE = 50

        for email_data in new_emails:
            msg_id = email_data["message_id"]
            is_replied = reply_map.get(email_data["thread_id"], False)

            result = classifier.classify_email(
                sender=email_data["sender"],
                subject=email_data["subject"],
                snippet=email_data["snippet"],
                is_replied=is_replied,
            )

            scanned = ScannedEmail(
                message_id=msg_id,
                thread_id=email_data["thread_id"],
                user_email=user_email,
                sender=email_data["sender"],
                subject=email_data["subject"],
                snippet=email_data["snippet"],
                date=email_data["date"],
                is_replied=is_replied,
                classification=result["classification"],
                classification_reason=result["reason"],
            )
            db.session.add(scanned)
            new_count += 1

            if new_count % BATCH_SIZE == 0:
                db.session.commit()

        db.session.commit()

        return jsonify({
            "success": True,
            "fetched": len(raw_emails),
            "new": new_count,
            "classified": new_count,
        })

    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return jsonify({"error": _friendly_error(e)}), 500


# ── Routes: Trash ────────────────────────────────────────────────────

@app.route("/trash", methods=["POST"])
def trash_emails():
    """Trash selected emails after user confirmation."""
    if "credentials" not in session:
        return jsonify({"error": "Not authenticated"}), 401

    data = request.get_json()
    message_ids = data.get("message_ids", [])

    if not message_ids:
        return jsonify({"error": "No emails selected"}), 400

    try:
        gmail = GmailService(session["credentials"])
        result = gmail.batch_trash_messages(message_ids)

        # Mark as trashed in local DB
        for msg_id in result["success"]:
            email_record = ScannedEmail.query.filter_by(message_id=msg_id).first()
            if email_record:
                email_record.is_trashed = True

        db.session.commit()

        return jsonify({
            "success": True,
            "trashed": len(result["success"]),
            "failed": len(result["failed"]),
            "failed_ids": result["failed"],
        })

    except Exception as e:
        db.session.rollback()
        return jsonify({"error": _friendly_error(e)}), 500


# ── Routes: Auto-clean LinkedIn older than 6 months ──────────────────

@app.route("/auto-clean-linkedin", methods=["POST"])
def auto_clean_linkedin():
    """Fetch and trash all LinkedIn emails older than 6 months."""
    if "credentials" not in session:
        return jsonify({"error": "Not authenticated"}), 401

    try:
        from datetime import datetime, timedelta
        six_months_ago = datetime.now() - timedelta(days=180)
        date_str = six_months_ago.strftime("%Y/%m/%d")

        query = f"from:linkedin.com before:{date_str}"

        gmail = GmailService(session["credentials"])
        message_ids = gmail.fetch_message_ids(query=query, max_results=5000)

        if not message_ids:
            return jsonify({"success": True, "trashed": 0, "message": "No LinkedIn emails older than 6 months found."})

        result = gmail.batch_trash_messages(message_ids)

        for msg_id in result["success"]:
            email_record = ScannedEmail.query.filter_by(message_id=msg_id).first()
            if email_record:
                email_record.is_trashed = True
        db.session.commit()

        return jsonify({
            "success": True,
            "found": len(message_ids),
            "trashed": len(result["success"]),
            "failed": len(result["failed"]),
        })

    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return jsonify({"error": _friendly_error(e)}), 500


# ── Routes: Auto-clean job emails older than 6 months ────────────────

JOB_QUERIES = [
    "from:linkedin.com subject:(job OR jobs OR apply OR hiring OR recruiter OR invitation to apply)",
    "from:indeed.com",
    "from:glassdoor.com",
    "from:naukri.com",
    "from:monster.com",
    "from:dice.com",
    "from:ziprecruiter.com",
    "from:hired.com",
    "from:angel.co",
    "from:wellfound.com",
    "from:lever.co",
    "from:greenhouse.io",
    "from:jobvite.com",
    "from:workday.com",
    "from:smartrecruiters.com",
    "from:seek.com",
    "from:reed.co.uk",
    "from:careerbuilder.com",
    "subject:(job alert OR job recommendation OR new jobs OR invitation to apply OR jobs for you OR we're hiring OR apply now)",
]


@app.route("/auto-clean-jobs", methods=["POST"])
def auto_clean_jobs():
    """Fetch and trash all job-related emails older than 6 months."""
    if "credentials" not in session:
        return jsonify({"error": "Not authenticated"}), 401

    try:
        from datetime import datetime, timedelta
        six_months_ago = datetime.now() - timedelta(days=180)
        date_str = six_months_ago.strftime("%Y/%m/%d")

        gmail = GmailService(session["credentials"])
        all_message_ids = set()

        # Search each job query with the date filter (fast ID-only fetch)
        for jq in JOB_QUERIES:
            query = f"({jq}) before:{date_str}"
            ids = gmail.fetch_message_ids(query=query, max_results=5000)
            all_message_ids.update(ids)

        if not all_message_ids:
            return jsonify({"success": True, "trashed": 0, "message": "No old job emails found."})

        # Trash them all concurrently
        result = gmail.batch_trash_messages(list(all_message_ids))

        for msg_id in result["success"]:
            email_record = ScannedEmail.query.filter_by(message_id=msg_id).first()
            if email_record:
                email_record.is_trashed = True
        db.session.commit()

        return jsonify({
            "success": True,
            "found": len(all_message_ids),
            "trashed": len(result["success"]),
            "failed": len(result["failed"]),
        })

    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return jsonify({"error": _friendly_error(e)}), 500


# ── Routes: Auto-pilot (scan + trash junk continuously) ──────────────

@app.route("/auto-pilot", methods=["POST"])
def auto_pilot():
    """Scan unread emails, classify, and auto-trash junk + old job emails in one pass."""
    if "credentials" not in session:
        return jsonify({"error": "Not authenticated"}), 401

    user_email = session.get("user_email", "")
    trashed_count = 0
    scanned_count = 0

    try:
        from datetime import datetime, timedelta
        gmail = GmailService(session["credentials"])
        classifier = EmailClassifier()

        # ── Part 1: Scan unread, classify, auto-trash junk ────────
        raw_emails = gmail.fetch_unread_emails(
            query=Config.GMAIL_QUERY,
            max_results=Config.MAX_EMAILS_PER_SCAN,
        )

        new_emails = []
        for email_data in raw_emails:
            if not ScannedEmail.query.filter_by(message_id=email_data["message_id"]).first():
                new_emails.append(email_data)

        # Batch check replies
        thread_ids = list({e["thread_id"] for e in new_emails})
        reply_map = gmail.batch_check_replies(thread_ids) if thread_ids else {}

        # Classify and save
        junk_ids = []
        for email_data in new_emails:
            msg_id = email_data["message_id"]
            is_replied = reply_map.get(email_data["thread_id"], False)

            result = classifier.classify_email(
                sender=email_data["sender"],
                subject=email_data["subject"],
                snippet=email_data["snippet"],
                is_replied=is_replied,
            )

            scanned = ScannedEmail(
                message_id=msg_id,
                thread_id=email_data["thread_id"],
                user_email=user_email,
                sender=email_data["sender"],
                subject=email_data["subject"],
                snippet=email_data["snippet"],
                date=email_data["date"],
                is_replied=is_replied,
                classification=result["classification"],
                classification_reason=result["reason"],
            )
            db.session.add(scanned)
            scanned_count += 1

            # Collect junk for auto-trashing
            if result["classification"] in ("junk", "likely_junk"):
                junk_ids.append(msg_id)

            if scanned_count % 50 == 0:
                db.session.commit()

        db.session.commit()

        # Auto-trash junk emails
        if junk_ids:
            trash_result = gmail.batch_trash_messages(junk_ids)
            for msg_id in trash_result["success"]:
                rec = ScannedEmail.query.filter_by(message_id=msg_id).first()
                if rec:
                    rec.is_trashed = True
            db.session.commit()
            trashed_count += len(trash_result["success"])

        # ── Part 2: Also trash old job emails (6mo+) ─────────────
        six_months_ago = datetime.now() - timedelta(days=180)
        date_str = six_months_ago.strftime("%Y/%m/%d")

        job_ids = set()
        for jq in JOB_QUERIES:
            query = f"({jq}) before:{date_str}"
            ids = gmail.fetch_message_ids(query=query, max_results=5000)
            job_ids.update(ids)

        if job_ids:
            job_result = gmail.batch_trash_messages(list(job_ids))
            for msg_id in job_result["success"]:
                rec = ScannedEmail.query.filter_by(message_id=msg_id).first()
                if rec:
                    rec.is_trashed = True
            db.session.commit()
            trashed_count += len(job_result["success"])

        return jsonify({
            "success": True,
            "scanned": scanned_count,
            "trashed": trashed_count,
        })

    except Exception as e:
        db.session.rollback()
        import traceback
        traceback.print_exc()
        return jsonify({"error": _friendly_error(e)}), 500


# ── Run ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    app.run(debug=True, port=5000)
