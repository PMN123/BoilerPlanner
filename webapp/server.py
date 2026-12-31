#!/usr/bin/env python3
"""Serve the BoilerPlanner JSON API and the locally built React board.

Offline audits use the Python standard library. Without a frontend build the
server falls back to the older static UI. Live catalog lookups need the
dependencies in requirements.txt.

Endpoints
---------
GET  /api/meta                      catalog size, term, program count
GET  /api/programs                  list available programs (majors / minors)
GET  /api/programs/{id}             full requirement tree for one program
GET  /api/courses/search?q=...      search the course catalog
GET  /api/courses/{code}            one course detail (on-demand scrape fallback)
POST /api/courses/ensure            {"code": "..."} fetch a course if missing
POST /api/courses/ensure-batch      look up missing course codes
POST /api/audit                     audit a posted plan against selected programs
POST /api/plan/scaffold             generate a draft board for selected programs
POST /api/plan/preview-move         compare one course across existing terms
"""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import engine
import scheduler
from catalog import Catalog, audit_prerequisites, catalog_data
from move_preview import preview_moves
from programs_store import ProgramStore

HERE = Path(__file__).resolve().parent
# Serve the built React bundle (webapp/static/dist) when it exists; otherwise fall back
# to the legacy vanilla app in webapp/static so the server runs even before a frontend build.
_DIST = HERE / "static" / "dist"
STATIC_DIR = _DIST if (_DIST / "index.html").exists() else HERE / "static"

CATALOG = Catalog()
PROGRAMS = ProgramStore()

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".webmanifest": "application/manifest+json",
}


# ---------------------------------------------------------------------------
# Plan auditing
# ---------------------------------------------------------------------------


def build_credit_lookup(plan: dict) -> dict[str, float]:
    extra: dict[str, float] = {}
    for row in plan.get("completed", []):
        if row.get("code") and row.get("credits"):
            extra[engine.normalize_code(row["code"])] = float(row["credits"])
    for sem in plan.get("semesters", []):
        for row in sem.get("courses", []):
            if row.get("code") and row.get("credits"):  # slots have no code
                extra[engine.normalize_code(row["code"])] = float(row["credits"])
    return CATALOG.credit_lookup(extra)


def available_codes(plan: dict) -> set[str]:
    codes: set[str] = set()
    rows = list(plan.get("completed", []))
    for sem in plan.get("semesters", []):
        rows.extend(sem.get("courses", []))
    for row in rows:
        code = row.get("code")  # unfilled slots have no code
        if code:
            code = engine.normalize_code(code)
            if not code.startswith("PLACEHOLDER"):
                codes.add(code)
    return codes


def semester_loads(plan: dict) -> list[dict]:
    loads = []
    for sem in plan.get("semesters", []):
        term = sem.get("term", "Term")
        is_summer = term.lower().startswith("summer")
        courses = sem.get("courses", [])
        credits = sum(float(c.get("credits", 0) or 0) for c in courses)
        flag = None
        # Summer terms are short (≈9-credit ceiling); flag a normal-looking load as too heavy.
        if (is_summer and credits > 9) or (not is_summer and credits > 18):
            flag = "heavy"
        elif not is_summer and 0 < credits < 12:
            flag = "light"
        loads.append({"term": term, "credits": round(credits, 1), "count": len(courses), "flag": flag})
    return loads


def check_timing(completed: list[dict], semesters: list[dict], catalog: Catalog | None = None) -> dict:
    """One interpretation of the catalog for both regular audits and trial moves."""
    checks = audit_prerequisites(catalog or CATALOG, completed, semesters)["checks"]
    for check in checks:
        # Keep the board's placement assumption explicit. This is not completed credit.
        missing = check.get("missing_best_alternative") or []
        if check["status"] == "unsatisfied" and missing and all(
            label.startswith("Placement: ") for label in missing
        ):
            check.update(ok=True, status="placement_assumed")
        elif check["status"] != "ambiguous" and check.get("raw_prerequisites_text") and not check.get("expression"):
            check.update(ok=False, status="unparsed", warnings=["Could not interpret the prerequisite rule."])

    # Build the summary *after* classifying placement and unreadable rules.
    failed = [c for c in checks if not c["ok"]]
    warnings = [
        f"{c['term']}: {c['code']} {c['status']}: {', '.join(c.get('missing_best_alternative') or c['warnings'])}"
        for c in failed
    ]
    return {"ok": not failed, "checks": checks, "warnings": warnings}


def run_audit(plan: dict) -> dict:
    available = available_codes(plan)
    credits = build_credit_lookup(plan)

    program_results = []
    unknown_programs = []
    used_by: dict[str, list[str]] = {}
    for pid in plan.get("programs", []):
        program = PROGRAMS.get(pid)
        if not program:
            # A saved selection can disappear from a newer program index.
            unknown_programs.append(pid)
            continue
        result = engine.evaluate_program(program, available, credits)
        program_results.append(result)
        for code in result["used_courses"]:
            used_by.setdefault(code, []).append(result["name"] + (f" {result['degree']}" if result.get("degree") else ""))

    overlaps = {code: progs for code, progs in used_by.items() if len(progs) > 1}

    snapshot = CATALOG.snapshot()
    prereq = check_timing(plan.get("completed", []), plan.get("semesters", []), snapshot)
    edges = snapshot.dependency_edges(plan.get("completed", []), plan.get("semesters", []))
    # Reconcile term-order edges with the concurrency- and AND/OR-aware legacy check:
    # a backward edge is only a real violation if its target actually fails that check
    # (this clears false positives where a prereq is allowed to be taken concurrently).
    failed_codes = {c["code"] for c in prereq["checks"] if not c.get("ok")}
    for e in edges:
        if not e["satisfied"] and e["to"] not in failed_codes:
            e["satisfied"] = True

    completed_credits = sum(float(c.get("credits", 0) or 0) for c in plan.get("completed", []))
    planned_credits = sum(
        float(c.get("credits", 0) or 0) for sem in plan.get("semesters", []) for c in sem.get("courses", [])
    )
    targets = [p.get("total_credits") for p in program_results if p.get("total_credits")]
    degree_target = max(targets) if targets else 120

    return {
        "credits": {
            "completed": round(completed_credits, 1),
            "planned": round(planned_credits, 1),
            "total": round(completed_credits + planned_credits, 1),
            "degree_target": degree_target,
            "target_met": (completed_credits + planned_credits) >= degree_target,
        },
        "programs": program_results,
        "unknown_programs": unknown_programs,
        "loads": semester_loads(plan),
        "overlaps": overlaps,
        "edges": edges,
        "prerequisites": prereq,
        "feasible": bool(program_results)
        and not unknown_programs
        and all(p["satisfied"] for p in program_results)
        and prereq["ok"]
        and (completed_credits + planned_credits) >= degree_target,
    }


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    server_version = "BoilerDegreePlanner/1.0"

    def log_message(self, fmt, *args):  # quieter logs
        pass

    # -- helpers ----------------------------------------------------------
    def _json(self, payload, status=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0) or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def _serve_static(self, path: str):
        if path in ("", "/"):
            path = "/index.html"
        target = (STATIC_DIR / path.lstrip("/")).resolve()
        if not str(target).startswith(str(STATIC_DIR)) or not target.is_file():
            self.send_error(404, "Not found")
            return
        data = target.read_bytes()
        ctype = CONTENT_TYPES.get(target.suffix, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # -- routing ----------------------------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if not path.startswith("/api/"):
            return self._serve_static(path)

        if path == "/api/meta":
            return self._json(
                {
                    "catalog_courses": CATALOG.count(),
                    "catalog_term": CATALOG.term,
                    "subjects": CATALOG.subjects(),
                    "programs": len(PROGRAMS.list()),
                }
            )
        if path == "/api/programs":
            qs = parse_qs(parsed.query)
            ptype = qs.get("type", [None])[0]
            query = qs.get("q", [None])[0]
            limit = int(qs.get("limit", ["0"])[0]) or None
            return self._json({"programs": PROGRAMS.list(type=ptype, q=query, limit=limit)})
        m = re.match(r"^/api/programs/([^/]+)$", path)
        if m:
            program = PROGRAMS.get(unquote(m.group(1)))
            if not program:
                return self._json({"error": "program not found"}, 404)
            return self._json(program)
        if path == "/api/courses/search":
            q = parse_qs(parsed.query).get("q", [""])[0]
            return self._json({"results": CATALOG.search(q)})
        m = re.match(r"^/api/courses/(.+)$", path)
        if m:
            code = unquote(m.group(1))
            summary = CATALOG.summary(code)
            if summary:
                return self._json({"course": summary, "cached": True})
            result = CATALOG.ensure_course(code)
            return self._json(result, result.get("status", 200))
        return self._json({"error": "not found"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/audit":
            plan = self._read_json()
            try:
                return self._json(run_audit(plan))
            except Exception as exc:  # never 500 silently — report it
                return self._json({"error": f"audit failed: {exc}"}, 500)
        if path == "/api/courses/ensure":
            body = self._read_json()
            if (not isinstance(body, dict) or not isinstance(body.get("code"), str)
                    or len(body["code"]) > 24 or not isinstance(body.get("refresh", False), bool)):
                return self._json({"ok": False, "error": "Expected a course code and optional refresh flag."}, 400)
            result = CATALOG.ensure_course(body["code"], body.get("term"), refresh=body.get("refresh", False))
            return self._json(result, result.get("status", 200))
        if path == "/api/courses/ensure-batch":
            body = self._read_json()
            codes = body.get("codes") if isinstance(body, dict) else None
            if (not isinstance(codes, list) or len(codes) > 200
                    or any(not isinstance(c, str) or len(c) > 24 for c in codes)):
                return self._json({"error": "Expected at most 200 course codes."}, 400)
            return self._json(CATALOG.ensure_many(codes))
        if path == "/api/plan/preview-move":
            snapshot = CATALOG.snapshot()
            try:
                result = preview_moves(self._read_json(), lambda a, b: check_timing(a, b, snapshot))
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            record = snapshot.get(result["code"])
            result["source"] = catalog_data.source(record)
            result["catalog_term"] = result["source"].get("label") or snapshot.term
            return self._json(result)
        if path == "/api/plan/scaffold":
            body = self._read_json()
            try:
                result = scheduler.scaffold(
                    body.get("programs", []),
                    body.get("completed", []),
                    body.get("constraints", {}),
                    PROGRAMS,
                    CATALOG.credit_lookup(),
                )
                return self._json(result)
            except Exception as exc:  # never 500 silently
                return self._json({"error": f"scaffold failed: {exc}"}, 500)
        return self._json({"error": "not found"}, 404)


def main():
    import argparse
    import os

    # Host/port default from the environment so the same command works on a PaaS
    # (Render/Railway/Fly inject $PORT; the Dockerfile sets HOST=0.0.0.0). CLI flags win.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://{args.host}:{args.port}/"
    print("\n  BoilerPlanner")
    print(f"  Catalog: {CATALOG.count()} courses (term {CATALOG.term}) · {len(PROGRAMS.list())} programs")
    print(f"  Serving at {url}")
    print("  Press Ctrl+C to stop.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped.")
        server.shutdown()


if __name__ == "__main__":
    main()
