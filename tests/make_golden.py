"""Generate tests/golden: one case file per rule of SPEC.md, plus index.json.

SPEC.md section 12 defines the index. Python (tests/test_golden.py) and the
OmniXR app (Rust) both read it. Every byte written here is a function of this
file, so the output is deterministic: running it twice writes identical bytes.

    python tests/make_golden.py

The cases are hand-written documents. They are not produced by tools/validate.py
on purpose: the validator is the code under test.
"""

import copy
import hashlib
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "golden"
POLICY = HERE.parent / "tools" / "path_policy.json"

TIMESTAMP = "2026-01-01T00:00:00Z"
COMMIT = "0" * 40


def canonical_bytes(value) -> bytes:
    """Canonical JSON of SPEC.md section 8: sorted keys, no whitespace, minimal escapes.

    Only the value types the generated cases actually use are supported; floats
    are refused because the canonical number lexeme of a float is 2.1's business,
    not this writer's.
    """
    return _canonical_text(value).encode("utf-8")


def _canonical_text(value) -> str:
    if isinstance(value, str):
        return _canonical_string(value)
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        lexeme = repr(value)
        if "e" in lexeme or "E" in lexeme:
            raise TypeError("no canonical lexeme for %r" % (value,))
        return lexeme
    if isinstance(value, list):
        return "[" + ",".join(_canonical_text(item) for item in value) + "]"
    if isinstance(value, dict):
        parts = (_canonical_string(key) + ":" + _canonical_text(value[key]) for key in sorted(value))
        return "{" + ",".join(parts) + "}"
    raise TypeError("no canonical form for %r" % (value,))


_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\f": "\\f",
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
}


def _canonical_string(value: str) -> str:
    out = ['"']
    for char in value:
        if char in _ESCAPES:
            out.append(_ESCAPES[char])
        elif ord(char) < 0x20:
            out.append("\\u%04x" % ord(char))
        else:
            out.append(char)
    out.append('"')
    return "".join(out)


def pretty(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def source(**overrides):
    doc = copy.deepcopy(SOURCE)
    doc.update(overrides)
    return doc


SOURCE = {
    "format_version": 1,
    "display_name": "TEST FIXTURE - OmniXR community presets",
    "description": "Test fixture, not a recommendation: source used by the golden cases.",
    "source_version": "1.0.0",
    "license": "CC-BY-4.0",
    "maintainers": ["example-user"],
}

def metadata_entries(transport="Video", codec="H264"):
    """The explicit transport and codec settings every preset must carry (SPEC 4)."""
    entries = [{"path": ["video", "transport", "variant"], "value": transport}]
    if transport == "Video":
        entries.append({"path": ["video", "preferred_codec", "variant"], "value": codec})
    return entries


BASE_PRESET = {
    "id": "fixture-minimal",
    "revision": 1,
    "headset_id": "galaxy_xr",
    "title": "TEST FIXTURE - not a recommendation",
    "description": "Test fixture, not a recommendation. Do not publish.",
    "authors": ["example-user"],
    "tested_app_version": "1.0.0",
    "tested_streaming_host": "SteamVr",
    "transport": "Video",
    "codec": "H264",
    "changelog": "Test fixture, not a recommendation.",
    "settings": metadata_entries(),
}


def preset(**overrides):
    doc = copy.deepcopy(BASE_PRESET)
    doc.update(overrides)
    return doc


def with_settings(entries, **overrides):
    doc = preset(**overrides)
    settings = metadata_entries(doc["transport"], doc["codec"])
    settings += [{"path": list(path), "value": value} for path, value in entries]
    doc["settings"] = settings
    return doc


def raw_settings_value(value_json: str) -> bytes:
    """Minimal preset text with a raw JSON value in one settings entry."""
    doc = preset()
    doc["settings"] = [{"path": ["video", "bitrate_mbps"], "value": "@@VALUE@@"}]
    text = json.dumps(doc, ensure_ascii=False, indent=2)
    return text.replace('"@@VALUE@@"', value_json).encode("utf-8") + b"\n"


def full_preset():
    doc = preset(
        id="fixture-full",
        revision=7,
        app_version_min="1.0.0",
        app_version_max_exclusive="2.0.0",
        tested_app_version="1.5.0",
        transport="PyroWave",
        codec=None,
        gpu_vendor="nvidia",
        hardware={
            "gpu_model": "TEST FIXTURE GPU",
            "cpu_model": "TEST FIXTURE CPU",
            "vram_mib": 24576,
            "ram_mib": 65536,
            "ap_model": "TEST FIXTURE AP",
            "wifi_standard": "wifi6e",
            "band": "5ghz",
            "pc_uplink": "wired",
            "network_topology": "dedicated",
        },
        settings=metadata_entries("PyroWave") + [
            {"path": ["video", "bitrate_mbps"], "value": 1.0},
            {"path": ["video", "framerate"], "value": -0.0},
            {"path": ["video", "0"], "value": "object key"},
            {"path": ["video", 0], "value": "array index"},
        ],
    )
    return doc


def bulk_preset(preset_id: str):
    doc = preset(id=preset_id)
    doc["description"] = ""
    return doc


EXAMPLE_PRESET = preset(id="fixture-example")
EXAMPLE_PRESET_HASH = sha256_hex(canonical_bytes(EXAMPLE_PRESET))

CATALOG = {
    "format_version": 1,
    "source_version": "1.0.0",
    "source_commit": COMMIT,
    "generated_at": TIMESTAMP,
    "presets": [EXAMPLE_PRESET],
}
CATALOG_BYTES = canonical_bytes(CATALOG)
CATALOG_HASH = sha256_hex(CATALOG_BYTES)

SAMPLE_ENTRY = {
    "id": "fixture-example",
    "revision": 1,
    "preset_sha256": EXAMPLE_PRESET_HASH,
    "n": 4,
    "sum": 12,
    "histogram": [1, 0, 2, 0, 1],
    "excluded": 2,
}


def entry(**overrides):
    doc = dict(SAMPLE_ENTRY)
    doc.update(overrides)
    return doc


def scores(entries, format_version=1, catalog_sha256=CATALOG_HASH):
    return {
        "format_version": format_version,
        "generated_at": TIMESTAMP,
        "source_commit": COMMIT,
        "catalog_sha256": catalog_sha256,
        "entries": entries,
    }


# --- registry ---------------------------------------------------------------

CASES: list = []


def _write(rel: str, data: bytes) -> None:
    path = GOLDEN / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _stem(case_id: str, kind: str) -> str:
    prefix = kind + "-"
    return case_id[len(prefix):] if case_id.startswith(prefix) else case_id


def _case(case_id, kind, rel, expect, code, rule, **extra):
    case = {"id": case_id, "kind": kind, "file": rel}
    for key in ("base", "catalog"):
        if extra.get(key) is not None:
            case[key] = extra[key]
    case["expect"] = expect
    case["code"] = code
    case["rule"] = rule
    if case_id in {existing["id"] for existing in CASES}:
        raise SystemExit("duplicate case id: " + case_id)
    CASES.append(case)


def add_doc(case_id, kind, data=None, *, raw=None, expect="reject", code=None, rule="", catalog=None):
    rel = "%s/%s.json" % (kind, _stem(case_id, kind))
    _write(rel, raw if raw is not None else pretty(data))
    _case(case_id, kind, rel, expect, code, rule, catalog=catalog)


def _write_tree(rel: str, files) -> None:
    for name in sorted(files):
        _write(rel + "/" + name, files[name])


def add_repo(case_id, files, *, expect="reject", code=None, rule=""):
    rel = "repo/" + _stem(case_id, "repo")
    _write_tree(rel, files)
    _case(case_id, "repo", rel, expect, code, rule)


def add_revision(case_id, base_files, head_files, *, expect="reject", code=None, rule=""):
    rel = "repo/" + _stem(case_id, "repo")
    _write_tree(rel + "/base", base_files)
    _write_tree(rel + "/head", head_files)
    _case(case_id, "repo", rel + "/head", expect, code, rule, base=rel + "/base")


def repo_files(presets, extra=None):
    files = {"source.json": pretty(SOURCE)}
    for relname, doc in presets:
        files["presets/" + relname + ".json"] = pretty(doc)
    files.update(extra or {})
    return files


# --- JSON layer (SPEC 2.1) --------------------------------------------------

def cases_json():
    minimal = pretty(preset())

    add_doc(
        "json-too-large", "preset",
        raw=minimal + b" " * (65537 - len(minimal)),
        code="json.too_large",
        rule="The preset file is 65537 bytes, above the 64 KiB limit of section 7.",
    )
    add_doc(
        "json-invalid-utf8", "preset",
        raw=b'{"id": "\xff"}\n',
        code="json.invalid_utf8",
        rule="The file contains a byte sequence that is not valid UTF-8.",
    )
    add_doc(
        "json-bom", "preset",
        raw=b"\xef\xbb\xbf" + minimal,
        code="json.bom",
        rule="The file starts with a byte order mark.",
    )
    add_doc(
        "json-invalid-syntax", "preset",
        raw=minimal + b"x",
        code="json.invalid_syntax",
        rule="Trailing data follows the JSON value.",
    )
    add_doc(
        "json-non-finite-number", "preset",
        raw=raw_settings_value("NaN"),
        code="json.non_finite_number",
        rule="A settings value is written as the NaN literal.",
    )
    add_doc(
        "json-duplicate-key", "preset",
        raw=raw_settings_value('{"gpu_model": "a", "gpu_model": "b"}'),
        code="json.duplicate_key",
        rule="A nested object repeats the key gpu_model.",
    )
    nested = []
    for _ in range(13):
        nested = [nested]
    add_doc(
        "json-too-deep", "preset",
        data=with_settings([(["video", "bitrate_mbps"], nested)]),
        code="json.too_deep",
        rule="A settings value nests arrays 17 levels deep, above the limit of 16.",
    )
    add_doc(
        "json-number-form", "preset",
        raw=raw_settings_value("1e3"),
        code="json.number_form",
        rule="A settings value uses an exponent.",
    )
    add_doc(
        "json-number-range", "preset",
        data=with_settings([(["video", "bitrate_mbps"], 9007199254740993)]),
        code="json.number_range",
        rule="A settings value is an integer above 2^53.",
    )
    add_doc(
        "json-root-not-object", "preset",
        raw=b"[]\n",
        code="json.root_not_object",
        rule="The root value is an array, not an object.",
    )


# --- field layer (SPEC 2.2) -------------------------------------------------

def cases_field():
    doc = preset()
    del doc["changelog"]
    add_doc("field-missing", "preset", doc, code="field.missing",
            rule="The required field changelog is absent.")

    doc = preset(extra_key=True)
    add_doc("field-unknown", "preset", doc, code="field.unknown",
            rule="The preset has the key extra_key, which section 4 does not define.")

    add_doc("field-type", "preset", preset(revision="1"), code="field.type",
            rule="revision is a string, not an integer.")

    add_doc("field-length", "preset", preset(title="a" * 81), code="field.length",
            rule="title is 81 characters, above the limit of 80.")

    add_doc("field-range", "preset", preset(revision=0), code="field.range",
            rule="revision is 0, below the range 1..1000000.")

    add_doc("field-pattern", "preset", preset(id="Bad_Id"), code="field.pattern",
            rule="id does not match the preset_id pattern (uppercase and an underscore).")

    add_doc("field-enum", "preset", preset(tested_streaming_host="steamvr"), code="field.enum",
            rule="tested_streaming_host is steamvr; the allowed spellings are SteamVr and OmniXr.")

    add_doc("field-control-character", "preset",
            preset(changelog="Test fixture, not a recommendation.\u0007"),
            code="field.control_character",
            rule="changelog contains the control character U+0007.")

    add_doc("field-duplicate-item", "preset",
            preset(authors=["example-user", "example-user"]),
            code="field.duplicate_item",
            rule="authors repeats the same handle.")


# --- source (SPEC 3) --------------------------------------------------------

def cases_source():
    add_doc("source-ok", "source", SOURCE, expect="ok", code=None,
            rule="The example source.json is accepted.")

    add_doc("source-unsupported-format-version", "source", source(format_version=2),
            code="source.unsupported_format_version",
            rule="format_version is 2; only 1 is supported.")


# --- preset rules (SPEC 4) --------------------------------------------------

def cases_preset():
    add_doc("preset-minimal-ok", "preset", preset(), expect="ok", code=None,
            rule="A preset with only the required fields is accepted.")

    add_doc("preset-full-ok", "preset", full_preset(), expect="ok", code=None,
            rule="A preset with every optional field, hardware, a PyroWave null codec, a float value, -0.0 and the distinct segments \"0\" and 0 is accepted.")

    add_doc("preset-codec-transport-conflict", "preset",
            preset(transport="PyroWave", codec="H264", settings=metadata_entries("PyroWave")),
            code="preset.codec_transport_conflict",
            rule="transport is PyroWave but codec is H264.")

    add_doc("preset-version-bounds-conflict", "preset",
            preset(app_version_min="2.0.0", app_version_max_exclusive="2.0.0"),
            code="preset.version_bounds_conflict",
            rule="app_version_min equals app_version_max_exclusive.")

    many = [(["video", "key_%04d" % index], index) for index in range(511)]
    add_doc("preset-too-many-settings", "preset", with_settings(many),
            code="preset.too_many_settings",
            rule="The preset holds 513 settings, above the limit of 512.")


def cases_metadata():
    """The explicit transport and codec settings of SPEC 4."""
    transport = ["video", "transport", "variant"]
    codec = ["video", "preferred_codec", "variant"]

    add_doc("preset-settings-metadata-missing-transport", "preset",
            preset(settings=[{"path": codec, "value": "H264"}]),
            code="preset.settings_metadata_missing",
            rule="No settings entry has the path video.transport.variant.")

    add_doc("preset-settings-metadata-missing-codec", "preset",
            preset(settings=[{"path": transport, "value": "Video"}]),
            code="preset.settings_metadata_missing",
            rule="transport is Video but no settings entry has the path video.preferred_codec.variant.")

    add_doc("preset-settings-metadata-conflict-transport", "preset",
            preset(settings=[{"path": transport, "value": "Astc"}, {"path": codec, "value": "H264"}]),
            code="preset.settings_metadata_conflict",
            rule="The transport entry says Astc while the transport metadata is Video.")

    add_doc("preset-settings-metadata-conflict-codec", "preset",
            preset(settings=[{"path": transport, "value": "Video"}, {"path": codec, "value": "AV1"}]),
            code="preset.settings_metadata_conflict",
            rule="The codec entry says AV1 while the codec metadata is H264.")

    add_doc("preset-settings-metadata-conflict-codec-with-pyrowave", "preset",
            preset(transport="PyroWave", codec=None,
                   settings=metadata_entries("PyroWave") + [{"path": codec, "value": "H264"}]),
            code="preset.settings_metadata_conflict",
            rule="transport is PyroWave with a null codec, yet a video.preferred_codec.variant entry exists.")

    add_doc("preset-ok-pyrowave", "preset",
            preset(transport="PyroWave", codec=None, settings=metadata_entries("PyroWave")),
            expect="ok", code=None,
            rule="A PyroWave preset with the transport entry and no codec entry is accepted.")

    add_doc("preset-ok-astc", "preset",
            preset(transport="Astc", codec=None, settings=metadata_entries("Astc")),
            expect="ok", code=None,
            rule="An Astc preset with the transport entry and no codec entry is accepted.")


# --- settings entries (SPEC 4.1, 5) -----------------------------------------

SEGMENT_SHAPES = (
    lambda segment: ["video", segment],
    lambda segment: ["audio", "game_audio", segment],
    lambda segment: ["video", segment, "value"],
)


def cases_settings():
    add_doc("settings-path-empty", "preset",
            with_settings([([], 1)]),
            code="settings.path_empty",
            rule="A settings entry has an empty path array.")

    deep = ["level_%02d" % index for index in range(17)]
    add_doc("settings-path-too-deep", "preset",
            with_settings([(deep, 1)]),
            code="settings.path_too_deep",
            rule="A settings path has 17 segments, above the limit of 16.")

    invalid_segments = {
        "float": (["video", 1.5], "a float"),
        "bool": (["video", True], "a boolean"),
        "negative": (["video", -1], "a negative integer"),
        "empty-string": (["video", ""], "an empty string"),
        "long-string": (["video", "a" * 129], "a string of 129 bytes"),
        "index-too-large": (["video", 2147483648], "an index above 2^31-1"),
        "control-character": (["video", "a\u0007b"], "a string with the control character U+0007"),
    }
    for name in sorted(invalid_segments):
        path, description = invalid_segments[name]
        add_doc("settings-path-segment-invalid-" + name, "preset",
                with_settings([(path, 1)]),
                code="settings.path_segment_invalid",
                rule="A settings path segment is %s." % description)

    add_doc("settings-duplicate-path", "preset",
            with_settings([(["video", "bitrate_mbps"], 1), (["video", "bitrate_mbps"], 2)]),
            code="settings.duplicate_path",
            rule="Two settings entries have the identical path video.bitrate_mbps.")

    add_doc("settings-overlapping-path", "preset",
            with_settings([(["video", "region"], 1), (["video", "region", "size"], 2)]),
            code="settings.overlapping_path",
            rule="One entry's path is a proper prefix of the other's.")

    add_doc("settings-path-covers-denied", "preset",
            with_settings([(["audio"], {})]),
            code="settings.path_covers_denied",
            rule="The path audio is a proper ancestor of the denied path audio.device_source, so its value could carry that setting.")

    add_doc("settings-value-denied-segment", "preset",
            with_settings([(["video", "region"], {"password": "TEST FIXTURE - never a real secret"})]),
            code="settings.path_denied",
            rule="An object key inside the value makes the walked path video.region.password, which is denied.")

    add_doc("settings-value-retired-segment", "preset",
            with_settings([(["video", "region"], {"eye_tracking_osc_override": True})]),
            code="settings.path_retired",
            rule="An object key inside the value makes the walked path video.region.eye_tracking_osc_override, which is retired.")

    add_doc("settings-value-array-index-not-a-segment", "preset",
            with_settings([(["headset", "eye_tracking"], [{"content": {"sink": 1}}])]),
            expect="ok", code=None,
            rule="An array index never equals a rule segment, so the value's keys extend the path past the index and the retired prefix headset.eye_tracking.content.sink is not reached (4.1).")

    add_doc("settings-value-retired-through-object-keys", "preset",
            with_settings([(["headset", "eye_tracking"], {"content": {"sink": 1}})]),
            code="settings.path_retired",
            rule="The value's object keys extend the path to headset.eye_tracking.content.sink, which is retired.")

    add_doc("settings-value-denied-segment-in-array-item", "preset",
            with_settings([(["extra", "velocities_multiplier"], [{"password": 1}])]),
            code="settings.path_denied",
            rule="A key inside an array item extends the path to a segment named password, which a segment rule denies.")

    add_doc("settings-value-retired-below-face-tracking", "preset",
            with_settings([(["headset", "face_tracking"], {"content": 1})]),
            code="settings.path_retired",
            rule="The value's key content puts the walked path strictly below headset.face_tracking, which is retired.")


def cases_clientside_foveation():
    """video.clientside_foveation was removed with no successor: every shape below it is retired."""
    leaves = (
        ("enabled", ["video", "clientside_foveation", "enabled"], True),
        ("content-mode", ["video", "clientside_foveation", "content", "mode", "variant"], "Static"),
        ("content-vertical-offset", ["video", "clientside_foveation", "content", "vertical_offset_deg"], 0.0),
    )
    for slug_, path, value in leaves:
        add_doc(f"settings-retired-clientside-foveation-{slug_}", "preset",
                with_settings([(path, value)]), code="settings.path_retired",
                rule="video.clientside_foveation was removed with no replacement, so a leaf below it is retired.")


def cases_allowed():
    """Paths the validator must not report: SPEC 5.5, and the two policy exceptions of 5.2/5.4."""
    allowed = (
        ("preset-allowed-eye-tracking-switch", ["headset", "eye_tracking"], True,
         "The settings path headset.eye_tracking is allowed on purpose (5.5), so the preset is accepted."),
        ("preset-allowed-eye-tracking-forward-to-vrchat",
         ["headset", "eye_tracking", "content", "forward_to_vrchat"], True,
         "The settings path headset.eye_tracking.content.forward_to_vrchat is allowed on purpose (5.5)."),
        ("preset-allowed-eye-tracking-share-with-pc-applications",
         ["headset", "eye_tracking", "content", "share_with_pc_applications"], True,
         "The settings path headset.eye_tracking.content.share_with_pc_applications is allowed on purpose (5.5)."),
        ("preset-allowed-face-tracking", ["headset", "face_tracking"], True,
         "headset.face_tracking is the current switch: the retired rule is below_only and the boolean value carries no keys, so nothing is walked (5.2, 5.4)."),
        ("preset-allowed-eye-tracking-content", ["headset", "eye_tracking", "content"],
         {"forward_to_vrchat": False},
         "The retired rules below headset.eye_tracking.content carry covers false, so the ancestor path is not settings.path_covers_denied."),
        ("preset-allowed-headset-layers-layout",
         ["video", "headset_layers", "layout", "variant"], "FoveaProjection",
         "video.headset_layers.layout is allowed (5.5a); values are not range-checked by the template."),
        ("preset-allowed-headset-layers-quad-distance",
         ["video", "headset_layers", "quad_distance_m"], 10.0,
         "video.headset_layers.quad_distance_m is allowed (5.5a); its range 1 to 100 is an app-level check."),
        ("preset-allowed-headset-layers-fovea-layer-scale",
         ["video", "headset_layers", "fovea_layer_scale"], 1.5,
         "video.headset_layers.fovea_layer_scale is allowed (5.5a), no Debug-view gate."),
        ("preset-allowed-headset-layers-fovea-feather-width",
         ["video", "headset_layers", "fovea_feather_width"], 0.25,
         "video.headset_layers.fovea_feather_width is allowed (5.5a), no Debug-view gate."),
        ("preset-allowed-headset-layers-top-layer",
         ["video", "headset_layers", "top_layer"], {"enabled": True, "content": {"kind": {"variant": "AndroidSurface"}}},
         "video.headset_layers.top_layer (switch with content.kind) is allowed (5.5a)."),
    )
    for case_id, path, value, rule in allowed:
        add_doc(case_id, "preset", with_settings([(path, value)]), expect="ok", code=None, rule=rule)


def slug(segments):
    return "-".join(segment.replace("_", "-") for segment in segments)


def rule_matches(path, rule):
    if "prefix" in rule:
        prefix = rule["prefix"]
        if rule.get("below_only"):
            return len(path) > len(prefix) and path[:len(prefix)] == prefix
        return path[:len(prefix)] == prefix
    if "last_segment" in rule:
        return bool(path) and path[-1] == rule["last_segment"]
    return any(segment == rule["segment"] for segment in path if isinstance(segment, str))


def cases_policy():
    """One reject case per denied and per retired rule of tools/path_policy.json."""
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    for group, code, section in (("denied", "settings.path_denied", "5.3"),
                                 ("retired", "settings.path_retired", "5.4")):
        segment_index = 0
        for rule in policy[group]:
            if "prefix" in rule:
                path = list(rule["prefix"])
                if rule.get("below_only"):
                    path.append("content")
                case_id = "preset-%s-%s" % (group, slug(rule["prefix"]))
            elif "last_segment" in rule:
                path = ["video", rule["last_segment"]]
                case_id = "preset-%s-last-segment-%s" % (group, slug([rule["last_segment"]]))
            else:
                path = SEGMENT_SHAPES[segment_index % len(SEGMENT_SHAPES)](rule["segment"])
                segment_index += 1
                case_id = "preset-%s-segment-%s" % (group, rule["segment"].replace("_", "-"))

            if not rule_matches(path, rule):
                raise SystemExit("%s: generated path %r does not match its own rule" % (case_id, path))

            add_doc(case_id, "preset", with_settings([(path, 1)]), code=code,
                    rule="The settings path %s is %s (%s): %s."
                         % (".".join(path), group, section, rule["reason"]))


# --- repository codes (SPEC 6) ----------------------------------------------

def cases_repo():
    add_repo("repo-ok-example", repo_files([("galaxy_xr/fixture-example", EXAMPLE_PRESET)]),
             expect="ok", code=None,
             rule="A source with one valid preset and no other files is accepted; the tree doubles as the format example of the README.")

    add_repo("repo-source-missing",
             {"presets/galaxy_xr/fixture-minimal.json": pretty(preset())},
             code="repo.source_missing",
             rule="source.json is absent.")

    add_repo("repo-ok-gitkeep",
             repo_files([("galaxy_xr/fixture-example", EXAMPLE_PRESET)],
                        {"presets/galaxy_xr/.gitkeep": b""}),
             expect="ok", code=None,
             rule="A .gitkeep inside a headset directory is an allowed non-preset file (section 1).")

    add_repo("repo-unexpected-file",
             repo_files([("galaxy_xr/fixture-minimal", preset())],
                        {"presets/galaxy_xr/notes.txt": b"Test fixture, not a recommendation.\n"}),
             code="repo.unexpected_file",
             rule="A non-.json file sits in a headset directory.")

    many = [("galaxy_xr/fixture-%04d" % index, bulk_preset("fixture-%04d" % index))
            for index in range(1, 2002)]
    add_repo("repo-too-many-presets", repo_files(many),
             code="repo.too_many_presets",
             rule="The source holds 2001 preset files, above the limit of 2000.")

    add_repo("preset-id-filename-mismatch",
             repo_files([("galaxy_xr/fixture-wrong-name", preset())]),
             code="preset.id_filename_mismatch",
             rule="The file stem fixture-wrong-name differs from the preset id fixture-minimal.")

    add_repo("preset-headset-dir-mismatch",
             repo_files([("galaxy_xr/fixture-minimal", preset(headset_id="pico_4"))]),
             code="preset.headset_dir_mismatch",
             rule="The directory galaxy_xr differs from the preset headset_id pico_4.")

    add_repo("preset-duplicate-id",
             repo_files([("galaxy_xr/fixture-dup", preset(id="fixture-dup", headset_id="galaxy_xr")),
                         ("pico_4/fixture-dup", preset(id="fixture-dup", headset_id="pico_4"))]),
             code="preset.duplicate_id",
             rule="Two preset files in different headset directories share the id fixture-dup.")


# --- bundle (SPEC 8) --------------------------------------------------------

def cases_bundle():
    add_doc("bundle-ok-catalog", "bundle", raw=CATALOG_BYTES, expect="ok", code=None,
            rule="The canonical catalog with one valid preset is accepted.")

    unsupported = dict(CATALOG)
    unsupported["format_version"] = 2
    add_doc("bundle-unsupported-format-version", "bundle", raw=canonical_bytes(unsupported),
            code="bundle.unsupported_format_version",
            rule="format_version is 2; only 1 is supported.")

    many = dict(CATALOG)
    many["presets"] = [bulk_preset("fixture-%04d" % index) for index in range(1, 2002)]
    add_doc("bundle-too-many-presets", "bundle", raw=canonical_bytes(many),
            code="bundle.too_many_presets",
            rule="The bundle holds 2001 presets, above the limit of 2000.")

    unsorted_bundle = dict(CATALOG)
    unsorted_bundle["presets"] = [preset(id="fixture-b"), preset(id="fixture-a")]
    add_doc("bundle-not-sorted", "bundle", raw=canonical_bytes(unsorted_bundle),
            code="bundle.not_sorted",
            rule="presets is ordered fixture-b then fixture-a, not by (headset_id, id).")

    add_doc("bundle-not-canonical", "bundle", raw=pretty(CATALOG),
            code="bundle.not_canonical",
            rule="The bytes are pretty-printed instead of the canonical encoding of the parsed bundle.")


# --- ratings scores (SPEC 9.3) ----------------------------------------------

def cases_scores():
    catalog = "bundle/ok-catalog.json"

    add_doc("scores-ok", "scores", raw=canonical_bytes(scores([entry()])),
            expect="ok", code=None, catalog=catalog,
            rule="Entries that match the catalog, including its hash, are accepted; excluded counts votes that never enter n, sum or the histogram.")

    add_doc("scores-unsupported-format-version", "scores",
            raw=canonical_bytes(scores([], format_version=2)),
            code="scores.unsupported_format_version",
            rule="format_version is 2; only 1 is supported.")

    add_doc("scores-histogram-inconsistent", "scores",
            raw=canonical_bytes(scores([entry(n=5, excluded=0)])),
            code="scores.histogram_inconsistent",
            rule="n is 5 while the histogram totals 4.")

    add_doc("scores-not-sorted", "scores",
            raw=canonical_bytes(scores([
                {"id": "fixture-b", "revision": 1, "preset_sha256": sha256_hex(b"fixture-b"),
                 "n": 0, "sum": 0, "histogram": [0, 0, 0, 0, 0], "excluded": 0},
                {"id": "fixture-a", "revision": 1, "preset_sha256": sha256_hex(b"fixture-a"),
                 "n": 0, "sum": 0, "histogram": [0, 0, 0, 0, 0], "excluded": 0},
            ])),
            code="scores.not_sorted",
            rule="Entries are ordered fixture-b then fixture-a, not by id.")

    add_doc("scores-catalog-hash-mismatch", "scores",
            raw=canonical_bytes(scores([entry(excluded=0)], catalog_sha256="0" * 64)),
            code="scores.catalog_hash_mismatch",
            catalog=catalog,
            rule="catalog_sha256 is not the SHA-256 of the given catalog bytes.")

    add_doc("scores-entry-mismatch", "scores",
            raw=canonical_bytes(scores([entry(revision=2, excluded=0)])),
            code="scores.entry_mismatch", catalog=catalog,
            rule="The entry revision 2 does not match the catalog revision 1.")

    missing = entry(excluded=0)
    del missing["excluded"]
    add_doc("scores-excluded-missing", "scores", raw=canonical_bytes(scores([missing])),
            code="field.missing", catalog=catalog,
            rule="The entry has no excluded field.")

    add_doc("scores-excluded-negative", "scores",
            raw=canonical_bytes(scores([entry(excluded=-1)])),
            code="field.range", catalog=catalog,
            rule="excluded is -1, below the range of 0 and above.")

    add_doc("scores-excluded-float", "scores",
            raw=canonical_bytes(scores([entry(excluded=1.0)])),
            code="field.type", catalog=catalog,
            rule="excluded is the float 1.0, which is not an integer.")

    add_doc("scores-excluded-string", "scores",
            raw=canonical_bytes(scores([entry(excluded="2")])),
            code="field.type", catalog=catalog,
            rule="excluded is the string \"2\", not an integer.")

    add_doc("scores-excluded-bool", "scores",
            raw=canonical_bytes(scores([entry(excluded=True)])),
            code="field.type", catalog=catalog,
            rule="excluded is a boolean, and booleans are not integers.")


# --- revision rules (SPEC 6) ------------------------------------------------

def cases_revision():
    base_other = repo_files([("galaxy_xr/fixture-other", preset(id="fixture-other"))])
    head_new = repo_files([("galaxy_xr/fixture-example", preset(id="fixture-example", revision=2))])
    add_revision("revision-new-not-one", base_other, head_new,
                 code="revision.new_not_one",
                 rule="fixture-example is absent in the base and its revision is 2, not 1.")

    same_base = repo_files([("galaxy_xr/fixture-example", preset(id="fixture-example", revision=1))])
    same_head = repo_files([("galaxy_xr/fixture-example",
                             preset(id="fixture-example", revision=1,
                                    changelog="Test fixture, not a recommendation (edited)."))])
    add_revision("revision-same-revision-changed", same_base, same_head,
                 code="revision.same_revision_changed",
                 rule="The id keeps revision 1 but the content hash differs from the base.")

    down_base = repo_files([("galaxy_xr/fixture-example", preset(id="fixture-example", revision=3))])
    down_head = repo_files([("galaxy_xr/fixture-example",
                             preset(id="fixture-example", revision=2,
                                    changelog="Test fixture, not a recommendation (edited)."))])
    add_revision("revision-decreased", down_base, down_head,
                 code="revision.decreased",
                 rule="Revision 2 is below the base revision 3.")

    skip_base = repo_files([("galaxy_xr/fixture-example", preset(id="fixture-example", revision=1))])
    skip_head = repo_files([("galaxy_xr/fixture-example",
                             preset(id="fixture-example", revision=3,
                                    changelog="Test fixture, not a recommendation (edited)."))])
    add_revision("revision-skipped", skip_base, skip_head,
                 code="revision.skipped",
                 rule="Revision 3 is above base revision 1 plus one.")

    bump_base = repo_files([("galaxy_xr/fixture-example", preset(id="fixture-example", revision=1))])
    bump_head = repo_files([("galaxy_xr/fixture-example", preset(id="fixture-example", revision=2))])
    add_revision("revision-no-content-change", bump_base, bump_head,
                 code="revision.no_content_change",
                 rule="Revision is base plus one but the content is unchanged apart from the revision.")

    add_revision("revision-ok-bumped", bump_base,
                 repo_files([("galaxy_xr/fixture-example",
                              preset(id="fixture-example", revision=2,
                                     changelog="Test fixture, not a recommendation (edited)."))]),
                 expect="ok", code=None,
                 rule="Revision one above the base with changed content is accepted.")


# --- output -----------------------------------------------------------------

README = """\
# Golden cases

Generated by `tests/make_golden.py`; do not edit these files by hand. Change the
generator and run:

    python tests/make_golden.py

`index.json` lists every case in the format of SPEC.md section 12. Each rejecting
case breaks exactly one rule and `code` is the finding the app must report first.

When a file breaks several rules, the code reported first may differ between
implementations (order of checks is not part of the contract beyond the
JSON-layer stop in 2.1). The goldens therefore carry exactly one violation each,
and only that code is compared.

`tests/test_golden.py` runs the index against `tools/validate.py`, and the OmniXR
app reads the same index.

Every case carries the marker "TEST FIXTURE" where it has free text. `tests/`
never feeds a release (SPEC.md section 1).

`repo/ok-example/` is the format example: `source.json` plus
`presets/<headset_id>/<id>.json`, and its index entry is:

    { "id": "repo-ok-example", "kind": "repo", "file": "repo/ok-example",
      "expect": "ok", "code": null, "rule": "..." }
"""


def build() -> None:
    if GOLDEN.exists():
        shutil.rmtree(GOLDEN)
    GOLDEN.mkdir(parents=True)

    cases_json()
    cases_field()
    cases_source()
    cases_preset()
    cases_metadata()
    cases_settings()
    cases_clientside_foveation()
    cases_allowed()
    cases_policy()
    cases_repo()
    cases_bundle()
    cases_scores()
    cases_revision()

    CASES.sort(key=lambda case: case["id"])

    for case in CASES:
        path = GOLDEN / case["file"]
        if not path.exists():
            raise SystemExit("case %s has no file %s" % (case["id"], case["file"]))
        if path.is_file() and path.stat().st_size > 1024 * 1024:
            raise SystemExit("case %s is over 1 MiB" % case["id"])
        if case["expect"] == "ok" and case["code"] is not None:
            raise SystemExit("ok case %s has a code" % case["id"])
        if case["expect"] == "reject" and not case["code"]:
            raise SystemExit("reject case %s has no code" % case["id"])

    index = {"format_version": 1, "cases": CASES}
    _write("index.json", (json.dumps(index, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    _write("README.md", README.encode("utf-8"))

    rejects = sum(1 for case in CASES if case["expect"] == "reject")
    print("%d cases (%d reject, %d ok) written to %s" % (len(CASES), rejects, len(CASES) - rejects, GOLDEN))


if __name__ == "__main__":
    sys.exit(build())
