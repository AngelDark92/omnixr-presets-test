# OmniXR preset source template

A public GitHub repository that holds OmniXR presets. It is data only: JSON that the app reads, never code the app runs.

`SPEC.md` is the normative format for every file, tool and reason code mentioned here. Start there when something disagrees with this page.

## Quickstart

### 1. Use this template

Select "Use this template" on GitHub and create your own public repository. If the button is missing, enable "Template repository" in the repository settings first.

### 2. Configure

Edit `source.json`. All six keys are required and no others are allowed:

- `display_name`, 1 to 80 characters, and `description`, up to 500.
- `source_version`, a semver such as `0.1.0`. Bump it before each release.
- `license`, an SPDX id. The presets in this template are dedicated to the public domain (CC0-1.0).
- `maintainers`, 1 to 20 GitHub handles.

Then in the repository settings:

1. Enable Issues and Actions.
2. Create the labels `rating`, `rating-excluded`, `edit-request` and `report`. The issue forms and the ratings workflow use them.
3. Protect the default branch: require a pull request, require the status check `validate`, require branches to be up to date before merging, and require review from Code Owners. Up to date matters: two pull requests that bump the same revision must not both merge, and the second one revalidates after the rebase.
4. Create an environment named `release`, add required reviewers, and restrict its deployment branches to the default branch.
5. Edit `.github/CODEOWNERS`: replace `@your-github-handle` and uncomment the lines you want. It routes review requests; it grants no access. The owner rules must cover `/.github/`, `/tools/`, `/tests/`, `/SPEC.md` and `/schemas/`, so add `/tests/` if the file does not list it.

A pull request can change the workflow files. On a pull request, the validator runs the base commit's tools, but the publishing and ratings workflows run after merge, from the default branch. That is why tool and workflow changes need an owner's review before merging.

`validate.yml` runs its push check on `main`. If your default branch has another name, change that trigger.

### 3. Add a preset

Put one preset in `presets/<headset_id>/<id>.json`. The directory name must equal the preset's `headset_id` (for example `galaxy_xr`) and the file name must equal its `id`. A new preset starts at `revision` 1.

Export the preset from OmniXR, or copy the shape of `tests/golden/repo/ok-example/presets/galaxy_xr/fixture-example.json`. That file is a test fixture, not a recommendation: its title and description say so, and its settings list is empty. Fields, limits and the settings path policy are in `SPEC.md` sections 4 and 5.

### 4. Validate

```sh
python3 -I tools/validate.py
python3 -I -m unittest discover -s tests
```

`validate.py` exits 0 with no findings, 1 with findings, and 2 on a usage or internal error. Each finding is one line, `<file>: <code>: <detail>`, and the reason codes are indexed in `SPEC.md` section 10. The tests cover the tools and the golden cases in `tests/golden/`.

Revision rules need a base tree to compare against:

```sh
python3 -I tools/validate.py --root . --base-root <directory with the default branch tree>
```

If `python3` is not on your PATH, use `python`.

### 5. Release

Run the `publish` workflow manually from the default branch and approve it when the `release` environment asks. It validates the tree, builds the catalog, refuses a tag that already exists, and uploads exactly one asset, `presets.catalog.json`, on the tag `v<source_version>`. GitHub also attaches source archives to the release; clients ignore them.

Bump `source_version` before every release. A version with a `-` suffix is published as a prerelease, and clients read the latest stable release, so keep plain semver when you want the app to pick it up.

### 6. Paste the repository into OmniXR

Add it on the preset sources page in OmniXR, as `owner/repo` or `https://github.com/owner/repo`. The app reads the `presets.catalog.json` asset of the latest stable release. Only public repositories on github.com work.

Workflows run on GitHub. They cannot be run from a local checkout.

## Ratings

Votes are issues from the "Rate a preset" form, which applies the `rating` label. The ratings workflow aggregates them and writes `scores.json` to the `ratings` branch; the default branch is never written.

Identity comes from the GitHub API account id, never from text in the issue. For one account, one preset id and one revision, the latest open vote wins, and closing the issue withdraws it. Editing a vote changes what it says and keeps its original creation time. A vote for a revision that is no longer the catalog revision is excluded, and a moderator can add `rating-excluded` to stop a vote without deleting the issue. The aggregator counts accounts; it does not check whether an account is a person.

The workflow runs on issue events and daily. It reads the published catalog, so it needs a release first, and its result can lag the votes by a run or a day. A preset with no votes is listed as Unrated. The weighted score `(sum + 15) / (n + 5)` is computed by clients and never stored.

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

Only `source.json` and `presets/` feed a release. `tests/` and `tools/` never do.

## Licences

Tools, workflows and documentation are MIT (see `LICENSE`). The preset data under `presets/` and the test data under `tests/golden/` are CC0-1.0 (see `LICENSE-PRESETS`). If you want another licence for your presets, change `license` in `source.json` and replace `LICENSE-PRESETS`.

## What this template does not do

- It does not serve private repositories. A source is public by definition.
- It does not host anything itself. The app reads github.com.
- It does not load plugins, and the app never runs code from a source.
- It does not add a default community source to the app. Every source is added by the user.

See `CONTRIBUTING.md` for the preset workflow.
