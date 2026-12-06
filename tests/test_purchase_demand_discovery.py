from __future__ import annotations

import csv
import json

from scripts import discover_purchase_demands as demand


def test_explicit_purchase_request_is_separated_from_industrial_candidate():
    row = demand.classify_page(
        "Official chemical plant RFQ: Request for Quotation for 500 tons of sulfur. "
        "Closing date 2026-12-20. Contact procurement department."
    )
    assert row is not None
    assert row["demand_status"] == "explicit_purchase_request"
    assert row["explicit_demand_language_found"] is True
    assert "sulfur" in row["products"]
    assert row["deadline_status"] == "open_or_deadline_signal_check_date"


def test_factory_and_knowledge_based_company_are_potential_buyers_not_confirmed_orders():
    row = demand.classify_page(
        "A knowledge-based industrial manufacturer operating a polymer factory "
        "uses naphtha and petroleum solvents in its production process."
    )
    assert row is not None
    assert row["demand_status"] == "potential_industrial_buyer"
    assert row["explicit_demand_language_found"] is False
    assert "naphtha" in row["products"]


def test_supplier_search_signal_is_distinct_from_rfq():
    row = demand.classify_page(
        "We are looking for suppliers of LPG for our cement plant in Iraq."
    )
    assert row is not None
    assert row["demand_status"] == "supplier_search_signal"
    assert row["explicit_demand_language_found"] is True


def test_supplier_registration_alone_never_counts_as_active_purchase_request():
    row = demand.classify_page(
        "Supplier registration portal for diesel vendors serving our cement factory."
    )
    assert row is not None
    assert row["demand_status"] == "potential_industrial_buyer"
    assert row["explicit_demand_language_found"] is False


def test_irrelevant_page_without_refinery_product_is_rejected():
    assert demand.classify_page("A manufacturing company looking for new office furniture.") is None


def test_canonical_url_removes_tracking_fragment_and_www():
    assert demand.canonical_url(
        "https://www.example.com/purchase/?utm_source=bing#section"
    ) == "https://example.com/purchase"


def test_output_files_are_written_without_losing_evidence(tmp_path):
    row = {
        "company_name": "Example Factory",
        "market": "Iraq",
        "demand_status": "explicit_purchase_request",
        "demand_type": "purchase_request_or_tender",
        "products": ["diesel_gasoil"],
        "industry_evidence": ["cement plant"],
        "demand_evidence_terms": ["RFQ"],
        "deadline_status": "not_stated",
        "email": ["buyer@example.com"],
        "phone": [],
        "source_url": "https://example.com/rfq",
        "source_title": "Diesel RFQ",
        "checked_at_utc": "2026-12-02T00:00:00+00:00",
    }
    jsonl = tmp_path / "demands.jsonl"
    csv_path = tmp_path / "demands.csv"
    demand._write_outputs([row], jsonl, csv_path)
    loaded = json.loads(jsonl.read_text(encoding="utf-8").strip())
    assert loaded["demand_evidence_terms"] == ["RFQ"]
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        exported = next(csv.DictReader(handle))
    assert exported["source_url"] == "https://example.com/rfq"
    assert "diesel_gasoil" in exported["products"]


def test_direct_script_invocation_resolves_sibling_imports():
    import subprocess
    import sys
    from pathlib import Path

    script_path = Path(__file__).resolve().parents[1] / "scripts" / "discover_purchase_demands.py"
    result = subprocess.run(
        [sys.executable, str(script_path), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "--max-pages" in result.stdout
