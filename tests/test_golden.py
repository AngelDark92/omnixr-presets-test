"""Run the golden cases of tests/golden against tools/validate.py (SPEC.md section 12).

    python -I -m unittest discover -s tests -p "test_golden.py"

Each ok case must produce no finding. Each reject case must produce findings whose
first code is the case's code. A disagreement is reported; the case is not edited
to match the validator.
"""

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "golden"
TOOLS = HERE.parent / "tools"

KINDS = ("source", "preset", "bundle", "scores", "repo")

# Reason codes a validator can report (SPEC.md section 10). The app.* codes are
# reserved for consuming apps and never produced by the template tools; the vote
# exclusions of 9.2 are aggregator report reasons and are not checked here.
CODES = (
    "json.too_large",
    "json.invalid_utf8",
    "json.bom",
    "json.invalid_syntax",
    "json.non_finite_number",
    "json.duplicate_key",
    "json.too_deep",
    "json.number_form",
    "json.number_range",
    "json.root_not_object",
    "field.missing",
    "field.unknown",
    "field.type",
    "field.length",
    "field.range",
    "field.pattern",
    "field.enum",
    "field.control_character",
    "field.duplicate_item",
    "source.unsupported_format_version",
    "preset.codec_transport_conflict",
    "preset.version_bounds_conflict",
    "preset.too_many_settings",
    "preset.settings_metadata_missing",
    "preset.settings_metadata_conflict",
    "preset.id_filename_mismatch",
    "preset.headset_dir_mismatch",
    "preset.duplicate_id",
    "settings.path_empty",
    "settings.path_too_deep",
    "settings.path_segment_invalid",
    "settings.duplicate_path",
    "settings.overlapping_path",
    "settings.path_denied",
    "settings.path_retired",
    "settings.path_covers_denied",
    "revision.new_not_one",
    "revision.same_revision_changed",
    "revision.decreased",
    "revision.skipped",
    "revision.no_content_change",
    "repo.source_missing",
    "repo.unexpected_file",
    "repo.symlink",
    "repo.too_many_presets",
    "bundle.unsupported_format_version",
    "bundle.too_many_presets",
    "bundle.not_sorted",
    "bundle.not_canonical",
    "scores.unsupported_format_version",
    "scores.histogram_inconsistent",
    "scores.not_sorted",
    "scores.catalog_hash_mismatch",
    "scores.entry_mismatch",
)

INDEX = None
validate = None

# Cases tests/make_golden.py cannot produce on every host. Listed so a gap is
# visible instead of silently dropped.
UNCOVERED = {
    "repo.symlink": "creating a symbolic link needs a privilege the generator's host may not have",
}


def setUpModule():
    global INDEX, validate
    sys.path.insert(0, str(TOOLS))
    import validate as module

    validate = module
    INDEX = json.loads((GOLDEN / "index.json").read_text(encoding="utf-8"))


def describe(finding):
    return "%s: %s: %s%s" % (
        getattr(finding, "file", "?"),
        getattr(finding, "code", "?"),
        getattr(finding, "detail", ""),
        (" at " + finding.where) if getattr(finding, "where", None) else "",
    )


def run_case(case):
    kind = case["kind"]
    if kind == "repo":
        base = GOLDEN / case["base"] if "base" in case else None
        return validate.check_repo(root=GOLDEN / case["file"], base_root=base)

    data = (GOLDEN / case["file"]).read_bytes()
    if kind == "scores":
        catalog = (GOLDEN / case["catalog"]).read_bytes() if "catalog" in case else None
        return validate.check_scores(data, catalog=catalog)
    if kind == "source":
        return validate.check_source(data)
    if kind == "preset":
        return validate.check_preset(data)
    if kind == "bundle":
        return validate.check_bundle(data)
    raise AssertionError("unknown case kind %r" % (kind,))


class GoldenIndexTest(unittest.TestCase):
    def test_index_format(self):
        self.assertEqual(1, INDEX["format_version"])
        cases = INDEX["cases"]
        self.assertIsInstance(cases, list)
        self.assertGreater(len(cases), 0)
        self.assertEqual(len(cases), len({case["id"] for case in cases}), "duplicate case id")

        for case in cases:
            self.assertIn(case["kind"], KINDS)
            self.assertIn(case["expect"], ("ok", "reject"))
            self.assertTrue(case["rule"].endswith("."), "%s: rule is not one sentence" % case["id"])
            if case["expect"] == "ok":
                self.assertIsNone(case["code"], "%s: ok case has a code" % case["id"])
            else:
                self.assertIn(case["code"], CODES, "%s: unknown code" % case["id"])

            path = GOLDEN / case["file"]
            if case["kind"] == "repo":
                self.assertTrue(path.is_dir(), "%s: %s is not a directory" % (case["id"], case["file"]))
            else:
                self.assertTrue(path.is_file(), "%s: %s is not a file" % (case["id"], case["file"]))

            self.assertTrue(case["kind"] == "repo" or "base" not in case, "base is repo-only")
            self.assertTrue(case["kind"] == "scores" or "catalog" not in case, "catalog is scores-only")
            if "base" in case:
                self.assertTrue((GOLDEN / case["base"]).is_dir())
            if "catalog" in case:
                self.assertTrue((GOLDEN / case["catalog"]).is_file())

    def test_every_code_has_a_case(self):
        covered = {case["code"] for case in INDEX["cases"] if case["code"]}
        self.assertEqual(set(UNCOVERED), set(CODES) - covered, "reason codes without a case")

    def test_has_ok_cases(self):
        kinds = {case["kind"] for case in INDEX["cases"] if case["expect"] == "ok"}
        self.assertEqual(set(KINDS), kinds, "every kind needs an ok case")


class GoldenCasesTest(unittest.TestCase):
    def test_cases(self):
        for case in INDEX["cases"]:
            with self.subTest(case=case["id"]):
                findings = list(run_case(case))
                if case["expect"] == "ok":
                    self.assertEqual(
                        [], findings,
                        "%s: expected no finding, got %s" % (case["id"], "; ".join(describe(f) for f in findings)),
                    )
                    continue
                self.assertTrue(
                    findings,
                    "%s: expected %s, got no finding" % (case["id"], case["code"]),
                )
                self.assertEqual(
                    case["code"], getattr(findings[0], "code", None),
                    "%s: first finding is %s, not %s"
                    % (case["id"], describe(findings[0]), case["code"]),
                )


if __name__ == "__main__":
    unittest.main()
