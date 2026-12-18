"""
Day-ahead features: forecast ALL 96 blocks of day D using only information
available at the bid deadline on D-1 (everything up to the end of D-1).

Allowed:  any price at lag >= 96 blocks (same block on earlier days), daily
          stats of D-1 and earlier, calendar of D (known in advance), weather
          of D-1 and earlier.
Not allowed: the latest block before the target, any price from day D, actual
          weather of day D (only a forecast would exist -- see ORACLE_EXTRA).

Targets (relative to the same block yesterday):
    target_delta = price - p_1d          (size of the day-over-day move)
    target_up    = price > p_1d          (does it rise vs yesterday?)
"""

import numpy as np
import pandas as pd

BPD = 96  # blocks per day

CAL = ["block_of_day", "day_of_week", "is_weekend", "is_holiday", "month"]
LAGS = [f"p_{k}d" for k in range(1, 8)] + [
    "p_1d_prev", "p_1d_next", "same_mean_7d", "same_std_7d",
    "dod_chg_1d", "wow_chg_1d", "p_1d_vs_mean7",
]
DAILY = ["y_mean", "y_max", "y_min", "y_std", "y_last", "y_last4_mean",
         "y_temp_mean", "y_temp_max", "y_precip_sum", "w_mean_7d", "y_vs_w_pct"]
FEATURES = CAL + LAGS + DAILY

# Actual weather of the target block. NOT available at bid time (only a forecast
# would be). Used only as an optimistic "perfect weather forecast" ablation.
ORACLE_EXTRA = ["temperature_c", "humidity_pct", "precipitation_mm"]

BASELINES = ["b_same_block_1d", "b_same_block_7d", "b_mean_7d", "b_last_week_change"]

# The exchange price ceiling (Rs/MWh) is a known constant, so flags built from PAST prices are safe.
PRICE_CAP = 10000.0
CAP_FEATURES = ["cap_1d", "cap_2d", "cap_1d_prev", "cap_1d_next", "cap_share_7d",
                "cap_share_14d", "cap_streak", "y_cap_share", "w_cap_share_7d"]


def build_dayahead_features(df: pd.DataFrame) -> pd.DataFrame:
    d = df.sort_values("timestamp").reset_index(drop=True).copy()
    ts = pd.to_datetime(d["timestamp"])
    d["date"] = ts.dt.normalize()
    d["block_of_day"] = ts.dt.hour * 4 + ts.dt.minute // 15

    counts = d.groupby("date").size()
    assert (counts == BPD).all(), "Every day must have exactly 96 blocks (contiguous, no partial days)."
    assert (pd.Series(counts.index).diff().dropna() == pd.Timedelta(days=1)).all(), "Dates must be consecutive."

    d["is_weekend"] = d["is_weekend"].astype(int)
    d["is_holiday"] = d["is_holiday"].astype(int)
    p = d["price"]

    # same block on earlier days: lag >= 96 is always known at the deadline
    for k in range(1, 8):
        d[f"p_{k}d"] = p.shift(BPD * k)
    d["p_1d_prev"] = p.shift(BPD + 1)
    # lag 95 at the LAST block of a day points at 00:00 of the target day itself -> leakage; mask it
    d["p_1d_next"] = p.shift(BPD - 1).where(d["block_of_day"] < BPD - 1)

    same = d[[f"p_{k}d" for k in range(1, 8)]]
    full = same.notna().all(axis=1)
    d["same_mean_7d"] = same.mean(axis=1).where(full)
    d["same_std_7d"] = same.std(axis=1).where(full)
    d["dod_chg_1d"] = d["p_1d"] - d["p_2d"]
    d["wow_chg_1d"] = d["p_1d"] - d["p_7d"]
    d["p_1d_vs_mean7"] = d["p_1d"] - d["same_mean_7d"]

    # cap features: was this block at the ceiling on earlier days? (all lags >= 1 day)
    def flag(x):
        return (x >= PRICE_CAP - 1e-6).astype(float).where(x.notna())
    flags = pd.concat([flag(d[f"p_{k}d"]) for k in range(1, 8)], axis=1)
    ok7 = flags.notna().all(axis=1)
    d["cap_1d"] = flags.iloc[:, 0]
    d["cap_2d"] = flags.iloc[:, 1]
    d["cap_1d_prev"] = flag(d["p_1d_prev"])
    d["cap_1d_next"] = flag(d["p_1d_next"])
    d["cap_share_7d"] = flags.mean(axis=1).where(ok7)
    d["cap_streak"] = flags.fillna(0).cumprod(axis=1).sum(axis=1).where(ok7)   # consecutive capped days, most recent first
    flags14 = pd.concat([flag(p.shift(BPD * k)) for k in range(1, 15)], axis=1)
    d["cap_share_14d"] = flags14.mean(axis=1).where(flags14.notna().all(axis=1))
    d["_capped"] = (p >= PRICE_CAP - 1e-6).astype(float)

    # daily stats; shift(1) so day D carries the stats of day D-1
    g = d.groupby("date")
    daily = pd.DataFrame({
        "y_mean": g["price"].mean(), "y_max": g["price"].max(), "y_min": g["price"].min(),
        "y_std": g["price"].std(), "y_last": g["price"].last(),
        "y_last4_mean": g["price"].apply(lambda s: s.tail(4).mean()),
        "y_temp_mean": g["temperature_c"].mean(), "y_temp_max": g["temperature_c"].max(),
        "y_precip_sum": g["precipitation_mm"].sum(),
        "y_cap_share": g["_capped"].mean(),
    })
    daily["w_mean_7d"] = daily["y_mean"].rolling(7).mean()
    daily["y_vs_w_pct"] = (daily["y_mean"] / daily["w_mean_7d"] - 1) * 100
    daily["w_cap_share_7d"] = daily["y_cap_share"].rolling(7).mean()
    daily = daily.shift(1)
    d = d.merge(daily, left_on="date", right_index=True, how="left")

    # reference for the uncapped-price regressor: mean of the NON-capped same-block prices of the last
    # 7 days (falls back to yesterday's daily mean if all 7 were capped). Uses only past data.
    unc = same.where(same < PRICE_CAP - 1e-6)
    d["ref_uncapped"] = unc.mean(axis=1).fillna(d["y_mean"])

    # targets (the price of this block is what we forecast)
    d["target_price"] = d["price"]
    d["target_delta"] = d["price"] - d["p_1d"]
    d["target_up"] = (d["price"] > d["p_1d"]).astype(int)

    # day-ahead-valid baselines (predict the price of this block)
    d["b_same_block_1d"] = d["p_1d"]
    d["b_same_block_7d"] = d["p_7d"]
    d["b_mean_7d"] = d["same_mean_7d"]
    d["b_last_week_change"] = d["p_1d"] + (d["p_7d"] - p.shift(BPD * 8))   # repeat last week's day-over-day move
    return d


def check_no_leakage(df: pd.DataFrame, features: list, trials: int = 4, seed: int = 0) -> None:
    """
    Corrupt every price from day D onward and rebuild: the features of day D must
    not change. If any feature peeked at day D (or the future), this fails.
    """
    rng = np.random.default_rng(seed)
    base = build_dayahead_features(df)
    days = sorted(base["date"].unique())
    for _ in range(trials):
        D = days[int(rng.integers(10, len(days) - 1))]
        alt = df.copy()
        mask = pd.to_datetime(alt["timestamp"]) >= D
        alt.loc[mask, "price"] = rng.uniform(500, 9000, int(mask.sum()))
        new = build_dayahead_features(alt)
        a = base[base["date"] == D][features].reset_index(drop=True)
        b = new[new["date"] == D][features].reset_index(drop=True)
        pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-9)
    print(f"Leakage check passed ({trials} random days): features never use prices from the target day.")