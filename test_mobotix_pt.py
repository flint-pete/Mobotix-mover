"""Unit tests for the compass->preset direction math in mobotix_pt.calculate_pt.

Cases are taken directly from Bhupendra Raut's original test_calculate_pt.py in
the mobotix-scan plugin, so we verify our extracted copy matches his behavior.
Run: python3 test_mobotix_pt.py
"""

import unittest

from mobotix_pt import calculate_pt


class TestCalculatePt(unittest.TestCase):
    def test_case_1(self):
        self.assertEqual(calculate_pt(28, "SES,NEG"), [21, 16])

    def test_case_2(self):
        self.assertEqual(
            calculate_pt(18, "wh,SEG,ES,neb,NG,NES,eg"),
            [26, 16, 9, 7, 4, 5, 12],
        )

    def test_case_3(self):
        self.assertEqual(
            calculate_pt(20, "SWS, EG, neh, NS, NWG, wb,eH,nEG"),
            [21, 12, 6, 1, 32, 27, 10, 8],
        )

    def test_case_4(self):
        self.assertEqual(
            calculate_pt(
                22,
                "NEH,NEB,NEG,EH,EB,EG,SEH,SEB,SEG,SH,SB,SG,SWH,SWB,SWG",
            ),
            [10, 11, 12, 14, 15, 16, 18, 19, 20, 22, 23, 24, 26, 27, 28],
        )

    def test_invalid_direction(self):
        with self.assertRaises(ValueError):
            calculate_pt("GFH", "1")


if __name__ == "__main__":
    unittest.main()
