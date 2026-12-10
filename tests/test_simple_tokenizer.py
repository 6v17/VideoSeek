"""Tests for the CLIP SimpleTokenizer (BPE) and tokenize() padding contract."""

from __future__ import annotations

import gzip
import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from src.core.tokenizer import (
    SimpleTokenizer,
    get_tokenizer,
    tokenize,
    whitespace_clean,
)

# Synthetic minimal BPE vocab: one header line (skipped) + one merge "a b</w>".
# No trailing newline: split("\n") on a file ending with "\n" would leave an
# empty "" merge (the real 49150-line vocab is sliced past it; ours is not).
# With it, "ab" merges into "ab</w>" (id 512), while "a"/"b" stay split as
# "a</w>" (320) / "b</w>" (321). SOT/EOT land at 513/514.
_TEST_MERGES = "#version: 0.2\na b</w>"


def _write_bpe_vocab(directory: str) -> str:
    path = os.path.join(directory, "bpe_test.txt.gz")
    with gzip.open(path, "wb") as handle:
        handle.write(_TEST_MERGES.encode("utf-8"))
    return path


class SimpleTokenizerTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.bpe_path = _write_bpe_vocab(self._temp.name)
        self.tokenizer = SimpleTokenizer(bpe_path=self.bpe_path)

    def test_byte_encoder_roundtrip(self):
        table = self.tokenizer.byte_encoder
        self.assertEqual(len(table), 256)
        for byte, char in table.items():
            self.assertEqual(self.tokenizer.byte_decoder[char], byte)

    def test_whitespace_clean_collapses_and_strips(self):
        self.assertEqual(whitespace_clean("  a \t\n b  "), "a b")

    def test_get_pairs_adjacent_bigrams(self):
        pairs = self.tokenizer.get_pairs(tuple("abc"))
        self.assertEqual(pairs, {("a", "b"), ("b", "c")})

    def test_bpe_applies_merge_and_caches(self):
        self.assertEqual(self.tokenizer.bpe("ab"), "ab</w>")
        # Second call comes from the cache.
        self.assertEqual(self.tokenizer.bpe("ab"), "ab</w>")
        self.assertIn("ab", self.tokenizer.cache)

    def test_bpe_single_char_appends_end_of_word(self):
        self.assertEqual(self.tokenizer.bpe("z"), "z</w>")

    def test_encode_applies_merge(self):
        # "ab" -> ["ab</w>"] -> merge id 512.
        self.assertEqual(self.tokenizer.encode("ab"), [512])

    def test_encode_unmerged_tokens_split(self):
        self.assertEqual(self.tokenizer.encode("a b"), [320, 321])

    def test_encode_lowercases(self):
        self.assertEqual(self.tokenizer.encode("AB"), [512])

    def test_encode_cleans_html_and_whitespace(self):
        self.assertEqual(self.tokenizer.encode(" A&nbsp;B "), [320, 321])

    def test_encode_mixed_letters_and_punctuation(self):
        tokens = self.tokenizer.encode("ab,ab")
        # "ab" merges twice; "," is its own token between them.
        self.assertEqual(tokens[0], 512)
        self.assertEqual(tokens[-1], 512)
        self.assertEqual(len(tokens), 3)

    def test_missing_vocab_file_falls_back_to_char_level(self):
        tokenizer = SimpleTokenizer(bpe_path=os.path.join(self._temp.name, "missing.gz"))
        # No merges: BPE stops immediately, tokens fall back to chars + </w>.
        self.assertEqual(tokenizer.encode("ab"), [64, 321])

    def test_corrupt_vocab_file_falls_back_to_char_level(self):
        bad_path = os.path.join(self._temp.name, "bad.gz")
        with open(bad_path, "wb") as handle:
            handle.write(b"not gzip at all")
        tokenizer = SimpleTokenizer(bpe_path=bad_path)
        self.assertEqual(tokenizer.encode("ab"), [64, 321])


class TokenizeContractTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.tokenizer = SimpleTokenizer(bpe_path=_write_bpe_vocab(self._temp.name))
        self._patcher = patch("src.core.tokenizer.get_tokenizer", return_value=self.tokenizer)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)

    def test_wraps_with_start_and_end_tokens(self):
        result = tokenize("ab")
        self.assertEqual(result.shape, (1, 77))
        self.assertEqual(int(result[0][0]), 513)  # <|startoftext|>
        self.assertEqual(int(result[0][1]), 512)  # "ab</w>"
        self.assertEqual(int(result[0][2]), 514)  # <|endoftext|>
        self.assertTrue(np.all(result[0][3:] == 0))

    def test_accepts_string_or_list(self):
        single = tokenize("ab")
        multiple = tokenize(["ab", "a b"])
        self.assertEqual(single.shape, (1, 77))
        self.assertEqual(multiple.shape, (2, 77))
        np.testing.assert_array_equal(single[0], multiple[0])

    def test_truncates_to_context_length_and_keeps_eot_last(self):
        long_text = "ab " * 60
        result = tokenize(long_text, context_length=8)
        self.assertEqual(result.shape, (1, 8))
        self.assertEqual(int(result[0][0]), 513)
        self.assertEqual(int(result[0][-1]), 514)

    def test_empty_text_is_sot_eot_only(self):
        result = tokenize("")
        self.assertEqual(int(result[0][0]), 513)
        self.assertEqual(int(result[0][1]), 514)
        self.assertTrue(np.all(result[0][2:] == 0))

    def test_encode_key_error_falls_back_to_sot_eot(self):
        with patch.object(self.tokenizer, "encode", side_effect=KeyError("oov")):
            result = tokenize("ab")
        self.assertEqual(int(result[0][0]), 513)
        self.assertEqual(int(result[0][1]), 514)
        self.assertTrue(np.all(result[0][2:] == 0))


class GetTokenizerSingletonTests(unittest.TestCase):
    def test_returns_same_instance(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        bpe_path = _write_bpe_vocab(temp.name)
        with patch("src.core.tokenizer.default_bpe", return_value=bpe_path):
            import src.core.tokenizer as tokenizer_module

            previous = tokenizer_module._tokenizer
            tokenizer_module._tokenizer = None
            try:
                first = get_tokenizer()
                second = get_tokenizer()
                self.assertIs(first, second)
            finally:
                tokenizer_module._tokenizer = previous


if __name__ == "__main__":
    unittest.main()
