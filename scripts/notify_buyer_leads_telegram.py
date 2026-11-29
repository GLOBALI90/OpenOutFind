"""Send only newly collected buyer records and a concise run report to Telegram.

Requires TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID GitHub Actions secrets.
A persistent state file prevents the same lead from being sent twice across runs.
"""
from __future__ import annotations

import hashlib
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
SENT_STATE = Path(os.environ.get("TELEGRAM_SENT_STATE", ".cache/telegram_notified_leads.txt"))


def _api_description(raw: bytes) -> str:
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
        url, data=payload,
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
            "Check bot activation, private-chat /start, and TELEGRAM_CHAT_ID."
        ) from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach Telegram API: {exc.reason}") from None
    except (TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Telegram response failed: {type(exc).__name__}") from None
    if not result.get("ok"):
        raise RuntimeError(
            f"Telegram API returned ok=false (code {result.get('error_code', 'unknown')}): "
            f"{result.get('description') or 'unspecified error'}"
        )


def read_records() -> list[dict]:
    records: list[dict] = []
    if not FILE.exists():
        print(f"LEADS_FILE_NOT_FOUND: {FILE}")
        return records
    seen: set[str] = set()
    for line in FILE.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict) or not row.get("website"):
            continue
        key = str(row.get("lead_key") or row.get("website_domain") or row.get("website")).strip().lower()
        if key and key not in seen:
            seen.add(key)
            records.append(row)
    return records


def _record_key(row: dict) -> str:
    identity = str(row.get("lead_key") or row.get("website_domain") or row.get("website") or "").strip().lower()
    return hashlib.sha256(identity.encode("utf-8")).hexdigest() if identity else ""


def _load_sent() -> set[str]:
    if not SENT_STATE.exists():
        return set()
    return {line.strip() for line in SENT_STATE.read_text(encoding="utf-8").splitlines() if line.strip()}


def _save_sent(keys: set[str]) -> None:
    SENT_STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = SENT_STATE.with_suffix(SENT_STATE.suffix + ".tmp")
    temporary.write_text("".join(key + "\n" for key in sorted(keys)), encoding="utf-8")
    temporary.replace(SENT_STATE)


def _as_list(value: object) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [item.strip() for item in value.split(";") if item.strip()]
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value)]


def _format_record(index: int, row: dict) -> str:
    company = str(row.get("company_name") or row.get("website_domain") or "نام شرکت ثبت نشده")
    emails = _as_list(row.get("commercial_emails") or row.get("email"))
    phones = _as_list(row.get("business_phones") or row.get("phone"))
    whatsapp = _as_list(row.get("whatsapp_numbers"))
    demand = "نشانه خرید/مناقصه یافت شده" if row.get("purchase_intent_status") == "explicit_procurement_signal" else "تناسب صنعتی؛ تقاضای فعال هنوز تأیید نشده"
    return (
        f"{index}) {company}\n"
        f"کشور: {row.get('target_market') or row.get('country') or 'نامشخص'}\n"
        f"محصول مرتبط: {row.get('product_interest') or 'نیازمند بررسی'}\n"
        f"نوع خریدار: {row.get('industry') or row.get('buyer_type') or 'نامشخص'}\n"
        f"وضعیت تقاضا: {demand}\n"
        f"وب‌سایت: {row.get('website') or 'ثبت نشده'}\n"
        f"ایمیل: {', '.join(emails) or 'ثبت نشده'}\n"
        f"تلفن: {', '.join(phones) or 'ثبت نشده'}\n"
        f"واتساپ عمومی: {', '.join(whatsapp) or 'ثبت/تأیید نشده'}"
    )


def main() -> int:
    if not TOKEN or not CHAT_ID:
        missing = [name for name, value in (
            ("TELEGRAM_BOT_TOKEN", TOKEN), ("TELEGRAM_CHAT_ID", CHAT_ID)
        ) if not value]
        print("TELEGRAM_NOTIFY_SKIPPED: missing GitHub Actions secret(s): " + ", ".join(missing))
        return 0

    records = read_records()
    sent = _load_sent()
    pending = [(row, _record_key(row)) for row in records]
    pending = [(row, key) for row, key in pending if key and key not in sent]

    header = [
        "🛢️ Rojan Global | گزارش مشتری‌یابی پالایشگاهی",
        f"رکوردهای معتبر این اجرا: {len(records)}",
        f"مشتریان جدید برای ارسال تلگرام: {len(pending)}",
        "فقط سرنخ‌های تجاری/صنعتی مرتبط گزارش می‌شوند؛ تناسب صنعتی به‌تنهایی اثبات سفارش یا خرید قطعی نیست.",
    ]
    if not pending:
        header.append("در این اجرا مشتری جدیدی برای ارسال وجود ندارد؛ از ارسال تکراری جلوگیری شد.")

    chunks: list[tuple[str, list[str]]] = [("\n\n".join(header), [])]
    for index, (row, key) in enumerate(pending, 1):
        block = _format_record(index, row)
        current = chunks[-1][0]
        if len(current) + len(block) + 4 > 3600:
            chunks.append((block, [key]))
        else:
            chunks[-1] = (current + "\n\n" + block, chunks[-1][1] + [key])

    try:
        # First message is always the run summary. Lead messages are chunked to Telegram limits.
        send(chunks[0][0])
        for message, keys in chunks[1:]:
            send(message)
            sent.update(keys)
            _save_sent(sent)
        sent.update(chunks[0][1])
        _save_sent(sent)
    except RuntimeError as exc:
        print(f"TELEGRAM_NOTIFY_FAILED: {exc}")
        return 1

    print(f"TELEGRAM_NOTIFY_SENT new_records={len(pending)} total_records={len(records)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
