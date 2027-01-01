# Refresh runbook

How and when to take a new snapshot of data.gov.sg into the archive under
`data/<YYYY-MM-DD>/` and publish it. The archive half of the mandate —
searchable **and archived** — depends on this run happening on a cadence: every
snapshot is kept, so the dated directories are the change history.

Related: [`ARCHITECTURE.md`](ARCHITECTURE.md) §4 (the refresh pipeline), §7
(refresh cadence and operations), §8 (rate limits) and the README
"Refresh cadence" section.

## Cadence

- **Recommended: weekly. Minimum: monthly.**
- **There is no scheduler yet** (backlog): a cycle is this runbook run by hand.
- **Drift check first.** Start every cycle with the read-only pre-flight
  (`python3 refresh.py --check-drift`, one request) to see whether data.gov.sg
  has drifted from the committed snapshot before spending the ~563 listing
  requests and four downloads of a full refresh. It is cheap enough to run at
  any time between cycles as well.
- **Snapshots are never rewritten.** Each refresh writes a new
  `data/<date>/` directory. Old snapshots stay committed and untouched; the
  explorer (`index.html`) is always built from the latest one. Re-running a
  refresh for the same date on unchanged upstream data reproduces the same
  bytes.
- **The snapshot date is the SGT date of the run** (Asia/Singapore, UTC+8):
  `python3 refresh.py` labels the snapshot with today's date in SGT, and
  `--date YYYY-MM-DD` overrides it (ISO date, validated).

## The cycle, step by step

Run from the repository root (`/home/hermes/others/sg-gov-data`).

### 1. Pre-flight: drift check

```bash
python3 refresh.py --check-drift
```

- **Read-only and costs one request.** Fetches only catalogue listing page 1
  (`sources.CATALOGUE_PAGE_URL.format(page=1)`), reads `data.pages` and
  `data.totalRowCount`, and compares them with the latest snapshot's
  `manifest.json` (`catalogue.pages` / `catalogue.records`). No key is used.
- It prints one line, for example:

  ```
  drift: upstream 563 pages / 5,628 datasets; snapshot 2027-01-01 has 563 / 5,628 — no drift
  ```

- **Exit codes:**
  - `0` — no drift: upstream and the snapshot agree on the page and dataset
    counts.
  - `1` — drift: `pages` or `totalRowCount` differs; the line prints both sides
    and the delta, e.g.
    `drift: upstream 565 pages / 5,640 datasets; snapshot 2027-01-01 has 563 / 5,628 — DRIFT: pages +2, datasets +12`.
    Run the refresh (step 2).
  - `2` — unavailable: the fetch failed (after its retries) or the snapshot /
    `manifest.json` is missing. The message says which; nothing was written.
    Investigate before refreshing.
- `python3 refresh.py --check-drift --json` prints the comparison
  machine-readably (`ok`, `drift`, `exitCode`, `upstream`, `snapshot`, `delta`,
  `error`), with the same exit codes.
- It never fetches pages 2..N, never downloads a CSV and never writes under
  `data/` or to `index.html`.
- **What it does not tell you:** it compares counts only. Dataset contents can
  change while `pages` and `totalRowCount` stay equal, so a `0` is a cheap
  "no count drift" signal — keep refreshing on the cadence (weekly, monthly
  minimum) even when it says no drift. `1` means a refresh is due now.

### 2. New dated snapshot

```bash
python3 refresh.py --date YYYY-MM-DD    # explicit snapshot date
python3 refresh.py                      # default: today's date in SGT
```

- Writes `data/<date>/catalogue.json`, `data/<date>/sources/<key>.csv` for the
  four sources, `data/<date>/manifest.json` (counts, sha256, licence, URLs) and
  rebuilds `index.html` from that snapshot.
- Cost: the catalogue listing is 563 requests (10 datasets per page, about
  3 min 20 s), then the four source downloads at the published limit of
  **2 downloads / 10 s** (`refresh.py` pauses 10 s between downloads,
  `DOWNLOAD_PAUSE_SECONDS`, and retries HTTP 429 with 8 s × attempt backoff).
  No API key, account or payment is needed.
- Every download is buffered in memory before anything is written, and every
  file is written `.tmp` → rename, so a failed or interrupted run leaves the
  existing snapshots and `index.html` untouched. The command refuses to write
  a partial snapshot (missing page count, empty page or `totalRowCount`
  mismatch).
- The snapshot date is the SGT date of the run (unless `--date` is given).
  Never reuse a date to "fix" a snapshot: snapshots are never rewritten — a
  new fetch gets a new date and the earlier snapshot stays as archived.

### 3. Rebuild `index.html`

```bash
python3 build.py
```

- Deterministic rebuild of `index.html` from the latest snapshot (step 2
  already does this; run it on its own after editing the builder or template).
- Offline alternative to step 2 when only the build changed:
  `python3 refresh.py --build-only` (or `python3 refresh.py --date 2027-01-01
  --build-only`).

### 4. Checks

```bash
python3 build.py --check                    # committed index.html matches the latest snapshot
python3 sync_design.py --check              # templates/kytosyn/ copies have not drifted
python3 verify_deploy.py --local            # upload set served locally, 15/15 checks
python3 -m unittest discover -s tests -t .  # full offline test suite
```

`python3 build.py --check` exits 1 if `index.html` is stale — run
`python3 build.py` and commit the result. `python3 sync_design.py --check`
proves the design-system copies are untouched (`python3 sync_design.py`
refreshes them from the shared design system when it is updated).

### 5. Commit and pull request

Work on a feature branch and open a PR; do not push to `master` directly
(merging the PR to `master` auto-deploys the live site):

```bash
git fetch origin
git switch -c bot/<card-id> origin/master
git add data/<date> index.html
git commit -m "data: refresh snapshot <date>"
git push -u origin bot/<card-id>
gh pr create -R Kytosyn/data-gov-sg-mirror --base master --head bot/<card-id> \
  --title "data: refresh snapshot <date>" --body-file <body.md>
```

The PR body states the snapshot date, the drift-check result (step 1), the
counts from `manifest.json` and the output of `python3 build.py --check` and the
test suite.

### After merge

Merging to `master` deploys https://data-gov-sg-mirror.vercel.app. Confirm the
live site with:

```bash
python3 verify_deploy.py --url https://data-gov-sg-mirror.vercel.app
```

## Quick reference

| Step | Command | Network | What it does |
|---|---|---|---|
| Pre-flight | `python3 refresh.py --check-drift` (add `--json` for JSON) | 1 request (listing page 1) | compares upstream `pages` / `totalRowCount` with the latest snapshot; exit 0 / 1 / 2 |
| Snapshot | `python3 refresh.py --date YYYY-MM-DD` | 563 listing requests + 4 downloads (2 / 10 s) | writes `data/<date>/` and rebuilds `index.html` |
| Build | `python3 build.py` | none | rebuilds `index.html` from the latest snapshot |
| Check | `python3 build.py --check` | none | exit 0 if `index.html` is up to date |
| Tests | `python3 -m unittest discover -s tests -t .` | none | offline suite (ingestion, drift, build, docs, UI) |

## What good looks like

- `data/` gains a new `YYYY-MM-DD` directory each cycle; earlier snapshots are
  byte-unchanged.
- `manifest.json` in the new snapshot records the counts the drift check
  reported as upstream.
- `index.html` is built from the newest snapshot and `python3 build.py --check`
  passes.
- The live deployment matches the repo (`verify_deploy.py --url ...` passes).
