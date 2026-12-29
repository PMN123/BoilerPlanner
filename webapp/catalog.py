#!/usr/bin/env python3
"""Course-catalog access layer for the web app.

Combine the local archive, verified Banner facts and optional live cache.
Only a course code and a catalog term are used for public Course Search.

Everything degrades gracefully: if ``requests`` / ``beautifulsoup4`` are not
installed, search and auditing still work against whatever is already cached, and
on-demand scraping simply reports that it is unavailable.
"""

from __future__ import annotations

from copy import copy
import sys
import threading
from pathlib import Path
from typing import Any

# The web app lives in boilerplanner/webapp; data + scripts live one level up.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import audit_plan as legacy  # noqa: E402  (reuse the proven prereq/restriction engine)
import equivalence  # noqa: E402  (course interchangeability — MA 16500 counts as MA 16100, …)

import catalog_data
import purdue_banner as banner


class Catalog:
    def __init__(self, path: Path = catalog_data.ARCHIVE, *, cache: Path | None = None, client=None):
        self.path = path
        self.cache = cache or path.parent / "cache" / "banner.json"
        self._client = client or banner.Client()
        self._live = threading.Lock()
        self.load()

    # -- loading ------------------------------------------------------------
    def load(self) -> None:
        self._archive = catalog_data.read_catalog(self.path)["courses"]
        self._data = catalog_data.load_catalog(self.path, cache=self.cache)

    def snapshot(self):
        # Updates replace _data atomically. Pin one version for all trial terms.
        return copy(self)

    @property
    def courses(self) -> dict[str, Any]:
        return self._data["courses"]

    @property
    def term(self) -> str:
        return str(self._data["term"])

    def count(self) -> int:
        return len(self.courses)

    def subjects(self) -> list[str]:
        subs = {legacy.normalize_code(c).split()[0] for c in self.courses}
        return sorted(subs)

    # -- lookups ------------------------------------------------------------
    def get(self, code: str) -> dict[str, Any] | None:
        return self.courses.get(banner.lookup_code(code))

    def summary(self, code: str) -> dict[str, Any] | None:
        rec = self.get(code)
        if not rec:
            return None
        return self._summarize(rec)

    @staticmethod
    def _summarize(rec: dict[str, Any]) -> dict[str, Any]:
        credits = rec.get("credits") or {}
        return {
            "code": rec.get("code"),
            "title": rec.get("title"),
            "subject": rec.get("subject"),
            "number": rec.get("number"),
            "credits": credits.get("max") if isinstance(credits, dict) else None,
            "department": rec.get("department"),
            "description": rec.get("description"),
            "prerequisites_text": rec.get("prerequisites_text"),
            "prerequisite_courses": rec.get("prerequisite_courses", []),
            "restrictions_text": rec.get("restrictions_text"),
            "schedule_types": rec.get("schedule_types", []),
            "campuses": rec.get("campuses", []),
            "url": catalog_data.source(rec).get("url"),
            "source": catalog_data.source(rec),
            "metadata_term": rec.get("metadata_term", rec.get("queried_term")),
            "status": rec.get("status"),
        }

    def search(self, query: str, limit: int = 40) -> list[dict[str, Any]]:
        query = (query or "").strip().lower()
        results: list[tuple[int, dict[str, Any]]] = []
        for code, rec in self.courses.items():
            title = (rec.get("title") or "").lower()
            ncode = code.lower()
            score = None
            if not query:
                score = 0
            elif ncode.replace(" ", "").startswith(query.replace(" ", "")):
                score = 100
            elif query in ncode:
                score = 80
            elif title.startswith(query):
                score = 60
            elif query in title:
                score = 40
            elif query in (rec.get("description") or "").lower():
                score = 10
            if score is not None:
                results.append((score, self._summarize(rec)))
        results.sort(key=lambda r: (-r[0], r[1]["code"]))
        return [r[1] for r in results[:limit]]

    def credit_lookup(self, extra: dict[str, float] | None = None) -> dict[str, float]:
        lookup: dict[str, float] = {}
        for code, rec in self.courses.items():
            credits = rec.get("credits") or {}
            if isinstance(credits, dict) and credits.get("max") is not None:
                lookup[legacy.normalize_code(code)] = float(credits["max"])
        if extra:
            for k, v in extra.items():
                lookup[legacy.normalize_code(k)] = float(v)
        return lookup

    # -- dependency graph ---------------------------------------------------
    def dependency_edges(self, completed: list[dict], semesters: list[dict]) -> list[dict[str, Any]]:
        """Prereq / coreq edges between courses that are present in the plan.

        ``satisfied`` is by term order: a prereq must sit in an *earlier* term, a coreq in
        the same-or-earlier term. Completed courses count as term -1 (before everything).
        The frontend draws these as the dotted (prereq) / dashed (coreq) connector lines.
        """
        term_index = {sem.get("term", ""): i for i, sem in enumerate(semesters)}
        code_term: dict[str, int] = {}
        for row in completed:
            code_term[legacy.normalize_code(row["code"])] = -1
        for sem in semesters:
            ti = term_index.get(sem.get("term", ""), 0)
            for row in sem.get("courses", []):
                code = row.get("code")
                if code and not str(code).startswith("PLACEHOLDER"):
                    code_term.setdefault(legacy.normalize_code(code), ti)
        present = set(code_term)

        edges: list[dict[str, Any]] = []
        seen: set[tuple] = set()
        for sem in semesters:
            ti = term_index.get(sem.get("term", ""), 0)
            for row in sem.get("courses", []):
                code = row.get("code")
                if not code:
                    continue
                code = legacy.normalize_code(code)
                rec = self.get(code)
                if not rec:
                    continue
                for kind, field, ok in (
                    ("prereq", "prerequisite_courses", lambda a, b: a < b),
                    ("coreq", "corequisite_courses", lambda a, b: a <= b),
                ):
                    for dep in rec.get(field, []) or []:
                        dep = legacy.normalize_code(dep)
                        if dep not in present or dep == code:
                            continue
                        key = (dep, code, kind)
                        if key in seen:
                            continue
                        seen.add(key)
                        edges.append({"from": dep, "to": code, "type": kind, "satisfied": ok(code_term[dep], ti)})
        return edges

    def _publish(self, record: dict) -> None:
        """Write only complete records, keeping prior data on lookup or disk failure."""
        code = record["code"]
        existing = catalog_data.read_catalog(self.cache)["courses"]
        for previous in (existing.get(code), self.get(code)):
            if (catalog_data.usable(previous, code)
                    and catalog_data.revision(record) < catalog_data.revision(previous)):
                raise banner.CatalogError("A newer catalog record is already available.")
        existing[code] = record
        term = max(rec["queried_term"] for key, rec in existing.items()
                   if rec.get("source_kind") == "banner" and catalog_data.usable(rec, key))
        catalog_data.atomic_write(self.cache, {"term": term, "courses": existing})
        self._data = {"term": max(record["queried_term"], self.term), "courses": {**self.courses, code: record}}

    def ensure_course(self, code: str, term: str | None = None, *, refresh: bool = False) -> dict:
        """Reuse a valid cached course, or verify the latest public Course Search term."""
        code = banner.lookup_code(code)

        def error(message, status):
            return {"ok": False, "code": code, "error": message, "course": None, "status": status}

        try:
            subject, number = banner.course_parts(code)
        except banner.CatalogError as exc:
            return error(str(exc), 400)
        if term not in (None, "latest") and not banner.valid_term(term):
            return error("Invalid term. Use latest or a catalog term code.", 400)
        current = self.get(code)
        if not refresh and current and term in (None, current.get("queried_term")):
            return {"ok": True, "code": code, "cached": True, "course": self._summarize(current)}

        # Serialize only live calls, including their session rate limit. Searches,
        # previews and plan audits never wait on an external network request.
        with self._live:
            try:
                current = self.get(code)
                if current and not refresh and term is None:
                    return {"ok": True, "code": code, "cached": True, "course": self._summarize(current)}
                terms = self._client.terms()
                latest = max(terms)
                if term not in (None, "latest", latest):
                    return error("Only the latest term can update the shared catalog.", 400)
                if latest < self.term:
                    return error("Purdue returned an older catalog. Keeping the current rules.", 502)
                row = self._client.search(latest, subject, number).get(code)
                if row is None:
                    return error(f"{code} is absent from {terms[latest]} Course Search.", 404)
                raw = self._client.fetch(code, latest, row)
                record = banner.parse_record(raw, terms[latest], self._archive.get(code))
                if (not catalog_data.usable(record, code) or record["queried_term"] != latest
                        or record.get("source_kind") != "banner"):
                    return error("Purdue returned a mismatched record.", 502)
                self._publish(record)
                return {"ok": True, "code": code, "cached": False, "course": self._summarize(record)}
            except ImportError:
                return error("Live lookup needs the Python packages in requirements.txt.", 503)
            except banner.CatalogError as exc:
                return error(str(exc), 502)
            except (OSError, ValueError):
                return error("Could not safely update the local course cache.", 503)

    def ensure_many(self, codes: list[str]) -> dict:
        """Warm missing courses only, avoiding duplicates and repeated outages."""
        added, failed, cached = [], [], 0
        failures = 0
        for code in dict.fromkeys(banner.lookup_code(c) for c in codes):
            if self.get(code):
                cached += 1
            elif failures >= 3:
                failed.append(code)
            else:
                result = self.ensure_course(code)
                if result["ok"]:
                    added.append(code)
                    failures = 0
                else:
                    failed.append(code)
                    if result["status"] >= 500:
                        failures = 3 if "429" in result["error"] else failures + 1
        return {"added": added, "failed": failed, "already_cached": cached}


# ---------------------------------------------------------------------------
# Prerequisite auditing (reuses audit_plan's parser via CourseInstance objects)
# ---------------------------------------------------------------------------


def _course_instances(rows: list[dict[str, Any]], term: str, source: str) -> list[legacy.CourseInstance]:
    out = []
    for row in rows:
        if not row.get("code"):  # unfilled selective slots carry no course code
            continue
        out.append(
            legacy.CourseInstance(
                code=legacy.normalize_code(row["code"]),
                title=row.get("title", ""),
                credits=float(row.get("credits", 0) or 0),
                term=term,
                source=source,
                raw=row,
            )
        )
    return out


def audit_prerequisites(
    catalog: Catalog,
    completed: list[dict[str, Any]],
    semesters: list[dict[str, Any]],
) -> dict[str, Any]:
    """Run the structured AND/OR prerequisite audit on a posted plan."""
    completed_inst = _course_instances(completed, "Completed", "Completed")
    planned_inst: list[legacy.CourseInstance] = []
    for sem in semesters:
        planned_inst.extend(_course_instances(sem.get("courses", []), sem.get("term", "Term"), "Planned"))
    return legacy.audit_prerequisites(
        catalog._data, completed_inst, planned_inst, expand_available=equivalence.expand
    )
