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
