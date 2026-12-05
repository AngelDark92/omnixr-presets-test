"""Build ``presets.catalog.json`` from a preset source tree (SPEC section 8).

Run as ``python3 -I tools/build_catalog.py --root DIR --source-commit SHA
--generated-at TS --out FILE``. Exit 0 on success, 1 when validation refuses the
source, 2 on a usage error.
"""

import argparse
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import jsoncore
import validate

SOURCE_MAX_BYTES = 16 * 1024
PRESET_MAX_BYTES = 65536
CATALOG_MAX_BYTES = 8 * 1024 * 1024
CATALOG_NAME = "presets.catalog.json"

SHA40_RE = re.compile(r"[0-9a-f]{40}")
TIMESTAMP_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


class BuildError(Exception):
    """The source failed validation. Nothing was written."""

    def __init__(self, findings):
        self.findings = list(findings)
        super().__init__(f"{len(self.findings)} finding(s)")


class UsageError(Exception):
    """A command-line argument is unusable; the reason is the message."""


def _check_arguments(source_commit, generated_at):
    if not isinstance(source_commit, str) or not SHA40_RE.fullmatch(source_commit):
        raise UsageError(
            f"source_commit must match {SHA40_RE.pattern} (40 lowercase hex digits), got {source_commit!r}"
        )
    if not isinstance(generated_at, str) or not TIMESTAMP_RE.fullmatch(generated_at):
        raise UsageError(
            f"generated_at must match {TIMESTAMP_RE.pattern}, got {generated_at!r}"
        )
    try:
        datetime.strptime(generated_at, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise UsageError(f"generated_at is not a real calendar time ({exc}), got {generated_at!r}") from None


def _preset_paths(root):
    presets_dir = root / "presets"
    if not presets_dir.is_dir():
        return []
    paths = []
    for headset_dir in sorted(presets_dir.iterdir(), key=lambda p: p.name):
        if not headset_dir.is_dir():
            continue
        for preset_path in sorted(headset_dir.iterdir(), key=lambda p: p.name):
            if preset_path.suffix == ".json" and preset_path.is_file():
                paths.append(preset_path)
    return paths


def build_catalog(root, source_commit, generated_at):
    """Return the canonical bundle bytes, or raise ``BuildError``/``UsageError``."""
    root = Path(root)
    _check_arguments(source_commit, generated_at)

    findings = validate.check_repo(root)
    if findings:
        raise BuildError(findings)

    source = jsoncore.load_document((root / "source.json").read_bytes(), SOURCE_MAX_BYTES)
    presets = [
        jsoncore.load_document(path.read_bytes(), PRESET_MAX_BYTES)
        for path in _preset_paths(root)
    ]
    presets.sort(key=lambda preset: (preset["headset_id"], preset["id"]))

    bundle = {
        "format_version": 1,
        "source_version": source["source_version"],
        "source_commit": source_commit,
        "generated_at": generated_at,
        "presets": presets,
    }
    data = jsoncore.canonical_bytes(bundle)
    if len(data) > CATALOG_MAX_BYTES:
        raise BuildError(
            [
                validate.Finding(
                    file=CATALOG_NAME,
                    code="json.too_large",
                    detail=f"{len(data)} bytes exceeds the {CATALOG_MAX_BYTES} byte catalog limit",
                    where="",
                )
            ]
        )
    return data


def _clean(text):
    """validate.py's ASCII escaping, so a file name never reaches a terminal raw."""
    return validate._clean(text)


def _finding_line(finding):
    return f"{_clean(finding.file)}: {_clean(finding.code)}: {_clean(finding.detail)}"


def _write_atomic(out_path, data):
    if out_path.is_symlink() or (out_path.exists() and not out_path.is_file()):
        raise UsageError(f"--out exists and is not a regular file: {_clean(out_path)}")
    fd, tmp_path = tempfile.mkstemp(dir=str(out_path.parent), prefix=".build_catalog.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, out_path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except FileNotFoundError:
            pass
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="build_catalog.py",
        description="Validate a preset source tree and write its canonical catalog bundle.",
    )
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--generated-at", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    try:
        data = build_catalog(args.root, args.source_commit, args.generated_at)
        _write_atomic(args.out, data)
    except BuildError as exc:
        for finding in exc.findings:
            print(_finding_line(finding), file=sys.stderr)
        return 1
    except (UsageError, jsoncore.ReasonError, OSError) as exc:
        print(f"build_catalog.py: {_clean(exc)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
