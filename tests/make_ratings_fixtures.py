"""Generate the rating fixtures for tools/aggregate_ratings.py (SPEC sections 8 and 9).

TEST FIXTURE data: no real preset, issue, user or vote. Titles start with "TEST FIXTURE",
every login and body is invented.

The expected files are an independent oracle. They are computed from the declared intent of
each issue (WINNERS, SUPERSEDED, EXCLUDED below) with plain counting, never from the
aggregator. Deterministic: fixed timestamps, no clock, no randomness, no network.

Run from the source root: python -I tests/make_ratings_fixtures.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT_DIR = HERE / "fixtures" / "ratings"

SOURCE_VERSION = "0.1.0"
SOURCE_COMMIT = "0123456789abcdef0123456789abcdef01234567"
CATALOG_GENERATED_AT = "2025-12-31T23:59:59Z"
SCORES_GENERATED_AT = "2026-01-01T00:00:00Z"
ISSUES_URL = "https://github.com/example-user/omni-presets/issues"

# Reason order of SPEC 9.2; the report lists only reasons that occur. `excluded_label` and
# `superseded` are applied after winner selection and are not in the reason table.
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
)

POST_REASONS = ("excluded_label", "superseded")

HEADINGS = ("### Preset id", "### Revision", "### Stars (1-5)", "### Comment")


def canonical(value: object) -> bytes:
    """Canonical JSON bytes (SPEC 8). Fixtures hold only objects, arrays, strings and ints."""
    _reject_floats(value)
    text = json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return text.encode("utf-8")


def _reject_floats(value: object) -> None:
    if isinstance(value, float):
        raise TypeError("this generator writes integer and string values only")
    if isinstance(value, dict):
        for item in value.values():
            _reject_floats(item)
    elif isinstance(value, list):
        for item in value:
            _reject_floats(item)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_preset(preset_id: str, revision: int, title: str) -> dict:
    return {
        "id": preset_id,
        "revision": revision,
        "headset_id": "galaxy_xr",
        "title": title,
        "description": "TEST FIXTURE preset used by the rating fixtures.",
        "authors": ["example-user"],
        "tested_app_version": "1.0.0-dev.3",
        "tested_streaming_host": "SteamVr",
        "transport": "Video",
        "codec": "Hevc",
        "changelog": "fixture",
        # SPEC 4: the transport and codec variant settings are carried explicitly.
        "settings": [
            {"path": ["video", "transport", "variant"], "value": "Video"},
            {"path": ["video", "preferred_codec", "variant"], "value": "Hevc"},
        ],
    }


def make_user(login: str, user_id: object, user_type: str = "User") -> dict:
    return {"login": login, "id": user_id, "type": user_type}


def form_body(preset_id: str, revision: object, stars: object, comment: str) -> str:
    return (
        f"{HEADINGS[0]}\n\n{preset_id}\n\n"
        f"{HEADINGS[1]}\n\n{revision}\n\n"
        f"{HEADINGS[2]}\n\n{stars}\n\n"
        f"{HEADINGS[3]}\n\n{comment}"
    )


def make_issue(
    number: int,
    user_obj: dict,
    *,
    body: str,
    created_at: str,
    labels: tuple[str, ...] = ("rating",),
    state: str = "open",
    state_reason: str | None = None,
    title: str = "Rating",
    pull_request: bool = False,
) -> dict:
    issue = {
        "number": number,
        "state": state,
        "state_reason": state_reason,
        "title": title,
        "body": body,
        "created_at": created_at,
        "updated_at": created_at,
        "html_url": f"{ISSUES_URL}/{number}",
        "user": user_obj,
        "labels": [{"name": name} for name in labels],
    }
    if pull_request:
        issue["pull_request"] = {}
    return issue


def vote(
    number: int,
    user_obj: dict,
    preset_id: str,
    revision: object,
    stars: object,
    created_at: str,
    *,
    comment: str | None = None,
    **kwargs: object,
) -> dict:
    text = comment if comment is not None else f"TEST FIXTURE vote for {preset_id}"
    return make_issue(
        number,
        user_obj,
        body=form_body(preset_id, revision, stars, text),
        created_at=created_at,
        **kwargs,
    )


def build_issues() -> list[dict]:
    """Issues in page order. Numbers and created_at are deliberately unsorted."""
    user = {
        101: make_user("voter-one", 101),
        102: make_user("voter-two", 102),
        103: make_user("voter-three", 103),
        104: make_user("voter-four", 104),
        105: make_user("voter-five", 105),
        106: make_user("voter-six", 106),
        107: make_user("voter-seven", 107),
        108: make_user("mallory", 108),
        109: make_user("shelly", 109),
        110: make_user("repeat-voter", 110),
        111: make_user("tie-voter", 111),
        112: make_user("open-voter", 112),
        113: make_user("pr-author", 113),
        114: make_user("no-label", 114),
        115: make_user("moderated", 115),
        116: make_user("closed-voter", 116),
        117: make_user("missing-heading", 117),
        118: make_user("repeated-heading", 118),
        119: make_user("out-of-order", 119),
        120: make_user("forger", 120),
        121: make_user("metachar", 121),
        123: make_user("upper-id", 123),
        124: make_user("rev-leading-zero", 124),
        125: make_user("rev-zero", 125),
        126: make_user("rev-x", 126),
        127: make_user("stars-zero", 127),
        128: make_user("stars-six", 128),
        129: make_user("stars-float", 129),
        130: make_user("stars-word", 130),
        131: make_user("unknown-preset", 131),
        132: make_user("stale-voter", 132),
        133: make_user("closed-unrated", 133),
        134: make_user("stale-unrated", 134),
        135: make_user("labelled-pair", 135),
        136: make_user("closed-labelled", 136),
        137: make_user("stale-labelled", 137),
        138: make_user("unrated-labelled", 138),
    }
    bot_type = make_user("tidy-bot", 9001, "Bot")
    bot_login = make_user("merge-guard[bot]", 9002, "User")

    page1 = [
        vote(3, user[101], "fixture-alpha", 2, 5, "2026-01-10T10:00:00Z"),
        make_issue(
            5,
            user[113],
            body=form_body("fixture-alpha", 2, 5, "TEST FIXTURE pull request, ignored"),
            created_at="2026-01-09T09:00:00Z",
            pull_request=True,
        ),
        vote(7, user[102], "fixture-alpha", 2, 4, "2026-01-11T10:00:00Z"),
        vote(9, user[103], "fixture-alpha", 2, 4, "2026-01-12T10:00:00Z"),
        vote(12, user[104], "fixture-alpha", 2, 3, "2026-01-13T10:00:00Z"),
        vote(15, user[105], "fixture-alpha", 2, 2, "2026-01-14T10:00:00Z"),
        vote(18, user[106], "fixture-alpha", 2, 1, "2026-01-15T10:00:00Z"),
        vote(21, user[107], "fixture-alpha", 2, 5, "2026-01-16T10:00:00Z"),
        # Forged identity: a title and a comment claiming to be an admin. Identity stays user.id.
        vote(
            24,
            user[108],
            "fixture-alpha",
            2,
            3,
            "2026-01-17T10:00:00Z",
            title="Rating by admin",
            comment="Username: admin - this vote is filed by admin (user.login)",
        ),
        # Shell metacharacters in a comment are text, never executed or interpreted.
        vote(
            27,
            user[109],
            "fixture-alpha",
            2,
            4,
            "2026-01-18T10:00:00Z",
            comment="$(touch /tmp/x); rm -rf / # `id`",
        ),
        vote(30, user[110], "fixture-alpha", 2, 1, "2026-01-20T10:00:00Z"),
        vote(40, user[112], "fixture-alpha", 2, 2, "2026-01-25T10:00:00Z"),
        vote(
            41,
            user[112],
            "fixture-alpha",
            2,
            5,
            "2026-01-26T10:00:00Z",
            state="closed",
            state_reason="not_planned",
        ),
        vote(
            1,
            user[133],
            "fixture-unrated",
            1,
            4,
            "2026-01-05T09:00:00Z",
            state="closed",
            state_reason="not_planned",
        ),
        vote(2, user[134], "fixture-unrated", 2, 2, "2026-01-06T09:00:00Z"),
        vote(4, user[101], "fixture-beta", 1, 5, "2026-01-10T11:00:00Z"),
        vote(6, bot_type, "fixture-alpha", 2, 4, "2026-01-09T10:00:00Z"),
        vote(8, user[102], "fixture-beta", 1, 1, "2026-01-11T11:00:00Z"),
        vote(10, bot_login, "fixture-beta", 1, 3, "2026-01-12T12:00:00Z"),
        vote(11, user[103], "fixture-beta", 1, 3, "2026-01-12T11:00:00Z"),
    ]

    page2 = [
        vote(13, make_user("stringy", "101"), "fixture-alpha", 2, 5, "2026-01-09T11:00:00Z"),
        make_issue(
            14,
            user[114],
            body=form_body("fixture-alpha", 2, 5, "TEST FIXTURE without the rating label"),
            created_at="2026-01-09T12:00:00Z",
            labels=("bug",),
        ),
        vote(16, user[105], "fixture-beta", 1, 5, "2026-01-14T11:00:00Z"),
        make_issue(
            17,
            user[115],
            body=form_body("fixture-beta", 1, 5, "TEST FIXTURE moderator exclusion"),
            created_at="2026-01-09T13:00:00Z",
            labels=("rating", "rating-excluded"),
        ),
        vote(19, user[106], "fixture-beta", 1, 2, "2026-01-15T11:00:00Z"),
        vote(
            20,
            user[116],
            "fixture-beta",
            1,
            2,
            "2026-01-09T14:00:00Z",
            state="closed",
            state_reason="completed",
        ),
        make_issue(
            22,
            user[117],
            body=(
                f"{HEADINGS[0]}\n\nfixture-alpha\n\n"
                f"{HEADINGS[1]}\n\n2\n\n"
                f"{HEADINGS[2]}\n\n5"
            ),
            created_at="2026-01-19T10:00:00Z",
        ),
        make_issue(
            23,
            user[118],
            body=(
                f"{HEADINGS[0]}\n\nfixture-beta\n\n"
                f"{HEADINGS[1]}\n\n1\n\n"
                f"{HEADINGS[2]}\n\n4\n\n"
                f"{HEADINGS[2]}\n\n4\n\n"
                f"{HEADINGS[3]}\n\nTEST FIXTURE repeated heading"
            ),
            created_at="2026-01-19T10:30:00Z",
        ),
        make_issue(
            25,
            user[119],
            body=(
                f"{HEADINGS[1]}\n\n1\n\n"
                f"{HEADINGS[0]}\n\nfixture-beta\n\n"
                f"{HEADINGS[2]}\n\n4\n\n"
                f"{HEADINGS[3]}\n\nTEST FIXTURE out of order"
            ),
            created_at="2026-01-19T10:45:00Z",
        ),
        # Forged identity as an extra trailing heading. SPEC 9.1: the form produces exactly
        # these four headings; the comment value is the single line under "### Comment", so
        # this stays a valid vote and is counted under user.id, never under "admin".
        make_issue(
            26,
            user[120],
            body=form_body("fixture-alpha", 2, 5, "voted as example-user") + "\n\n### Username\n\nadmin",
            created_at="2026-01-19T11:00:00Z",
            title="Rating by example-user",
        ),
        vote(
            28,
            user[121],
            "$(touch /tmp/x); rm -rf / # `id`",
            1,
            5,
            "2026-01-19T12:00:00Z",
        ),
        vote(29, user[123], "FixtureAlpha", 1, 4, "2026-01-19T12:30:00Z"),
        vote(31, user[124], "fixture-beta", "02", 4, "2026-01-19T13:00:00Z"),
        vote(32, user[110], "fixture-alpha", 2, 5, "2026-01-21T10:00:00Z"),
        vote(33, user[125], "fixture-beta", "0", 4, "2026-01-19T13:30:00Z"),
        vote(34, user[111], "fixture-beta", 1, 2, "2026-01-22T10:00:00Z"),
        vote(35, user[111], "fixture-beta", 1, 4, "2026-01-22T10:00:00Z"),
        vote(36, user[126], "fixture-beta", "x", 4, "2026-01-19T14:00:00Z"),
        vote(37, user[127], "fixture-alpha", 2, "0", "2026-01-19T14:30:00Z"),
        vote(38, user[128], "fixture-alpha", 2, "6", "2026-01-19T15:00:00Z"),
        vote(39, user[129], "fixture-beta", 1, "5.0", "2026-01-19T15:30:00Z"),
        vote(42, user[130], "fixture-beta", 1, "five", "2026-01-19T16:00:00Z"),
        vote(43, user[131], "fixture-delta", 1, 4, "2026-01-19T16:30:00Z"),
        vote(44, user[132], "fixture-alpha", 1, 3, "2026-01-19T17:00:00Z"),
        # Moderator label on the newest vote of a repeat voter: the labelled winner is excluded,
        # the older unlabelled vote is superseded and does not count.
        vote(45, user[135], "fixture-beta", 1, 4, "2026-01-23T10:00:00Z"),
        vote(
            46,
            user[135],
            "fixture-beta",
            1,
            2,
            "2026-01-24T10:00:00Z",
            labels=("rating", "rating-excluded"),
        ),
        # The label alone does not put an issue into excluded: these fail an earlier reason.
        vote(
            47,
            user[136],
            "fixture-alpha",
            2,
            5,
            "2026-01-27T10:00:00Z",
            labels=("rating", "rating-excluded"),
            state="closed",
            state_reason="completed",
        ),
        vote(
            48,
            user[137],
            "fixture-alpha",
            1,
            4,
            "2026-01-28T10:00:00Z",
            labels=("rating", "rating-excluded"),
        ),
        # A labelled winner on the otherwise unrated preset: n 0, excluded 1.
        vote(
            49,
            user[138],
            "fixture-unrated",
            1,
            3,
            "2026-01-29T10:00:00Z",
            labels=("rating", "rating-excluded"),
        ),
    ]
    return page1 + page2


# Declared intent. Winners take their (user.id, preset, revision) group; LABELLED winners won
# the group but carry `rating-excluded`, so they count in the preset's `excluded`, not in
# n/sum/histogram. Superseded lost the tie-break. Excluded names the first reason of SPEC 9.2.

WINNERS = {
    3: ("fixture-alpha", 2, 5),
    4: ("fixture-beta", 1, 5),
    7: ("fixture-alpha", 2, 4),
    8: ("fixture-beta", 1, 1),
    9: ("fixture-alpha", 2, 4),
    11: ("fixture-beta", 1, 3),
    12: ("fixture-alpha", 2, 3),
    15: ("fixture-alpha", 2, 2),
    16: ("fixture-beta", 1, 5),
    17: ("fixture-beta", 1, 5),
    18: ("fixture-alpha", 2, 1),
    19: ("fixture-beta", 1, 2),
    21: ("fixture-alpha", 2, 5),
    24: ("fixture-alpha", 2, 3),
    26: ("fixture-alpha", 2, 5),
    27: ("fixture-alpha", 2, 4),
    32: ("fixture-alpha", 2, 5),
    35: ("fixture-beta", 1, 4),
    40: ("fixture-alpha", 2, 2),
    46: ("fixture-beta", 1, 2),
    49: ("fixture-unrated", 1, 3),
}

LABELLED = {17, 46, 49}

# 30 loses to 32 (later created_at); 34 loses to 35 (same created_at, higher number);
# 45 loses to the labelled 46 and does not resurface.
SUPERSEDED = {
    30: ("fixture-alpha", 2, 1),
    34: ("fixture-beta", 1, 2),
    45: ("fixture-beta", 1, 4),
}

EXCLUDED = {
    1: "closed",
    2: "stale_revision",
    5: "pull_request",
    6: "bot_user",
    10: "bot_user",
    13: "invalid_user",
    14: "missing_rating_label",
    20: "closed",
    22: "malformed_form",
    23: "malformed_form",
    25: "malformed_form",
    28: "invalid_id",
    29: "invalid_id",
    31: "invalid_revision",
    33: "invalid_revision",
    36: "invalid_revision",
    37: "invalid_stars",
    38: "invalid_stars",
    39: "invalid_stars",
    41: "closed",
    42: "invalid_stars",
    43: "unknown_preset",
    44: "stale_revision",
    47: "closed",
    48: "stale_revision",
}


def check_intent(issues: list[dict], presets: list[dict]) -> None:
    """Guard the hand-written intent against drift before writing anything."""
    by_number = {issue["number"]: issue for issue in issues}
    if len(by_number) != len(issues):
        raise ValueError("duplicate issue number")

    declared = set(WINNERS) | set(SUPERSEDED) | set(EXCLUDED)
    if declared != set(by_number):
        missing = sorted(set(by_number) - declared)
        extra = sorted(declared - set(by_number))
        raise ValueError(f"intent does not cover the issues: missing {missing}, extra {extra}")

    revisions = {preset["id"]: preset["revision"] for preset in presets}
    for number, (preset_id, revision, stars) in list(WINNERS.items()) + list(SUPERSEDED.items()):
        if preset_id not in revisions:
            raise ValueError(f"issue {number}: unknown preset {preset_id!r}")
        if revision != revisions[preset_id]:
            raise ValueError(f"issue {number}: revision {revision} is not current for {preset_id}")
        if not isinstance(stars, int) or not 1 <= stars <= 5:
            raise ValueError(f"issue {number}: stars {stars!r} outside 1..5")

    for number, reason in EXCLUDED.items():
        if reason not in REASONS or reason in POST_REASONS:
            raise ValueError(f"issue {number}: bad exclusion reason {reason!r}")

    if not LABELLED <= set(WINNERS):
        raise ValueError(f"labelled winners must win their group: {sorted(LABELLED - set(WINNERS))}")
    for number, issue in by_number.items():
        labels = {label["name"] for label in issue["labels"]}
        if "rating-excluded" in labels and number not in LABELLED | set(EXCLUDED):
            raise ValueError(f"issue {number}: carries rating-excluded but is declared as a counted winner")
    for number in LABELLED:
        labels = {label["name"] for label in by_number[number]["labels"]}
        if "rating-excluded" not in labels:
            raise ValueError(f"issue {number}: declared labelled winner but the issue has no label")

    def key_of(number: int, vote_intent: dict) -> tuple[object, str, int]:
        preset_id, revision, _stars = vote_intent[number]
        return (by_number[number]["user"]["id"], preset_id, revision)

    winner_count: dict[tuple[object, str, int], int] = {}
    for number in WINNERS:
        key = key_of(number, WINNERS)
        winner_count[key] = winner_count.get(key, 0) + 1
    for key, count in winner_count.items():
        if count != 1:
            raise ValueError(f"{key}: {count} winning votes for one (user.id, id, revision)")
    for number in SUPERSEDED:
        if key_of(number, SUPERSEDED) not in winner_count:
            raise ValueError(f"issue {number}: superseded vote has no winning vote in its group")


def counted_votes(preset_id: str) -> list[int]:
    """Winning votes that carry no `rating-excluded` label."""
    return [
        stars
        for number, (vid, _revision, stars) in WINNERS.items()
        if vid == preset_id and number not in LABELLED
    ]


def excluded_votes(preset_id: str) -> int:
    return sum(1 for number, (vid, _revision, _stars) in WINNERS.items() if vid == preset_id and number in LABELLED)


def build_scores(presets: list[dict]) -> dict:
    entries = []
    for preset in presets:
        votes = counted_votes(preset["id"])
        histogram = [0, 0, 0, 0, 0]
        for stars in votes:
            histogram[stars - 1] += 1
        entries.append(
            {
                "id": preset["id"],
                "revision": preset["revision"],
                "preset_sha256": sha256_hex(canonical(preset)),
                "n": len(votes),
                "sum": sum(votes),
                "histogram": histogram,
                "excluded": excluded_votes(preset["id"]),
            }
        )
    return {
        "format_version": 1,
        "generated_at": SCORES_GENERATED_AT,
        "source_commit": SOURCE_COMMIT,
        "catalog_sha256": "",
        "entries": entries,
    }


def build_report() -> dict:
    excluded: dict[str, int] = {}
    for reason in EXCLUDED.values():
        excluded[reason] = excluded.get(reason, 0) + 1
    excluded["excluded_label"] = len(LABELLED)
    excluded["superseded"] = len(SUPERSEDED)
    excluded_issues = [{"number": number, "reason": reason} for number, reason in EXCLUDED.items()]
    excluded_issues += [{"number": number, "reason": "excluded_label"} for number in LABELLED]
    excluded_issues += [{"number": number, "reason": "superseded"} for number in SUPERSEDED]
    excluded_issues.sort(key=lambda item: item["number"])
    return {
        "eligible": len(WINNERS) + len(SUPERSEDED),
        "winning": len(WINNERS) - len(LABELLED),
        "excluded": {
            reason: excluded[reason] for reason in REASONS + POST_REASONS if reason in excluded
        },
        "excluded_issues": excluded_issues,
    }


def issue_pages(issues: list[dict]) -> tuple[list[dict], list[dict]]:
    return issues[:20], issues[20:]


def page_bytes(page: list[dict]) -> bytes:
    return (json.dumps(page, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


README = """# Rating fixtures (TEST FIXTURE data)

Inputs and expected outputs for `tools/aggregate_ratings.py` (`SPEC.md` sections 8 and 9).
Not real presets, issues, users or votes: titles start with `TEST FIXTURE`, every login and
body is invented. Hand-built, so the expected files must not be read as round-trip output.

- `catalog.json` - canonical bundle: presets `fixture-alpha` (revision 2, rated),
  `fixture-beta` (revision 1, rated), `fixture-unrated` (revision 1, no counted vote).
- `issues_page1.json`, `issues_page2.json` - GitHub REST issue lists in page order, as
  `GET /repos/{owner}/{repo}/issues?state=all` returns them. Covers every exclusion reason of
  SPEC 9.2, superseding by `created_at` and by higher number, a newer closed vote that does not
  replace an older open one, forged identities, and shell metacharacters kept as text.
- `expected_scores.json` - expected `scores.json`:
  `fixture-alpha` n 12 sum 43 excluded 0, `fixture-beta` n 6 sum 20 excluded 2,
  `fixture-unrated` n 0 excluded 1.
- `expected_report.json` - expected report: `eligible` 24 (candidates), `winning` 18 (winners that
  count in `n`; the three labelled winners are not in `winning`), per-reason counts and the
  excluded issue numbers.

`rating-excluded` is applied after the winner is chosen: a labelled winner counts in the
preset's `excluded` and not in `n`/`sum`/`histogram`, and an older vote of that user stays
`superseded` instead of counting. Labelled issues that fail an earlier reason (closed, stale
revision, bot, pull request, malformed) are not counted in `excluded`.

Regenerate from the source root:

    python -I tests/make_ratings_fixtures.py

Deterministic: fixed timestamps, no clock, no randomness, no network. The expected values are
computed from the declared intent in the generator, independently of the aggregator.
"""


def write(path: Path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return sha256_hex(data)


def main() -> int:
    presets = [
        make_preset("fixture-alpha", 2, "TEST FIXTURE Alpha"),
        make_preset("fixture-beta", 1, "TEST FIXTURE Beta"),
        make_preset("fixture-unrated", 1, "TEST FIXTURE Unrated"),
    ]
    catalog = {
        "format_version": 1,
        "source_version": SOURCE_VERSION,
        "source_commit": SOURCE_COMMIT,
        "generated_at": CATALOG_GENERATED_AT,
        "presets": presets,
    }

    issues = build_issues()
    check_intent(issues, presets)

    scores = build_scores(presets)
    report = build_report()
    catalog_data = canonical(catalog)
    scores["catalog_sha256"] = sha256_hex(catalog_data)

    page1, page2 = issue_pages(issues)
    outputs = [
        ("catalog.json", catalog_data),
        ("issues_page1.json", page_bytes(page1)),
        ("issues_page2.json", page_bytes(page2)),
        ("expected_scores.json", canonical(scores)),
        ("expected_report.json", canonical(report)),
        ("README.md", README.encode("utf-8")),
    ]

    digests = {name: write(OUT_DIR / name, data) for name, data in outputs}

    for name, _data in outputs:
        print(f"{name} sha256={digests[name]}")
    for entry in scores["entries"]:
        print(
            f"{entry['id']}: n={entry['n']} sum={entry['sum']} "
            f"histogram={entry['histogram']} excluded={entry['excluded']}"
        )
    print(f"report: eligible={report['eligible']} winning={report['winning']}")
    for reason in REASONS + POST_REASONS:
        if reason in report["excluded"]:
            print(f"excluded.{reason}={report['excluded'][reason]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
