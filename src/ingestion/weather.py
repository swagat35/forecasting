"""
Fetch and clean historical weather data via the Open-Meteo Archive API
(free, no API key needed): https://open-meteo.com/en/docs/historical-weather-api

You must pick ONE representative lat/lon for your price data's region. IEX DAM
is a national clearing price, so no single city is "correct" -- pick a major
demand center (e.g. Delhi, Mumbai) and treat it as a proxy, noting this
assumption in your writeup.

Output: a clean, hourly dataframe with columns
[timestamp, temperature_c, humidity_pct, precipitation_mm, is_weather_anomaly]
"""

import requests
import pandas as pd
from pathlib import Path

RAW_DIR = Path("data/raw/weather")
INTERIM_DIR = Path("data/interim")

OPEN_METEO_URL = "https://archive-api.open-meteo.com/v1/archive"

# Example: Delhi. Change to whatever region you decide represents your price data.
DEFAULT_LAT = 28.6139
DEFAULT_LON = 77.2090


def fetch_weather(
    start_date: str,
    end_date: str,
    lat: float = DEFAULT_LAT,
    lon: float = DEFAULT_LON,
) -> pd.DataFrame:
    """
    Pull hourly weather for [start_date, end_date] (YYYY-MM-DD strings).
    Saves the raw JSON response to data/raw/weather/ and returns a dataframe.
    """
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start_date,
        "end_date": end_date,
        "hourly": "temperature_2m,relative_humidity_2m,precipitation",
        "timezone": "auto",
    }
    resp = requests.get(OPEN_METEO_URL, params=params, timeout=60)
    resp.raise_for_status()
    data = resp.json()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    raw_out = RAW_DIR / f"weather_raw_{start_date}_to_{end_date}.json"
    raw_out.write_text(resp.text)

    hourly = data["hourly"]
    df = pd.DataFrame({
        "timestamp": pd.to_datetime(hourly["time"]),
        "temperature_c": hourly["temperature_2m"],
        "humidity_pct": hourly["relative_humidity_2m"],
        "precipitation_mm": hourly["precipitation"],
    })
    return df


def clean_weather(df: pd.DataFrame) -> pd.DataFrame:
    df = df.drop_duplicates(subset="timestamp").sort_values("timestamp")

    full_range = pd.date_range(df["timestamp"].min(), df["timestamp"].max(), freq="h")
    df = df.set_index("timestamp").reindex(full_range)
    df.index.name = "timestamp"

    for col in ["temperature_c", "humidity_pct", "precipitation_mm"]:
        df[col] = df[col].interpolate(limit=6)

    # Flag anomalies relative to a 30-day rolling window (per column)
    roll_mean = df["temperature_c"].rolling(24 * 30, min_periods=24).mean()
    roll_std = df["temperature_c"].rolling(24 * 30, min_periods=24).std()
    df["is_weather_anomaly"] = (df["temperature_c"] - roll_mean).abs() > 3 * roll_std

    return df.reset_index()


def save_clean_weather(df: pd.DataFrame, out_name: str = "weather_clean.parquet"):
    INTERIM_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(INTERIM_DIR / out_name, index=False)


if __name__ == "__main__":
   def fetch_weather_chunked(start_date: str, end_date: str, **kw) -> pd.DataFrame:
    """Fetch in <= 1-year chunks so long histories don't hit API request limits."""
    chunks = []
    start, end = pd.Timestamp(start_date), pd.Timestamp(end_date)
    while start <= end:
        stop = min(start + pd.DateOffset(years=1) - pd.Timedelta(days=1), end)
        print(f"Fetching weather {start:%Y-%m-%d} -> {stop:%Y-%m-%d}")
        chunks.append(fetch_weather(f"{start:%Y-%m-%d}", f"{stop:%Y-%m-%d}", **kw))
        start = stop + pd.Timedelta(days=1)
    return pd.concat(chunks, ignore_index=True)


if __name__ == "__main__":
    # Date range comes from the cleaned price data, so weather always matches it.
    prices = pd.read_parquet(INTERIM_DIR / "iex_prices_clean.parquet", columns=["timestamp"])
    start = pd.to_datetime(prices["timestamp"]).min().strftime("%Y-%m-%d")
    end = pd.to_datetime(prices["timestamp"]).max().strftime("%Y-%m-%d")

    raw = fetch_weather_chunked(start, end)
    cleaned = clean_weather(raw)
    save_clean_weather(cleaned)

    print(cleaned.describe())
    print(f"Rows: {len(cleaned)}")
    print(f"Date range: {cleaned['timestamp'].min()} to {cleaned['timestamp'].max()}")
    print(f"Missing after interpolation: {cleaned.isna().sum().sum()}")