""""Merge free OpenStreetMap/Geofabrik company website seeds into market seed files."""
from __future__ import annotations

import csv
from pathlib import Path
from urllib.parse import urlparse


def read_urls(path: str) -> list[str]:
    source = Path(path)
    if not source.exists():
        return []
    urls: list[str] = []
    seen: set[str] = set()
    for raw in source.read_text(encoding="utf-8").splitlines():
        url = raw.strip()
        if not url.startswith(("http://", "https://")):
            continue
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if host and host not in seen:
            seen.add(host)
            urls.append(url)
    return urls


def main() -> int:
    Path(".cache").mkdir(parents=True, exist_ok=True)
    markets = {
        "Iran": ("osm_iran_seeds.txt", "iran_seeds.txt"),
        "Iraq": ("osm_iraq_seeds.txt", "iraq_seeds.txt"),
    }
    evidence: list[tuple[str, str]] = []
    market_counts: dict[str, int] = {}
    for market, (osm_file, seed_file) in markets.items():
        urls = read_urls(osm_file)
        market_domains: set[str] = set()
        seed_path = Path(seed_file)
        existing = seed_path.read_text(encoding="utf-8").splitlines() if seed_path.exists() else []
        existing_hosts = {
            (urlparse(line.strip()).hostname or "").lower().removeprefix("www.")
            for line in existing
            if line.strip().startswith(("http://", "https://"))
        }
        with seed_path.open("a", encoding="utf-8") as output:
            for url in urls:
                host = (urlparse(url).hostname or "").lower().removeprefix("www.")
                if host:
                    market_domains.add(host)
                if host and host not in existing_hosts:
                    output.write(url + "\\n")
                    existing_hosts.add(host)
        evidence.extend(
            (host, f"OpenStreetMap/Geofabrik ODbL ({market})")
            for host in sorted(market_domains)
        )
        market_counts[market] = len(market_domains)
        Path(f".cache/osm_{market.lower()}_domains.txt").write_text(
            "\\n".join(sorted(market_domains)) + ("\\n" if market_domains else ""),
            encoding="utf-8",
        )

    with Path("osm_buyer_evidence.csv").open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(["domain", "source"])
        writer.writerows(evidence)
    print(f"OSM_SEEDS_MERGED iran={market_counts['Iran']} iraq={market_counts['Iraq']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
