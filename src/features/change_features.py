"""
Change-based features for predicting the NEXT price move (rise/fall and size).

Why: the level target hides the signal. Price changes repeat day to day
(morning ramp, evening drop), so the most useful inputs are past CHANGES at the
same block of the day, plus short-term trend. All features use only data known
at time t (no look-ahead): the target is the move from t to t+1, so "the same
move yesterday" is price[t-95] - price[t-96].
"""

import pandas as pd

BLOCKS_PER_DAY = 96

NEW_FEATURES = [
    "block_of_day",
    "chg_lag_1", "chg_lag_2", "chg_lag_3",
    "chg_mean_1h", "chg_mean_4h",
    "chg_next_1d", "chg_next_2d", "chg_next_7d_ago", "chg_next_mean_7d",
    "dev_from_24h_mean_pct", "dev_from_1d_ago_pct",
]


def add_change_features(df: pd.DataFrame) -> pd.DataFrame:
    """df must be sorted, contiguous, and have `timestamp` and `price`."""
    out = df.sort_values("timestamp").reset_index(drop=True)
    p = out["price"]
    d1 = p.diff(1)                                   # current 15-min change (= price_change_1)

    # earlier 15-min changes
    for j in (1, 2, 3):
        out[f"chg_lag_{j}"] = d1.shift(j)

    # short-term trend
    out["chg_mean_1h"] = d1.rolling(4).mean()
    out["chg_mean_4h"] = d1.rolling(16).mean()

    # the move from t to t+1 at the SAME block on previous days (already observed)
    same = {k: p.shift(BLOCKS_PER_DAY * k - 1) - p.shift(BLOCKS_PER_DAY * k) for k in range(1, 8)}
    out["chg_next_1d"] = same[1]
    out["chg_next_2d"] = same[2]
    out["chg_next_7d_ago"] = same[7]
    week = pd.concat(list(same.values()), axis=1)
    out["chg_next_mean_7d"] = week.mean(axis=1).where(week.notna().all(axis=1))

    # mean reversion
    roll_mean = p.rolling(BLOCKS_PER_DAY).mean()
    out["dev_from_24h_mean_pct"] = (p - roll_mean) / roll_mean * 100
    out["dev_from_1d_ago_pct"] = (p - p.shift(BLOCKS_PER_DAY)) / p.shift(BLOCKS_PER_DAY) * 100

    # position within the day (0..95): repeated daily patterns are block-specific
    ts = pd.to_datetime(out["timestamp"])
    out["block_of_day"] = ts.dt.hour * 4 + ts.dt.minute // 15

    return out