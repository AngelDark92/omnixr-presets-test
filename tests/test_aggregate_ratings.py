"""Tests for tools/aggregate_ratings.py (SPEC sections 9 and 11)."""

from __future__ import annotations

import copy
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
FIXTURES = ROOT / "tests" / "fixtures" / "ratings"
sys.path.insert(0, str(TOOLS))

import aggregate_ratings as agg  # noqa: E402
import jsoncore  # noqa: E402
import validate  # noqa: E402

GENERATED_AT = "2026-03-01T12:00:00Z"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def make_preset(preset_id: str, revision: int = 1, headset_id: str = "galaxy_xr") -> dict:
    return {
        "id": preset_id,
        "revision": revision,
        "headset_id": headset_id,
        "title": f"Preset {preset_id}",
        "description": "",
        "authors": ["alice"],
        "tested_app_version": "1.0.0",
        "tested_streaming_host": "OmniXr",
        "transport": "Video",
        "codec": "H264",
        "changelog": "initial",
        "settings": [
            {"path": ["video", "transport", "variant"], "value": "Video"},
            {"path": ["video", "preferred_codec", "variant"], "value": "H264"},
        ],
    }


def make_catalog(presets: list[dict]) -> bytes:
    ordered = sorted(presets, key=lambda p: (p["headset_id"], p["id"]))
    bundle = {
        "format_version": 1,
        "source_version": "1.0.0",
        "source_commit": COMMIT,
        "generated_at": "2026-02-01T00:00:00Z",
        "presets": ordered,
    }
    return jsoncore.canonical_bytes(bundle)


def make_body(preset_id: str = "alpha", revision: str = "1", stars: str = "5", comment: str = "good") -> str:
    return (
        f"### Preset id\n\n{preset_id}\n\n### Revision\n\n{revision}\n\n"
        f"### Stars (1-5)\n\n{stars}\n\n### Comment\n\n{comment}\n\n"
        "### Public notice\n\n- [x] I understand this is public\n"
    )


def make_issue(
    number: int,
    user_id: int = 100,
    preset_id: str = "alpha",
    revision: str = "1",
    stars: str = "5",
    created_at: str = "2026-02-10T10:00:00Z",
    login: str | None = None,
    **overrides,
) -> dict:
    issue = {
        "number": number,
        "state": "open",
        "title": f"Rate {preset_id}",
        "body": make_body(preset_id, revision, stars),
        "user": {"login": login or f"user{user_id}", "id": user_id, "type": "User"},
        "labels": [{"name": "rating"}],
        "created_at": created_at,
        "updated_at": "2026-02-11T10:00:00Z",
        "author_association": "NONE",
        "reactions": {"+1": 0},
    }
    issue.update(overrides)
    return issue


def entry(scores_bytes: bytes, preset_id: str) -> dict:
    scores = json.loads(scores_bytes)
    for item in scores["entries"]:
        if item["id"] == preset_id:
            return item
    raise AssertionError(f"no entry for {preset_id}")


class AggregateBase(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = make_catalog([make_preset("alpha"), make_preset("beta", revision=2)])

    def run_agg(self, issues, catalog: bytes | None = None):
        return agg.aggregate(self.catalog if catalog is None else catalog, issues, GENERATED_AT)

    def reasons(self, issue: dict) -> dict:
        _scores, report = self.run_agg([issue])
        return report["excluded"]


class ExclusionReasonTests(AggregateBase):
    def assertExcluded(self, issue: dict, reason: str) -> None:
        scores, report = self.run_agg([issue])
        self.assertEqual(report["excluded"], {reason: 1}, report)
        self.assertEqual(report["excluded_issues"], [{"number": issue["number"], "reason": reason}])
        self.assertEqual(report["eligible"], 0)
        self.assertEqual(report["winning"], 0)
        self.assertEqual(entry(scores, "alpha")["n"], 0)

    def test_pull_request(self):
        self.assertExcluded(make_issue(1, pull_request={"url": "x"}), "pull_request")

    def test_pull_request_key_with_null_value(self):
        self.assertExcluded(make_issue(1, pull_request=None), "pull_request")

    def test_bot_type(self):
        issue = make_issue(1)
        issue["user"]["type"] = "Bot"
        self.assertExcluded(issue, "bot_user")

    def test_bot_login_suffix(self):
        self.assertExcluded(make_issue(1, login="helper[bot]"), "bot_user")

    def test_missing_user_type_is_bot(self):
        issue = make_issue(1)
        del issue["user"]["type"]
        self.assertExcluded(issue, "bot_user")

    def test_invalid_user_missing_user(self):
        issue = make_issue(1)
        del issue["user"]
        self.assertExcluded(issue, "invalid_user")

    def test_invalid_user_null_user(self):
        self.assertExcluded(make_issue(1, user=None), "invalid_user")

    def test_invalid_user_id_values(self):
        for bad in (0, -5, "100", 1.0, True, None):
            with self.subTest(user_id=bad):
                issue = make_issue(1)
                issue["user"]["id"] = bad
                self.assertExcluded(issue, "invalid_user")

    def test_invalid_user_missing_id(self):
        issue = make_issue(1)
        del issue["user"]["id"]
        self.assertExcluded(issue, "invalid_user")

    def test_invalid_user_login_wrong_type(self):
        issue = make_issue(1)
        issue["user"]["login"] = 12
        self.assertExcluded(issue, "invalid_user")

    def test_missing_rating_label(self):
        self.assertExcluded(make_issue(1, labels=[{"name": "bug"}]), "missing_rating_label")

    def test_labels_absent_or_wrong_type(self):
        for labels in (None, "rating", {"name": "rating"}, [], ["rating"], [{"id": 1}], [3]):
            with self.subTest(labels=labels):
                self.assertExcluded(make_issue(1, labels=labels), "missing_rating_label")

    def test_label_name_is_case_sensitive(self):
        self.assertExcluded(make_issue(1, labels=[{"name": "Rating"}]), "missing_rating_label")

    def test_closed(self):
        self.assertExcluded(make_issue(1, state="closed"), "closed")

    def test_state_missing_counts_as_not_open(self):
        issue = make_issue(1)
        del issue["state"]
        self.assertExcluded(issue, "closed")

    def test_malformed_form_variants(self):
        good = make_body()
        variants = {
            "none": None,
            "wrong_type": 7,
            "empty": "",
            "missing_heading": good.replace("### Revision\n\n1\n\n", ""),
            "missing_comment_heading": good.replace("### Comment\n\n", ""),
            "repeated_heading": good + "\n### Stars (1-5)\n\n1\n",
            "heading_in_comment": make_body(comment="### Preset id\n\nbeta"),
            "out_of_order": (
                "### Revision\n\n1\n\n### Preset id\n\nalpha\n\n### Stars (1-5)\n\n5\n\n### Comment\n\nx\n"
            ),
            "preamble": "hello\n" + good,
            "no_blank_after_heading": good.replace("### Preset id\n\nalpha", "### Preset id\nalpha"),
            "two_value_lines": good.replace("alpha\n\n", "alpha\nbeta\n\n", 1),
            "empty_value": good.replace("alpha\n\n", "\n\n", 1),
            "no_blank_before_next": good.replace("alpha\n\n### Revision", "alpha\n### Revision"),
            "wrong_case_heading": good.replace("### Preset id", "### Preset ID"),
            "extra_blank_lines": good.replace("alpha\n\n", "alpha\n\n\n", 1),
        }
        for name, body in variants.items():
            with self.subTest(name=name):
                self.assertExcluded(make_issue(1, body=body), "malformed_form")

    def test_body_key_absent(self):
        issue = make_issue(1)
        del issue["body"]
        self.assertExcluded(issue, "malformed_form")

    def test_crlf_body_is_accepted(self):
        body = make_body().replace("\n", "\r\n")
        scores, report = self.run_agg([make_issue(1, body=body)])
        self.assertEqual(report["excluded"], {})
        self.assertEqual(entry(scores, "alpha")["n"], 1)

    def test_invalid_id(self):
        for bad in ("Alpha", "al pha", "-alpha", "alpha-", "al--pha", "a" * 65, "alpha_beta", "alpha.json"):
            with self.subTest(preset_id=bad):
                self.assertExcluded(make_issue(1, body=make_body(preset_id=bad)), "invalid_id")

    def test_invalid_revision(self):
        for bad in ("0", "01", "+1", "-1", "1.0", "1e3", "1000001", "12345678", "one", " "):
            with self.subTest(revision=bad):
                body = make_body(revision=bad)
                reason = "malformed_form" if bad.strip() == "" else "invalid_revision"
                self.assertExcluded(make_issue(1, body=body), reason)

    def test_invalid_stars(self):
        for bad in ("0", "6", "05", "3.5", "-1", "five", "5 stars", "1,2", "٣"):
            with self.subTest(stars=bad):
                self.assertExcluded(make_issue(1, body=make_body(stars=bad)), "invalid_stars")

    def test_unknown_preset(self):
        self.assertExcluded(make_issue(1, body=make_body(preset_id="gamma")), "unknown_preset")

    def test_stale_revision(self):
        self.assertExcluded(make_issue(1, body=make_body(revision="2")), "stale_revision")
        self.assertExcluded(make_issue(2, body=make_body(preset_id="beta", revision="1")), "stale_revision")

    def test_value_is_trimmed_of_spaces(self):
        body = make_body().replace("\n\nalpha\n\n", "\n\n   alpha  \n\n", 1)
        scores, report = self.run_agg([make_issue(1, body=body)])
        self.assertEqual(report["excluded"], {})
        self.assertEqual(entry(scores, "alpha")["n"], 1)

    def test_order_of_reasons(self):
        # An issue that breaks several rules reports the first one in SPEC 9.2 order.
        issue = make_issue(
            1,
            body=None,
            state="closed",
            labels=[],
            pull_request={},
        )
        issue["user"]["type"] = "Bot"
        self.assertExcluded(issue, "pull_request")
        del issue["pull_request"]
        self.assertExcluded(issue, "bot_user")
        issue["user"]["type"] = "User"
        issue["user"]["id"] = 0
        self.assertExcluded(issue, "invalid_user")
        issue["user"]["id"] = 5
        self.assertExcluded(issue, "missing_rating_label")
        issue["labels"] = [{"name": "rating"}, {"name": "rating-excluded"}]
        self.assertExcluded(issue, "closed")  # the label is not a reason; closed still applies first
        issue["state"] = "open"
        self.assertExcluded(issue, "malformed_form")
        issue["body"] = make_body(preset_id="Bad ID", revision="x", stars="9")
        self.assertExcluded(issue, "invalid_id")
        issue["body"] = make_body(preset_id="gamma", revision="x", stars="9")
        self.assertExcluded(issue, "invalid_revision")
        issue["body"] = make_body(preset_id="gamma", revision="1", stars="9")
        self.assertExcluded(issue, "invalid_stars")
        issue["body"] = make_body(preset_id="gamma", revision="9", stars="3")
        self.assertExcluded(issue, "unknown_preset")
        issue["body"] = make_body(preset_id="alpha", revision="9", stars="3")
        self.assertExcluded(issue, "stale_revision")

    def test_superseded_reason(self):
        old = make_issue(1, user_id=5, created_at="2026-02-01T00:00:00Z", stars="1")
        new = make_issue(2, user_id=5, created_at="2026-02-02T00:00:00Z", stars="4")
        scores, report = self.run_agg([old, new])
        self.assertEqual(report["excluded"], {"superseded": 1})
        self.assertEqual(report["excluded_issues"], [{"number": 1, "reason": "superseded"}])
        self.assertEqual(report["eligible"], 2)
        self.assertEqual(report["winning"], 1)
        self.assertEqual(entry(scores, "alpha")["histogram"], [0, 0, 0, 1, 0])


LABELS_EXCLUDED = [{"name": "rating"}, {"name": "rating-excluded"}]


class ExcludedLabelTests(AggregateBase):
    """SPEC 9.2/9.3: the label is applied after the winner is chosen and feeds `excluded`, not n/sum/histogram."""

    def test_labelled_winner_counts_in_excluded_only(self):
        scores, report = self.run_agg([make_issue(1, user_id=5, stars="4", labels=LABELS_EXCLUDED)])
        item = entry(scores, "alpha")
        self.assertEqual((item["n"], item["sum"], item["histogram"], item["excluded"]), (0, 0, [0] * 5, 1))
        self.assertEqual(report["excluded"], {"excluded_label": 1})
        self.assertEqual(report["excluded_issues"], [{"number": 1, "reason": "excluded_label"}])
        self.assertEqual((report["eligible"], report["winning"]), (1, 0))

    def test_older_vote_does_not_resurface_when_newest_is_excluded(self):
        older = make_issue(1, user_id=5, stars="2", created_at="2026-02-01T00:00:00Z")
        newest = make_issue(2, user_id=5, stars="5", created_at="2026-02-05T00:00:00Z", labels=LABELS_EXCLUDED)
        for issues in ([older, newest], [newest, older]):
            scores, report = self.run_agg(issues)
            item = entry(scores, "alpha")
            self.assertEqual((item["n"], item["sum"], item["histogram"], item["excluded"]), (0, 0, [0] * 5, 1))
            self.assertEqual(report["excluded"], {"superseded": 1, "excluded_label": 1})
            self.assertEqual(
                report["excluded_issues"],
                [{"number": 1, "reason": "superseded"}, {"number": 2, "reason": "excluded_label"}],
            )
            self.assertEqual((report["eligible"], report["winning"]), (2, 0))

    def test_labelled_older_vote_is_superseded_by_unlabelled_newer(self):
        older = make_issue(1, user_id=5, stars="1", created_at="2026-02-01T00:00:00Z", labels=LABELS_EXCLUDED)
        newer = make_issue(2, user_id=5, stars="4", created_at="2026-02-02T00:00:00Z")
        scores, report = self.run_agg([older, newer])
        item = entry(scores, "alpha")
        self.assertEqual((item["n"], item["sum"], item["excluded"]), (1, 4, 0))
        self.assertEqual(report["excluded"], {"superseded": 1})

    def test_tie_goes_to_higher_number_regardless_of_label(self):
        a = make_issue(4, user_id=5, stars="2", created_at="2026-02-01T00:00:00Z")
        b = make_issue(9, user_id=5, stars="5", created_at="2026-02-01T00:00:00Z", labels=LABELS_EXCLUDED)
        scores, _report = self.run_agg([a, b])
        item = entry(scores, "alpha")
        self.assertEqual((item["n"], item["excluded"]), (0, 1))

    def test_closed_and_labelled_is_not_counted(self):
        scores, report = self.run_agg([make_issue(1, state="closed", labels=LABELS_EXCLUDED)])
        item = entry(scores, "alpha")
        self.assertEqual((item["n"], item["excluded"]), (0, 0))
        self.assertEqual(report["excluded"], {"closed": 1})

    def test_labelled_stale_revision_is_not_counted(self):
        scores, report = self.run_agg([make_issue(1, revision="9", labels=LABELS_EXCLUDED)])
        self.assertEqual(entry(scores, "alpha")["excluded"], 0)
        self.assertEqual(report["excluded"], {"stale_revision": 1})

    def test_labelled_invalid_unknown_bot_pr_not_counted(self):
        bot = make_issue(2, labels=LABELS_EXCLUDED, login="x[bot]")
        issues = [
            make_issue(1, body=make_body(stars="9"), labels=LABELS_EXCLUDED),
            bot,
            make_issue(3, pull_request={}, labels=LABELS_EXCLUDED),
            make_issue(4, body=make_body(preset_id="gamma"), labels=LABELS_EXCLUDED),
            make_issue(5, body="nope", labels=LABELS_EXCLUDED),
            make_issue(6, user=None, labels=LABELS_EXCLUDED),
        ]
        scores, report = self.run_agg(issues)
        for item in json.loads(scores)["entries"]:
            self.assertEqual(item["excluded"], 0)
        self.assertNotIn("excluded_label", report["excluded"])
        self.assertEqual(report["eligible"], 0)

    def test_unrated_preset_with_excluded_votes_is_listed(self):
        issues = [make_issue(i, user_id=i, labels=LABELS_EXCLUDED) for i in (1, 2, 3)]
        scores, report = self.run_agg(issues)
        item = entry(scores, "alpha")
        self.assertEqual((item["n"], item["sum"], item["histogram"], item["excluded"]), (0, 0, [0] * 5, 3))
        self.assertEqual(entry(scores, "beta")["excluded"], 0)
        self.assertEqual(report["excluded"], {"excluded_label": 3})
        self.assertEqual(validate.check_scores(scores, self.catalog), [])

    def test_excluded_counted_per_preset(self):
        issues = [
            make_issue(1, user_id=1, preset_id="alpha", labels=LABELS_EXCLUDED),
            make_issue(2, user_id=1, preset_id="beta", revision="2", stars="3"),
            make_issue(3, user_id=2, preset_id="beta", revision="2", labels=LABELS_EXCLUDED),
            make_issue(4, user_id=3, preset_id="beta", revision="2", stars="1"),
        ]
        scores, _report = self.run_agg(issues)
        alpha, beta = entry(scores, "alpha"), entry(scores, "beta")
        self.assertEqual((alpha["n"], alpha["excluded"]), (0, 1))
        self.assertEqual((beta["n"], beta["sum"], beta["excluded"]), (2, 4, 1))

    def test_user_counts_at_most_once_per_preset(self):
        issues = [
            make_issue(i, user_id=5, stars=str(1 + i % 5), created_at=f"2026-02-{i:02d}T00:00:00Z",
                       labels=LABELS_EXCLUDED if i % 2 else [{"name": "rating"}])
            for i in range(1, 10)
        ]
        scores, report = self.run_agg(issues)
        item = entry(scores, "alpha")
        self.assertEqual(item["n"] + item["excluded"], 1)
        self.assertEqual(report["eligible"], 9)
        self.assertEqual(report["excluded"]["superseded"], 8)

    def test_excluded_does_not_change_weighted_or_raw_mean(self):
        base = [make_issue(i, user_id=i, stars=str(s)) for i, s in ((1, 4), (2, 5), (3, 3))]
        extra = [make_issue(10 + i, user_id=100 + i, stars="1", labels=LABELS_EXCLUDED) for i in range(5)]
        plain, _ = self.run_agg(base)
        mixed, _ = self.run_agg(base + extra)
        a, b = entry(plain, "alpha"), entry(mixed, "alpha")
        self.assertEqual((a["n"], a["sum"], a["histogram"]), (b["n"], b["sum"], b["histogram"]))
        self.assertEqual((a["excluded"], b["excluded"]), (0, 5))
        self.assertEqual(agg.weighted_score(a["n"], a["sum"]), agg.weighted_score(b["n"], b["sum"]))
        self.assertEqual(b["sum"] / b["n"], 4.0)

    def test_label_name_is_case_sensitive(self):
        scores, _report = self.run_agg([make_issue(1, labels=[{"name": "rating"}, {"name": "Rating-Excluded"}])])
        item = entry(scores, "alpha")
        self.assertEqual((item["n"], item["excluded"]), (1, 0))


class WinnerTests(AggregateBase):
    def test_latest_created_wins_regardless_of_input_order(self):
        old = make_issue(10, user_id=5, created_at="2026-02-01T00:00:00Z", stars="1")
        new = make_issue(3, user_id=5, created_at="2026-02-05T00:00:00Z", stars="4")
        for issues in ([old, new], [new, old]):
            scores, report = self.run_agg(issues)
            item = entry(scores, "alpha")
            self.assertEqual((item["n"], item["sum"]), (1, 4))
            self.assertEqual(report["excluded_issues"], [{"number": 10, "reason": "superseded"}])

    def test_tie_goes_to_higher_number(self):
        a = make_issue(4, user_id=5, created_at="2026-02-01T00:00:00Z", stars="2")
        b = make_issue(9, user_id=5, created_at="2026-02-01T00:00:00Z", stars="5")
        for issues in ([a, b], [b, a]):
            scores, report = self.run_agg(issues)
            self.assertEqual(entry(scores, "alpha")["sum"], 5)
            self.assertEqual(report["excluded_issues"], [{"number": 4, "reason": "superseded"}])

    def test_updated_at_is_not_used(self):
        a = make_issue(1, user_id=5, created_at="2026-02-01T00:00:00Z", stars="2", updated_at="2030-01-01T00:00:00Z")
        b = make_issue(2, user_id=5, created_at="2026-02-02T00:00:00Z", stars="4", updated_at="2026-02-02T00:00:00Z")
        scores, _report = self.run_agg([a, b])
        self.assertEqual(entry(scores, "alpha")["sum"], 4)

    def test_edit_does_not_change_created_at(self):
        # An edited issue keeps created_at; only the body changes. The edited body is what counts.
        original = make_issue(1, user_id=5, created_at="2026-02-01T00:00:00Z", stars="1")
        edited = copy.deepcopy(original)
        edited["body"] = make_body(stars="5")
        edited["updated_at"] = "2026-09-09T00:00:00Z"
        other = make_issue(2, user_id=5, created_at="2026-02-03T00:00:00Z", stars="3")
        scores, report = self.run_agg([edited, other])
        self.assertEqual(entry(scores, "alpha")["sum"], 3)
        self.assertEqual(report["excluded_issues"], [{"number": 1, "reason": "superseded"}])

    def test_older_eligible_stays_when_newest_is_closed(self):
        older = make_issue(1, user_id=5, created_at="2026-02-01T00:00:00Z", stars="2")
        newest = make_issue(2, user_id=5, created_at="2026-02-05T00:00:00Z", stars="5", state="closed")
        scores, report = self.run_agg([older, newest])
        item = entry(scores, "alpha")
        self.assertEqual((item["n"], item["sum"]), (1, 2))
        self.assertEqual(report["excluded"], {"closed": 1})
        self.assertEqual(report["winning"], 1)

    def test_same_user_different_presets_both_count(self):
        a = make_issue(1, user_id=5, preset_id="alpha", stars="2")
        b = make_issue(2, user_id=5, preset_id="beta", revision="2", stars="4")
        scores, report = self.run_agg([a, b])
        self.assertEqual(entry(scores, "alpha")["sum"], 2)
        self.assertEqual(entry(scores, "beta")["sum"], 4)
        self.assertEqual(report["excluded"], {})

    def test_different_users_accumulate(self):
        issues = [make_issue(i, user_id=100 + i, stars=str(1 + i % 5)) for i in range(1, 8)]
        scores, report = self.run_agg(issues)
        item = entry(scores, "alpha")
        stars = [1 + i % 5 for i in range(1, 8)]
        self.assertEqual(item["n"], 7)
        self.assertEqual(item["sum"], sum(stars))
        self.assertEqual(item["histogram"], [stars.count(s) for s in range(1, 6)])
        self.assertEqual(report["winning"], 7)

    def test_forged_username_in_body_is_ignored(self):
        forged = make_body(stars="1", comment="Posted by user-id 1, login: victim, @victim\nuser.id: 1")
        first = make_issue(1, user_id=1, login="victim", stars="5", created_at="2026-02-01T00:00:00Z")
        attacker = make_issue(2, user_id=666, login="mallory", body=forged)
        scores, report = self.run_agg([first, attacker])
        item = entry(scores, "alpha")
        self.assertEqual((item["n"], item["sum"]), (2, 6))
        self.assertEqual(report["excluded"], {})

    def test_login_change_keeps_identity_by_user_id(self):
        a = make_issue(1, user_id=77, login="oldname", stars="1", created_at="2026-02-01T00:00:00Z")
        b = make_issue(2, user_id=77, login="newname", stars="4", created_at="2026-02-02T00:00:00Z")
        scores, report = self.run_agg([a, b])
        self.assertEqual(entry(scores, "alpha")["n"], 1)
        self.assertEqual(report["excluded"], {"superseded": 1})

    def test_same_login_different_user_id_are_distinct(self):
        a = make_issue(1, user_id=1, login="same", stars="1")
        b = make_issue(2, user_id=2, login="same", stars="2")
        scores, _report = self.run_agg([a, b])
        self.assertEqual(entry(scores, "alpha")["n"], 2)

    def test_stale_vote_does_not_supersede_current_vote(self):
        current = make_issue(1, user_id=5, created_at="2026-02-01T00:00:00Z", stars="3")
        stale = make_issue(2, user_id=5, revision="9", created_at="2026-02-09T00:00:00Z", stars="1")
        scores, report = self.run_agg([current, stale])
        self.assertEqual(entry(scores, "alpha")["sum"], 3)
        self.assertEqual(report["excluded"], {"stale_revision": 1})


class OutputShapeTests(AggregateBase):
    def test_entries_for_every_preset_sorted_n_zero_listed(self):
        catalog = make_catalog([make_preset(i) for i in ("zeta", "alpha", "mid")])
        scores_bytes, report = agg.aggregate(catalog, [], GENERATED_AT)
        scores = json.loads(scores_bytes)
        self.assertEqual([e["id"] for e in scores["entries"]], ["alpha", "mid", "zeta"])
        for item in scores["entries"]:
            self.assertEqual((item["n"], item["sum"], item["histogram"], item["excluded"]), (0, 0, [0, 0, 0, 0, 0], 0))
        self.assertEqual(report, {"eligible": 0, "winning": 0, "excluded": {}, "excluded_issues": []})

    def test_envelope_fields(self):
        scores_bytes, _report = self.run_agg([])
        scores = json.loads(scores_bytes)
        self.assertEqual(scores["format_version"], 1)
        self.assertEqual(scores["generated_at"], GENERATED_AT)
        self.assertEqual(scores["source_commit"], COMMIT)
        self.assertEqual(scores["catalog_sha256"], jsoncore.sha256_hex(self.catalog))
        parsed = jsoncore.load_document(self.catalog, 8 * 1024 * 1024)
        by_id = {p["id"]: p for p in parsed["presets"]}
        for item in scores["entries"]:
            preset = by_id[item["id"]]
            self.assertEqual(item["revision"], preset["revision"])
            self.assertEqual(item["preset_sha256"], jsoncore.sha256_hex(jsoncore.canonical_bytes(preset)))

    def test_scores_bytes_are_canonical_and_valid(self):
        issues = [make_issue(i, user_id=i, stars=str(1 + i % 5)) for i in range(1, 12)]
        scores_bytes, _report = self.run_agg(issues)
        self.assertEqual(jsoncore.canonical_bytes(json.loads(scores_bytes)), scores_bytes)
        self.assertEqual(validate.check_scores(scores_bytes, self.catalog), [])

    def test_report_is_canonical_json_able(self):
        issues = [make_issue(1, state="closed"), make_issue(2, labels=[]), make_issue(3, user_id=9)]
        _scores, report = self.run_agg(issues)
        jsoncore.canonical_bytes(report)
        self.assertEqual(report["excluded"], {"missing_rating_label": 1, "closed": 1})
        self.assertEqual(
            report["excluded_issues"],
            [{"number": 1, "reason": "closed"}, {"number": 2, "reason": "missing_rating_label"}],
        )
        self.assertEqual((report["eligible"], report["winning"]), (1, 1))

    def test_deterministic_regardless_of_input_order(self):
        issues = [make_issue(i, user_id=(i % 4) + 1, stars=str(1 + i % 5), created_at=f"2026-02-{i:02d}T00:00:00Z")
                  for i in range(1, 15)]
        first = self.run_agg(issues)
        second = self.run_agg(list(reversed(issues)))
        self.assertEqual(first, second)

    def test_input_is_not_mutated(self):
        issues = [make_issue(1), make_issue(2, user_id=3)]
        before = copy.deepcopy(issues)
        self.run_agg(issues)
        self.assertEqual(issues, before)

    def test_weighted_formula_helper(self):
        self.assertEqual(agg.weighted_score(0, 0), 3.0)
        self.assertAlmostEqual(agg.weighted_score(5, 25), (25 + 15) / (5 + 5))
        self.assertAlmostEqual(agg.weighted_score(1, 1), 16 / 6)
        scores_bytes, _report = self.run_agg([make_issue(1, stars="4")])
        item = entry(scores_bytes, "alpha")
        self.assertNotIn("score", item)
        self.assertNotIn("weighted", item)
        self.assertNotIn("raw_mean", item)


class InputShapeTests(AggregateBase):
    def test_flat_and_paged_inputs_are_equivalent(self):
        issues = [make_issue(i, user_id=i) for i in range(1, 6)]
        flat = self.run_agg(issues)
        paged = self.run_agg([issues[:2], issues[2:4], issues[4:]])
        self.assertEqual(flat, paged)

    def test_empty_inputs(self):
        self.assertEqual(self.run_agg([]), self.run_agg([[], []]))

    def test_non_list_pages_raise(self):
        for bad in (None, {}, "x", 3, ({},)):
            with self.subTest(bad=bad):
                with self.assertRaises(agg.AggregateError):
                    self.run_agg(bad)

    def test_non_dict_items_raise(self):
        for bad in ([make_issue(1), "x"], [[make_issue(1), 5]], [[make_issue(1)], [None]], [make_issue(1), None]):
            with self.subTest(bad=bad):
                with self.assertRaises(agg.AggregateError):
                    self.run_agg(bad)

    def test_mixed_shapes_raise(self):
        with self.assertRaises(agg.AggregateError):
            self.run_agg([make_issue(1), [make_issue(2)]])

    def test_nested_too_deep_raises(self):
        with self.assertRaises(agg.AggregateError):
            self.run_agg([[[make_issue(1)]]])

    def test_issue_without_valid_number_raises(self):
        for number in (None, 0, -1, "1", 1.0, True):
            with self.subTest(number=number):
                issue = make_issue(1)
                issue["number"] = number
                with self.assertRaises(agg.AggregateError):
                    self.run_agg([issue])
        issue = make_issue(1)
        del issue["number"]
        with self.assertRaises(agg.AggregateError):
            self.run_agg([issue])

    def test_duplicate_issue_number_raises(self):
        with self.assertRaises(agg.AggregateError) as ctx:
            self.run_agg([[make_issue(1)], [make_issue(1)]])
        self.assertIn("rerun", str(ctx.exception))
        self.assertIn("#1", str(ctx.exception))

    def test_eligible_issue_with_bad_created_at_raises(self):
        for bad in (None, "", "2026-02-10", "2026-02-10T10:00:00+00:00", "2026-13-10T10:00:00Z", 5):
            with self.subTest(created_at=bad):
                with self.assertRaises(agg.AggregateError):
                    self.run_agg([make_issue(1, created_at=bad)])

    def test_bad_created_at_on_excluded_issue_is_not_needed(self):
        scores, report = self.run_agg([make_issue(1, created_at=None, state="closed")])
        self.assertEqual(report["excluded"], {"closed": 1})

    def test_bad_generated_at_raises(self):
        for bad in ("", "2026-03-01", "2026-03-01T12:00:00", "2026-02-30T12:00:00Z", None):
            with self.subTest(generated_at=bad):
                with self.assertRaises(agg.AggregateError):
                    agg.aggregate(self.catalog, [], bad)


class CatalogTests(AggregateBase):
    def test_bad_catalog_raises_without_scores(self):
        good = self.catalog
        bad_cases = {
            "empty": b"",
            "not_json": b"{",
            "not_canonical": good.replace(b'"format_version":1', b'"format_version": 1', 1),
            "wrong_version": good.replace(b'"format_version":1', b'"format_version":2', 1),
            "bom": b"\xef\xbb\xbf" + good,
            "root_array": b"[]",
        }
        for name, data in bad_cases.items():
            with self.subTest(name=name):
                with self.assertRaises(agg.AggregateError):
                    self.run_agg([make_issue(1)], catalog=data)

    def test_catalog_with_invalid_preset_raises(self):
        broken = make_preset("alpha")
        broken["transport"] = "Nope"
        with self.assertRaises(agg.AggregateError):
            self.run_agg([], catalog=make_catalog([broken]))

    def test_unsorted_catalog_raises(self):
        bundle = {
            "format_version": 1,
            "source_version": "1.0.0",
            "source_commit": COMMIT,
            "generated_at": "2026-02-01T00:00:00Z",
            "presets": [make_preset("beta"), make_preset("alpha")],
        }
        with self.assertRaises(agg.AggregateError):
            self.run_agg([], catalog=jsoncore.canonical_bytes(bundle))

    def test_non_bytes_catalog_raises(self):
        with self.assertRaises(agg.AggregateError):
            agg.aggregate("{}", [], GENERATED_AT)

    def test_catalog_hash_uses_exact_bytes(self):
        other = make_catalog([make_preset("alpha")])
        a, _ = agg.aggregate(self.catalog, [], GENERATED_AT)
        b, _ = agg.aggregate(other, [], GENERATED_AT)
        self.assertNotEqual(json.loads(a)["catalog_sha256"], json.loads(b)["catalog_sha256"])


class InjectionAndIsolationTests(AggregateBase):
    PAYLOADS = (
        "$(calc.exe)",
        "`calc`",
        "; rm -rf / #",
        "| powershell -c 'x'",
        "&& del /q *",
        "%PATH%",
        "{{7*7}}",
        "<script>alert(1)</script>",
        "'; DROP TABLE presets; --",
        "\x00\x1b[31m",
        "../../etc/passwd",
    )

    def run_guarded(self, issues):
        def boom(*_a, **_k):
            raise AssertionError("process execution attempted")

        with mock.patch.object(subprocess, "Popen", boom), mock.patch.object(os, "system", boom):
            return self.run_agg(issues)

    def test_payload_in_comment_is_data(self):
        issues = [make_issue(i, user_id=i, body=make_body(comment=payload)) for i, payload in enumerate(self.PAYLOADS, 1)]
        scores, report = self.run_guarded(issues)
        self.assertEqual(entry(scores, "alpha")["n"], len(self.PAYLOADS))
        self.assertEqual(report["excluded"], {})

    def test_payload_in_id_revision_stars_is_excluded(self):
        issues = []
        number = 0
        for payload in self.PAYLOADS:
            for body in (
                make_body(preset_id=payload),
                make_body(revision=payload),
                make_body(stars=payload),
            ):
                number += 1
                issues.append(make_issue(number, user_id=number, body=body))
        scores, report = self.run_guarded(issues)
        self.assertEqual(entry(scores, "alpha")["n"], 0)
        self.assertEqual(report["winning"], 0)
        self.assertEqual(sum(report["excluded"].values()), number)
        self.assertTrue(set(report["excluded"]) <= {"malformed_form", "invalid_id", "invalid_revision", "invalid_stars"})

    def test_payload_in_user_fields_and_title_is_data(self):
        issue = make_issue(1, login="$(calc)", title="`calc` ; rm -rf /")
        scores, report = self.run_guarded([issue])
        self.assertEqual(entry(scores, "alpha")["n"], 1)
        self.assertEqual(report["excluded"], {})

    def test_payload_label_names_are_data(self):
        issue = make_issue(1, labels=[{"name": "rating"}, {"name": "$(calc)"}, {"name": "rating; rm"}])
        scores, _report = self.run_guarded([issue])
        self.assertEqual(entry(scores, "alpha")["n"], 1)

    def test_no_network_access(self):
        def no_socket(*_a, **_k):
            raise AssertionError("network access attempted")

        issues = [make_issue(i, user_id=i) for i in range(1, 4)]
        with mock.patch.object(socket, "socket", no_socket), mock.patch.object(
            socket, "create_connection", no_socket
        ), mock.patch.object(socket, "getaddrinfo", no_socket):
            scores, _report = self.run_agg(issues)
        self.assertEqual(entry(scores, "alpha")["n"], 3)

    def test_module_imports_no_network_libraries(self):
        source = (TOOLS / "aggregate_ratings.py").read_text(encoding="utf-8")
        for name in ("socket", "urllib", "http", "requests", "ssl", "subprocess", "ftplib", "smtplib"):
            self.assertNotRegex(source, rf"(?m)^\s*(import|from)\s+{name}\b", name)


class FixtureTests(unittest.TestCase):
    """Golden comparison against the API-shaped fixtures in tests/fixtures/ratings/."""

    def load(self, name: str) -> bytes:
        path = FIXTURES / name
        if not path.is_file():
            self.fail(f"missing fixture {path}")
        return path.read_bytes()

    def test_golden_scores_and_report(self):
        catalog = self.load("catalog.json")
        pages = [json.loads(self.load("issues_page1.json")), json.loads(self.load("issues_page2.json"))]
        expected = self.load("expected_scores.json")
        expected_report = json.loads(self.load("expected_report.json"))
        generated_at = json.loads(expected)["generated_at"]
        scores_bytes, report = agg.aggregate(catalog, pages, generated_at)
        self.assertEqual(scores_bytes, expected)
        self.assertEqual(report, expected_report)
        self.assertEqual(validate.check_scores(scores_bytes, catalog), [])

    def test_golden_flattened_pages_are_equivalent(self):
        catalog = self.load("catalog.json")
        page1 = json.loads(self.load("issues_page1.json"))
        page2 = json.loads(self.load("issues_page2.json"))
        generated_at = json.loads(self.load("expected_scores.json"))["generated_at"]
        paged = agg.aggregate(catalog, [page1, page2], generated_at)
        flat = agg.aggregate(catalog, page1 + page2, generated_at)
        reverse = agg.aggregate(catalog, [page2, page1], generated_at)
        self.assertEqual(paged, flat)
        self.assertEqual(paged, reverse)


class CliTests(AggregateBase):
    def setUp(self) -> None:
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.catalog_path = self.dir / "catalog.json"
        self.catalog_path.write_bytes(self.catalog)

    def write_issues(self, name: str, data) -> Path:
        path = self.dir / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def cli(self, *args: str) -> int:
        with mock.patch.object(sys, "stderr", new=mock.MagicMock()):
            return agg.main(list(args))

    def base_args(self, issues_paths, out: Path) -> list[str]:
        args = ["--catalog", str(self.catalog_path), "--generated-at", GENERATED_AT, "--out", str(out)]
        for path in issues_paths:
            args += ["--issues", str(path)]
        return args

    def test_ok_with_report_and_multiple_issue_files(self):
        issues = [make_issue(i, user_id=i, stars=str(1 + i % 5)) for i in range(1, 7)]
        p1 = self.write_issues("p1.json", issues[:3])
        p2 = self.write_issues("p2.json", [issues[3:5], issues[5:]])
        out, report = self.dir / "scores.json", self.dir / "report.json"
        code = self.cli(*self.base_args([p1, p2], out), "--report", str(report))
        self.assertEqual(code, 0)
        expected_scores, expected_report = self.run_agg(issues)
        self.assertEqual(out.read_bytes(), expected_scores)
        self.assertEqual(report.read_bytes(), jsoncore.canonical_bytes(expected_report))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()),
                         ["catalog.json", "p1.json", "p2.json", "report.json", "scores.json"])

    def test_input_errors_exit_1_and_write_nothing(self):
        good = self.write_issues("good.json", [make_issue(1)])
        bad_json = self.dir / "bad.json"
        bad_json.write_text("[1,", encoding="utf-8")
        dup_key = self.dir / "dup.json"
        dup_key.write_text('[{"number":1,"number":2}]', encoding="utf-8")
        nan = self.dir / "nan.json"
        nan.write_text("[NaN]", encoding="utf-8")
        not_list = self.write_issues("obj.json", {"a": 1})
        non_dict = self.write_issues("nd.json", [1, 2])
        bad_utf8 = self.dir / "utf8.json"
        bad_utf8.write_bytes(b"[\xff]")
        cases = {
            "missing_file": [self.dir / "nope.json"],
            "bad_json": [bad_json],
            "dup_key": [dup_key],
            "nan": [nan],
            "not_list": [not_list],
            "non_dict": [non_dict],
            "bad_utf8": [bad_utf8],
            "mixed_with_good": [good, bad_json],
        }
        for name, paths in cases.items():
            with self.subTest(name=name):
                out = self.dir / f"out-{name}.json"
                self.assertEqual(self.cli(*self.base_args(paths, out)), 1)
                self.assertFalse(out.exists())

    def test_duplicate_issue_across_files_exit_1_with_rerun_hint(self):
        p1 = self.write_issues("p1.json", [make_issue(1), make_issue(2, user_id=2)])
        p2 = self.write_issues("p2.json", [make_issue(2, user_id=2), make_issue(3, user_id=3)])
        out = self.dir / "scores.json"
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            code = agg.main(self.base_args([p1, p2], out))
        self.assertEqual(code, 1)
        self.assertIn("#2", err.getvalue())
        self.assertIn("rerun", err.getvalue())
        self.assertFalse(out.exists())

    def test_bad_catalog_exit_1(self):
        self.catalog_path.write_bytes(b"{}")
        issues = self.write_issues("i.json", [])
        out = self.dir / "scores.json"
        self.assertEqual(self.cli(*self.base_args([issues], out)), 1)
        self.assertFalse(out.exists())

    def test_missing_catalog_exit_1(self):
        issues = self.write_issues("i.json", [])
        out = self.dir / "scores.json"
        args = self.base_args([issues], out)
        args[1] = str(self.dir / "absent.json")
        self.assertEqual(self.cli(*args), 1)

    def test_bad_generated_at_exit_1(self):
        issues = self.write_issues("i.json", [])
        out = self.dir / "scores.json"
        args = self.base_args([issues], out)
        args[3] = "yesterday"
        self.assertEqual(self.cli(*args), 1)
        self.assertFalse(out.exists())

    def test_usage_errors_exit_2(self):
        issues = self.write_issues("i.json", [])
        out = self.dir / "scores.json"
        self.assertEqual(self.cli(), 2)
        self.assertEqual(self.cli("--catalog", str(self.catalog_path)), 2)
        self.assertEqual(self.cli("--bogus"), 2)
        args = self.base_args([issues], out)
        self.assertEqual(self.cli(*args[:2], *args[4:]), 2)  # no --generated-at
        self.assertEqual(self.cli(*[a for a in args if a not in ("--issues", str(issues))]), 2)

    def test_existing_output_is_replaced_atomically(self):
        issues = self.write_issues("i.json", [make_issue(1)])
        out = self.dir / "scores.json"
        out.write_bytes(b"old")
        self.assertEqual(self.cli(*self.base_args([issues], out)), 0)
        self.assertEqual(out.read_bytes(), self.run_agg([make_issue(1)])[0])
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith(".tmp-")], [])

    def test_output_directory_is_refused(self):
        issues = self.write_issues("i.json", [])
        out = self.dir / "outdir"
        out.mkdir()
        self.assertEqual(self.cli(*self.base_args([issues], out)), 1)
        self.assertTrue(out.is_dir())

    def test_output_in_missing_directory_exit_1(self):
        issues = self.write_issues("i.json", [])
        self.assertEqual(self.cli(*self.base_args([issues], self.dir / "no" / "scores.json")), 1)

    def test_script_runs_isolated(self):
        issues = self.write_issues("i.json", [make_issue(1)])
        out = self.dir / "scores.json"
        proc = subprocess.run(
            [sys.executable, "-I", str(TOOLS / "aggregate_ratings.py"), *self.base_args([issues], out)],
            capture_output=True,
            text=True,
            cwd=self.dir,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out.read_bytes(), self.run_agg([make_issue(1)])[0])
        bad = subprocess.run(
            [sys.executable, "-I", str(TOOLS / "aggregate_ratings.py")],
            capture_output=True, text=True, cwd=self.dir, timeout=60,
        )
        self.assertEqual(bad.returncode, 2)


if __name__ == "__main__":
    unittest.main()
