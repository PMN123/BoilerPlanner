#!/usr/bin/env python3
"""Refresh a local Purdue Banner catalog overlay without modifying the bundled archive."""

from __future__ import annotations

import argparse
import csv
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

import purdue_banner as banner
from catalog_data import ARCHIVE, BUNDLE, CACHE, atomic_write, make_bundle, read_catalog, revision, usable


def normalize_code(value: str) -> str:
    """Keep the program scraper's original course-code convention."""
    value = " ".join(str(value).strip().upper().replace("-", " ").split())
    match = re.fullmatch(r"([A-Z]+)\s*([0-9][0-9A-Z]{2,5})", value)
    if not match:
        return value
    subject, number = match.groups()
    return f"{subject} {number.zfill(5) if number.isdigit() else number}"


def extract_course_codes(text: str | None) -> list[str]:
    """Find catalog references, including subjects and numbers split across lines."""
    return sorted({
        normalize_code(code)
        for code in re.findall(r"\b[A-Z]{2,5}\s+[0-9][0-9A-Z]{2,5}\b", text or "")
    })


def requested_codes(args: argparse.Namespace, defaults: dict) -> list[str]:
    codes = list(args.course)
    if args.input:
        with args.input.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle, strict=True)
            if not {"subject", "number"}.issubset(reader.fieldnames or []):
                raise ValueError("Expected CSV columns subject and number")
            for row in reader:
                subject = (row.get("subject") or "").strip()
                number = (row.get("number") or "").strip()
                if not subject or not number:
                    raise ValueError(f"Incomplete course on CSV line {reader.line_num}")
                codes.append(f"{subject} {number}")
    elif not codes:
        codes = list(defaults)
    if not codes:
        raise ValueError("No courses selected")
    return sorted({banner.lookup_code(code) for code in codes})


def overlay_record(record: dict, code: str) -> bool:
    return (record.get("source_kind") == "banner" and isinstance(record.get("rule_format"), str)
            and usable(record, code) and "raw_html" not in record and "panes" not in record)


def compare_rules(bundle: dict, updates: dict, term: str, label: str) -> int:
    """Compare course facts without treating a fresh timestamp as a change."""
    current = make_bundle(updates, term, label)
    changed = 0
    for code, latest in current["courses"].items():
        saved = bundle["courses"].get(code, {})
        fields = [k for k in sorted(set(latest) | set(saved))
                  if k != "checked_at" and latest.get(k) != saved.get(k)]
        if fields:
            changed += 1
            print(f"{code}: changed {', '.join(fields)}")
            if "prerequisites_text" in fields:
                print("  Saved:", saved.get("prerequisites_text") or "(none)")
                print("  Live: ", latest.get("prerequisites_text") or "(none)")
    print(f"Compared with {bundle.get('term_label', 'bundled rules')}: "
          f"{len(updates) - changed} matched, {changed} different.")
    return changed


def scrape(args: argparse.Namespace) -> int:
    if not math.isfinite(args.timeout) or args.timeout <= 0 or not math.isfinite(args.delay) or args.delay < 0:
        raise ValueError("Use a positive timeout and a nonnegative delay")
    output = args.output or args.cache_dir / "banner.json"
    if args.check and (args.no_merge or args.output):
        raise ValueError("--check is read-only. Omit --no-merge and --output.")
    if output.resolve() in (ARCHIVE.resolve(), BUNDLE.resolve()) or (args.input and output.resolve() == args.input.resolve()):
        raise ValueError("Specify a separate JSON output for Banner records")
    old = {"courses": {}} if args.check else read_catalog(output)
    existing = old["courses"]
    if not all(overlay_record(row, code) for code, row in existing.items()):
        raise ValueError(f"Expected a valid Banner overlay in {output.name}")
    seed = read_catalog(ARCHIVE)["courses"]
    bundle = read_catalog(BUNDLE)
    codes = requested_codes(args, bundle["courses"] or seed)
    groups = defaultdict(list)
    for code in codes:
        subject, _ = banner.course_parts(code)
        groups[subject].append(code)

    client = banner.Client(timeout=args.timeout, delay=args.delay)
    # An explicit term already stored in full is usable offline. "latest" must
    # always consult Course Search, even when every selected course is cached.
    term = args.term
    if not args.refresh and all(existing.get(code, {}).get("queried_term") == term for code in codes):
        terms = {term: existing[codes[0]].get("term_label") or "Cached term"}
    else:
        terms = client.terms()
        if term == "latest":
            term = max(terms)
    if term not in terms:
        raise ValueError(f"Unknown Banner term {term!r}. Available terms: {', '.join(terms)}")

    updates = {}
    cached = 0
    consecutive_errors = 0

    def outage(scope: str, exc: Exception) -> bool:
        nonlocal consecutive_errors
        consecutive_errors += 1
        print(f"{scope}: {exc}", file=sys.stderr)
        if "429" in str(exc) or consecutive_errors >= 3:
            print("Stopping after a rate limit or repeated catalog errors.", file=sys.stderr)
            return True
        return False

    for subject, requested in groups.items():
        pending = []
        for code in requested:
            previous = existing.get(code, {})
            if revision(previous)[0] > term:
                print(f"{code}: newer record retained. Use a separate --output for {term}.", file=sys.stderr)
            elif not args.refresh and previous.get("queried_term") == term:
                cached += 1
            else:
                pending.append(code)
        if not pending:
            continue
        number = banner.course_parts(pending[0])[1] if len(pending) == 1 else None
        try:
            rows = client.search(term, subject, number)
        except (banner.CatalogError, OSError) as exc:
            if outage(subject, exc):
                break
            continue
        for code in pending:
            if code not in rows:
                print(f"{code}: absent from {terms[term]} Course Search", file=sys.stderr)
                continue
            try:
                raw = client.fetch(code, term, rows[code])
                record = banner.parse_record(raw, terms[term], seed.get(code))
                if not overlay_record(record, code) or record["queried_term"] != term:
                    raise banner.CatalogError("Incomplete or mismatched record")
                if revision(record) < revision(existing.get(code, {})):
                    raise banner.CatalogError("Newer record retained")
            except (banner.CatalogError, OSError) as exc:
                if outage(code, exc):
                    break
                continue
            updates[code] = record
            consecutive_errors = 0
        else:
            continue
        break  # The inner loop was stopped by the circuit breaker.

    failed = len(codes) - cached - len(updates)
    # A failed --no-merge batch must never erase unrelated or previously valid data.
    different = 0
    if args.check:
        different = compare_rules(bundle, updates, term, terms[term])
    elif args.no_merge and failed:
        print("Incomplete replacement, output unchanged.", file=sys.stderr)
    elif updates or args.no_merge:
        if read_catalog(output) != old:
            raise ValueError("Catalog changed during refresh. Retry to preserve other updates.")
        courses = {**existing, **updates}
        if args.no_merge:
            courses = {code: courses[code] for code in codes}
        atomic_write(output, {"term": max(row["queried_term"] for row in courses.values()), "courses": courses})
    print(f"{terms[term]} ({term}): {len(updates)} fetched, {cached} cached, {failed} failed or skipped.")
    return int(bool(failed or different))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--term", default="latest", help="Banner term code or latest (default)")
    parser.add_argument("--course", action="append", default=[], help="One code, e.g. 'CS 25100'. Repeat as needed")
    parser.add_argument("--input", type=Path, help="CSV with subject,number columns. By default, use bundled rule codes")
    parser.add_argument("--check", action="store_true", help="Compare fresh public facts with bundled rules, without writing files")
    parser.add_argument("--output", type=Path, help="Overlay file (default <cache-dir>/banner.json)")
    parser.add_argument("--cache-dir", type=Path, default=CACHE.parent, help="Overlay directory (default cache)")
    parser.add_argument("--refresh", action="store_true", help="Fetch again even if the term is cached")
    parser.add_argument("--no-merge", action="store_true", help="Keep only selected courses after complete success")
    parser.add_argument("--delay", type=float, default=0.25, help="Seconds between requests")
    parser.add_argument("--timeout", type=float, default=12, help="HTTP timeout in seconds")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return scrape(args)
    except ImportError as exc:
        print(f"{exc}. Install the optional packages in requirements.txt.", file=sys.stderr)
    except (ValueError, OSError, csv.Error) as exc:
        print(f"Catalog refresh failed: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
