"""
Single entrypoint: turns the merged [price + calendar + weather] table into a
model-ready feature table.

Input:  data/processed/merged_dataset.parquet
Output: data/processed/features_dataset.parquet

Adds:
- Price lag features (T-1, T-2, T-24h, T-48h)
- Rolling price mean/volatility (24h window)
- Day-over-day price change
- Weather rate-of-change (hourly-level, not 15-min -- see project notes)
- Encodes `season` as a category for LightGBM
- Target columns for the trader agent: next-step price and direction (rise/fall)
"""

import pandas as pd
from pathlib import Path

PROCESSED_DIR = Path("data/processed")

BLOCKS_PER_DAY = 96  # 15-minute blocks in a day


def add_price_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.sort_values("timestamp").reset_index(drop=True)

    out["price_lag_1"] = out["price"].shift(1)
    out["price_lag_2"] = out["price"].shift(2)
    out["price_lag_24h"] = out["price"].shift(BLOCKS_PER_DAY)
    out["price_lag_48h"] = out["price"].shift(2 * BLOCKS_PER_DAY)

    out["price_roll_mean_24h"] = out["price"].rolling(BLOCKS_PER_DAY).mean()
    out["price_roll_std_24h"] = out["price"].rolling(BLOCKS_PER_DAY).std()

    out["price_change_1"] = out["price"].diff(1)
    out["price_change_24h"] = out["price"].diff(BLOCKS_PER_DAY)

    return out


def add_weather_change_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Weather is hourly-resolution broadcast across 15-min blocks, so a 15-min
    delta would mostly be zero by construction (see project notes). Instead,
    compute the hourly-level change and forward-fill it across each hour's
    four blocks.
    """
    out = df.copy()

    # One row per hour (first block of each hour), compute hourly delta there
    hourly = out[out["timestamp"].dt.minute == 0].copy()
    hourly["temp_change_1h"] = hourly["temperature_c"].diff(1)

    out = out.merge(
        hourly[["timestamp", "temp_change_1h"]],
        on="timestamp",
        how="left",
    )
    out["temp_change_1h"] = out["temp_change_1h"].ffill()

    return out


def encode_calendar(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["season"] = out["season"].astype("category")
    out["is_weekend"] = out["is_weekend"].astype(int)
    out["is_holiday"] = out["is_holiday"].astype(int)
    out["is_outlier"] = out["is_outlier"].astype(int)
    return out


def add_targets(df: pd.DataFrame, horizon: int = 1) -> pd.DataFrame:
    """
    Targets for the forecasting models and trader agent:
    - target_price: the price `horizon` steps ahead (what the models predict)
    - target_direction: 1 if price rises, 0 if it falls or stays flat
    """
    out = df.copy()
    out["target_price"] = out["price"].shift(-horizon)
    out["target_direction"] = (
        (out["target_price"] > out["price"])
        .where(out["target_price"].notna())
        .astype("Int8")
    )
    return out


def build_features(df: pd.DataFrame, horizon: int = 1) -> pd.DataFrame:
    out = add_price_features(df)
    out = add_weather_change_features(out)
    out = encode_calendar(out)
    out = add_targets(out, horizon=horizon)
    return out


if __name__ == "__main__":
    df = pd.read_parquet(PROCESSED_DIR / "merged_dataset.parquet")
    df["timestamp"] = pd.to_datetime(df["timestamp"])

    features = build_features(df, horizon=1)

    out_path = PROCESSED_DIR / "features_dataset.parquet"
    features.to_parquet(out_path, index=False)

    print("Shape:", features.shape)
    print("Columns:", features.columns.tolist())
    print()
    print("NaN counts (expected at the start/end of the series due to lags/targets):")
    print(features.isna().sum())
    print()
    print("Target direction balance:")
    print(features["target_direction"].value_counts(normalize=True))
    print()
    print(f"Saved to {out_path}")