"""Tests of tools/validate.py (SPEC.md sections 2-9 and 11)."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import jsoncore  # noqa: E402
import validate  # noqa: E402

def meta(transport="Video", codec="Hevc"):
    """The explicit transport (and codec) settings entries that SPEC 4 requires."""
    entries = [{"path": ["video", "transport", "variant"], "value": transport}]
    if codec is not None:
        entries.append({"path": ["video", "preferred_codec", "variant"], "value": codec})
    return entries


META = meta()

GOOD = {
    "id": "balanced",
    "revision": 1,
    "headset_id": "galaxy_xr",
    "title": "Balanced",
    "description": "A balanced preset.\nSecond line.",
    "authors": ["alice"],
    "tested_app_version": "1.0.0",
    "tested_streaming_host": "OmniXr",
    "transport": "Video",
    "codec": "Hevc",
    "changelog": "First version.",
    "settings": meta() + [{"path": ["video", "bitrate_mbps"], "value": 100}],
}
GOOD_SOURCE = {
    "format_version": 1,
    "display_name": "Test source",
    "description": "Line one.\nLine two.",
    "source_version": "0.1.0",
    "license": "CC0-1.0",
    "maintainers": ["alice"],
}
SHA40 = "a" * 40
STAMP = "2026-01-02T03:04:05Z"


def preset(**over):
    d = copy.deepcopy(GOOD)
    d.update(over)
    return d


def without(d, *keys):
    d = copy.deepcopy(d)
    for k in keys:
        del d[k]
    return d


def enc(d) -> bytes:
    return json.dumps(d).encode("utf-8")


def codes(findings):
    return [f.code for f in findings]


def settings(*paths):
    return [{"path": list(p), "value": 1} for p in paths]


def padded(n):
    """n settings entries in total: the metadata entries plus filler."""
    return settings(*[("video", "k%d" % i) for i in range(n - 2)]) + meta()


def make_bundle(plist, **over):
    doc = {
        "format_version": 1,
        "source_version": "0.1.0",
        "source_commit": SHA40,
        "generated_at": STAMP,
        "presets": plist,
    }
    doc.update(over)
    return jsoncore.canonical_bytes(doc)


def entry_for(p, **over):
    e = {
        "id": p["id"],
        "revision": p["revision"],
        "preset_sha256": jsoncore.sha256_hex(jsoncore.canonical_bytes(p)),
        "n": 0,
        "sum": 0,
        "histogram": [0, 0, 0, 0, 0],
        "excluded": 0,
    }
    e.update(over)
    return e


def make_scores(entries, catalog=None, **over):
    doc = {
        "format_version": 1,
        "generated_at": STAMP,
        "source_commit": SHA40,
        "catalog_sha256": jsoncore.sha256_hex(catalog) if catalog is not None else "0" * 64,
        "entries": entries,
    }
    doc.update(over)
    return jsoncore.canonical_bytes(doc)


def write(root: Path, rel: str, data) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else enc(data))
    return path


def put_preset(root: Path, p: dict, headset=None, name=None) -> Path:
    headset = headset or p["headset_id"]
    name = name or p["id"]
    return write(root, f"presets/{headset}/{name}.json", p)


def make_repo(root: Path, presets=(), source=GOOD_SOURCE) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if source is not None:
        write(root, "source.json", source)
    for p in presets:
        put_preset(root, p)
    return root


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def only(self, findings, code):
        self.assertEqual(codes(findings), [code], findings)

    def ok(self, findings):
        self.assertEqual(findings, [])


# ------------------------------------------------------------------ JSON layer


class JsonLayerTests(Base):
    def test_json_layer_codes_yield_one_finding(self):
        deep = b'{"a":' + b"[" * 16 + b"]" * 16 + b"}"
        cases = {
            "json.too_large": b" " * 65537,
            "json.invalid_utf8": b'{"a":"\xff"}',
            "json.bom": b"\xef\xbb\xbf{}",
            "json.invalid_syntax": b'{"a":',
            "json.non_finite_number": b'{"a":NaN}',
            "json.duplicate_key": b'{"a":1,"a":2}',
            "json.too_deep": deep,
            "json.number_form": b'{"a":1e3}',
            "json.number_range": b'{"a":9007199254740993}',
            "json.root_not_object": b"[]",
        }
        for code, data in cases.items():
            with self.subTest(code=code):
                self.only(validate.check_preset(data), code)
                self.only(validate.check_source(data[:16385] if code == "json.too_large" else data), code)

    def test_negative_zero_is_number_form(self):
        self.only(validate.check_preset(b'{"a":-0}'), "json.number_form")

    def test_source_too_large(self):
        self.only(validate.check_source(b" " * 16385), "json.too_large")
        self.only(validate.check_source(b" " * 16384), "json.invalid_syntax")

    def test_bundle_and_scores_limits(self):
        self.only(validate.check_bundle(b" " * (8 * 1024 * 1024 + 1)), "json.too_large")
        self.only(validate.check_scores(b" " * (4 * 1024 * 1024 + 1)), "json.too_large")
        self.only(validate.check_bundle(b"[]"), "json.root_not_object")
        self.only(validate.check_scores(b"[]"), "json.root_not_object")


# ------------------------------------------------------------------ source


class SourceTests(Base):
    def test_ok(self):
        self.ok(validate.check_source(enc(GOOD_SOURCE)))

    def test_description_may_be_empty_and_multiline(self):
        self.ok(validate.check_source(enc({**GOOD_SOURCE, "description": ""})))

    def test_unsupported_format_version_stops_everything(self):
        for value in (2, 0, "1", True, 1.0, None):
            with self.subTest(value=value):
                bad = {**GOOD_SOURCE, "format_version": value, "display_name": ""}
                self.only(validate.check_source(enc(bad)), "source.unsupported_format_version")

    def test_field_rules(self):
        cases = [
            ("field.missing", without(GOOD_SOURCE, "license")),
            ("field.missing", without(GOOD_SOURCE, "format_version")),
            ("field.unknown", {**GOOD_SOURCE, "x": 1}),
            ("field.type", {**GOOD_SOURCE, "display_name": 3}),
            ("field.length", {**GOOD_SOURCE, "display_name": ""}),
            ("field.length", {**GOOD_SOURCE, "display_name": "x" * 81}),
            ("field.length", {**GOOD_SOURCE, "description": "x" * 501}),
            ("field.length", {**GOOD_SOURCE, "maintainers": []}),
            ("field.length", {**GOOD_SOURCE, "maintainers": ["a%d" % i for i in range(21)]}),
            ("field.pattern", {**GOOD_SOURCE, "source_version": "1.0"}),
            ("field.pattern", {**GOOD_SOURCE, "source_version": "1.0.0+build"}),
            ("field.pattern", {**GOOD_SOURCE, "license": "not a license"}),
            ("field.pattern", {**GOOD_SOURCE, "maintainers": ["-bad"]}),
            ("field.duplicate_item", {**GOOD_SOURCE, "maintainers": ["a", "a"]}),
            ("field.control_character", {**GOOD_SOURCE, "display_name": "a\x07b"}),
            ("field.control_character", {**GOOD_SOURCE, "display_name": "a\nb"}),
            ("field.control_character", {**GOOD_SOURCE, "description": "a‮b"}),
            ("field.control_character", {**GOOD_SOURCE, "description": "a﻿b"}),
        ]
        for code, doc in cases:
            with self.subTest(code=code, doc=doc):
                self.only(validate.check_source(enc(doc)), code)

    def test_description_length_counts_code_points(self):
        self.ok(validate.check_source(enc({**GOOD_SOURCE, "description": "é" * 500})))


# ------------------------------------------------------------------ preset fields


class PresetFieldTests(Base):
    def check(self, doc):
        return validate.check_preset(enc(doc))

    def test_ok_variants(self):
        full = preset(
            app_version_min="1.0.0",
            app_version_max_exclusive="2.0.0",
            gpu_vendor="nvidia",
            hardware={
                "gpu_model": "RTX",
                "cpu_model": "CPU",
                "vram_mib": 8192,
                "ram_mib": 16384,
                "ap_model": "AP",
                "wifi_standard": "wifi6e",
                "band": "6ghz",
                "pc_uplink": "wired",
                "network_topology": "dedicated",
            },
        )
        for name, doc in {
            "good": GOOD,
            "full": full,
            "pyrowave": preset(transport="PyroWave", codec=None, settings=meta("PyroWave", None)),
            "astc": preset(transport="Astc", codec=None, settings=meta("Astc", None)),
            "steamvr": preset(tested_streaming_host="SteamVr", codec="AV1", settings=meta("Video", "AV1")),
            "only metadata": preset(settings=meta()),
            "values of any type": preset(
                settings=meta()
                + [
                    {"path": ["a", 0], "value": None},
                    {"path": ["b"], "value": {"x": [1, 2.5, "s", True]}},
                ]
            ),
        }.items():
            with self.subTest(name=name):
                self.ok(self.check(doc))

    def test_missing_unknown(self):
        for key in GOOD:
            with self.subTest(missing=key):
                self.only(self.check(without(GOOD, key)), "field.missing")
        self.only(self.check(preset(extra=1)), "field.unknown")
        self.only(self.check(preset(hardware={"gpu": "x"})), "field.unknown")
        self.only(self.check(preset(settings=[{"path": ["a"], "value": 1, "x": 1}])), "field.unknown")

    def test_type(self):
        cases = [
            preset(revision=True),
            preset(revision="1"),
            preset(revision=1.0),
            preset(title=5),
            preset(authors="alice"),
            preset(authors=[5]),
            preset(settings={}),
            preset(settings=[5]),
            preset(settings=[{"path": "a", "value": 1}]),
            preset(hardware=[]),
            preset(hardware={"vram_mib": 1.5}),
            preset(transport=5),
            preset(codec=5),
        ]
        for doc in cases:
            with self.subTest(doc=doc):
                self.only(self.check(doc), "field.type")

    def test_float_three_point_zero_is_not_an_integer(self):
        raw = enc(GOOD).replace(b'"revision": 1', b'"revision": 3.0')
        self.only(validate.check_preset(raw), "field.type")

    def test_length(self):
        cases = [
            preset(title=""),
            preset(title="x" * 81),
            preset(description="x" * 1001),
            preset(authors=[]),
            preset(authors=["a%d" % i for i in range(11)]),
            preset(changelog=""),
            preset(changelog="x" * 2001),
            preset(id="a" * 65),
            preset(headset_id="a" * 65),
            preset(tested_app_version="1." + "0" * 70),
            preset(hardware={"gpu_model": ""}),
        ]
        for doc in cases:
            with self.subTest(doc=str(doc)[:80]):
                self.only(self.check(doc), "field.length")

    def test_title_bound_counts_code_points(self):
        self.ok(self.check(preset(title="é" * 80)))
        self.only(self.check(preset(title="é" * 81)), "field.length")

    def test_range(self):
        for doc in (
            preset(revision=0),
            preset(revision=1000001),
            preset(hardware={"vram_mib": 0}),
            preset(hardware={"vram_mib": 1048577}),
            preset(hardware={"ram_mib": 16777217}),
        ):
            with self.subTest(doc=doc):
                self.only(self.check(doc), "field.range")
        self.ok(self.check(preset(revision=1000000)))

    def test_pattern(self):
        for doc in (
            preset(id="Bad_Id"),
            preset(id="a--b"),
            preset(id="-a"),
            preset(headset_id="galaxy-xr"),
            preset(headset_id="Galaxy"),
            preset(tested_app_version="1.0"),
            preset(tested_app_version="01.0.0"),
            preset(tested_app_version="1.0.0+x"),
            preset(app_version_min="v1.0.0"),
            preset(authors=["a--b"]),
            preset(authors=["a-"]),
        ):
            with self.subTest(doc=str(doc)[:80]):
                self.only(self.check(doc), "field.pattern")

    def test_enum(self):
        for doc in (
            preset(transport="video"),
            preset(tested_streaming_host="steamvr"),
            preset(codec="VP9"),
            preset(gpu_vendor="NVIDIA"),
            preset(hardware={"band": "7ghz"}),
            preset(hardware={"pc_uplink": "lan"}),
        ):
            with self.subTest(doc=str(doc)[:80]):
                self.only(self.check(doc), "field.enum")

    def test_control_character(self):
        for doc in (
            preset(title="a\x07b"),
            preset(title="a\nb"),
            preset(title="a‮b"),
            preset(title="a⁦b"),
            preset(title="a﻿b"),
            preset(description="a\x00b"),
            preset(description="a\rb"),
            preset(changelog="a‪b"),
            preset(hardware={"gpu_model": "a\tb"}),
        ):
            with self.subTest(doc=str(doc)[:80]):
                self.only(self.check(doc), "field.control_character")
        self.ok(self.check(preset(description="a\nb", changelog="x\ny")))

    def test_duplicate_item(self):
        self.only(self.check(preset(authors=["a", "b", "a"])), "field.duplicate_item")

    def test_where_points_at_the_field(self):
        f = self.check(preset(title=""))[0]
        self.assertEqual((f.file, f.where), ("", "/title"))
        f = self.check(preset(authors=["a", "a"]))[0]
        self.assertEqual(f.where, "/authors/1")

    def test_finding_text_is_ascii(self):
        f = self.check(preset(title="x‮" * 3))[0]
        self.assertTrue((f.detail + f.where).isascii())


# ------------------------------------------------------------------ preset cross-field


class PresetRuleTests(Base):
    def check(self, doc):
        return validate.check_preset(enc(doc))

    def test_codec_transport_conflict(self):
        for doc in (
            preset(transport="Video", codec=None),
            preset(transport="PyroWave", codec="Hevc", settings=meta("PyroWave", None)),
            preset(transport="Astc", codec="H264", settings=meta("Astc", None)),
        ):
            with self.subTest(doc=doc["transport"]):
                self.only(self.check(doc), "preset.codec_transport_conflict")

    def test_version_bounds_conflict(self):
        for doc in (
            preset(app_version_min="2.0.0", app_version_max_exclusive="1.0.0", tested_app_version="1.5.0"),
            preset(app_version_min="1.0.0", app_version_max_exclusive="1.0.0", tested_app_version="1.0.0"),
            preset(app_version_min="2.0.0", tested_app_version="1.9.9"),
            preset(app_version_max_exclusive="2.0.0", tested_app_version="2.0.0"),
            preset(app_version_max_exclusive="2.0.0", tested_app_version="2.0.1"),
            preset(app_version_min="1.0.0", tested_app_version="1.0.0-rc.1"),
            preset(app_version_min="2.0.0", app_version_max_exclusive="1.0.0"),
        ):
            with self.subTest(doc=str(doc)[:100]):
                self.only(self.check(doc), "preset.version_bounds_conflict")

    def test_version_bounds_ok(self):
        for doc in (
            preset(app_version_min="1.0.0", tested_app_version="1.0.0"),
            preset(app_version_max_exclusive="2.0.0", tested_app_version="1.99.99"),
            preset(app_version_min="1.0.0-alpha", tested_app_version="1.0.0-alpha.1"),
            preset(app_version_min="1.0.0-2", app_version_max_exclusive="1.0.0-alpha", tested_app_version="1.0.0-9"),
            preset(app_version_max_exclusive="1.0.0", tested_app_version="1.0.0-rc.1"),
        ):
            with self.subTest(doc=str(doc)[:100]):
                self.ok(self.check(doc))

    def test_semver_precedence(self):
        chain = [
            "0.9.9",
            "1.0.0-0",
            "1.0.0-2",
            "1.0.0-10",
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
            "1.0.1",
            "1.1.0",
            "2.0.0",
            "10.0.0",
        ]
        for i, a in enumerate(chain):
            for j, b in enumerate(chain):
                with self.subTest(a=a, b=b):
                    expected = (i > j) - (i < j)
                    self.assertEqual(validate.semver_cmp(a, b), expected)

    def test_too_many_settings(self):
        many = padded(513)
        self.only(self.check(preset(settings=many)), "preset.too_many_settings")
        self.ok(self.check(preset(settings=padded(512))))


class SettingsPathTests(Base):
    def check(self, *paths, entries=None):
        body = entries if entries is not None else settings(*paths)
        return validate.check_preset(enc(preset(settings=body + meta())))

    def test_path_empty(self):
        self.only(self.check([]), "settings.path_empty")

    def test_path_too_deep(self):
        self.only(self.check(["a"] * 17), "settings.path_too_deep")
        self.ok(self.check(["a"] * 16))

    def test_segment_invalid(self):
        for seg in ("", True, False, 1.5, -1, 2**31, None, ["a"], {"a": 1}, "x" * 129, "é" * 65):
            with self.subTest(seg=repr(seg)[:30]):
                self.only(self.check(["video", seg]), "settings.path_segment_invalid")

    def test_segment_bounds_ok(self):
        self.ok(self.check(["video", "x" * 128]))
        self.ok(self.check(["video", "é" * 64]))
        self.ok(self.check(["video", 2**31 - 1]))
        self.ok(self.check(["video", 0]))
        self.ok(self.check(["video", "a.b.c"]))

    def test_string_zero_and_index_zero_differ(self):
        self.ok(self.check(["arr", "0"], ["arr", 0]))

    def test_duplicate_path(self):
        self.only(self.check(["video", "a"], ["video", "b"], ["video", "a"]), "settings.duplicate_path")
        f = self.check(["video", "a"], ["video", "b"], ["video", "a"])[0]
        self.assertEqual(f.where, "/settings/2")

    def test_overlapping_path(self):
        self.only(self.check(["video", "a"], ["video", "a", "b"]), "settings.overlapping_path")
        self.only(self.check(["video", "a", "b"], ["video", "a"]), "settings.overlapping_path")
        self.ok(self.check(["video", "a"], ["video", "ab"]))

    @staticmethod
    def policy():
        return json.loads((TOOLS / "path_policy.json").read_text(encoding="utf-8"))

    @staticmethod
    def rule_paths(rule):
        """(paths the rule must flag, paths it must leave alone) for one policy rule."""
        if "prefix" in rule:
            prefix = rule["prefix"]
            below = [prefix + ["child"], prefix + ["a", "b"]]
            return (below, [prefix]) if rule.get("below_only") else ([prefix] + below, [])
        if "segment" in rule:
            s = rule["segment"]
            return [["video", s], [s, "x"], ["a", s, "b"]], []
        n = rule["last_segment"]
        return [["video", n], ["a", "b", n]], [[n, "x"]]

    def test_every_policy_rule_is_enforced(self):
        policy = self.policy()
        self.assertTrue(policy["denied"] and policy["retired"])
        for kind, code in (("denied", "settings.path_denied"), ("retired", "settings.path_retired")):
            for rule in policy[kind]:
                hits, misses = self.rule_paths(rule)
                for path in hits:
                    with self.subTest(kind=kind, path=path):
                        result = self.check(path)
                        self.assertEqual(codes(result), [code], result)
                        self.assertEqual(result[0].detail, rule["reason"])
                        self.assertEqual(result[0].where, "/settings/0")
                for path in misses:
                    with self.subTest(kind=kind, allowed=path):
                        self.ok(self.check(path))

    def test_every_covering_policy_rule_flags_its_ancestors(self):
        policy = self.policy()
        for kind in ("denied", "retired"):
            for rule in policy[kind]:
                if "prefix" not in rule or rule.get("covers") is False:
                    continue
                prefix = rule["prefix"]
                for k in range(1, len(prefix)):
                    # An ancestor that another rule already matches (for example a
                    # retired rule for the parent switch) reports that rule instead.
                    if any("prefix" in other and not other.get("below_only")
                           and prefix[:k][:len(other["prefix"])] == other["prefix"]
                           for other in policy["denied"] + policy["retired"]):
                        continue
                    with self.subTest(kind=kind, ancestor=prefix[:k]):
                        self.only(self.check(prefix[:k]), "settings.path_covers_denied")

    def test_policy_rule_kinds_are_the_known_ones(self):
        known = {"prefix", "segment", "last_segment", "reason", "replaced_by", "below_only", "covers"}
        for kind in ("denied", "retired"):
            for rule in self.policy()[kind]:
                self.assertLessEqual(set(rule), known, rule)
                self.assertEqual(sum(k in rule for k in ("prefix", "segment", "last_segment")), 1, rule)
        for rule in self.policy()["retired"]:
            if rule["replaced_by"] is None:
                # A removed setting has no successor; its reason says so.
                self.assertTrue(rule["reason"].startswith("removed: "), rule)
            else:
                self.assertEqual(rule["reason"], f"setting was replaced by {rule['replaced_by']}")

    def test_below_only_rule(self):
        self.ok(self.check(["headset", "face_tracking"]))
        for path in (["headset", "face_tracking", "content"], ["headset", "face_tracking", "x", "y"]):
            with self.subTest(path=path):
                self.only(self.check(path), "settings.path_retired")

    def test_covers_false_rules_do_not_flag_ancestors(self):
        self.ok(self.check(["headset", "eye_tracking", "content"]))
        self.ok(self.check(["headset", "eye_tracking"]))
        self.ok(self.check(["headset", "face_tracking"]))
        self.only(self.check(["headset"]), "settings.path_covers_denied")
        # the same rules still refuse the path itself and everything below it
        self.only(self.check(["headset", "eye_tracking", "content", "sink"]), "settings.path_retired")
        self.only(self.check(["headset", "eye_tracking", "content", "sources", "x"]), "settings.path_retired")

    def test_last_segment_rule(self):
        for path in (["video", "gui_collapsed"], ["a", "b", "c", "gui_collapsed"]):
            with self.subTest(path=path):
                result = self.check(path)
                self.only(result, "settings.path_denied")
                self.assertEqual(result[0].detail, "dashboard layout state, not a setting")
        self.ok(self.check(["gui_collapsed", "child"]))
        self.ok(self.check(["video", "gui_collapsed", 0]))

    def test_retired_detail_names_the_replacement(self):
        cases = {
            ("sink",): "setting was replaced by headset.eye_tracking",
            ("video", "pyrowave_max_bitrate_mbps"): "setting was replaced by video.bitrate",
            ("audio", "game_audio", "content", "device"): "setting was replaced by audio.device_source",
            ("x", "eye_tracking_osc_override"): "setting was replaced by headset.eye_tracking.content.forward_to_vrchat",
        }
        for path, text in cases.items():
            with self.subTest(path=path):
                result = self.check(list(path))
                self.only(result, "settings.path_retired")
                self.assertEqual(result[0].detail, text)

    def test_denied_precedes_retired(self):
        self.only(self.check(["sink", "password"]), "settings.path_denied")
        self.only(self.check(["x", "eye_tracking_osc_override"]), "settings.path_retired")

    def test_eye_and_face_settings_are_allowed(self):
        for path in (
            ["headset", "eye_tracking"],
            ["headset", "eye_tracking", "content", "forward_to_vrchat"],
            ["headset", "eye_tracking", "content", "share_with_pc_applications"],
            ["headset", "face_tracking"],
        ):
            with self.subTest(path=path):
                self.ok(self.check(path))
        self.ok(self.check(["headset", "eye_tracking"], ["headset", "face_tracking"]))

    def test_headset_ancestor_covers_still_denied_profile(self):
        self.only(self.check(["headset"]), "settings.path_covers_denied")
        self.only(self.check(["headset", "profile"]), "settings.path_denied")

    def test_matching_is_exact_and_case_sensitive(self):
        self.ok(self.check(["video", "Password"]))
        self.ok(self.check(["video", "passwords"]))
        self.ok(self.check(["headset", "profile_x"]))
        self.ok(self.check(["Sink", "a"]))
        self.ok(self.check(["headset", 0, "profile"]))

    def test_covers_denied(self):
        for path in (["headset"], ["connection"], ["audio"], ["video"], ["video", "foveated_encoding"],
                     ["audio", "game_audio"], ["audio", "game_audio", "content"]):
            with self.subTest(path=path):
                self.only(self.check(path), "settings.path_covers_denied")
        self.ok(self.check(["headset", "other"]))
        self.ok(self.check(["headset", "eye_tracking", "content"]))

    def test_entry_where_and_array_order(self):
        result = self.check(["video", "a"], ["connection", "streaming_host"])
        self.assertEqual([(f.code, f.where) for f in result], [("settings.path_denied", "/settings/1")])

    def test_pair_checks_skipped_when_an_entry_fails(self):
        result = self.check(["headset", "profile"], ["video", "a"], ["video", "a"])
        self.only(result, "settings.path_denied")

    def test_entry_structure(self):
        self.only(self.check(entries=[{"path": ["a"]}]), "field.missing")
        self.only(self.check(entries=[{"value": 1}]), "field.missing")

    def value_check(self, path, value):
        return self.check(entries=[{"path": path, "value": value}])

    def test_value_walk_denied_and_retired(self):
        cases = [
            (["headset", "other"], {"a": {"b": {"password": "p"}}}, "settings.path_denied"),
            (["video", "x"], {"password": "p"}, "settings.path_denied"),
            (["video", "x"], {"ssid": "p", "a": 1}, "settings.path_denied"),
            (["video", "x"], [{"a": [{"token": 1}]}], "settings.path_denied"),
            (["video", "x"], {"trusted_clients": []}, "settings.path_denied"),
            (["video", "x"], {"eye_tracking_osc_override": 1}, "settings.path_retired"),
            (["video", "x"], [[{"eye_tracking_osc_override": 1}]], "settings.path_retired"),
        ]
        for path, value, code in cases:
            with self.subTest(path=path, value=value):
                result = self.value_check(path, value)
                self.only(result, code)
                self.assertEqual(result[0].where, "/settings/0/value")

    def test_value_cannot_smuggle_an_ancestor_path(self):
        # an ancestor of a denied rule is refused by its path before the value is read
        for path in (["headset"], ["connection"], ["audio"], ["video", "foveated_encoding"]):
            with self.subTest(path=path):
                self.only(self.value_check(path, {"x": 1}), "settings.path_covers_denied")
        self.only(self.value_check(["sink"], 1), "settings.path_retired")

    def test_value_walk_does_not_flag_allowed_keys(self):
        self.ok(self.value_check(["video", "x"], {"a": [1, {"b": None}], "profile": 1}))
        self.ok(self.value_check(["headset", "eye_tracking"], {"content": {"forward_to_vrchat": True}}))
        self.ok(self.value_check(["video", "x"], {"Password": 1}))

    def test_value_walk_strings_and_scalars_are_not_keys(self):
        self.ok(self.value_check(["video", "x"], "password"))
        self.ok(self.value_check(["video", "x"], ["password", "token"]))

    def test_value_walk_where_names_the_entry(self):
        entries = settings(["video", "a"]) + [{"path": ["video", "b"], "value": {"secret": 1}}]
        result = self.check(entries=entries)
        self.only(result, "settings.path_denied")
        self.assertEqual(result[0].where, "/settings/1/value")

    def test_value_walk_failure_skips_pair_checks(self):
        entries = [
            {"path": ["video", "a"], "value": {"password": 1}},
            {"path": ["video", "b"], "value": 1},
            {"path": ["video", "b"], "value": 2},
        ]
        self.only(self.check(entries=entries), "settings.path_denied")

    def test_deep_value_is_walked(self):
        value = "x"
        for _ in range(12):
            value = {"k": value}
        value = {"k": value, "ssid": 1}
        self.only(self.value_check(["video", "x"], value), "settings.path_denied")

    def test_control_character_segment(self):
        for seg in ("a\x07b", "a\nb", "a‮b", "a\x00"):
            with self.subTest(seg=repr(seg)):
                result = self.check(["video", seg])
                self.only(result, "settings.path_segment_invalid")
                self.assertEqual(result[0].where, "/settings/0")


    def test_value_walk_uses_the_same_rule_kinds(self):
        eye = ["headset", "eye_tracking"]
        self.ok(self.value_check(eye, {"content": {"forward_to_vrchat": True}}))
        # an array index is a segment, so a prefix rule no longer matches below it
        self.ok(self.value_check(eye, {"content": [{"sink": 1}]}))
        for value in ({"content": {"sink": 1}}, {"content": {"sources": []}}):
            with self.subTest(value=value):
                result = self.value_check(eye, value)
                self.only(result, "settings.path_retired")
                self.assertEqual(result[0].where, "/settings/0/value")
        face = ["headset", "face_tracking"]
        self.ok(self.value_check(face, True))
        self.ok(self.value_check(face, [1, 2]))
        self.only(self.value_check(face, {"x": 1}), "settings.path_retired")
        for value in ({"gui_collapsed": True}, {"a": {"gui_collapsed": 1}}):
            with self.subTest(value=value):
                self.only(self.value_check(["video", "x"], value), "settings.path_denied")
        self.ok(self.value_check(["video", "x"], {"gui_collapsed_x": 1}))


# ------------------------------------------------------------------ explicit transport and codec


class MetadataTests(Base):
    def check(self, entries, **over):
        return validate.check_preset(enc(preset(settings=entries, **over)))

    def test_ok_combinations(self):
        extra = [{"path": ["video", "bitrate_mbps"], "value": 100}]
        for transport, codec in (
            ("Video", "H264"),
            ("Video", "Hevc"),
            ("Video", "AV1"),
            ("PyroWave", None),
            ("Astc", None),
        ):
            with self.subTest(transport=transport, codec=codec):
                over = dict(transport=transport, codec=codec)
                self.ok(self.check(meta(transport, codec), **over))
                self.ok(self.check(extra + meta(transport, codec), **over))

    def test_entry_order_does_not_matter(self):
        self.ok(self.check(list(reversed(meta()))))

    def test_transport_entry_missing(self):
        for entries in (meta()[1:], [{"path": ["video", "bitrate_mbps"], "value": 1}] + meta()[1:]):
            with self.subTest(entries=entries):
                result = self.check(entries)
                self.only(result, "preset.settings_metadata_missing")
                self.assertEqual(result[0].where, "/settings")

    def test_transport_entry_with_a_shorter_path_is_missing(self):
        entries = [{"path": ["video", "transport"], "value": "Video"}] + meta()[1:]
        self.only(self.check(entries), "preset.settings_metadata_missing")
        entries = [{"path": ["video", "transport", "variant", "x"], "value": "Video"}] + meta()[1:]
        self.only(self.check(entries), "preset.settings_metadata_missing")
        entries = [{"path": ["video", "transport", 0], "value": "Video"}] + meta()[1:]
        self.only(self.check(entries), "preset.settings_metadata_missing")

    def test_codec_entry_missing_for_video(self):
        for codec in ("H264", "Hevc", "AV1"):
            with self.subTest(codec=codec):
                result = self.check(meta()[:1], codec=codec)
                self.only(result, "preset.settings_metadata_missing")
                self.assertEqual(result[0].where, "/settings")

    def test_both_entries_missing_report_transport_first(self):
        result = self.check([])
        self.assertEqual(codes(result), ["preset.settings_metadata_missing"] * 2)
        self.assertIn("transport", result[0].detail)
        self.assertIn("codec", result[1].detail)

    def test_transport_conflict(self):
        for value in ("PyroWave", "video", "Astc", "", 1, True, None, ["Video"], {"a": 1}):
            with self.subTest(value=value):
                entries = [{"path": ["video", "transport", "variant"], "value": value}] + meta()[1:]
                result = self.check(entries)
                self.only(result, "preset.settings_metadata_conflict")
                self.assertEqual(result[0].where, "/settings/0/value")

    def test_transport_conflict_against_pyrowave_metadata(self):
        result = self.check(meta("Video", None), transport="PyroWave", codec=None)
        self.only(result, "preset.settings_metadata_conflict")

    def test_codec_conflict(self):
        for value in ("H264", "AV1", "hevc", 1, None, False):
            with self.subTest(value=value):
                entries = meta()[:1] + [{"path": ["video", "preferred_codec", "variant"], "value": value}]
                result = self.check(entries)
                self.only(result, "preset.settings_metadata_conflict")
                self.assertEqual(result[0].where, "/settings/1/value")

    def test_codec_entry_with_pyrowave_or_astc_is_a_conflict(self):
        for transport in ("PyroWave", "Astc"):
            with self.subTest(transport=transport):
                entries = meta(transport, None) + [
                    {"path": ["video", "preferred_codec", "variant"], "value": "Hevc"}
                ]
                result = self.check(entries, transport=transport, codec=None)
                self.only(result, "preset.settings_metadata_conflict")
                self.assertEqual(result[0].where, "/settings/1/value")

    def test_pyrowave_and_astc_without_codec_entry_are_ok(self):
        for transport in ("PyroWave", "Astc"):
            with self.subTest(transport=transport):
                self.ok(self.check(meta(transport, None), transport=transport, codec=None))

    def test_transport_conflict_precedes_codec_conflict(self):
        entries = [
            {"path": ["video", "preferred_codec", "variant"], "value": "H264"},
            {"path": ["video", "transport", "variant"], "value": "Astc"},
        ]
        result = self.check(entries)
        self.assertEqual(codes(result), ["preset.settings_metadata_conflict"] * 2)
        self.assertEqual([f.where for f in result], ["/settings/1/value", "/settings/0/value"])

    def test_settings_violation_is_reported_before_metadata(self):
        entries = [{"path": ["connection", "streaming_host"], "value": "SteamVr"}]
        result = self.check(entries)
        self.assertEqual(codes(result), ["settings.path_denied", "preset.settings_metadata_missing", "preset.settings_metadata_missing"])

    def test_cross_field_precedes_settings_and_metadata(self):
        entries = [{"path": ["connection", "streaming_host"], "value": "x"}]
        result = self.check(entries, transport="Video", codec=None)
        self.assertEqual(
            codes(result),
            ["preset.codec_transport_conflict", "settings.path_denied", "preset.settings_metadata_missing"],
        )

    def test_codec_null_with_video_does_not_add_a_codec_finding(self):
        self.only(self.check(meta(), codec=None), "preset.codec_transport_conflict")

    def test_no_metadata_findings_when_settings_or_transport_are_invalid(self):
        self.only(self.check({}), "field.type")
        self.only(self.check([5]), "field.type")
        self.only(self.check(meta(), transport="video"), "field.enum")
        self.only(self.check(padded(513)), "preset.too_many_settings")

    def test_settings_metadata_in_a_bundle_and_repo(self):
        bad = preset(id="zeta", settings=[])
        result = validate.check_bundle(make_bundle([GOOD, bad]))
        self.assertEqual(codes(result), ["preset.settings_metadata_missing"] * 2)
        self.assertEqual(result[0].where, "/presets/1/settings")
        root = make_repo(self.tmp / "r", [bad])
        result = validate.check_repo(root)
        self.assertEqual(codes(result), ["preset.settings_metadata_missing"] * 2)
        self.assertEqual({f.file for f in result}, {"presets/galaxy_xr/zeta.json"})


# ------------------------------------------------------------------ repository


class RepoTests(Base):
    def repo(self, name="r", presets=(), source=GOOD_SOURCE):
        return make_repo(self.tmp / name, presets, source)

    def test_ok(self):
        root = self.repo(presets=[GOOD, preset(id="other", headset_id="quest_3")])
        write(root, "presets/.gitkeep", b"")
        write(root, "presets/README.md", b"notes")
        write(root, "presets/galaxy_xr/.gitkeep", b"")
        write(root, "presets/empty_hs/.gitkeep", b"")
        self.ok(validate.check_repo(root))

    def test_gitkeep_only_headset_directory(self):
        root = self.repo()
        write(root, "presets/galaxy_xr/.gitkeep", b"")
        self.ok(validate.check_repo(root))

    def test_empty_source_without_presets_dir(self):
        self.ok(validate.check_repo(self.repo()))

    def test_source_missing(self):
        self.only(validate.check_repo(self.repo(source=None)), "repo.source_missing")

    def test_source_findings_carry_file(self):
        root = self.repo(source={**GOOD_SOURCE, "license": "bad license"})
        f = validate.check_repo(root)
        self.only(f, "field.pattern")
        self.assertEqual(f[0].file, "source.json")

    def test_unexpected_file(self):
        root = self.repo(presets=[GOOD])
        cases = {
            "presets/notes.txt": b"x",
            "presets/galaxy_xr/readme.md": b"x",
            "presets/galaxy_xr/.gitignore": b"",
            "presets/galaxy_xr/.gitkeep/x.json": b"{}",
            "presets/galaxy_xr/deep/x.json": b"{}",
            "presets/Bad-Dir/x.json": b"{}",
        }
        for rel, data in cases.items():
            with self.subTest(rel=rel):
                root2 = self.repo(name="u" + str(abs(hash(rel))), presets=[GOOD])
                write(root2, rel, data)
                result = validate.check_repo(root2)
                self.only(result, "repo.unexpected_file")
        self.ok(validate.check_repo(root))

    def test_symlink(self):
        root = self.repo(presets=[GOOD])
        target = self.tmp / "outside.json"
        target.write_bytes(enc(preset(id="linked")))
        try:
            os.symlink(target, root / "presets" / "galaxy_xr" / "linked.json")
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"symlinks unavailable: {e}")
        result = validate.check_repo(root)
        self.only(result, "repo.symlink")
        self.assertEqual(result[0].file, "presets/galaxy_xr/linked.json")

    def test_source_symlink(self):
        root = self.repo(source=None)
        target = self.tmp / "real_source.json"
        target.write_bytes(enc(GOOD_SOURCE))
        try:
            os.symlink(target, root / "source.json")
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"symlinks unavailable: {e}")
        self.only(validate.check_repo(root), "repo.symlink")

    def test_too_many_presets(self):
        root = self.repo()
        for i in range(2001):
            put_preset(root, preset(id="p%04d" % i))
        self.only(validate.check_repo(root), "repo.too_many_presets")

    def test_2000_presets_ok(self):
        root = self.repo()
        for i in range(2000):
            put_preset(root, preset(id="p%04d" % i))
        self.ok(validate.check_repo(root))

    def test_id_filename_mismatch(self):
        root = self.repo()
        put_preset(root, GOOD, name="other-name")
        result = validate.check_repo(root)
        self.only(result, "preset.id_filename_mismatch")
        self.assertEqual(result[0].file, "presets/galaxy_xr/other-name.json")

    def test_headset_dir_mismatch(self):
        root = self.repo()
        put_preset(root, GOOD, headset="quest_3")
        self.only(validate.check_repo(root), "preset.headset_dir_mismatch")

    def test_duplicate_id(self):
        root = self.repo(presets=[GOOD, preset(headset_id="quest_3")])
        result = validate.check_repo(root)
        self.only(result, "preset.duplicate_id")
        self.assertEqual(result[0].file, "presets/quest_3/balanced.json")

    def test_json_layer_failure_is_one_finding_for_the_file(self):
        root = self.repo(presets=[GOOD])
        write(root, "presets/galaxy_xr/broken.json", b'{"id": "broken", "id": "x"}')
        result = validate.check_repo(root)
        self.only(result, "json.duplicate_key")
        self.assertEqual(result[0].file, "presets/galaxy_xr/broken.json")

    def test_preset_findings_carry_file_and_where(self):
        root = self.repo()
        put_preset(root, preset(title=""))
        f = validate.check_repo(root)
        self.only(f, "field.length")
        self.assertEqual((f[0].file, f[0].where), ("presets/galaxy_xr/balanced.json", "/title"))

    def test_preset_over_64kib_in_repo(self):
        root = self.repo()
        write(root, "presets/galaxy_xr/big.json", b" " * 65537)
        self.only(validate.check_repo(root), "json.too_large")

    def test_too_many_presets_are_not_parsed(self):
        root = self.repo()
        for i in range(2001):
            write(root, "presets/galaxy_xr/p%04d.json" % i, b"{")
        self.only(validate.check_repo(root), "repo.too_many_presets")
        # up to the limit every file is still parsed
        root2 = self.repo(name="r2")
        for i in range(2000):
            write(root2, "presets/galaxy_xr/p%04d.json" % i, b"{")
        result = validate.check_repo(root2)
        self.assertEqual(len(result), 2000)
        self.assertEqual({f.code for f in result}, {"json.invalid_syntax"})

    def test_findings_within_a_file_follow_the_spec_order(self):
        base = make_repo(self.tmp / "base", [GOOD])
        cur = make_repo(self.tmp / "cur", [GOOD])
        odd = preset(title="", settings=settings(["headset", "profile"]) + meta())
        write(cur, "presets/quest_3/other.json", odd)
        result = validate.check_repo(cur, base)
        self.assertEqual(
            [(f.file, f.code) for f in result],
            [
                ("presets/quest_3/other.json", "field.length"),
                ("presets/quest_3/other.json", "settings.path_denied"),
                ("presets/quest_3/other.json", "preset.id_filename_mismatch"),
                ("presets/quest_3/other.json", "preset.headset_dir_mismatch"),
                ("presets/quest_3/other.json", "preset.duplicate_id"),
                ("presets/quest_3/other.json", "revision.same_revision_changed"),
            ],
        )

    def test_hostile_file_names_are_escaped(self):
        root = self.repo()
        real = write(self.tmp / "real", "g.json", GOOD)
        names = [
            "presets/galaxy_xr/a\nb\x1b[31m::error::x.json",
            "presets/galaxy_xr/bad\udcff.json",
            "presets/galaxy_xr/‮é.json",
        ]
        fake = ([(n, str(real), "galaxy_xr") for n in names], [validate._f("repo.unexpected_file", "x", file=names[0])])
        with mock.patch.object(validate, "_scan_presets", return_value=fake):
            result = validate.check_repo(root)
        self.assertTrue(result)
        for f in result:
            for text in (f.file, f.code, f.detail, f.where):
                self.assertTrue(text.isascii() and text.isprintable(), repr(text))
        self.assertIn("a\\x0ab\\x1b[31m::error::x.json", {f.file.split("/")[-1] for f in result})
        self.assertIn("presets/galaxy_xr/bad\\udcff.json", {f.file for f in result})
        self.assertIn("preset.id_filename_mismatch", codes(result))

    def test_finding_helpers_escape_file(self):
        f = validate._f("c", "d", "/w", file="a\nb\x1b")
        self.assertEqual(f.file, "a\\x0ab\\x1b")
        g = validate._with_file(validate.Finding("", "c", "d", ""), "x\ny\udc80")
        self.assertEqual(g.file, "x\\x0ay\\udc80")
        raw = validate.Finding("p\nq", "c", "d\x1b", "w\r")
        cooked = validate._printable(raw)
        self.assertEqual(cooked, validate._printable(cooked))
        self.assertTrue(cooked.file.isprintable() and cooked.detail.isprintable() and cooked.where.isprintable())


class DeterminismTests(Base):
    def build(self, name, order):
        root = make_repo(self.tmp / name)
        items = {
            "a": preset(id="a", title=""),
            "b": preset(id="b", codec=None),
            "c": preset(id="c", settings=settings(["headset", "profile"]) + meta()),
            "d": preset(id="d", headset_id="quest_3"),
        }
        for key in order:
            put_preset(root, items[key])
        write(root, "presets/galaxy_xr/stray.txt", b"x")
        return root

    def test_same_result_regardless_of_creation_order(self):
        a = validate.check_repo(self.build("one", "abcd"))
        b = validate.check_repo(self.build("two", "dcba"))
        self.assertEqual(a, b)
        self.assertEqual(a, validate.check_repo(self.tmp / "one"))
        self.assertEqual([f.file for f in a], sorted(f.file for f in a))
        self.assertGreaterEqual(len(a), 4)


# ------------------------------------------------------------------ revision rules


class RevisionTests(Base):
    def pair(self, base_presets, cur_presets):
        base = make_repo(self.tmp / "base", base_presets)
        cur = make_repo(self.tmp / "cur", cur_presets)
        return validate.check_repo(cur, base)

    def test_new_not_one(self):
        self.only(self.pair([], [preset(revision=2)]), "revision.new_not_one")

    def test_same_revision_changed(self):
        self.only(self.pair([GOOD], [preset(title="Changed")]), "revision.same_revision_changed")

    def test_decreased(self):
        self.only(self.pair([preset(revision=3)], [preset(revision=2, title="Changed")]), "revision.decreased")

    def test_skipped(self):
        self.only(self.pair([GOOD], [preset(revision=3, title="Changed")]), "revision.skipped")

    def test_no_content_change(self):
        self.only(self.pair([GOOD], [preset(revision=2)]), "revision.no_content_change")

    def test_ok_cases(self):
        self.ok(self.pair([GOOD], [preset(revision=2, title="Changed")]))
        self.ok(self.pair([GOOD], [GOOD]))
        self.ok(self.pair([GOOD], []))
        self.ok(self.pair([], [GOOD]))
        self.ok(self.pair([GOOD], [GOOD, preset(id="fresh")]))

    def test_id_is_unique_across_headsets(self):
        moved = preset(headset_id="quest_3")
        self.only(self.pair([GOOD], [moved]), "revision.same_revision_changed")

    def test_findings_carry_file(self):
        f = self.pair([GOOD], [preset(revision=2)])
        self.assertEqual(f[0].file, "presets/galaxy_xr/balanced.json")

    def test_not_checked_without_base_root(self):
        self.ok(validate.check_repo(make_repo(self.tmp / "solo", [preset(revision=5)])))

    def test_unusable_base_raises(self):
        base = make_repo(self.tmp / "base")
        write(base, "presets/galaxy_xr/bad.json", b"[]")
        cur = make_repo(self.tmp / "cur", [GOOD])
        with self.assertRaises(validate.BaseTreeError):
            validate.check_repo(cur, base)


# ------------------------------------------------------------------ bundle


class BundleTests(Base):
    def other(self):
        return preset(id="zeta", headset_id="quest_3")

    def test_ok(self):
        self.ok(validate.check_bundle(make_bundle([GOOD, self.other()])))
        self.ok(validate.check_bundle(make_bundle([])))

    def test_sorted_by_headset_then_id(self):
        presets = [preset(id="b", headset_id="a_hs"), preset(id="a", headset_id="b_hs")]
        self.ok(validate.check_bundle(make_bundle(presets)))
        self.only(validate.check_bundle(make_bundle(presets[::-1])), "bundle.not_sorted")

    def test_unsupported_format_version(self):
        for value in (2, "1", True, jsoncore.Num("1.0")):
            with self.subTest(value=value):
                data = make_bundle([GOOD], format_version=value, source_commit="bad")
                self.only(validate.check_bundle(data), "bundle.unsupported_format_version")

    def test_too_many_presets(self):
        presets = [preset(id="p%04d" % i) for i in range(2001)]
        self.only(validate.check_bundle(make_bundle(presets)), "bundle.too_many_presets")
        self.ok(validate.check_bundle(make_bundle(presets[:2000])))

    def test_not_canonical(self):
        pretty = json.dumps(json.loads(make_bundle([GOOD])), indent=2).encode()
        self.only(validate.check_bundle(pretty), "bundle.not_canonical")
        self.only(validate.check_bundle(make_bundle([GOOD]) + b"\n"), "bundle.not_canonical")

    def test_duplicate_id(self):
        presets = [preset(id="same", headset_id="a_hs"), preset(id="same", headset_id="b_hs")]
        result = validate.check_bundle(make_bundle(presets))
        self.only(result, "preset.duplicate_id")
        self.assertEqual(result[0].where, "/presets/1/id")

    def test_embedded_preset_error_carries_index(self):
        result = validate.check_bundle(make_bundle([GOOD, preset(id="zeta", title="")]))
        self.only(result, "field.length")
        self.assertEqual(result[0].where, "/presets/1/title")

    def test_embedded_preset_rules(self):
        bad = preset(id="zeta", settings=settings(["connection", "streaming_host"]) + meta())
        self.only(validate.check_bundle(make_bundle([GOOD, bad])), "settings.path_denied")
        bad = preset(id="zeta", transport="Video", codec=None)
        self.only(validate.check_bundle(make_bundle([GOOD, bad])), "preset.codec_transport_conflict")

    def test_revision_is_not_compared_in_a_bundle(self):
        self.ok(validate.check_bundle(make_bundle([preset(revision=7)])))

    def test_envelope_fields(self):
        cases = [
            ("field.pattern", dict(source_commit="abc")),
            ("field.pattern", dict(generated_at="2026-02-30T00:00:00Z")),
            ("field.pattern", dict(generated_at="2026-01-02 03:04:05")),
            ("field.pattern", dict(generated_at="2026-01-02T24:00:00Z")),
            ("field.pattern", dict(source_version="1.0")),
            ("field.type", dict(presets={})),
            ("field.unknown", dict(extra=1)),
        ]
        for code, over in cases:
            with self.subTest(over=over):
                self.only(validate.check_bundle(make_bundle([GOOD], **over)), code)
        doc = json.loads(make_bundle([GOOD]))
        del doc["presets"]
        self.only(validate.check_bundle(jsoncore.canonical_bytes(doc)), "field.missing")


# ------------------------------------------------------------------ scores


class ScoresTests(Base):
    def setUp(self):
        super().setUp()
        self.a = preset(id="alpha")
        self.b = preset(id="beta", revision=2)
        self.catalog = make_bundle([self.a, self.b])

    def scores(self, entries=None, **over):
        entries = entries if entries is not None else [entry_for(self.a), entry_for(self.b)]
        return make_scores(entries, self.catalog, **over)

    def test_ok_with_and_without_catalog(self):
        self.ok(validate.check_scores(self.scores(), self.catalog))
        self.ok(validate.check_scores(self.scores()))
        self.ok(validate.check_scores(make_scores([entry_for(self.a, n=2, sum=8, histogram=[0, 0, 1, 0, 1])])))

    def test_unrated_entries_are_listed(self):
        self.ok(validate.check_scores(self.scores(), self.catalog))

    def test_unsupported_format_version(self):
        for value in (2, "1", True, jsoncore.Num("1.0")):
            with self.subTest(value=value):
                data = self.scores(format_version=value, generated_at="bad")
                self.only(validate.check_scores(data, self.catalog), "scores.unsupported_format_version")

    def test_histogram_inconsistent(self):
        for over in (
            dict(n=3, sum=0, histogram=[0, 0, 0, 0, 0]),
            dict(n=2, sum=5, histogram=[0, 0, 1, 0, 1]),
            dict(n=0, sum=1, histogram=[0, 0, 0, 0, 0]),
        ):
            with self.subTest(over=over):
                result = validate.check_scores(self.scores([entry_for(self.a, **over), entry_for(self.b)]), self.catalog)
                self.only(result, "scores.histogram_inconsistent")
                self.assertEqual(result[0].where, "/entries/0")

    def test_not_sorted(self):
        data = self.scores([entry_for(self.b), entry_for(self.a)])
        self.only(validate.check_scores(data, self.catalog), "scores.not_sorted")
        data = self.scores([entry_for(self.a), entry_for(self.a), entry_for(self.b)])
        self.only(validate.check_scores(data, self.catalog), "scores.not_sorted")

    def test_catalog_hash_mismatch(self):
        data = self.scores(catalog_sha256="1" * 64)
        self.only(validate.check_scores(data, self.catalog), "scores.catalog_hash_mismatch")
        self.ok(validate.check_scores(data))  # no catalog given: no cross-check

    def test_entry_mismatch(self):
        cases = {
            "revision": [entry_for(self.a, revision=9), entry_for(self.b)],
            "preset hash": [entry_for(self.a, preset_sha256="2" * 64), entry_for(self.b)],
            "unknown id": [entry_for(self.a), entry_for(self.b), entry_for(preset(id="zzz"))],
            "missing entry": [entry_for(self.a)],
            "stale preset": [entry_for(preset(id="alpha", title="Other")), entry_for(self.b)],
        }
        for name, entries in cases.items():
            with self.subTest(name=name):
                self.only(validate.check_scores(self.scores(entries), self.catalog), "scores.entry_mismatch")

    def test_invalid_catalog_is_reported(self):
        result = validate.check_scores(self.scores(), b"[]")
        self.assertIn("json.root_not_object", codes(result))
        self.assertIn("scores.catalog_hash_mismatch", codes(result))

    def test_field_rules(self):
        cases = [
            ("field.length", entry_for(self.a, histogram=[0, 0, 0, 0])),
            ("field.range", entry_for(self.a, n=-1)),
            ("field.type", entry_for(self.a, sum=jsoncore.Num("1.5"))),
            ("field.type", entry_for(self.a, histogram=[0, 0, 0, 0, True])),
            ("field.pattern", entry_for(self.a, preset_sha256="XYZ")),
            ("field.pattern", entry_for(self.a, id="Bad_Id")),
            ("field.range", entry_for(self.a, revision=0)),
        ]
        for code, entry in cases:
            with self.subTest(code=code):
                self.only(validate.check_scores(make_scores([entry], self.catalog)), code)
        e = entry_for(self.a)
        e["extra"] = 1
        self.only(validate.check_scores(make_scores([e])), "field.unknown")
        e = entry_for(self.a)
        del e["n"]
        self.only(validate.check_scores(make_scores([e])), "field.missing")
        self.only(validate.check_scores(make_scores([], generated_at="x")), "field.pattern")

    def test_excluded_is_required_and_bounded_like_n(self):
        e = entry_for(self.a)
        del e["excluded"]
        result = validate.check_scores(make_scores([e, entry_for(self.b)], self.catalog), self.catalog)
        self.only(result, "field.missing")
        self.assertEqual(result[0].where, "/entries/0/excluded")
        for value in (jsoncore.Num("1.0"), jsoncore.Num("2.5"), True, False, "3", None, [1], {"a": 1}):
            with self.subTest(value=value):
                result = validate.check_scores(make_scores([entry_for(self.a, excluded=value)]))
                self.only(result, "field.type")
                self.assertEqual(result[0].where, "/entries/0/excluded")
        result = validate.check_scores(make_scores([entry_for(self.a, excluded=-1)]))
        self.only(result, "field.range")
        self.assertEqual(result[0].where, "/entries/0/excluded")
        e = entry_for(self.a)
        e["extra"] = 1
        self.only(validate.check_scores(make_scores([e])), "field.unknown")

    def test_excluded_does_not_enter_the_histogram_check(self):
        for excluded in (0, 1, 7, 2**53):
            with self.subTest(excluded=excluded):
                entries = [entry_for(self.a, excluded=excluded), entry_for(self.b, excluded=3)]
                self.ok(validate.check_scores(self.scores(entries), self.catalog))
        e = entry_for(self.a, n=2, sum=8, histogram=[0, 0, 1, 0, 1], excluded=5)
        self.ok(validate.check_scores(make_scores([e])))
        e = entry_for(self.a, n=2, sum=8, histogram=[0, 0, 1, 0, 1], excluded=2)
        e["n"] = 3
        self.only(validate.check_scores(make_scores([e])), "scores.histogram_inconsistent")

    def test_findings_have_empty_file(self):
        result = validate.check_scores(self.scores([entry_for(self.b), entry_for(self.a)]), self.catalog)
        self.assertEqual({f.file for f in result}, {""})


# ------------------------------------------------------------------ bounds


class BoundsTests(Base):
    def test_preset_size_boundary(self):
        def sized(n):
            return enc(preset(settings=meta() + [{"path": ["video", "x"], "value": "p" * n}]))

        pad = 65536 - len(sized(0))
        exact = sized(pad)
        self.assertEqual(len(exact), 65536)
        self.ok(validate.check_preset(exact))
        over = sized(pad + 1)
        self.assertEqual(len(over), 65537)
        self.only(validate.check_preset(over), "json.too_large")

    def test_settings_boundary(self):
        self.only(validate.check_preset(enc(preset(settings=padded(513)))), "preset.too_many_settings")
        self.ok(validate.check_preset(enc(preset(settings=padded(512)))))

    def test_presets_per_source_boundary(self):
        root = make_repo(self.tmp / "many")
        for i in range(2001):
            put_preset(root, preset(id="p%04d" % i))
        self.only(validate.check_repo(root), "repo.too_many_presets")
        presets = [preset(id="p%04d" % i) for i in range(2001)]
        self.only(validate.check_bundle(make_bundle(presets)), "bundle.too_many_presets")


# ------------------------------------------------------------------ CLI


class CliTests(Base):
    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = validate.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_exit_0(self):
        root = make_repo(self.tmp / "ok", [GOOD])
        code, out, err = self.run_main("--root", str(root))
        self.assertEqual((code, out, err), (0, "", ""))

    def test_exit_1_text_output(self):
        root = make_repo(self.tmp / "bad", [preset(title="")])
        code, out, _ = self.run_main("--root", str(root))
        self.assertEqual(code, 1)
        lines = out.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("presets/galaxy_xr/balanced.json: field.length: "), lines[0])

    def test_json_output(self):
        root = make_repo(self.tmp / "bad", [preset(title="")])
        code, out, _ = self.run_main("--root", str(root), "--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(len(data), 1)
        self.assertEqual(sorted(data[0]), ["code", "detail", "file", "where"])
        self.assertEqual(data[0]["code"], "field.length")
        self.assertEqual(data[0]["where"], "/title")

    def test_json_output_empty_list_on_success(self):
        root = make_repo(self.tmp / "ok", [GOOD])
        code, out, _ = self.run_main("--root", str(root), "--json")
        self.assertEqual((code, json.loads(out)), (0, []))

    def test_exit_2_usage_and_errors(self):
        code, _, err = self.run_main("--root", str(self.tmp / "missing"))
        self.assertEqual(code, 2)
        self.assertIn("--root", err)
        self.assertEqual(self.run_main("--bogus")[0], 2)
        root = make_repo(self.tmp / "ok", [GOOD])
        self.assertEqual(self.run_main("--root", str(root), "--base-root", str(self.tmp / "nope"))[0], 2)

    def test_base_root_revision(self):
        base = make_repo(self.tmp / "base", [GOOD])
        cur = make_repo(self.tmp / "cur", [preset(title="Changed")])
        code, out, _ = self.run_main("--root", str(cur), "--base-root", str(base))
        self.assertEqual(code, 1)
        self.assertIn("revision.same_revision_changed", out)
        code, out, _ = self.run_main("--root", str(cur))
        self.assertEqual((code, out), (0, ""))

    def test_unusable_base_is_exit_2(self):
        base = make_repo(self.tmp / "base")
        write(base, "presets/galaxy_xr/bad.json", b"not json")
        cur = make_repo(self.tmp / "cur", [GOOD])
        code, _, err = self.run_main("--root", str(cur), "--base-root", str(base))
        self.assertEqual(code, 2)
        self.assertIn("base tree", err)

    def test_output_escapes_file_names(self):
        root = make_repo(self.tmp / "r", [GOOD])
        real = write(self.tmp / "real", "g.json", GOOD)
        name = "presets/galaxy_xr/a\nb\x1b::error::x\udcff.json"
        fake = ([(name, str(real), "galaxy_xr")], [])
        for extra in ([], ["--json"]):
            with self.subTest(extra=extra), mock.patch.object(validate, "_scan_presets", return_value=fake):
                code, out, err = self.run_main("--root", str(root), *extra)
            self.assertEqual(code, 1, err)
            self.assertNotIn("\x1b", out)
            self.assertTrue(out.isascii())
            if extra:
                self.assertEqual(json.loads(out)[0]["file"], "presets/galaxy_xr/a\\x0ab\\x1b::error::x\\udcff.json")
            else:
                lines = out.splitlines()
                self.assertEqual(len(lines), 1)
                self.assertTrue(lines[0].startswith("presets/galaxy_xr/a\\x0ab\\x1b::error::x\\udcff.json: "))

    def test_output_is_deterministic(self):
        root = make_repo(self.tmp / "bad", [preset(title=""), preset(id="b", codec=None)])
        first = self.run_main("--root", str(root), "--json")
        self.assertEqual(first, self.run_main("--root", str(root), "--json"))

    def test_isolated_subprocess(self):
        good = make_repo(self.tmp / "good", [GOOD])
        bad = make_repo(self.tmp / "bad", [preset(title="")])
        script = str(TOOLS / "validate.py")
        for root, expected in ((good, 0), (bad, 1)):
            with self.subTest(expected=expected):
                run = subprocess.run(
                    [sys.executable, "-I", script, "--root", str(root)],
                    cwd=str(self.tmp),
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                self.assertEqual(run.returncode, expected, run.stderr)
        run = subprocess.run(
            [sys.executable, "-I", script, "--root", str(self.tmp / "none")],
            cwd=str(self.tmp),
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(run.returncode, 2)


if __name__ == "__main__":
    unittest.main()
