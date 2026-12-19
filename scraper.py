"""
IPO Pulse Pro — Resilient Multi-Source GMP & Subscription Scraper
Tries ipomarket.in first, then falls back to ipoguru.in.
Always updates `last_checked_at` and prints clear diagnostic logs so
you can see right away in GitHub Actions whether live data changed.
"""

from __future__ import annotations

import json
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
        "Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
    "Cache-Control": "no-cache",
}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def parse_number(raw: str | None) -> float | None:
    if not raw:
        return None
    cleaned = (
        raw.replace(",", "")
        .replace("₹", "")
        .replace("Rs.", "")
        .replace("×", "")
        .replace("x", "")
        .replace("%", "")
        .strip()
    )
    match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    return float(match.group(0)) if match else None


def scrape_table_rows(url: str, source_name: str) -> list[dict[str, Any]]:
    """Generic resilient parser for Indian IPO GMP tables."""
    print(f"INFO: Fetching {source_name} ({url})...")
    resp = requests.get(url, headers=HEADERS, timeout=25)
    print(f"INFO: {source_name} HTTP {resp.status_code} ({len(resp.text)} bytes)")
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    results: list[dict[str, Any]] = []
    for table in soup.find_all("table"):
        headers = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
        if not headers:
            continue
        has_name = any(k in " ".join(headers) for k in ("company", "ipo", "name"))
        has_gmp = any("gmp" in h for h in headers)
        if not (has_name and has_gmp):
            continue

        heading = table.find_previous(["h1", "h2", "h3", "h4"])
        heading_text = heading.get_text(" ", strip=True).lower() if heading else ""
        if "recently listed" in heading_text or "closed" in heading_text:
            continue
        ipo_type = "SME" if "sme" in heading_text else "Mainboard"

        for tr in table.find_all("tr")[1:]:
            cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(cols) < 4:
                continue

            name = re.sub(r"\s+", " ", cols[0]).strip()
            name = re.sub(r"\b(SME|Mainboard|OPEN|UPCOMING|CLOSED)\b", "", name, flags=re.I).strip()
            if not name or len(name) < 3:
                continue

            # Map columns dynamically by header keywords when possible
            def col_for(*keywords: str, default_idx: int | None = None) -> str:
                for idx, h in enumerate(headers):
                    if idx < len(cols) and any(k in h for k in keywords):
                        return cols[idx]
                if default_idx is not None and default_idx < len(cols):
                    return cols[default_idx]
                return ""

            price_band = col_for("price", "band", default_idx=2) or "TBA"
            gmp_raw = col_for("gmp", default_idx=3)
            gmp_pct_raw = col_for("gain", "%", "percent", default_idx=4)
            est_raw = col_for("est", "listing", default_idx=5)
            open_label = col_for("open", default_idx=1) or "TBA"
            close_label = col_for("close", default_idx=8) or "TBA"
            status_raw = col_for("status", default_idx=7).upper()

            band_nums = re.findall(r"\d+(?:\.\d+)?", price_band.replace(",", ""))
            upper_price = float(band_nums[-1]) if band_nums else None
            gmp_val = parse_number(gmp_raw)
            gmp_pct = parse_number(gmp_pct_raw)
            if gmp_pct is None and gmp_val is not None and upper_price:
                gmp_pct = round((gmp_val / upper_price) * 100, 2)
            est_listing = parse_number(est_raw)
            if est_listing is None and gmp_val is not None and upper_price:
                est_listing = round(upper_price + gmp_val, 2)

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
                "subNote": f"Synced from {source_name}",
            })

    print(f"INFO: Parsed {len(results)} rows from {source_name}")
    return results


def merge_with_existing(fresh: list[dict[str, Any]], existing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Preserve rich metadata (lot sizes, allotment/listing dates, sub counts) when merging."""
    old_map = {item["id"]: item for item in existing if "id" in item}
    merged: list[dict[str, Any]] = []

    for row in fresh:
        prev = old_map.get(row["id"])
        if prev:
            for key in (
                "openDate", "closeDate", "allotmentDate", "listingDate",
                "lotSize", "minInv", "issueSize", "totalSub", "retailSub",
                "qibSub", "niiSub",
            ):
                if row.get(key) in (None, "TBA", "") and prev.get(key) not in (None, "TBA", ""):
                    row[key] = prev[key]
        merged.append(row)

    # Keep historical CLOSED and LISTED IPO records so tabs never go empty
    fresh_ids = {item["id"] for item in merged if "id" in item}
    for prev in existing:
        if prev.get("status") in ("CLOSED", "LISTED") and prev.get("id") not in fresh_ids:
            merged.append(prev)

    return merged


def load_existing() -> dict[str, Any]:
    if DATA_PATH.exists():
        try:
            return json.loads(DATA_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"updated_at": None, "last_checked_at": None, "source": "seed", "ipos": []}


def main() -> None:
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    current = load_existing()
    now_ist = datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")

    sources = [
        ("ipomarket.in", "https://www.ipomarket.in/gmp"),
        ("ipoguru.in", "https://www.ipoguru.in/live-ipo-gmp"),
    ]

    for source_name, url in sources:
        try:
            fresh = scrape_table_rows(url, source_name)
            if fresh:
                merged = merge_with_existing(fresh, current.get("ipos", []))
                payload = {
                    "updated_at": now_ist,
                    "last_checked_at": now_ist,
                    "source": f"{source_name} (auto-synced)",
                    "count": len(merged),
                    "ipos": merged,
                }
                DATA_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
                print(f"OK: Updated {len(merged)} IPOs from {source_name} at {now_ist}")
                return
            print(f"WARN: {source_name} returned 0 rows, trying next source...")
        except Exception as exc:
            print(f"WARN: {source_name} failed ({type(exc).__name__}: {exc})")

    # Even if external sites blocked GitHub Actions IPs, record last_checked_at cleanly
    current["last_checked_at"] = now_ist
    current["sync_status"] = f"Fallback snapshot kept (last check failed at {now_ist})"
    DATA_PATH.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"WARN: All sources failed at {now_ist}. Preserved {len(current.get('ipos', []))} existing IPOs and updated last_checked_at.")


if __name__ == "__main__":
    main()
