"""
Bid-volume features for the day-ahead model.

Price is where supply and demand meet: it hits the ceiling when buyers want more than
sellers offer. The exchange publishes, per block, the total purchase bids, sell bids and the
cleared volume (MCV). Those are only known AFTER that day's auction, so for forecasting day D
we may use them only from day D-1 and earlier (lag >= 96 blocks), exactly like prices.

  ratio  = purchase bids / sell bids      (>1: buyers outnumber offered supply)
  unmet  = 1 - MCV / purchase bids        (share of demand that did not clear)

Requires the merged dataset to contain purchase_bid_mw, sell_bid_mw, mcv_mw
(re-run the ingestion after the iex_prices.py change).
"""

import numpy as np
import pandas as pd

from src.features.dayahead_features import BPD, build_dayahead_features

VOL_COLS = ["purchase_bid_mw", "sell_bid_mw", "mcv_mw"]
VOL_FEATURES = [
    "ratio_1d", "ratio_2d", "ratio_7d_mean", "ratio_1d_vs_7d",
    "unmet_1d", "unmet_7d_mean",
    "buy_1d", "sell_1d", "mcv_1d", "buy_7d_mean", "sell_7d_mean",
    "y_ratio_mean", "y_unmet_mean", "w_ratio_7d",
]


def add_volume_features(d: pd.DataFrame) -> pd.DataFrame:
    """d is the output of build_dayahead_features (sorted, contiguous, has `date`)."""
    out = d.reset_index(drop=True).copy()
    buy, sell, mcv = out["purchase_bid_mw"], out["sell_bid_mw"], out["mcv_mw"]
    ratio = buy / sell.where(sell > 0)
    unmet = 1 - mcv / buy.where(buy > 0)

    def lags(s, ks):
        return pd.concat([s.shift(BPD * k) for k in ks], axis=1)

    for k in (1, 2):
        out[f"ratio_{k}d"] = ratio.shift(BPD * k)
    r7 = lags(ratio, range(1, 8))
    out["ratio_7d_mean"] = r7.mean(axis=1).where(r7.notna().all(axis=1))
    out["ratio_1d_vs_7d"] = out["ratio_1d"] - out["ratio_7d_mean"]

    out["unmet_1d"] = unmet.shift(BPD)
    u7 = lags(unmet, range(1, 8))
    out["unmet_7d_mean"] = u7.mean(axis=1).where(u7.notna().all(axis=1))

    out["buy_1d"], out["sell_1d"], out["mcv_1d"] = buy.shift(BPD), sell.shift(BPD), mcv.shift(BPD)
    b7, s7 = lags(buy, range(1, 8)), lags(sell, range(1, 8))
    out["buy_7d_mean"] = b7.mean(axis=1).where(b7.notna().all(axis=1))
    out["sell_7d_mean"] = s7.mean(axis=1).where(s7.notna().all(axis=1))

    # yesterday's daily averages (day D carries day D-1)
    tmp = pd.DataFrame({"date": out["date"], "r": ratio, "u": unmet}).groupby("date").mean()
    tmp.columns = ["y_ratio_mean", "y_unmet_mean"]
    tmp["w_ratio_7d"] = tmp["y_ratio_mean"].rolling(7).mean()
    tmp = tmp.shift(1)
    return out.merge(tmp, left_on="date", right_index=True, how="left")


def build_with_volume(df: pd.DataFrame) -> pd.DataFrame:
    return add_volume_features(build_dayahead_features(df))


def check_no_leakage_volume(df: pd.DataFrame, features: list, trials: int = 4, seed: int = 0) -> None:
    """Corrupt prices AND bid volumes from day D onward; day D's features must not change."""
    rng = np.random.default_rng(seed)
    base = build_with_volume(df)
    days = sorted(base["date"].unique())
    for _ in range(trials):
        D = days[int(rng.integers(10, len(days) - 1))]
        alt = df.copy()
        mask = pd.to_datetime(alt["timestamp"]) >= D
        m = int(mask.sum())
        alt.loc[mask, "price"] = rng.uniform(500, 9000, m)
        for c in VOL_COLS:
            alt.loc[mask, c] = rng.uniform(1000, 9000, m)
        new = build_with_volume(alt)
        a = base[base["date"] == D][features].reset_index(drop=True)
        b = new[new["date"] == D][features].reset_index(drop=True)
        pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-9)
    print(f"Leakage check (prices + bid volumes) passed on {trials} random days.")