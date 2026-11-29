"""Discover public company websites relevant to buyers of Iranian refinery products.

Uses Bing's public RSS search endpoint (no API key). Iran queries cover the refinery
product portfolio rather than diesel alone. It excludes domains already stored in
Leads and domains successfully fetched by the crawler. No social login, private data,
or outbound messaging is used.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

STATE_FILE = Path(".cache/diesel_checked_domains_v3.tsv")

USER_AGENT = "RozhanDieselBuyerResearch/1.0 (+public B2B company research)"
BLOCKED_HOSTS = {
    "bing.com", "microsoft.com", "linkedin.com", "facebook.com", "instagram.com",
    "x.com", "twitter.com", "youtube.com", "wikipedia.org", "google.com",
    "meinestadt.de", "yelp.com", "yellowpages.com", "tripadvisor.com",
    "amazon.com", "ebay.com", "etsy.com", "museums.com", "museum.com",
    "eventbrite.com", "ticketmaster.com", "booking.com", "trip.com",
    "expedia.com", "airbnb.com", "wnba.com", "nba.com", "nfl.com", "espn.com", "mlb.com", "nhl.com",
    # News, media, reference and general-publication domains seen in discovery.
    "reuters.com", "cnn.com", "aljazeera.com", "iranintl.com", "cbsnews.com",
    "archive.org", "britannica.com", "countryreports.org", "apnews.com",
    "bbc.com", "bbc.co.uk", "theguardian.com", "nytimes.com", "washingtonpost.com",
    "foxnews.com", "nbcnews.com", "abcnews.go.com", "dw.com", "france24.com",
    "voanews.com", "euronews.com", "newsweek.com", "time.com", "usatoday.com",
}

EGYPT_QUERIES = [
    '"Egypt diesel gasoil importer procurement company official website"',
    '"Egypt petroleum products importers diesel suppliers company"',
    '"Egypt oil marketing companies gasoil diesel distribution procurement"',
    '"Egypt licensed fuel importers diesel bulk supply companies"',
    '"Egypt diesel fuel procurement industrial consumers mining cement logistics"',
    '"Egypt gasoil import tenders EN590 procurement EGPC suppliers"',
    '"مصر مستوردين السولار والديزل شركات استيراد وتوزيع الوقود"',
    '"مصر شركات تسويق المنتجات البترولية استيراد السولار"',
    '"مصر مناقصات توريد سولار ديزل شركات بترول"',
    '"مصر موزعي الوقود بالجملة شركات توزيع المنتجات البترولية"',
    '"Egypt fuel storage terminal diesel importer petroleum trading company"',
    '"Egypt commercial fleet diesel procurement transport logistics company"',
    '"Egypt cement mining industrial diesel generator fuel procurement"',
    '"Egypt marine bunker gasoil suppliers port fuel distributors"',
    '"Egypt petroleum products wholesale distributors gasoil company"',
    '"Egypt diesel EN590 importers fuel distributors procurement"',
]

IRAN_QUERIES = [
    '"Iran petroleum refinery products buyers procurement naphtha fuel oil sulfur solvent LPG bitumen"',
    '"Iran petroleum products purchase tender RFQ procurement refinery products"',
    '"Iran naphtha buyer petrochemical feedstock procurement company"',
    '"Iran fuel oil mazut industrial power plant cement buyer procurement"',
    '"Iran LPG propane butane bulk buyer importer distributor procurement"',
    '"Iran sulfur granules sulfuric acid fertilizer manufacturer procurement buyer"',
    '"Iran petroleum solvent 402 406 410 buyer paint resin adhesive manufacturer"',
    '"Iran vacuum bottom vacuum residue bitumen asphalt producer buyer"',
    '"Iran isorecycle isofeed lubcut base oil lubricant manufacturer buyer"',
    '"Iran kerosene jet fuel aviation fuel procurement buyer airport"',
    '"Iran gasoline petrol wholesale distribution fuel company procurement"',
    '"Iran refinery products industrial consumers manufacturers importers distributors"',
    '"خریدار فرآورده های نفتی پالایشگاهی ایران درخواست خرید مناقصه"',
    '"خریدار نفتا سبک سنگین پالایشگاه پتروشیمی خوراک خرید"',
    '"خریدار نفت کوره مازوت نیروگاه کارخانه سیمان صنایع"',
    '"خریدار گاز مایع پروپان بوتان خرید عمده ایران"',
    '"خریدار گوگرد گرانول کارخانه اسید سولفوریک کود شیمیایی"',
    '"خریدار حلال نفتی 402 406 410 تولیدکننده رنگ رزین چسب"',
    '"خریدار وکیوم باتوم وکیوم رزید کارخانه قیر آسفالت"',
    '"خریدار آیزوریسایکل ایزوفید لوبکات برش روغنی تولید روغن پایه"',
    '"خریدار نفت سفید سوخت جت ATK JP4 شرکت سوخت رسانی"',
    '"مناقصه خرید فرآورده های نفتی پالایشگاهی شرکت های صنعتی ایران"',
]
IRAQ_QUERIES = [
    '"Iraq refinery petroleum products buyers naphtha fuel oil LPG gasoline kerosene sulfur solvents bitumen procurement"',
    '"Iraq petroleum products purchase tender RFQ procurement notice industrial buyer company"',
    '"Iraq naphtha petrochemical feedstock buyers manufacturers procurement"',
    '"Iraq fuel oil mazut power plant cement industrial buyers procurement"',
    '"Iraq LPG propane butane bulk importers distributors industrial buyers"',
    '"Iraq sulfur granules sulfuric acid fertilizer manufacturers procurement"',
    '"Iraq petroleum solvents paint resin adhesive manufacturers buyer"',
    '"Iraq vacuum residue vacuum bottoms bitumen asphalt plants buyers"',
    '"Iraq base oil lubcut lubricant manufacturers refinery oil cuts buyers"',
    '"Iraq kerosene jet fuel aviation fuel procurement companies"',
    '"Iraq gasoline petroleum wholesale distribution fuel marketing companies"',
    '"العراق مشتري المنتجات النفطية المشتقات النفطية طلب شراء مناقصة"',
    '"العراق مستوردو وموزعو الغازوال والديزل وزيت الوقود"',
    '"العراق مشتري النفثا والغاز المسال البروبان والبيوتان مصانع بتروكيماويات"',
    '"العراق مشتري الكبريت والمذيبات النفطية ومخلفات التقطير الفراغي"',
    '"العراق مصانع القير والاسفلت وزيوت الاساس ومواد التشحيم شراء"',
    '"العراق مناقصات شراء وقود الطائرات والكيروسين والبنزين والمازوت"',
]
MOROCCO_QUERIES = [
    '"Morocco diesel gasoil importer procurement company official website"',
    '"Morocco petroleum products importers gasoil suppliers company"',
    '"Morocco licensed liquid petroleum product importers diesel"',
    '"Morocco fuel distributors wholesale gasoil diesel companies"',
    '"Morocco oil marketing companies diesel procurement distribution"',
    '"Morocco gasoil import tenders EN590 fuel procurement"',
    '"importateur gasoil Maroc société produits pétroliers"',
    '"importation gasoil Maroc distributeur carburants professionnels"',
    '"société de distribution carburants Maroc gasoil approvisionnement"',
    '"grossiste carburant gasoil Maroc importateur produits pétroliers"',
    '"Maroc autorisation importation produits pétroliers liquides gasoil"',
    '"Maroc terminal stockage carburants importateur gasoil société"',
    '"Maroc transport logistique flotte camions achat gasoil entreprise"',
    '"Maroc cimenterie industrie achat gasoil diesel fournisseur"',
    '"Maroc bunker marine gasoil port fournisseur carburant"',
    '"Morocco EN590 diesel importers fuel distributors procurement"',
]

AFGHANISTAN_QUERIES = [
    '"Afghanistan industrial natural gas LPG CNG LNG diesel fuel consumers companies"',
    '"Afghanistan cement factories fuel gas diesel procurement official website"',
    '"Afghanistan mining companies fuel consumption diesel generators operations"',
    '"Afghanistan manufacturing factories LPG natural gas fuel procurement"',
    '"Afghanistan power plants fuel oil diesel natural gas operators"',
    '"Afghanistan food processing textile factories LPG diesel boilers"',
    '"Afghanistan fuel importers petroleum products LPG diesel gasoline companies"',
    '"Afghanistan petroleum products importers distributors official company"',
    '"Afghanistan industrial fuel procurement natural gas LPG propane butane"',
    '"Afghanistan heavy transport logistics fleet diesel fuel consumers"',
    '"افغانستان شرکت های صنعتی مصرف کننده گاز طبیعی گاز مایع دیزل سوخت"',
    '"افغانستان کارخانه سیمان معدن کارخانه تولیدی مصرف گازوئیل گاز مایع"',
    '"افغانستان واردکنندگان و توزیع کنندگان گاز مایع نفت و مواد نفتی"',
    '"افغانستان شرکت های تولید برق مصرف کننده دیزل نفت کوره گاز"',
    '"افغانستان شرکت های حمل و نقل ماشین آلات سنگین مصرف کننده گازوئیل"',
    '"افغانستان د طبیعي ګازو مایع ګاز ډیزل مصرفوونکي فابریکې شرکتونه"',
    '"افغانستان د تېلو او نفتو محصولاتو واردوونکي او وېشونکي شرکتونه"',
]
AFGHANISTAN_SOURCE_QUERIES = [
    ("industrial_consumers", "Afghanistan cement mining manufacturing food processing industrial energy fuel consumers"),
    ("fuel_importers", "Afghanistan petroleum products LPG diesel gasoline importers distributors official companies"),
    ("gas_consumers", "Afghanistan natural gas LPG CNG LNG industrial consumers companies"),
    ("power_transport", "Afghanistan power generation heavy transport logistics diesel fuel procurement"),
]

SOURCE_QUERIES = {
    "Iran": [
        ("all_refinery_products", "Iran refinery petroleum products naphtha fuel oil LPG gasoline kerosene jet fuel sulfur solvents vacuum bottoms isorecycle lubcut buyers consumers procurement"),
        ("industrial_consumers", "Iran industrial manufacturers power plants cement asphalt paint resin fertilizer lubricant petrochemical companies buying petroleum refinery products"),
        ("purchase_intent", "Iran refinery petroleum products purchase tender RFQ procurement notice buyer request quotation"),
        ("product_specific_buyers", "Iran naphtha sulfur petroleum solvent vacuum bottom isorecycle lubcut LPG propane butane fuel oil buyer importer distributor"),
        ("additional_refinery_products", "Iran bitumen petroleum coke petcoke paraffin wax slack wax benzene toluene xylene BTX base oil refinery gas buyers manufacturers procurement"),
    ],
    "Iraq": [
        ("all_refinery_products", "Iraq refinery petroleum products naphtha fuel oil LPG gasoline kerosene sulfur solvents vacuum residue bitumen lubcut buyers procurement"),
        ("industrial_consumers", "Iraq petrochemical plants cement asphalt paint resin fertilizer lubricant power generation industrial feedstock buyers"),
        ("purchase_intent", "Iraq petroleum products purchase tender RFQ procurement notice buyer request quotation"),
        ("product_specific_buyers", "Iraq naphtha sulfur petroleum solvents vacuum bottoms LPG propane butane fuel oil importers distributors"),
        ("additional_refinery_products", "Iraq bitumen petroleum coke petcoke paraffin wax slack wax benzene toluene xylene BTX base oil refinery gas buyers manufacturers procurement"),
    ],
    "Afghanistan": AFGHANISTAN_SOURCE_QUERIES,
    "Egypt": [
        ("official_petroleum_sector", 'Egypt official petroleum companies fuel distribution diesel importer EGPC supplier'),
        ("official_tender_discovery", 'Egypt diesel gasoil procurement tender EN590 petroleum products import'),
        ("industrial_company_discovery", 'Egypt mining cement logistics industrial diesel fuel procurement company website'),
        ("fuel_distribution_discovery", 'Egypt fuel marketing company petroleum products distribution gasoil official'),
    ],
    "Morocco": [
        ("official_petroleum_sector", 'Morocco Ministry energy approved liquid petroleum product importers diesel gasoil'),
        ("official_tender_discovery", 'Morocco diesel gasoil procurement tender EN590 petroleum products import'),
        ("industrial_company_discovery", 'Morocco logistics cement mining industrial diesel fuel procurement company website'),
        ("fuel_distribution_discovery", 'Morocco fuel marketing company petroleum products distributor gasoil official'),
    ],
}

def domain_key(value: str) -> str:
    parsed = urlparse(value if "://" in value else "//" + value)
    return (parsed.hostname or "").lower().removeprefix("www.")

def _is_excluded_discovery_result(url: str, title: str = "", description: str = "") -> bool:
    """Reject publishers, public-reference sites and non-company destinations before crawling."""
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    if not host:
        return True
    if host in BLOCKED_HOSTS or any(host.endswith("." + blocked) for blocked in BLOCKED_HOSTS):
        return True
    if host.endswith((".gov", ".gov.ir", ".gov.iq", ".edu", ".edu.ir", ".ac.ir", ".news", ".museum")):
        return True
    labels = set(re.split(r"[^a-z0-9]+", host))
    if labels.intersection({"news", "newspaper", "radio", "tv", "media", "magazine", "press", "broadcast", "sports", "sport", "stadium", "arena", "wnba", "nba", "nfl", "mlb", "nhl"}):
        return True
    title_text = re.sub(r"\\s+", " ", title).lower()
    editorial_patterns = (
        "breaking news", "latest news", "news headlines", "live updates",
        "opinion:", "editorial:", "fact check", "world news", "business news",
        "politics news", "daily newspaper", "news and analysis",
        "premium seating", "all-inclusive hospitality", "sports club", "stadium seating",
        "match tickets", "team roster", "basketball", "football club",
    )
    return any(pattern in title_text for pattern in editorial_patterns)


def _should_queue_for_full_site_verification(source_name: str, fuel_signal: bool, buyer_signal: bool,
                                             company_signal: bool = False) -> bool:
    """Queue plausible company sites for full-site verification.

    Search snippets are incomplete: require a refinery-product clue plus either a
    buyer/industrial clue or a recognizable company/industrial clue. The crawler
    remains the strict qualification gate and must confirm product plus buyer sector.
    """
    return bool(fuel_signal and (buyer_signal or company_signal))

def _read_tab(endpoint: str, token: str, tab: str) -> list[dict]:
    payload = json.dumps({"action": "read", "tab": tab, "token": token}).encode()
    request = urllib.request.Request(
        endpoint, data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not isinstance(result, dict) or not result.get("ok") or not isinstance(result.get("rows"), list):
        raise RuntimeError(f"Google Sheets did not return a valid {tab} table; refusing discovery without durable deduplication.")
    return [row for row in result["rows"] if isinstance(row, dict)]

def read_existing_domains() -> set[str]:
    endpoint = os.environ.get("GOOGLE_SHEETS_API_URL", "").strip()
    token = os.environ.get("GOOGLE_SHEETS_API_TOKEN", "").strip()
    if not endpoint or not token:
        raise RuntimeError("Google Sheets bridge secrets are required for deduplication.")
    domains = set()
    # Leads prevents duplicate prospects; only successfully crawled domains are cached.
    # New candidates are not marked checked until the crawler fetches their pages.
    for row in _read_tab(endpoint, token, "Leads"):
        for field in ("website", "discovered_url"):
            domain = domain_key(str(row.get(field) or ""))
            if domain:
                domains.add(domain)
                break
    cached_recent = 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    if STATE_FILE.exists():
        for line in STATE_FILE.read_text(encoding="utf-8").splitlines():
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
            key = domain_key(domain)
            if key and stamp >= cutoff:
                domains.add(key)
                cached_recent += 1
    print(f"DISCOVERY_DEDUPE_LOADED leads_and_recently_checked_7d={len(domains)} recent_cache={cached_recent}")
    return domains

def search_rss(query: str) -> list[dict[str, str]]:
    url = "https://www.bing.com/search?" + urllib.parse.urlencode({
        "q": query, "format": "rss", "count": "30", "setlang": "en-us",
    })
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml",
    })
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = response.read(1_500_000)
    root = ET.fromstring(payload)
    found = []
    for item in root.findall(".//item"):
        link = (item.findtext("link") or "").strip()
        title = re.sub(r"\s+", " ", item.findtext("title") or "").strip().lower()
        description = re.sub(r"\s+", " ", item.findtext("description") or "").strip().lower()
        if link.startswith(("http://", "https://")):
            found.append({"url": link, "title": title, "description": description})
    return found

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--market", choices=("Iran", "Iraq", "Afghanistan", "Egypt", "Morocco"), required=True)
    parser.add_argument("--output", default="discovered_seeds.txt")
    parser.add_argument("--limit", type=int, default=120)
    args = parser.parse_args()

    existing = read_existing_domains()
    base_queries = {"Iran": IRAN_QUERIES, "Iraq": IRAQ_QUERIES, "Afghanistan": AFGHANISTAN_QUERIES, "Egypt": EGYPT_QUERIES, "Morocco": MOROCCO_QUERIES}[args.market]
    source_queries = SOURCE_QUERIES[args.market]
    query_items = [("general_public_web", q) for q in base_queries] + source_queries
    print(f"SOURCE_QUERY_GROUPS market={args.market} general={len(base_queries)} curated={len(source_queries)}")
    fresh: list[str] = []
    seen: set[str] = set()
    failures = 0
    diagnostics = {"results": 0, "noncommercial_or_cultural": 0, "no_relevance_signal": 0, "product_only": 0,
                   "buyer_only": 0, "invalid_url": 0, "blocked_host": 0,
                   "already_known": 0, "duplicate_in_batch": 0, "accepted": 0}
    for index, (source_name, query) in enumerate(query_items, 1):
        try:
            urls = search_rss(query)
            added = 0
            for result in urls:
                diagnostics["results"] += 1
                url = result["url"]
                searchable = result["title"] + " " + result["description"]
                # Reject known publishers/reference sites and public-sector or education
                # domains before any candidate can enter the commercial company crawl queue.
                if _is_excluded_discovery_result(url, result["title"], result["description"]):
                    diagnostics["blocked_host"] += 1
                    continue
                noncommercial_phrases = (
                    "museum", "art gallery", "cultural center", "cultural centre",
                    "tourism board", "tourist attraction", "travel guide",
                    "religious institution", "place of worship", "sports club",
                    "football club", "music festival", "film festival", "wedding venue",
                    "community arts",
                )
                if any(phrase in searchable for phrase in noncommercial_phrases):
                    diagnostics["noncommercial_or_cultural"] += 1
                    continue
                fuel_signal = any(term in searchable for term in ("petroleum", "refinery", "naphtha", "fuel oil", "mazut", "lpg", "propane", "butane", "sulfur", "sulphur", "solvent", "vacuum", "isorecycle", "lubcut", "kerosene", "jet fuel", "gasoline", "diesel", "gasoil", "gas oil", "بنزین", "نفتا", "نفت کوره", "مازوت", "گاز مایع", "پروپان", "بوتان", "گوگرد", "حلال", "وکیوم", "آیزوریسایکل", "لوبکات", "نفت سفید", "سوخت جت", "گازوئیل", "فرآورده نفتی", "مشتقات نفتی", "النفطية", "المشتقات", "الغازوال", "النفثا", "المازوت", "الكبريت", "الأسفلت", "المذيبات", "البروبان", "البيوتان", "الكيروسين", "وقود الطائرات", "bitumen", "asphalt bitumen", "petroleum coke", "petcoke", "paraffin wax", "petroleum wax", "slack wax", "benzene", "toluene", "xylene", "btx", "aromatic hydrocarbons", "base oil", "group i base oil", "group ii base oil", "refinery gas", "refinery off-gas", "قیر", "کک نفتی", "پارافین", "بنزن", "تولوئن", "زایلین", "روغن پایه", "گاز پالایشگاهی", "البيتومين", "فحم الكوك البترولي", "العطريات"))
                # Do not treat the generic word "company" as buyer relevance. Require
                # an industrial, manufacturing, importing, distribution, or purchasing signal.
                buyer_signal = any(term in searchable for term in ("importer", "importers", "import", "distribut", "procurement", "purchase", "buyer", "industrial", "manufacturer", "manufacturing", "factory", "factories", "plant", "terminal", "tender", "rfq", "consumer", "مستورد", "واردکننده", "تولیدکننده", "کارخانه", "مصرف کننده", "خریدار", "خرید", "مصنع", "شركة صناعية", "مناقصة", "مشتري", "مستهلك", "موزع", "توريد", "شراء"))
                # A curated query is a search hint, not permission to crawl every result.
                # Require a product, buyer/sector, or recognisable company/industrial clue.
                company_signal = any(term in searchable for term in (
                    " ltd", " limited", " llc", " inc", " corporation", " group",
                    "industries", "industrial", "trading", "petrochemical", "refinery",
                    "oil company", "energy company", "fuel company", "terminal",
                    "manufacturer", "importer", "distributor", "plant", "factory",
                    "شرکت", "صنایع", "پالایشگاه", "پتروشیمی", "کارخانه",
                ))
                curated_query = source_name != "general_public_web"
                if not _should_queue_for_full_site_verification(source_name, fuel_signal, buyer_signal, company_signal):
                    if fuel_signal and not buyer_signal:
                        diagnostics["product_only"] += 1
                    else:
                        diagnostics["no_relevance_signal"] += 1
                    continue
                if buyer_signal and not fuel_signal:
                    diagnostics["buyer_only"] += 1
                elif not fuel_signal and not buyer_signal and curated_query:
                    diagnostics["curated_query_candidate"] = diagnostics.get("curated_query_candidate", 0) + 1
                parsed = urlparse(url)
                host = (parsed.hostname or "").lower()
                domain = domain_key(url)
                if parsed.scheme not in {"http", "https"} or not domain:
                    diagnostics["invalid_url"] += 1
                    continue
                # Defence in depth: the shared pre-crawl classifier should have rejected these.
                if _is_excluded_discovery_result(url, result["title"], result["description"]):
                    diagnostics["blocked_host"] += 1
                    continue
                if domain in existing:
                    diagnostics["already_known"] += 1
                    continue
                if domain in seen:
                    diagnostics["duplicate_in_batch"] += 1
                    continue
                # Strip tracking fragments; retain the result path for relevant contact pages.
                clean = parsed._replace(fragment="").geturl()
                seen.add(domain)
                fresh.append(clean)
                diagnostics["accepted"] += 1
                added += 1
                if len(fresh) >= max(1, args.limit):
                    break
            print(f"SEARCH_QUERY market={args.market} source={source_name} index={index}/{len(query_items)} results={len(urls)} fresh_domains={added}")
        except (urllib.error.URLError, TimeoutError, ET.ParseError, ValueError) as exc:
            failures += 1
            print(f"SEARCH_QUERY_FAILED market={args.market} source={source_name} index={index} error={type(exc).__name__}")
        if len(fresh) >= max(1, args.limit):
            break
        time.sleep(0.6)

    if failures == len(query_items):
        raise RuntimeError("All public search queries failed; refusing to report a successful empty discovery run.")
    Path(args.output).write_text("\n".join(fresh) + ("\n" if fresh else ""), encoding="utf-8")
    print("DISCOVERY_DIAGNOSTICS " + " ".join(f"{key}={value}" for key, value in diagnostics.items()))
    print(f"DISCOVERY_COMPLETE market={args.market} queries={len(query_items)} failed_queries={failures} fresh_domains={len(fresh)} output={args.output}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
