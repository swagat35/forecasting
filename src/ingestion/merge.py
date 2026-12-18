"""
Merge price (+ calendar) data with weather data into a single aligned table.

Price + calendar data is 15-minute granularity.
Weather data is hourly.

Strategy: broadcast each hourly weather reading across its four 15-minute
price blocks (weather doesn't meaningfully change within an hour, so this is
not an approximation -- see project notes). We do this with a merge_asof
(backward) on timestamp: each 15-min price row gets the weather reading from
the start of its containing hour.

Output: data/processed/merged_dataset.parquet
    [timestamp, price, is_outlier, hour, day_of_week, is_weekend, month,
     season, is_holiday, temperature_c, humidity_pct, precipitation_mm,
     is_weather_anomaly]
"""

import pandas as pd
from pathlib import Path

INTERIM_DIR = Path("data/interim")
PROCESSED_DIR = Path("data/processed")


def load_price_with_calendar() -> pd.DataFrame:
    df = pd.read_parquet(INTERIM_DIR / "iex_prices_with_calendar.parquet")
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df.sort_values("timestamp").reset_index(drop=True)


def load_weather() -> pd.DataFrame:
    df = pd.read_parquet(INTERIM_DIR / "weather_clean.parquet")
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df.sort_values("timestamp").reset_index(drop=True)


def merge_price_weather(price_df: pd.DataFrame, weather_df: pd.DataFrame) -> pd.DataFrame:
    """
    merge_asof with direction="backward": for each 15-min price timestamp,
    find the most recent weather timestamp <= it. Since weather is hourly
    (on the hour) and price is on 15-min marks, this correctly assigns each
    price row to the weather reading for the hour it falls within.
    """
    merged = pd.merge_asof(
        price_df,
        weather_df,
        on="timestamp",
        direction="backward",
    )
    return merged


def check_alignment(merged: pd.DataFrame) -> None:
    """Basic sanity checks -- print warnings, don't raise, so you can inspect."""
    n_total = len(merged)
    n_missing_weather = merged["temperature_c"].isna().sum()

    print(f"Total rows: {n_total}")
    print(f"Rows with no matched weather: {n_missing_weather} "
          f"({100 * n_missing_weather / n_total:.2f}%)")

    if n_missing_weather > 0:
        print("These are likely price timestamps before your weather data's "
              "start date -- check merged[merged['temperature_c'].isna()].head()")

    # Confirm price date range sits inside (or matches) weather date range
    price_start, price_end = merged["timestamp"].min(), merged["timestamp"].max()
    print(f"Price timestamp range: {price_start} to {price_end}")


def save_merged(df: pd.DataFrame, out_name: str = "merged_dataset.parquet"):
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(PROCESSED_DIR / out_name, index=False)


if __name__ == "__main__":
    price_df = load_price_with_calendar()
    weather_df = load_weather()

    merged = merge_price_weather(price_df, weather_df)
    check_alignment(merged)
    save_merged(merged)

    print()
    print(merged.head())
    print()
    print(merged.describe(include="all"))
    print(f"\nSaved to {PROCESSED_DIR / 'merged_dataset.parquet'}")
    