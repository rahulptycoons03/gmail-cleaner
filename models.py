from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class ScannedEmail(db.Model):
    """Represents a scanned Gmail message with its classification."""

    __tablename__ = "scanned_emails"

    id = db.Column(db.Integer, primary_key=True)
    message_id = db.Column(db.String(64), unique=True, nullable=False, index=True)
    thread_id = db.Column(db.String(64), nullable=False)
    user_email = db.Column(db.String(256), nullable=False, index=True)

    sender = db.Column(db.String(512), nullable=False)
    subject = db.Column(db.String(1024), default="(no subject)")
    snippet = db.Column(db.Text, default="")
    date = db.Column(db.DateTime, nullable=True)

    # Reply detection
    is_replied = db.Column(db.Boolean, default=False)

    # AI classification
    classification = db.Column(
        db.String(32), default="pending"
    )  # junk, likely_junk, relevant, important, pending
    classification_reason = db.Column(db.Text, default="")

    # Status tracking
    is_trashed = db.Column(db.Boolean, default=False)
    scanned_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc)
    )

    def to_dict(self):
        return {
            "id": self.id,
            "message_id": self.message_id,
            "thread_id": self.thread_id,
            "sender": self.sender,
            "subject": self.subject,
            "snippet": self.snippet,
            "date": self.date.isoformat() if self.date else None,
            "is_replied": self.is_replied,
            "classification": self.classification,
            "classification_reason": self.classification_reason,
            "is_trashed": self.is_trashed,
        }
