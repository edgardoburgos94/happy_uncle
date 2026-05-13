# HappyUncle

Monitors X (Twitter) profiles and automatically forwards new posts to a WhatsApp family group chat.

Currently tracks **@IvanCepedaCast** and **@petrogustavo**. Each post is sent as an individual WhatsApp message, bookended by an intro and a signature.

## How it works

1. Scrapes Nitter RSS feeds (no X API key needed)
2. Filters posts from the last check interval
3. Opens WhatsApp Web via Playwright and sends each post URL to the configured group
4. Sleeps and repeats

## Setup

### 1. Install dependencies

```bash
pip install requests playwright python-dotenv
playwright install chromium
```

### 2. Create a `.env` file

```
WHATSAPP_GROUP_NAME=Happy uncle test
```

### 3. Run

```bash
python happy_uncle.py
```

On the **first run**, a Chromium window will open with the WhatsApp Web QR code. Scan it with your phone. The session is saved to `.wa_session/` so you won't need to scan again.

### 4. Stop

Press `Ctrl+C` at any time.

## Configuration

All config lives at the top of `happy_uncle.py`:

| Variable | Description |
|---|---|
| `TARGET_USERNAMES` | List of X handles to monitor |
| `CHECK_INTERVAL_SECONDS` | How often to check for new posts (default: 36000s) |
| `MESSAGE_INTRO` | Message sent before the post URLs |
| `SIGNATURE` | Message sent after the post URLs |
| `NITTER_INSTANCES` | Nitter mirrors to try, in order |

## Requirements

- Python 3.9+
- A machine with a display (Playwright opens a real browser window)
- Computer must not be locked/sleeping when messages are sent
