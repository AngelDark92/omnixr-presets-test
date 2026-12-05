"""Validator of the preset source (SPEC.md sections 2 to 9 and 11).

Checks source.json, preset files, bundles, scores and a whole repository tree. Nothing is
coerced, clamped or replaced: every refusal is a Finding with the exact reason code.
Standard library only.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# `python -I` leaves the script directory off sys.path; jsoncore lives next to this file.
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import jsoncore  # noqa: E402

SOURCE_MAX_BYTES = 16 * 1024
PRESET_MAX_BYTES = 65536
BUNDLE_MAX_BYTES = 8 * 1024 * 1024
SCORES_MAX_BYTES = 4 * 1024 * 1024
MAX_SETTINGS = 512
MAX_PRESETS = 2000
MAX_PATH_SEGMENTS = 16
MAX_SEGMENT_BYTES = 128
MAX_SEGMENT_INDEX = 2**31 - 1

HANDLE_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
PRESET_ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
HEADSET_ID_RE = re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*")
SEMVER_RE = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
)
SHA40_RE = re.compile(r"[0-9a-f]{40}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
TIMESTAMP_RE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})Z")
SPDX_RE = re.compile(r"[A-Za-z0-9.+-]{1,64}")

_MISSING = object()


@dataclass
class Finding:
    file: str
    code: str
    detail: str
    where: str


class BaseTreeError(ValueError):
    """The base tree of --base-root cannot be used for revision rules."""


def _clean(text, limit: int = 300) -> str:
    """ASCII-only text, so preset content never reaches a terminal as control codes."""
    out = []
    for ch in str(text):
        o = ord(ch)
        if 0x20 <= o < 0x7F:
            out.append(ch)
        elif o <= 0xFF:
            out.append("\\x%02x" % o)
        elif o <= 0xFFFF:
            out.append("\\u%04x" % o)
        else:
            out.append("\\U%08x" % o)
    result = "".join(out)
    return result if len(result) <= limit else result[: limit - 3] + "..."


def _f(code: str, detail: str, where: str = "", file: str = "") -> Finding:
    return Finding(_clean(file, 500), code, _clean(detail), _clean(where, 500))


def _with_file(finding: Finding, file: str) -> Finding:
    return dataclasses.replace(finding, file=_clean(file, 500))


def _printable(finding: Finding) -> Finding:
    """Finding with every text field ASCII-escaped (idempotent)."""
    return Finding(
        _clean(finding.file, 500),
        _clean(finding.code, 100),
        _clean(finding.detail),
        _clean(finding.where, 500),
    )


def _esc(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def _is_int(v) -> bool:
    return type(v) is int


# --------------------------------------------------------------------------- loading


def _load(data: bytes, limit: int):
    """Return (parsed or None, JSON-layer finding or None)."""
    try:
        return jsoncore.load_document(data, limit), None
    except jsoncore.ReasonError as e:
        return None, _f(e.code, e.detail, e.where or "")


# --------------------------------------------------------------------------- field helpers


def _check_keys(out, obj: dict, ptr: str, order, required) -> None:
    for key in order:
        if key in required and key not in obj:
            out.append(_f("field.missing", f"required field {key}", f"{ptr}/{_esc(key)}"))
    allowed = set(order)
    for key in sorted(obj):
        if key not in allowed:
            out.append(_f("field.unknown", f"unknown field {key}", f"{ptr}/{_esc(key)}"))


def _string(out, v, where, lo, hi, pattern=None, multiline=None) -> None:
    if not isinstance(v, str):
        out.append(_f("field.type", "expected a string", where))
        return
    if len(v) < lo or len(v) > hi:
        out.append(_f("field.length", f"{len(v)} characters, allowed {lo} to {hi}", where))
        return
    if pattern is not None and pattern.fullmatch(v) is None:
        out.append(_f("field.pattern", "does not match the required pattern", where))
        return
    if multiline is not None:
        try:
            jsoncore.check_text(v, multiline)
        except jsoncore.ReasonError as e:
            out.append(_f(e.code, e.detail, where))


def _timestamp(out, v, where) -> None:
    n = len(out)
    _string(out, v, where, 0, 10**9, TIMESTAMP_RE)
    if len(out) != n:
        return
    parts = [int(x) for x in TIMESTAMP_RE.fullmatch(v).groups()]
    try:
        datetime.datetime(*parts)
    except ValueError as e:
        out.append(_f("field.pattern", f"not a real calendar time ({e})", where))


def _enum(out, v, where, allowed) -> None:
    if not isinstance(v, str):
        out.append(_f("field.type", "expected a string", where))
    elif v not in allowed:
        out.append(_f("field.enum", "value not allowed", where))


def _integer(out, v, where, lo, hi=None) -> None:
    if not _is_int(v):
        out.append(_f("field.type", "expected an integer", where))
    elif v < lo or (hi is not None and v > hi):
        out.append(_f("field.range", f"outside {lo}..{hi if hi is not None else 'max'}", where))


def _handles(out, v, where, lo, hi) -> None:
    if not isinstance(v, list):
        out.append(_f("field.type", "expected an array", where))
        return
    if len(v) < lo or len(v) > hi:
        out.append(_f("field.length", f"{len(v)} items, allowed {lo} to {hi}", where))
    seen = set()
    for i, item in enumerate(v):
        w = f"{where}/{i}"
        n = len(out)
        _string(out, item, w, 1, 39, HANDLE_RE)
        if len(out) != n:
            continue
        if item in seen:
            out.append(_f("field.duplicate_item", "repeated item", w))
        seen.add(item)


# --------------------------------------------------------------------------- semver


def _semver_parts(v: str):
    m = SEMVER_RE.fullmatch(v)
    major, minor, patch, pre = m.groups()
    return (int(major), int(minor), int(patch)), (pre.split(".") if pre else None)


def semver_cmp(a: str, b: str) -> int:
    """SemVer 2.0.0 precedence: -1, 0 or 1."""
    na, pa = _semver_parts(a)
    nb, pb = _semver_parts(b)
    if na != nb:
        return -1 if na < nb else 1
    if pa is None and pb is None:
        return 0
    if pa is None:
        return 1
    if pb is None:
        return -1
    for x, y in zip(pa, pb):
        if x == y:
            continue
        xn, yn = x.isdigit(), y.isdigit()
        if xn and yn:
            xi, yi = int(x), int(y)
            if xi != yi:
                return -1 if xi < yi else 1
        elif xn:
            return -1
        elif yn:
            return 1
        else:
            return -1 if x < y else 1
    if len(pa) == len(pb):
        return 0
    return -1 if len(pa) < len(pb) else 1


def _semver_ok(v) -> bool:
    return isinstance(v, str) and len(v) <= 64 and SEMVER_RE.fullmatch(v) is not None


# --------------------------------------------------------------------------- path policy

_POLICY = None


def _policy():
    global _POLICY
    if _POLICY is None:
        raw = (_HERE / "path_policy.json").read_bytes()
        doc = jsoncore.load_document(raw, 65536)
        rules = {}
        for kind in ("denied", "retired"):
            items = doc.get(kind)
            if not isinstance(items, list):
                raise ValueError(f"path_policy.json: {kind} must be an array")
            parsed = []
            for rule in items:
                if not isinstance(rule, dict) or not isinstance(rule.get("reason"), str):
                    raise ValueError(f"path_policy.json: bad {kind} rule")
                prefix = rule.get("prefix")
                segment = rule.get("segment")
                last = rule.get("last_segment")
                below_only = rule.get("below_only", False)
                covers = rule.get("covers", True)
                if not isinstance(below_only, bool) or not isinstance(covers, bool):
                    raise ValueError(f"path_policy.json: bad {kind} rule flags")
                if isinstance(prefix, list) and prefix and all(isinstance(s, str) for s in prefix):
                    parsed.append(("prefix", tuple(prefix), rule["reason"], below_only, covers))
                elif isinstance(segment, str) and segment:
                    parsed.append(("segment", segment, rule["reason"], False, False))
                elif isinstance(last, str) and last:
                    parsed.append(("last_segment", last, rule["reason"], False, False))
                else:
                    raise ValueError(f"path_policy.json: bad {kind} rule")
            rules[kind] = parsed
        _POLICY = rules
    return _POLICY


def _seg_is(seg, text: str) -> bool:
    return isinstance(seg, str) and seg == text


def _rule_matches(rule, path) -> bool:
    kind, value, _reason, below_only, _covers = rule
    if kind == "prefix":
        need = len(value) + 1 if below_only else len(value)
        return len(path) >= need and all(_seg_is(path[i], value[i]) for i in range(len(value)))
    if kind == "segment":
        return any(_seg_is(s, value) for s in path)
    return len(path) > 0 and _seg_is(path[-1], value)


def _rule_covered_by(rule, path) -> bool:
    """True when `path` is a proper ancestor of a prefix rule that counts for covers."""
    kind, value, _reason, _below_only, covers = rule
    if kind != "prefix" or not covers or len(path) >= len(value):
        return False
    return all(_seg_is(path[i], value[i]) for i in range(len(path)))


def _segment_valid(seg) -> bool:
    if isinstance(seg, str):
        if not seg:
            return False
        try:
            if len(seg.encode("utf-8")) > MAX_SEGMENT_BYTES:
                return False
            jsoncore.check_text(seg, False)
        except (UnicodeEncodeError, jsoncore.ReasonError):
            return False
        return True
    if _is_int(seg):
        return 0 <= seg <= MAX_SEGMENT_INDEX
    return False


def _path_key(path):
    return tuple(("s", s) if isinstance(s, str) else ("i", s) for s in path)


def _policy_hit(path, where):
    """path_denied / path_retired Finding when `path` is at or below such a rule, else None."""
    policy = _policy()
    for rule in policy["denied"]:
        if _rule_matches(rule, path):
            return _f("settings.path_denied", rule[2], where)
    for rule in policy["retired"]:
        if _rule_matches(rule, path):
            return _f("settings.path_retired", rule[2], where)  # reason text is verbatim from the policy
    return None


def _value_hit(path, value, where):
    """Walk a setting value (4.1): every object key, extended path, against denied/retired rules."""
    stack = [(list(path), value)]
    while stack:
        base, item = stack.pop()
        if isinstance(item, dict):
            children = [(base + [key], child) for key, child in item.items()]
            for extended, _child in children:
                hit = _policy_hit(extended, where)
                if hit is not None:
                    return hit
        elif isinstance(item, list):
            children = [(base + [i], child) for i, child in enumerate(item)]
        else:
            continue
        stack.extend(reversed(children))
    return None


def _entry_path_findings(path, where):
    """First failing per-entry rule of 4.1, as a Finding, or None."""
    if len(path) == 0:
        return _f("settings.path_empty", "path is empty", where)
    if len(path) > MAX_PATH_SEGMENTS:
        return _f("settings.path_too_deep", f"{len(path)} segments, limit {MAX_PATH_SEGMENTS}", where)
    for j, seg in enumerate(path):
        if not _segment_valid(seg):
            return _f("settings.path_segment_invalid", f"segment {j} is not valid", where)
    hit = _policy_hit(path, where)
    if hit is not None:
        return hit
    policy = _policy()
    for kind in ("denied", "retired"):
        for rule in policy[kind]:
            if _rule_covered_by(rule, path):
                return _f(
                    "settings.path_covers_denied",
                    f"path is an ancestor of a {kind} setting",
                    where,
                )
    return None


def _settings_rules(out, settings: list, ptr: str) -> None:
    keys = []
    all_ok = True
    for i, entry in enumerate(settings):
        where = f"{ptr}/{i}"
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), list):
            all_ok = False
            continue
        finding = _entry_path_findings(entry["path"], where)
        if finding is None and "value" in entry:
            finding = _value_hit(entry["path"], entry["value"], f"{where}/value")
        if finding is not None:
            out.append(finding)
            all_ok = False
            continue
        keys.append((i, _path_key(entry["path"])))
    if not all_ok:
        return
    for pos, (j, kj) in enumerate(keys):
        for i, ki in keys[:pos]:
            if ki == kj:
                out.append(_f("settings.duplicate_path", f"same path as entry {i}", f"{ptr}/{j}"))
                break
            short, long_ = (ki, kj) if len(ki) < len(kj) else (kj, ki)
            if len(ki) != len(kj) and long_[: len(short)] == short:
                out.append(
                    _f("settings.overlapping_path", f"path overlaps entry {i}", f"{ptr}/{j}")
                )
                break


# --------------------------------------------------------------------------- source

_SOURCE_ORDER = ["format_version", "display_name", "description", "source_version", "license", "maintainers"]


def _format_version_is_1(v) -> bool:
    return _is_int(v) and v == 1


def _source_findings(obj: dict) -> list:
    out = []
    fv = obj.get("format_version", _MISSING)
    if fv is not _MISSING and not _format_version_is_1(fv):
        return [_f("source.unsupported_format_version", "format_version is not 1", "/format_version")]
    _check_keys(out, obj, "", _SOURCE_ORDER, set(_SOURCE_ORDER))
    if "display_name" in obj:
        _string(out, obj["display_name"], "/display_name", 1, 80, None, False)
    if "description" in obj:
        _string(out, obj["description"], "/description", 0, 500, None, True)
    if "source_version" in obj:
        _string(out, obj["source_version"], "/source_version", 1, 64, SEMVER_RE)
    if "license" in obj:
        _string(out, obj["license"], "/license", 1, 64, SPDX_RE)
    if "maintainers" in obj:
        _handles(out, obj["maintainers"], "/maintainers", 1, 20)
    return out


def check_source(data: bytes) -> list:
    obj, err = _load(data, SOURCE_MAX_BYTES)
    return [err] if err else _source_findings(obj)


# --------------------------------------------------------------------------- preset

_PRESET_ORDER = [
    "id",
    "revision",
    "headset_id",
    "title",
    "description",
    "authors",
    "app_version_min",
    "app_version_max_exclusive",
    "tested_app_version",
    "tested_streaming_host",
    "transport",
    "codec",
    "gpu_vendor",
    "hardware",
    "changelog",
    "settings",
]
_PRESET_OPTIONAL = {"app_version_min", "app_version_max_exclusive", "gpu_vendor", "hardware"}
_PRESET_REQUIRED = set(_PRESET_ORDER) - _PRESET_OPTIONAL
_HOSTS = ("SteamVr", "OmniXr")
_TRANSPORTS = ("Video", "PyroWave", "Astc")
_CODECS = ("H264", "Hevc", "AV1")
_VENDORS = ("nvidia", "amd", "intel")
_HARDWARE_ORDER = [
    "gpu_model",
    "cpu_model",
    "vram_mib",
    "ram_mib",
    "ap_model",
    "wifi_standard",
    "band",
    "pc_uplink",
    "network_topology",
]
_HARDWARE_ENUMS = {
    "wifi_standard": ("wifi5", "wifi6", "wifi6e", "wifi7", "unknown"),
    "band": ("2.4ghz", "5ghz", "6ghz", "unknown"),
    "pc_uplink": ("wired", "wifi"),
    "network_topology": ("dedicated", "shared", "mesh"),
}


def _hardware(out, v, where) -> None:
    if not isinstance(v, dict):
        out.append(_f("field.type", "expected an object", where))
        return
    _check_keys(out, v, where, _HARDWARE_ORDER, set())
    for key in _HARDWARE_ORDER:
        if key not in v:
            continue
        w = f"{where}/{key}"
        if key in ("gpu_model", "cpu_model", "ap_model"):
            _string(out, v[key], w, 1, 80, None, False)
        elif key == "vram_mib":
            _integer(out, v[key], w, 1, 1048576)
        elif key == "ram_mib":
            _integer(out, v[key], w, 1, 16777216)
        else:
            _enum(out, v[key], w, _HARDWARE_ENUMS[key])


def _settings_field(out, v, where) -> bool:
    """Field layer of `settings`. Returns True when no finding was added."""
    n = len(out)
    if not isinstance(v, list):
        out.append(_f("field.type", "expected an array", where))
        return False
    if len(v) > MAX_SETTINGS:
        out.append(_f("preset.too_many_settings", f"{len(v)} settings, limit {MAX_SETTINGS}", where))
    for i, entry in enumerate(v):
        w = f"{where}/{i}"
        if not isinstance(entry, dict):
            out.append(_f("field.type", "expected an object", w))
            continue
        _check_keys(out, entry, w, ["path", "value"], {"path", "value"})
        if "path" in entry and not isinstance(entry["path"], list):
            out.append(_f("field.type", "expected an array", f"{w}/path"))
    return len(out) == n


def _preset_findings(obj, ptr: str) -> list:
    out = []
    if not isinstance(obj, dict):
        return [_f("field.type", "expected an object", ptr)]
    _check_keys(out, obj, ptr, _PRESET_ORDER, _PRESET_REQUIRED)
    ok = set()
    for key in _PRESET_ORDER:
        if key not in obj:
            continue
        v, w, n = obj[key], f"{ptr}/{key}", len(out)
        if key == "id":
            _string(out, v, w, 1, 64, PRESET_ID_RE)
        elif key == "revision":
            _integer(out, v, w, 1, 1000000)
        elif key == "headset_id":
            _string(out, v, w, 1, 64, HEADSET_ID_RE)
        elif key == "title":
            _string(out, v, w, 1, 80, None, False)
        elif key == "description":
            _string(out, v, w, 0, 1000, None, True)
        elif key == "authors":
            _handles(out, v, w, 1, 10)
        elif key in ("app_version_min", "app_version_max_exclusive", "tested_app_version"):
            _string(out, v, w, 1, 64, SEMVER_RE)
        elif key == "tested_streaming_host":
            _enum(out, v, w, _HOSTS)
        elif key == "transport":
            _enum(out, v, w, _TRANSPORTS)
        elif key == "codec":
            if v is not None:
                _enum(out, v, w, _CODECS)
        elif key == "gpu_vendor":
            _enum(out, v, w, _VENDORS)
        elif key == "hardware":
            _hardware(out, v, w)
        elif key == "changelog":
            _string(out, v, w, 1, 2000, None, True)
        elif key == "settings":
            _settings_field(out, v, w)
        if len(out) == n:
            ok.add(key)

    if {"transport", "codec"} <= ok:
        transport, codec = obj["transport"], obj["codec"]
        if (transport == "Video" and codec is None) or (transport != "Video" and codec is not None):
            out.append(
                _f(
                    "preset.codec_transport_conflict",
                    f"transport {transport} with codec {codec}",
                    f"{ptr}/codec",
                )
            )
    lo = obj["app_version_min"] if "app_version_min" in ok else None
    hi = obj["app_version_max_exclusive"] if "app_version_max_exclusive" in ok else None
    tested = obj["tested_app_version"] if "tested_app_version" in ok else None
    problem, at = None, "tested_app_version"
    if lo is not None and hi is not None and semver_cmp(lo, hi) >= 0:
        problem, at = "app_version_min is not below app_version_max_exclusive", "app_version_min"
    elif tested is not None and lo is not None and semver_cmp(tested, lo) < 0:
        problem = "tested_app_version is below app_version_min"
    elif tested is not None and hi is not None and semver_cmp(tested, hi) >= 0:
        problem = "tested_app_version is not below app_version_max_exclusive"
    if problem:
        out.append(_f("preset.version_bounds_conflict", problem, f"{ptr}/{at}"))
    if isinstance(obj.get("settings"), list):
        _settings_rules(out, obj["settings"], f"{ptr}/settings")
    if "settings" in ok and "transport" in ok:
        _metadata_rules(out, obj, ok, f"{ptr}/settings")
    return out


_TRANSPORT_PATH = (("s", "video"), ("s", "transport"), ("s", "variant"))
_CODEC_PATH = (("s", "video"), ("s", "preferred_codec"), ("s", "variant"))


def _find_entry(settings: list, key):
    """Index of the first entry whose path is exactly `key`, or None."""
    for i, entry in enumerate(settings):
        if isinstance(entry, dict) and isinstance(entry.get("path"), list):
            if _path_key(entry["path"]) == key:
                return i
    return None


def _metadata_rules(out, obj: dict, ok: set, ptr: str) -> None:
    """Explicit transport and codec entries must agree with the metadata (SPEC 4)."""
    settings = obj["settings"]
    transport = obj["transport"]
    i = _find_entry(settings, _TRANSPORT_PATH)
    if i is None:
        out.append(_f("preset.settings_metadata_missing", "no video.transport.variant entry", ptr))
    elif settings[i].get("value") != transport:
        out.append(
            _f(
                "preset.settings_metadata_conflict",
                "video.transport.variant is not the string equal to transport",
                f"{ptr}/{i}/value",
            )
        )
    j = _find_entry(settings, _CODEC_PATH)
    if transport == "Video":
        codec = obj["codec"] if "codec" in ok else None
        if codec is None:
            return  # codec is null or invalid: preset.codec_transport_conflict or a field finding
        if j is None:
            out.append(_f("preset.settings_metadata_missing", "no video.preferred_codec.variant entry", ptr))
        elif settings[j].get("value") != codec:
            out.append(
                _f(
                    "preset.settings_metadata_conflict",
                    "video.preferred_codec.variant is not the string equal to codec",
                    f"{ptr}/{j}/value",
                )
            )
    elif j is not None:
        out.append(
            _f(
                "preset.settings_metadata_conflict",
                f"{transport} has no codec setting",
                f"{ptr}/{j}/value",
            )
        )


def check_preset(data: bytes) -> list:
    obj, err = _load(data, PRESET_MAX_BYTES)
    return [err] if err else _preset_findings(obj, "")


def _content_hash(obj: dict) -> str:
    rest = {k: v for k, v in obj.items() if k != "revision"}
    return jsoncore.sha256_hex(jsoncore.canonical_bytes(rest))


# --------------------------------------------------------------------------- bundle

_BUNDLE_ORDER = ["format_version", "source_version", "source_commit", "generated_at", "presets"]


def check_bundle(data: bytes) -> list:
    obj, err = _load(data, BUNDLE_MAX_BYTES)
    if err:
        return [err]
    fv = obj.get("format_version", _MISSING)
    if fv is not _MISSING and not _format_version_is_1(fv):
        return [_f("bundle.unsupported_format_version", "format_version is not 1", "/format_version")]
    out = []
    _check_keys(out, obj, "", _BUNDLE_ORDER, set(_BUNDLE_ORDER))
    if "source_version" in obj:
        _string(out, obj["source_version"], "/source_version", 1, 64, SEMVER_RE)
    if "source_commit" in obj:
        _string(out, obj["source_commit"], "/source_commit", 0, 10**9, SHA40_RE)
    if "generated_at" in obj:
        _timestamp(out, obj["generated_at"], "/generated_at")
    presets = obj.get("presets", _MISSING)
    if presets is _MISSING:
        return out
    if not isinstance(presets, list):
        out.append(_f("field.type", "expected an array", "/presets"))
        return out
    if len(presets) > MAX_PRESETS:
        out.append(
            _f("bundle.too_many_presets", f"{len(presets)} presets, limit {MAX_PRESETS}", "/presets")
        )
    for i, item in enumerate(presets):
        out.extend(_preset_findings(item, f"/presets/{i}"))
    sort_keys = []
    for item in presets:
        if (
            isinstance(item, dict)
            and isinstance(item.get("headset_id"), str)
            and isinstance(item.get("id"), str)
        ):
            sort_keys.append((item["headset_id"], item["id"]))
        else:
            sort_keys = None
            break
    if sort_keys is not None and sort_keys != sorted(sort_keys):
        out.append(_f("bundle.not_sorted", "presets are not sorted by (headset_id, id)", "/presets"))
    if jsoncore.canonical_bytes(obj) != bytes(data):
        out.append(_f("bundle.not_canonical", "bytes differ from the canonical encoding", ""))
    seen = {}
    for i, item in enumerate(presets):
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            if item["id"] in seen:
                out.append(
                    _f("preset.duplicate_id", f"same id as preset {seen[item['id']]}", f"/presets/{i}/id")
                )
            else:
                seen[item["id"]] = i
    return out


# --------------------------------------------------------------------------- scores

_SCORES_ORDER = ["format_version", "generated_at", "source_commit", "catalog_sha256", "entries"]
_ENTRY_ORDER = ["id", "revision", "preset_sha256", "n", "sum", "histogram", "excluded"]


def _catalog_index(catalog: bytes):
    """Return (index id -> (revision, preset hash), None) or (None, Finding)."""
    problems = check_bundle(catalog)
    if problems:
        first = problems[0]
        return None, _f(first.code, f"catalog: {first.detail}", "catalog")
    obj = jsoncore.load_document(catalog, BUNDLE_MAX_BYTES)
    index = {}
    for preset in obj["presets"]:
        index.setdefault(
            preset["id"], (preset["revision"], jsoncore.sha256_hex(jsoncore.canonical_bytes(preset)))
        )
    return index, None


def check_scores(data: bytes, catalog: bytes | None = None) -> list:
    obj, err = _load(data, SCORES_MAX_BYTES)
    if err:
        return [err]
    fv = obj.get("format_version", _MISSING)
    if fv is not _MISSING and not _format_version_is_1(fv):
        return [_f("scores.unsupported_format_version", "format_version is not 1", "/format_version")]
    out = []
    _check_keys(out, obj, "", _SCORES_ORDER, set(_SCORES_ORDER))
    if "generated_at" in obj:
        _timestamp(out, obj["generated_at"], "/generated_at")
    if "source_commit" in obj:
        _string(out, obj["source_commit"], "/source_commit", 0, 10**9, SHA40_RE)
    if "catalog_sha256" in obj:
        _string(out, obj["catalog_sha256"], "/catalog_sha256", 0, 10**9, SHA256_RE)
    entries = obj.get("entries", _MISSING)
    if entries is _MISSING:
        return out
    if not isinstance(entries, list):
        out.append(_f("field.type", "expected an array", "/entries"))
        return out

    valid = []  # entries whose field layer passed
    for i, e in enumerate(entries):
        w = f"/entries/{i}"
        n = len(out)
        if not isinstance(e, dict):
            out.append(_f("field.type", "expected an object", w))
            continue
        _check_keys(out, e, w, _ENTRY_ORDER, set(_ENTRY_ORDER))
        if "id" in e:
            _string(out, e["id"], f"{w}/id", 1, 64, PRESET_ID_RE)
        if "revision" in e:
            _integer(out, e["revision"], f"{w}/revision", 1, 1000000)
        if "preset_sha256" in e:
            _string(out, e["preset_sha256"], f"{w}/preset_sha256", 0, 10**9, SHA256_RE)
        if "n" in e:
            _integer(out, e["n"], f"{w}/n", 0)
        if "sum" in e:
            _integer(out, e["sum"], f"{w}/sum", 0)
        if "excluded" in e:
            _integer(out, e["excluded"], f"{w}/excluded", 0)
        if "histogram" in e:
            h = e["histogram"]
            if not isinstance(h, list):
                out.append(_f("field.type", "expected an array", f"{w}/histogram"))
            else:
                if len(h) != 5:
                    out.append(_f("field.length", f"{len(h)} items, expected 5", f"{w}/histogram"))
                for k, count in enumerate(h):
                    _integer(out, count, f"{w}/histogram/{k}", 0)
        if len(out) == n:
            valid.append((i, e))

    for i, e in valid:
        h = e["histogram"]
        if e["n"] != sum(h) or e["sum"] != sum((s + 1) * c for s, c in enumerate(h)):
            out.append(
                _f(
                    "scores.histogram_inconsistent",
                    "n or sum differs from the histogram",
                    f"/entries/{i}",
                )
            )
    ids = [e.get("id") for e in entries if isinstance(e, dict)]
    if len(ids) == len(entries) and all(isinstance(x, str) for x in ids):
        for i in range(1, len(ids)):
            if ids[i] <= ids[i - 1]:
                out.append(
                    _f(
                        "scores.not_sorted",
                        "entries are not strictly sorted by id",
                        f"/entries/{i}/id",
                    )
                )
                break
    if catalog is not None:
        digest = jsoncore.sha256_hex(bytes(catalog))
        if "catalog_sha256" in obj and obj["catalog_sha256"] != digest:
            out.append(
                _f("scores.catalog_hash_mismatch", "differs from the SHA-256 of the catalog", "/catalog_sha256")
            )
        index, bad = _catalog_index(catalog)
        if bad is not None:
            out.append(bad)
        else:
            listed = set()
            for i, e in valid:
                listed.add(e["id"])
                want = index.get(e["id"])
                if want is None:
                    out.append(_f("scores.entry_mismatch", "id is not in the catalog", f"/entries/{i}/id"))
                elif e["revision"] != want[0]:
                    out.append(
                        _f("scores.entry_mismatch", "revision differs from the catalog", f"/entries/{i}/revision")
                    )
                elif e["preset_sha256"] != want[1]:
                    out.append(
                        _f(
                            "scores.entry_mismatch",
                            "preset hash differs from the catalog",
                            f"/entries/{i}/preset_sha256",
                        )
                    )
            if len(valid) == len(entries):
                for pid in sorted(set(index) - listed):
                    out.append(_f("scores.entry_mismatch", f"catalog preset {pid} has no entry", "/entries"))
    return out


# --------------------------------------------------------------------------- repository


def _is_link(p) -> bool:
    if os.path.islink(p):
        return True
    junction = getattr(os.path, "isjunction", None)
    return bool(junction and junction(p))


def _read(path, limit: int) -> bytes:
    with open(path, "rb") as fh:
        return fh.read(limit + 1)


def _scan_presets(root: Path):
    """Return (files [(rel, abs, dirname)], findings) for the presets/ tree."""
    findings, files = [], []
    base = root / "presets"
    if _is_link(base):
        return files, [_f("repo.symlink", "presets is a symbolic link", file="presets")]
    if not os.path.lexists(base):
        return files, findings
    if not base.is_dir():
        return files, [_f("repo.unexpected_file", "presets is not a directory", file="presets")]
    with os.scandir(base) as it:
        top = sorted(it, key=lambda e: e.name)
    for e in top:
        rel = f"presets/{e.name}"
        if _is_link(e.path):
            findings.append(_f("repo.symlink", "symbolic link", file=rel))
        elif e.is_dir(follow_symlinks=False):
            if len(e.name) > 64 or HEADSET_ID_RE.fullmatch(e.name) is None:
                findings.append(_f("repo.unexpected_file", "directory name is not a headset id", file=rel))
                continue
            with os.scandir(e.path) as it:
                children = sorted(it, key=lambda c: c.name)
            for c in children:
                crel = f"{rel}/{c.name}"
                if _is_link(c.path):
                    findings.append(_f("repo.symlink", "symbolic link", file=crel))
                elif c.is_file(follow_symlinks=False) and c.name.endswith(".json"):
                    files.append((crel, c.path, e.name))
                elif c.is_file(follow_symlinks=False) and c.name == ".gitkeep":
                    continue
                else:
                    findings.append(
                        _f("repo.unexpected_file", "expected <id>.json in a headset directory", file=crel)
                    )
        elif e.is_file(follow_symlinks=False) and e.name in (".gitkeep", "README.md"):
            continue
        else:
            findings.append(
                _f("repo.unexpected_file", "expected <headset_id>/<id>.json, .gitkeep or README.md", file=rel)
            )
    files.sort(key=lambda t: t[0])
    return files, findings


def _load_base(base_root: Path) -> dict:
    """id -> (revision, content hash) of the base tree. Raises BaseTreeError if unusable."""
    files, problems = _scan_presets(Path(base_root))
    if problems:
        p = problems[0]
        raise BaseTreeError(f"base tree {p.file}: {p.code}: {p.detail}")
    index = {}
    for rel, path, _dirname in files:
        obj, err = _load(_read(path, PRESET_MAX_BYTES), PRESET_MAX_BYTES)
        if err:
            raise BaseTreeError(f"base tree {rel}: {err.code}: {err.detail}")
        if not isinstance(obj.get("id"), str) or not _is_int(obj.get("revision")):
            raise BaseTreeError(f"base tree {rel}: id or revision missing or of the wrong type")
        if obj["id"] in index:
            raise BaseTreeError(f"base tree {rel}: duplicate id {_clean(obj['id'], 80)}")
        index[obj["id"]] = (obj["revision"], _content_hash(obj))
    return index


def _revision_findings(obj: dict, base: dict, file: str) -> list:
    rev = obj.get("revision")
    pid = obj.get("id")
    if not _is_int(rev) or not isinstance(pid, str):
        return []
    where = "/revision"
    prior = base.get(pid)
    if prior is None:
        if rev != 1:
            return [_f("revision.new_not_one", f"new preset has revision {rev}", where, file)]
        return []
    base_rev, base_hash = prior
    same = _content_hash(obj) == base_hash
    if rev == base_rev:
        if not same:
            return [_f("revision.same_revision_changed", f"content changed at revision {rev}", where, file)]
    elif rev < base_rev:
        return [_f("revision.decreased", f"revision {rev} is below base revision {base_rev}", where, file)]
    elif rev > base_rev + 1:
        return [_f("revision.skipped", f"revision {rev} skips from base revision {base_rev}", where, file)]
    elif same:
        return [_f("revision.no_content_change", f"revision {rev} without a content change", where, file)]
    return []


def check_repo(root, base_root=None) -> list:
    root = Path(root)
    out = []
    source = root / "source.json"
    if _is_link(source):
        out.append(_f("repo.symlink", "source.json is a symbolic link", file="source.json"))
    elif not os.path.lexists(source):
        out.append(_f("repo.source_missing", "source.json is absent", file="source.json"))
    elif not source.is_file():
        out.append(_f("repo.unexpected_file", "source.json is not a regular file", file="source.json"))
    else:
        for finding in check_source(_read(source, SOURCE_MAX_BYTES)):
            out.append(_with_file(finding, "source.json"))

    files, scan = _scan_presets(root)
    out.extend(scan)
    if len(files) > MAX_PRESETS:
        out.append(
            _f("repo.too_many_presets", f"{len(files)} preset files, limit {MAX_PRESETS}", file="presets")
        )
        out.sort(key=lambda f: f.file)
        return out  # the preset files are not opened
    base = _load_base(Path(base_root)) if base_root is not None else None

    seen = {}
    for rel, path, dirname in files:
        data = _read(path, PRESET_MAX_BYTES)
        obj, err = _load(data, PRESET_MAX_BYTES)
        if err:
            out.append(_with_file(err, rel))
            continue
        for finding in _preset_findings(obj, ""):
            out.append(_with_file(finding, rel))
        pid = obj.get("id")
        if isinstance(pid, str):
            stem = rel.rsplit("/", 1)[1][: -len(".json")]
            if stem != pid:
                out.append(_f("preset.id_filename_mismatch", "file name differs from id", "/id", rel))
        hid = obj.get("headset_id")
        if isinstance(hid, str) and dirname != hid:
            out.append(_f("preset.headset_dir_mismatch", "directory differs from headset_id", "/headset_id", rel))
        if isinstance(pid, str):
            if pid in seen:
                out.append(_f("preset.duplicate_id", f"same id as {seen[pid]}", "/id", rel))
            else:
                seen[pid] = rel
        if base is not None:
            out.extend(_revision_findings(obj, base, rel))
    out.sort(key=lambda f: f.file)  # stable: emission order is kept within a file
    return out


# --------------------------------------------------------------------------- CLI


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="validate.py", description="Validate a preset source tree.")
    p.add_argument("--root", default=str(_HERE.parent), help="source tree (default: parent of tools/)")
    p.add_argument("--base-root", default=None, help="base tree for the revision rules")
    p.add_argument("--json", action="store_true", dest="as_json", help="print findings as JSON")
    return p


def main(argv=None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    try:
        root = Path(args.root)
        if not root.is_dir():
            raise NotADirectoryError(f"--root is not a directory: {args.root}")
        if args.base_root is not None and not Path(args.base_root).is_dir():
            raise NotADirectoryError(f"--base-root is not a directory: {args.base_root}")
        findings = check_repo(root, Path(args.base_root) if args.base_root else None)
    except (OSError, ValueError, jsoncore.ReasonError) as e:
        print(f"validate.py: error: {_clean(e)}", file=sys.stderr)
        return 2
    findings = [_printable(f) for f in findings]
    if args.as_json:
        print(json.dumps([dataclasses.asdict(f) for f in findings], indent=2, sort_keys=True))
    else:
        for f in findings:
            print(f"{f.file}: {f.code}: {f.detail}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
