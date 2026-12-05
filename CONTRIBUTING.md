# Contributing to this preset source

Presets are JSON files in `presets/`. The rules are in `SPEC.md`; this page is the workflow around them.

## Add a preset

1. Put the file at `presets/<headset_id>/<id>.json`. The directory name must equal `headset_id`, the file name must equal `id`, and `id` must be unique in the whole source.
2. Set `revision` to 1. A new id with any other revision is rejected (`revision.new_not_one`).
3. Fill in what you actually tested: `tested_app_version`, `tested_streaming_host`, `transport` and `codec`. `codec` must be `null` for `PyroWave` and `Astc` transports, and set for `Video`.
4. List yourself in `authors` and write a `changelog` entry.
5. Open a pull request and fill in the template.

`changelog` and every other field are bounded; see `SPEC.md` section 4.

## Edit a preset

Use the same `id` and file path, raise `revision` by exactly one, and add a `changelog` entry that says what changed. Open a pull request.

The repository checks in `SPEC.md` section 6 apply against the base branch:

- Raising the revision without changing anything else is rejected (`revision.no_content_change`).
- Changing content without raising the revision is rejected (`revision.same_revision_changed`).
- Raising it by more than one is rejected (`revision.skipped`); lowering it is rejected (`revision.decreased`).
- Same revision with identical content is fine, so a rebase that changes nothing needs no new revision.

If you cannot edit the file yourself, open the "Request a preset edit" form. Name the preset id and the base revision the proposal was written against, and describe the change. That issue is a proposal only. A maintainer turns it into a pull request, and the validation rules apply there.

Run the checks locally before you push, and rebase onto the default branch before merging. If another change moved the base revision under you, revalidate after the rebase.

## Moderation

All maintainers see edit requests. The preset author reviews their own preset, and a maintainer with write access merges the validated pull request. `CODEOWNERS` routes review requests to the listed owners and, with "Require review from Code Owners" enabled, can require one; it grants no write access on its own.

Pull requests run the base commit's validator against the pull request tree, and the base commit's unit tests, so a pull request cannot weaken the validator that checks it. It can still change `.github/workflows/`, and the publish and ratings workflows run from the default branch after merge. Tool and workflow changes therefore need an owner's review.

## Reports

Use the "Report a preset" form for a preset that is broken, unsafe, misfiled or infringing. Name the preset id and the revision you tested.

Maintainers review reports and can deprecate or remove a preset in a later release. Removing a preset only removes it from future releases: OmniXR never rewrites settings a user already saved.

## Rating forms

One vote per account, preset id and revision. To change your vote, edit the issue; to withdraw it, close it. A moderator can add `rating-excluded` to stop a vote without deleting it. Votes on a revision that is no longer current are excluded, so rate the revision the app shows. The rules are in `SPEC.md` section 9.

## Privacy in settings

A preset must never carry personal data, pairing or authentication data, hostnames, serial numbers, IP or MAC addresses, or SSIDs. `SPEC.md` section 5.3 lists the denied paths and segment names, and `tools/path_policy.json` copies them so the validator catches them.

- A denied or retired path is refused wherever it appears: as an entry path, as an ancestor of a denied or retired path (`settings.path_covers_denied`), and at any depth inside a value (`SPEC.md` section 4.1). An allowed parent setting cannot carry one in.
- Retired paths (`SPEC.md` section 5.4) are reported unloadable, never converted.
- The app's allowlist is stricter than this copy. A preset can pass the validator and still be skipped by the app for a path it does not classify, or for a wrong type or out-of-range value.

Eye and face sharing settings are allowed in a preset (`SPEC.md` section 5.5): `headset.eye_tracking`, its `forward_to_vrchat` and `share_with_pc_applications` children, and `headset.face_tracking`. They are previewed like any other change and staged only by the user's own Apply, and consent prompts and headset permission requests are unchanged. A preset carries settings only, never eye or face sample data.

Do not put such data in an issue either. Never post serials, hostnames, IP or MAC addresses, SSIDs, tokens or keys.

## Before you open a pull request

```sh
python3 -I tools/validate.py
python3 -I -m unittest discover -s tests
python3 -I tools/validate.py --root . --base-root <directory with the default branch tree>
```

On a pull request, CI runs the base commit's validator with `--base-root` and the base commit's unit tests. On a push to the default branch it runs the tree's own tools and tests. Exit codes and reason codes: `SPEC.md` sections 10 and 11. If `python3` is not on your PATH, use `python`.

## Licence of contributions

Presets contributed to this source are dedicated to the public domain under CC0-1.0 (`LICENSE-PRESETS`), and the pull request template asks you to confirm that. Tools and documentation are MIT (`LICENSE`). A source owner who wants another licence for the presets changes `license` in `source.json` and replaces `LICENSE-PRESETS`.
