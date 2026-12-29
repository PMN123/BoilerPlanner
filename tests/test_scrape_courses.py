"""Exercise the CLI with a synthetic Banner service and real temporary files."""

import io
import json
import runpy
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

import scrape_courses as cli


def record(raw, label, archive):
    return {"code": raw["code"], "queried_term": raw["term"], "term_label": label,
            "title": "Sample", "status": "ok", "source_kind": "banner",
            "credits": {"min": 3, "max": 3}, "effective_term": raw["term"],
            "prerequisites_text": None, "rule_format": "none",
            "checked_at": "2026-12-01T00:00:00+00:00"}


class ScrapeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.output = self.root / "cache" / "banner.json"
        self.seed = self.root / "seed.json"
        codes = ["CS 18000", "CS 24000", "CS 25100", "CS 25200", "MA 16100"]
        self.seed.write_text(json.dumps({"term": "202710", "courses": {
            c: {"code": c, "status": "ok", "queried_term": "202710", "title": "Seed"} for c in codes
        }}))
        self.rows = {c: {"subject": c.split()[0], "courseNumber": c.split()[1]} for c in codes}
        self.client = Mock()
        self.client.terms.return_value = {"202710": "Fall 2026", "202720": "Spring 2027"}
        self.client.search.return_value = self.rows
        self.client.fetch.side_effect = lambda c, t, row: {"code": c, "term": t, "panes": {"raw": "<html>"}}
        self.factory = Mock(return_value=self.client)
        self.parse = Mock(side_effect=record)

    def run_cli(self, *args, status=0):
        out = io.StringIO()
        with (patch.object(cli.banner, "Client", self.factory),
              patch.object(cli.banner, "parse_record", self.parse),
              patch.object(cli, "ARCHIVE", self.seed), patch.object(cli, "BUNDLE", self.root / "rules.json"),
              redirect_stdout(out), redirect_stderr(out)):
            result = cli.main(["--cache-dir", str(self.output.parent), *args])
        self.assertEqual(result, status, out.getvalue())
        return out.getvalue()

    def test_program_scraper_compatibility(self):
        self.assertEqual(cli.normalize_code(" cs-25100 "), "CS 25100")
        self.assertEqual(cli.extract_course_codes("CS\n25100 and MA 16100, CS 25100"), ["CS 25100", "MA 16100"])
        self.assertEqual(cli.extract_course_codes(None), [])

    def test_check_reports_rule_drift_without_saving_or_using_local_cache(self):
        original = record({"code": "CS 25100", "term": "202720"}, "Spring 2027", None)
        bundle = cli.make_bundle({"CS 25100": original}, "202720", "Spring 2027")
        bundle["courses"]["CS 25100"]["checked_at"] = "2026-06-01T00:00:00+00:00"
        path = self.root / "rules.json"
        cli.atomic_write(path, bundle)
        self.assertIn("1 matched, 0 different", self.run_cli("--check"))
        self.assertFalse(self.output.exists())
        self.parse.side_effect = [dict(original, prerequisites_text="CS 18000", rule_format="base")]
        self.assertIn("1 different", self.run_cli("--check", status=1))
        self.assertFalse(self.output.exists())
        self.assertEqual(json.loads(path.read_text()), bundle)

    def test_default_seed_latest_term_batches_by_subject(self):
        before = self.seed.read_bytes()
        self.run_cli("--timeout", "8", "--delay", "0.4")
        self.factory.assert_called_once_with(timeout=8, delay=0.4)
        self.assertEqual(self.client.search.call_args_list,
                         [call("202720", "CS", None), call("202720", "MA", "16100")])
        result = json.loads(self.output.read_text())
        self.assertEqual(result["term"], "202720")
        self.assertEqual(set(result["courses"]), set(self.rows))
        self.assertEqual(self.parse.call_args.args[2]["title"], "Seed")
        self.assertNotIn("<html>", self.output.read_text())
        self.assertEqual(before, self.seed.read_bytes())

    def test_csv_and_repeatable_course_filter(self):
        csv = self.root / "codes.csv"
        csv.write_text("\ufeffsubject,number,notes\ncs,25100,ignore me\nCS,24000,\n")
        target = self.root / "somewhere.json"
        self.run_cli("--input", str(csv), "--course", "CS-25100", "--course", "cs25200",
                     "--term", "202710", "--output", str(target))
        self.client.search.assert_called_once_with("202710", "CS", None)
        self.assertEqual(self.client.fetch.call_count, 3)
        self.assertEqual(set(json.loads(target.read_text())["courses"]), {"CS 24000", "CS 25100", "CS 25200"})
        self.assertFalse(self.output.exists())

    def test_cache_refresh_advance_and_no_downgrade(self):
        options = ("--course", "CS 25100")
        self.run_cli(*options, "--term", "202710")
        self.run_cli(*options, "--term", "202710")
        self.client.terms.assert_called_once()
        self.assertEqual(self.client.fetch.call_count, 1)
        self.run_cli(*options)
        self.run_cli(*options, "--refresh")
        self.assertEqual(self.client.fetch.call_count, 3)
        before = self.output.read_bytes()
        self.run_cli(*options, "--term", "202710", "--refresh", status=1)
        self.assertEqual(self.client.fetch.call_count, 3)
        self.assertEqual(self.output.read_bytes(), before)

    def test_no_merge_requires_complete_success(self):
        self.run_cli()
        before = self.output.read_bytes()
        del self.rows["CS 25100"]
        self.run_cli("--no-merge", "--refresh", "--course", "CS 25100", "--course", "CS 18000", status=1)
        self.assertEqual(self.output.read_bytes(), before)
        self.run_cli("--no-merge", "--course", "CS 18000")
        self.assertEqual(list(json.loads(self.output.read_text())["courses"]), ["CS 18000"])

    def test_retain_valid_record_on_bad_refresh_and_merge_good_results(self):
        self.run_cli("--term", "202710", "--course", "CS 18000")
        self.parse.side_effect = [cli.banner.CatalogError("bad pane"), record(
            {"code": "CS 24000", "term": "202720"}, "Spring 2027", None)]
        self.run_cli("--course", "CS 18000", "--course", "CS 24000", status=1)
        courses = json.loads(self.output.read_text())["courses"]
        self.assertEqual(courses["CS 18000"]["queried_term"], "202710")
        self.assertEqual(courses["CS 24000"]["queried_term"], "202720")

    def test_stop_on_rate_limit_or_repeated_errors(self):
        self.client.search.side_effect = cli.banner.CatalogError("HTTP 429.")
        self.run_cli(status=1)
        self.client.search.assert_called_once()
        self.client.search.side_effect = None
        self.client.fetch.side_effect = cli.banner.CatalogError("offline")
        self.run_cli(status=1)
        self.assertEqual(self.client.fetch.call_count, 3)
        self.assertFalse(self.output.exists())

    def test_reject_invalid_existing_output_and_archive_target(self):
        self.output.parent.mkdir()
        for text in ("{bad", '{"courses": []}', '{"courses":{"CS 25100":{}}}'):
            self.output.write_text(text)
            self.run_cli("--no-merge", status=1)
            self.assertEqual(self.output.read_text(), text)
        self.run_cli("--output", str(self.seed), status=1)
        self.client.terms.assert_not_called()

    def test_invalid_csv_timeouts_and_unlisted_term(self):
        csv = self.root / "bad.csv"
        for text in ("code\nCS 25100", "subject,number\n", "subject,number\nCS,\n"):
            csv.write_text(text)
            self.run_cli("--input", str(csv), status=1)
        for flag, value in [("--timeout", "0"), ("--delay", "nan"), ("--term", "202810"), ("--course", "not-a-course")]:
            self.run_cli(flag, value, status=1)
        self.client.search.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_bad_or_older_record_cannot_replace_success(self):
        self.run_cli("--course", "CS 18000")
        before = self.output.read_bytes()
        previous = json.loads(before)["courses"]["CS 18000"]
        for changes in ({"queried_term": "202710"}, {"checked_at": "2026-01-01T00:00:00+00:00"},
                        {"code": "MA 16100"}, {"status": "error"}, {"rule_format": "base"},
                        {"raw_html": "<html>"}, {"rule_format": []}):
            self.parse.side_effect = [dict(previous, **changes)]
            self.run_cli("--course", "CS 18000", "--refresh", status=1)
            self.assertEqual(self.output.read_bytes(), before)

    def test_detect_concurrent_write_during_fetch(self):
        def update_overlay(raw, label, archive):
            cli.atomic_write(self.output, {"courses": {}, "marker": 1})
            return record(raw, label, archive)

        self.parse.side_effect = update_overlay
        self.run_cli("--course", "CS 18000", status=1)
        self.assertEqual(json.loads(self.output.read_text()), {"courses": {}, "marker": 1})

    def test_cli_entry_point_offline_cache_and_latest_outage(self):
        self.run_cli("--course", "CS 18000")
        before = self.output.read_bytes()
        self.client.terms.side_effect = cli.banner.CatalogError("unreachable")
        self.run_cli("--course", "CS 18000", status=1)
        argv = [cli.__file__, "--course", "CS 18000", "--term", "202720", "--output", str(self.output)]
        with (patch.object(sys, "argv", argv), patch("catalog_data.ARCHIVE", self.seed),
              patch.object(cli.banner, "Client", self.factory), redirect_stdout(io.StringIO()) as out,
              self.assertRaises(SystemExit) as exit_code):
            runpy.run_path(cli.__file__, run_name="__main__")
        self.assertEqual(exit_code.exception.code, 0)
        self.assertIn("1 cached", out.getvalue())
        self.assertEqual(before, self.output.read_bytes())
