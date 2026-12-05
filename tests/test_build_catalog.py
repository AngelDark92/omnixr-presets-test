"""Tests for tools/build_catalog.py (SPEC sections 8 and 11)."""

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS_DIR))

import build_catalog  # noqa: E402
import validate  # noqa: E402

SOURCE_COMMIT = "0123456789abcdef0123456789abcdef01234567"
GENERATED_AT = "2026-01-02T03:04:05Z"


def make_source(**overrides):
    data = {
        "format_version": 1,
        "display_name": "Test presets",
        "description": "",
        "source_version": "0.1.0",
        "license": "CC0-1.0",
        "maintainers": ["alice"],
    }
    data.update(overrides)
    return data


def metadata_settings(transport, codec):
    """The explicit transport/codec entries SPEC 4 now requires."""
    settings = [{"path": ["video", "transport", "variant"], "value": transport}]
    if codec is not None:
        settings.append({"path": ["video", "preferred_codec", "variant"], "value": codec})
    return settings


def make_preset(preset_id, headset_id="galaxy_xr", revision=1, **overrides):
    data = {
        "id": preset_id,
        "revision": revision,
        "headset_id": headset_id,
        "title": "A preset",
        "description": "",
        "authors": ["alice"],
        "tested_app_version": "1.0.0",
        "tested_streaming_host": "SteamVr",
        "transport": "PyroWave",
        "codec": None,
        "changelog": "Initial revision",
        "settings": [],
    }
    data.update(overrides)
    if "settings" not in overrides:
        data["settings"] = metadata_settings(data["transport"], data["codec"])
    return data


def write_tree(base, presets=None, source=None, raw_presets=None):
    """Lay out a source tree. ``raw_presets`` maps (headset_id, id) to file text."""
    base = Path(base)
    (base / "presets").mkdir(parents=True, exist_ok=True)
    (base / "source.json").write_bytes(
        json.dumps(source if source is not None else make_source()).encode("utf-8")
    )
    for headset_id, preset_list in (presets or {}).items():
        directory = base / "presets" / headset_id
        directory.mkdir(parents=True, exist_ok=True)
        for preset in preset_list:
            (directory / f"{preset['id']}.json").write_bytes(
                json.dumps(preset).encode("utf-8")
            )
    for (headset_id, preset_id), text in (raw_presets or {}).items():
        directory = base / "presets" / headset_id
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{preset_id}.json").write_text(text, encoding="utf-8")
    return base


class BuildCatalogTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def tree(self, name="source", **kwargs):
        return write_tree(self.base / name, **kwargs)

    def build(self, root, commit=SOURCE_COMMIT, generated_at=GENERATED_AT):
        return build_catalog.build_catalog(root, commit, generated_at)

    def run_cli(self, args):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = build_catalog.main(args)
        return code, stderr.getvalue()

    def cli_args(self, root, out, commit=SOURCE_COMMIT, generated_at=GENERATED_AT):
        return [
            "--root", str(root),
            "--source-commit", commit,
            "--generated-at", generated_at,
            "--out", str(out),
        ]

    # --- bundle content -------------------------------------------------

    def test_presets_sorted_by_headset_then_id(self):
        root = self.tree(
            presets={
                "galaxy_xr": [
                    make_preset("zeta"),
                    make_preset("mid"),
                ],
                "generic": [
                    make_preset("alpha", headset_id="generic"),
                ],
            }
        )
        bundle = json.loads(self.build(root))
        pairs = [(preset["headset_id"], preset["id"]) for preset in bundle["presets"]]
        self.assertEqual(
            pairs,
            [("galaxy_xr", "mid"), ("galaxy_xr", "zeta"), ("generic", "alpha")],
        )

    def test_envelope_fields(self):
        root = self.tree(presets={"galaxy_xr": [make_preset("one")]})
        bundle = json.loads(self.build(root))
        self.assertEqual(bundle["format_version"], 1)
        self.assertEqual(bundle["source_version"], "0.1.0")
        self.assertEqual(bundle["source_commit"], SOURCE_COMMIT)
        self.assertEqual(bundle["generated_at"], GENERATED_AT)
        self.assertEqual(len(bundle["presets"]), 1)

    def test_empty_presets_gives_bundle_with_empty_list(self):
        root = self.tree()
        (root / "presets" / ".gitkeep").write_text("", encoding="utf-8")
        data = self.build(root)
        bundle = json.loads(data)
        self.assertEqual(bundle["presets"], [])
        self.assertEqual(validate.check_bundle(data), [])

    def test_output_revalidates(self):
        root = self.tree(
            presets={
                "galaxy_xr": [make_preset("one"), make_preset("two", revision=2)],
            }
        )
        data = self.build(root)
        self.assertEqual(validate.check_bundle(data), [])

    # --- determinism and canonical bytes --------------------------------

    def test_deterministic_bytes_and_hash(self):
        root = self.tree(
            presets={"galaxy_xr": [make_preset("zeta"), make_preset("alpha")]}
        )
        first = self.build(root)
        second = self.build(root)
        self.assertEqual(first, second)
        self.assertEqual(hashlib.sha256(first).hexdigest(), hashlib.sha256(second).hexdigest())

    def test_canonical_encoding(self):
        preset = make_preset(
            "canonical",
            settings=metadata_settings("PyroWave", None)
            + [{"path": ["video", "bitrate"], "value": 1.5}],
        )
        text = json.dumps(preset).replace('"value": 1.5', '"value": 1.50')
        self.assertIn('"value": 1.50', text)
        root = self.tree(raw_presets={("galaxy_xr", "canonical"): text})

        data = self.build(root)

        self.assertTrue(data.startswith(b'{"format_version":1,"generated_at":'))
        self.assertIn(b'"value":1.5}', data)
        self.assertNotIn(b"1.50", data)
        self.assertNotIn(b": ", data)
        self.assertNotIn(b", ", data)
        self.assertNotIn(b"\n", data)
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))

    # --- validation refusal ---------------------------------------------

    def test_invalid_source_raises_with_findings(self):
        root = self.tree(
            presets={
                "galaxy_xr": [
                    make_preset("broken", transport="Video", codec=None),
                ]
            }
        )
        with self.assertRaises(build_catalog.BuildError) as ctx:
            self.build(root)
        codes = [finding.code for finding in ctx.exception.findings]
        self.assertIn("preset.codec_transport_conflict", codes)

    def test_cli_validation_failure_writes_nothing(self):
        root = self.tree(
            presets={
                "galaxy_xr": [
                    make_preset("broken", transport="Video", codec=None),
                ]
            }
        )
        out = self.base / "presets.catalog.json"
        code, stderr = self.run_cli(self.cli_args(root, out))
        self.assertEqual(code, 1)
        self.assertFalse(out.exists())
        lines = [line for line in stderr.splitlines() if line]
        self.assertTrue(lines)
        self.assertTrue(
            lines[0].startswith(
                "presets/galaxy_xr/broken.json: preset.codec_transport_conflict: "
            ),
            lines[0],
        )

    def test_preset_missing_metadata_settings_refused(self):
        cases = {
            "no-transport-entry": make_preset("no-transport-entry", settings=[]),
            "no-codec-entry": make_preset(
                "no-codec-entry",
                transport="Video",
                codec="Hevc",
                settings=[{"path": ["video", "transport", "variant"], "value": "Video"}],
            ),
        }
        for name, preset in cases.items():
            with self.subTest(preset=name):
                root = self.tree(name, presets={"galaxy_xr": [preset]})
                with self.assertRaises(build_catalog.BuildError) as ctx:
                    self.build(root)
                codes = [finding.code for finding in ctx.exception.findings]
                self.assertIn("preset.settings_metadata_missing", codes)

                out = self.base / name / "presets.catalog.json"
                code, stderr = self.run_cli(self.cli_args(root, out))
                self.assertEqual(code, 1)
                self.assertFalse(out.exists())
                self.assertIn("preset.settings_metadata_missing", stderr)

    # --- argument refusal -----------------------------------------------

    def test_bad_source_commit_refused(self):
        root = self.tree(presets={"galaxy_xr": [make_preset("one")]})
        for bad in ("", "deadbeef", "A" * 40, "0" * 39, "g" * 40):
            with self.subTest(commit=bad):
                with self.assertRaises(build_catalog.UsageError) as ctx:
                    self.build(root, commit=bad)
                self.assertIn("source_commit", str(ctx.exception))

    def test_bad_generated_at_refused(self):
        root = self.tree(presets={"galaxy_xr": [make_preset("one")]})
        for bad in (
            "",
            "2026-1-02T03:04:05Z",
            "2026-01-02T03:04:05",
            "2026-01-02t03:04:05z",
            "2026-02-30T03:04:05Z",
            "2026-01-02T24:00:00Z",
        ):
            with self.subTest(generated_at=bad):
                with self.assertRaises(build_catalog.UsageError) as ctx:
                    self.build(root, generated_at=bad)
                self.assertIn("generated_at", str(ctx.exception))

    def test_cli_bad_arguments_exit_two(self):
        root = self.tree(presets={"galaxy_xr": [make_preset("one")]})
        out = self.base / "presets.catalog.json"
        code, stderr = self.run_cli(self.cli_args(root, out, commit="not-a-sha"))
        self.assertEqual(code, 2)
        self.assertIn("source_commit", stderr)
        self.assertFalse(out.exists())

        code, stderr = self.run_cli(
            self.cli_args(root, out, generated_at="2026-13-02T03:04:05Z")
        )
        self.assertEqual(code, 2)
        self.assertIn("generated_at", stderr)

    # --- inputs that do not feed the release ----------------------------

    def test_tests_and_tools_are_ignored(self):
        root = self.tree(presets={"galaxy_xr": [make_preset("one")]})
        (root / "tests").mkdir()
        (root / "tests" / "broken.json").write_text("{not json", encoding="utf-8")
        (root / "tools").mkdir()
        (root / "tools" / "broken.json").write_text("{not json", encoding="utf-8")

        bundle = json.loads(self.build(root))
        self.assertEqual([preset["id"] for preset in bundle["presets"]], ["one"])

    # --- output handling -------------------------------------------------

    def test_cli_success_is_byte_identical_and_leaves_no_temp(self):
        root = self.tree(
            presets={"galaxy_xr": [make_preset("zeta"), make_preset("alpha")]}
        )
        out = self.base / "out" / "presets.catalog.json"
        out.parent.mkdir()
        out.write_bytes(b"stale")

        code, stderr = self.run_cli(self.cli_args(root, out))
        self.assertEqual(code, 0, stderr)
        expected = self.build(root)
        self.assertEqual(out.read_bytes(), expected)

        code, _ = self.run_cli(self.cli_args(root, out))
        self.assertEqual(code, 0)
        self.assertEqual(out.read_bytes(), expected)
        self.assertEqual(
            sorted(path.name for path in out.parent.iterdir()),
            ["presets.catalog.json"],
        )

    def test_cli_refuses_non_regular_out(self):
        root = self.tree(presets={"galaxy_xr": [make_preset("one")]})
        out = self.base / "outdir"
        out.mkdir()
        code, stderr = self.run_cli(self.cli_args(root, out))
        self.assertEqual(code, 2)
        self.assertIn("not a regular file", stderr)

    def test_cli_refuses_symlink_out(self):
        root = self.tree(presets={"galaxy_xr": [make_preset("one")]})
        target = self.base / "real-catalog.json"
        target.write_bytes(b"keep")
        out = self.base / "catalog-link.json"
        try:
            os.symlink(target, out)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink not available: {exc}")

        code, stderr = self.run_cli(self.cli_args(root, out))
        self.assertEqual(code, 2, stderr)
        self.assertIn("not a regular file", stderr)
        self.assertTrue(out.is_symlink())
        self.assertEqual(target.read_bytes(), b"keep")

        dangling = self.base / "dangling-link.json"
        os.symlink(self.base / "missing-catalog.json", dangling)
        code, stderr = self.run_cli(self.cli_args(root, dangling))
        self.assertEqual(code, 2, stderr)
        self.assertIn("not a regular file", stderr)
        self.assertTrue(dangling.is_symlink())

    def test_symlink_guard_without_symlink_privilege(self):
        root = self.tree(presets={"galaxy_xr": [make_preset("one")]})
        out = self.base / "presets.catalog.json"
        out.write_bytes(b"keep")

        with mock.patch.object(type(out), "is_symlink", return_value=True):
            code, stderr = self.run_cli(self.cli_args(root, out))

        self.assertEqual(code, 2, stderr)
        self.assertIn("not a regular file", stderr)
        self.assertEqual(out.read_bytes(), b"keep")

    def test_findings_stderr_escapes_names(self):
        root = self.tree(presets={"galaxy_xr": [make_preset("one")]})
        out = self.base / "presets.catalog.json"
        backslash = chr(0x5C)
        lf = chr(0x0A)
        esc_code = chr(0x1B)
        bell = chr(0x07)
        snowman = chr(0x2603)
        surrogate = chr(0xDC80)
        findings = [
            validate.Finding(
                file=f"presets/galaxy_xr/bad{lf}name{esc_code}.json",
                code="repo.unexpected_file",
                detail=f"bell {bell} and {snowman}",
                where="",
            ),
            validate.Finding(
                file=f"presets/galaxy_xr/{surrogate}.json",
                code="repo.unexpected_file",
                detail="lone surrogate in the name",
                where="",
            ),
        ]
        expected_first = f"presets/galaxy_xr/bad{backslash}x0aname{backslash}x1b.json"
        expected_second = f"presets/galaxy_xr/{backslash}udc80.json"

        with mock.patch.object(build_catalog.validate, "check_repo", return_value=findings):
            code, stderr = self.run_cli(self.cli_args(root, out))

        self.assertEqual(code, 1)
        self.assertFalse(out.exists())
        lines = stderr.splitlines()
        self.assertEqual(len(lines), 2, stderr)
        self.assertTrue(lines[0].startswith(expected_first + ": repo.unexpected_file: "), lines[0])
        self.assertTrue(lines[1].startswith(expected_second + ": "), lines[1])
        self.assertIn(f"{backslash}u2603", stderr)
        self.assertNotIn(esc_code, stderr)
        self.assertNotIn(bell, stderr)
        self.assertNotIn("bad" + lf, stderr)
        self.assertNotIn(surrogate, stderr)

    # --- bounds ----------------------------------------------------------

    def test_catalog_size_limit(self):
        root = self.tree(presets={"galaxy_xr": [make_preset("one")]})
        with mock.patch.object(build_catalog, "CATALOG_MAX_BYTES", 16):
            with self.assertRaises(build_catalog.BuildError) as ctx:
                self.build(root)
        self.assertEqual(
            [finding.code for finding in ctx.exception.findings], ["json.too_large"]
        )

    # --- real command line ---------------------------------------------

    def test_isolated_cli_process(self):
        root = self.tree(presets={"galaxy_xr": [make_preset("one")]})
        out = self.base / "presets.catalog.json"
        result = subprocess.run(
            [
                sys.executable, "-I", str(TOOLS_DIR / "build_catalog.py"),
                *self.cli_args(root, out),
            ],
            cwd=str(root),
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = self.build(root)
        self.assertEqual(out.read_bytes(), expected)

        (root / "presets" / "galaxy_xr" / "one.json").write_text(
            json.dumps(make_preset("one", title="")), encoding="utf-8"
        )
        result = subprocess.run(
            [
                sys.executable, "-I", str(TOOLS_DIR / "build_catalog.py"),
                *self.cli_args(root, out),
            ],
            cwd=str(root),
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("field.length", result.stderr)
        self.assertEqual(out.read_bytes(), expected)


if __name__ == "__main__":
    unittest.main()
