"""
IPO Pulse Pro — Free Automated GMP & Subscription Scraper
Fetches unofficial GMP tables from public IPO trackers and writes data/ipo_data.json.
Preserves the previous snapshot if scraping fails or returns empty data.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

IST = timezone(timedelta(hours=5, minutes=30))
DATA_PATH = Path(__file__).parent / "data" / "ipo_data.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-IN,en;q=0.9",
}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def parse_number(raw: str | None) -> float | None:
    if not raw:
        return None
    cleaned = raw.replace(",", "").replace("₹", "").replace("Rs.", "").replace("×", "").replace("x", "").replace("%", "").strip()
    match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    return float(match.group(0)) if match else None


def scrape_ipomarket() -> list[dict[str, Any]]:
    """Best-effort parser for ipomarket.in/gmp."""
    url = "https://www.ipomarket.in/gmp"
    resp = requests.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    results: list[dict[str, Any]] = []
    for table in soup.find_all("table"):
        headers = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
        if not any("company" in h for h in headers) or not any("gmp" in h for h in headers):
            continue

        # Infer Mainboard vs SME from closest preceding heading
        heading = table.find_previous(["h1", "h2", "h3", "h4"])
        heading_text = heading.get_text(" ", strip=True).lower() if heading else ""
        if "recently listed" in heading_text:
            continue
        ipo_type = "SME" if "sme" in heading_text else "Mainboard"

        for tr in table.find_all("tr")[1:]:
            cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(cols) < 5:
                continue

            name = re.sub(r"\s+", " ", cols[0]).strip()
            if not name:
                continue

            open_label = cols[1] if len(cols) > 1 else "TBA"
            price_band = cols[2] if len(cols) > 2 else "TBA"
            gmp_raw = cols[3] if len(cols) > 3 else ""
            gmp_pct_raw = cols[4] if len(cols) > 4 else ""
            est_raw = cols[5] if len(cols) > 5 else ""
            status_raw = cols[7].upper() if len(cols) > 7 else "OPEN"
            close_label = cols[8] if len(cols) > 8 else "TBA"

            band_nums = re.findall(r"\d+(?:\.\d+)?", price_band.replace(",", ""))
            upper_price = float(band_nums[-1]) if band_nums else None
            gmp_val = parse_number(gmp_raw)
            gmp_pct = parse_number(gmp_pct_raw)
            est_listing = parse_number(est_raw)

            status = "UPCOMING" if "UPCOMING" in status_raw else "OPEN"

            results.append({
                "id": slugify(name),
                "name": name,
                "type": ipo_type,
                "status": status,
                "openDate": None,
                "closeDate": None,
                "openLabel": open_label,
                "closeLabel": close_label,
                "allotmentDate": "TBA",
                "listingDate": "TBA",
                "priceBand": price_band,
                "upperPrice": upper_price,
                "lotSize": None,
                "minInv": "TBA",
                "issueSize": "TBA",
                "gmp": gmp_val,
                "gmpRange": f"₹{gmp_val:g}" if gmp_val is not None else "—",
                "gmpPct": gmp_pct,
                "estListing": est_listing,
                "totalSub": None,
                "retailSub": None,
                "qibSub": None,
                "niiSub": None,
                "subNote": f"Synced from ipomarket.in",
            })

    return results


def merge_with_existing(fresh: list[dict[str, Any]], existing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep rich metadata (lot sizes, allotment/listing dates, sub counts) when merging."""
    old_map = {item["id"]: item for item in existing if "id" in item}
    merged: list[dict[str, Any]] = []

    for row in fresh:
        prev = old_map.get(row["id"])
        if prev:
            for key in ("openDate", "closeDate", "allotmentDate", "listingDate", "lotSize", "minInv", "issueSize", "totalSub", "retailSub", "qibSub", "niiSub"):
                if row.get(key) in (None, "TBA", "") and prev.get(key) not in (None, "TBA", ""):
                    row[key] = prev[key]
        merged.append(row)

    return merged


def load_existing() -> dict[str, Any]:
    if DATA_PATH.exists():
        try:
            return json.loads(DATA_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"updated_at": None, "source": "seed", "ipos": []}


def main() -> None:
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    current = load_existing()
    now_ist = datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")

    try:
        fresh = scrape_ipomarket()
        if not fresh:
            raise RuntimeError("No IPO rows found — site markup may have changed.")
        merged = merge_with_existing(fresh, current.get("ipos", []))
        payload = {
            "updated_at": now_ist,
            "source": "ipomarket.in (auto-synced)",
            "count": len(merged),
            "ipos": merged,
        }
        DATA_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"OK: Updated {len(merged)} IPOs at {now_ist}")
    except Exception as exc:
        print(f"WARN: Scrape failed ({exc}). Keeping existing snapshot.")
        if not DATA_PATH.exists():
            DATA_PATH.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
