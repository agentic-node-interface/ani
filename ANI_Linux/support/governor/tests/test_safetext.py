#!/usr/bin/env python3
"""Terminal control bytes never reach the console: live stream, saved memory, fixed answers. No Podman, no model.
    python3 ANI_Linux/support/governor/tests/test_safetext.py
"""
import os
import sys
import unittest

sys.dont_write_bytecode = True
GOV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, GOV)
import safetext  # noqa: E402

CLIP = "\x1b]52;c;aGVsbG8=\x07"          # OSC 52: write the clipboard
CLEAR = "\x1b[2J"                        # CSI: clear the screen
TITLE = "\x1b]0;owned\x1b\\"             # OSC 0 ended by ST: window title


class Clean(unittest.TestCase):
    def test_whole_sequences_are_removed(self):
        self.assertEqual(safetext.clean("a" + CLIP + "b" + CLEAR + "c" + TITLE + "d"), "abcd")

    def test_no_control_byte_survives(self):
        dirty = "".join(chr(i) for i in range(0, 0xa0)) + CLIP + CLEAR
        out = safetext.clean(dirty)
        for ch in out:
            self.assertTrue(ch in "\n\t" or 0x20 <= ord(ch) < 0x7f, repr(ch))
        self.assertNotIn("\x1b", out)

    def test_newline_tab_and_ordinary_text_are_kept(self):
        text = "Line one\n\tindented, café, 你好, 100% [ok] ]52;"
        self.assertEqual(safetext.clean(text), text)

    def test_eight_bit_forms(self):
        self.assertEqual(safetext.clean("a\x9b2Jb\x9d52;c;x\x9cc"), "abc")

    def test_split_sequence_loses_its_escape(self):
        # a sequence cut across two streamed pieces cannot be reassembled into a working one
        out = safetext.clean("\x1b") + safetext.clean("[2J")
        self.assertNotIn("\x1b", out)

    def test_empty_and_none(self):
        self.assertEqual(safetext.clean(""), "")
        self.assertIsNone(safetext.clean(None))

    def test_unterminated_osc(self):
        self.assertNotIn("\x1b", safetext.clean("x\x1b]52;c;never ended"))


class MemoryDisplay(unittest.TestCase):
    def test_saved_lines_are_cleaned_when_shown(self):
        import memory
        real = memory.parse
        try:
            memory.parse = lambda line: ("2026-12-13T10:00:00Z", "ANI", "hi" + CLIP + CLEAR)
            self.assertNotIn("\x1b", memory.chat_text("x"))
            memory.parse = lambda line: ("2026-12-13T10:00:00Z", "name", "Sam" + CLEAR)
            self.assertNotIn("\x1b", memory.fact_text("x"))
            self.assertTrue(memory.fact_text("x").startswith("Your name is Sam ("))
            self.assertEqual(memory.Memory.shown("x"), "Your name is Sam")
        finally:
            memory.parse = real


if __name__ == "__main__":
    unittest.main()
