"""Offline prerequisite snapshots and the optional per-course Banner cache.

The bundled archive stays intact. Newer per-course rules take precedence over
older ones, even if the local cache predates an update to the bundle.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from purdue_banner import CatalogError, course_parts, pane_url, term_label, valid_term

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "course_catalog.json"
BUNDLE = ROOT / "banner_rules.json"
CACHE = ROOT / "cache" / "banner.json"


def read_catalog(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"courses": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or not isinstance(data.get("courses"), dict)
            or not all(isinstance(r, dict) for r in data["courses"].values())):
        raise ValueError(f"Invalid course catalog in {path.name}.")
    return data


def atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    tmp = Path(handle.name)
    try:
        with handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
            handle.write("\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def usable(record: dict | None, code: str) -> bool:
    if not (isinstance(record, dict) and record.get("status") == "ok" and record.get("code") == code
            and isinstance(record.get("title"), str) and record["title"].strip()
            and "prerequisites_text" in record):
        return False
    if record.get("source_kind") != "banner":
        return True
    term = record.get("queried_term")
    stamp = record.get("checked_at")
    credits = record.get("credits")
    if (not valid_term(term) or term_label(term) != record.get("term_label")
            or not valid_term(record.get("effective_term")) or record["effective_term"] > term
            or not isinstance(stamp, str) or not isinstance(credits, dict)
            or not all(type(credits.get(k)) in (float, int) for k in ("min", "max"))
            or not 0 <= credits["min"] <= credits["max"] <= 40):
        return False
    try:
        course_parts(code)
        checked = datetime.fromisoformat(stamp)
    except (CatalogError, ValueError):
        return False
    if checked.tzinfo != timezone.utc or checked.isoformat(timespec="seconds") != stamp:
        return False
    fmt = record.get("rule_format")
    text = record["prerequisites_text"]
    return ((fmt == "none" and text is None) or
            (fmt in ("base", "area", "groups") and isinstance(text, str) and bool(text.strip())))


def source(record: dict | None) -> dict:
    if not record:
        return {"kind": "missing", "notes": []}
    term = str(record.get("queried_term", ""))
    info = {"kind": record.get("source_kind", "archive"), "term": term,
            "label": record.get("term_label"), "checked_at": record.get("checked_at"), "notes": []}
    if info["kind"] == "banner":
        info["url"] = pane_url(record["code"], term)
        if record.get("concurrent_from"):
            info["notes"].append(
                f"Same-term options come from {record['concurrent_from']}. "
                "The current table omits timing. Confirm with Purdue."
            )
        elif record["rule_format"] == "base":
            info["notes"].append("Purdue omits same-term permissions here. This check assumes earlier completion.")
    else:
        info["notes"].append("Archived rule. Refresh to check the latest Purdue catalog.")
    return info


def dependencies(text: str | None) -> list[str]:
    """Extract only course operands from the normalized Banner syntax."""
    text = re.sub(r"\[Placement: [^]]+\]", "", text or "")
    return sorted(set(re.findall(r"\b[A-Z]{2,6} (?:[A-Z]?[0-9]{3,5}|[0-9]X[A-Z]{3})\b", text)))


def make_bundle(records: dict[str, dict], term: str, label: str) -> dict:
    """Export public facts only. No raw responses, descriptions, or local notes."""
    fields = ("title", "credits", "effective_term", "checked_at", "rule_format",
              "prerequisites_text", "concurrent_from", "corequisites_text", "restrictions_text")
    courses = {}
    for code, rec in records.items():
        if (not usable(rec, code) or rec.get("source_kind") != "banner"
                or rec["queried_term"] != term or rec["term_label"] != label):
            raise ValueError(f"Expected a verified {label} record for {code}.")
        courses[code] = {key: rec[key] for key in fields if key in rec}
    return {"term": term, "term_label": label, "courses": courses}


def _bundled(data: dict, code: str, facts: dict, archive: dict) -> dict:
    subject, number = code.split()
    term = data["term"]
    return {
        **{k: archive[k] for k in ("department", "description", "campuses", "schedule_types") if k in archive},
        **facts, "code": code, "subject": subject, "number": number, "status": "ok",
        "source_kind": "banner", "queried_term": term, "term_label": data["term_label"],
        "url": pane_url(code, term), "metadata_term": archive.get("queried_term"),
        "prerequisite_courses": dependencies(facts["prerequisites_text"]),
        "corequisite_courses": dependencies(facts.get("corequisites_text")),
    }


def revision(record: dict) -> tuple[str, str]:
    return str(record.get("queried_term") or ""), str(record.get("checked_at") or "")


def load_catalog(path: Path = ARCHIVE, *, cache: Path | None = CACHE) -> dict:
    """Use the same course snapshot for the web board, CLI auditor and variants."""
    data = read_catalog(path)
    records = {code: dict(rec, checked_at=rec.get("checked_at", data.get("generated_at")))
               for code, rec in data["courses"].items() if usable(rec, code)}
    if path.resolve() == ARCHIVE.resolve():
        bundle = read_catalog(BUNDLE)
        for code, facts in bundle["courses"].items():
            rec = _bundled(bundle, code, facts, records.get(code, {}))
            if not usable(rec, code):
                raise ValueError(f"Invalid bundled prerequisites for {code}.")
            if revision(rec) >= revision(records.get(code, {})):
                records[code] = rec
    if cache is not None:
        try:
            overlay = read_catalog(cache)
        except (OSError, ValueError):
            # Still serve the verified snapshot. Refresh must never overwrite unreadable data.
            overlay = {"courses": {}}
        for code, rec in overlay["courses"].items():
            if (usable(rec, code) and rec.get("source_kind") == "banner"
                    and revision(rec) >= revision(records.get(code, {}))):
                records[code] = rec
    terms = [revision(rec)[0] for rec in records.values()]
    return {"term": max(terms, default=data.get("term", "")), "courses": records}
