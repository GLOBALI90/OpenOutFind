"""Permission-respecting diesel buyer collector.

Candidate company URLs are discovered at run time by scripts/discover_diesel_buyer_sites.py
and may be supplemented with manually supplied public URLs. This crawler stays on
each candidate host, obeys robots.txt, supports Chinese/French/Arabic fuel and sector
terms, deduplicates against the Leads tab, and never sends messages.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections import deque
from html.parser import HTMLParser
from pathlib import Path

USER_AGENT = "RojanGlobalRefineryProductsResearch/1.0 (+public-company-research)"
EMAIL_RE = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
PHONE_RE = re.compile(r"(?<!\w)\+?\d(?:[\d\s().-]{5,22}\d)(?!\w)")
DIESEL_TERMS = (
    "diesel", "gasoil", "gas oil", "diesel fuel", "diesel generator",
    "diesel-powered", "diesel powered", "diesel genset", "diesel fuel supply",
    "diesel consumption", "diesel fleet",
    "柴油", "柴油燃料", "燃料采购", "柴油采购", "柴油发电机", "柴油机组",
    "carburant diesel", "achat de gasoil", "groupe électrogène diesel",
    "combustível diesel", "gasóleo", "gerador a diesel",
    "وقود الديزل", "شراء الديزل", "مولدات الديزل", "زيت الغاز",
)
FUEL_PRODUCT_TERMS = {
    "diesel_gasoil": ("diesel", "gasoil", "gas oil", "diesel fuel", "EN590", "Euro 4 diesel", "Euro 5 diesel", "گازوئیل", "نفت گاز", "سوخت دیزل", "الديزل", "زيت الغاز", "وقود الديزل", "كازويل"),
    "gasoline": ("gasoline", "petrol", "motor spirit", "بنزین", "البنزين"),
    "lpg_propane_butane": ("lpg", "liquefied petroleum gas", "propane", "butane", "گاز مایع", "پروپان", "بوتان", "غاز البترول المسال", "غاز مسال", "البروبان", "البيوتان"),
    "fuel_oil": ("fuel oil", "heavy fuel oil", "HFO", "mazut", "نفت کوره", "مازوت", "زيت الوقود", "الفيول", "المازوت"),
    "naphtha": ("light naphtha", "heavy naphtha", "naphtha", "نفتا", "النفثا", "النافتا"),
    "petroleum_solvents": ("petroleum solvent", "hydrocarbon solvent", "industrial solvent", "solvent 402", "solvent 406", "solvent 410", "402 solvent", "406 solvent", "410 solvent", "حلال نفتی", "حلال هیدروکربنی", "حلال 402", "حلال 406", "حلال 410", "المذيبات النفطية", "المذيبات الهيدروكربونية"),
    "sulfur": ("granular sulfur", "granular sulphur", "sulfur", "sulphur", "گوگرد", "الكبريت"),
    "vacuum_bottoms": ("vacuum bottom", "vacuum bottoms", "vacuum residue", "VB", "bitumen feedstock", "وکیوم باتوم", "وکیوم رزید", "المتبقي الفراغي", "متبقي التقطير الفراغي"),
    "petroleum_malch": ("petroleum mulch", "malch", "oil mulch", "مالچ نفتی", "مالچ", "المالش النفطي"),
    "refinery_oil_cuts": ("light raw oil", "heavy raw oil", "refinery oil cut", "oil distillate cut", "روغن خام سبک", "روغن خام سنگین", "برش روغنی سبک", "برش روغنی سنگین", "المقطرات النفطية", "المشتقات النفطية"),
    "lubcut_base_oil_feed": ("lubcut", "lub cut", "base oil feedstock", "lubricant base oil refinery", "برش روغنی", "لوبکات", "روغن خام سبک", "روغن خام سنگین", "زيوت الأساس", "زيوت التشحيم"),
    "kerosene_aviation": ("kerosene", "jet fuel", "aviation turbine fuel", "ATK", "JP4", "نفت سفید", "سوخت هواپیما", "الكيروسين", "وقود الطائرات"),
    "refinery_recycle_cuts": ("isorecycle", "iso recycle", "isofeed", "iso feed", "refinery recycle stream", "petroleum cut", "برش نفتی", "آیزوریسایکل", "آیزوفید", "لقيم التكرير", "مقاطع هيدروكربونية"),
    "bitumen": ("bitumen", "asphalt bitumen", "قیر", "البيتومين", "القار"),
    "petroleum_coke": ("petroleum coke", "petcoke", "calcined petroleum coke", "کک نفتی", "کک کلسینه", "فحم الكوك البترولي"),
    "petroleum_wax_paraffin": ("paraffin wax", "petroleum wax", "slack wax", "موم پارافین", "پارافین", "شمع النفط"),
    "aromatics_btx": ("benzene", "toluene", "xylene", "BTX", "aromatic hydrocarbons", "بنزن", "تولوئن", "زایلین", "العطريات", "البنزين العطري"),
    "base_oils": ("base oil", "group I base oil", "group II base oil", "روغن پایه", "زيوت الأساس"),
    "refinery_gases": ("refinery gas", "refinery off-gas", "fuel gas", "گاز پالایشگاهی", "گاز سوخت", "غاز المصفاة"),
}
EXISTING_COMPANY_DOMAINS: set[str] = set()
SUCCESSFULLY_FETCHED_DOMAINS: set[str] = set()
OSM_SEED_DOMAINS: set[str] = set()
CHECKED_DOMAINS_FILE = Path('.cache/diesel_checked_domains_v3.tsv')

BUYER_SECTOR_TERMS = {
    "fuel_importer_distributor": ("fuel importer", "diesel importer", "gasoil importer", "petroleum products importer", "refined products importer", "oil marketing company", "fuel distributor", "petroleum distributor", "bulk fuel buyer", "fuel procurement", "مستورد سوخت", "واردکننده فرآورده نفتی", "توزیع فرآورده نفتی", "واردکننده مشتقات نفتی", "خریدار فرآورده نفتی", "مستوردو الوقود", "موزعو المنتجات النفطية", "مشتري الوقود بالجملة"),
    "industrial_fuel_consumers": ("industrial fuel procurement", "diesel consumption", "fuel purchasing", "power plant fuel", "cement plant fuel", "fleet fuel buyer", "industrial petroleum products", "industrial feedstock buyer", "مصرف کننده صنعتی سوخت", "خرید گازوئیل صنعتی", "مصرف کننده فرآورده نفتی", "خرید مواد اولیه نفتی", "تامین خوراک صنعتی", "استهلاك صناعي", "شراء الوقود الصناعي", "محطات توليد الكهرباء", "مصانع الاسمنت"),
    "petrochemical_downstream": ("petrochemical feedstock", "naphtha cracker", "hydrocarbon processing", "downstream refinery", "petroleum feedstock buyer", "petrochemical plant", "پتروشیمی", "فرآوری هیدروکربن", "خوراک پتروشیمی", "واحد الفین", "صناعة البتروكيماويات", "مصنع بتروكيماويات", "مواد أولية بتروكيماوية"),
    "bitumen_asphalt": ("bitumen producer", "asphalt plant", "bitumen feedstock", "قیرسازی", "کارخانه قیر", "مصنع الأسفلت", "إنتاج البيتومين", "مصنع القار"),
    "sulfur_chemical_fertilizer": ("sulfuric acid plant", "sulphuric acid manufacturer", "fertilizer manufacturer", "sulfur procurement", "کارخانه اسید سولفوریک", "تولید کود شیمیایی", "مصنع حمض الكبريتيك", "مصنع الأسمدة"),
    "solvent_paint_resin": ("solvent manufacturer", "paint manufacturer", "resin producer", "adhesive manufacturer", "industrial coatings", "تولید رنگ", "رزین", "چسب صنعتی", "مصنع الدهانات", "منتج الراتنجات", "صناعة المواد اللاصقة"),
    "lubricant_base_oil": ("base oil refinery", "lubricant manufacturer", "lubricating oil producer", "base oil feedstock", "تولید روغن پایه", "روغن روانکار", "مصنع زيوت التشحيم", "منتج زيوت الأساس"),
    "lpg_bulk_distribution": ("LPG distributor", "propane importer", "butane importer", "bulk LPG terminal", "گاز مایع عمده", "موزع الغاز المسال", "مستورد البروبان", "مستورد البيوتان"),
    "aviation_fuel_qualified": ("aviation fuel supplier", "airport fuel procurement", "jet fuel importer", "سوخت‌رسانی فرودگاهی", "توريد وقود الطائرات", "مشتريات وقود الطيران"),
    "power_generation_energy": ("power plant fuel procurement", "thermal power station", "power generation fuel", "electricity generation plant", "fuel oil power station", "نیروگاه حرارتی", "خرید سوخت نیروگاه", "تولید برق", "محطة توليد الكهرباء", "محطة كهرباء", "وقود محطات الطاقة"),
    "cement_ceramics_bricks": ("cement manufacturer", "cement plant", "brick factory", "ceramic manufacturer", "kiln fuel procurement", "کارخانه سیمان", "تولید سیمان", "کارخانه آجر", "سرامیک صنعتی", "مصنع الاسمنت", "مصنع الطوب", "مصنع السيراميك"),
    "steel_metal_processing": ("steel mill", "steel manufacturer", "metal smelter", "foundry", "metal processing plant", "فولادسازی", "کارخانه فولاد", "ذوب فلزات", "ریخته گری", "مصنع الحديد والصلب", "مصهر المعادن"),
    "glass_industrial_heating": ("glass manufacturer", "glass factory", "industrial furnace", "industrial boiler fuel", "شیشه سازی", "کارخانه شیشه", "کوره صنعتی", "بویلر صنعتی", "مصنع الزجاج", "الأفران الصناعية"),
    "marine_bunkering_shipping": ("marine bunker fuel buyer", "bunker supplier", "port fuel procurement", "ship fuel distributor", "کشتی سوخت رسانی", "سوخت دریایی", "خرید سوخت کشتی", "وقود السفن", "تموين السفن", "وقود بحري"),
    "mining_heavy_equipment": ("mining operator fuel procurement", "mine operations diesel", "quarry operator fuel", "heavy equipment fleet fuel", "معدن و ماشین آلات معدنی", "مصرف سوخت معدن", "معدات التعدين", "وقود معدات ثقيلة"),
    "commercial_transport_fleets": ("commercial truck fleet fuel", "logistics fleet fuel procurement", "transport company fuel buyer", "fleet refuelling", "شرکت حمل و نقل ناوگان", "خرید سوخت ناوگان", "أسطول النقل", "شراء وقود الشاحنات"),
    "industrial_boilers_generators": ("industrial boiler fuel", "generator fuel procurement", "captive power generator", "industrial heating fuel", "مصرف سوخت دیگ بخار", "خرید سوخت ژنراتور صنعتی", "غلايات صناعية", "مولدات صناعية"),
    "chemical_processing": ("chemical processing plant", "chemical manufacturer feedstock", "industrial chemical production", "کارخانه مواد شیمیایی", "تولید مواد شیمیایی", "مصنع كيماويات", "الصناعات الكيميائية"),
    "petroleum_coke_consumers": ("petroleum coke buyer", "petcoke consumer", "carbon electrode manufacturer", "graphite electrode plant", "کک نفتی", "مصرف کننده کک نفتی", "مصنع أقطاب الكربون"),
    "paraffin_wax_consumers": ("paraffin wax buyer", "candle manufacturer", "wax paper manufacturer", "rubber wax manufacturer", "تولیدکننده شمع", "مصرف کننده پارافین", "مصنع الشموع"),
    "procurement_evidence": ("request for quotation", "RFQ", "purchase tender", "procurement notice", "supplier registration", "import tender", "درخواست خرید", "مناقصه خرید", "طلب شراء", "مناقصة توريد", "طلب عرض أسعار"),
}
CONTACT_PATH_HINTS = ("contact", "about", "company", "location", "procurement", "fuel", "fleet", "operations", "services", "projects", "facilities", "energy", "business")

# Hard exclusions: this project finds commercial buyers, not cultural, religious,
# educational, entertainment, tourism, media, or community organizations.
NONCOMMERCIAL_HOST_MARKERS = (
    "museum", "theatre", "theater", "gallery", "heritage", "tourism", "tourist",
    "hotel", "resort", "school", "university", "college", "academy", "church",
    "mosque", "temple", "festival", "sportsclub", "footballclub", "charity",
    "nonprofit", "non-profit", "library", "newspaper", "radio", "television",
    "cinema", "wedding", "artscenter", "culturalcenter",
)
NONCOMMERCIAL_TITLE_PHRASES = (
    "museum", "art gallery", "cultural center", "cultural centre", "heritage site",
    "tourism board", "tourist attraction", "travel guide", "religious institution",
    "place of worship", "school website", "university department", "sports club",
    "football club", "music festival", "film festival", "wedding venue",
    "community arts", "theatre company", "theater company",
)

def _is_noncommercial_or_cultural_site(host: str, title_text: str = "") -> bool:
    host_key = (host or "").lower().removeprefix("www.")
    labels = tuple(part for part in re.split(r"[^a-z0-9]+", host_key) if part)
    if any(marker in labels or marker in host_key for marker in NONCOMMERCIAL_HOST_MARKERS):
        return True
    if host_key.endswith((".edu", ".edu.ir", ".ac.ir", ".school", ".museum")):
        return True
    title = " ".join((title_text or "").lower().split())
    return any(phrase in title for phrase in NONCOMMERCIAL_TITLE_PHRASES)



class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.links: list[str] = []
        self.title_parts: list[str] = []
        self.in_title = False
        self.site_name = ""

    def handle_starttag(self, tag: str, attrs) -> None:
        attrs = dict(attrs)
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if tag == "title":
            self.in_title = True
        if tag == "meta" and attrs.get("property") == "og:site_name":
            self.site_name = attrs.get("content", "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        cleaned = " ".join(data.split())
        if cleaned:
            self.parts.append(cleaned)
            if self.in_title:
                self.title_parts.append(cleaned)


def _public_http_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and not parsed.username and not parsed.password


def _domain_key(value: str) -> str:
    candidate = value.strip()
    if not candidate:
        return ""
    parsed = urllib.parse.urlparse(candidate if "://" in candidate else "//" + candidate)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    return host


def ordered_unique_seeds(seed_files: list[Path]) -> list[str]:
    ordered: list[str] = []
    seen_urls: set[str] = set()
    seen_domains: set[str] = set()
    for seed_file in seed_files:
        if not seed_file.exists():
            continue
        for raw in seed_file.read_text(encoding="utf-8").splitlines():
            seed = raw.strip()
            if not seed or seed.startswith("#") or not _public_http_url(seed):
                continue
            url_key = urllib.parse.urldefrag(seed)[0].rstrip("/").lower()
            domain_key = _domain_key(seed)
            if not domain_key or url_key in seen_urls or domain_key in seen_domains:
                continue
            seen_urls.add(url_key)
            seen_domains.add(domain_key)
            ordered.append(seed)
    return ordered


def read_existing_company_domains() -> set[str]:
    """Read the durable Leads tab before collection so known companies are recognised."""
    endpoint = os.environ.get("GOOGLE_SHEETS_API_URL", "").strip()
    token = os.environ.get("GOOGLE_SHEETS_API_TOKEN", "").strip()
    if not endpoint or not token:
        raise RuntimeError("Google Sheets bridge secrets are required before lead collection.")
    payload = json.dumps({"action": "read", "tab": "Leads", "token": token}).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Could not read existing Leads before collection: {type(exc).__name__}: {exc}") from exc
    if not isinstance(result, dict) or not result.get("ok") or not isinstance(result.get("rows"), list):
        raise RuntimeError("Google Sheets did not return a valid existing Leads table; refusing collection.")
    domains: set[str] = set()
    for row in result["rows"]:
        if not isinstance(row, dict):
            continue
        for field in ("website", "discovered_url", "website_domain"):
            domain = _domain_key(str(row.get(field) or ""))
            if domain:
                domains.add(domain)
                break
    return domains


def _robots_parser(base_url: str) -> urllib.robotparser.RobotFileParser:
    parsed = urllib.parse.urlparse(base_url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    parser = urllib.robotparser.RobotFileParser()
    parser.set_url(robots_url)
    try:
        request = urllib.request.Request(robots_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=5) as response:
            parser.parse(response.read(256_000).decode("utf-8", "replace").splitlines())
    except urllib.error.HTTPError as exc:
        # RFC 9309 treats a missing robots.txt (404/410) as unavailable, not as
        # a blanket prohibition. Explicit access-denial and server errors remain closed.
        if exc.code in {404, 410}:
            parser.parse(["User-agent: *", "Allow: /"])
            print(f"ROBOTS_NOT_FOUND_ALLOW domain={parsed.hostname} status={exc.code}")
        else:
            parser.parse(["User-agent: *", "Disallow: /"])
            print(f"ROBOTS_UNAVAILABLE_BLOCK domain={parsed.hostname} status={exc.code}")
    except Exception as exc:
        # Network/server failures remain fail-closed; never bypass an unknown policy.
        parser.parse(["User-agent: *", "Disallow: /"])
        print(f"ROBOTS_FETCH_FAILED_BLOCK domain={parsed.hostname} reason={type(exc).__name__}")
    return parser


def _fetch(url: str) -> tuple[str, PageParser] | None:
    # Public directories sometimes contain literal spaces in document links.
    # Encode path/query components before urllib validates the request target.
    try:
        parsed = urllib.parse.urlsplit(url)
        safe_path = urllib.parse.quote(parsed.path, safe="/%:@!$&'()*+,;=-._~")
        safe_query = urllib.parse.quote(parsed.query, safe="=&?/:;+,%@!$'()*,-._~")
        safe_url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, safe_path, safe_query, ""))
        request = urllib.request.Request(safe_url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
        with urllib.request.urlopen(request, timeout=6) as response:
            content_type = response.headers.get_content_type()
            if content_type not in {"text/html", "application/xhtml+xml"}:
                return None
            body = response.read(750_000).decode(response.headers.get_content_charset() or "utf-8", "replace")
            parser = PageParser()
            parser.feed(body)
            return response.geturl(), parser
    except Exception as exc:
        # One malformed URL or remote-site failure must never abort the market batch.
        print(f"PAGE_FETCH_FAILED reason={type(exc).__name__}")
        return None

def _normalise_phone(raw: str) -> str:
    value = re.sub(r"[^\d+]", "", raw)
    if value.startswith("00"):
        value = "+" + value[2:]
    digits = re.sub(r"\D", "", value)
    # Reject IDs, timestamps, dates, short extensions and implausibly long digit runs.
    if not 8 <= len(digits) <= 15 or len(set(digits)) == 1:
        return ""
    if re.fullmatch(r"(?:19|20)\d{6}", digits):
        return ""
    return ("+" + digits) if value.startswith("+") else digits


def _is_qualified_buyer(product_hits: list[str], sector_hits: dict[str, list[str]]) -> bool:
    # Generic directory/industry words alone are too weak to establish fuel consumption.
    generic = {"agriculture", "shipping", "vessel", "mining", "mineração", "تعدين",
               "portuaire", "industrial manufacturing", "工厂", "مصنع صناعي"}
    specific = any(term.lower() not in generic for values in sector_hits.values() for term in values)
    return bool(product_hits) and specific


def _contact_data(text: str, links: list[str]) -> tuple[list[str], list[str], list[str], str, list[str]]:
    email_values = set(EMAIL_RE.findall(text))
    phone_values = set(PHONE_RE.findall(text))
    wa_numbers: set[str] = set()
    wa_evidence: set[str] = set()

    for link in links:
        absolute = urllib.parse.urljoin("https://placeholder.invalid", link.strip())
        parsed = urllib.parse.urlparse(absolute)
        host = (parsed.hostname or "").lower()
        query = urllib.parse.parse_qs(parsed.query)

        if parsed.scheme.lower() == "mailto":
            address = urllib.parse.unquote(parsed.path).split("?", 1)[0].strip()
            if address:
                email_values.add(address)
        elif parsed.scheme.lower() == "tel":
            phone_values.add(urllib.parse.unquote(parsed.path))

        raw = ""
        if host == "wa.me":
            raw = parsed.path.strip("/").split("/", 1)[0]
        elif host in {"api.whatsapp.com", "www.whatsapp.com", "whatsapp.com"} and parsed.path.startswith("/send"):
            raw = (query.get("phone") or [""])[0]
        if raw:
            normalised_raw = raw if raw.startswith(("+", "00")) else "+" + raw
            number = _normalise_phone(normalised_raw)
            if number:
                wa_numbers.add(number)
                wa_evidence.add(link)

    emails = sorted({
        urllib.parse.unquote(e).strip().lower()
        for e in email_values
        if re.fullmatch(r"(?i)[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", urllib.parse.unquote(e).strip())
    })
    phones = sorted({p for raw in phone_values if (p := _normalise_phone(raw))})
    status = "explicit_link" if wa_numbers else "not_verified"
    return emails, phones, sorted(wa_numbers), status, sorted(wa_evidence)


def collect_company(seed_url: str, market: str, max_pages: int = 5) -> dict | None:
    seed_url = seed_url.strip()
    if not _public_http_url(seed_url):
        return None
    parsed_seed = urllib.parse.urlparse(seed_url)
    host = (parsed_seed.hostname or "").lower()
    robots = _robots_parser(seed_url)
    queue = deque([seed_url])
    visited: set[str] = set()
    all_text: list[str] = []
    all_links: list[str] = []
    source_urls: list[str] = []
    company_name = host
    while queue and len(visited) < max_pages:
        url = queue.popleft()
        url, _frag = urllib.parse.urldefrag(url)
        if url in visited or not _public_http_url(url):
            continue
        parsed = urllib.parse.urlparse(url)
        if (parsed.hostname or "").lower() != host:
            continue
        if not robots.can_fetch(USER_AGENT, url):
            print(f"PAGE_BLOCKED_ROBOTS domain={host} path={parsed.path or '/'}")
            continue
        visited.add(url)
        result = _fetch(url)
        if result is None:
            print(f"PAGE_FETCH_FAILED domain={host} path={parsed.path or '/'}")
            continue
        final_url, page = result
        SUCCESSFULLY_FETCHED_DOMAINS.add(host.removeprefix('www.'))
        if (urllib.parse.urlparse(final_url).hostname or "").lower() != host:
            continue
        text = " ".join(page.parts)
        all_text.append(text)
        all_links.extend(page.links)
        source_urls.append(final_url)
        if page.site_name or page.title_parts:
            company_name = page.site_name or " ".join(page.title_parts)[:160]
        for href in page.links:
            absolute = urllib.parse.urljoin(final_url, href)
            link = urllib.parse.urlparse(absolute)
            if (link.hostname or "").lower() == host and any(h in link.path.lower() for h in CONTACT_PATH_HINTS):
                if absolute not in visited and absolute not in queue:
                    queue.append(absolute)
        time.sleep(0.25)

    combined = " ".join(all_text).lower()
    page_titles = company_name
    if _is_noncommercial_or_cultural_site(host, page_titles):
        print(f"REJECT_NONCOMMERCIAL_OR_CULTURAL domain={host}")
        return None
    product_evidence = {
        category: sorted({term for term in terms if term in combined})
        for category, terms in FUEL_PRODUCT_TERMS.items()
    }
    product_evidence = {key: values for key, values in product_evidence.items() if values}
    product_hits = sorted({term for values in product_evidence.values() for term in values})
    product_categories = sorted(product_evidence)
    qualified_sectors = {
        sector: [term for term in terms if term in combined]
        for sector, terms in BUYER_SECTOR_TERMS.items()
    }
    qualified_sectors = {key: values for key, values in qualified_sectors.items() if values}
    if not product_evidence or not _is_qualified_buyer(product_hits, qualified_sectors):
        print(
            f"REJECT_NOT_QUALIFIED_BUYER domain={host} pages_fetched={len(source_urls)} "
            f"fuel_product_hits={len(product_hits)} buyer_sector_hits={len(qualified_sectors)}"
        )
        return None
    sector_hits = qualified_sectors
    purchase_terms = sector_hits.get("procurement_evidence", [])
    purchase_intent_status = "explicit_procurement_signal" if purchase_terms else "industry_fit_only"

    emails, phones, whatsapp, wa_status, wa_evidence = _contact_data(" ".join(all_text), all_links)
    direct = bool(product_hits)
    score = min(100, (65 if direct else 0) + min(25, 8 * len(sector_hits)) + (5 if emails else 0) + (5 if phones else 0))
    domain = host.removeprefix("www.")
    key = hashlib.sha256(domain.encode("utf-8")).hexdigest()[:24]
    return {
        "lead_key": key,
        "lead_id": key,
        "company_name": company_name,
        "website": f"{parsed_seed.scheme}://{parsed_seed.netloc}",
        "website_domain": domain,
        "market_search_bucket": market,
        "target_market": market,
        "source": (
            f"OpenStreetMap contributors (ODbL; Geofabrik regional extract) + public company website: {parsed_seed.scheme}://{parsed_seed.netloc}"
            if domain in OSM_SEED_DOMAINS
            else f"Public company website: {parsed_seed.scheme}://{parsed_seed.netloc}"
        ),
        "source_provider": (
            "openstreetmap_geofabrik_and_public_company_website"
            if domain in OSM_SEED_DOMAINS
            else "public_company_website"
        ),
        "lead_segment": "Refinery product buyer research",
        "product_interest": ", ".join(product_categories),
        "fuel_product_categories": product_categories,
        "product_family_count": len(product_categories),
        "purchase_intent_status": purchase_intent_status,
        "purchase_intent_evidence": purchase_terms,
        "fuel_product_evidence_terms": product_evidence,
        "lead_source": "public_company_website_research",
        "industry": ", ".join(sorted(sector_hits)),
        "email": "; ".join(emails),
        "phone": "; ".join(phones),
        "whatsapp": "; ".join(whatsapp),
        "evidence": "Refinery products: " + ", ".join(product_hits) + "; buyer sectors: " + ", ".join(sorted(sector_hits)) + "; purchase intent: " + (", ".join(purchase_terms) if purchase_terms else "not found"),
        "lead_score": score,
        "collected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "country": market if market in {"Iran", "Iraq", "Afghanistan", "Egypt", "Morocco"} else "",
        "city": "",
        "buyer_type": ("fuel_importer_distributor_evidence" if "fuel_importer_distributor" in sector_hits else "direct_fuel_consumer_evidence"),
        "diesel_evidence_terms": product_evidence.get("diesel_gasoil", []),
        "refinery_product_evidence": product_evidence,
        "sector_evidence": sector_hits,
        "commercial_emails": emails,
        "business_phones": phones,
        "whatsapp_numbers": whatsapp,
        "whatsapp_status": wa_status,
        "whatsapp_evidence": wa_evidence,
        "outreach_consent_status": "not_recorded",
        "email_send_status": "not_sent",
        "whatsapp_send_status": "not_sent",
        "contact_validation": "format_only_not_mailbox_verified" if emails else "not_found",
        "qualification_score": score,
        "source_urls": sorted(set(source_urls)),
        "evidence_note": "At least one target refinery petroleum product family and a relevant buyer, consumer, importer, distributor, or downstream-industry phrase were found on the public company website. This is a prospect signal, not proof of an active purchase, order volume, supply eligibility, or the company’s physical country; verify during qualification.",
        "collected_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", required=True)
    parser.add_argument("--market", default="Iran + Iraq", choices=("Global", "Iran", "Iraq", "Iran + Iraq", "Afghanistan", "Egypt", "Morocco"))
    parser.add_argument("--max-pages", type=int, default=3)
    parser.add_argument("--max-domains", type=int, default=250)
    parser.add_argument("--max-seconds", type=int, default=3000)
    parser.add_argument("--output", default="diesel_leads.jsonl")
    parser.add_argument("--target-new", type=int, default=500)
    args = parser.parse_args()
    global EXISTING_COMPANY_DOMAINS, OSM_SEED_DOMAINS
    EXISTING_COMPANY_DOMAINS = read_existing_company_domains()
    osm_domains_file = Path(".cache/osm_seed_domains.txt")
    if osm_domains_file.exists():
        OSM_SEED_DOMAINS = {line.strip().lower().removeprefix("www.") for line in osm_domains_file.read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")}
    print(f"OSM_SEED_PROVENANCE_LOADED domains={len(OSM_SEED_DOMAINS)}")
    print(f"EXISTING_LEADS_READ count={len(EXISTING_COMPANY_DOMAINS)} tab=Leads")
    seeds = ordered_unique_seeds([Path(args.seeds)])
    print(f"SEED_QUEUE_READY unique_company_domains={len(seeds)}")
    rows: dict[str, dict] = {}
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("", encoding="utf-8")
    started = time.monotonic()
    deadline = started + max(60, args.max_seconds)
    domains_started = 0
    skipped_existing = 0
    rejected_not_qualified = 0

    def write_checkpoint() -> None:
        temp_path = output_path.with_suffix(output_path.suffix + ".tmp")
        with temp_path.open("w", encoding="utf-8") as handle:
            for item in rows.values():
                handle.write(json.dumps(item, ensure_ascii=False) + "\n")
        temp_path.replace(output_path)

    for index, seed in enumerate(seeds, start=1):
        if len(rows) >= max(1, args.target_new):
            print(f"TARGET_REACHED new_candidates={len(rows)}")
            break
        if domains_started >= max(1, args.max_domains):
            print(f"DOMAIN_LIMIT_REACHED inspected={domains_started} limit={args.max_domains}")
            break
        if time.monotonic() >= deadline:
            print(f"TIME_BUDGET_REACHED elapsed_seconds={int(time.monotonic()-started)} candidates={len(rows)}")
            break
        domain = _domain_key(seed)
        if not domain:
            continue
        if domain in EXISTING_COMPANY_DOMAINS:
            skipped_existing += 1
            print(f"SKIP_EXISTING_DOMAIN domain={domain}")
            continue
        domains_started += 1
        print(f"DOMAIN_START index={domains_started}/{args.max_domains} seed_index={index}/{len(seeds)} domain={domain}")
        row = collect_company(seed, args.market, max(1, min(args.max_pages, 5)))
        if row:
            if row["website_domain"] in EXISTING_COMPANY_DOMAINS:
                skipped_existing += 1
                print(f"SKIP_EXISTING_DOMAIN domain={row['website_domain']}")
                continue
            row["record_status"] = "new_company_candidate"
            row["previously_in_leads"] = False
            rows[row["lead_key"]] = row
            write_checkpoint()
            print(f"COMPANY_CHECKPOINT_SAVED domain={row['website_domain']} candidates={len(rows)} emails={len(row.get('commercial_emails', []))} phones={len(row.get('business_phones', []))} whatsapp={len(row.get('whatsapp_numbers', []))}")
        else:
            rejected_not_qualified += 1
        if domains_started % 10 == 0:
            print(f"CRAWL_PROGRESS inspected={domains_started} candidates={len(rows)} elapsed_seconds={int(time.monotonic()-started)}")
    write_checkpoint()
    # Successful fetch is not proof of buyer fit: retry unqualified sites after seven days.
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    recent_checked: dict[str, str] = {}
    if CHECKED_DOMAINS_FILE.exists():
        for line in CHECKED_DOMAINS_FILE.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t", 1)
            if len(parts) != 2:
                continue
            domain, checked_at = parts
            try:
                stamp = datetime.fromisoformat(checked_at.replace("Z", "+00:00"))
            except ValueError:
                continue
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if stamp >= cutoff:
                recent_checked[domain.lower().removeprefix("www.")] = checked_at
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    for domain in SUCCESSFULLY_FETCHED_DOMAINS:
        recent_checked[domain.lower().removeprefix("www.")] = checked_at
    CHECKED_DOMAINS_FILE.parent.mkdir(parents=True, exist_ok=True)
    CHECKED_DOMAINS_FILE.write_text(
        "".join(f"{domain}\t{stamp}\n" for domain, stamp in sorted(recent_checked.items())),
        encoding="utf-8",
    )
    print(f"CHECKED_DOMAIN_CACHE_SAVED total_recent_7d={len(recent_checked)} newly_fetched={len(SUCCESSFULLY_FETCHED_DOMAINS)}")
    all_emails = {v for row in rows.values() for v in row.get("commercial_emails", []) if v}
    all_phones = {v for row in rows.values() for v in row.get("business_phones", []) if v}
    all_whatsapp = {v for row in rows.values() for v in row.get("whatsapp_numbers", []) if v}
    print(f"CONTACT_EXTRACTION_SUMMARY candidates={len(rows)} companies_with_email={sum(bool(row.get('commercial_emails')) for row in rows.values())} unique_emails={len(all_emails)} companies_with_phone={sum(bool(row.get('business_phones')) for row in rows.values())} unique_phone_numbers={len(all_phones)} companies_with_whatsapp={sum(bool(row.get('whatsapp_numbers')) for row in rows.values())} unique_whatsapp_numbers={len(all_whatsapp)}")
    print(f"CRAWL_DIAGNOSTICS inspected_domains={domains_started} successful_domains={len(SUCCESSFULLY_FETCHED_DOMAINS)} skipped_existing={skipped_existing} rejected_not_qualified={rejected_not_qualified} elapsed_seconds={int(time.monotonic()-started)}")
    print(f"PARTIAL_RESULTS_CHECKPOINTED path={output_path} candidates={len(rows)}")
    print(f"Collected {len(rows)} unique company record(s): {len(rows)} new candidate(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
