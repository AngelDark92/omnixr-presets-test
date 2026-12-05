"""Aggregate rating issues into scores.json (SPEC sections 9 and 11).

Standard library only. No network access: the issue pages are saved GitHub API
JSON files given on the command line. Identity is the API ``user.id``; nothing
written in an issue body, title or comment is used to identify a voter, and the
comment text is never evaluated.

Usage:
    python3 -I tools/aggregate_ratings.py --catalog presets.catalog.json \
        --issues issues.json [--issues more.json ...] \
        --generated-at 2026-01-02T03:04:05Z --out scores.json [--report report.json]

Exit codes: 0 ok, 1 input error, 2 usage error.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import jsoncore  # noqa: E402
import validate  # noqa: E402

FORMAT_VERSION = 1
MAX_CATALOG_BYTES = 8 * 1024 * 1024
MAX_SCORES_BYTES = 4 * 1024 * 1024
MAX_ISSUES_BYTES = 64 * 1024 * 1024

# Exclusion reasons in the order of SPEC 9.2.
REASONS = (
    "pull_request",
    "bot_user",
    "invalid_user",
    "missing_rating_label",
    "closed",
    "malformed_form",
    "invalid_id",
    "invalid_revision",
    "invalid_stars",
    "unknown_preset",
    "stale_revision",
    "superseded",
    "excluded_label",  # reported for a winning candidate that carries the label (SPEC 9.2)
)

EXCLUDED_LABEL = "rating-excluded"

HEADINGS = ("### Preset id", "### Revision", "### Stars (1-5)", "### Comment")

_PRESET_ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_REVISION_RE = re.compile(r"[1-9][0-9]{0,6}")
_STARS_RE = re.compile(r"[1-5]")
_TIMESTAMP_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


class AggregateError(Exception):
    """Input error: the catalog or the issue pages cannot be aggregated."""


def weighted_score(n: int, total: int) -> float:
    """Client-side weighted score (prior 3, strength 5). Never stored in scores.json."""
    return (total + 15) / (n + 5)


def _check_timestamp(value: object, what: str) -> str:
    if not isinstance(value, str) or _TIMESTAMP_RE.fullmatch(value) is None:
        raise AggregateError(f"{what}: not a UTC timestamp YYYY-MM-DDTHH:MM:SSZ")
    try:
        datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise AggregateError(f"{what}: not a real calendar time ({exc})") from None
    return value


def _load_catalog(catalog: bytes) -> tuple[dict, dict[str, dict]]:
    if not isinstance(catalog, (bytes, bytearray)):
        raise AggregateError("catalog: must be bytes")
    catalog = bytes(catalog)
    findings = validate.check_bundle(catalog)
    if findings:
        lines = [f"{f.where or '/'}: {f.code}: {f.detail}" for f in findings[:20]]
        extra = len(findings) - len(lines)
        if extra > 0:
            lines.append(f"... and {extra} more")
        raise AggregateError("catalog failed the bundle check: " + "; ".join(lines))
    try:
        bundle = jsoncore.load_document(catalog, MAX_CATALOG_BYTES)
    except jsoncore.ReasonError as exc:
        raise AggregateError(f"catalog: {exc.code}: {exc.detail}") from None
    presets = {}
    for preset in bundle["presets"]:
        presets[preset["id"]] = preset
    return bundle, presets


def _flatten(issue_pages: object) -> list[dict]:
    if not isinstance(issue_pages, list):
        raise AggregateError("issue pages: must be a list of issues or a list of lists of issues")
    if all(isinstance(item, dict) for item in issue_pages):
        return list(issue_pages)
    if all(isinstance(item, list) for item in issue_pages):
        flat = []
        for page_index, page in enumerate(issue_pages):
            for item_index, item in enumerate(page):
                if not isinstance(item, dict):
                    raise AggregateError(
                        f"issue pages: page {page_index} item {item_index} is "
                        f"{type(item).__name__}, not an object"
                    )
                flat.append(item)
        return flat
    for index, item in enumerate(issue_pages):
        if not isinstance(item, (dict, list)):
            raise AggregateError(f"issue pages: item {index} is {type(item).__name__}, not an object or a list")
    raise AggregateError("issue pages: mixes issue objects and lists; give one shape")


def _is_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _parse_form(body: object) -> tuple[str, str, str] | None:
    """Return (id, revision, stars) texts, or None when the form layout is malformed (SPEC 9.1/9.2)."""
    if not isinstance(body, str):
        return None
    lines = body.replace("\r\n", "\n").split("\n")
    positions = []
    for heading in HEADINGS:
        found = [i for i, line in enumerate(lines) if line == heading]
        if len(found) != 1:
            return None
        positions.append(found[0])
    if positions != sorted(positions) or positions[0] != 0:
        return None
    values = []
    for k in range(3):
        start = positions[k]
        if positions[k + 1] != start + 4:
            return None
        if lines[start + 1].strip() != "" or lines[start + 3].strip() != "":
            return None
        value = lines[start + 2].strip(" ")
        if value == "" or lines[start + 2].strip() == "":
            return None
        values.append(value)
    return values[0], values[1], values[2]


def _classify(issue: dict, current: dict[str, int]) -> tuple[str | None, tuple | None]:
    """Return (reason, None) for an excluded issue or (None, (user_id, id, revision, stars, labelled)).

    A candidate passed every reason of SPEC 9.2. ``labelled`` is True when it carries
    ``rating-excluded``; the label is applied only after the winner is chosen.
    """
    if "pull_request" in issue:
        return "pull_request", None

    user = issue.get("user")
    if not isinstance(user, dict):
        return "invalid_user", None
    login = user.get("login")
    if user.get("type") != "User" or (isinstance(login, str) and login.endswith("[bot]")):
        return "bot_user", None
    if not _is_positive_int(user.get("id")) or ("login" in user and not isinstance(login, str)):
        return "invalid_user", None

    labels = issue.get("labels")
    names = set()
    if isinstance(labels, list):
        for label in labels:
            if isinstance(label, dict) and isinstance(label.get("name"), str):
                names.add(label["name"])
    if "rating" not in names:
        return "missing_rating_label", None

    if issue.get("state") != "open":
        return "closed", None

    form = _parse_form(issue.get("body"))
    if form is None:
        return "malformed_form", None
    preset_id, revision, stars = form
    if _PRESET_ID_RE.fullmatch(preset_id) is None or len(preset_id) > 64:
        return "invalid_id", None
    if _REVISION_RE.fullmatch(revision) is None or int(revision) > 1000000:
        return "invalid_revision", None
    if _STARS_RE.fullmatch(stars) is None:
        return "invalid_stars", None
    if preset_id not in current:
        return "unknown_preset", None
    if int(revision) != current[preset_id]:
        return "stale_revision", None
    return None, (user["id"], preset_id, int(revision), int(stars), EXCLUDED_LABEL in names)


def aggregate(catalog: bytes, issue_pages: list, generated_at: str) -> tuple[bytes, dict]:
    """Build canonical scores.json bytes and the report from a catalog and saved issue pages."""
    _check_timestamp(generated_at, "generated_at")
    bundle, presets = _load_catalog(catalog)
    current = {preset_id: preset["revision"] for preset_id, preset in presets.items()}
    issues = _flatten(issue_pages)

    excluded: dict[str, int] = {}
    excluded_issues: list[dict] = []
    candidates: list[tuple] = []  # (created_at, number, user_id, id, revision, stars)
    seen_numbers: set[int] = set()

    def exclude(number: int, reason: str) -> None:
        excluded[reason] = excluded.get(reason, 0) + 1
        excluded_issues.append({"number": number, "reason": reason})

    for issue in issues:
        number = issue.get("number")
        if not _is_positive_int(number):
            raise AggregateError("issue without a positive integer number; cannot report or rank it")
        if number in seen_numbers:
            raise AggregateError(
                f"issue #{number} appears more than once in the issue pages; "
                "issues created or closed while paging can shift page boundaries and repeat an issue, "
                "so fetch the pages again and rerun"
            )
        seen_numbers.add(number)
        reason, vote = _classify(issue, current)
        if reason is not None:
            exclude(number, reason)
            continue
        created_at = _check_timestamp(issue.get("created_at"), f"issue #{number} created_at")
        user_id, preset_id, revision, stars, labelled = vote
        candidates.append((created_at, number, user_id, preset_id, revision, stars, labelled))

    winners: dict[tuple, tuple] = {}
    for cand in candidates:
        created_at, number, user_id, preset_id, revision = cand[:5]
        key = (user_id, preset_id, revision)
        best = winners.get(key)
        if best is None or (created_at, number) > (best[0], best[1]):
            if best is not None:
                exclude(best[1], "superseded")
            winners[key] = cand
        else:
            exclude(number, "superseded")

    tally = {preset_id: [0, 0, [0, 0, 0, 0, 0], 0] for preset_id in presets}
    counted = 0
    for _created, number, _user, preset_id, _revision, stars, labelled in winners.values():
        entry = tally[preset_id]
        if labelled:
            entry[3] += 1
            exclude(number, "excluded_label")
            continue
        counted += 1
        entry[0] += 1
        entry[1] += stars
        entry[2][stars - 1] += 1

    entries = []
    for preset_id in sorted(presets):
        preset = presets[preset_id]
        n, total, histogram, excluded_votes = tally[preset_id]
        entries.append(
            {
                "id": preset_id,
                "revision": preset["revision"],
                "preset_sha256": jsoncore.sha256_hex(jsoncore.canonical_bytes(preset)),
                "n": n,
                "sum": total,
                "histogram": histogram,
                "excluded": excluded_votes,
            }
        )
    scores = {
        "format_version": FORMAT_VERSION,
        "generated_at": generated_at,
        "source_commit": bundle["source_commit"],
        "catalog_sha256": jsoncore.sha256_hex(bytes(catalog)),
        "entries": entries,
    }
    scores_bytes = jsoncore.canonical_bytes(scores)
    if len(scores_bytes) > MAX_SCORES_BYTES:
        raise AggregateError(f"scores.json would be {len(scores_bytes)} bytes, above {MAX_SCORES_BYTES}")

    excluded_issues.sort(key=lambda item: (item["number"], item["reason"]))
    report = {
        "eligible": len(candidates),
        "winning": counted,
        "excluded": {reason: excluded[reason] for reason in REASONS if reason in excluded},
        "excluded_issues": excluded_issues,
    }
    return scores_bytes, report


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------


def _reject_duplicate_keys(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def _reject_constant(name: str) -> None:
    raise ValueError(f"non-finite number literal {name}")


def _read_limited(path: str, limit: int, what: str) -> bytes:
    try:
        with open(path, "rb") as handle:
            data = handle.read(limit + 1)
    except OSError as exc:
        raise AggregateError(f"{what}: cannot read {path}: {exc.strerror or exc}") from None
    return data


def _load_issue_file(path: str) -> object:
    data = _read_limited(path, MAX_ISSUES_BYTES, "issues")
    if len(data) > MAX_ISSUES_BYTES:
        raise AggregateError(f"issues: {path} is larger than {MAX_ISSUES_BYTES} bytes")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AggregateError(f"issues: {path} is not valid UTF-8 ({exc})") from None
    try:
        return json.loads(text, object_pairs_hook=_reject_duplicate_keys, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise AggregateError(f"issues: {path} is not valid JSON ({exc})") from None


def _write_atomic(targets: list[tuple[Path, bytes]]) -> None:
    temps: list[tuple[str, Path]] = []
    try:
        for target, data in targets:
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise AggregateError(f"output: {target} exists and is not a regular file")
            fd, temp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".tmp-", suffix=".part")
            temps.append((temp_name, target))
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        for temp_name, target in temps:
            os.replace(temp_name, target)
        temps = []
    except OSError as exc:
        raise AggregateError(f"output: cannot write: {exc.strerror or exc}") from None
    finally:
        for temp_name, _target in temps:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="aggregate_ratings.py",
        description="Aggregate rating issues into scores.json.",
    )
    parser.add_argument("--catalog", required=True, help="presets.catalog.json")
    parser.add_argument("--issues", required=True, action="append", help="saved GitHub issues JSON (repeatable)")
    parser.add_argument("--generated-at", required=True, help="UTC timestamp YYYY-MM-DDTHH:MM:SSZ")
    parser.add_argument("--out", required=True, help="scores.json output path")
    parser.add_argument("--report", help="optional report JSON output path")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code in (0, None) else 2

    try:
        catalog = _read_limited(args.catalog, MAX_CATALOG_BYTES, "catalog")
        issues: list[dict] = []
        for path in args.issues:
            try:
                issues.extend(_flatten(_load_issue_file(path)))
            except AggregateError as exc:
                raise AggregateError(f"{path}: {exc}") from None
        scores_bytes, report = aggregate(catalog, issues, args.generated_at)
        targets = [(Path(args.out), scores_bytes)]
        if args.report:
            targets.append((Path(args.report), jsoncore.canonical_bytes(report)))
        _write_atomic(targets)
    except AggregateError as exc:
        print(f"aggregate_ratings: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
