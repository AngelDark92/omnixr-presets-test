# OmniXR presets test

This is a test source for the OmniXR preset browser, published at AngelDark92/omnixr-presets-test. It holds one test preset, `presets/galaxy_xr/test-preset.json`, which is not tuned and not a recommendation. Use it to try adding a source, previewing a preset, rating and the release flow. The rest of this page is the template's own README, kept as is.

# OmniXR preset source template

This is a template for a source of OmniXR settings presets. OmniXR is a streaming system for wireless XR headsets: a PC host and a headset app that stream PC games to the headset over the network. It isn't tied to one device. What differs between headsets (names, icons, input profiles, reference view and refresh rate, defaults) lives in headset profiles, and Galaxy XR is the profile that ships today. A preset only makes sense next to a profile, which is why every preset names its `headset_id`.

A preset is a small JSON file that sets a chosen group of the app's settings for one headset: transport, codec, foveation and the like. The repository holds data only, and the app never runs anything from it. People who've found a good configuration for their headset, GPU and network publish it here. Other users browse those presets in the app, preview exactly what each one would change, and load the ones they want.

The model is simple. Anyone can create a repository from this template and put only their own presets in it. OmniXR users add whichever repositories they trust as sources. The app downloads each source's catalog, shows the presets grouped by headset, and the user decides which one to preview and load. Nothing is applied behind their back.

Ratings follow the same split. Each repository keeps the ratings for its own presets, and votes are public GitHub issues. A preset stays Unrated until somebody rates it.

That last part has a trade-off you should know about before you rely on a score. The maintainers of a repository can exclude or remove votes on their own presets, so a score is only as honest as the people running that repository. OmniXR doesn't hide this. Next to the score it shows how many votes were counted, which source they came from and how many votes a maintainer excluded. Scores with few votes are also pulled toward 3 stars on purpose: one 5-star vote doesn't turn a preset into a 5.

`SPEC.md` is the normative description of every file, tool and reason code mentioned here. If this page and the spec disagree, the spec is right.

## Quickstart

### 1. Use this template

Choose "Use this template" on GitHub and create your own public repository. If the button is missing, switch on "Template repository" in the template's settings first.

### 2. Configure

Edit `source.json`. It has six keys, all required, and no others are allowed:

- `display_name` (1 to 80 characters) and `description` (up to 500).
- `source_version`, a semver such as `0.1.0`. You raise it before every release.
- `license`, an SPDX id. The presets in the template are dedicated to the public domain (CC0-1.0).
- `maintainers`, between 1 and 20 GitHub handles.

Then change a few things in the repository settings on GitHub. They're easy to forget and the first release fails or the first vote goes uncounted without them.

1. Turn on Issues and Actions.
2. Create four labels with exactly these names: `rating`, `rating-excluded`, `edit-request` and `report`. The issue forms put the first, third and fourth on new issues. Without `rating` no vote counts at all, because the aggregator ignores issues that lack it. Only maintainers should be able to apply `rating-excluded`.
3. Protect the default branch. Require a pull request, require the status check `validate`, require branches to be up to date before merging, and require review from Code Owners. The up-to-date rule matters: two pull requests that both raise the same revision shouldn't both merge, so the second one has to be rebased and validated again.
4. Create an environment called `release`, add yourself (or whoever should sign off) as a required reviewer, and limit its deployment branches to the default branch. The publish workflow waits on this environment until a reviewer approves.
5. Edit `.github/CODEOWNERS`. Replace `@your-github-handle` with your handle and uncomment the lines. The file routes review requests and grants no access by itself. Cover `/.github/`, `/tools/`, `/tests/`, `/SPEC.md` and `/schemas/`; add `/tests/` if the file you got doesn't list it.

One catch with code-owner review: if you are the only owner, you can't approve your own pull requests, and GitHub will block them. Either give yourself a bypass in the branch rule, or add a second owner. For a solo test repository the bypass is the practical choice.

A pull request can change workflow files. On a pull request the validator runs the base commit's tools, but the publish and ratings workflows run from the default branch after the merge. So any change under `tools/` or `.github/` deserves an owner's eyes before it lands.

`validate.yml` runs its push check on `main`. If your default branch has another name, change that trigger.

### 3. Add a preset

Put each preset in `presets/<headset_id>/<id>.json`. The directory must match the preset's `headset_id` (for example `galaxy_xr`), the file name must match its `id`, and a new preset starts at `revision` 1.

You can export a preset from OmniXR or write one by hand. For the shape, look at `tests/golden/repo/ok-example/presets/galaxy_xr/fixture-example.json`. It's a test fixture, not a recommendation, and it only carries the minimum settings every preset needs. Fields, limits and the settings path rules are in `SPEC.md`, sections 4 and 5.

Two rules surprise people. Every preset has to carry its transport and, when the transport has one, its codec as explicit settings that agree with the metadata. And publishing refuses a preset that contains a retired or excluded settings path. The app is more forgiving: when it loads a preset it skips such an entry, lists it with the reason, and never converts it to something else. That's why a file can pass validation and still show a few entries as not loaded in the app.

### 4. Validate

```sh
python3 -I tools/validate.py
python3 -I -m unittest discover -s tests
```

`validate.py` exits 0 when it finds nothing, 1 when it finds problems and 2 on a usage or internal error. Each finding is one line, `<file>: <code>: <detail>`, and the codes are indexed in `SPEC.md`, section 10. The tests cover the tools and the golden cases in `tests/golden/`.

Revision rules compare against a base tree:

```sh
python3 -I tools/validate.py --root . --base-root <directory with the default branch tree>
```

If `python3` isn't on your PATH, use `python`.

### 5. Release

Open Actions, choose `publish`, and run it on the default branch. It validates the tree first. Then it stops and waits for a reviewer of the `release` environment. Approve it there, and it builds the catalog and creates a release tagged `v<source_version>` with exactly one asset, `presets.catalog.json`. It refuses a tag that already exists or a version that isn't newer than your latest release. GitHub adds source archives to every release on its own; the app ignores them.

Raise `source_version` before each release, through a pull request. A version with a suffix such as `-rc.1` is published as a prerelease, and the app reads the latest stable release, so use plain semver for anything you want users to get.

### 6. Add the repository in OmniXR

Open the preset sources page in OmniXR and add `owner/repo` or `https://github.com/owner/repo`. The app reads the `presets.catalog.json` asset of the latest stable release. Only public repositories on github.com work.

Workflows run on GitHub only. You can't run them from a local checkout, so the first real test of `publish` and `ratings` happens in the repository itself.

## Ratings

A vote is an issue created from the "Rate a preset" form, which applies the `rating` label. The ratings workflow collects the votes and writes `scores.json` to a branch called `ratings`. It never writes to the default branch.

The workflow identifies a voter by the numeric account id GitHub reports, never by any text in the issue. For one account, one preset id and one revision, the latest vote wins. That's the latest by creation time, so editing an issue doesn't move it forward. Closing an issue withdraws the vote; to withdraw completely, close every vote issue you opened for that preset. A vote for a revision that's no longer the current one in the catalog doesn't count.

Moderators can add `rating-excluded` to a vote. It then stops counting toward the score, and it also doesn't fall back to an older vote by the same person. Instead it's tallied separately as an excluded vote, one per account and revision at most, and the app shows that number next to the vote count. Closed issues, bots, pull requests, malformed forms and votes for old revisions are simply ignored and don't show up as excluded.

The workflow runs when issues change and once a day, and it reads the published catalog, so it needs a release first. Expect scores to lag the votes by a run. The weighted score, `(sum + 15) / (n + 5)`, is computed by the app and isn't stored. The aggregator counts accounts and doesn't check that an account belongs to a real person.

## Layout

```
source.json                       the source description
presets/<headset_id>/<id>.json    one preset per file
schemas/                          JSON Schemas (informative)
tools/                            validator, catalog builder, ratings aggregator
tests/                            unit tests, golden cases, fixtures
.github/                          workflows, issue forms, CODEOWNERS
SPEC.md                           the normative specification
LICENSE, LICENSE-PRESETS          licences
```

Only `source.json` and `presets/` feed a release. Nothing in `tests/` or `tools/` ever ships.

## Licences

Tools, workflows and documentation are MIT (`LICENSE`). The preset data under `presets/` and the test data under `tests/golden/` are CC0-1.0 (`LICENSE-PRESETS`). If you want a different licence for your presets, change `license` in `source.json` and replace `LICENSE-PRESETS`.

## What this template doesn't do

It doesn't serve private repositories, so a source is public by definition. It doesn't host anything itself; the app reads github.com. It doesn't load plugins, and the app never runs code from a source. And it doesn't add a default community source to the app: every source is something a user chose to add.

`CONTRIBUTING.md` covers the day-to-day workflow for presets.
