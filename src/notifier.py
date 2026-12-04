"""Notification senders (Discord Webhook & Telegram Bot API with graceful local fallback)."""

from __future__ import annotations

import logging
import os
import time

import requests

from src.config import HTTP_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)

DISCORD_MAX_MESSAGE_LEN = 1900
TELEGRAM_MAX_MESSAGE_LEN = 4000


def _split_message(text: str, max_len: int) -> list[str]:
    """Split a long report cleanly along line boundaries within `max_len`."""
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    for line in text.splitlines(keepends=True):
        if len(line) > max_len:
            if current_lines:
                chunks.append("".join(current_lines))
                current_lines = []
                current_len = 0
            for i in range(0, len(line), max_len):
                chunks.append(line[i : i + max_len])
            continue

        if current_len + len(line) > max_len and current_lines:
            chunks.append("".join(current_lines))
            current_lines = [line]
            current_len = len(line)
        else:
            current_lines.append(line)
            current_len += len(line)

    if current_lines:
        chunks.append("".join(current_lines))

    return chunks


def send_discord_report(report_text: str) -> bool:
    """Send report via Discord Webhook if DISCORD_WEBHOOK_URL is set.

    Splits long reports into <=1900-char chunks to respect Discord's 2000-char limit.
    """
    webhook_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return False

    chunks = _split_message(report_text, max_len=DISCORD_MAX_MESSAGE_LEN)

    for idx, chunk in enumerate(chunks, start=1):
        payload = {
            "username": "S&P 500 RSI(14) 스크리너",
            "content": chunk,
        }
        try:
            resp = requests.post(webhook_url, json=payload, timeout=HTTP_TIMEOUT_SECONDS)
            if resp.status_code == 429:
                retry_after = float(resp.json().get("retry_after", 1.0))
                time.sleep(min(retry_after, 5.0))
                resp = requests.post(webhook_url, json=payload, timeout=HTTP_TIMEOUT_SECONDS)
            resp.raise_for_status()
            logger.info("Discord 알림 전송 완료 (%d/%d).", idx, len(chunks))
            if idx < len(chunks):
                time.sleep(0.5)
        except Exception as exc:
            logger.error("Discord 알림 전송 실패 (%d/%d): %s", idx, len(chunks), exc)
            return False

    return True


def send_telegram_report(report_text: str) -> bool:
    """Send report via Telegram Bot API if TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID are set."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    if not token or not chat_id:
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    chunks = _split_message(report_text, max_len=TELEGRAM_MAX_MESSAGE_LEN)

    for idx, chunk in enumerate(chunks, start=1):
        payload = {
            "chat_id": chat_id,
            "text": chunk,
            "disable_web_page_preview": True,
        }
        try:
            resp = requests.post(url, json=payload, timeout=HTTP_TIMEOUT_SECONDS)
            resp.raise_for_status()
            logger.info("Telegram 알림 전송 완료 (%d/%d).", idx, len(chunks))
        except Exception as exc:
            logger.error("Telegram 알림 전송 실패 (%d/%d): %s", idx, len(chunks), exc)
            return False

    return True


def send_notifications(report_text: str) -> dict[str, bool]:
    """Send report to all configured notification channels (Discord and/or Telegram).

    Gracefully skips sending when no credentials are set in environment variables.
    """
    has_discord = bool(os.getenv("DISCORD_WEBHOOK_URL", "").strip())
    has_telegram = bool(
        os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        and os.getenv("TELEGRAM_CHAT_ID", "").strip()
    )

    if not has_discord and not has_telegram:
        logger.info(
            "알림 환경변수(DISCORD_WEBHOOK_URL / TELEGRAM_*)가 설정되지 않아 알림 발송을 건너뜁니다. "
            "(로컬 콘솔 출력 및 파일 저장만 수행)"
        )
        return {"discord": False, "telegram": False}

    results = {"discord": False, "telegram": False}
    if has_discord:
        results["discord"] = send_discord_report(report_text)
    if has_telegram:
        results["telegram"] = send_telegram_report(report_text)
    return results
