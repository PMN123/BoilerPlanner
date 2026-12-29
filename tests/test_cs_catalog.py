"""CS paths from the Spring 2027 Banner catalog, with a Fall 2026 archive cross-check.

See docs/compare-terms.md for Purdue sources and the scope of these examples.
Expected outcomes are independent of the planner's parser and dependency graph.
"""

import html
import itertools
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "webapp"))
from move_preview import preview_moves
from server import CATALOG, check_timing, run_audit
from catalog_data import ARCHIVE, load_catalog, read_catalog


def rows(codes):
    return [{"code": c, "uid": c, "credits": CATALOG.summary(c)["credits"] if CATALOG.get(c) else 3}
            for c in codes]


class CatalogTests(unittest.TestCase):
    def test_record_provenance(self):
        archive = read_catalog(ARCHIVE)["courses"]
        snapshot = load_catalog(cache=None)["courses"]
        for code in ("CS 18000", "CS 18200", "CS 24000", "CS 25000", "CS 25100", "CS 25200"):
            with self.subTest(code=code):
                latest = snapshot[code]
                self.assertEqual(latest["queried_term"], "202720")
                self.assertEqual(latest["term_label"], "Spring 2027")
                self.assertEqual(latest["source_kind"], "banner")
                self.assertIn("getPrerequisites?term=202720&subjectCode=CS&courseNumber=" + code[3:], latest["url"])
                self.assertEqual(set(re.findall(r"Minimum Grade of (\S+)", latest["prerequisites_text"].replace(")", " "))), {"C"})
                record = archive[code]
                self.assertEqual(str(record["queried_term"]), "202710")
                self.assertEqual(record["term_label"], "Fall 2026")
                self.assertEqual(record["status"], "ok")
                self.assertIn("selfservice.mypurdue.purdue.edu/", record["url"])
                # Do not rely solely on the scraper's extracted prerequisite list.
                raw = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", record["raw_html"])).split())
                self.assertIn("Prerequisites: " + " ".join(record["prerequisites_text"].split()), raw)
                self.assertIn("Minimum Grade of C", " ".join(record["prerequisites_text"].split()))

    def test_completed_credit_truth_tables(self):
        # Limit the two introductory courses to the standard CS / Calculus I path.
        rules = {
            "CS 18000": (["MA 16100"], all),
            "CS 18200": (["CS 18000", "MA 16100"], all),
            "CS 24000": (["CS 18000"], all),
            "CS 25000": (["CS 18200", "CS 24000"], all),
            "CS 25100": (["CS 18200", "CS 24000", "CS 24200", "STAT 24200"], lambda flags: flags[0] and any(flags[1:])),
            "CS 25200": (["CS 25000", "CS 25100"], all),
        }
        for code, (inputs, rule) in rules.items():
            for flags in itertools.product((False, True), repeat=len(inputs)):
                held = list(itertools.compress(inputs, flags))
                with self.subTest(course=code, held=held):
                    plan = {"completed": rows(held), "uid": code, "semesters": [
                        {"term": "Fall 2026", "courses": []},
                        {"term": "Spring 2027", "courses": rows([code])},
                    ]}
                    response = preview_moves(plan, check_timing)
                    audit = run_audit(plan)["prerequisites"]
                    self.assertEqual(audit["ok"], rule(flags))
                    for option in response["options"]:
                        self.assertEqual(option["check"]["ok"], rule(flags))
                        self.assertEqual(option["check"]["warnings"], [])
                    self.assertEqual(response["options"][1]["check"], audit["checks"][0])

    def test_simultaneous_does_not_mean_prior(self):
        for code, held, other, expected in [
            ("CS 18000", [], "MA 16100", True),
            ("CS 18200", ["MA 16100"], "CS 18000", False),
            ("CS 24000", [], "CS 18000", False),
            ("CS 25000", ["CS 18200"], "CS 24000", False),
            ("CS 25100", ["CS 18200"], "CS 24000", False),
            ("CS 25200", ["CS 25000"], "CS 25100", False),
        ]:
            with self.subTest(course=code):
                plan = {"uid": code, "completed": rows(held), "semesters": [
                    {"term": "Fall 2026", "courses": rows([other])},
                    {"term": "Spring 2027", "courses": rows([code])},
                ]}
                same, later = preview_moves(plan, check_timing)["options"]
                self.assertEqual(same["check"]["ok"], expected)
                self.assertTrue(later["check"]["ok"])

    def test_placement_assumption_does_not_leave_stale_failed_warnings(self):
        plan = {"uid": "MA 16500", "semesters": [{"term": "Fall 2026", "courses": rows(["MA 16500"])}]}
        audit = run_audit(plan)["prerequisites"]
        check = preview_moves(plan, check_timing)["options"][0]["check"]
        self.assertEqual(check, audit["checks"][0])
        self.assertEqual(check["status"], "placement_assumed")
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["warnings"], [])

    def test_attempts_in_distinct_terms_are_preserved(self):
        plan = {"uid": "CS 24000", "completed": rows(["CS 18000"]), "semesters": [
            {"term": "Fall 2026", "courses": rows(["CS 24000"])},
            {"term": "Spring 2027", "courses": [dict(rows(["CS 24000"])[0], uid="retry")]},
            {"term": "Fall 2027", "courses": []},
        ]}
        options = preview_moves(plan, check_timing)["options"]
        self.assertEqual([o["duplicate"] for o in options], [False, True, False])
