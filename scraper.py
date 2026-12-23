"""
IPO Pulse Pro — Resilient Multi-Source GMP & Subscription Scraper
Tries ipomarket.in first, then falls back to ipoguru.in.
Always updates `last_checked_at` and prints clear diagnostic logs so
you can see right away in GitHub Actions whether live data changed.
"""

from __future__ import annotations

import html as html_lib
import json
import re
import time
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
    cleaned = re.sub(r"([+-])\s+(?=\d)", r"\1", cleaned)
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
    seen_ids: set[str] = set()
    for table in soup.find_all("table"):
        header_tr = table.find("tr")
        headers = [th.get_text(" ", strip=True).lower() for th in header_tr.find_all("th")] if header_tr else []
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
            cells = tr.find_all(["th", "td"])
            if len(cells) < 4:
                continue
            cell0_text = cells[0].get_text(" ", strip=True)
            row_type = "SME" if re.search(r"\bSME\b", cell0_text, re.I) else ipo_type
            logo = cells[0].find("div", attrs={"aria-label": re.compile(r"logo$", re.I)})
            if logo:
                logo.decompose()
            name_link = cells[0].find("a")
            raw_name = name_link.get_text(" ", strip=True) if name_link else cells[0].get_text(" ", strip=True)
            cols = [c.get_text(" ", strip=True) for c in cells]

            name = re.sub(r"\s+", " ", raw_name).strip()
            name = re.sub(r"\b(SME|Mainboard|OPEN|UPCOMING|CLOSED)\b", "", name, flags=re.I).strip()
            if not name or len(name) < 3:
                continue
            row_id = slugify(name)
            if not row_id or row_id in seen_ids:
                continue

            # Map columns dynamically by header keywords (never guess a column when absent).
            def col_for(*keywords: str, exclude: tuple[str, ...] = ()) -> str:
                for idx, h in enumerate(headers):
                    if idx < len(cols) and any(k in h for k in keywords) and not any(x in h for x in exclude):
                        return cols[idx]
                return ""

            price_band = col_for("price", "band") or "TBA"
            gmp_raw = col_for("gmp", exclude=("%", "percent", "gain"))
            gmp_pct_raw = col_for("gmp %", "gain", "%", "percent")
            est_raw = col_for("est", "listing", "implied")
            open_label = col_for("open")
            close_label = col_for("close").replace("⏱", "").strip()
            bidding_raw = col_for("bidding", "issue dates")
            status_raw = col_for("status").upper()
            lot_raw = col_for("lot")
            min_inv_raw = col_for("min", "invest")
            issue_size_raw = col_for("issue size")
            sub_raw = col_for("subscri")

            if bidding_raw and not (open_label and close_label):
                m_range = re.search(r"(\d{1,2}\s+[A-Za-z]{3}(?:\s+\d{4})?)\s*[–-]\s*(\d{1,2}\s+[A-Za-z]{3}(?:\s+\d{4})?)", bidding_raw)
                if m_range:
                    open_label = open_label or m_range.group(1)
                    close_label = close_label or m_range.group(2)

            if not open_label and status_raw:
                m_open = re.search(r"OPENS?\s+(\d{1,2}\s+[A-Z]{3}(?:\s+\d{4})?)", status_raw)
                if m_open:
                    open_label = m_open.group(1).title()
            if not close_label and status_raw:
                m_close = re.search(r"CLOSES?\s+(\d{1,2}\s+[A-Z]{3}(?:\s+\d{4})?)", status_raw)
                if m_close:
                    close_label = m_close.group(1).title()
            open_label = open_label or "TBA"
            close_label = close_label or "TBA"

            band_nums = re.findall(r"\d+(?:\.\d+)?", price_band.replace(",", ""))
            upper_price = float(band_nums[-1]) if band_nums else None
            gmp_val = parse_number(gmp_raw)
            gmp_pct = parse_number(gmp_pct_raw)
            if gmp_pct is None and gmp_raw:
                pct_m = re.search(r"([+-]?\d+(?:\.\d+)?)\s*%", gmp_raw)
                if pct_m:
                    gmp_pct = float(pct_m.group(1))
            if gmp_pct is None and gmp_val is not None and upper_price:
                gmp_pct = round((gmp_val / upper_price) * 100, 2)
            est_listing = parse_number(est_raw)
            if est_listing is None and gmp_val is not None and upper_price:
                est_listing = round(upper_price + gmp_val, 2)
            lot_num = parse_number(lot_raw)
            if lot_num is None and min_inv_raw:
                m_sh = re.search(r"(\d[\d,]*)\s*sh", min_inv_raw, re.I)
                if m_sh:
                    lot_num = parse_number(m_sh.group(1))
            lot_size = int(lot_num) if lot_num and lot_num > 0 else None
            if min_inv_raw:
                m_inv = re.search(r"₹\s*[\d,]+", min_inv_raw)
                min_inv = m_inv.group(0).replace(" ", "") if m_inv else min_inv_raw
            else:
                min_inv = "TBA"
            total_sub = parse_number(sub_raw)

            status = "UPCOMING" if "UPCOMING" in status_raw else "OPEN"
            seen_ids.add(row_id)

            results.append({
                "id": row_id,
                "name": name,
                "type": row_type,
                "status": status,
                "openDate": None,
                "closeDate": None,
                "openLabel": open_label,
                "closeLabel": close_label,
                "allotmentDate": "TBA",
                "listingDate": "TBA",
                "priceBand": price_band,
                "upperPrice": upper_price,
                "lotSize": lot_size,
                "minInv": min_inv,
                "issueSize": issue_size_raw or "TBA",
                "gmp": gmp_val,
                "gmpRange": f"₹{gmp_val:g}" if gmp_val is not None else "—",
                "gmpPct": gmp_pct,
                "estListing": est_listing,
                "totalSub": total_sub,
                "retailSub": None,
                "qibSub": None,
                "niiSub": None,
                "subNote": f"Synced from {source_name}",
            })

    print(f"INFO: Parsed {len(results)} rows from {source_name}")
    return results


def fetch_table_rows_with_retry(
    url: str, source_name: str, attempts: int = 3, delay: float = 2.0
) -> list[dict[str, Any]]:
    """Retry transient 0-row SSR shells or network glitches before falling back."""
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        fetch_url = url if attempt == 1 else f"{url}{'&' if '?' in url else '?'}_={int(time.time())}"
        try:
            rows = scrape_table_rows(fetch_url, source_name)
            if rows:
                return rows
            last_exc = None
        except Exception as exc:
            last_exc = exc
            print(f"WARN: {source_name} attempt {attempt}/{attempts} failed ({type(exc).__name__}: {exc})")
        if attempt < attempts:
            time.sleep(delay)
    if last_exc is not None:
        raise last_exc
    return []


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

            gmp_pct_m = re.search(r"GMP\s*:\s*([+-]?\d+(?:\.\d+)?)\s*%", cols[i_name], re.I)
            gmp_pct = float(gmp_pct_m.group(1)) if gmp_pct_m else None

            if all(v is None for v in (total_sub, qib_sub, nii_sub, retail_sub)) and gmp_pct is None:
                continue

            results.append({
                "id": slugify(name),
                "name": name,
                "totalSub": total_sub,
                "qibSub": qib_sub,
                "niiSub": nii_sub,
                "retailSub": retail_sub,
                "gmpPct": gmp_pct,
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


def apply_gmp_pct_fallback(items: list[dict[str, Any]], subs: list[dict[str, Any]]) -> int:
    """Update gmpPct / gmp / estListing from subscription rows when primary GMP pages fail."""
    updated = 0
    used: set[str] = set()
    for sub in subs:
        if sub.get("gmpPct") is None:
            continue
        target = find_previous(sub, items, used)
        if not target:
            continue
        used.add(target["id"])
        pct = sub["gmpPct"]
        target["gmpPct"] = pct
        upper = target.get("upperPrice")
        if upper:
            gmp_val = round(upper * pct / 100, 1)
            target["gmp"] = gmp_val
            target["gmpRange"] = f"₹{gmp_val:g}"
            target["estListing"] = round(upper + gmp_val, 2)
        updated += 1
    return updated


def _fmt_iso_label(iso_str: str | None) -> str | None:
    if not iso_str:
        return None
    try:
        return date.fromisoformat(iso_str[:10]).strftime("%d %b %Y")
    except ValueError:
        return None


def scrape_investorgain_backend(
    url: str = "https://www.investorgain.com/report/live-ipo-gmp/331/",
) -> list[dict[str, Any]]:
    """Extract structured backend reportTableData JSON directly from InvestorGain (ignores UI columns)."""
    print(f"INFO: Fetching investorgain.com backend JSON ({url})...")
    resp = requests.get(url, headers=HEADERS, timeout=25)
    print(f"INFO: investorgain.com HTTP {resp.status_code} ({len(resp.text)} bytes)")
    resp.raise_for_status()
    text = resp.text

    m_escaped = re.search(r'\\"reportTableData\\"\s*:\s*\[', text)
    if m_escaped:
        push_prefix = 'self.__next_f.push([1,'
        q_start = text.rfind(push_prefix, 0, m_escaped.start())
        if q_start == -1:
            return []
        outer_str, _ = json.JSONDecoder().raw_decode(text, q_start + len(push_prefix))
        m_inner = re.search(r'"reportTableData"\s*:\s*\[', outer_str)
        if not m_inner:
            return []
        arr, _ = json.JSONDecoder().raw_decode(outer_str, m_inner.end() - 1)
    else:
        m_plain = re.search(r'"reportTableData"\s*:\s*\[', text)
        if not m_plain:
            print("WARN: investorgain.com reportTableData JSON not found")
            return []
        arr, _ = json.JSONDecoder().raw_decode(text, m_plain.end() - 1)

    status_map = {"U": "UPCOMING", "O": "OPEN", "CT": "OPEN", "C": "CLOSED", "L": "LISTED"}
    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in arr:
        name = html_lib.unescape(str(item.get("~ipo_name") or "")).strip()
        if not name or len(name) < 3:
            continue
        row_id = slugify(name)
        if not row_id or row_id in seen_ids:
            continue
        seen_ids.add(row_id)

        ipo_type = "SME" if str(item.get("~ipo_category1") or item.get("~IPO_Category") or "").upper() == "SME" else "Mainboard"
        status = status_map.get(str(item.get("~ipo_status1") or "").upper(), "OPEN")
        upper_price = parse_number(str(item.get("Price (₹)") or ""))
        lot_num = parse_number(str(item.get("Lot") or ""))
        lot_size = int(lot_num) if lot_num and lot_num > 0 else None
        issue_size = html_lib.unescape(str(item.get("IPO Size") or "")).strip() or "TBA"
        open_iso = (item.get("~Srt_Open") or "")[:10] or None
        close_iso = (item.get("~Srt_Close") or "")[:10] or None
        allotment_label = _fmt_iso_label(item.get("~Srt_BoA_Dt")) or (str(item.get("BoA Dt") or "").strip() or "TBA")
        listing_label = _fmt_iso_label(item.get("~Str_Listing")) or (str(item.get("Listing") or "").strip() or "TBA")

        gmp_pct = parse_number(str(item.get("~gmp_percent_calc") or ""))
        gmp_val: float | None = None
        if gmp_pct is not None and upper_price:
            gmp_val = round(upper_price * gmp_pct / 100, 1)
        est_listing = round(upper_price + gmp_val, 2) if (upper_price is not None and gmp_val is not None) else None
        min_inv = f"₹{int(round(upper_price * lot_size)):,}" if (upper_price and lot_size) else "TBA"
        total_sub = parse_number(str(item.get("Sub") or ""))

        results.append({
            "id": row_id,
            "name": name,
            "type": ipo_type,
            "status": status,
            "openDate": open_iso,
            "closeDate": close_iso,
            "openLabel": _fmt_iso_label(open_iso) or (str(item.get("Open") or "").strip() or "TBA"),
            "closeLabel": _fmt_iso_label(close_iso) or (str(item.get("Close") or "").strip() or "TBA"),
            "allotmentDate": allotment_label,
            "listingDate": listing_label,
            "priceBand": f"₹{upper_price:g}" if upper_price is not None else "TBA",
            "upperPrice": upper_price,
            "lotSize": lot_size,
            "minInv": min_inv,
            "issueSize": issue_size,
            "gmp": gmp_val,
            "gmpRange": f"₹{gmp_val:g}" if gmp_val is not None else "—",
            "gmpPct": gmp_pct,
            "estListing": est_listing,
            "totalSub": total_sub,
            "retailSub": None,
            "qibSub": None,
            "niiSub": None,
            "subNote": "Synced from investorgain.com backend",
        })

    print(f"INFO: Parsed {len(results)} backend rows from investorgain.com")
    return results


def enrich_from_backend(items: list[dict[str, Any]], backend_rows: list[dict[str, Any]]) -> int:
    """Fill missing lotSize, issueSize, minInv, and allotment/listing/open/close dates from backend JSON."""
    updated = 0
    used: set[str] = set()
    for b in backend_rows:
        target = find_previous(b, items, used)
        if not target:
            continue
        used.add(target["id"])
        changed = False
        for key in ("openDate", "closeDate", "openLabel", "closeLabel", "allotmentDate", "listingDate", "lotSize", "minInv", "issueSize"):
            if target.get(key) in EMPTY and b.get(key) not in EMPTY:
                target[key] = b[key]
                changed = True
        if changed:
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
        ("ipomarket.in (home)", "https://www.ipomarket.in/"),
        ("alphave.in", "https://alphave.in/ipo"),
        ("theipolist.in", "https://theipolist.in/ipo-gmp"),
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

    ig_rows: list[dict[str, Any]] = []
    try:
        ig_rows = scrape_investorgain_backend()
    except Exception as exc:
        print(f"WARN: investorgain.com backend failed ({type(exc).__name__}: {exc})")

    for source_name, url in sources:
        try:
            fresh = fetch_table_rows_with_retry(url, source_name)
            if fresh:
                merged = merge_with_existing(fresh, current.get("ipos", []))
                sub_updated = merge_subscriptions(merged, subs, sub_note) if subs else 0
                meta_updated = enrich_from_backend(merged, ig_rows) if ig_rows else 0
                payload = {
                    "updated_at": now_ist,
                    "last_checked_at": now_ist,
                    "source": f"{source_name} (auto-synced)",
                    "count": len(merged),
                    "ipos": merged,
                }
                DATA_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
                print(f"OK: Updated {len(merged)} IPOs from {source_name} ({sub_updated} subs, {meta_updated} enriched) at {now_ist}")
                return
            print(f"WARN: {source_name} returned 0 rows, trying next source...")
        except Exception as exc:
            print(f"WARN: {source_name} failed ({type(exc).__name__}: {exc})")

    # Backend JSON fallback when visible GMP tables are unavailable.
    if ig_rows:
        merged = merge_with_existing(ig_rows, current.get("ipos", []))
        sub_updated = merge_subscriptions(merged, subs, sub_note) if subs else 0
        payload = {
            "updated_at": now_ist,
            "last_checked_at": now_ist,
            "source": "investorgain.com backend (fallback)",
            "count": len(merged),
            "ipos": merged,
        }
        DATA_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"OK: Updated {len(merged)} IPOs from investorgain.com backend ({sub_updated} subs) at {now_ist}")
        return

    # Even if primary GMP pages returned 0 rows, keep statuses fresh and apply subscription/GMP% fallback if available.
    items = finalize(current.get("ipos", []), datetime.now(IST).date())
    sub_updated = merge_subscriptions(items, subs, sub_note) if subs else 0
    gmp_updated = apply_gmp_pct_fallback(items, subs) if subs else 0
    if gmp_updated:
        payload = {
            "updated_at": now_ist,
            "last_checked_at": now_ist,
            "source": "ipoguru.in (fallback)",
            "count": len(items),
            "ipos": items,
        }
        DATA_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"OK: Fallback updated {gmp_updated} GMP% and {sub_updated} subscriptions at {now_ist}")
        return

    current["ipos"] = items
    current["count"] = len(items)
    current["last_checked_at"] = now_ist
    current["sync_status"] = f"Fallback snapshot kept (last check failed at {now_ist})"
    DATA_PATH.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"WARN: All sources failed at {now_ist}. Preserved {len(items)} existing IPOs and updated last_checked_at.")


if __name__ == "__main__":
    main()
