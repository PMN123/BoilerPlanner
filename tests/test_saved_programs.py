"""A saved degree choice can outlive its entry in the program index."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "webapp"))
from server import PROGRAMS, run_audit


class SavedProgramTests(unittest.TestCase):
    def audit(self, *ids):
        catalog = {
            "sample": {
                "id": "sample",
                "name": "Sample",
                "verified": True,
                "total_credits": 4,
                "requirements": [{"kind": "all_of", "courses": ["CS 18000"]}],
            },
            "index-only": {"id": "index-only", "name": "Index only", "requirements": []},
        }
        catalog["draft"] = {**catalog["sample"], "id": "draft", "name": "Draft", "verified": False}
        with patch.object(PROGRAMS, "get", side_effect=catalog.get):
            return run_audit({
                "programs": list(ids),
                "completed": [{"code": "CS 18000", "credits": 4}],
                "semesters": [],
            })

    def test_missing_choice_does_not_disappear_behind_a_satisfied_major(self):
        result = self.audit("sample", "retired-minor")
        self.assertTrue(result["credits"]["target_met"])
        self.assertTrue(result["programs"][0]["satisfied"])
        self.assertFalse(result["feasible"])
        self.assertEqual(result["unknown_programs"], ["retired-minor"])

    def test_no_selected_program_cannot_confirm_graduation(self):
        result = run_audit({"completed": [{"code": f"XX {n:05d}", "credits": 4} for n in range(30)]})
        self.assertTrue(result["credits"]["target_met"])
        self.assertFalse(result["feasible"])

    def test_index_only_program_is_known_but_has_no_requirements_to_check(self):
        result = self.audit("sample", "index-only")
        self.assertFalse(result["feasible"])
        self.assertEqual(result["unknown_programs"], [])
        programs = {p["id"]: p for p in result["programs"]}
        self.assertEqual(programs["index-only"]["requirements"], [])
        self.assertFalse(programs["index-only"]["verified"])

    def test_satisfying_a_draft_does_not_make_its_rules_verified(self):
        result = self.audit("sample", "draft")
        self.assertTrue(result["feasible"])
        self.assertEqual({p["id"]: p["verified"] for p in result["programs"]},
                         {"sample": True, "draft": False})

    def test_retired_program_is_reported_even_on_an_empty_board(self):
        result = self.audit("retired-major")
        self.assertFalse(result["feasible"])
        self.assertEqual(result["programs"], [])
        self.assertEqual(result["unknown_programs"], ["retired-major"])

    def test_all_programs_resolved_and_satisfied(self):
        self.assertTrue(self.audit("sample")["feasible"])
