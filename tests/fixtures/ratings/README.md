# Rating fixtures (TEST FIXTURE data)

Inputs and expected outputs for `tools/aggregate_ratings.py` (`SPEC.md` sections 8 and 9).
Not real presets, issues, users or votes: titles start with `TEST FIXTURE`, every login and
body is invented. Hand-built, so the expected files must not be read as round-trip output.

- `catalog.json` - canonical bundle: presets `fixture-alpha` (revision 2, rated),
  `fixture-beta` (revision 1, rated), `fixture-unrated` (revision 1, no valid vote).
- `issues_page1.json`, `issues_page2.json` - GitHub REST issue lists in page order, as
  `GET /repos/{owner}/{repo}/issues?state=all` returns them. Covers every exclusion reason of
  SPEC 9.2, superseding by `created_at` and by higher number, a newer closed vote that does not
  replace an older open one, forged identities, and shell metacharacters kept as text.
- `expected_scores.json` - expected `scores.json`: `fixture-alpha` n 12 sum 43, `fixture-beta`
  n 6 sum 20, `fixture-unrated` n 0.
- `expected_report.json` - expected report: `eligible` 20, `winning` 18, per-reason counts and
  the excluded issue numbers.

Regenerate from the source root:

    python -I tests/make_ratings_fixtures.py

Deterministic: fixed timestamps, no clock, no randomness, no network. The expected values are
computed from the declared intent in the generator, independently of the aggregator.
