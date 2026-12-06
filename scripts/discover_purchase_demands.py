"""Low-volume public discovery of purchase demand and industrial buyer signals.

This is an additive, collection-only module. It uses the existing free Bing RSS
search helper, verifies each candidate against its public source page, and never
sends email/WhatsApp or treats generic supplier registration as a live RFQ.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

# Support both direct execution (python scripts/discover_purchase_demands.py)
# and module execution (python -m scripts.discover_purchase_demands).
try:
    from discover_diesel_buyer_sites import (
        USER_AGENT,
        _is_excluded_discovery_result,
        search_rss,
    )
except ModuleNotFoundError as exc:
    if exc.name != "discover_diesel_buyer_sites":
        raise
    from scripts.discover_diesel_buyer_sites import (
        USER_AGENT,
        _is_excluded_discovery_result,
        search_rss,
    )

# Six bounded searches per scheduled run: three focused searches for each market.
# Queries intentionally cover direct factory requirements as well as formal RFQs.
QUERIES = {
    "Iran": [
        '"Iran" (diesel OR gasoil OR naphtha OR LPG OR sulfur OR bitumen OR solvent) (RFQ OR "purchase request" OR "looking for supplier" OR "need supplier" OR "buying requirement")',
        '"Iran" (factory OR manufacturer OR industrial plant OR "knowledge-based company") (raw material OR feedstock OR fuel) (purchase OR procurement OR "supplier required")',
        '"ایران" (درخواست خرید OR خریدار OR نیازمند تأمین OR تأمین‌کننده) (گازوئیل OR نفتا OR گوگرد OR حلال OR قیر OR مواد اولیه)',
    ],
    "Iraq": [
        '"Iraq" (diesel OR gasoil OR naphtha OR LPG OR sulfur OR bitumen OR solvent) (RFQ OR "purchase request" OR "looking for supplier" OR "need supplier" OR "buying requirement")',
        '"Iraq" (factory OR manufacturer OR industrial plant OR petrochemical) (raw material OR feedstock OR fuel) (purchase OR procurement OR "supplier required")',
        '"العراق" (طلب شراء OR نبحث عن مورد OR طلب عرض أسعار OR حاجة للتجهيز) (ديزل OR غازوال OR نفثا OR كبريت OR قار OR مواد أولية)',
    ],
}

PRODUCT_TERMS = {
    "diesel_gasoil": ("diesel", "gasoil", "gas oil", "en590", "گازوئیل", "نفت گاز", "ديزل", "غازوال"),
    "gasoline": ("gasoline", "petrol", "بنزین", "البنزين"),
    "lpg": ("lpg", "propane", "butane", "گاز مایع", "پروپان", "بوتان", "غاز البترول المسال", "البروبان", "البيوتان"),
    "fuel_oil": ("fuel oil", "heavy fuel oil", "mazut", "مازوت", "نفت کوره", "زيت الوقود"),
    "naphtha": ("naphtha", "نفتا", "النفثا"),
    "sulfur": ("sulfur", "sulphur", "گوگرد", "الكبريت"),
    "petroleum_solvents": ("petroleum solvent", "hydrocarbon solvent", "solvent 402", "solvent 406", "solvent 410", "حلال نفتی", "المذيبات النفطية"),
    "bitumen_asphalt": ("bitumen", "asphalt", "قیر", "البيتومين", "الأسفلت"),
    "vacuum_residue": ("vacuum residue", "vacuum bottom", "وکیوم باتوم", "وکیوم رزید", "المتبقي الفراغي"),
    "base_oil_lubcut": ("base oil", "lubcut", "روغن پایه", "لوبکات", "زيوت الأساس"),
    "petcoke_wax": ("petcoke", "petroleum coke", "paraffin wax", "slack wax", "کک نفتی", "پارافین"),
    "aromatics": ("benzene", "toluene", "xylene", "btx", "بنزن", "تولوئن", "زایلین"),
}

INDUSTRY_TERMS = (
    "factory", "factories", "manufacturer", "manufacturing", "industrial plant",
    "cement plant", "steel plant", "power plant", "chemical plant", "petrochemical",
    "polymer", "resin", "paint manufacturer", "fertilizer", "mining company",
    "glass factory", "ceramic", "rubber", "tire", "industrial boiler",
    "دانش بنیان", "کارخانه", "تولیدکننده", "صنعتی", "پتروشیمی", "نیروگاه",
    "فولاد", "سیمان", "شیمیایی", "پلیمری", "رزین", "رنگ", "کود شیمیایی",
    "مصنع", "مصانع", "شركة صناعية", "مصنع بتروكيماويات", "مصنع أسمنت",
    "محطة توليد الكهرباء", "مصنع كيميائي", "شركة تعدين",
)

EXPLICIT_DEMAND_TERMS = (
    "request for quotation", "request for quote", "rfq", "request for proposal",
    "purchase request", "buying request", "purchase requirement", "tender for supply",
    "supply tender", "procurement notice", "we need to buy", "require supply of",
    "invitation to bid", "درخواست خرید", "درخواست تأمین", "نیازمند خرید",
    "نیاز به تأمین", "استعلام قیمت", "مناقصه خرید", "طلب شراء", "طلب توريد",
    "طلب عرض أسعار", "مطلوب توريد", "مناقصة توريد",
)
SUPPLIER_SEARCH_TERMS = (
    "looking for supplier", "looking for suppliers", "supplier required",
    "seeking a supplier", "seeking suppliers", "supplier wanted",
    "we are searching for a supplier", "نبحث عن مورد", "نبحث عن موردين",
    "نیازمند تأمین‌کننده", "به دنبال تأمین‌کننده",
)
GENERIC_REGISTRATION_TERMS = (
    "supplier registration", "vendor registration", "register as a supplier",
    "ثبت نام تأمین‌کنندگان", "تسجيل الموردين",
)
CLOSED_TERMS = ("tender closed", "closed tender", "submission closed", "expired", "مناقصه بسته", "انتهت المناقصة")
OPEN_TERMS = ("open tender", "tender is open", "submission deadline", "closing date", "مهلت ارسال", "آخرین مهلت", "آخر موعد للتقديم")
EMAIL_RE = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
PHONE_RE = re.compile(r"(?<!\w)\+?\d(?:[\d\s().-]{5,22}\d)(?!\w)")


class PageText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self.in_title = False
        self.skip_depth = 0
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): (value or "") for key, value in attrs}
        if tag.lower() in {"script", "style", "noscript", "svg"}:
            self.skip_depth += 1
        if tag.lower() == "title":
            self.in_title = True
        if tag.lower() == "meta":
            name = (values.get("property") or values.get("name") or "").lower()
            if name in {"og:site_name", "og:title", "description"}:
                self.meta[name] = values.get("content", "")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript", "svg"} and self.skip_depth:
            self.skip_depth -= 1
        if tag.lower() == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        clean = re.sub(r"\s+", " ", data).strip()
        if clean:
            self.parts.append(clean)
            if self.in_title:
                self.title_parts.append(clean)

    @property
    def text(self) -> str:
        return " ".join(self.parts)


def canonical_url(url: str) -> str:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if not host or parsed.scheme not in {"http", "https"}:
        return ""
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit((parsed.scheme.lower(), host, path, "", ""))


def _fetch_public_page(url: str, timeout: int = 12) -> tuple[str, str]:
    """Fetch one page only, after checking the site's published robots.txt policy."""
    parsed = urlsplit(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    robot = urllib.robotparser.RobotFileParser()
    robot.set_url(robots_url)
    try:
        with urllib.request.urlopen(robots_url, timeout=8) as response:
            robots_payload = response.read(256_000)
        robot.parse(robots_payload.decode("utf-8", errors="replace").splitlines())
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            robot.parse([])
        else:
            # Fail closed when the site's access policy cannot be checked.
            return "", "robots_unavailable"
    except (OSError, urllib.error.URLError, TimeoutError):
        return "", "robots_unavailable"
    if not robot.can_fetch("RojanGlobalRefineryProductsResearch/1.0", url):
        return "", "blocked_robots"
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content_type = response.headers.get("Content-Type", "").lower()
            if "html" not in content_type and "xhtml" not in content_type:
                return "", "not_html"
            payload = response.read(1_200_000)
            charset = response.headers.get_content_charset() or "utf-8"
        parser = PageText()
        parser.feed(payload.decode(charset, errors="replace"))
        title = parser.meta.get("og:title") or parser.meta.get("og:site_name") or " ".join(parser.title_parts)
        return json.dumps({"title": title[:240], "text": parser.text[:100000], "meta": parser.meta}, ensure_ascii=False), "ok"
    except (OSError, urllib.error.URLError, TimeoutError, UnicodeError):
        return "", "fetch_failed"


def classify_page(text: str) -> dict[str, object] | None:
    """Classify only evidence visible on the fetched source page."""
    normalized = re.sub(r"\s+", " ", text).lower()
    products = [name for name, terms in PRODUCT_TERMS.items() if any(term.lower() in normalized for term in terms)]
    if not products:
        return None
    industries = [term for term in INDUSTRY_TERMS if term.lower() in normalized]
    explicit = [term for term in EXPLICIT_DEMAND_TERMS if term.lower() in normalized]
    supplier_search = [term for term in SUPPLIER_SEARCH_TERMS if term.lower() in normalized]
    generic_registration = [term for term in GENERIC_REGISTRATION_TERMS if term.lower() in normalized]
    # A supplier/vendor registration page alone is not a purchase demand.
    explicit = [term for term in explicit if term not in GENERIC_REGISTRATION_TERMS]
    if explicit:
        status, demand_type = "explicit_purchase_request", "purchase_request_or_tender"
    elif supplier_search:
        status, demand_type = "supplier_search_signal", "looking_for_supplier"
    elif industries:
        status, demand_type = "potential_industrial_buyer", "industrial_factory_or_consumer"
    else:
        return None
    if any(term in normalized for term in CLOSED_TERMS):
        deadline_status = "closed_or_expired_signal"
    elif any(term in normalized for term in OPEN_TERMS):
        deadline_status = "open_or_deadline_signal_check_date"
    else:
        deadline_status = "not_stated"
    evidence_terms = list(dict.fromkeys(explicit + supplier_search + industries[:4] + generic_registration[:2]))
    return {
        "demand_status": status,
        "demand_type": demand_type,
        "products": products,
        "industry_evidence": industries[:12],
        "demand_evidence_terms": evidence_terms[:12],
        "deadline_status": deadline_status,
        "explicit_demand_language_found": bool(explicit or supplier_search),
    }


def _write_outputs(records: list[dict], jsonl_path: Path, csv_path: Path) -> None:
    jsonl_path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records), encoding="utf-8")
    fields = [
        "company_name", "market", "demand_status", "demand_type", "products",
        "industry_evidence", "demand_evidence_terms", "evidence_excerpt", "deadline_status",
        "deadline_excerpt", "email", "phone", "source_url", "source_title", "checked_at_utc",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in records:
            writer.writerow({key: json.dumps(row.get(key), ensure_ascii=False) if isinstance(row.get(key), (list, dict)) else row.get(key, "") for key in fields})


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--market", choices=("Iran + Iraq",), default="Iran + Iraq")
    parser.add_argument("--max-queries", type=int, default=6)
    parser.add_argument("--max-pages", type=int, default=18)
    parser.add_argument("--jsonl", default="purchase_demands.jsonl")
    parser.add_argument("--csv", default="purchase_demands.csv")
    args = parser.parse_args()

    query_items = [(market, query) for market in ("Iran", "Iraq") for query in QUERIES[market]][:max(1, min(args.max_queries, 6))]
    candidates: dict[str, tuple[str, dict[str, str]]] = {}
    failures = 0
    for market, query in query_items:
        try:
            for result in search_rss(query)[:12]:
                url = canonical_url(result.get("url", ""))
                if not url:
                    continue
                title_snippet = (result.get("title", "") + " " + result.get("description", "")).lower()
                host = urlsplit(url).hostname or ""
                official_tender_source = host.endswith((".gov", ".gov.ir", ".gov.iq")) and any(
                    term in title_snippet for term in ("tender", "procurement", "rfq", "مناقصه", "طلب شراء", "مناقصة")
                )
                if _is_excluded_discovery_result(url, result.get("title", ""), result.get("description", "")) and not official_tender_source:
                    continue
                candidates.setdefault(url, (market, result))
        except Exception as exc:
            failures += 1
            print(f"DEMAND_SEARCH_FAILED market={market} error={type(exc).__name__}")
    print(f"DEMAND_SEARCH_DIAGNOSTICS queries={len(query_items)} candidates={len(candidates)} search_failures={failures}")

    records: list[dict] = []
    page_failures = 0
    for url, (market, result) in list(candidates.items())[:max(1, min(args.max_pages, 18))]:
        payload, fetch_status = _fetch_public_page(url)
        if fetch_status != "ok":
            page_failures += 1
            continue
        try:
            page = json.loads(payload)
        except json.JSONDecodeError:
            page_failures += 1
            continue
        text_content = page.get("text", "")
        classification = classify_page(text_content)
        if not classification:
            continue
        evidence_excerpt = ""
        for term in classification.get("demand_evidence_terms", []):
            position = text_content.lower().find(str(term).lower())
            if position >= 0:
                evidence_excerpt = re.sub(r"\\s+", " ", text_content[max(0, position - 100):position + 220]).strip()
                break
        deadline_match = re.search(
            r"(?i)(?:deadline|closing date|submission date|مهلت(?: ارسال)?|آخرین مهلت|آخر موعد للتقديم)[^.!?؛\\n]{0,180}",
            text_content,
        )
        deadline_excerpt = re.sub(r"\\s+", " ", deadline_match.group(0)).strip() if deadline_match else ""
        emails = list(dict.fromkeys(EMAIL_RE.findall(text_content)))[:8]
        phones = list(dict.fromkeys(re.sub(r"\s+", " ", value).strip() for value in PHONE_RE.findall(text_content)))[:8]
        title = str(page.get("title") or result.get("title") or "")
        domain = urlsplit(url).hostname or ""
        key_material = "|".join((url, ",".join(classification["products"]), str(classification["demand_status"])))
        row = {
            "demand_key": hashlib.sha256(key_material.encode("utf-8")).hexdigest(),
            "company_name": (page.get("meta", {}).get("og:site_name") or title or domain)[:240],
            "market": market,
            **classification,
            "evidence_excerpt": evidence_excerpt[:360],
            "deadline_excerpt": deadline_excerpt[:220],
            "email": emails,
            "phone": phones,
            "source_url": url,
            "source_title": title[:240],
            "search_result_title": result.get("title", ""),
            "search_result_snippet": result.get("description", ""),
            "checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "evidence_scope": "Fetched public source page; search snippet is context only",
            "note": "A potential industrial buyer is not proof of a current order. Confirm product, quantity, delivery, deadline and buyer authority directly.",
        }
        records.append(row)

    _write_outputs(records, Path(args.jsonl), Path(args.csv))
    counts = {}
    for row in records:
        counts[row["demand_status"]] = counts.get(row["demand_status"], 0) + 1
    print(f"DEMAND_DISCOVERY_COMPLETE verified_pages={len(records)} page_failures={page_failures} classifications={json.dumps(counts, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
