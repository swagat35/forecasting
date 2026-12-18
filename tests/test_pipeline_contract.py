import unittest

import pandas as pd

from scripts.run_ingestion import (
    _find_conflicting_price_duplicates,
    validate_price_frame,
)
from src.agent.dayahead_tools import _rolling_error_intervals
from src.features.build_features import add_targets
from src.utils.project_config import load_project_config


class ProjectContractTests(unittest.TestCase):
    def test_config_matches_iex_dam_cadence(self):
        config = load_project_config()

        self.assertEqual(config["granularity"], "15min")
        self.assertEqual(config["forecast"]["day_ahead"]["blocks_per_day"], 96)

    def test_price_frame_requires_contiguous_aligned_blocks(self):
        timestamps = pd.date_range("2026-01-01", periods=4, freq="15min")
        prices = pd.DataFrame({"timestamp": timestamps, "price": [1.0, 2.0, 3.0, 4.0]})

        validate_price_frame(prices, pd.Timedelta(minutes=15))

        with self.assertRaisesRegex(ValueError, "continuous 15-minute index"):
            validate_price_frame(prices.drop(index=2).reset_index(drop=True), pd.Timedelta(minutes=15))

    def test_conflicting_overlap_is_not_silently_deduplicated(self):
        duplicate_rows = pd.DataFrame({
            "timestamp": pd.to_datetime(["2026-01-01", "2026-01-01"]),
            "price": [100.0, 101.0],
        })

        self.assertEqual(
            _find_conflicting_price_duplicates(duplicate_rows),
            [pd.Timestamp("2026-01-01")],
        )

    def test_unavailable_last_target_has_no_direction_label(self):
        targets = add_targets(pd.DataFrame({"price": [100.0, 101.0, 99.0]}))

        self.assertEqual(targets["target_direction"].iloc[0], 1)
        self.assertEqual(targets["target_direction"].iloc[1], 0)
        self.assertTrue(pd.isna(targets["target_direction"].iloc[-1]))

    def test_intervals_use_only_prior_calibration_days(self):
        start = pd.Timestamp("2026-01-01")
        rows = [
            {"date": start + pd.Timedelta(days=day), "block": block, "error": float(day)}
            for day in range(40)
            for block in (0, 1)
        ]
        rows.append({
            "date": start + pd.Timedelta(days=40),
            "block": 0,
            "error": 10000.0,
        })

        intervals, metadata = _rolling_error_intervals(
            pd.DataFrame(rows),
            start + pd.Timedelta(days=40),
        )

        self.assertEqual(metadata["calibration_days"], 40)
        self.assertEqual(metadata["calibrated_through"], "2026-02-09")
        self.assertLess(intervals[0][0], intervals[0][1])
        self.assertLess(intervals[0][1], 10000.0)

    def test_intervals_are_omitted_without_enough_calibration_history(self):
        history = pd.DataFrame({
            "date": pd.date_range("2026-01-01", periods=29),
            "block": [0] * 29,
            "error": [0.0] * 29,
        })

        intervals, metadata = _rolling_error_intervals(
            history,
            pd.Timestamp("2026-01-30"),
        )

        self.assertEqual(intervals, {})
        self.assertFalse(metadata["available"])


if __name__ == "__main__":
    unittest.main()
