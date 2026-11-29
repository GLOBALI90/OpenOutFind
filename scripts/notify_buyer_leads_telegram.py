"""Send this run's collection report to the configured Telegram chat.

Requires GitHub Actions secrets TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.
Never prints the bot token or request URL. Telegram failures are reported clearly;
the workflow keeps collection and Google Sheets export independent.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
FILE = Path(sys.argv[1] if len(sys.argv) > 1 else "diesel_leads.jsonl")


def _api_description(raw: bytes) -> str:
    """Extract Telegram's safe, human-readable error without exposing credentials."""
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
        return str(data.get("description") or data.get("error_code") or "unspecified Telegram API error")
    except (ValueError, AttributeError):
        return "Telegram returned a non-JSON error response"


def send(message: str) -> None:
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    payload = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": message[:3900],
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = _api_description(exc.read())
        raise RuntimeError(
            f"Telegram API rejected sendMessage (HTTP {exc.code}): {detail}. "
            "Check that the bot is active, the recipient has opened the bot "
            "(for private chats), and TELEGRAM_CHAT_ID is the correct chat/group ID."
        ) from None
    except urllib.error.URLError as exc:
        # The reason may contain network details, but never the bot token.
        raise RuntimeError(f"Could not reach Telegram API: {exc.reason}") from None
    except (TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Telegram response failed: {type(exc).__name__}") from None

    if not result.get("ok"):
        code = result.get("error_code", "unknown")
        detail = str(result.get("description") or "unspecified Telegram API error")
        raise RuntimeError(f"Telegram API returned ok=false (code {code}): {detail}")


def read_records() -> list[dict]:
    records: list[dict] = []
    if not FILE.exists():
        print(f"LEADS_FILE_NOT_FOUND: {FILE}")
        return records
    for line in FILE.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and row.get("website"):
            records.append(row)
    return records


def main() -> int:
    if not TOKEN or not CHAT_ID:
        missing = []
        if not TOKEN:
            missing.append("TELEGRAM_BOT_TOKEN")
        if not CHAT_ID:
            missing.append("TELEGRAM_CHAT_ID")
        print("TELEGRAM_NOTIFY_SKIPPED: missing GitHub Actions secret(s): " + ", ".join(missing))
        return 0

    records = read_records()
    chunks = [[
        "🛢️ Rojan Global | گزارش ران جمع‌آوری مشتری",
        f"رکوردهای استخراج‌شده این اجرا: {len(records)}",
        "اطلاعات از منابع عمومی جمع‌آوری شده؛ تقاضای خرید/آمادگی معامله تأیید مستقل نشده است.",
    ]]

    if not records:
        chunks[0].append("در این اجرا رکورد جدیدی برای گزارش وجود نداشت.")

    for index, row in enumerate(records, 1):
        company = str(row.get("company_name") or row.get("website_domain") or "نام نامشخص")
        domain = str(row.get("website") or "")
        emails = row.get("commercial_emails") or row.get("email") or []
        phones = row.get("business_phones") or row.get("phone") or []
        whatsapp = row.get("whatsapp_numbers") or []
        if isinstance(emails, str):
            emails = [emails]
        if isinstance(phones, str):
            phones = [phones]
        if isinstance(whatsapp, str):
            whatsapp = [whatsapp]
        block = (
            f"{index}) {company}\n"
            f"وب‌سایت: {domain}\n"
            f"محصول/زمینه: {row.get('product_interest', '')}\n"
            f"ایمیل: {', '.join(map(str, emails)) or 'ثبت نشده'}\n"
            f"تلفن: {', '.join(map(str, phones)) or 'ثبت نشده'}\n"
            f"واتساپ عمومی: {', '.join(map(str, whatsapp)) or 'ثبت/تأیید نشده'}"
        )
        current = "\n\n".join(chunks[-1])
        if len(current) + len(block) + 2 > 3600 and len(chunks[-1]) > 0:
            chunks.append([block])
        else:
            chunks[-1].append(block)

    try:
        for chunk in chunks:
            send("\n\n".join(chunk))
    except RuntimeError as exc:
        print(f"TELEGRAM_NOTIFY_FAILED: {exc}")
        return 1

    print(f"TELEGRAM_NOTIFY_SENT records={len(records)} messages={len(chunks)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
