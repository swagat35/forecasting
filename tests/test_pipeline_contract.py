import unittest

import pandas as pd

from scripts.run_ingestion import (
    _find_conflicting_price_duplicates,
    validate_price_frame,
)
from src.agent.dayahead_tools import (
    _attach_prior_day_auction,
    _prior_day_volume_summary,
    _rolling_error_intervals,
)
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
            {
                "date": start + pd.Timedelta(days=day),
                "block": block,
                "error": float(day),
                "predicted_price": 5000.0,
                "actual_price": 5000.0 + day,
            }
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
        self.assertEqual(metadata["measured_coverage_blocks"], 20)
        self.assertIsNotNone(metadata["measured_coverage_pct"])
        self.assertLess(intervals[0][0], intervals[0][1])
        self.assertLess(intervals[0][1], 10000.0)

    def test_prior_day_volume_summary_uses_aggregate_bid_totals(self):
        day = pd.DataFrame({
            "buy_1d": [1000.0] + [100.0] * 95,
            "sell_1d": [10.0] + [100.0] * 95,
            "mcv_1d": [100.0] + [90.0] * 95,
        })

        summary = _prior_day_volume_summary(day)

        self.assertEqual(summary["bid_ratio"], 1.10)
        self.assertEqual(summary["uncleared_share"], 0.18)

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

    def test_prior_auction_join_uses_only_the_matching_block_from_d_minus_one(self):
        target = pd.Timestamp("2026-12-19")
        prior = target - pd.Timedelta(days=1)
        frame = pd.DataFrame({
            "date": [prior, prior, target, target],
            "block_of_day": [0, 52, 0, 52],
            "price": [1000.0, 10000.0, 9000.0, 8000.0],
            "purchase_bid_mw": [1100.0, 2200.0, 9900.0, 8800.0],
            "sell_bid_mw": [1200.0, 2300.0, 9901.0, 8801.0],
            "mcv_mw": [900.0, 1800.0, 7000.0, 6000.0],
            "final_scheduled_volume_mw": [890.0, 1750.0, 6900.0, 5900.0],
        })
        target_rows = frame[frame["date"] == target].copy()

        joined = _attach_prior_day_auction(target_rows, frame, target)

        self.assertEqual(joined["prior_day_mcp"].tolist(), [1000.0, 10000.0])
        self.assertEqual(joined["prior_day_purchase_bid_mw"].tolist(), [1100.0, 2200.0])
        self.assertEqual(joined["prior_day_sell_bid_mw"].tolist(), [1200.0, 2300.0])
        self.assertEqual(joined["prior_day_mcv_mw"].tolist(), [900.0, 1800.0])
        self.assertEqual(joined["prior_day_scheduled_volume_mw"].tolist(), [890.0, 1750.0])

    def test_prior_auction_fields_are_null_when_missing_in_source(self):
        target = pd.Timestamp("2026-12-19")
        frame = pd.DataFrame({
            "date": [target - pd.Timedelta(days=1), target],
            "block_of_day": [0, 0],
            "price": [1000.0, 2000.0],
        })

        joined = _attach_prior_day_auction(frame[frame["date"] == target], frame, target)

        self.assertTrue(pd.isna(joined["prior_day_purchase_bid_mw"].iloc[0]))
        self.assertTrue(pd.isna(joined["prior_day_scheduled_volume_mw"].iloc[0]))


if __name__ == "__main__":
    unittest.main()
