"""
IPO Pulse Pro — Resilient Multi-Source GMP & Subscription Scraper
Tries ipomarket.in first, then falls back to ipoguru.in.
Always updates `last_checked_at` and prints clear diagnostic logs so
you can see right away in GitHub Actions whether live data changed.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone, timedelta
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


# Words that sources add or drop inconsistently ("Carlsberg India Limited" vs "Carlsberg India").
NAME_STOPWORDS = {"limited", "ltd", "pvt", "private", "the", "ipo", "sme", "co", "company", "india", "trust", "inc"}
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
EMPTY = (None, "TBA", "", "—")
# How long a CLOSED (not yet LISTED) IPO stays in the feed after its close date.
CLOSED_RETENTION_DAYS = 21


def name_tokens(text: str) -> list[str]:
    return [t for t in slugify(text).split("-") if t and t not in NAME_STOPWORDS]


def names_match(a: list[str], b: list[str]) -> bool:
    """True when the shorter token list is a prefix of the longer one.
    Tokens match when one starts with the other ("tech" ~ "technologies")."""
    if not a or not b:
        return False
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) == 1 and len(short[0]) < 4:
        return False  # too ambiguous to match on a single short token
    return all(x.startswith(y) or y.startswith(x) for x, y in zip(short, long_))


def find_previous(row: dict[str, Any], existing: list[dict[str, Any]], used: set[str]) -> dict[str, Any] | None:
    by_id = {p["id"]: p for p in existing if p.get("id") and p["id"] not in used}
    if row["id"] in by_id:
        return by_id[row["id"]]
    tokens = name_tokens(row["name"])
    for prev in by_id.values():
        if names_match(tokens, name_tokens(prev.get("name", ""))) or names_match(tokens, name_tokens(prev["id"])):
            return prev
    return None


def parse_date_label(label: str | None, today: date) -> date | None:
    """Parse '17 Dec', '21 Dec 2026', '17-Dec-26' or 'Dec 17'. A missing year is
    taken as the one that puts the date closest to today (handles Dec/Jan rollover)."""
    if not label:
        return None
    text = label.lower()
    month = next((MONTHS[m] for m in MONTHS if re.search(rf"\b{m}[a-z]*", text)), None)
    if month is None:
        return None
    nums = [int(n) for n in re.findall(r"\d+", text)]
    day_nums = [n for n in nums if 1 <= n <= 31]
    if not day_nums:
        return None
    day = day_nums[0]
    years = [n for n in nums if n >= 1000] or [2000 + n for n in nums[1:] if 20 <= n <= 99]
    candidates = [years[0]] if years else [today.year - 1, today.year, today.year + 1]
    parsed = []
    for y in candidates:
        try:
            parsed.append(date(y, month, day))
        except ValueError:
            pass
    return min(parsed, key=lambda d: abs((d - today).days)) if parsed else None


def status_from_dates(item: dict[str, Any], today: date) -> str:
    current = item.get("status") or "UPCOMING"
    if current == "LISTED":
        return current
    try:
        open_d = date.fromisoformat(item["openDate"]) if item.get("openDate") else None
        close_d = date.fromisoformat(item["closeDate"]) if item.get("closeDate") else None
    except ValueError:
        return current
    if close_d and today > close_d:
        return "CLOSED"
    if open_d and today < open_d:
        return "UPCOMING"
    if open_d and (close_d is None or today <= close_d):
        return "OPEN"
    return current


def fill_dates(row: dict[str, Any], today: date) -> None:
    for iso_key, label_key in (("openDate", "openLabel"), ("closeDate", "closeLabel")):
        if row.get(iso_key):
            continue
        parsed = parse_date_label(row.get(label_key), today)
        if parsed:
            row[iso_key] = parsed.isoformat()
            row[label_key] = parsed.strftime("%d %b %Y")


def merge_with_existing(
    fresh: list[dict[str, Any]], existing: list[dict[str, Any]], today: date | None = None
) -> list[dict[str, Any]]:
    """Merge scraped rows into the existing snapshot.

    - Matches renamed rows ("Carlsberg India Limited") to existing ids so watchlists survive.
    - Keeps rich metadata (lot size, allotment/listing dates, subscription) the source lacks.
    - Keeps IPOs the source stopped listing, and derives every status from its dates.
    """
    today = today or datetime.now(IST).date()
    merged: list[dict[str, Any]] = []
    used: set[str] = set()

    for row in fresh:
        prev = find_previous(row, existing, used)
        if prev:
            used.add(prev["id"])
            row["id"], row["name"] = prev["id"], prev.get("name", row["name"])
            for key in (
                "openDate", "closeDate", "allotmentDate", "listingDate",
                "lotSize", "minInv", "issueSize", "totalSub", "retailSub",
                "qibSub", "niiSub", "actualGain",
            ):
                if row.get(key) in EMPTY and prev.get(key) not in EMPTY:
                    row[key] = prev[key]
                    if key == "totalSub" and prev.get("subNote"):
                        row["subNote"] = prev["subNote"]
            for label_key in ("openLabel", "closeLabel"):
                if prev.get(label_key) not in EMPTY and row.get(label_key) in EMPTY:
                    row[label_key] = prev[label_key]
        fill_dates(row, today)
        merged.append(row)

    # Keep every IPO the source no longer lists: upcoming ones may simply be missing
    # from today's page, and closed/listed ones feed the history and accuracy tabs.
    for prev in existing:
        if prev.get("id") and prev["id"] not in used:
            merged.append(dict(prev))

    return finalize(merged, today)


def finalize(items: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Recompute statuses from dates and drop CLOSED IPOs past the retention window."""
    out = []
    for item in items:
        item["status"] = status_from_dates(item, today)
        if item["status"] == "CLOSED" and item.get("closeDate"):
            if (today - date.fromisoformat(item["closeDate"])).days > CLOSED_RETENTION_DAYS:
                continue
        out.append(item)
    return out


def scrape_subscription_rows(url: str, source_name: str) -> list[dict[str, Any]]:
    """Parse live QIB / NII (or bNII+sNII) / Retail / Total subscription tables."""
    print(f"INFO: Fetching {source_name} subscriptions ({url})...")
    resp = requests.get(url, headers=HEADERS, timeout=25)
    print(f"INFO: {source_name} subscriptions HTTP {resp.status_code} ({len(resp.text)} bytes)")
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    results: list[dict[str, Any]] = []
    for table in soup.find_all("table"):
        headers = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
        if not headers or not any("retail" in h for h in headers) or not any("total" in h for h in headers):
            continue

        def col_idx(*exact_or_sub: str) -> int | None:
            for key in exact_or_sub:
                for idx, h in enumerate(headers):
                    if h == key or key in h:
                        return idx
            return None

        i_name = col_idx("ipo name", "company", "ipo", "name")
        i_total = col_idx("total")
        i_qib = col_idx("qib")
        i_nii = col_idx("nii")
        i_bhni = col_idx("bhni", "bnii")
        i_shni = col_idx("shni", "snii")
        i_retail = col_idx("retail")
        if i_name is None:
            continue

        for tr in table.find_all("tr")[1:]:
            cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(cols) <= max(i_name, i_total or 0, i_retail or 0):
                continue
            raw_name = re.sub(r"\s*GMP\s*:.*$", "", cols[i_name], flags=re.I)
            name = re.sub(r"\s+", " ", raw_name).strip()
            if not name or len(name) < 3:
                continue

            val = lambda idx: parse_number(cols[idx]) if idx is not None and idx < len(cols) else None
            total_sub = val(i_total)
            qib_sub = val(i_qib)
            retail_sub = val(i_retail)
            nii_sub = val(i_nii) if i_nii is not None and i_nii not in (i_bhni, i_shni) else None
            if nii_sub is None:
                bhni, shni = val(i_bhni), val(i_shni)
                if bhni is not None and shni is not None:
                    # SEBI NII quota split: 2/3 bNII (>₹10L) and 1/3 sNII (₹2L–₹10L).
                    nii_sub = round((2 * bhni + shni) / 3, 2)

            if all(v is None for v in (total_sub, qib_sub, nii_sub, retail_sub)):
                continue

            results.append({
                "id": slugify(name),
                "name": name,
                "totalSub": total_sub,
                "qibSub": qib_sub,
                "niiSub": nii_sub,
                "retailSub": retail_sub,
                "subSource": source_name,
            })

    print(f"INFO: Parsed {len(results)} subscription rows from {source_name}")
    return results


def merge_subscriptions(
    items: list[dict[str, Any]], subs: list[dict[str, Any]], note: str
) -> int:
    """Attach scraped subscription figures onto matching IPO rows; returns updated count."""
    updated = 0
    used: set[str] = set()
    for sub in subs:
        target = find_previous(sub, items, used)
        if not target:
            continue
        used.add(target["id"])
        changed = False
        for key in ("totalSub", "qibSub", "niiSub", "retailSub"):
            if sub.get(key) is not None:
                target[key] = sub[key]
                changed = True
        if changed:
            target["subNote"] = note
            updated += 1
    return updated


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

    sub_sources = [
        ("ipoguru.in", "https://www.ipoguru.in/live-ipo-subscription"),
    ]
    subs: list[dict[str, Any]] = []
    sub_note = f"Synced {now_ist}"
    for sub_name, sub_url in sub_sources:
        try:
            subs = scrape_subscription_rows(sub_url, sub_name)
            if subs:
                sub_note = f"{sub_name} · {datetime.now(IST).strftime('%d %b, %I:%M %p')}"
                break
        except Exception as exc:
            print(f"WARN: {sub_name} subscriptions failed ({type(exc).__name__}: {exc})")

    for source_name, url in sources:
        try:
            fresh = scrape_table_rows(url, source_name)
            if fresh:
                merged = merge_with_existing(fresh, current.get("ipos", []))
                sub_updated = merge_subscriptions(merged, subs, sub_note) if subs else 0
                payload = {
                    "updated_at": now_ist,
                    "last_checked_at": now_ist,
                    "source": f"{source_name} (auto-synced)",
                    "count": len(merged),
                    "ipos": merged,
                }
                DATA_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
                print(f"OK: Updated {len(merged)} IPOs from {source_name} ({sub_updated} subscriptions) at {now_ist}")
                return
            print(f"WARN: {source_name} returned 0 rows, trying next source...")
        except Exception as exc:
            print(f"WARN: {source_name} failed ({type(exc).__name__}: {exc})")

    # Even if external sites blocked GitHub Actions IPs, record last_checked_at cleanly
    # Statuses still roll forward with the calendar (UPCOMING -> OPEN -> CLOSED).
    current["ipos"] = finalize(current.get("ipos", []), datetime.now(IST).date())
    current["count"] = len(current["ipos"])
    current["last_checked_at"] = now_ist
    current["sync_status"] = f"Fallback snapshot kept (last check failed at {now_ist})"
    DATA_PATH.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"WARN: All sources failed at {now_ist}. Preserved {len(current.get('ipos', []))} existing IPOs and updated last_checked_at.")


if __name__ == "__main__":
    main()
