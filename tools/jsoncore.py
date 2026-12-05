"""JSON layer of the preset source tools (SPEC.md sections 2, 8 and 11).

Strict loading, canonical encoding and text checks. Standard library only.
Nothing is coerced: every refusal is a ReasonError carrying the exact reason code.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata

MAX_DEPTH = 16
MAX_INT = 2**53
MAX_INT_DIGITS = len(str(MAX_INT))
MAX_SIGNIFICANT_DIGITS = 17
MAX_FRACTION_INT_DIGITS = 15  # |x| < 1e15 means at most 15 integer digits

_UTF8_BOM = b"\xef\xbb\xbf"

# Same grammar as the number scanner of the json module.
_NUMBER_RE = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?")
_FLOAT_RE = re.compile(r"(-?)(0|[1-9][0-9]*)(?:\.([0-9]+))?([eE][-+]?[0-9]+)?")
_WS_RE = re.compile(r"[ \t\n\r]*")
_STRING_RE = re.compile(
    r'"[^"\\\x00-\x1f]*(?:\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4})[^"\\\x00-\x1f]*)*"'
)
# Strings are skipped whole; only brackets outside strings are structural.
_STRUCTURE_RE = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"|[\[\]{}]', re.DOTALL)
_SURROGATE_RE = re.compile("[\ud800-\udfff]")

_BIDI_AND_BOM = frozenset(
    [*range(0x202A, 0x202F), *range(0x2066, 0x206A), 0xFEFF]
)
_BAD_CATEGORIES = frozenset(("Cn", "Cs", "Co"))

_ESCAPES = {
    0x22: '\\"',
    0x5C: "\\\\",
    0x08: "\\b",
    0x0C: "\\f",
    0x0A: "\\n",
    0x0D: "\\r",
    0x09: "\\t",
}
for _cp in range(0x20):
    _ESCAPES.setdefault(_cp, f"\\u{_cp:04x}")
del _cp


class ReasonError(Exception):
    """A refusal with a stable reason code (SPEC.md section 10)."""

    def __init__(self, code: str, detail: str = "", where: str = ""):
        super().__init__(code, detail, where)
        self.code = code
        self.detail = detail
        self.where = where

    def __str__(self) -> str:
        text = f"{self.code}: {self.detail}" if self.detail else self.code
        return f"{text} ({self.where})" if self.where else text


def _float_lexeme(lexeme: str):
    """Return (canonical lexeme, None, None) or (None, code, detail).

    Raises ValueError when the text is not a JSON number written with a fraction or exponent.
    """
    match = _FLOAT_RE.fullmatch(lexeme)
    if match is None or (match.group(3) is None and match.group(4) is None):
        raise ValueError(f"not a JSON number with a fraction: {lexeme[:40]!r}")
    sign, int_part, fraction, exponent = match.groups()
    if exponent is not None:
        return None, "json.number_form", f"exponent in number {lexeme[:40]!r}"
    fraction = fraction.rstrip("0") or "0"
    canonical = f"{sign}{int_part}.{fraction}"
    if len(int_part) > MAX_FRACTION_INT_DIGITS:
        return None, "json.number_range", "absolute value of 1e15 or more"
    digits = (int_part + ("" if fraction == "0" else fraction)).lstrip("0")
    if len(digits) > MAX_SIGNIFICANT_DIGITS:
        return (
            None,
            "json.number_range",
            f"{len(digits)} significant digits (limit {MAX_SIGNIFICANT_DIGITS})",
        )
    return canonical, None, None


class Num(float):
    """A number written with a fraction. `lexeme` is its canonical text (`1.50` -> `1.5`)."""

    lexeme: str

    def __new__(cls, lexeme: str):
        if not isinstance(lexeme, str):
            raise TypeError("Num takes the number lexeme as a str")
        canonical, code, detail = _float_lexeme(lexeme)
        if code is not None:
            raise ReasonError(code, detail)
        self = super().__new__(cls, float(canonical))
        self.lexeme = canonical
        return self

    def __reduce__(self):
        return (Num, (self.lexeme,))

    def __repr__(self) -> str:
        return f"Num({self.lexeme!r})"


def _nesting_depth(text: str) -> int:
    """Deepest array/object nesting, found without recursion. Stops once above MAX_DEPTH."""
    depth = 0
    deepest = 0
    for match in _STRUCTURE_RE.finditer(text):
        char = text[match.start()]
        if char == '"':
            continue
        if char in "[{":
            depth += 1
            if depth > deepest:
                deepest = depth
                if deepest > MAX_DEPTH:
                    return deepest
        else:
            depth -= 1
    return deepest


def _syntax_error(message: str, pos: int, text: str) -> ReasonError:
    line = text.count("\n", 0, pos) + 1
    column = pos - (text.rfind("\n", 0, pos) + 1) + 1
    return ReasonError("json.invalid_syntax", f"{message} at line {line} column {column}")


def _flag(flags: dict, code: str, detail: str) -> None:
    flags.setdefault(code, detail)


def _surrogate_error() -> ReasonError:
    return ReasonError("json.invalid_syntax", "lone surrogate escape in a string")


def _parse_shallow(text: str, flags: dict):
    """Parse with the json module (nesting is known to be at most MAX_DEPTH)."""

    def on_pairs(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            seen = set()
            for key, _ in pairs:
                if key in seen:
                    _flag(flags, "json.duplicate_key", f"repeated key {key[:40]!r}")
                    break
                seen.add(key)
        return result

    def on_constant(name):
        _flag(flags, "json.non_finite_number", f"literal {name}")
        return 0.0

    def on_float(lexeme):
        canonical, code, detail = _float_lexeme(lexeme)
        if code is not None:
            _flag(flags, code, detail)
            return 0.0
        return Num(canonical)

    def on_int(lexeme):
        if lexeme == "-0":
            _flag(flags, "json.number_form", "the lexeme -0")
            return 0
        if len(lexeme.lstrip("-")) > MAX_INT_DIGITS:
            _flag(flags, "json.number_range", "integer above 2^53")
            return 0
        value = int(lexeme)
        if abs(value) > MAX_INT:
            _flag(flags, "json.number_range", f"integer {lexeme} above 2^53")
        return value

    try:
        value = json.loads(
            text,
            object_pairs_hook=on_pairs,
            parse_float=on_float,
            parse_int=on_int,
            parse_constant=on_constant,
        )
    except json.JSONDecodeError as error:
        raise ReasonError(
            "json.invalid_syntax", f"{error.msg} at line {error.lineno} column {error.colno}"
        ) from None

    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            if _SURROGATE_RE.search(item):
                raise _surrogate_error()
        elif isinstance(item, dict):
            for key, child in item.items():
                if _SURROGATE_RE.search(key):
                    raise _surrogate_error()
                pending.append(child)
        elif isinstance(item, list):
            pending.extend(item)
    return value


_VALUE, _ARRAY_FIRST, _OBJECT_FIRST, _KEY, _AFTER = range(5)


def _decode_string(token: str) -> str:
    if "\\" not in token:
        return token[1:-1]
    decoded = json.loads(token)
    if _SURROGATE_RE.search(decoded):
        raise _surrogate_error()
    return decoded


def _scan_deep(text: str, flags: dict) -> None:
    """Iterative strict syntax check for documents too deep for the json module.

    Raises json.invalid_syntax; records non-finite literals and duplicate keys in `flags`.
    Same grammar as the json module (RFC 8259 plus its NaN/Infinity literals).
    """
    size = len(text)
    pos = 0
    stack: list = []  # a set of keys for an object, None for an array
    mode = _VALUE
    while True:
        pos = _WS_RE.match(text, pos).end()
        if mode == _VALUE:
            if pos >= size:
                raise _syntax_error("Expecting value", pos, text)
            char = text[pos]
            if char == "{":
                stack.append(set())
                pos += 1
                mode = _OBJECT_FIRST
                continue
            if char == "[":
                stack.append(None)
                pos += 1
                mode = _ARRAY_FIRST
                continue
            if char == '"':
                match = _STRING_RE.match(text, pos)
                if match is None:
                    raise _syntax_error("Invalid string", pos, text)
                _decode_string(match.group())
                pos = match.end()
            else:
                match = _NUMBER_RE.match(text, pos)
                if match is not None:
                    pos = match.end()
                elif text.startswith(("true", "null"), pos):
                    pos += 4
                elif text.startswith("false", pos):
                    pos += 5
                elif text.startswith("NaN", pos):
                    _flag(flags, "json.non_finite_number", "literal NaN")
                    pos += 3
                elif text.startswith("Infinity", pos):
                    _flag(flags, "json.non_finite_number", "literal Infinity")
                    pos += 8
                elif text.startswith("-Infinity", pos):
                    _flag(flags, "json.non_finite_number", "literal -Infinity")
                    pos += 9
                else:
                    raise _syntax_error("Expecting value", pos, text)
            mode = _AFTER
        elif mode == _ARRAY_FIRST:
            if pos < size and text[pos] == "]":
                stack.pop()
                pos += 1
                mode = _AFTER
            else:
                mode = _VALUE
        elif mode == _OBJECT_FIRST:
            if pos < size and text[pos] == "}":
                stack.pop()
                pos += 1
                mode = _AFTER
            else:
                mode = _KEY
        elif mode == _KEY:
            match = _STRING_RE.match(text, pos)
            if match is None:
                raise _syntax_error("Expecting property name enclosed in double quotes", pos, text)
            key = _decode_string(match.group())
            if key in stack[-1]:
                _flag(flags, "json.duplicate_key", f"repeated key {key[:40]!r}")
            stack[-1].add(key)
            pos = _WS_RE.match(text, match.end()).end()
            if pos >= size or text[pos] != ":":
                raise _syntax_error("Expecting ':' delimiter", pos, text)
            pos += 1
            mode = _VALUE
        else:  # _AFTER
            if not stack:
                if pos != size:
                    raise _syntax_error("Extra data", pos, text)
                return
            if pos >= size:
                raise _syntax_error("Expecting ',' delimiter", pos, text)
            char = text[pos]
            top = stack[-1]
            if char == ",":
                pos += 1
                mode = _VALUE if top is None else _KEY
            elif char == ("]" if top is None else "}"):
                stack.pop()
                pos += 1
            else:
                raise _syntax_error("Expecting ',' delimiter", pos, text)


# Reported in this order once the text is known to be well-formed (SPEC.md 2.1).
_FLAG_ORDER = (
    "json.non_finite_number",
    "json.duplicate_key",
    "json.too_deep",
    "json.number_form",
    "json.number_range",
)


def load_document(data: bytes, max_bytes: int):
    """Apply SPEC.md 2.1 to `data` and return the root object.

    Objects become dict, integers int, numbers with a fraction Num. The first failing rule,
    in the order of the specification, raises ReasonError with its code.
    """
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes")
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 0:
        raise ValueError("max_bytes must be a non-negative int")
    data = bytes(data)
    if len(data) > max_bytes:
        raise ReasonError("json.too_large", f"{len(data)} bytes, limit {max_bytes}")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ReasonError("json.invalid_utf8", f"invalid UTF-8 at byte {error.start}") from None
    if data.startswith(_UTF8_BOM):
        raise ReasonError("json.bom", "starts with a byte order mark")

    flags: dict = {}
    depth = _nesting_depth(text)
    if depth > MAX_DEPTH:
        _scan_deep(text, flags)
        _flag(flags, "json.too_deep", f"nesting above {MAX_DEPTH}")
        value = None
    else:
        value = _parse_shallow(text, flags)

    for code in _FLAG_ORDER:
        if code in flags:
            raise ReasonError(code, flags[code])
    if not isinstance(value, dict):
        raise ReasonError("json.root_not_object", "the root value is not an object")
    return value


def _encode_string(text: str) -> str:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise _surrogate_error() from None
    return '"' + text.translate(_ESCAPES) + '"'


def canonical_bytes(value) -> bytes:
    """Canonical UTF-8 encoding of `value` (SPEC.md section 8). Does not recurse."""
    out: list[str] = []
    stack: list = [(False, value)]  # (is_literal_text, payload)
    while stack:
        literal, item = stack.pop()
        if literal:
            out.append(item)
        elif item is None:
            out.append("null")
        elif isinstance(item, bool):
            out.append("true" if item else "false")
        elif isinstance(item, Num):
            out.append(item.lexeme)
        elif isinstance(item, int):
            if abs(item) > MAX_INT:
                raise ReasonError("json.number_range", f"integer {item} above 2^53")
            out.append(str(int(item)))
        elif isinstance(item, str):
            out.append(_encode_string(item))
        elif isinstance(item, (list, tuple)):
            parts = [(True, "[")]
            for index, child in enumerate(item):
                if index:
                    parts.append((True, ","))
                parts.append((False, child))
            parts.append((True, "]"))
            stack.extend(reversed(parts))
        elif isinstance(item, dict):
            parts = [(True, "{")]
            for index, key in enumerate(sorted(item, key=_sort_key)):
                if index:
                    parts.append((True, ","))
                parts.append((True, _encode_string(key) + ":"))
                parts.append((False, item[key]))
            parts.append((True, "}"))
            stack.extend(reversed(parts))
        else:
            raise TypeError(f"cannot encode {type(item).__name__} as canonical JSON")
    return "".join(out).encode("utf-8")


def _sort_key(key):
    if not isinstance(key, str):
        raise TypeError("object keys must be str")
    return key  # str order is code point order


def sha256_hex(data: bytes) -> str:
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes")
    return hashlib.sha256(data).hexdigest()


def check_text(s: str, multiline: bool, where: str = "") -> None:
    """Raise ReasonError("field.control_character") per SPEC.md 2.2, else return None."""
    if not isinstance(s, str):
        raise TypeError("s must be str")
    for index, char in enumerate(s):
        category = unicodedata.category(char)
        if category == "Cc":
            if multiline and char == "\n":
                continue
            kind = "control character"
        elif ord(char) in _BIDI_AND_BOM:
            kind = "bidirectional control or byte order mark"
        elif category in _BAD_CATEGORIES:
            kind = f"code point of category {category}"
        else:
            continue
        raise ReasonError(
            "field.control_character", f"{kind} U+{ord(char):04X} at index {index}", where
        )
