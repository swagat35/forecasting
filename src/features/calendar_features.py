"""
Calendar and seasonality features -- derived purely from the price data's own
timestamp column. No external data needed, so this can run the moment the
cleaned price series exists.

Adds: hour, day_of_week, is_weekend, month, is_holiday, season.
"""

import pandas as pd

try:
    import holidays
    _IN_HOLIDAYS = holidays.India()
except ImportError:
    _IN_HOLIDAYS = None  # falls back gracefully; is_holiday will be all False


def _season_from_month(month: int) -> str:
    """Rough Indian seasonal buckets -- adjust to your region if needed."""
    if month in (12, 1, 2):
        return "winter"
    elif month in (3, 4, 5):
        return "summer"
    elif month in (6, 7, 8, 9):
        return "monsoon"
    else:  # 10, 11
        return "post_monsoon"


def add_calendar_features(df: pd.DataFrame, timestamp_col: str = "timestamp") -> pd.DataFrame:
    """
    df must contain a datetime column named `timestamp_col`.
    Returns a copy with calendar feature columns added.
    """
    out = df.copy()
    ts = pd.to_datetime(out[timestamp_col])

    out["hour"] = ts.dt.hour
    out["day_of_week"] = ts.dt.dayofweek          # 0 = Monday
    out["is_weekend"] = out["day_of_week"].isin([5, 6])
    out["month"] = ts.dt.month
    out["season"] = out["month"].apply(_season_from_month)

    if _IN_HOLIDAYS is not None:
        out["is_holiday"] = ts.dt.date.map(lambda d: d in _IN_HOLIDAYS)
    else:
        out["is_holiday"] = False

    return out


if __name__ == "__main__":
    from pathlib import Path

    INTERIM_DIR = Path("data/interim")
    df = pd.read_parquet(INTERIM_DIR / "iex_prices_clean.parquet")
    df = add_calendar_features(df)
    df.to_parquet(INTERIM_DIR / "iex_prices_with_calendar.parquet", index=False)

    print(df.head())
    print(df[["hour", "day_of_week", "is_weekend", "month", "season", "is_holiday"]].describe(include="all"))
    print(f"Holiday rows: {df['is_holiday'].sum()}")