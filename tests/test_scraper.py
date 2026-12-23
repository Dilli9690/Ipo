from datetime import date

import scraper

TODAY = date(2026, 12, 19)


def row(name, open_label="17 Dec", close_label="21 Dec 2026", **extra):
    base = {
        "id": scraper.slugify(name), "name": name, "type": "Mainboard", "status": "OPEN",
        "openDate": None, "closeDate": None, "openLabel": open_label, "closeLabel": close_label,
        "allotmentDate": "TBA", "listingDate": "TBA", "lotSize": None, "minInv": "TBA",
        "issueSize": "TBA", "gmp": 90.0, "totalSub": None, "subNote": "Synced",
    }
    base.update(extra)
    return base


def test_renamed_ipo_keeps_id_and_metadata():
    prev = {"id": "carlsberg-india", "name": "Carlsberg India", "status": "OPEN",
            "openDate": "2026-12-17", "closeDate": "2026-12-21", "lotSize": 35,
            "allotmentDate": "22 Dec 2026", "totalSub": 2.32, "subNote": "Day 2 · 18 Dec"}
    [out] = scraper.merge_with_existing([row("Carlsberg India Limited")], [prev], TODAY)
    assert out["id"] == "carlsberg-india"
    assert out["name"] == "Carlsberg India"
    assert out["lotSize"] == 35 and out["totalSub"] == 2.32
    assert out["subNote"] == "Day 2 · 18 Dec"
    assert out["gmp"] == 90.0  # fresh value wins


def test_abbreviated_tokens_match():
    assert scraper.names_match(scraper.name_tokens("Transline Technologies"), scraper.name_tokens("transline-tech"))
    assert scraper.names_match(scraper.name_tokens("NDR InvIT Trust"), scraper.name_tokens("ndr-invit"))
    assert scraper.names_match(scraper.name_tokens("Ecofuel Systems India"), scraper.name_tokens("Eco Fuel Systems (India) Limited"))
    assert scraper.names_match(scraper.name_tokens("Oravel Stays (OYO)"), scraper.name_tokens("OYO"))
    assert not scraper.names_match(scraper.name_tokens("Krishna Buildspace"), scraper.name_tokens("krishna-defence"))


def test_new_rows_get_iso_dates_and_status():
    [up] = scraper.merge_with_existing([row("Brand New Co", "22 Dec", "24 Dec 2026")], [], TODAY)
    assert up["openDate"] == "2026-12-22" and up["closeDate"] == "2026-12-24"
    assert up["status"] == "UPCOMING"
    assert up["openLabel"] == "22 Dec 2026"


def test_year_rollover():
    assert scraper.parse_date_label("2 Jan", date(2026, 12, 30)) == date(2027, 1, 2)
    assert scraper.parse_date_label("30 Dec", date(2027, 1, 2)) == date(2026, 12, 30)
    assert scraper.parse_date_label("Closed", TODAY) is None


def test_missing_ipos_are_kept_and_advance_status():
    upcoming = {"id": "transline-tech", "name": "Transline Technologies", "status": "UPCOMING",
                "openDate": "2026-12-28", "closeDate": "2026-12-30"}
    ended = {"id": "old-open", "name": "Old Open", "status": "OPEN",
             "openDate": "2026-12-10", "closeDate": "2026-12-12"}
    stale = {"id": "stale", "name": "Stale", "status": "CLOSED",
             "openDate": "2026-10-01", "closeDate": "2026-10-03"}
    listed = {"id": "listed", "name": "Listed Co", "status": "LISTED", "openDate": None, "closeDate": None}
    out = {i["id"]: i for i in scraper.merge_with_existing([], [upcoming, ended, stale, listed], TODAY)}
    assert out["transline-tech"]["status"] == "UPCOMING"
    assert out["old-open"]["status"] == "CLOSED"
    assert "stale" not in out
    assert out["listed"]["status"] == "LISTED"


def test_merge_subscriptions_updates_values_and_keeps_missing():
    items = [
        {"id": "appl-containers", "name": "APPL Containers", "status": "OPEN", "totalSub": 3.26, "retailSub": None, "qibSub": None, "niiSub": None, "subNote": "Day 2"},
        {"id": "harit-industries", "name": "Harit Industries", "status": "OPEN", "totalSub": 1.32, "retailSub": None, "qibSub": None, "niiSub": None, "subNote": "Day 2"},
    ]
    subs = [
        {"id": "appl-containers", "name": "APPL Containers", "totalSub": 3.73, "qibSub": 10.71, "niiSub": 0.71, "retailSub": 1.03},
        {"id": "harit-industries", "name": "Harit Industries", "totalSub": None, "qibSub": None, "niiSub": None, "retailSub": None},
    ]
    updated = scraper.merge_subscriptions(items, subs, "ipoguru.in · 20 Dec")
    assert updated == 1
    assert items[0]["retailSub"] == 1.03 and items[0]["totalSub"] == 3.73 and items[0]["subNote"] == "ipoguru.in · 20 Dec"
    assert items[1]["totalSub"] == 1.32 and items[1]["subNote"] == "Day 2"


def test_scrape_subscription_rows_parses_bhni_shni_and_nii(monkeypatch):
    html = """
    <table>
      <tr><th>IPO Name</th><th>Total</th><th>QIB</th><th>BHNI</th><th>SHNI</th><th>Retail</th><th>Closes On</th></tr>
      <tr><td>Anjali Labtech GMP: 49.35%</td><td>2.91x</td><td>0.01x</td><td>5.14x</td><td>9.79x</td><td>2.95x</td><td>22 Dec, 2026</td></tr>
      <tr><td>Harit Industries GMP: 0.83%</td><td>-</td><td>-</td><td>-</td><td>-</td><td>-</td><td>21 Dec, 2026</td></tr>
    </table>
    <table>
      <tr><th>IPO Name</th><th>Total</th><th>QIB</th><th>NII</th><th>Retail</th></tr>
      <tr><td>Apar Advertisers GMP: 1.33%</td><td>1.68x</td><td>1.68x</td><td>1.67x</td><td>1.69x</td></tr>
    </table>
    """
    class DummyResp:
        status_code = 200
        text = html
        def raise_for_status(self): pass

    monkeypatch.setattr(scraper.requests, "get", lambda *a, **kw: DummyResp())
    rows = scraper.scrape_subscription_rows("https://example.com", "test")
    assert len(rows) == 3
    assert rows[0]["name"] == "Anjali Labtech"
    assert rows[0]["niiSub"] == 6.69 and rows[0]["retailSub"] == 2.95 and rows[0]["gmpPct"] == 49.35
    assert rows[1]["name"] == "Harit Industries" and rows[1]["totalSub"] is None and rows[1]["gmpPct"] == 0.83
    assert rows[2]["name"] == "Apar Advertisers"
    assert rows[2]["niiSub"] == 1.67 and rows[2]["retailSub"] == 1.69 and rows[2]["gmpPct"] == 1.33


def test_scrape_home_table_strips_logo_dedupes_and_parses_gmp_pct(monkeypatch):
    html = """
    <h2>Mainboard IPOs</h2>
    <table>
      <tr><th>Company</th><th>Status</th><th>Open</th><th>Close</th><th>Price Band</th><th>Lot Size</th><th>Min. Investment</th><th>GMP</th><th>Action</th></tr>
      <tr>
        <td><a href="/ipo/krishna"><div aria-label="Krishna Buildspace logo">KB</div>Krishna Buildspace</a></td>
        <td>OPEN</td><td>22 Dec 2026</td><td>24 Dec 2026 ⏱</td><td>₹129 – ₹136</td><td>110</td><td>₹14,960</td><td>GMP ₹10 ( +7.35% )</td><td>Apply</td>
      </tr>
    </table>
    <h2>Mainboard IPOs</h2>
    <table>
      <tr><th>Company</th><th>Status</th><th>Open</th><th>Close</th><th>Price Band</th><th>Lot Size</th><th>Min. Investment</th><th>GMP</th><th>Action</th></tr>
      <tr>
        <td><a href="/ipo/krishna"><div aria-label="Krishna Buildspace logo">KB</div>Krishna Buildspace</a></td>
        <td>OPEN</td><td>22 Dec 2026</td><td>24 Dec 2026 ⏱</td><td>₹129 – ₹136</td><td>110</td><td>₹14,960</td><td>GMP ₹10 ( +7.35% )</td><td>Apply</td>
      </tr>
    </table>
    """
    class DummyResp:
        status_code = 200
        text = html
        def raise_for_status(self): pass

    monkeypatch.setattr(scraper.requests, "get", lambda *a, **kw: DummyResp())
    rows = scraper.scrape_table_rows("https://example.com", "home")
    assert len(rows) == 1
    assert rows[0]["name"] == "Krishna Buildspace"
    assert rows[0]["gmp"] == 10.0 and rows[0]["gmpPct"] == 7.35
    assert rows[0]["lotSize"] == 110 and rows[0]["minInv"] == "₹14,960"
    assert rows[0]["closeLabel"] == "24 Dec 2026"


def test_fetch_table_rows_with_retry_recovers_from_empty_first_response(monkeypatch):
    calls = []
    def fake_scrape(url, source_name):
        calls.append(url)
        return ([], []) if len(calls) == 1 else ([{"id": "a", "name": "Alpha"}], [])

    monkeypatch.setattr(scraper, "scrape_page_rows", fake_scrape)
    monkeypatch.setattr(scraper.time, "sleep", lambda *_: None)
    rows = scraper.fetch_table_rows_with_retry("https://www.ipomarket.in/gmp", "ipomarket.in", attempts=3, delay=0)
    assert len(rows) == 1 and len(calls) == 2 and "_=" in calls[1]


def test_scrape_theipolist_th_row_headers_and_negative_gmp(monkeypatch):
    html = """
    <h2>Mainboard IPO GMP today</h2>
    <table>
      <thead><tr><th>IPO</th><th>Status</th><th>Price band</th><th>GMP</th><th>Implied listing</th><th>Subscribed</th></tr></thead>
      <tbody>
        <tr>
          <th scope="row"><a href="/ipo-details/supreet/gmp">Supreet Chemicals</a></th>
          <td>Open · Closes 24 Dec</td><td>₹134–142</td><td>+ ₹ 7 4.93 % of price</td><td>₹149</td><td>0.76×</td>
        </tr>
        <tr>
          <th scope="row"><a href="/ipo-details/discount/gmp">Discount Co</a></th>
          <td>Upcoming · Opens 28 Dec</td><td>₹95–100</td><td>- ₹ 5 -5.00 % of price</td><td>₹95</td><td>–</td>
        </tr>
      </tbody>
    </table>
    """
    class DummyResp:
        status_code = 200
        text = html
        def raise_for_status(self): pass

    monkeypatch.setattr(scraper.requests, "get", lambda *a, **kw: DummyResp())
    rows = scraper.scrape_table_rows("https://theipolist.in/ipo-gmp", "theipolist.in")
    assert len(rows) == 2
    assert rows[0]["name"] == "Supreet Chemicals" and rows[0]["gmp"] == 7.0 and rows[0]["gmpPct"] == 4.93
    assert rows[0]["closeLabel"] == "24 Dec" and rows[0]["totalSub"] == 0.76
    assert rows[1]["name"] == "Discount Co" and rows[1]["status"] == "UPCOMING"
    assert rows[1]["gmp"] == -5.0 and rows[1]["gmpPct"] == -5.0 and rows[1]["openLabel"] == "28 Dec"


def test_scrape_alphave_bidding_dates_min_inv_and_sme_chip(monkeypatch):
    html = """
    <h2>Current IPOs — live GMP today and subscription status</h2>
    <table>
      <tr><th>Company</th><th>Bidding dates</th><th>Price band</th><th>Min invest</th><th>Issue size</th><th>GMP ⓘ</th><th>Subscription</th></tr>
      <tr>
        <td><a href="/ipo/eco-fuel">Eco Fuel Systems (India) Limited</a> <span>SME</span></td>
        <td>21 Dec – 23 Dec Closing today Lists 29 Dec</td><td>₹102–108</td><td>₹2,59,200 2400 sh · 2 lots</td><td>₹64.83 Cr</td><td>₹17 + 15.7 %</td><td>0.97 ×</td>
      </tr>
    </table>
    """
    class DummyResp:
        status_code = 200
        text = html
        def raise_for_status(self): pass

    monkeypatch.setattr(scraper.requests, "get", lambda *a, **kw: DummyResp())
    rows = scraper.scrape_table_rows("https://alphave.in/ipo", "alphave.in")
    assert len(rows) == 1
    assert rows[0]["name"] == "Eco Fuel Systems (India) Limited" and rows[0]["type"] == "SME"
    assert rows[0]["openLabel"] == "21 Dec" and rows[0]["closeLabel"] == "23 Dec"
    assert rows[0]["lotSize"] == 2400 and rows[0]["minInv"] == "₹2,59,200" and rows[0]["issueSize"] == "₹64.83 Cr"
    assert rows[0]["gmp"] == 17.0 and rows[0]["gmpPct"] == 15.7 and rows[0]["totalSub"] == 0.97


def test_scrape_investorgain_backend_and_enrich(monkeypatch):
    import json
    inner = json.dumps({
        "reportTableData": [{
            "~orderby1": 8240,
            "~ipo_status1": "O",
            "~ipo_category1": "IPO",
            "~ipo_name": "Supreet Chemicals",
            "Price (₹)": "142",
            "Lot": "105",
            "IPO Size": "&#8377;400.00 Cr",
            "Sub": "0.76x",
            "~Srt_Open": "2026-12-22",
            "~Srt_Close": "2026-12-24",
            "~Srt_BoA_Dt": "2026-12-28",
            "~Str_Listing": "2026-12-30",
            "~gmp_percent_calc": "8.45",
        }]
    })
    outer = '<script>self.__next_f.push([1,' + json.dumps("1a:" + inner) + '])</script>'

    class DummyResp:
        status_code = 200
        text = outer
        def raise_for_status(self): pass

    monkeypatch.setattr(scraper.requests, "get", lambda *a, **kw: DummyResp())
    ig = scraper.scrape_investorgain_backend()
    assert len(ig) == 1
    assert ig[0]["name"] == "Supreet Chemicals" and ig[0]["gmp"] == 12.0 and ig[0]["gmpPct"] == 8.45
    assert ig[0]["allotmentDate"] == "28 Dec 2026" and ig[0]["listingDate"] == "30 Dec 2026"
    assert ig[0]["lotSize"] == 105 and ig[0]["minInv"] == "₹14,910" and ig[0]["issueSize"] == "₹400.00 Cr"

    target = [{"id": "supreet-chemicals", "name": "Supreet Chemicals", "allotmentDate": "TBA", "listingDate": "TBA", "lotSize": None, "minInv": "TBA", "issueSize": "TBA"}]
    assert scraper.enrich_from_backend(target, ig) == 1
    assert target[0]["allotmentDate"] == "28 Dec 2026" and target[0]["lotSize"] == 105


def test_parse_listed_table_and_merge_listed_gains(monkeypatch):
    html = """
    <h2>Recently Listed — Final GMP vs Actual Listing</h2>
    <table>
      <tr><th>Company</th><th>Listed</th><th>Issue Price</th><th>Final GMP %</th><th>Listing Price</th><th>Actual Gain</th></tr>
      <tr><td>Sillverton Industries</td><td>23 Dec 2026</td><td>₹72</td><td>+2.78%</td><td>₹71</td><td>-1.39%</td></tr>
      <tr><td>Meta Tech Ventures</td><td>22 Dec 2026</td><td>₹77</td><td>+5.19%</td><td>₹61.6</td><td>−20%</td></tr>
    </table>
    """
    class DummyResp:
        status_code = 200
        text = html
        def raise_for_status(self): pass

    monkeypatch.setattr(scraper.requests, "get", lambda *a, **kw: DummyResp())
    active, listed = scraper.scrape_page_rows("https://example.com", "test")
    assert active == [] and len(listed) == 2
    assert listed[0]["actualGain"] == -1.39 and listed[0]["listingPrice"] == 71.0
    assert listed[1]["actualGain"] == -20.0

    items = [{"id": "sillverton-industries", "name": "Sillverton Industries", "status": "CLOSED", "listingDate": "TBA", "actualGain": None, "gmpPct": 2.78}]
    assert scraper.merge_listed_gains(items, listed) == 2
    assert items[0]["status"] == "LISTED" and items[0]["actualGain"] == -1.39 and items[0]["listingDate"] == "23 Dec 2026"


def test_merge_gmp_consensus_and_history():
    items = [{"id": "supreet-chemicals", "name": "Supreet Chemicals", "status": "OPEN", "gmp": 15.0, "gmpPct": 10.56, "gmpRange": "₹15"}]
    batches = [
        ("ipomarket.in", [{"id": "supreet-chemicals", "name": "Supreet Chemicals", "status": "OPEN", "gmp": 15.0}]),
        ("theipolist.in", [{"id": "supreet-chemicals", "name": "Supreet Chemicals", "status": "OPEN", "gmp": 7.0},
                           {"id": "extra-co", "name": "Extra Co", "status": "UPCOMING", "gmp": 10.0, "openLabel": "28 Dec", "closeLabel": "30 Dec"}]),
        ("investorgain.com", [{"id": "supreet-chemicals", "name": "Supreet Chemicals", "status": "OPEN", "gmp": 12.0}]),
    ]
    assert scraper.merge_gmp_consensus(items, batches, TODAY) == 1
    assert items[0]["gmpRange"] == "₹7–₹15"
    assert items[0]["gmpSources"] == {"ipomarket.in": 15.0, "theipolist.in": 7.0, "investorgain.com": 12.0}
    assert any(x["id"] == "extra-co" for x in items)

    scraper.record_gmp_history(items, date(2026, 12, 22))
    scraper.record_gmp_history(items, date(2026, 12, 22))  # same day overwrites
    items[0]["gmp"] = 18.0
    scraper.record_gmp_history(items, date(2026, 12, 23))
    assert items[0]["gmpHistory"] == [
        {"d": "2026-12-22", "gmp": 15.0, "pct": 10.56},
        {"d": "2026-12-23", "gmp": 18.0, "pct": 10.56},
    ]




