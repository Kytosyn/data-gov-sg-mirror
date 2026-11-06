#!/usr/bin/env python3
"""Re-pull the full data.gov.sg catalogue and regenerate the explorer.

Usage: python3 refresh.py
"""
import json, time, urllib.request, os
from datetime import datetime, timezone

BASE = "https://api-production.data.gov.sg/v2/public/api/datasets"
OUT = os.path.dirname(os.path.abspath(__file__))

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "dgs-mirror/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())

def pull():
    all_ds, page, pages = [], 1, None
    while pages is None or page <= pages:
        for attempt in range(3):
            try:
                d = get(f"{BASE}?page={page}")
                break
            except Exception as e:
                print(f"  page {page} retry {attempt+1}: {e}")
                time.sleep(2)
        else:
            raise SystemExit(f"page {page} failed after 3 attempts")
        data = d.get("data", {})
        if pages is None:
            pages = data.get("pages", 0)
            print(f"pages: {pages}")
        batch = data.get("datasets", [])
        if not batch:
            break
        all_ds.extend(batch)
        page += 1
    return all_ds

if __name__ == "__main__":
    print("pulling catalogue...")
    ds = pull()
    json.dump(ds, open(os.path.join(OUT, "catalogue.json"), "w"))
    print(f"saved {len(ds)} datasets to catalogue.json")
    print("now regenerate index.html from catalogue.json")
