# OmniXR preset source: specification (format_version 1)

This file is normative. The Python tools in `tools/`, the JSON schemas in `schemas/`, the golden
cases in `tests/golden/` and the OmniXR app (Rust) all follow it. When one of them disagrees with
this file, this file wins and the disagreement is a bug. MUST and MUST NOT are meant literally.

A source is a public GitHub repository that holds preset data and nothing else. It never contains
code the app runs, and it can't define headsets. Bad input is refused or skipped, and the reason
code below says why. Nothing is coerced, clamped or replaced.

## 1. Repository layout

```
source.json                       source description (section 3)
presets/<headset_id>/<id>.json    one preset per file (section 4)
schemas/*.schema.json             JSON Schemas (informative; this file is normative)
tools/                            validate.py, build_catalog.py, aggregate_ratings.py, jsoncore.py,
                                  path_policy.json
tests/                            unit tests, golden cases, fixtures (never released)
```

- `<headset_id>` matches an existing OmniXR `headset.profile` id (for example `galaxy_xr`). The
  directory name MUST equal the preset's `headset_id`; the file name MUST equal `<id>.json`.
- Allowed non-preset files are `.gitkeep` and `README.md`, at the `presets/` root, and `.gitkeep`
  inside a headset directory. Nothing else.
- Symbolic links anywhere under `presets/` and `source.json` are refused.
- Only `source.json` and `presets/` feed the release. `tests/` and `tools/` never do.

## 2. Common rules

### 2.1 JSON layer (every JSON file, in this order; the first failure stops that file)

| Code | Rule |
|---|---|
| `json.too_large` | Byte length above the limit of the file kind (section 7). |
| `json.invalid_utf8` | Not valid UTF-8. |
| `json.bom` | Starts with a byte order mark. |
| `json.invalid_syntax` | Not valid JSON per RFC 8259 (also trailing data, lone surrogate escapes). |
| `json.non_finite_number` | `NaN`, `Infinity` or `-Infinity` literal. |
| `json.duplicate_key` | An object repeats a key (at any depth). |
| `json.too_deep` | Nesting of arrays/objects above 16 (the root counts as 1). |
| `json.number_form` | A number with an exponent (`e`/`E`), or the lexeme `-0`. |
| `json.number_range` | An integer with absolute value above 2^53, or a number with a fraction that has more than 17 significant digits or absolute value of 1e15 or more. |
| `json.root_not_object` | The root value is not an object. |

Number lexemes stay as written, except that trailing zeros of a fraction are removed down to one
digit (`1.50` becomes `1.5`, `1.00` becomes `1.0`). A number written with a fraction stays a float
(`1.0` is not `1`). Control characters are rejected in fields as in 2.2.

### 2.2 Field layer

| Code | Rule |
|---|---|
| `field.missing` | A required field is absent. |
| `field.unknown` | A key that the kind does not define (no extension keys in v1). |
| `field.type` | Wrong JSON type (booleans are not integers; floats are not integers, even `3.0`). |
| `field.length` | String/array length outside its bounds (strings count Unicode code points). |
| `field.range` | Number outside its bounds. |
| `field.pattern` | String does not match its pattern. |
| `field.enum` | Value not in the allowed set. |
| `field.control_character` | Text field contains a control character (category Cc, except `\n` in multi-line fields), a bidirectional override or isolate (U+202A-202E, U+2066-2069), a BOM/zero-width no-break space (U+FEFF), or an unassigned/surrogate/private-use code point. |
| `field.duplicate_item` | An array that must hold unique items repeats one. |

Patterns (all anchored):

- `handle`: `[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}` (GitHub handle, 1-39 chars, no `--`, no edge hyphen).
- `preset_id`: `[a-z0-9]+(?:-[a-z0-9]+)*`, 1-64 chars.
- `headset_id`: `[a-z0-9]+(?:_[a-z0-9]+)*`, 1-64 chars.
- `semver`: `(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?`, no build metadata, 1-64 chars. Precedence follows SemVer 2.0.0 (numeric prerelease identifiers compare numerically and rank below alphanumeric ones; a version with a prerelease ranks below the same version without).
- `sha40`: `[0-9a-f]{40}`. `sha256`: `[0-9a-f]{64}`.
- `timestamp`: `[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z` and a real calendar time.
- `spdx`: `[A-Za-z0-9.+-]{1,64}`.

## 3. `source.json`

```
{ "format_version": 1, "display_name": str 1-80, "description": str 0-500 (multi-line),
  "source_version": semver, "license": spdx, "maintainers": [handle] 1-20 unique }
```

All six keys required, no others. `format_version` not equal to 1: `source.unsupported_format_version`
(checked before the other fields; nothing else is read).

## 4. Preset

```
{ "id": preset_id, "revision": int 1..1000000, "headset_id": headset_id,
  "title": str 1-80, "description": str 0-1000 (multi-line),
  "authors": [handle] 1-10 unique,
  "app_version_min": semver (optional), "app_version_max_exclusive": semver (optional),
  "tested_app_version": semver,
  "tested_streaming_host": "SteamVr" | "OmniXr",
  "transport": "Video" | "PyroWave" | "Astc",
  "codec": "H264" | "Hevc" | "AV1" | null,
  "gpu_vendor": "nvidia" | "amd" | "intel" (optional),
  "hardware": object (optional, section 4.2),
  "changelog": str 1-2000 (multi-line),
  "settings": [ { "path": [segment...], "value": any JSON } ] 0-512 items }
```

Required: every key not marked optional. `codec` MUST be present (null allowed only as below).
The enum spellings are the serialized spellings of the app's `VideoTransport`, `CodecType` and
`StreamingHost` enums; they are case-sensitive.

Cross-field rules, checked after the field layer:

| Code | Rule |
|---|---|
| `preset.codec_transport_conflict` | `transport` is `Video` and `codec` is null, or `transport` is `PyroWave`/`Astc` and `codec` is not null. |
| `preset.version_bounds_conflict` | `app_version_min` >= `app_version_max_exclusive`, or `tested_app_version` is below `app_version_min` or at/above `app_version_max_exclusive`. |
| `preset.too_many_settings` | More than 512 settings (reported instead of `field.length` for `settings`). |

Explicit transport and codec settings. Like the two FOV-crop percentages, the transport (and the
codec where the transport has one) is carried explicitly in `settings`, and must agree with the
metadata. The values are the variant strings used by the app's session:

- an entry with path `["video","transport","variant"]` MUST exist and its value MUST be the
  string equal to `transport`;
- when `transport` is `Video`, an entry with path `["video","preferred_codec","variant"]` MUST
  exist and its value MUST be the string equal to `codec`;
- when `transport` is `PyroWave` or `Astc` (`codec` null), no `video.preferred_codec.variant`
  entry may exist (those transports have no codec setting).

| Code | Rule |
|---|---|
| `preset.settings_metadata_missing` | A required transport or codec entry above is absent. |
| `preset.settings_metadata_conflict` | An entry's value is not the string equal to the metadata, or a codec entry exists while `codec` is null. |

These are checked after the settings rules of 4.1 (so a preset with other violations reports those
first), in this order: transport entry, then codec entry. `where` is `/settings` for missing and
`/settings/<index>/value` for conflict. A consuming app that finds the same disagreement reports the
reserved code `app.metadata_conflict` (section 10) and does not load the preset.

`tested_streaming_host` records which host the author tested with, and apps use it as a filter. A
preset never changes the streaming host: `connection.streaming_host` is denied (5.3).

### 4.1 Settings entries

An entry has exactly `path` and `value`. A `path` is an array of 1 to 16 segments. A segment is a
non-empty string of at most 128 UTF-8 bytes (an object key, taken literally; never split on dots)
or a non-negative integer up to 2^31-1 (an array index). A string `"0"` and the integer `0` are
different segments. Booleans, floats and null are not segments.

| Code | Rule |
|---|---|
| `settings.path_empty` | `path` is an empty array. |
| `settings.path_too_deep` | `path` has more than 16 segments. |
| `settings.path_segment_invalid` | A segment is not a valid string or index (wrong type, empty, too long, negative, too large). |
| `settings.duplicate_path` | Two entries have identical paths. |
| `settings.overlapping_path` | One entry's path is a proper prefix (ancestor) of another's. |
| `settings.path_denied` | The path is at or below a denied rule (5.3). |
| `settings.path_retired` | The path is at or below a retired rule (5.4). |
| `settings.path_covers_denied` | The path is a proper ancestor of a denied or retired rule, so its value could carry that setting. |

A string segment that fails the text rule of `field.control_character` (2.2, single line) is
`settings.path_segment_invalid`.

After the path rules pass, the entry's `value` is walked: for every object key at any depth, the
path extended by that key (array items extend it by their index) is tested against the denied and
retired rules (5.2) and reports `settings.path_denied` / `settings.path_retired`, with `where` =
`/settings/<index>/value`. Prefix and segment rules both apply. This stops a denied or retired
setting from being carried inside the value of an allowed ancestor path. An array index never equals
a rule's string segment (so a prefix rule does not match across an index), but keys inside array
items are still tested: a `segment` or `last_segment` rule matches them, and a prefix rule matches
them only through the path as extended by the index.

Checks per entry run in this order: `path_empty`, `path_too_deep`, `path_segment_invalid`, then
`path_denied`, `path_retired`, `path_covers_denied`; pair checks (`duplicate_path`,
`overlapping_path`) run after all entries passed the per-entry checks, in array order, reporting the
later entry. The JSON pointer in `where` is `/settings/<index>`.

### 4.2 `hardware` (optional, author-declared, never measured)

All keys optional, none unknown: `gpu_model` str 1-80, `cpu_model` str 1-80, `vram_mib` int
1..1048576, `ram_mib` int 1..16777216, `ap_model` str 1-80,
`wifi_standard` ("wifi5","wifi6","wifi6e","wifi7","unknown"), `band` ("2.4ghz","5ghz","6ghz","unknown"),
`pc_uplink` ("wired","wifi"), `network_topology` ("dedicated","shared","mesh").

## 5. Settings path policy

### 5.1 Authority and conformance levels

The authoritative allowlist lives in the app:
`alvr/dashboard/src/dashboard/components/community_presets/rules.rs`. Every settings path there is
either allowed or denied, and a test fails when a path is neither, so the app refuses an
unclassified path. `tools/path_policy.json` copies the denied and retired rules for CI.
**`rules.rs` and `path_policy.json` must change together**; one golden case per rule keeps them
honest. The template can't know the app's whole settings tree. A preset can therefore pass the
template validator and still have an entry skipped by the app, for an unknown path or a value of the
wrong type or outside its range. That is expected.

Two conformance levels, one rule set:

- **Publishing tools** (`validate.py`, CI, any release check) REFUSE a preset that contains a
  denied or retired settings path.
- **Consuming apps** load the preset, skip that entry and show it with its reason. They never
  convert or replace it, and they never load it.

### 5.2 Matching

Paths are compared segment by segment, exact, case-sensitive. A rule is one of:

- `{"prefix": [segments], "reason": text}`: matches a path that starts with those segments.
  `"below_only": true` limits it to paths strictly below the prefix (the prefix itself is current).
  `"covers": false` keeps the rule out of `settings.path_covers_denied`.
- `{"segment": name, "reason": text}`: matches a path that contains that string segment anywhere.
- `{"last_segment": name, "reason": text}`: matches a path whose final segment is that string.

Retired rules carry `replaced_by` (a settings path as text); the reason is
`setting was replaced by <replaced_by>`. A retired path may have no successor: then `replaced_by` is
null and the reason is a text that starts with `removed: `. Checks run in this order: denied rules, then retired rules.
(The app resolves a tie by longest rule, retired before denied before allowed; for the rules in
this file both orders give the same class.)

### 5.3 Denied: `settings.path_denied`

Reasons are the exact texts in `tools/path_policy.json`. The groups:

- Runtime and identity: `connection.streaming_host` (a preset never switches the PC runtime; the
  author's host is recorded as `tested_streaming_host`), `headset.profile`,
  `headset.emulation_mode`, `headset.extra_openvr_props`, `headset.controllers.content.emulation_mode`,
  `headset.controllers.content.extra_openvr_props`, `headset.controllers.content.button_mappings`.
- Machine-local choices: `audio.device_source`, `video.adapter_index`, `video.mediacodec_extra_options`,
  `connection.wired_client_autolaunch`, `connection.wired_client_type`, `connection.statistics_history_size`.
- Remote access, pairing, scripts: `connection.allow_remote_dashboard`, `connection.allow_untrusted_http`,
  `connection.client_discovery`, `connection.enable_on_connect_script`, `connection.enable_on_disconnect_script`.
- Endpoints: `connection.osc_local_port`, `connection.stream_port`, `connection.web_server_port`,
  `headset.body_tracking.content.sink.VrchatBodyOsc.port`, `headset.vmc.content.host`,
  `headset.vmc.content.port` (the body-tracking and VMC switches themselves are allowed).
- Local housekeeping and diagnostics: `extra.capture`, `extra.logging`, `extra.new_version_popup`,
  `extra.open_setup_wizard`, `extra.steamvr_launcher`,
  `video.headset_layers.fovea_diagnostic`,
  `video.foveated_encoding.content.debug_telemetry`, and any path whose last segment is
  `gui_collapsed` (dashboard layout state).
- `stream_pools` (profile-file data, not a session setting).
- Any path containing a segment named `password`, `token`, `secret`, `hostname`, `hostnames`,
  `serial_number`, `ssid`, `mac_address`, `ip_address`, `client_hostnames`, `trusted_clients`,
  `paired_devices`, `pairing`.

### 5.4 Retired: `settings.path_retired`

Reported unloadable, never converted; the replacement comes from `replaced_by` in
`tools/path_policy.json`. Rules (with `replaced_by` in the file): `sink`,
`video.pyrowave_max_bitrate_mbps`, `video.foveated_encoding.{pyrowave_fovea_weight,pyrowave_chroma_weight,fovea_diagnostic}`
and the same three below `video.foveated_encoding.content` (the diagnostic now points to
`video.headset_layers.fovea_diagnostic`), `video.foveated_encoding.content.nonprojection_quads` and
`video.foveated_encoding.nonprojection_quads` and everything below them (replaced by `video.headset_layers.layout`, `.fovea_layer_scale`,
`.fovea_feather_width` and `.fovea_diagnostic` for the matching keys), `audio.game_audio.content.device`,
`audio.microphone.content.devices`, `video.clientside_foveation` and everything below it
(`.enabled`, `.content.mode` with its `Static` and `Dynamic` variants, `.content.vertical_offset_deg`;
removed with no successor, reason `removed: the headset never applied it`), any path containing the
segment `eye_tracking_osc_override`,
`headset.eye_tracking.content.{eye_tracking_osc_override,sink,sources}` (these three do not count for
`settings.path_covers_denied`), and everything strictly below `headset.face_tracking` (the old
object shape; the path itself is the current switch). "Strictly below" also covers keys inside a
value: `headset.face_tracking` with the value `{"content": 1}` is retired.

### 5.5 Allowed on purpose (user decision, December 5)

A preset may carry the eye and face sharing settings: `headset.eye_tracking` (the switch),
`headset.eye_tracking.content.forward_to_vrchat`,
`headset.eye_tracking.content.share_with_pc_applications` and `headset.face_tracking`. They show up
in the preview like any other change. They are loaded only when the user presses "Load changes";
settings that need a SteamVR restart then wait in the pending bar until the user presses Apply, and
the others take effect on Load changes. Existing consent prompts, headset permission requests and
errors are never bypassed and still appear. A preset carries settings and
never eye or face sample data. The template validator reports nothing for these paths.

### 5.5a Headset layers

`video.headset_layers.{layout,quad_distance_m,fovea_layer_scale,fovea_feather_width,top_layer}` are
allowed (Advanced level, no Debug-view gate). Their ranges (`quad_distance_m` 1 to 100,
`fovea_layer_scale` 0.5 to 2.0, `fovea_feather_width` 0 to 1) are checked by the app, not by the
template validator, which doesn't range-check setting values. The app skips an out-of-range value,
shows the reason and never clamps it. `video.headset_layers.fovea_diagnostic` is a debug overlay and
is denied.

## 6. Revision rules (repository check against a base tree)

`validate.py --base-root DIR` compares the checked tree with the same layout at the base. A preset
is identified by `id` (unique in the whole source, whatever its headset). The content hash of a
preset is SHA-256 over its canonical bytes (section 8) with `revision` removed.

| Code | Rule |
|---|---|
| `revision.new_not_one` | Id absent in the base and `revision` is not 1. |
| `revision.same_revision_changed` | Same id and revision as the base but different content hash. |
| `revision.decreased` | Revision below the base revision. |
| `revision.skipped` | Revision above base revision + 1. |
| `revision.no_content_change` | Revision is base + 1 but the content hash is unchanged. |

Within one preset file, findings are ordered: JSON layer, field layer, cross-field, settings,
then the repository-level file checks (`preset.id_filename_mismatch`, `preset.headset_dir_mismatch`,
`preset.duplicate_id`), then the revision rules.

Same revision with identical content is fine. A preset missing from the checked tree (removed) is
fine; the release simply no longer lists it. Without `--base-root` these rules are not checked.

Repository-level codes:

| Code | Rule |
|---|---|
| `repo.source_missing` | `source.json` absent. |
| `repo.unexpected_file` | A file or directory under `presets/` that is not `<headset_id>/<id>.json`, `.gitkeep` or `README.md`; or a non-`.json` file in a headset directory. |
| `repo.symlink` | A symbolic link under `presets/` or `source.json` as a link. |
| `repo.too_many_presets` | More than 2000 preset files. |
| `preset.id_filename_mismatch` | File stem differs from `id`. |
| `preset.headset_dir_mismatch` | Directory differs from `headset_id`. |
| `preset.duplicate_id` | Two preset files share an `id`. |

## 7. Bounds

| Item | Limit |
|---|---|
| `source.json` | 16 KiB |
| One preset file | 64 KiB (65536 bytes) |
| Settings per preset | 512 |
| Presets per source | 2000 |
| Catalog / bundle | 8 MiB (8388608 bytes) |
| `scores.json` | 4 MiB (4194304 bytes) |
| JSON nesting | 16 |
| Path segments | 16 |
| HTTP timeout (app) | 15 s |

## 8. Canonical JSON and the bundle

Canonical bytes: UTF-8, no BOM, no insignificant whitespace, object keys sorted by Unicode code
point (equal to UTF-8 byte order), arrays in order, strings written with the minimal JSON escapes
(`\"`, `\\`, `\b`, `\f`, `\n`, `\r`, `\t`, and `\u00xx` lowercase hex for other code points below
U+0020; everything else literal, including non-ASCII), numbers as the lexemes of 2.1, no trailing
newline.

`presets.catalog.json` is the canonical encoding of the bundle:

```
{ "format_version": 1, "source_version": semver, "source_commit": sha40,
  "generated_at": timestamp, "presets": [ preset, ... ] }
```

- `presets` are the preset objects as validated, sorted by (`headset_id`, `id`) ascending.
- `source_version` is `source.json`'s value; `source_commit` and `generated_at` are given to the
  builder (never read from the clock inside tests).
- The release asset is exactly this file, named `presets.catalog.json`, and nothing else.
- Preset hash (used by ratings): SHA-256 (lowercase hex) of the preset's canonical bytes, with
  `revision` included. Catalog hash: SHA-256 of the asset bytes.

Bundle codes (checked by `check_bundle`, preset errors carry the index in `where` as
`/presets/<i>`):

| Code | Rule |
|---|---|
| `bundle.unsupported_format_version` | `format_version` is not 1 (checked first). |
| `bundle.too_many_presets` | More than 2000 presets. |
| `bundle.not_sorted` | `presets` not sorted by (`headset_id`, `id`). |
| `bundle.not_canonical` | The bytes differ from the canonical encoding of the parsed bundle. |
| `preset.duplicate_id` | Two presets share an `id`. |

Each embedded preset is checked with the preset rules of section 4 (revision rules excluded). The
app skips only a failing preset; a failing envelope (the codes above plus section 2) rejects the
whole catalog.

## 9. Ratings

### 9.1 Vote issue (form `rate.yml`)

The issue form has the label `rating` and produces this body, headings exact:

```
### Preset id

<id>

### Revision

<revision>

### Stars (1-5)

<1..5>

### Comment

<free text, never executed or interpreted>
```

Plus a public-notice checkbox, which is not evaluated.

### 9.2 Eligibility and winner (identity is the API `user.id`, never text in the issue)

An issue is evaluated against the current catalog. Reasons are tested in this order; the first
that applies excludes the issue and is counted in the report:

| Reason | Applies when |
|---|---|
| `pull_request` | The object has a `pull_request` key. |
| `bot_user` | `user.type` is not `"User"` or the login ends in `[bot]`. |
| `invalid_user` | `user.id` is not a positive integer. |
| `missing_rating_label` | No label named `rating`. |
| `closed` | `state` is not `"open"` (a closed or deleted issue withdraws itself). |
| `malformed_form` | A heading is missing, repeated or out of order. |
| `invalid_id` | The id is not a `preset_id` pattern match. |
| `invalid_revision` | The revision is not a canonical positive integer (`[1-9][0-9]{0,6}`, at most 1000000). |
| `invalid_stars` | The stars are not exactly one of `1`..`5`. |
| `unknown_preset` | The id is not in the catalog. |
| `stale_revision` | The revision is not the preset's current catalog revision. |

An issue that passes every row is a candidate. Moderators (and only moderators) may label a
candidate `rating-excluded`. The label isn't a row in the table: it is looked at after the winner
is chosen.

Field text is taken as the single line between a heading and the next blank line, trimmed of
spaces; any other layout is `malformed_form`. Among the candidates of one
(`user.id`, id, revision), the one with the latest `created_at` wins, whether or not it carries
`rating-excluded`; ties go to the higher issue number. Others are reported as `superseded`.
`updated_at` is never used. Editing an issue changes what it says and not its `created_at`.

A winner that carries the label `rating-excluded` is reported as `excluded_label` and counts in the
preset's `excluded`, not in `n`; an older vote of the same user does not take its place. A winner
without the label counts in `n`, `sum` and `histogram`. A user therefore counts at most once per
preset revision, in `n` or in `excluded`, never both.

### 9.3 Scores

For each catalog preset, `n` is the number of winning votes that count, `sum` their star total, and
`histogram` the counts of 1 to 5 stars. `excluded` is the number of winning votes a maintainer
excluded (see 9.2). Invalid forms, bots, pull requests, closed issues and old revisions are never
counted in `excluded`. It doesn't enter `n`, `sum`, `histogram` or the weighted score, and apps show
it next to the vote count. A preset with `n == 0` is Unrated; it is still listed, with `n` 0 and its
`excluded`. The weighted score is `(sum + 15) / (n + 5)` (prior 3, strength 5), computed by clients
and never stored. `raw_mean` is `sum / n` for n > 0.

`scores.json` (canonical bytes as in section 8):

```
{ "format_version": 1, "generated_at": timestamp, "source_commit": sha40,
  "catalog_sha256": sha256,
  "entries": [ { "id": preset_id, "revision": int, "preset_sha256": sha256,
                 "n": int >= 0, "sum": int >= 0, "histogram": [int x5 >= 0],
                 "excluded": int >= 0 } ] }
```

`excluded` is required. `format_version` stays 1. A missing, negative or non-integer `excluded` is
`field.missing`, `field.range` or `field.type`, with the same bound as `n`.

Entries sorted by `id` (ids are unique). Scores codes (`check_scores`; the optional catalog bytes
enable the cross-checks):

| Code | Rule |
|---|---|
| `scores.unsupported_format_version` | `format_version` is not 1 (checked first). |
| `scores.histogram_inconsistent` | `n` differs from the histogram total, or `sum` differs from sum of stars times counts. |
| `scores.not_sorted` | Entries not sorted by `id`, or an id repeated. |
| `scores.catalog_hash_mismatch` | `catalog_sha256` differs from the SHA-256 of the given catalog bytes. |
| `scores.entry_mismatch` | An entry's id/revision/preset hash does not match the catalog, or a catalog preset has no entry. |

## 10. Reason code index

Stable. New codes may be added; existing codes never change meaning.

- JSON: `json.too_large`, `json.invalid_utf8`, `json.bom`, `json.invalid_syntax`, `json.non_finite_number`, `json.duplicate_key`, `json.too_deep`, `json.number_form`, `json.number_range`, `json.root_not_object`
- Fields: `field.missing`, `field.unknown`, `field.type`, `field.length`, `field.range`, `field.pattern`, `field.enum`, `field.control_character`, `field.duplicate_item`
- Source: `source.unsupported_format_version`
- Preset: `preset.codec_transport_conflict`, `preset.version_bounds_conflict`, `preset.too_many_settings`, `preset.id_filename_mismatch`, `preset.headset_dir_mismatch`, `preset.duplicate_id`
- Settings: `settings.path_empty`, `settings.path_too_deep`, `settings.path_segment_invalid`, `settings.duplicate_path`, `settings.overlapping_path`, `settings.path_denied`, `settings.path_retired`, `settings.path_covers_denied`
- Revision: `revision.new_not_one`, `revision.same_revision_changed`, `revision.decreased`, `revision.skipped`, `revision.no_content_change`
- Repository: `repo.source_missing`, `repo.unexpected_file`, `repo.symlink`, `repo.too_many_presets`
- Bundle: `bundle.unsupported_format_version`, `bundle.too_many_presets`, `bundle.not_sorted`, `bundle.not_canonical`
- Scores: `scores.unsupported_format_version`, `scores.histogram_inconsistent`, `scores.not_sorted`, `scores.catalog_hash_mismatch`, `scores.entry_mismatch`
- Reserved for consuming apps (never produced by the template tools): `app.unsupported_version`
  (the running app is outside `app_version_min`/`app_version_max_exclusive`), `app.metadata_conflict`
  (metadata disagrees with the settings it describes; the publishing tools report this as
  `preset.settings_metadata_conflict`)
- Settings (explicit metadata): `preset.settings_metadata_missing`, `preset.settings_metadata_conflict`
- Vote exclusions (aggregator report only): `pull_request`, `bot_user`, `invalid_user`, `missing_rating_label`, `excluded_label`, `closed`, `malformed_form`, `invalid_id`, `invalid_revision`, `invalid_stars`, `unknown_preset`, `stale_revision`, `superseded`

## 11. Python tool contracts

Standard library only (Python 3.10 or newer). Run tools as `python3 -I tools/<name>.py`.

`tools/jsoncore.py`: `class ReasonError(Exception)` with `.code`, `.detail`, `.where`;
`class Num(float)` with `.lexeme` (canonical lexeme); `load_document(data: bytes, max_bytes: int)`
applies 2.1 and returns the parsed value (ints as `int`, fractions as `Num`); `canonical_bytes(value)
-> bytes`; `sha256_hex(data: bytes) -> str`; `check_text(s: str, multiline: bool)` raises
`ReasonError("field.control_character", ...)`.

`tools/validate.py`: `@dataclass Finding(file, code, detail, where)`;
`check_source(data) / check_preset(data) / check_bundle(data) -> list[Finding]`,
`check_scores(data, catalog=None) -> list[Finding]` (`file` is `""`);
`check_repo(root: Path, base_root: Path | None = None) -> list[Finding]` (`file` is a POSIX path
relative to `root`). CLI: `validate.py [--root DIR] [--base-root DIR] [--json]`; exit 0 no findings,
1 findings, 2 usage or internal error. Text output: one line per finding,
`<file>: <code>: <detail>`. The findings list is deterministic: files in sorted path order, rules in
the order of this file.

`tools/build_catalog.py`: `build_catalog(root: Path, source_commit: str, generated_at: str) -> bytes`
(validates first; raises `BuildError` listing findings, never builds from invalid input).
CLI: `build_catalog.py --root DIR --source-commit SHA --generated-at TS --out FILE`; exit 0 ok, 1
validation failure, 2 usage error. Never overwrites an existing `--out` unless it is a regular file.

`tools/aggregate_ratings.py`:
`aggregate(catalog: bytes, issue_pages: list, generated_at: str) -> (scores_bytes, report: dict)`.
Issue pages are saved GitHub REST API JSON (`GET /repos/{owner}/{repo}/issues?state=all`, either a
list of issue objects or a list of such lists, as `gh api --paginate --slurp` writes it). The report
is a canonical-JSON-able dict with `eligible` (the candidates of 9.2), `winning` (winners that count
in `n`, so labelled winners are left out), `excluded` (reason -> count) and a per-issue list of
`{number, reason}` for issues that did not count. CLI:
`aggregate_ratings.py --catalog FILE --issues FILE [--issues FILE ...] --generated-at TS --out FILE [--report FILE]`.
`source_commit` is taken from the catalog. No network access anywhere in the module.

## 12. Golden cases

`tests/golden/index.json` is `{ "format_version": 1, "cases": [ ... ] }`. Each case:

```
{ "id": "preset-denied-streaming-host", "kind": "source"|"preset"|"bundle"|"scores"|"repo",
  "file": "preset/denied-streaming-host.json"   (relative to tests/golden/; for kind repo: a directory),
  "base": "repo/.../base" (optional, kind repo only: the base tree),
  "catalog": "bundle/ok-catalog.json" (optional, kind scores only),
  "expect": "ok" | "reject", "code": "<reason code>" | null, "rule": "<one sentence>" }
```

When a file breaks several rules, the code reported first may differ between implementations
(order of checks is not part of the contract beyond the JSON-layer stop in 2.1). The goldens
therefore carry exactly one violation each, and only that code is compared.

One file per rule: each rejecting case violates exactly one rule, and `code` is the code of the
first finding (the one the app must report). `ok` cases have `code: null` and no findings. Python
(`tests/test_golden.py`) and Rust both read this index. The index is generated by
`tests/make_golden.py`; nobody edits the cases by hand.
