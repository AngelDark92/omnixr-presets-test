# Contributing to this preset source

Presets are JSON files in `presets/`. The rules live in `SPEC.md`. This page covers how changes move through the repository.

## Add a preset

Put the file at `presets/<headset_id>/<id>.json`. The directory has to match `headset_id`, the file name has to match `id`, and the id must be unique across the whole source, whatever the headset.

Start at `revision` 1. A new id with any other revision is rejected (`revision.new_not_one`). Fill in what you really tested: `tested_app_version`, `tested_streaming_host`, `transport` and `codec`. Use `codec: null` for the `PyroWave` and `Astc` transports and a real codec for `Video`. The settings must also carry the transport (and the codec, when there is one) as explicit entries that agree with those fields. Add yourself to `authors`, write a `changelog` entry, and open a pull request using the template. Every field has a bound; they're listed in `SPEC.md`, section 4.

## Edit a preset

Keep the same `id` and path. Raise `revision` by exactly one and describe the change in `changelog`. The repository checks in `SPEC.md`, section 6, compare your branch with the base branch, and they're strict in both directions:

- Changing content without raising the revision is rejected (`revision.same_revision_changed`).
- Raising the revision with nothing else changed is rejected too (`revision.no_content_change`).
- Jumping by more than one is `revision.skipped`, and going down is `revision.decreased`.
- Identical content at the same revision is fine, so a rebase that changes nothing needs no new revision.

If you can't edit the file yourself, open the "Request a preset edit" form. Give the preset id, the revision your proposal is based on, and the change you'd like. The issue is only a proposal. A maintainer turns it into a pull request, and the same validation applies there.

Concurrent edits happen. When someone else's change moves the base revision under yours, rebase onto the default branch and validate again before you merge.

## Moderation

Every maintainer sees edit requests. The author of a preset reviews changes to it, and a maintainer with write access merges the validated pull request. `CODEOWNERS` routes review requests to its owners and, when the branch rule "Require review from Code Owners" is on, can require one. It grants no write access on its own.

Pull requests run the base commit's validator and the base commit's unit tests against the pull request's tree, so a pull request can't weaken the checker that judges it. It can still edit `.github/workflows/`, and the publish and ratings workflows run from the default branch after the merge. That's why changes to tools and workflows need an owner's review.

## Reports

If a preset is broken, unsafe, filed under the wrong headset or infringes something, use the "Report a preset" form and give the preset id and the revision you looked at. Maintainers can deprecate or remove a preset in a later release. Removal only affects future catalogs: OmniXR never rewrites settings a user has already saved.

## Rating forms

Each account gets one vote per preset id and revision. Edit the issue to change it, close it to withdraw it. A maintainer can add `rating-excluded` to a vote without deleting it; the vote then stops counting toward the score and shows up in the app as an excluded vote. Votes for a revision that's no longer current don't count, so rate the revision the app shows. The exact rules are in `SPEC.md`, section 9.

## Privacy in settings

A preset must never contain personal data, pairing or authentication data, hostnames, serial numbers, IP or MAC addresses, or SSIDs. `SPEC.md`, section 5.3, lists the denied paths and segment names. `tools/path_policy.json` holds a copy, and that copy is what makes the validator catch them.

A denied or retired path is refused wherever it appears: as an entry's path, as an ancestor of a denied or retired path (`settings.path_covers_denied`), and at any depth inside a value (`SPEC.md`, section 4.1). An allowed parent setting can't smuggle one in. Retired paths (section 5.4) are reported as unloadable and never converted.

Publishing and loading differ here on purpose. The validator refuses a preset with a denied or retired path. The app loads the preset, skips that entry and lists it with its reason. And the app's own allowlist is stricter than the copy in this repository, so a preset can pass the validator and still lose entries in the app for an unclassified path, a wrong type or a value out of range.

Eye and face sharing settings are allowed in presets (`SPEC.md`, section 5.5): `headset.eye_tracking`, its `forward_to_vrchat` and `share_with_pc_applications` children, and `headset.face_tracking`. They appear in the preview like any other change, and nothing loads until the user presses "Load changes". Settings that need a SteamVR restart then wait in the pending bar until the user presses Apply, and the others take effect right away. Consent prompts and headset permission requests still appear. A preset never carries eye or face sample data.

The same care applies to issues. Don't post serials, hostnames, IP or MAC addresses, SSIDs, tokens or keys there either.

## Before you open a pull request

```sh
python3 -I tools/validate.py
python3 -I -m unittest discover -s tests
python3 -I tools/validate.py --root . --base-root <directory with the default branch tree>
```

On a pull request CI runs the base commit's validator with `--base-root`, plus the base commit's unit tests. On a push to the default branch it runs the tree's own tools and tests. Exit codes and reason codes are in `SPEC.md`, sections 10 and 11. If `python3` isn't on your PATH, use `python`.

## Licence of contributions

Presets contributed here are dedicated to the public domain under CC0-1.0 (`LICENSE-PRESETS`), and the pull request template asks you to confirm that. Tools and documentation are MIT (`LICENSE`). A source owner who wants another licence for the presets changes `license` in `source.json` and replaces `LICENSE-PRESETS`.
