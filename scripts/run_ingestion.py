"""Refresh the canonical IEX DAM price, weather, and merged datasets."""

import argparse
from pathlib import Path

import pandas as pd

from src.features.calendar_features import add_calendar_features
from src.ingestion.iex_prices import (
    RAW_DIR as PRICE_RAW_DIR,
    clean_prices,
    load_raw_prices,
    save_clean_prices,
)
from src.ingestion.merge import merge_price_weather, save_merged
from src.ingestion.weather import (
    INTERIM_DIR as WEATHER_INTERIM_DIR,
    clean_weather,
    fetch_weather,
    save_clean_weather,
)
from src.utils.project_config import load_project_config

INTERIM_DIR = Path("data/interim")


def discover_price_files(raw_dir: Path = PRICE_RAW_DIR) -> list[Path]:
    supported = {".csv", ".xls", ".xlsx"}
    return sorted(
        path for path in raw_dir.iterdir()
        if path.is_file() and path.suffix.lower() in supported
    ) if raw_dir.exists() else []


def validate_price_frame(df: pd.DataFrame, interval: pd.Timedelta) -> None:
    required = {"timestamp", "price"}
    missing_columns = required.difference(df.columns)
    if missing_columns:
        raise ValueError(f"Price data is missing columns: {sorted(missing_columns)}")
    if df.empty:
        raise ValueError("Price data contains no rows.")
    if df["timestamp"].isna().any():
        raise ValueError("Price data contains invalid timestamps.")
    if df["timestamp"].duplicated().any():
        raise ValueError("Price data contains duplicate timestamps.")
    if not df["timestamp"].is_monotonic_increasing:
        raise ValueError("Price timestamps must be sorted in ascending order.")
    if ((df["timestamp"].dt.minute % 15) != 0).any() or (df["timestamp"].dt.second != 0).any():
        raise ValueError("IEX DAM timestamps must align to 15-minute block starts.")
    gaps = df["timestamp"].diff().dropna()
    if not gaps.eq(interval).all():
        bad = gaps[gaps != interval].head(3).to_dict()
        raise ValueError(
            "Price data must have a continuous 15-minute index after cleaning; "
            f"found non-15-minute gaps: {bad}"
        )
    if df["price"].isna().any():
        examples = df.loc[df["price"].isna(), "timestamp"].head(3).tolist()
        raise ValueError(
            f"Price data still has missing values after cleaning, e.g. {examples}."
        )


def _find_conflicting_price_duplicates(raw: pd.DataFrame) -> list[pd.Timestamp]:
    duplicate_prices = raw.groupby("timestamp")["price"].nunique(dropna=True)
    return duplicate_prices[duplicate_prices > 1].index.tolist()


def _fetch_weather_chunked(start_date: str, end_date: str) -> pd.DataFrame:
    chunks = []
    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date)
    while start <= end:
        stop = min(start + pd.DateOffset(years=1) - pd.Timedelta(days=1), end)
        chunks.append(fetch_weather(start.strftime("%Y-%m-%d"), stop.strftime("%Y-%m-%d")))
        start = stop + pd.Timedelta(days=1)
    return pd.concat(chunks, ignore_index=True)


def _load_weather(price_df: pd.DataFrame, refresh: bool) -> pd.DataFrame:
    weather_path = WEATHER_INTERIM_DIR / "weather_clean.parquet"
    if refresh:
        start = price_df["timestamp"].min().strftime("%Y-%m-%d")
        end = price_df["timestamp"].max().strftime("%Y-%m-%d")
        print(f"Refreshing hourly weather from {start} through {end}.")
        weather = clean_weather(_fetch_weather_chunked(start, end))
        save_clean_weather(weather)
    elif weather_path.exists():
        weather = pd.read_parquet(weather_path)
    else:
        raise FileNotFoundError(
            f"{weather_path} is missing. Run with --refresh-weather to fetch it."
        )

    required = {
        "timestamp", "temperature_c", "humidity_pct", "precipitation_mm",
    }
    missing_columns = required.difference(weather.columns)
    if missing_columns:
        raise ValueError(f"Weather data is missing columns: {sorted(missing_columns)}")
    weather["timestamp"] = pd.to_datetime(weather["timestamp"])
    weather = weather.sort_values("timestamp").reset_index(drop=True)
    if weather.empty or weather["timestamp"].isna().any():
        raise ValueError("Weather data is empty or contains invalid timestamps.")
    if weather["timestamp"].duplicated().any():
        raise ValueError("Weather data contains duplicate timestamps.")
    for column in ("temperature_c", "humidity_pct", "precipitation_mm"):
        if weather[column].isna().any():
            raise ValueError(f"Weather data contains missing values in {column}.")

    first_needed = price_df["timestamp"].min().floor("h")
    last_needed = price_df["timestamp"].max().floor("h")
    if weather["timestamp"].min() > first_needed or weather["timestamp"].max() < last_needed:
        raise ValueError(
            "Weather data does not cover the full price range "
            f"({first_needed} through {last_needed}); refresh it with --refresh-weather."
        )
    return weather


def run_ingestion(refresh_weather: bool = False) -> pd.DataFrame:
    config = load_project_config()
    interval = pd.Timedelta(config["granularity"])
    files = discover_price_files()
    if not files:
        raise FileNotFoundError(
            f"No .csv, .xls, or .xlsx price files found in {PRICE_RAW_DIR}."
        )

    print(f"Loading {len(files)} IEX price files.")
    raw = pd.concat(
        [load_raw_prices(str(path)) for path in files],
        ignore_index=True,
    )
    conflicts = _find_conflicting_price_duplicates(raw)
    if conflicts:
        raise ValueError(
            "Overlapping price files disagree for "
            f"{len(conflicts)} timestamp(s); examples: {conflicts[:3]}"
        )

    prices = clean_prices(raw)
    prices["timestamp"] = pd.to_datetime(prices["timestamp"])
    validate_price_frame(prices, interval)
    save_clean_prices(prices)
    print(
        f"Clean prices: {len(prices):,} blocks, "
        f"{prices['timestamp'].min()} to {prices['timestamp'].max()}."
    )

    price_calendar = add_calendar_features(prices)
    INTERIM_DIR.mkdir(parents=True, exist_ok=True)
    price_calendar.to_parquet(INTERIM_DIR / "iex_prices_with_calendar.parquet", index=False)

    weather = _load_weather(prices, refresh_weather)
    merged = merge_price_weather(price_calendar, weather)
    weather_columns = ["temperature_c", "humidity_pct", "precipitation_mm"]
    missing_weather = merged[weather_columns].isna().any(axis=1)
    if missing_weather.any():
        examples = merged.loc[missing_weather, "timestamp"].head(3).tolist()
        raise ValueError(
            f"Weather alignment left {int(missing_weather.sum())} price blocks unmatched; "
            f"examples: {examples}"
        )

    save_merged(merged)
    print(f"Merged dataset: {len(merged):,} rows saved to data/processed/merged_dataset.parquet.")
    return merged


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh-weather",
        action="store_true",
        help="Fetch matching hourly weather from Open-Meteo (requires internet access).",
    )
    args = parser.parse_args()
    run_ingestion(refresh_weather=args.refresh_weather)


if __name__ == "__main__":
    main()
