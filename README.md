# Gmail Cleaner

A web-based tool that connects to your Gmail account, scans unread emails, uses AI to classify them as junk or relevant, checks reply status, and lets you review and trash junk emails from a clean dashboard.

## Features

- **Google OAuth2 Login** -- securely connect your Gmail account
- **Unread Email Scanning** -- fetches all unread emails (excluding drafts)
- **Reply Detection** -- identifies emails you've already replied to
- **AI-Powered Classification** -- uses OpenAI GPT-4o-mini to classify emails as junk, likely junk, relevant, or important
- **Review Dashboard** -- color-coded table with bulk actions
- **Manual Approval** -- nothing is trashed without your explicit confirmation

## Prerequisites

- Python 3.10+
- A Google Cloud project with Gmail API enabled
- An OpenAI API key

## Google Cloud Setup

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or select an existing one)
3. Navigate to **APIs & Services > Library** and enable the **Gmail API**
4. Go to **APIs & Services > Credentials**
5. Click **Create Credentials > OAuth 2.0 Client ID**
6. Set Application type to **Web application**
7. Add `http://localhost:5000/oauth2callback` as an **Authorized redirect URI**
8. Download the credentials or copy the **Client ID** and **Client Secret**

## Installation

```bash
# Clone the project
cd gmail-cleaner

# Create a virtual environment
python -m venv venv

# Activate it
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

## Configuration

1. Copy the example environment file:
   ```bash
   cp .env.example .env
   ```

2. Edit `.env` and fill in your values:
   - `FLASK_SECRET_KEY` -- any random string for session security
   - `GOOGLE_CLIENT_ID` -- from Google Cloud Console
   - `GOOGLE_CLIENT_SECRET` -- from Google Cloud Console
   - `OPENAI_API_KEY` -- your OpenAI API key

## Running the App

```bash
python app.py
```

Open your browser to [http://localhost:5000](http://localhost:5000).

## Usage

1. Click **Sign in with Google** on the login page
2. Authorize the app to read and modify your Gmail
3. Click **Scan Emails** on the dashboard to fetch and classify unread emails
4. Review the results -- each email shows sender, subject, date, reply status, AI verdict, and reason
5. Select emails to trash using checkboxes (or click **Select All Junk**)
6. Click **Trash Selected** and confirm in the modal dialog
7. Trashed emails are moved to Gmail's Trash (recoverable for 30 days)

## Project Structure

```
gmail-cleaner/
  app.py              # Flask app, routes, OAuth2 flow
  config.py           # Configuration from environment variables
  models.py           # SQLAlchemy models for email cache
  gmail_service.py    # Gmail API wrapper
  classifier.py       # OpenAI email classifier
  requirements.txt    # Python dependencies
  .env.example        # Environment variable template
  templates/
    login.html        # Sign-in page
    dashboard.html    # Email review dashboard
  static/
    style.css         # App styling
```

## License

MIT
