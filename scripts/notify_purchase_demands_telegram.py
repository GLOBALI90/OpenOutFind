"""Optional Telegram summary for newly discovered public purchase-demand signals."""
from __future__ import annotations

import hashlib
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
INPUT = Path(os.environ.get("PURCHASE_DEMANDS_FILE", "purchase_demands.jsonl"))
STATE = Path(os.environ.get("PURCHASE_DEMANDS_SENT_STATE", ".cache/telegram_notified_demands.txt"))


def _read_rows() -> list[dict]:
    if not INPUT.exists():
        return []
    rows: list[dict] = []
    seen: set[str] = set()
    for line in INPUT.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        key = str(row.get("demand_key") or "").strip() if isinstance(row, dict) else ""
        if key and key not in seen:
            seen.add(key)
            rows.append(row)
    return rows


def _send(message: str) -> None:
    payload = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": message[:3900],
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=25) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API returned ok=false: {result.get('description', 'unknown error')}")


def main() -> int:
    if not TOKEN or not CHAT_ID:
        print("PURCHASE_DEMAND_TELEGRAM_SKIPPED: Telegram secrets are not configured.")
        return 0
    rows = _read_rows()
    STATE.parent.mkdir(parents=True, exist_ok=True)
    sent = set(STATE.read_text(encoding="utf-8").splitlines()) if STATE.exists() else set()
    pending = [row for row in rows if row["demand_key"] not in sent]
    counts = {
        "explicit_purchase_request": sum(row.get("demand_status") == "explicit_purchase_request" for row in rows),
        "supplier_search_signal": sum(row.get("demand_status") == "supplier_search_signal" for row in rows),
        "potential_industrial_buyer": sum(row.get("demand_status") == "potential_industrial_buyer" for row in rows),
    }
    lines = [
        "🔎 Rojan Global | گزارش تقاضای خرید عمومی",
        f"نتایج بررسی‌شده: {len(rows)} | درخواست خرید صریح: {counts['explicit_purchase_request']} | جست‌وجوی تأمین‌کننده: {counts['supplier_search_signal']} | کارخانه بالقوه: {counts['potential_industrial_buyer']}",
        "این گزارش فقط بر پایه صفحات عمومی بررسی‌شده است؛ مشتری بالقوه به معنی سفارش قطعی نیست.",
    ]
    for index, row in enumerate(pending[:12], 1):
        products = ", ".join(row.get("products") or [])
        emails = ", ".join(row.get("email") or []) or "ثبت نشده"
        phones = ", ".join(row.get("phone") or []) or "ثبت نشده"
        lines.append(
            f"\n{index}) {row.get('company_name') or 'نامشخص'} | {row.get('market') or 'نامشخص'}"
            f"\nوضعیت: {row.get('demand_status')} | محصول: {products or 'نامشخص'}"
            f"\nمدرک صفحه: {row.get('evidence_excerpt') or 'عبارت مدرک استخراج نشد'}"
            f"\nمهلت: {row.get('deadline_excerpt') or row.get('deadline_status') or 'اعلام نشده'}"
            f"\nایمیل: {emails} | تلفن: {phones}"
            f"\nمنبع: {row.get('source_url')}"
        )
    if not pending:
        lines.append("\nتقاضای جدیدی برای گزارش وجود ندارد؛ از ارسال تکراری جلوگیری شد.")
    _send("\n".join(lines))
    sent.update(row["demand_key"] for row in pending)
    STATE.write_text("".join(key + "\n" for key in sorted(sent)), encoding="utf-8")
    print(f"PURCHASE_DEMAND_TELEGRAM_SENT new={len(pending)} checked={len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
