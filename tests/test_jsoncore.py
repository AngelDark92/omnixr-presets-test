"""Tests for tools/jsoncore.py (SPEC.md sections 2, 8 and 11)."""

import copy
import hashlib
import json
import pickle
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import jsoncore  # noqa: E402
from jsoncore import Num, ReasonError  # noqa: E402

LIMIT = 65536


def nested(depth: int) -> bytes:
    """A document whose nesting is exactly `depth` (the root object counts as 1)."""
    inner = depth - 1
    return b'{"a":' + b"[" * inner + b"]" * inner + b"}"


class LoadBase(unittest.TestCase):
    def reject(self, data: bytes, code: str, limit: int = LIMIT) -> ReasonError:
        with self.assertRaises(ReasonError) as ctx:
            jsoncore.load_document(data, limit)
        self.assertEqual(ctx.exception.code, code, str(ctx.exception))
        return ctx.exception

    def load(self, data: bytes, limit: int = LIMIT):
        return jsoncore.load_document(data, limit)


class ReasonErrorTests(unittest.TestCase):
    def test_attributes(self):
        err = ReasonError("field.length", "too long", "/title")
        self.assertEqual((err.code, err.detail, err.where), ("field.length", "too long", "/title"))
        self.assertIn("field.length", str(err))
        self.assertIn("/title", str(err))

    def test_defaults_and_pickle(self):
        err = pickle.loads(pickle.dumps(ReasonError("json.bom")))
        self.assertEqual((err.code, err.detail, err.where), ("json.bom", "", ""))


class JsonCodeTests(LoadBase):
    def test_too_large(self):
        self.reject(b'{"a":1}', "json.too_large", limit=6)
        self.assertEqual(self.load(b'{"a":1}', limit=7), {"a": 1})

    def test_invalid_utf8(self):
        self.reject(b'{"a":"\xff"}', "json.invalid_utf8")
        self.reject(b'{"a":"\xc0\x80"}', "json.invalid_utf8")  # overlong
        self.reject(b'{"a":"\xed\xa0\x80"}', "json.invalid_utf8")  # encoded surrogate

    def test_bom(self):
        self.reject(b'\xef\xbb\xbf{"a":1}', "json.bom")

    def test_invalid_syntax(self):
        for data in (
            b"",
            b"{",
            b'{"a":1,}',
            b'{"a":1} x',
            b'{"a":1}{"b":2}',
            b"{'a':1}",
            b'{"a":01}',
            b'{"a":+1}',
            b'{"a":.5}',
            b'{"a":1.}',
            b'{"a":"x\ny"}',  # raw control character in a string
            b'{"a":"\\x"}',
            b'{"a":tru}',
            b'{"a":[1 2]}',
            b'{"a" 1}',
            b'{1:2}',
        ):
            with self.subTest(data=data):
                self.reject(data, "json.invalid_syntax")

    def test_lone_surrogate_escape(self):
        self.reject(b'{"a":"\\ud800"}', "json.invalid_syntax")
        self.reject(b'{"a":"\\udc00x"}', "json.invalid_syntax")
        self.reject(b'{"\\ud800":1}', "json.invalid_syntax")
        self.reject(b'["\\ud800"]', "json.invalid_syntax")  # before root_not_object
        self.reject(b'{"a":"\\ud83d"}', "json.invalid_syntax")  # high without low

    def test_surrogate_pair_is_valid(self):
        self.assertEqual(self.load(b'{"a":"\\ud83d\\ude00"}'), {"a": "\U0001F600"})

    def test_non_finite_number(self):
        for literal in (b"NaN", b"Infinity", b"-Infinity"):
            with self.subTest(literal=literal):
                self.reject(b'{"a":' + literal + b"}", "json.non_finite_number")
                self.reject(b'{"a":[' + literal + b"]}", "json.non_finite_number")

    def test_duplicate_key(self):
        self.reject(b'{"a":1,"a":2}', "json.duplicate_key")
        self.reject(b'{"x":{"a":1,"a":2}}', "json.duplicate_key")
        self.reject(b'{"x":[{"a":1,"a":2}]}', "json.duplicate_key")
        self.reject(b'{"a":1,"\\u0061":2}', "json.duplicate_key")
        self.assertEqual(self.load(b'{"a":{"a":1}}'), {"a": {"a": 1}})

    def test_too_deep(self):
        self.reject(nested(17), "json.too_deep")
        self.reject(nested(18), "json.too_deep")

    def test_number_form(self):
        for lexeme in (b"1e5", b"1E5", b"1.5e3", b"1e-2", b"1e+2", b"-0", b"1.0E0"):
            with self.subTest(lexeme=lexeme):
                self.reject(b'{"a":' + lexeme + b"}", "json.number_form")
        self.reject(b'{"a":[1,[-0]]}', "json.number_form")

    def test_number_range(self):
        for lexeme in (
            b"9007199254740993",
            b"-9007199254740993",
            b"1.23456789012345678",  # 18 significant digits
            b"1000000000000000.0",  # 1e15
            b"-1000000000000000.5",
            b"0.123456789012345678",
            b"1" * 5000,  # beyond the int digit limit of the interpreter
            b"1" * 5000 + b".5",
        ):
            with self.subTest(lexeme=lexeme[:30]):
                self.reject(b'{"a":' + lexeme + b"}", "json.number_range")

    def test_number_range_edges_accepted(self):
        doc = self.load(
            b'{"a":9007199254740992,"b":-9007199254740992,"c":1.2345678901234567,'
            b'"d":999999999999999.5,"e":0.00000000000000000001,"f":1.50000000000000000000}'
        )
        self.assertEqual(doc["a"], 2**53)
        self.assertEqual(doc["b"], -(2**53))
        self.assertEqual(doc["c"].lexeme, "1.2345678901234567")
        self.assertEqual(doc["d"].lexeme, "999999999999999.5")
        self.assertEqual(doc["e"].lexeme, "0.00000000000000000001")
        self.assertEqual(doc["f"].lexeme, "1.5")

    def test_root_not_object(self):
        for data in (b"[]", b"[1]", b"1", b'"s"', b"null", b"true", b"1.5"):
            with self.subTest(data=data):
                self.reject(data, "json.root_not_object")

    def test_every_code_has_a_case(self):
        codes = {
            "json.too_large", "json.invalid_utf8", "json.bom", "json.invalid_syntax",
            "json.non_finite_number", "json.duplicate_key", "json.too_deep",
            "json.number_form", "json.number_range", "json.root_not_object",
        }
        seen = set()
        cases = [
            (b"{}" * 10, 5), (b"\xff", LIMIT), (b"\xef\xbb\xbf{}", LIMIT), (b"{", LIMIT),
            (b'{"a":NaN}', LIMIT), (b'{"a":1,"a":1}', LIMIT), (nested(17), LIMIT),
            (b'{"a":1e1}', LIMIT), (b'{"a":9007199254740993}', LIMIT), (b"[]", LIMIT),
        ]
        for data, limit in cases:
            with self.assertRaises(ReasonError) as ctx:
                jsoncore.load_document(data, limit)
            seen.add(ctx.exception.code)
        self.assertEqual(seen, codes)


class OrderTests(LoadBase):
    def test_too_large_before_utf8(self):
        self.reject(b"\xff" * 10, "json.too_large", limit=5)

    def test_utf8_before_bom(self):
        self.reject(b"\xef\xbb\xbf\xff", "json.invalid_utf8")

    def test_bom_before_syntax(self):
        self.reject(b"\xef\xbb\xbfnot json", "json.bom")
        self.reject(b"\xef\xbb\xbf[", "json.bom")

    def test_syntax_before_non_finite(self):
        self.reject(b'{"a":NaN,', "json.invalid_syntax")

    def test_non_finite_before_duplicate(self):
        self.reject(b'{"a":1,"a":2,"b":NaN}', "json.non_finite_number")

    def test_duplicate_before_number_form(self):
        self.reject(b'{"a":1e5,"b":1,"b":2}', "json.duplicate_key")

    def test_number_form_before_range(self):
        self.reject(b'{"a":9007199254740993,"b":1e5}', "json.number_form")
        self.reject(b'{"a":1e5,"b":9007199254740993}', "json.number_form")

    def test_number_range_before_root(self):
        self.reject(b"[1e5]", "json.number_form")
        self.reject(b"[9007199254740993]", "json.number_range")

    def test_syntax_before_root(self):
        self.reject(b"[1,", "json.invalid_syntax")

    def test_deep_documents_follow_the_same_order(self):
        deep = b'{"a":' + b"[" * 20 + b"]" * 20
        self.reject(deep + b"}", "json.too_deep")
        self.reject(deep, "json.invalid_syntax")
        self.reject(b'{"a":' + b"[" * 20 + b"NaN" + b"]" * 20 + b"}", "json.non_finite_number")
        self.reject(b'{"a":1,"a":' + b"[" * 20 + b"]" * 20 + b"}", "json.duplicate_key")
        self.reject(b'{"a":' + b"[" * 20 + b"1e5" + b"]" * 20 + b"}", "json.too_deep")
        self.reject(b'{"a":' + b"[" * 20 + b'"\\ud800"' + b"]" * 20 + b"}", "json.invalid_syntax")

    def test_deep_non_finite_before_duplicate(self):
        body = b'{"k":' + b"[" * 20 + b"]" * 20 + b',"k":NaN}'
        self.reject(body, "json.non_finite_number")


class DepthTests(LoadBase):
    def test_depth_16_ok(self):
        self.assertIn("a", self.load(nested(16)))

    def test_depth_17_rejected(self):
        self.reject(nested(17), "json.too_deep")

    def test_depth_counts_objects_and_arrays(self):
        self.load(b'{"a":' * 15 + b"1" + b"}" * 15)
        self.reject(b'{"a":' * 17 + b"1" + b"}" * 17, "json.too_deep")

    def test_brackets_in_strings_do_not_count(self):
        self.assertEqual(self.load(b'{"a":"' + b"[" * 100 + b'","b":"{\\"[[["}')["a"], "[" * 100)

    def test_100000_deep_arrays(self):
        count = 100000
        data = b'{"a":' + b"[" * count + b"]" * count + b"}"
        self.reject(data, "json.too_deep", limit=len(data))

    def test_100000_deep_objects(self):
        count = 100000
        data = b'{"a":' * count + b"1" + b"}" * count
        self.reject(data, "json.too_deep", limit=len(data))

    def test_100000_deep_unbalanced(self):
        data = b"[" * 100000
        self.reject(data, "json.invalid_syntax", limit=len(data))


class DeepScannerAgreementTests(unittest.TestCase):
    """The iterative scanner must accept and refuse exactly what the json module does."""

    DOCS = [
        '{}', '[]', '{"a":1}', '[1,2,3]', ' \t\r\n{ "a" : [ 1 , { "b" : null } ] }\n', '"s"',
        '1', '-0', '1.5e3', '-1', 'true', 'false', 'null', 'NaN', 'Infinity', '-Infinity',
        '{"a":"\\u00e9\\n\\"\\\\\\/"}', '{"a":"\U0001F600"}', '[[]]', '[{}]', '{"a":{}}',
        '', ' ', '{', '}', '[', ']', '[1,]', '[,1]', '{"a":1,}', '{,}', '{"a"}', '{"a":}',
        '{"a":1 "b":2}', '[1 2]', '01', '-', '-01', '1.', '.5', '+1', '1e', '1e+', 'tru',
        'nul', 'truee', 'nan', 'infinity', '--1', '"a', 'a"', '"\\x"', '"\\u12"', '"\t"',
        "{'a':1}", '{1:2}', '[1]]', '[[1]', '{"a":1}}', '{"a":1} {"a":1}', '[1,,2]', '"\\ud800"x',
        '{"a":NaN,"a":1}',
    ]

    def test_agreement(self):
        for doc in self.DOCS:
            try:
                json.loads(doc)
                expected_ok = True
            except json.JSONDecodeError:
                expected_ok = False
            try:
                jsoncore._scan_deep(doc, {})
                actual_ok = True
            except ReasonError as err:
                self.assertEqual(err.code, "json.invalid_syntax")
                actual_ok = False
            with self.subTest(doc=doc):
                self.assertEqual(actual_ok, expected_ok)

    def test_flags(self):
        flags = {}
        jsoncore._scan_deep('{"a":NaN,"a":1}', flags)
        self.assertEqual(set(flags), {"json.non_finite_number", "json.duplicate_key"})


class ValueTests(LoadBase):
    def test_types(self):
        doc = self.load(b'{"i":3,"f":3.0,"t":true,"n":null,"s":"x","l":[1,2.5],"o":{}}')
        self.assertIs(type(doc["i"]), int)
        self.assertIsInstance(doc["f"], Num)
        self.assertNotIsInstance(doc["f"], int)
        self.assertIs(doc["t"], True)
        self.assertIsNone(doc["n"])
        self.assertIsInstance(doc["l"][1], Num)

    def test_lexemes(self):
        doc = self.load(b'{"a":1.50,"b":1.0,"c":1.00,"d":-0.0,"e":0.0,"f":10.250,"g":-2.5}')
        got = {k: v.lexeme for k, v in doc.items()}
        self.assertEqual(
            got, {"a": "1.5", "b": "1.0", "c": "1.0", "d": "-0.0", "e": "0.0", "f": "10.25", "g": "-2.5"}
        )

    def test_float_values(self):
        doc = self.load(b'{"a":1.50,"b":-0.0}')
        self.assertEqual(doc["a"], 1.5)
        self.assertEqual(doc["b"], 0.0)

    def test_integer_forms_stay(self):
        doc = self.load(b'{"a":0,"b":-5,"c":1000000}')
        self.assertEqual(doc, {"a": 0, "b": -5, "c": 1000000})

    def test_non_ascii_keys_and_values(self):
        doc = self.load('{"é":"日本語 \U0001F600"}'.encode("utf-8"))
        self.assertEqual(doc, {"é": "日本語 \U0001F600"})


class NumTests(unittest.TestCase):
    def test_construct(self):
        self.assertEqual(Num("1.50").lexeme, "1.5")
        self.assertEqual(Num("1.0").lexeme, "1.0")
        self.assertEqual(Num("-0.0").lexeme, "-0.0")
        self.assertEqual(float(Num("2.25")), 2.25)

    def test_refusals(self):
        with self.assertRaises(ReasonError) as ctx:
            Num("1e5")
        self.assertEqual(ctx.exception.code, "json.number_form")
        with self.assertRaises(ReasonError) as ctx:
            Num("1000000000000000.0")
        self.assertEqual(ctx.exception.code, "json.number_range")
        with self.assertRaises(ValueError):
            Num("1")
        with self.assertRaises(TypeError):
            Num(1.5)

    def test_copy_and_pickle(self):
        value = Num("1.50")
        for clone in (copy.copy(value), copy.deepcopy(value), pickle.loads(pickle.dumps(value))):
            self.assertIsInstance(clone, Num)
            self.assertEqual(clone.lexeme, "1.5")


class CanonicalTests(LoadBase):
    def canon(self, value) -> bytes:
        return jsoncore.canonical_bytes(value)

    def test_whitespace_and_key_order(self):
        doc = self.load(b' {\n "b" : [ 1 , 2 ],\t"a" : {"d":true,"c":null} }\n')
        self.assertEqual(self.canon(doc), b'{"a":{"c":null,"d":true},"b":[1,2]}')

    def test_keys_sorted_by_code_point(self):
        # UTF-16 order would put U+1F600 before U+FFFF; code point order does not.
        doc = {"\U0001F600": 1, "￿": 2, "é": 3, "b": 4, "B": 5, "a": 6}
        self.assertEqual(
            self.canon(doc),
            '{"B":5,"a":6,"b":4,"é":3,"￿":2,"\U0001F600":1}'.encode("utf-8"),
        )

    def test_key_order_equals_utf8_byte_order(self):
        keys = ["\U0001F600", "￿", "é", "b", "B", "a", "ࠀ", "\u007f"]
        by_cp = sorted(keys)
        by_bytes = sorted(keys, key=lambda k: k.encode("utf-8"))
        self.assertEqual(by_cp, by_bytes)
        out = self.canon({k: 0 for k in keys}).decode("utf-8")
        self.assertEqual(out, json.dumps({k: 0 for k in by_cp}, ensure_ascii=False, separators=(",", ":")))

    def test_array_order_kept(self):
        self.assertEqual(self.canon({"a": [3, 1, 2]}), b'{"a":[3,1,2]}')

    def test_escapes(self):
        self.assertEqual(
            self.canon({"a": '"\\\b\f\n\r\t'}), b'{"a":"\\"\\\\\\b\\f\\n\\r\\t"}'
        )
        self.assertEqual(
            self.canon({"a": "\x00\x01\x0b\x1f\x7f/"}),
            b'{"a":"\\u0000\\u0001\\u000b\\u001f\x7f/"}',
        )
        self.assertEqual(self.canon({"a": "\x1f"}), b'{"a":"\\u001f"}')  # lowercase hex

    def test_lowercase_hex_for_all_low_code_points(self):
        for cp in range(0x20):
            out = self.canon({"a": chr(cp)}).decode("ascii")
            if chr(cp) in "\b\f\n\r\t":
                continue
            self.assertEqual(out, '{"a":"\\u%04x"}' % cp)

    def test_non_ascii_is_literal(self):
        out = self.canon({"é": "日本語\U0001F600"})
        self.assertEqual(out, '{"é":"日本語\U0001F600"}'.encode("utf-8"))
        self.assertNotIn(b"\\u", out)

    def test_numbers_by_lexeme(self):
        doc = self.load(b'{"a":1.50,"b":1.0,"c":-0.0,"d":7,"e":-9007199254740992}')
        self.assertEqual(self.canon(doc), b'{"a":1.5,"b":1.0,"c":-0.0,"d":7,"e":-9007199254740992}')

    def test_literals(self):
        self.assertEqual(
            self.canon({"t": True, "f": False, "n": None, "i": 1}), b'{"f":false,"i":1,"n":null,"t":true}'
        )
        self.assertEqual(self.canon({"b": True}), b'{"b":true}')

    def test_empty_containers(self):
        self.assertEqual(self.canon({"a": {}, "b": []}), b'{"a":{},"b":[]}')

    def test_no_bom_no_trailing_newline(self):
        out = self.canon({"a": 1})
        self.assertFalse(out.startswith(b"\xef\xbb\xbf"))
        self.assertFalse(out.endswith(b"\n"))

    def test_round_trip_and_idempotence(self):
        source = (
            b'{ "z": [1, 2.50, {"y": "\\u00e9\\u001f\\n"}], "a": {"k": null, "j": false},\n'
            b' "n": 3.0, "s": "caf\xc3\xa9 \xf0\x9f\x98\x80", "m": -0.0 }'
        )
        first = self.canon(self.load(source))
        again = self.load(first)
        self.assertEqual(again, self.load(source))
        self.assertEqual(self.canon(again), first)
        self.assertIs(type(again["n"]), Num)
        self.assertEqual(again["n"].lexeme, "3.0")

    def test_matches_json_dumps_for_plain_values(self):
        value = {"b": [1, "x", None, True], "a": {"é": "\n \x01"}}
        expected = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(self.canon(value).decode("utf-8"), expected)

    def test_tuple_encodes_as_array(self):
        self.assertEqual(self.canon({"a": (1, 2)}), b'{"a":[1,2]}')

    def test_deep_value_does_not_recurse(self):
        value = []
        for _ in range(100000):
            value = [value]
        out = self.canon(value)
        self.assertEqual(out, b"[" * 100001 + b"]" * 100001)

    def test_refusals(self):
        with self.assertRaises(TypeError):
            self.canon({"a": 1.5})  # a plain float is not a number lexeme
        with self.assertRaises(TypeError):
            self.canon({1: 1})
        with self.assertRaises(TypeError):
            self.canon({"a": b"x"})
        with self.assertRaises(TypeError):
            self.canon({"a": {1, 2}})
        with self.assertRaises(ReasonError) as ctx:
            self.canon({"a": 2**53 + 1})
        self.assertEqual(ctx.exception.code, "json.number_range")
        with self.assertRaises(ReasonError) as ctx:
            self.canon({"a": "\ud800"})
        self.assertEqual(ctx.exception.code, "json.invalid_syntax")

    def test_sha256_hex(self):
        self.assertEqual(jsoncore.sha256_hex(b""), hashlib.sha256(b"").hexdigest())
        self.assertEqual(
            jsoncore.sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        )
        with self.assertRaises(TypeError):
            jsoncore.sha256_hex("abc")


class CheckTextTests(unittest.TestCase):
    def bad(self, text: str, multiline: bool = False):
        with self.assertRaises(ReasonError) as ctx:
            jsoncore.check_text(text, multiline)
        self.assertEqual(ctx.exception.code, "field.control_character")
        return ctx.exception

    def test_plain_text_ok(self):
        for text in ("", "hello world", "héllo 日本語 \U0001F600", "a‍b", "⁠", "tab-free"):
            with self.subTest(text=text):
                self.assertIsNone(jsoncore.check_text(text, False))
                self.assertIsNone(jsoncore.check_text(text, True))

    def test_newline(self):
        self.assertIsNone(jsoncore.check_text("a\nb", True))
        self.bad("a\nb", False)

    def test_other_controls_always_rejected(self):
        for text in ("\x00", "\t", "\r", "\x1b", "\x7f", "\x85", "\x9f", "a\r\nb"):
            with self.subTest(text=text):
                self.bad(text, False)
                self.bad(text, True)

    def test_bidi_and_bom(self):
        for cp in (*range(0x202A, 0x202F), *range(0x2066, 0x206A), 0xFEFF):
            with self.subTest(cp=hex(cp)):
                self.bad(f"a{chr(cp)}b", True)

    def test_neighbours_of_bidi_ranges_ok(self):
        for cp in (0x2029, 0x202F, 0x2065, 0x206A, 0x200E, 0x200F):
            with self.subTest(cp=hex(cp)):
                # U+2065 is unassigned (Cn); the rest are assigned and not listed.
                if cp == 0x2065:
                    self.bad(chr(cp))
                else:
                    self.assertIsNone(jsoncore.check_text(chr(cp), False))

    def test_unassigned_surrogate_private_use(self):
        self.bad("͸")  # unassigned
        self.bad("\U0010FFFF")  # noncharacter
        self.bad("\ud800")  # surrogate
        self.bad("")  # private use
        self.bad("\U000F0000")  # supplementary private use

    def test_reports_index_and_where(self):
        with self.assertRaises(ReasonError) as ctx:
            jsoncore.check_text("ab\x00", False, "/title")
        self.assertEqual(ctx.exception.where, "/title")
        self.assertIn("U+0000", ctx.exception.detail)
        self.assertIn("index 2", ctx.exception.detail)

    def test_non_str(self):
        with self.assertRaises(TypeError):
            jsoncore.check_text(b"x", False)


if __name__ == "__main__":
    unittest.main()
