#!/usr/bin/env python3
"""
X (Twitter) Profile Monitor → WhatsApp Notifier
Monitors @IvanCepedaCast and @petrogustavo every hour and sends new post URLs to a WhatsApp group.

Requirements:
    pip install requests playwright python-dotenv
    playwright install chromium

Setup: see README section at the bottom of this file.
"""

import os
import time
import signal
import sys
import logging
import requests
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
from dotenv import load_dotenv

# ─── Logging ─────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ─── Config ──────────────────────────────────────────────────────────────────
load_dotenv()  # reads .env file in the same directory

WHATSAPP_GROUP_NAME = os.getenv("WHATSAPP_GROUP_NAME", "")  # e.g. "Happy uncle test"

# Target profiles
TARGET_USERNAMES = ["IvanCepedaCast", "petrogustavo"]
CHECK_INTERVAL_SECONDS = 36000   # 24 hours

MESSAGE_INTRO = "Querida familia! Nuestros lideres nos hablan. UNAMONOS! Firmes por el pacto historico!!!"
SIGNATURE = "Mensajes enviados automaticamente por HappyUncle, el código creado por su sobrino favorito para hacer campaña politica en el chat de la familia"

# Playwright stores the WhatsApp Web session here so you only scan QR once
SESSION_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".wa_session")

# Nitter instances tried in order — first one that responds wins
NITTER_INSTANCES = [
    "https://nitter.net",
    "https://nitter.poast.org",   # fallback
]


# ─── Graceful shutdown ───────────────────────────────────────────────────────
def _handle_sigint(sig, frame):
    log.info("Ctrl+C received — shutting down cleanly. Goodbye!")
    sys.exit(0)

signal.signal(signal.SIGINT, _handle_sigint)


# ─── Scraping helpers ────────────────────────────────────────────────────────
def fetch_new_tweets(username: str, since: datetime) -> list[dict]:
    """
    Scrapes the Nitter RSS feed for `username` and returns posts published
    after `since` (UTC-aware), excluding retweets and replies.
    Tries each NITTER_INSTANCES entry in order until one succeeds.
    """
    headers = {"User-Agent": "Mozilla/5.0 (compatible; monitor-bot/1.0)"}

    for instance in NITTER_INSTANCES:
        url = f"{instance}/{username}/rss"
        try:
            resp = requests.get(url, timeout=15, headers=headers)
            if resp.status_code != 200:
                log.warning("Nitter %s returned HTTP %s", instance, resp.status_code)
                continue

            root = ET.fromstring(resp.content)
            channel = root.find("channel")
            if channel is None:
                log.warning("Nitter %s: no <channel> in RSS", instance)
                continue

            tweets = []
            for item in channel.findall("item"):
                title    = item.findtext("title", "")
                link     = item.findtext("link", "")
                pub_date_str = item.findtext("pubDate", "")


                try:
                    pub_date = parsedate_to_datetime(pub_date_str)
                except Exception:
                    continue

                if pub_date <= since:
                    continue

                # Convert nitter link → canonical x.com URL
                # nitter link format: https://instance/username/status/ID#m
                tweet_id = link.split("/status/")[-1].split("#")[0]
                x_url = f"https://x.com/{username}/status/{tweet_id}"

                tweets.append({
                    "id": tweet_id,
                    "created_at": pub_date,
                    "url": x_url,
                })

            log.info("Fetched via %s — %d new tweet(s) since last check.", instance, len(tweets))
            return tweets

        except Exception as exc:
            log.warning("Nitter instance %s failed: %s", instance, exc)

    log.error("All Nitter instances failed — will retry next interval.")
    return []


# ─── WhatsApp helpers (Playwright) ───────────────────────────────────────────
def send_whatsapp(messages: list[str]) -> None:
    """
    Sends multiple WhatsApp messages to the group in a single browser session.
    The Chromium session is persisted in SESSION_DIR so you only scan
    the QR code once; subsequent runs reuse the saved session.
    """
    if not WHATSAPP_GROUP_NAME:
        raise EnvironmentError("Set WHATSAPP_GROUP_NAME in your .env file.")

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=SESSION_DIR,
            headless=False,
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        try:
            log.info("Sending %d message(s) to WhatsApp group: %s", len(messages), WHATSAPP_GROUP_NAME)
            page.goto("https://web.whatsapp.com", timeout=60_000)

            # Wait for either QR code or chat list
            page.wait_for_selector(
                'canvas, [data-testid="chat-list"]', timeout=30_000,
            )
            if page.locator("canvas").count() > 0 and page.locator('[data-testid="chat-list"]').count() == 0:
                log.info("QR code visible — scan with your phone (waiting up to 2 min)…")
                page.wait_for_selector('[data-testid="chat-list"]', timeout=120_000)
            page.wait_for_load_state("networkidle", timeout=15_000)

            # Search for the group
            search = page.locator('[data-testid="chat-list-search-container"] input')
            search.click()
            search.fill(WHATSAPP_GROUP_NAME)

            # Click the matching result
            result = page.locator(f'span[title="{WHATSAPP_GROUP_NAME}"]').first
            result.wait_for(state="visible", timeout=15_000)
            result.click()

            # Send each message
            compose = page.locator('[data-testid="conversation-compose-box-input"]')
            compose.wait_for(state="visible", timeout=15_000)

            for i, msg in enumerate(messages, 1):
                compose.click()
                page.keyboard.type(msg)
                time.sleep(10)
                page.keyboard.press("Enter")
                log.info("Sent message %d/%d.", i, len(messages))
                time.sleep(3)

            log.info("All messages sent successfully.")

        except PlaywrightTimeout as exc:
            log.error("Timed out waiting for WhatsApp Web: %s", exc)
        except Exception as exc:
            log.error("Failed to send WhatsApp message: %s", exc)
        finally:
            ctx.close()


# ─── Main loop ────────────────────────────────────────────────────────────────
def main():
    log.info("Starting monitor for %s (interval: %ds)",
             ", ".join(f"@{u}" for u in TARGET_USERNAMES), CHECK_INTERVAL_SECONDS)

    while True:
        now   = datetime.now(timezone.utc)
        since = now - timedelta(seconds=CHECK_INTERVAL_SECONDS)
        log.info("Checking tweets since %s …", since.strftime("%Y-%m-%d %H:%M UTC"))

        all_tweets = []
        for username in TARGET_USERNAMES:
            tweets = fetch_new_tweets(username, since)
            all_tweets.extend(tweets)

        if all_tweets:
            log.info("Found %d new tweet(s) total.", len(all_tweets))
            messages = [MESSAGE_INTRO]
            messages.extend(t["url"] for t in all_tweets[:3])
            messages.append(SIGNATURE)
            send_whatsapp(messages)
        else:
            log.info("No new tweets found.")

        log.info("Sleeping %d seconds until next check …\n", CHECK_INTERVAL_SECONDS)
        time.sleep(CHECK_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()


# ═══════════════════════════════════════════════════════════════════════════════
# README — SETUP GUIDE
# ═══════════════════════════════════════════════════════════════════════════════
#
# STEP 1 — Install dependencies
# ─────────────────────────────
#   pip install requests playwright python-dotenv
#   playwright install chromium
#
#
# STEP 2 — Log in to WhatsApp Web (first run only)
# ─────────────────────────────────────────────────
#   The script opens a persistent Chromium window stored in .wa_session/.
#   On the first run WhatsApp Web will show a QR code — scan it with your
#   phone. After that the session is saved and you won't need to scan again.
#
#   ⚠️  REQUIREMENTS:
#       • Run on a machine with a display (Chromium opens a real window).
#       • Your computer must not be locked/sleeping when a message is sent.
#
#
# STEP 3 — (optional) Customize Nitter instance list
# ────────────────────────────────────────────────────
#   The script tries NITTER_INSTANCES in order and uses the first one that
#   responds. Add or remove instances at the top of the file as needed.
#
#
# STEP 4 — Create a .env file next to the script
# ───────────────────────────────────────────────
#   WHATSAPP_GROUP_NAME=Happy uncle test  # exact WhatsApp group name
#
#   ⚠️  Never commit .env to git — add it to .gitignore
#
#
# STEP 6 — Run the script
# ────────────────────────
#   python happy_uncle.py
#
# Press Ctrl+C at any time to stop.
# ═══════════════════════════════════════════════════════════════════════════════