#!/usr/bin/env python3
"""Refresh every public source into a dated snapshot and rebuild index.html.

    python3 refresh.py                 fetch today's snapshot (SGT) and rebuild
    python3 refresh.py --date DATE     fetch into data/DATE (YYYY-MM-DD)
    python3 refresh.py --build-only    no network: rebuild from the latest snapshot
    python3 refresh.py --date DATE --build-only
    python3 refresh.py --check-drift   read-only pre-flight: one listing request,
                                       compare upstream catalogue counts with the
                                       latest snapshot (0 no drift, 1 drift, 2 unavailable)
    python3 refresh.py --check-drift --json

What it fetches (public data.gov.sg API, no key, Singapore Open Data Licence):
  * the full dataset catalogue, all listing pages -> data/<date>/catalogue.json
  * the contracts, tenders and budget datasets -> data/<date>/sources/<key>.csv

The snapshot is written file-by-file through a .tmp + rename, so an interrupted
run never leaves a half-written file behind. A snapshot carries no wall-clock
timestamps, so re-running refresh.py on unchanged upstream data reproduces the
same bytes (catalogue.json, sources, manifest.json, index.html).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

import build
import sources

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data")
USER_AGENT = "sg-gov-data-mirror/2.0 (+https://github.com/Kytosyn/data-gov-sg-mirror)"
SGT = dt.timezone(dt.timedelta(hours=8))
DOWNLOAD_PAUSE_SECONDS = 10  # data.gov.sg publishes 2 downloads / 10 s without an API key
DOWNLOAD_RETRY_BASE_SECONDS = 8  # 429s are common on the download endpoint without a key

CATALOGUE_KEYS = [
    "datasetId", "name", "description", "format", "lastUpdatedAt",
    "managedByAgencyName", "createdAt", "status", "isDeprecated",
    "coverageStart", "coverageEnd",
]


def _request(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _get_json(url: str, attempts: int = 4, backoff: float = 2.0):
    last = None
    for attempt in range(1, attempts + 1):
        try:
            return json.loads(_request(url).decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 - retry any transport/decode error
            last = exc
            print(f"  retry {attempt}/{attempts} for {url}: {exc}")
            if attempt < attempts:
                time.sleep(backoff * attempt)
    raise SystemExit(f"failed to fetch {url}: {last}")


def _write_atomic(path: str, data: bytes) -> None:
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_dataset(rec: dict) -> dict:
    out = {k: rec[k] for k in CATALOGUE_KEYS if k in rec}
    for k in sorted(rec):
        if k not in out:
            out[k] = rec[k]
    return out


def fetch_catalogue() -> tuple:
    """Pull every listing page. Returns (records, pages, raw_bytes).

    Refuses to return a partial listing: the page count must be reported, every
    page up to it must carry records, and the total must match totalRowCount
    when the API reports one.
    """
    rows = []
    page, pages, total = 1, None, None
    while pages is None or page <= pages:
        payload = _get_json(sources.CATALOGUE_PAGE_URL.format(page=page))
        data = payload.get("data") or {}
        if pages is None:
            pages = int(data.get("pages") or 0)
            total = data.get("totalRowCount")
            print(f"  catalogue: {pages} pages, {data.get('totalRowCount', '?')} datasets reported")
            if pages < 1:
                raise SystemExit("catalogue listing did not report a page count; refusing to write a partial snapshot")
        batch = data.get("datasets") or []
        if not batch:
            raise SystemExit(
                f"catalogue listing page {page} of {pages} returned no datasets; refusing to write a partial snapshot")
        rows.extend(batch)
        if page % 50 == 0 or page == pages:
            print(f"  catalogue: page {page}/{pages} ({len(rows)} datasets)")
        page += 1
    if total is not None and len(rows) != int(total):
        raise SystemExit(
            f"catalogue listing reported totalRowCount={total} but {len(rows)} datasets were fetched; "
            "refusing to write a partial snapshot")
    if not rows:
        raise SystemExit("catalogue fetch returned no datasets")
    rows = [_canonical_dataset(r) for r in rows]
    rows.sort(key=lambda r: r.get("datasetId", ""))
    raw = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return rows, pages, raw


def fetch_source_csv(dataset_id: str) -> bytes:
    payload = _get_json(sources.DOWNLOAD_INITIATE_URL.format(dataset_id=dataset_id),
                        attempts=5, backoff=DOWNLOAD_RETRY_BASE_SECONDS)
    url = (payload.get("data") or {}).get("url")
    if not url:
        raise SystemExit(f"no download url for {dataset_id}: {payload}")
    data = _request(url, timeout=300)
    if not data or b"\n" not in data[:2000]:
        raise SystemExit(f"download for {dataset_id} looks empty or not CSV ({len(data)} bytes)")
    return data


def _count_csv_rows(data: bytes) -> int:
    import csv
    import io
    text = data.decode("utf-8-sig", errors="replace")
    return max(0, sum(1 for _ in csv.reader(io.StringIO(text))) - 1)


def snapshot_date_from_args(value: str | None) -> str:
    if value:
        dt.date.fromisoformat(value)  # validate
        return value
    return dt.datetime.now(SGT).date().isoformat()


def refresh(date: str) -> str:
    snapshot_dir = os.path.join(DATA_DIR, date)
    src_dir = os.path.join(snapshot_dir, "sources")

    print(f"refreshing snapshot {date} -> {os.path.relpath(snapshot_dir, ROOT)}")
    rows, pages, raw = fetch_catalogue()
    print(f"  catalogue.json: {len(rows)} datasets, {len(raw):,} bytes, sha256 {_sha256(raw)[:12]}")

    # Download everything into memory first; the snapshot on disk is only touched
    # once every request has succeeded, so a failed run leaves the previous
    # snapshot and manifest intact.
    downloads = []
    for index, src in enumerate(sources.SOURCES):
        if index:
            time.sleep(DOWNLOAD_PAUSE_SECONDS)
        print(f"  fetching {src['key']} ({src['dataset_id']})…")
        data = fetch_source_csv(src["dataset_id"])
        n_rows = _count_csv_rows(data)
        downloads.append((src, data, n_rows))
        print(f"    {src['file']}: {n_rows} rows, {len(data):,} bytes, sha256 {_sha256(data)[:12]}")

    os.makedirs(src_dir, exist_ok=True)
    _write_atomic(os.path.join(snapshot_dir, "catalogue.json"), raw)
    manifest_sources = {}
    for src, data, n_rows in downloads:
        _write_atomic(os.path.join(src_dir, src["file"]), data)
        manifest_sources[src["key"]] = {
            "datasetId": src["dataset_id"],
            "title": src["title"],
            "publisher": src["publisher"],
            "file": "sources/" + src["file"],
            "url": sources.DOWNLOAD_INITIATE_URL.format(dataset_id=src["dataset_id"]),
            "records": n_rows,
            "sha256": _sha256(data),
        }

    manifest = {
        "snapshot": date,
        "generatedBy": "refresh.py",
        "licence": "Singapore Open Data Licence version 1.0",
        "licenceUrl": "https://data.gov.sg/open-data-licence",
        "catalogue": {
            "url": sources.CATALOGUE_PAGE_URL,
            "pages": pages,
            "records": len(rows),
            "file": "catalogue.json",
            "sha256": _sha256(raw),
        },
        "sources": manifest_sources,
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _write_atomic(os.path.join(snapshot_dir, "manifest.json"), manifest_bytes)
    print(f"  manifest.json: {len(manifest_bytes):,} bytes")
    return snapshot_dir


def build_from(snapshot_dir: str) -> int:
    html = build.render_html(snapshot_dir)
    tmp = build.OUTPUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(html)
    os.replace(tmp, build.OUTPUT_PATH)
    print(f"built index.html: {len(html):,} bytes from {os.path.basename(os.path.normpath(snapshot_dir))}")
    return len(html)


DRIFT_EXIT_OK = 0
DRIFT_EXIT_CHANGED = 1
DRIFT_EXIT_UNAVAILABLE = 2


def check_drift(snapshot_dir: str | None = None, as_json: bool = False) -> int:
    """Read-only pre-flight: has the upstream catalogue drifted since the snapshot?

    Costs exactly one request: catalogue listing page 1 is read for
    ``data.pages`` and ``data.totalRowCount`` and compared with the latest
    snapshot's ``manifest.json`` (``catalogue.pages`` / ``catalogue.records``).
    Pages 2..N are never fetched, no CSV is downloaded and nothing is written
    under ``data/`` or to ``index.html``.

    Exit codes: 0 no drift, 1 drift (``pages`` or ``totalRowCount`` differ),
    2 the snapshot/manifest is missing or the fetch failed.
    """
    report = {
        "ok": False,
        "drift": None,
        "exitCode": DRIFT_EXIT_UNAVAILABLE,
        "upstream": None,
        "snapshot": None,
        "delta": None,
        "error": None,
    }

    def fail(message: str) -> int:
        report["error"] = message
        report["exitCode"] = DRIFT_EXIT_UNAVAILABLE
        if as_json:
            print(json.dumps(report, ensure_ascii=False, sort_keys=True))
        else:
            print(f"drift: error: {message}")
        return DRIFT_EXIT_UNAVAILABLE

    # The snapshot is checked first: a missing archive is reported without
    # spending the request.
    try:
        if snapshot_dir is None:
            snapshot_dir = build.latest_snapshot(DATA_DIR)
    except SystemExit as exc:
        return fail(str(exc))
    manifest_path = os.path.join(snapshot_dir, "manifest.json")
    if not os.path.isfile(manifest_path):
        return fail(f"manifest not found: {manifest_path}")
    try:
        with open(manifest_path, encoding="utf-8") as fh:
            manifest = json.load(fh)
        catalogue = manifest["catalogue"]
        snap_date = manifest.get("snapshot") or os.path.basename(os.path.normpath(snapshot_dir))
        snap_pages = int(catalogue["pages"])
        snap_records = int(catalogue["records"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return fail(f"cannot read {manifest_path}: {exc}")

    # One request only: the catalogue listing's first page reports the totals.
    url = sources.CATALOGUE_PAGE_URL.format(page=1)
    try:
        payload = _get_json(url)
    except (SystemExit, Exception) as exc:  # _get_json raises SystemExit after its retries
        return fail(f"fetch failed for {url}: {exc}")
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or data.get("pages") is None or data.get("totalRowCount") is None:
        return fail(f"catalogue listing page 1 did not report data.pages and data.totalRowCount: {url}")
    try:
        up_pages = int(data["pages"])
        up_records = int(data["totalRowCount"])
    except (TypeError, ValueError) as exc:
        return fail(f"catalogue listing page 1 returned non-numeric counts: {exc}")

    delta_pages = up_pages - snap_pages
    delta_records = up_records - snap_records
    drift = delta_pages != 0 or delta_records != 0
    report.update({
        "ok": True,
        "drift": drift,
        "exitCode": DRIFT_EXIT_CHANGED if drift else DRIFT_EXIT_OK,
        "upstream": {"pages": up_pages, "records": up_records},
        "snapshot": {"date": snap_date, "pages": snap_pages, "records": snap_records},
        "delta": {"pages": delta_pages, "records": delta_records},
    })

    if as_json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
        return report["exitCode"]

    line = (f"drift: upstream {up_pages:,} pages / {up_records:,} datasets; "
            f"snapshot {snap_date} has {snap_pages:,} / {snap_records:,}")
    if drift:
        print(f"{line} — DRIFT: pages {delta_pages:+d}, datasets {delta_records:+d}")
    else:
        print(f"{line} — no drift")
    return report["exitCode"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", help="snapshot date YYYY-MM-DD (default: today, Asia/Singapore)")
    parser.add_argument("--build-only", action="store_true", help="skip fetching; rebuild index.html only")
    parser.add_argument("--check-drift", action="store_true",
                        help="read-only pre-flight: compare upstream catalogue counts with the latest "
                             "snapshot (one request; exit 0 no drift, 1 drift, 2 unavailable)")
    parser.add_argument("--json", action="store_true",
                        help="with --check-drift: print the comparison as JSON")
    args = parser.parse_args(argv)

    if args.json and not args.check_drift:
        parser.error("--json requires --check-drift")
    if args.check_drift:
        if args.date or args.build_only:
            parser.error("--check-drift compares the latest snapshot; "
                         "do not combine it with --date or --build-only")
        return check_drift(as_json=args.json)

    if args.build_only:
        snapshot_dir = (os.path.join(DATA_DIR, args.date) if args.date else build.latest_snapshot())
        if not os.path.isdir(snapshot_dir):
            raise SystemExit(f"snapshot not found: {snapshot_dir}")
        build_from(snapshot_dir)
        return 0

    date = snapshot_date_from_args(args.date)
    snapshot_dir = refresh(date)
    build_from(snapshot_dir)

    # Print the counts the page was built from.
    with open(os.path.join(snapshot_dir, "manifest.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)
    print(f"catalogue: {manifest['catalogue']['records']} datasets over {manifest['catalogue']['pages']} pages")
    for key, info in manifest["sources"].items():
        print(f"{key}: {info['records']} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
