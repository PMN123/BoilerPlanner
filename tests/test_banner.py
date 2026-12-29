"""Offline integration tests. All upstream responses below are synthetic."""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "webapp"))
import catalog_data as data
import purdue_banner as banner
from audit_plan import CourseInstance, audit_restrictions, classification_value_matches
from catalog import Catalog
from move_preview import preview_moves
from server import check_timing

HAS_LIVE_DEPS = all(importlib.util.find_spec(name) for name in ("requests", "bs4"))
TERM = "202720"
LABEL = "Spring 2027"
CODE = "CS 25100"
ROW = {"subject": "CS", "courseNumber": "25100", "courseTitle": "Data Structures",
       "termEffective": "202710", "termEnd": "999999", "preRequisiteCheckMethodCde": "B"}
HEAD = ["And/Or", "", "Test", "Score", "Subject", "Course Number", "Level", "Grade", ""]
ROWS = [["", "", "", "", "CS-Computer Sciences", "18200", "Undergraduate", "C", ""],
        ["And", "(", "", "", "CS-Computer Sciences", "24000", "Undergraduate", "C", ""],
        ["Or", "", "", "", "CS-Computer Sciences", "24200", "Undergraduate", "C", ""],
        ["Or", "", "", "", "STAT-Statistics", "24200", "Undergraduate", "C", ")"]]


def table(rows, area=False):
    kind, headers = ("cappPreqTable", ["Area Prerequisites"]) if area else ("basePreqTable", HEAD)
    head = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<table class="{kind}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def fixture(rule=None, method="B"):
    panes = {
        "getPrerequisites": "<h3>Catalog Prerequisites</h3>" + (table(ROWS) if rule is None else rule),
        "getCorequisites": "<h3>Corequisites</h3>No corequisite course information available.",
        "getRestrictions": "No course restriction information is available.",
        "getCourseDescription": "Credit Hours: 3.00. An example course.",
    }
    return {"row": dict(ROW, preRequisiteCheckMethodCde=method), "code": CODE, "term": TERM,
            "panes": {p: f'<section aria-labelledby="{banner.PANES[p]}">{s}</section>' for p, s in panes.items()},
            "checked_at": "2026-12-29T07:30:00+00:00"}


@unittest.skipUnless(HAS_LIVE_DEPS, "HTTP adapter tests require requirements.txt")
class TransportTests(unittest.TestCase):
    def setUp(self):
        self.client = banner.Client(delay=0)

    def test_course_search_ignores_order_and_handles_winter_label(self):
        terms = [{"code": "202613", "description": "Winter 2025 (View Only)"},
                 {"code": TERM, "description": LABEL}, {"code": "202710", "description": "Fall 2026"}]
        with patch.object(self.client, "_json", return_value=terms) as get:
            self.assertEqual(max(self.client.terms()), TERM)
            self.assertEqual(get.call_args.args[1], "courseSearch/getTerms")
            for bad in [[], {}, [None], [{"code": TERM, "description": "Summer 2027"}]]:
                get.return_value = bad
                with self.assertRaises(banner.CatalogError):
                    self.client.terms()

    def test_active_course_must_come_from_complete_selected_term_search(self):
        selected = {"fwdURL": "/StudentRegistrationSsb/ssb/courseSearch/courseSearch"}
        first = {"success": True, "pathMode": "courseSearch", "totalCount": 2, "pageOffset": 0, "data": [ROW]}
        second = dict(first, pageOffset=1, data=[dict(ROW, courseNumber="25200")])
        with patch.object(self.client, "_json", side_effect=[selected, first, second]) as network:
            self.assertEqual(set(self.client.search(TERM, "CS")), {CODE, "CS 25200"})
            self.assertEqual(network.call_args_list[0].kwargs["data"], {"term": TERM})
            self.assertEqual(network.call_args_list[0].kwargs["method"], "POST")
            self.assertEqual(network.call_args.kwargs["params"]["pageOffset"], 1)
        for bad in [dict(second, data=[]), dict(second, pathMode="classSearch"),
                    dict(second, data=[ROW]), dict(second, pageOffset=0),
                    dict(second, data=[dict(ROW, subject="MA")]),
                    dict(second, data=[dict(ROW, termEffective="202730")])]:
            with patch.object(self.client, "_json", side_effect=[selected, first, bad]):
                with self.assertRaises(banner.CatalogError):
                    self.client.search(TERM, "CS")

    def test_public_panes_use_subject_code_and_fixed_origin(self):
        with patch.object(self.client, "_request", return_value=Mock(text="example")) as request:
            self.client.fetch(CODE, TERM, ROW)
            urls = [call.args[1] for call in request.call_args_list]
            self.assertEqual(len(urls), 4)
            for url in urls:
                self.assertTrue(url.startswith(banner.BASE + "courseSearchResults/"))
                self.assertTrue(url.endswith("?term=202720&subjectCode=CS&courseNumber=25100"))
            with self.assertRaises(banner.CatalogError):
                self.client.fetch("CS 25200", TERM, ROW)

    def test_errors_redirects_and_bad_json_fail_closed(self):
        import requests

        session = Mock()
        for status in [302, 403, 429, 500]:
            session.request.return_value.status_code = status
            with self.assertRaisesRegex(banner.CatalogError, str(status)):
                self.client._request(session, banner.SEARCH)
            self.assertFalse(session.request.call_args.kwargs["allow_redirects"])
        session.request.return_value.status_code = 200
        session.request.return_value.json.side_effect = ValueError("HTML")
        with self.assertRaises(banner.CatalogError):
            self.client._json(session, "courseSearch/getTerms")
        session.request.side_effect = requests.Timeout()
        with self.assertRaises(banner.CatalogError):
            self.client._request(session, banner.SEARCH)


@unittest.skipUnless(HAS_LIVE_DEPS, "HTML fixture tests require requirements.txt")
class ParserTests(unittest.TestCase):
    def test_nested_base_rule_grades_and_explicit_empty(self):
        record = banner.parse_record(fixture(), LABEL)
        self.assertEqual(record["prerequisites_text"].count("Minimum Grade of C"), 4)
        self.assertEqual(record["prerequisite_courses"], ["CS 18200", "CS 24000", "CS 24200", "STAT 24200"])
        self.assertEqual(record["credits"], {"min": 3, "max": 3})
        self.assertNotIn("raw_html", record)
        self.assertNotIn("panes", record)
        empty = banner.parse_record(fixture("No prerequisite information available."), LABEL)
        self.assertEqual(empty["rule_format"], "none")
        self.assertIsNone(empty["prerequisites_text"])

    def test_partial_or_wrong_responses_are_never_an_empty_rule(self):
        for key in banner.PANES:
            raw = fixture()
            for bad in ["<html>Link is no longer active</html>", "<form>Login</form>",
                        raw["panes"][key].rsplit("</section>", 1)[0],
                        raw["panes"][key].replace(banner.PANES[key], "other")]:
                payload = deepcopy(raw)
                payload["panes"][key] = bad
                with self.subTest(pane=key), self.assertRaises(banner.CatalogError):
                    banner.parse_record(payload, LABEL)
        raw = fixture()
        html = raw["panes"]["getPrerequisites"]
        raw["panes"]["getPrerequisites"] = html[:html.index("</tr>", html.index("<tbody>")) + 5]
        with self.assertRaises(banner.CatalogError):
            banner.parse_record(raw, LABEL)
        for invalid in [table([]), table(ROWS[:-1]), table(ROWS).replace("Score", "Rank"),
                        table(ROWS).replace("And</td>", "Xor</td>"), table(ROWS).replace("</tr>", "", 1),
                        table(ROWS).replace(">C</td>", "></td>"), "No data", "<table></table>"]:
            with self.assertRaises(banner.CatalogError):
                banner.parse_record(fixture(invalid), LABEL)

    def test_wrong_course_term_or_method_never_publishes(self):
        for fields in [dict(subject="MA"), dict(courseNumber="25200"), dict(courseTitle=" "),
                       dict(termEffective="0", termEnd="zzz"), dict(termEnd="202710"),
                       dict(preRequisiteCheckMethodCde="X"), dict(preRequisiteCheckMethodCde="C")]:
            raw = fixture()
            raw["row"].update(fields)
            with self.assertRaises(banner.CatalogError):
                banner.parse_record(raw, LABEL)

    def test_unknown_exam_cannot_be_silently_assumed(self):
        unknown = [["", "", "Admission examination", "450", "", "", "", "", ""]]
        with self.assertRaises(banner.CatalogError):
            banner.parse_record(fixture(table(unknown)), LABEL)

    def test_program_codes_can_contain_hyphens(self):
        raw = fixture()
        raw["panes"]["getRestrictions"] = (
            '<section aria-labelledby="restrictions">'
            '<span class="status-bold">Must be enrolled in one of the following Programs:</span>'
            '<span class="detail-popup-indentation">Computer Science-BS (COMPSCI-BS)</span></section>'
        )
        self.assertEqual(banner.parse_record(raw, LABEL)["restrictions_text"].splitlines()[-1], "Computer Science-BS")

    def test_only_identical_archived_rule_can_supply_concurrency(self):
        old = banner.parse_record(fixture(), LABEL)
        old.update(term_label="Fall 2026", queried_term="202710")
        old["prerequisites_text"] = old["prerequisites_text"].replace(
            "Minimum Grade of C", "Minimum Grade of C [may be taken concurrently]", 1
        )
        rec = banner.parse_record(fixture(), LABEL, old)
        self.assertEqual(rec["concurrent_from"], "Fall 2026")
        self.assertIn("Fall 2026", data.source(rec)["notes"][0])
        changed = fixture(table(ROWS).replace(">C</td>", ">B</td>", 1))
        rec = banner.parse_record(changed, LABEL, old)
        self.assertNotIn("concurrent_from", rec)
        self.assertNotIn("concurrently", rec["prerequisites_text"])

    def test_area_rules_and_unknown_conditions(self):
        cells = [["Prerequisites:CS 25100 Requisites"], ["General Requirements:"],
                 ["( Student Attributes: Graduate Standing May not be taken concurrently."],
                 [") or (Rule: 1: two options for a total of 1 conditions )"
                  "MA-Mathematics 26500 Minimum Grade of B May not be taken concurrently. "
                  "MA-Mathematics 35100 Minimum Grade of B May be taken concurrently. End of Rule 1"]]
        html = table(cells, area=True)
        rec = banner.parse_record(fixture(html, "C"), LABEL)
        self.assertEqual(rec["prerequisite_courses"], ["MA 26500", "MA 35100"])
        self.assertIn("Student Attribute: GR", rec["prerequisites_text"])
        self.assertIn("May be taken concurrently", rec["prerequisites_text"])
        for invalid in (html.replace("1 conditions", "2 conditions"), html.replace("Rule 1", "Rule 2"),
                        html.replace("Graduate Standing", "Other Status")):
            with self.assertRaises(banner.CatalogError):
                banner.parse_record(fixture(invalid, "C"), LABEL)


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "seed.json"
        self.client = Mock()
        self.client.terms.return_value = {"202710": "Fall 2026", TERM: LABEL}
        self.client.search.return_value = {CODE: ROW}
        self.client.fetch.return_value = fixture()
        self.record = data.load_catalog(cache=None)["courses"][CODE]
        self.previous = dict(self.record, queried_term="202710", term_label="Fall 2026",
                             checked_at="2026-06-21T10:00:00+00:00")
        data.atomic_write(self.path, {"term": "202710", "courses": {CODE: self.previous}})
        self.catalog = Catalog(self.path, client=self.client)
        self.before = self.path.read_bytes()

    def test_bad_code_or_term_never_hits_upstream(self):
        self.assertTrue(self.catalog.ensure_course("cs251")["cached"])
        self.assertEqual(banner.lookup_code("ma-262"), "MA 26200")
        self.assertEqual(banner.lookup_code("ENGL 1XUWC"), "ENGL 1XUWC")
        for code, term in [("", None), ("../extra", None), ("CS 25100?other=1", None),
                           ("No subject", None), (CODE, 202720), (CODE, "202799")]:
            result = self.catalog.ensure_course(code, term, refresh=True)
            self.assertEqual(result["status"], 400)
        self.client.terms.assert_not_called()

    def test_invalid_cache_row_cannot_replace_verified_bundle_or_block_future_refresh(self):
        for bad in [dict(rule_format=[]), dict(status="error", queried_term="zzz"),
                    dict(effective_term="999999"), dict(credits={"max": "3"}), dict(checked_at="bad"),
                    dict(prerequisites_text=None), dict(term_label="Summer 2027")]:
            with self.subTest(bad=bad):
                data.atomic_write(self.catalog.cache, {"courses": {CODE: dict(self.record, **bad)}})
                self.catalog.load()
                self.assertEqual(self.catalog.get(CODE)["queried_term"], "202710")
        with patch.object(banner, "parse_record", return_value=self.record):
            self.assertTrue(self.catalog.ensure_course(CODE, refresh=True)["ok"])
            self.assertEqual(self.catalog.term, TERM)

    def test_unreadable_cache_or_write_failure_does_not_displace_previous_rule(self):
        self.catalog.cache.parent.mkdir()
        self.catalog.cache.write_text("{damaged")
        self.catalog.load()
        with patch.object(banner, "parse_record", return_value=self.record):
            self.assertEqual(self.catalog.ensure_course(CODE, refresh=True)["status"], 503)
            self.assertEqual(self.catalog.cache.read_text(), "{damaged")
            self.catalog.cache.unlink()
            with patch("catalog_data.os.replace", side_effect=OSError("disk")):
                self.assertEqual(self.catalog.ensure_course(CODE, refresh=True)["status"], 503)
        self.assertEqual(self.catalog.get(CODE), self.previous)
        self.assertEqual(list(self.catalog.cache.parent.iterdir()), [])

    def test_only_valid_cache_hits_and_no_downgrade(self):
        self.assertTrue(self.catalog.ensure_course(CODE)["cached"])
        self.client.terms.assert_not_called()
        snapshot = self.catalog.snapshot()
        with patch.object(banner, "parse_record", return_value=self.record):
            result = self.catalog.ensure_course(CODE, term="latest", refresh=True)
        self.assertTrue(result["ok"])
        self.assertFalse(result["cached"])
        self.assertEqual(result["course"]["source"]["label"], LABEL)
        self.assertEqual(snapshot.term, "202710")
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertEqual(Catalog(self.path).term, TERM)
        previous = self.catalog.cache.read_bytes()
        self.client.terms.return_value = {"202710": "Fall 2026"}
        self.assertFalse(self.catalog.ensure_course(CODE, refresh=True)["ok"])
        self.assertEqual(self.catalog.cache.read_bytes(), previous)

    def test_inactive_or_unavailable_keeps_valid_rule_and_never_fetches_detail(self):
        self.client.search.return_value = {}
        self.assertEqual(self.catalog.ensure_course(CODE, refresh=True)["status"], 404)
        self.client.fetch.assert_not_called()
        self.client.terms.side_effect = banner.CatalogError("HTTP 429")
        result = self.catalog.ensure_many([CODE, "CS 88888", "CS 99999", "CS 99999"])
        self.assertEqual(result, {"added": [], "failed": ["CS 88888", "CS 99999"], "already_cached": 1})
        self.assertEqual(self.client.terms.call_count, 2)
        self.assertEqual(self.catalog.get(CODE), self.previous)
        self.assertFalse(self.catalog.cache.exists())

    def test_archived_errors_do_not_count_as_courses(self):
        data.atomic_write(self.path, {"courses": {CODE: {"code": CODE, "status": "not_found"}}})
        self.catalog.load()
        self.assertEqual(self.catalog.count(), 0)
        self.assertIsNone(self.catalog.summary(CODE))
        self.assertEqual(self.catalog.search("CS"), [])
        with patch.object(banner, "parse_record", return_value=self.record):
            self.assertEqual(self.catalog.ensure_many([CODE])["added"], [CODE])
        self.assertEqual(self.catalog.count(), 1)

    @unittest.skipUnless(HAS_LIVE_DEPS, "HTML fixture test requires requirements.txt")
    def test_full_recheck_with_truncated_followup(self):
        self.assertTrue(self.catalog.ensure_course(CODE, refresh=True)["ok"])
        good = self.catalog.cache.read_bytes()
        bad = fixture()
        bad["panes"]["getPrerequisites"] = bad["panes"]["getPrerequisites"].split("</tr>")[0]
        self.client.fetch.return_value = bad
        self.assertEqual(self.catalog.ensure_course(CODE, refresh=True)["status"], 502)
        self.assertEqual(self.catalog.cache.read_bytes(), good)
        self.assertEqual(self.catalog.get(CODE)["prerequisite_courses"], self.record["prerequisite_courses"])


class SpringRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.catalog = Catalog(cache=Path(tmp.name) / "empty.json")

    def check(self, target, held=(), same=()):
        rows = lambda codes: [{"code": code, "credits": 3} for code in codes]
        sem = [{"term": LABEL, "courses": rows([target, *same])}]
        return check_timing(rows(held), sem, self.catalog)["checks"][0]

    def test_entire_verified_snapshot(self):
        verified = self.catalog.courses
        old = data.read_catalog(data.ARCHIVE)["courses"]
        previously_active = {c for c, r in old.items() if r["status"] == "ok"}
        self.assertEqual(set(verified), previously_active | {"CS 19300", "CS 24200", "CS 25300", "STAT 24200"})
        self.assertEqual(len(verified), 143)
        self.assertEqual(sum(r["rule_format"] == "none" for r in verified.values()), 42)
        self.assertEqual(sum(bool(r.get("concurrent_from")) for r in verified.values()), 13)
        for code, record in verified.items():
            with self.subTest(code=code):
                self.assertTrue(data.usable(record, code))
                self.assertEqual(record["queried_term"], TERM)
                self.assertNotIn("raw_html", record)
                self.assertNotIn("raw_text", record)
                empty = self.check(code)
                self.assertEqual(empty.get("warnings"), [])
                if record["rule_format"] == "none":
                    self.assertEqual(empty["status"], "no_prerequisites")
                else:
                    self.assertTrue(empty["expression"])
                    self.assertIn(empty["status"], ("unsatisfied", "placement_assumed"))
                    self.assertTrue(self.check(code, record["prerequisite_courses"])["satisfied"])
        self.assertIsNone(self.catalog.get("MGMT 30400"))
        self.assertFalse(self.check("MGMT 30400")["ok"])

    def test_cs_area_groups_and_heading_is_not_a_course_requirement(self):
        self.assertFalse(self.check("CS 18200", ["CS 17600"])["ok"])
        self.assertFalse(self.check("CS 18200", ["MA 16500"])["ok"])
        self.assertTrue(self.check("CS 18200", ["CS 17600", "MA 16500"])["ok"])
        self.assertTrue(self.check("CS 51400", ["CS 31400"])["ok"])
        self.assertNotIn("MA 51400", self.check("CS 51400")["expression"])
        self.assertTrue(self.check("CS 51500", ["MA 51100", "CS 31400"])["ok"])
        self.assertFalse(self.check("CS 51500", ["MA 51100"])["ok"])

    def test_changed_statistics_alternatives_and_explicit_timing(self):
        self.assertTrue(self.check("STAT 51200", ["STAT 30300"])["ok"])
        self.assertEqual(self.check("STAT 51600", same=["MA 26100"])["status"], "ok")
        self.assertEqual(self.check("CS 18000", same=["MA 16100"])["status"], "timing_assumed")
        self.assertEqual(self.check("CS 18000", ["MA 16500"], same=["MA 16100"])["status"], "ok")
        self.assertFalse(self.check("STAT 51600", ["MA 27101"])["ok"])
        self.assertNotIn("student attribute", self.check("STAT 51700")["expression"])
        self.assertTrue(self.check("STAT 51700", ["STAT 51900"])["ok"])

    def test_current_program_class_and_cohort_blocks(self):
        def restrictions(code, credits=0, **profile):
            held = [CourseInstance("ZZ 10000", "", credits, "Prior", "Completed", {})]
            target = CourseInstance(code, "", 3, LABEL, "Planned", {})
            return audit_restrictions(self.catalog._data, held, [target], {"student_profile": profile})["checks"][0]

        self.assertTrue(restrictions("CS 35400", programs=["Computer Science-BS"])["ok"])
        self.assertFalse(restrictions("CS 17700", programs=["Computer Science-BS"])["ok"])
        self.assertFalse(restrictions("STAT 51600", 0)["ok"])
        self.assertFalse(restrictions("STAT 51600", 59.5)["ok"])
        self.assertTrue(restrictions("STAT 51600", 60)["ok"])
        self.assertFalse(restrictions("CS 52000", 15, majors=["Computer Science"])["ok"])
        self.assertTrue(restrictions("CS 52000", 75, majors=["Computer Science"])["ok"])
        self.assertTrue(restrictions("TDM 10100", cohorts=["Data Mine Corporate Partners"])["ok"])
        self.assertFalse(restrictions("TDM 10100")["ok"])
        self.assertFalse(classification_value_matches("Senior 105+ hours", 104.5))
        self.assertTrue(classification_value_matches("Senior 105+ hours", 105))

    def test_new_assumptions_are_visible_on_downstream_courses(self):
        for dest, expected in [(1, "timing_assumed"), (2, "placement_assumed")]:
            target = "CS 18000" if dest == 1 else "PHYS 17200"
            plan = {"uid": "math", "completed": [{"code": "MA 15900"}], "semesters": [
                {"term": "A", "courses": [{"code": "MA 16500", "uid": "math", "credits": 4}]},
                {"term": "B", "courses": [{"code": target, "uid": "target", "credits": 3}]},
                {"term": "C", "courses": []},
            ]}
            options = preview_moves(plan, lambda held, sem: check_timing(held, sem, self.catalog))["options"]
            self.assertFalse(options[0]["review"])
            self.assertEqual(options[dest]["review"][0]["check"]["status"], expected)
            self.assertFalse(options[dest]["resolved"])

    def test_placement_fallback_does_not_depend_on_operand_order(self):
        for code in ("CHM 11500", "CHM 12500", "MA 16100", "MA 16500", "PHYS 17200"):
            self.assertEqual(self.check(code)["status"], "placement_assumed")
            self.assertFalse(self.check(code)["satisfied"])
        self.assertEqual(self.check("PHYS 17200", ["MA 16500"])["status"], "ok")

    def test_finance_codes_match_current_table(self):
        self.assertFalse(self.check("FIN 41300")["ok"])
        self.assertTrue(self.check("FIN 41300", ["FIN 31000"])["ok"])
        self.assertFalse(self.check("FIN 41601")["ok"])
        self.assertTrue(self.check("FIN 41601", ["FIN 41300"])["ok"])
        self.assertFalse(self.check("FIN 41500", ["FIN 31100"])["ok"])
        self.assertTrue(self.check("FIN 41500", ["FIN 31000"])["ok"])

    def test_tests_are_not_course_codes_and_transfer_operands_are_preserved(self):
        self.assertTrue(self.check("ENGL 42000", ["ENGL 1XUWC"])["ok"])
        self.assertTrue(self.check("ENGL 42000", ["ENG W1310"])["ok"])
        calc = self.check("MA 16100", ["MATH 00670"])
        self.assertEqual(calc["status"], "placement_assumed")
        self.assertFalse(calc["satisfied"])
        self.assertIn("SATR Math 670", calc["expression"])
        self.assertIn("ALEKS Math Assessment 085", calc["expression"])
        self.assertEqual(self.catalog.get("MA 16100")["prerequisite_courses"], ["MA 15800", "MA 15900"])
        self.assertEqual(self.check("MA 16100", ["MA 15800"])["status"], "ok")

    def test_mixed_unparenthesized_conditions_preserve_uncertainty(self):
        for code, held in [("CS 35500", ["CS 25100"]), ("CS 33400", ["MA 26500", "CS 24000"]),
                           ("CS 42200", ["CS 35400"])]:
            with self.subTest(code=code):
                check = self.check(code, held)
                self.assertEqual(check["status"], "ambiguous")
                self.assertFalse(check["ok"])
                self.assertFalse(check["missing_best_alternative"])
        self.assertTrue(self.check("CS 35500", ["CS 25100", "MA 26500"])["ok"])


@unittest.skipUnless(importlib.util.find_spec("yaml"), "Variant CLI requires PyYAML")
class VariantTests(unittest.TestCase):
    def test_generator_and_balancer_honor_selected_prerequisite_path(self):
        from generate_plan_variants import balance_semesters, prerequisite_path, schedule_named_courses

        catalog = data.load_catalog(cache=None)
        held = {"CS 18000", "MA 16100"}
        self.assertCountEqual(prerequisite_path("CS 18200", held, catalog), held)
        self.assertIsNone(prerequisite_path("FIN 41300", held, catalog))
        self.assertEqual(prerequisite_path("FIN 41300", held | {"FIN 31000"}, catalog), ["FIN 31000"])
        raw = schedule_named_courses(["FIN 41300", "FIN 30400", "CS 18200", "CS 24000", CODE],
                                     catalog, held, 16)
        for semesters in [raw, balance_semesters(raw, held, 16, catalog)]:
            when = {c["code"]: i for i, s in enumerate(semesters) for c in s["courses"]}
            self.assertLess(when["FIN 30400"], when["FIN 41300"])
            self.assertLess(when["CS 18200"], when[CODE])
            self.assertLess(when["CS 24000"], when[CODE])
        with self.assertRaises(RuntimeError):
            schedule_named_courses(["CS 99999"], catalog, held, 16)
