"""
Optional FastAPI server for local or free-tier cloud hosting (e.g. Render).
Run locally with: uvicorn api:app --reload
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

import scraper

DATA_PATH = Path(__file__).parent / "data" / "ipo_data.json"

app = FastAPI(title="IPO Pulse Live API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/ipos")
def get_ipos() -> dict[str, Any]:
    if not DATA_PATH.exists():
        raise HTTPException(status_code=404, detail="No IPO data snapshot found yet.")
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


@app.post("/api/refresh")
def trigger_refresh() -> dict[str, Any]:
    scraper.main()
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))
