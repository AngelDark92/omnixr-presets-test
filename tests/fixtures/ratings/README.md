# Rating fixtures (TEST FIXTURE data)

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
