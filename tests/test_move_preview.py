"""Synthetic board moves using the checked-in Purdue catalog, without fetching."""

import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "webapp"))
from catalog import Catalog, audit_prerequisites
from move_preview import preview_moves
from programs_store import ProgramStore
from scheduler import scaffold


def course(uid, code, credits=3):
    return {"uid": uid, "code": code, "credits": credits}


class MovePreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog()

    def audit(self, completed, semesters):
        return audit_prerequisites(self.catalog, completed, semesters)

    def setUp(self):
        self.fall = [course("c", "CS 24000")]
        self.spring = [course("arch", "CS 25000"), course("data", "CS 25100")]
        self.summer = [{"uid": "open", "slot": True, "credits": 3.5}, course("sys", "CS 25200", 4)]
        self.plan = {
            "uid": "c",
            "completed": [{"code": "CS 18000"}, {"code": "CS 18200"}],
            "semesters": [
                {"term": "Fall 2026", "courses": self.fall},
                {"term": "Spring 2027", "courses": self.spring},
                {"term": "Summer 2027", "courses": self.summer},
            ],
        }

    def test_moves_start_from_identical_board_and_count_slot_credits(self):
        before = deepcopy(self.plan)
        result = preview_moves(self.plan, self.audit)
        self.assertEqual(self.plan, before)
        self.assertEqual((result["uid"], result["code"], result["from_term"]), ("c", "CS 24000", "Fall 2026"))
        fall, spring, summer = result["options"]
        self.assertEqual([(o["credits"], o["cap"]) for o in result["options"]], [(3, 16), (9, 16), (10.5, 9)])
        self.assertEqual(fall["blocked"], [])
        for option in (spring, summer):
            self.assertTrue(option["check"]["ok"])
            self.assertEqual([b["uid"] for b in option["blocked"]], ["arch", "data"])
            for blocked in option["blocked"]:
                self.assertEqual(blocked["check"]["missing_best_alternative"], ["CS 24000"])

    def test_own_prerequisite_and_downstream_course_are_distinct(self):
        early, current, late = preview_moves(dict(self.plan, uid="arch", max_credits=7), self.audit)["options"]
        self.assertFalse(early["check"]["ok"])
        self.assertEqual(early["check"]["missing_best_alternative"], ["CS 24000"])
        self.assertTrue(current["check"]["ok"])
        self.assertTrue(late["check"]["ok"])
        self.assertEqual(late["cap"], 7)
        self.assertEqual([b["uid"] for b in late["blocked"]], ["sys"])

    def test_target_only_and_alternate_prerequisite(self):
        self.plan["completed"].append({"code": "STAT 24200"})
        audit = Mock(wraps=self.audit)
        option, = preview_moves(dict(self.plan, to_term="Summer 2027"), audit)["options"]
        self.assertEqual(audit.call_count, 2)
        self.assertEqual(option["term"], "Summer 2027")
        self.assertEqual([b["uid"] for b in option["blocked"]], ["arch"])

    def test_corrections_cite_original_failures_only(self):
        self.spring.append(self.fall.pop())
        self.fall.append(course("unknown", "CS 99999"))
        fixed, current, still_wrong = preview_moves(self.plan, self.audit)["options"]
        self.assertEqual([b["uid"] for b in fixed["resolved"]], ["arch", "data"])
        self.assertTrue(all(not b["check"]["ok"] for b in fixed["resolved"]))
        for option in (current, still_wrong):
            self.assertEqual(option["resolved"], [])
            self.assertEqual(option["blocked"], [])

    def test_worsening_an_existing_conflict_is_not_a_safe_move(self):
        self.plan["completed"] = [{"code": "CS 18000"}]  # both spring courses lack CS 18200
        same, = preview_moves(dict(self.plan, to_term="Spring 2027"), self.audit)["options"]
        self.assertEqual([b["uid"] for b in same["blocked"]], ["arch", "data"])
        for b in same["blocked"]:
            self.assertTrue(b["already_blocked"])
            self.assertEqual(b["check"]["missing_best_alternative"], ["CS 18200", "CS 24000"])

    def test_repeated_course_only_flags_newly_broken_attempt(self):
        self.fall.append(course("first", "CS 25000"))
        self.plan["completed"].append({"code": "STAT 24200"})
        spring, = preview_moves(dict(self.plan, to_term="Spring 2027"), self.audit)["options"]
        self.assertEqual([b["uid"] for b in spring["blocked"]], ["arch"])
        self.assertEqual(spring["blocked"][0]["check"]["term"], "Spring 2027")

    def test_empty_term_and_concurrency(self):
        self.plan["completed"] = []
        self.fall.clear()
        self.spring[:] = [course("math", "MA 16100"), course("c", "CS 18000")]
        early, same, later = preview_moves(self.plan, self.audit)["options"]
        self.assertFalse(early["check"]["ok"])
        self.assertTrue(same["check"]["ok"])
        self.assertTrue(later["check"]["ok"])

    def test_unknown_catalog_course_keeps_uncertainty(self):
        self.fall[0]["code"] = "CS 99999"
        for option in preview_moves(self.plan, self.audit)["options"]:
            self.assertFalse(option["check"]["ok"])
            self.assertEqual(option["check"]["status"], "missing_catalog")

    def test_first_coded_card_in_each_bundled_program(self):
        """Check scaffold compatibility without assuming any fixed program count."""
        store = ProgramStore()
        credits = self.catalog.credit_lookup()
        checked = 0
        for program in store.list():
            if not program.get("has_requirements"):
                continue
            with self.subTest(program=program["id"]):
                board = scaffold([program["id"]], [], {"use_summers": True}, store, credits)["semesters"]
                cards = [c for sem in board for c in sem["courses"]]
                for i, card in enumerate(cards):
                    card["uid"] = f"c{i}"
                moving = next((c for c in cards if c.get("code")), None)
                if not moving:  # A plan may consist exclusively of open slots.
                    continue
                before = deepcopy(board)
                result = preview_moves({"uid": moving["uid"], "semesters": board}, self.audit)
                self.assertEqual(board, before)
                for sem, option in zip(board, result["options"], strict=True):
                    self.assertEqual(option["check"]["code"], moving["code"])
                    self.assertEqual(option["check"]["term"], sem["term"])
                    self.assertEqual(option["term"], sem["term"])
                    load = sum(c["credits"] for c in sem["courses"])
                    if sem["term"] == result["from_term"]:
                        self.assertFalse(option["blocked"] or option["resolved"])
                    else:
                        load += moving["credits"]
                    self.assertAlmostEqual(option["credits"], load)
                    checked += 1
        self.assertGreater(checked, 0)

    def test_invalid_request_rejected_before_any_checks(self):
        sem = self.plan["semesters"][0]
        invalid = [
            None, [], {}, dict(self.plan, completed=[{}]), dict(self.plan, uid="open"),
            dict(self.plan, uid="absent"), dict(self.plan, to_term="Fall 2037"),
            dict(self.plan, semesters=[sem, sem]), dict(self.plan, semesters=[{}] * 31),
            dict(self.plan, semesters=[dict(sem, term=" ")]), dict(self.plan, max_credits=0),
            dict(self.plan, semesters=[dict(sem, courses=[course(str(n), "CS 24000") for n in range(201)])]),
        ]
        bad_fields = [
            {"code": None}, {"code": "PLACEHOLDER 12345"}, {"uid": "arch"},
            {"uid": []}, {"slot": True}, {"slot": "false"},
        ]
        for value in (None, True, "3", float("inf"), float("nan"), -1, 10**350):
            bad_fields.append({"credits": value})
            invalid.append(dict(self.plan, max_credits=value))
        for fields in bad_fields:
            board = deepcopy(self.plan)
            board["semesters"][0]["courses"][0].update(fields)
            invalid.append(board)
        audit = Mock()
        for n, plan in enumerate(invalid):
            with self.subTest(case=n), self.assertRaises(ValueError):
                preview_moves(plan, audit)
        audit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
