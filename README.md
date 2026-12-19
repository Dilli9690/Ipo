# IPO Pulse Pro — Free Auto-Updating Live Dashboard (₹0)

This package gives you a **free, automated live IPO tracker** powered by **GitHub Actions + GitHub Pages** (with an optional FastAPI backend).

## What's Included
- `index.html` — Mobile-friendly **IPO Pulse Pro** dashboard that automatically loads `./data/ipo_data.json` on startup (and gracefully falls back to the built-in snapshot if opened locally offline).
- `data/ipo_data.json` — Verified seed snapshot (**19 Dec 2026**) with Open/Close/Allotment/Listing dates, lot sizes, issue sizes, GMP, and subscription multiples.
- `scraper.py` — Python scraper that fetches updated IPO GMP tables and merges them into `data/ipo_data.json` without losing rich metadata.
- `.github/workflows/update_ipo_data.yml` — Runs `scraper.py` **every 30 minutes (Mon–Fri, 9:30 AM – 6:00 PM IST)** and commits fresh data automatically.
- `tests/test_scraper.py` — Tests for the merge logic (name matching, date parsing, status roll-forward); the workflow runs them before every scrape.
- `api.py` — Optional FastAPI server (`/api/ipos`, `/api/refresh`, `/api/health`) if you want to run or host a Python API separately.

## Deploy in 3 Minutes (₹0 Cost)
1. **Create a new GitHub repository** (e.g., `ipo-pulse-live`). Public repos get **unlimited** GitHub Actions minutes and free GitHub Pages hosting.
2. **Upload all files** in this folder (make sure `.github/workflows/update_ipo_data.yml` is included).
3. **Enable GitHub Pages:**
   - Go to **Settings → Pages**
   - Under **Build and deployment**, select **Deploy from a branch** → `main` / `/ (root)` → **Save**.
4. **Test the auto-updater:**
   - Go to the **Actions** tab → select **Update IPO GMP Data** → click **Run workflow**.
   - After ~30 seconds, `data/ipo_data.json` updates automatically and your live site at `https://<your-username>.github.io/ipo-pulse-live/` reads the latest data!

## Run Locally (Optional FastAPI)
```bash
pip install -r requirements.txt
python -m pytest -q tests   # optional: pip install pytest
python scraper.py
uvicorn api:app --reload
```
Open `http://127.0.0.1:8000/api/ipos` to inspect the JSON API.

## Notes & Disclaimers
- Unofficial GMP comes from third-party portals (not NSE/BSE). If a source site changes its HTML layout or enables bot protection, update the CSS/table parser in `scraper.py`.
- Per SEBI advisories (23 Nov & 16 Dec 2026), GMP is unofficial, unverified, and unregulated.
