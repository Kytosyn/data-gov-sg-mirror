#!/usr/bin/env python3
"""Deploy verification for the SG Government Data Archive (Vercel static site).

The site is a static tree: ``vercel.json`` serves the repository root with no
build step, and ``.vercelignore`` limits the upload to ``index.html``, ``data/``
(the dated archive snapshots), the README and the Vercel configuration. This
tool checks that exactly that upload set serves correctly — the explorer page
with the snapshot date and record counts embedded in it, and every file of the
archive (byte-for-byte against ``manifest.json``) — and can drive the real
explorer in headless Chromium over the same origin.

usage:
  python3 verify_deploy.py --local              # stage the upload set, serve it on
                                                # 127.0.0.1 over plain HTTP, verify
  python3 verify_deploy.py --url https://...    # verify a live deployment
  options: --no-browser   skip the headless-Chromium UI check
           --json         machine-readable report

``--local`` needs no Vercel access: it reproduces what Vercel will serve from
the repository (the ``.vercelignore``-filtered tree) and runs the same checks
that a live deployment must pass. Exit code 0 when every check passed.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import fnmatch
import functools
import hashlib
import html
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
SNAPSHOT_NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SKIP_DIRS = {".git", ".vercel"}


# ---------------------------------------------------------------------------
# The upload set: what `.vercelignore` leaves for Vercel to deploy


def load_ignore_rules(root: str = ROOT) -> list[tuple[str, bool]]:
    """Parse ``.vercelignore`` into (pattern, negated) pairs.

    Comments (``#``) and blank lines are dropped; a trailing ``/`` marks a
    directory rule. Patterns without a ``/`` match a path component at any
    depth, patterns with a ``/`` match the path or one of its parent prefixes
    (gitignore-style, as Vercel documents for ``.vercelignore``). A leading
    ``!`` re-includes (supported for completeness; the committed file does not
    use it).
    """
    path = os.path.join(root, ".vercelignore")
    rules: list[tuple[str, bool]] = []
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            negated = line.startswith("!")
            if negated:
                line = line[1:].strip()
            if not line:
                continue
            rules.append((line.rstrip("/"), negated))
    return rules


def _matches(rel: str, rule: str) -> bool:
    parts = rel.split("/")
    if "/" not in rule:
        return any(fnmatch.fnmatchcase(part, rule) for part in parts)
    prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    return any(fnmatch.fnmatchcase(prefix, rule) for prefix in prefixes)


def is_ignored(rel: str, rules: list[tuple[str, bool]]) -> bool:
    ignored = False
    for rule, negated in rules:
        if _matches(rel, rule):
            ignored = not negated
    return ignored


def upload_files(root: str = ROOT) -> list[str]:
    """Relative POSIX paths of the files Vercel uploads from this checkout."""
    rules = load_ignore_rules(root)
    files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in SKIP_DIRS
            and not is_ignored(os.path.relpath(os.path.join(dirpath, d), root).replace(os.sep, "/"), rules)
        )
        for name in sorted(filenames):
            rel = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
            if not is_ignored(rel, rules):
                files.append(rel)
    return sorted(files)


def stage_upload(root: str, dest: str) -> list[str]:
    """Copy the upload set into ``dest`` (a stand-in for Vercel's static output)."""
    files = upload_files(root)
    for rel in files:
        parts = rel.split("/")
        target = os.path.join(dest, *parts)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(root, *parts), target)
    return files


# ---------------------------------------------------------------------------
# Local static server (same role Vercel's static file serving plays)


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        pass


@contextlib.contextmanager
def serve_directory(directory: str):
    """Serve ``directory`` on an ephemeral 127.0.0.1 port; yields the base URL."""
    handler = functools.partial(_QuietHandler, directory=directory)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:%d" % httpd.server_address[1]
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def fetch(base_url: str, path: str, timeout: int = 180) -> tuple[int, dict, bytes]:
    """GET ``base_url + path``; returns (status, lower-case headers, body)."""
    url = base_url.rstrip("/") + path
    request = urllib.request.Request(url, headers={
        "Accept-Encoding": "identity",
        "User-Agent": "sg-gov-data-verify-deploy/1.0",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, headers, resp.read()
    except urllib.error.HTTPError as err:
        headers = {k.lower(): v for k, v in (err.headers or {}).items()}
        return err.code, headers, err.read()


# ---------------------------------------------------------------------------
# Repository side of the comparison


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def latest_snapshot_name(root: str = ROOT) -> str:
    data_dir = os.path.join(root, "data")
    names = [
        name for name in os.listdir(data_dir)
        if SNAPSHOT_NAME_RE.match(name) and os.path.isdir(os.path.join(data_dir, name))
    ]
    if not names:
        raise SystemExit("no dated snapshot directory under %s" % data_dir)
    return max(names)


def parse_meta(html: str) -> dict:
    match = re.search(r"^const META = (.*);$", html, re.MULTILINE)
    if not match:
        raise ValueError("const META payload line not found in the page")
    return json.loads(match.group(1))


def parse_title(html: str) -> str:
    match = re.search(r"<title>(.*?)</title>", html, re.DOTALL)
    return match.group(1).strip() if match else ""


ARCHIVE_NAV_RE = re.compile(r'<nav[^>]*\bid="archive-files"[^>]*>(.*?)</nav>', re.DOTALL)


def archive_links(html_text: str) -> list[str]:
    """The hrefs rendered in the page's ``#archive-files`` footer list, in order."""
    match = ARCHIVE_NAV_RE.search(html_text)
    if not match:
        return []
    return [html.unescape(href) for href in re.findall(r'<a\s+href="([^"]*)"', match.group(1))]


def count_archive_records(rel: str, data: bytes) -> int:
    """Data records in a served archive file (JSON array length, CSV data rows)."""
    if rel.endswith(".json"):
        return len(json.loads(data.decode("utf-8")))
    if rel.endswith(".csv"):
        rows = [row for row in csv.reader(io.StringIO(data.decode("utf-8-sig")))
                if any(cell.strip() for cell in row)]
        return len(rows) - 1
    raise ValueError("no record counter for %s" % rel)


def _add(checks: list, name: str, ok: bool, detail: str = "") -> None:
    checks.append({"name": name, "ok": bool(ok), "detail": str(detail), "skipped": False})


def _skip(checks: list, name: str, detail: str) -> None:
    checks.append({"name": name, "ok": True, "detail": str(detail), "skipped": True})


# ---------------------------------------------------------------------------
# Checks


def run_http_checks(base_url: str, root: str = ROOT) -> list[dict]:
    """Verify the served explorer page and the served archive against the repo."""
    checks: list[dict] = []
    snap_name = latest_snapshot_name(root)
    snap_dir = os.path.join(root, "data", snap_name)
    with open(os.path.join(snap_dir, "manifest.json"), "rb") as fh:
        local_manifest_bytes = fh.read()
    local_manifest = json.loads(local_manifest_bytes)
    with open(os.path.join(root, "index.html"), "rb") as fh:
        local_index = fh.read()
    local_html = local_index.decode("utf-8")
    local_meta = parse_meta(local_html)
    local_title = parse_title(local_html)

    # -- the explorer page ---------------------------------------------------
    status, headers, body = fetch(base_url, "/")
    served_html = body.decode("utf-8", errors="replace")
    _add(checks, "GET / -> 200 text/html",
         status == 200 and headers.get("content-type", "").startswith("text/html"),
         "status=%s content-type=%s" % (status, headers.get("content-type")))

    _add(checks, "served page is the repo build (sha256)",
         sha256(body) == sha256(local_index),
         "served %s (%s bytes), repo %s" % (sha256(body)[:16], len(body), sha256(local_index)[:16]))

    try:
        served_meta = parse_meta(served_html)
    except ValueError as err:
        served_meta = None
        _add(checks, "served page carries the META payload", False, str(err))

    if served_meta is not None:
        _add(checks, "served page META matches the repo META", served_meta == local_meta,
             "snapshot=%s datasets=%s records=%s" % (
                 served_meta.get("snapshot"), served_meta.get("datasets"), served_meta.get("records")))
        _add(checks, "served snapshot date is %s" % snap_name,
             served_meta.get("snapshot") == snap_name == local_meta.get("snapshot"),
             "served=%s repo=%s" % (served_meta.get("snapshot"), local_meta.get("snapshot")))
        _add(checks, "served dataset count matches the repo (%s)" % format(local_meta["datasets"], ","),
             served_meta.get("datasets") == local_meta["datasets"] == local_manifest["catalogue"]["records"],
             "served=%s repo=%s manifest=%s" % (
                 served_meta.get("datasets"), local_meta["datasets"], local_manifest["catalogue"]["records"]))
        kinds = local_meta["byKind"]
        _add(checks, "served contract/tender/budget counts match the repo",
             all(served_meta.get("byKind", {}).get(k) == kinds[k] for k in kinds),
             "served=%s repo=%s" % (served_meta.get("byKind"), kinds))

    served_title = parse_title(served_html)
    expected_title = "%s datasets" % format(local_meta["datasets"], ",")
    _add(checks, "served <title> names the snapshot and the counts",
         served_title == local_title
         and ("snapshot %s" % snap_name) in served_title
         and expected_title in served_title,
         "title=%r" % served_title[:160])

    status_index, _, body_index = fetch(base_url, "/index.html")
    _add(checks, "GET /index.html -> 200, same bytes as /",
         status_index == 200 and body_index == body,
         "status=%s sha %s" % (status_index, sha256(body_index)[:16]))

    # -- the archive ---------------------------------------------------------
    manifest_path = "/data/%s/manifest.json" % snap_name
    status, _, served_manifest_bytes = fetch(base_url, manifest_path)
    try:
        served_manifest = json.loads(served_manifest_bytes) if status == 200 else None
    except ValueError:
        served_manifest = None
    _add(checks, "archive manifest %s matches the repo" % manifest_path,
         status == 200 and served_manifest == local_manifest and served_manifest_bytes == local_manifest_bytes,
         "status=%s sha %s" % (status, sha256(served_manifest_bytes)[:16]))

    entries: list[tuple[str, dict]] = [("catalogue.json", local_manifest["catalogue"])]
    for key in sorted(local_manifest.get("sources", {})):
        entry = local_manifest["sources"][key]
        entries.append((entry["file"], entry))
    for rel, entry in entries:
        path = "/data/%s/%s" % (snap_name, rel)
        status, _, data = fetch(base_url, path)
        problems: list[str] = []
        if status != 200:
            problems.append("status=%s" % status)
        if data:
            if sha256(data) != entry["sha256"]:
                problems.append("sha256 %s != manifest %s" % (sha256(data)[:16], entry["sha256"][:16]))
            try:
                records = count_archive_records(rel, data)
                if records != entry["records"]:
                    problems.append("records %d != manifest %d" % (records, entry["records"]))
            except (ValueError, UnicodeDecodeError) as err:
                problems.append("unreadable: %s" % err)
        _add(checks, "archive %s" % rel, not problems,
             "; ".join(problems) if problems else
             "%s records, sha256 %s, %s bytes" % (format(entry["records"], ","), entry["sha256"][:16], format(len(data), ",")))

    # -- the archive links the page itself renders ---------------------------
    # Every link in the footer's #archive-files list must be one of the files
    # manifest.json declares, return HTTP 200 and hash to the recorded sha256.
    expected_links: list[tuple[str, str]] = [
        ("data/%s/manifest.json" % snap_name, sha256(local_manifest_bytes)),
    ]
    cat_rel = (local_manifest.get("catalogue") or {}).get("file") or "catalogue.json"
    expected_links.append(("data/%s/%s" % (snap_name, cat_rel),
                           local_manifest["catalogue"]["sha256"]))
    for key in sorted(local_manifest.get("sources", {})):
        entry = local_manifest["sources"][key]
        expected_links.append(("data/%s/%s" % (snap_name, entry["file"]), entry["sha256"]))
    expected_by_href = dict(expected_links)
    links = archive_links(served_html)
    problems = []
    if links != list(expected_by_href):
        problems.append("page links %s != manifest %s" % (links, list(expected_by_href)))
    for href in links:
        if href.startswith(("/", "//", "http:", "https:")) or ".." in href:
            problems.append("%s is not a safe relative link" % href)
            continue
        status, _, data = fetch(base_url, "/" + href)
        if status != 200:
            problems.append("%s status=%s" % (href, status))
        elif href not in expected_by_href:
            problems.append("%s is not declared in manifest.json" % href)
        elif sha256(data) != expected_by_href[href]:
            problems.append("%s sha256 %s != manifest %s" % (
                href, sha256(data)[:16], expected_by_href[href][:16]))
    _add(checks, "archive links in #archive-files resolve and match manifest sha256",
         not problems,
         "; ".join(problems) if problems else
         "%d links, all HTTP 200 and sha256 match manifest" % len(links))
    return checks


def run_browser_check(base_url: str, root: str = ROOT, timeout: int = 600) -> dict:
    """Drive the real explorer in headless Chromium against ``base_url``."""
    name = "headless Chromium UI check over HTTP"
    script = os.path.join(root, "tests", "ui_browser_check.mjs")
    node = shutil.which("node")
    if not node or not os.path.exists(script):
        return {"name": name, "ok": True, "skipped": True,
                "detail": "node or tests/ui_browser_check.mjs not available"}
    try:
        if root not in sys.path:
            sys.path.insert(0, root)
        from tests import helpers  # noqa: PLC0415 - only needed for this check
        chrome = helpers.find_chrome()
        expect = helpers.full_ui_expectations()
    except Exception as err:  # missing chrome, broken expectation data
        return {"name": name, "ok": True, "skipped": True,
                "detail": "skipped: %s: %s" % (type(err).__name__, err)}
    if not chrome:
        return {"name": name, "ok": True, "skipped": True, "detail": "no chromium binary found"}

    url = base_url.rstrip("/") + "/"
    with tempfile.TemporaryDirectory(prefix="sg-gov-deploy-ui-") as tmp:
        expect_path = os.path.join(tmp, "expect.json")
        with open(expect_path, "w", encoding="utf-8") as fh:
            json.dump(expect, fh)
        env = dict(os.environ)
        env["CHROME"] = chrome
        proc = subprocess.run(
            [node, script, "full", url, "--expect", expect_path],
            cwd=root, capture_output=True, text=True, timeout=timeout, env=env,
        )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if proc.returncode == 2:
        return {"name": name, "ok": True, "skipped": True,
                "detail": "browser unavailable: %s" % (proc.stdout.strip() or proc.stderr.strip())[:200]}
    if not lines:
        return {"name": name, "ok": False, "skipped": False,
                "detail": "ui_browser_check produced no output (rc=%s): %s" % (proc.returncode, proc.stderr[-500:])}
    try:
        result = json.loads(lines[-1])
    except ValueError:
        return {"name": name, "ok": False, "skipped": False,
                "detail": "ui_browser_check output was not JSON (rc=%s): %s" % (proc.returncode, proc.stdout[-500:])}
    failed = [c for c in result.get("checks", []) if not c.get("ok")]
    total = len(result.get("checks", []))
    if result.get("ok"):
        detail = "%d assertions passed against %s" % (total, url)
    else:
        detail = "%d of %d assertions failed against %s: %s%s" % (
            len(failed), total, url, json.dumps(failed)[:1200],
            ("; error: " + result["error"]) if result.get("error") else "")
    return {"name": name, "ok": bool(result.get("ok")), "skipped": False, "detail": detail}


# ---------------------------------------------------------------------------
# CLI


def print_report(checks: list[dict], as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(checks, indent=2))
        return
    for check in checks:
        state = "SKIP" if check.get("skipped") else ("PASS" if check["ok"] else "FAIL")
        line = "%s  %s" % (state, check["name"])
        if check.get("detail"):
            line += "  — %s" % check["detail"]
        print(line)
    failed = [c for c in checks if not c["ok"]]
    skipped = [c for c in checks if c.get("skipped")]
    print("%d checks: %d passed, %d failed, %d skipped" % (
        len(checks), len(checks) - len(failed) - len(skipped), len(failed), len(skipped)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="verify_deploy.py",
        description="Verify the static SG Government Data Archive deployment (explorer, counts, archive).",
    )
    parser.add_argument("--local", action="store_true",
                        help="stage the Vercel upload set, serve it on 127.0.0.1 and verify (default)")
    parser.add_argument("--url", metavar="URL",
                        help="verify a live deployment, e.g. https://<project>.vercel.app")
    parser.add_argument("--no-browser", action="store_true",
                        help="skip the headless-Chromium UI check")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    if args.url and args.local:
        parser.error("choose --local or --url, not both")

    checks: list[dict] = []
    if args.url:
        base_url = args.url
        checks += run_http_checks(base_url, ROOT)
        if not args.no_browser:
            checks.append(run_browser_check(base_url, ROOT))
    else:
        with tempfile.TemporaryDirectory(prefix="sg-gov-deploy-stage-") as staged:
            stage_upload(ROOT, staged)
            with serve_directory(staged) as base_url:
                checks += run_http_checks(base_url, ROOT)
                if not args.no_browser:
                    checks.append(run_browser_check(base_url, ROOT))

    print_report(checks, args.json)
    return 0 if all(check["ok"] for check in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
