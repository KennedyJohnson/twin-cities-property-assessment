"""Live coverage scores each month's snapshot against sales from the following month."""
import tempfile
import unittest
from pathlib import Path

import pandas as pd

import live_coverage as lc


class LiveCoverageTest(unittest.TestCase):
    def test_scores_next_month_sales_not_same_month(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, old_min = lc.TRACKING, lc.MIN_SALES
            lc.TRACKING, lc.MIN_SALES = Path(tmp), 1
            try:
                snap = pd.DataFrame([
                    {"PID": 1, "est_now": 100, "low_now": 80, "high_now": 120, "low50_now": 90, "high50_now": 110, "built": "2026-11-03"},
                    {"PID": 2, "est_now": 100, "low_now": 80, "high_now": 120, "low50_now": 90, "high50_now": 110, "built": "2026-11-03"},
                ])
                snap.to_csv(Path(tmp) / "estimates_2026-11.csv.gz", index=False)
                sales = pd.DataFrame({
                    "PID": [1, 1, 2],
                    "SALE_DATE": pd.to_datetime(["2026-11-15", "2026-12-15", "2026-12-20"]),
                    "SALE_PRICE": [999, 105, 130],
                })
                out = lc.report(sales)
                self.assertEqual(len(out), 1)
                self.assertEqual(out[0]["month"], "2026-11")
                self.assertEqual(out[0]["sales"], 2)
                self.assertAlmostEqual(out[0]["range90_coverage"], 0.5)
            finally:
                lc.TRACKING, lc.MIN_SALES = old, old_min


if __name__ == "__main__":
    unittest.main()
