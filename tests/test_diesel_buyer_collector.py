from diesel_leads.collector import (
    _contact_data,
    _is_qualified_buyer,
    _is_noncommercial_or_cultural_site,
    _normalise_phone,
)



def test_discovery_curated_queries_are_not_a_filter_bypass():
    from scripts.discover_diesel_buyer_sites import _should_queue_for_full_site_verification

    # Snippets may be incomplete: a product clue plus buyer OR company evidence
    # is enough to send the site to the strict full-site qualification stage.
    assert _should_queue_for_full_site_verification("purchase_intent", True, True, True)
    assert _should_queue_for_full_site_verification("industrial_consumers", True, True)
    assert _should_queue_for_full_site_verification("general_public_web", True, False, True)
    # Buyer-only, product-only without a company clue, and company-only are rejected.
    assert not _should_queue_for_full_site_verification("purchase_intent", False, False, True)
    assert not _should_queue_for_full_site_verification("purchase_intent", False, True, True)
    assert not _should_queue_for_full_site_verification("industrial_consumers", True, False)
    assert not _should_queue_for_full_site_verification("general_public_web", False, True)
    assert not _should_queue_for_full_site_verification("general_public_web", False, False, True)


def test_discovery_excludes_publishers_reference_and_public_sector_domains():
    from scripts.discover_diesel_buyer_sites import _is_excluded_discovery_result

    for url in (
        "https://www.reuters.com/world/",
        "https://www.cnn.com/business/",
        "https://www.aljazeera.com/news/",
        "https://www.iranintl.com/",
        "https://www.cbsnews.com/",
        "https://archive.org/",
        "https://www.britannica.com/",
        "https://www.state.gov/",
        "https://countryreports.org/",
        "https://sky.wnba.com/premium-seating-all-inclusive-hospitality-sections",
        "https://news.example.com/",
        "https://procurement.example.gov/",
    ):
        assert _is_excluded_discovery_result(url)
    assert not _is_excluded_discovery_result(
        "https://www.example-energy.com/",
        "Industrial Fuel Procurement",
        "Official petroleum products importer and distributor",
    )

def test_phone_normalisation_rejects_long_ids_and_dates():
    assert _normalise_phone("+27 82 123 4567") == "+27821234567"
    assert _normalise_phone("20261106") == ""
    assert _normalise_phone("12345678901234567890") == ""
    assert _normalise_phone("1111111111") == ""


def test_qualification_requires_diesel_and_specific_buyer_sector():
    assert _is_qualified_buyer(["diesel"], {"mining": ["mine operator"]})
    assert not _is_qualified_buyer([], {"mining": ["mine operator"]})
    assert not _is_qualified_buyer(["diesel"], {"agriculture": ["agriculture"]})
    assert not _is_qualified_buyer(["diesel"], {})


def test_only_explicit_whatsapp_links_are_classified_as_whatsapp():
    emails, phones, whatsapp, status, evidence = _contact_data(
        "Call +27 82 123 4567 or email buyer@example.com",
        ["https://wa.me/27821234567"],
    )
    assert "+27821234567" in whatsapp
    assert status == "explicit_link"
    assert evidence == ["https://wa.me/27821234567"]
    assert "buyer@example.com" in emails



def test_sender_never_treats_legacy_phone_field_as_whatsapp():
    from scripts.send_diesel_outreach import _verified_whatsapp_numbers

    assert _verified_whatsapp_numbers({
        "whatsapp": "+27821234567",
        "whatsapp_numbers": "[]",
        "whatsapp_status": "not_verified",
    }) == []
    assert _verified_whatsapp_numbers({
        "whatsapp": "+27821234567",
        "whatsapp_numbers": '["+27821234567"]',
        "whatsapp_status": "explicit_link",
    }) == ["+27821234567"]
    assert _verified_whatsapp_numbers({
        "whatsapp_numbers": '["+123456789012345678"]',
        "whatsapp_status": "explicit_link",
    }) == []



def test_outreach_rejects_old_sector_only_and_non_buyer_rows():
    from scripts.send_diesel_outreach import _qualified_buyer_row

    good = {
        "buyer_type": "direct_diesel_evidence",
        "diesel_evidence_terms": '["diesel"]',
        "sector_evidence": '{"mining":["mine operator"]}',
    }
    assert _qualified_buyer_row(good)
    assert not _qualified_buyer_row({
        "buyer_type": "sector_candidate_needs_confirmation",
        "diesel_evidence_terms": "[]",
        "sector_evidence": '{"mining":["mining"]}',
    })
    assert not _qualified_buyer_row({
        "buyer_type": "direct_diesel_evidence",
        "diesel_evidence_terms": '["diesel"]',
        "sector_evidence": '{"agriculture":["agriculture"]}',
    })


def test_discovery_includes_afghanistan_multi_fuel_market():
    from scripts import discover_diesel_buyer_sites as discovery

    assert set(discovery.SOURCE_QUERIES) == {"Iran", "Iraq", "Afghanistan", "Egypt", "Morocco"}
    assert len(discovery.AFGHANISTAN_QUERIES) >= 12
    assert any("افغانستان" in query for query in discovery.AFGHANISTAN_QUERIES)
    assert any("natural gas" in query.lower() and "lpg" in query.lower() for query in discovery.AFGHANISTAN_QUERIES)
    assert len(discovery.EGYPT_QUERIES) >= 10
    assert len(discovery.MOROCCO_QUERIES) >= 10
    assert any("مصر" in query for query in discovery.EGYPT_QUERIES)
    assert any("Maroc" in query for query in discovery.MOROCCO_QUERIES)


def test_fuel_importers_and_distributors_are_qualified_diesel_buyers():
    assert _is_qualified_buyer(
        ["diesel"],
        {"fuel_importer_distributor": ["diesel importer", "fuel distributor"]},
    )


def test_osm_discovery_includes_afghanistan_region():
    from scripts import discover_osm_industrial_sites as osm_discovery

    assert osm_discovery.REGIONS == {
        "Iran": ["iran"],
        "Iraq": ["iraq"],
        "Afghanistan": ["afghanistan"],
        "Egypt": ["egypt"],
        "Morocco": ["morocco"],
    }


def test_unavailable_wuapi_account_does_not_raise_and_can_leave_email_channel_available(monkeypatch, capsys):
    from scripts import send_diesel_outreach as outreach

    def unavailable(_api_key):
        raise RuntimeError("Expected exactly one ready Wuapi account; found 0.")

    monkeypatch.setattr(outreach, "_wuapi_account_id", unavailable)
    assert outreach._resolve_whatsapp_account("test-key") == ""
    output = capsys.readouterr().out
    assert "WHATSAPP_CHANNEL_UNAVAILABLE" in output
    assert "email_channel_will_continue" in output


def test_missing_wuapi_key_does_not_abort_outreach(monkeypatch, capsys):
    from scripts import send_diesel_outreach as outreach

    assert outreach._resolve_whatsapp_account("") == ""
    output = capsys.readouterr().out
    assert "missing_api_key" in output
    assert "email_channel_will_continue" in output


def test_multi_fuel_qualification_requires_product_and_specific_sector():
    assert _is_qualified_buyer(["lpg"], {"cement_manufacturing": ["cement plant"]})
    assert _is_qualified_buyer(["natural gas"], {"mining": ["mine operator"]})
    assert not _is_qualified_buyer([], {"mining": ["mine operator"]})
    assert not _is_qualified_buyer(["lpg"], {})

 
def test_sender_allows_only_diesel_category_from_multi_fuel_consumer_rows():
    from scripts.send_diesel_outreach import _qualified_buyer_row

    base = {
        "buyer_type": "direct_fuel_consumer_evidence",
        "sector_evidence": '{"mining":["mine operator"]}',
    }
    assert _qualified_buyer_row({**base, "diesel_evidence_terms": '["diesel"]'})
    assert not _qualified_buyer_row({**base, "diesel_evidence_terms": "[]", "fuel_product_categories": '["lpg"]'})



def test_noncommercial_and_cultural_sites_are_excluded():
    assert _is_noncommercial_or_cultural_site("citymuseum.example")
    assert _is_noncommercial_or_cultural_site("business.example", "Official Cultural Center")
    assert _is_noncommercial_or_cultural_site("college.example.edu")
    assert not _is_noncommercial_or_cultural_site("industrial-fuels.example", "Industrial Fuel Procurement")


def test_refinery_product_buyers_include_real_industrial_consumers():
    assert _is_qualified_buyer(["fuel oil"], {"power_generation_energy": ["thermal power station"]})
    assert _is_qualified_buyer(["naphtha"], {"chemical_processing": ["chemical processing plant"]})
    assert _is_qualified_buyer(["diesel"], {"commercial_transport_fleets": ["commercial truck fleet fuel"]})
    assert not _is_qualified_buyer(["diesel"], {})


def test_telegram_report_deduplicates_records_and_persists_sent_state(tmp_path, monkeypatch):
    import json
    from scripts import notify_buyer_leads_telegram as notifier

    leads_file = tmp_path / "leads.jsonl"
    row = {"lead_key": "stable-domain-key", "website": "https://buyer.example"}
    leads_file.write_text(
        json.dumps(row) + "\n" + json.dumps(row) + "\n",
        encoding="utf-8",
    )
    state_file = tmp_path / "telegram_sent.txt"
    monkeypatch.setattr(notifier, "FILE", leads_file)
    monkeypatch.setattr(notifier, "SENT_STATE", state_file)

    records = notifier.read_records()
    assert len(records) == 1
    key = notifier._record_key(records[0])
    notifier._save_sent({key})
    assert notifier._load_sent() == {key}



def test_osm_seed_merge_keeps_market_caches_separate_and_deduplicates(tmp_path, monkeypatch):
    import csv
    from scripts import merge_osm_company_seeds as merger

    monkeypatch.chdir(tmp_path)
    (tmp_path / "osm_iran_seeds.txt").write_text(
        "# OSM attribution\nhttps://iran-industrial.example\nhttps://www.iran-industrial.example\n",
        encoding="utf-8",
    )
    (tmp_path / "osm_iraq_seeds.txt").write_text(
        "# OSM attribution\nhttps://iraq-industrial.example\n",
        encoding="utf-8",
    )
    (tmp_path / "iran_seeds.txt").write_text("https://existing-iran.example\n", encoding="utf-8")
    (tmp_path / "iraq_seeds.txt").write_text("", encoding="utf-8")

    assert merger.main() == 0

    iran_cache = (tmp_path / ".cache/osm_iran_domains.txt").read_text(encoding="utf-8").splitlines()
    iraq_cache = (tmp_path / ".cache/osm_iraq_domains.txt").read_text(encoding="utf-8").splitlines()
    assert iran_cache == ["iran-industrial.example"]
    assert iraq_cache == ["iraq-industrial.example"]
    assert (tmp_path / "iran_seeds.txt").read_text(encoding="utf-8").splitlines() == [
        "https://existing-iran.example",
        "https://iran-industrial.example",
    ]
    with (tmp_path / "osm_buyer_evidence.csv").open(encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    assert {(row["domain"], row["source"]) for row in rows} == {
        ("iran-industrial.example", "OpenStreetMap/Geofabrik ODbL (Iran)"),
        ("iraq-industrial.example", "OpenStreetMap/Geofabrik ODbL (Iraq)"),
    }
