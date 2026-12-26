"""
Fetch and clean historical IEX DAM price data.

Handles IEX "Market Snapshot" exports (.xlsx or .csv), which look like:

    Market Snapshot
    Date: 02-12-2026
    (blank row)
    Date | Hour | Time Block | Purchase Bid (MW) | Sell Bid (MW) | MCV (MW) |
    Final Scheduled Volume (MW) | MCP (Rs/MWh) *
    02-12-2026 | 1 | 00:00 - 00:15 | ... | 3320.41
    ...

i.e. a few metadata/title rows before the real header, 15-minute "Time Block"
rows, and the target column MCP (Rs/MWh). Each file is typically ONE day
(96 rows); multiple daily files must be concatenated to build real history.

Output: a clean, 15-minute-resampled dataframe with columns [timestamp, price].
"""

import glob
import pandas as pd
from pathlib import Path

RAW_DIR = Path("data/raw/iex_prices")
INTERIM_DIR = Path("data/interim")

# Header row index (0-based) where the real column names live.
# IEX market-snapshot exports have a "Market Snapshot" title row and a
# "Date: dd-mm-yyyy" row before the real header — adjust if your export differs.
HEADER_ROW = 4


def _load_single_file(file_path: str) -> pd.DataFrame:
    """Load one IEX market-snapshot export (.xlsx or .csv) into raw rows."""
    file_path = str(file_path)
    if file_path.endswith(".xlsx") or file_path.endswith(".xls"):
        df = pd.read_excel(file_path, header=HEADER_ROW)
    else:
        df = pd.read_csv(file_path, header=HEADER_ROW)
    return df


def load_raw_prices(path_or_glob: str) -> pd.DataFrame:
    """
    Load one file or a glob pattern of daily IEX market-snapshot files and
    build a single [timestamp, price] dataframe.

    path_or_glob: a single file path, or a glob like
                  "data/raw/iex_prices/DAM_Market_Snapshot_*.xlsx"
    """
    files = sorted(glob.glob(str(path_or_glob)))
    if not files:
        files = [path_or_glob]  # fall back to treating it as one literal file

    frames = []
    for f in files:
        raw = _load_single_file(f)

        # Time Block looks like "00:00 - 00:15" -> use the block START time
        start_time = raw["Time Block"].astype(str).str.split(" - ").str[0]

        timestamp = pd.to_datetime(
            raw["Date"].astype(str) + " " + start_time,
            format="%d-%m-%Y %H:%M",
            errors="coerce",
        )

        price = pd.to_numeric(raw["MCP (Rs/MWh) *"], errors="coerce")

                # keep the bid volumes too: supply/demand information for the forecast models
        frames.append(pd.DataFrame({
            "timestamp": timestamp,
            "price": price,
            "purchase_bid_mw": pd.to_numeric(raw["Purchase Bid (MW)"], errors="coerce"),
            "sell_bid_mw": pd.to_numeric(raw["Sell Bid (MW)"], errors="coerce"),
            "mcv_mw": pd.to_numeric(raw["MCV (MW)"], errors="coerce"),
            "final_scheduled_volume_mw": pd.to_numeric(
                raw["Final Scheduled Volume (MW)"]
                if "Final Scheduled Volume (MW)" in raw.columns
                else pd.Series(index=raw.index, dtype="float64"),
                errors="coerce",
            ),
        }))

    df = pd.concat(frames, ignore_index=True)
    df = df.dropna(subset=["timestamp"])
    return df


def clean_prices(df: pd.DataFrame) -> pd.DataFrame:
    df = df.drop_duplicates(subset="timestamp")
    df = df.sort_values("timestamp")

    # IEX DAM blocks are 15 minutes
    full_range = pd.date_range(df["timestamp"].min(), df["timestamp"].max(), freq="15min")
    df = df.set_index("timestamp").reindex(full_range)
    df.index.name = "timestamp"

    # Interpolate small gaps only (up to 1 hour = 4 blocks)
    df["price"] = df["price"].interpolate(limit=4)

    rolling_mean = df["price"].rolling(96, min_periods=1).mean()   # 1 day of 15-min blocks
    rolling_std = df["price"].rolling(96, min_periods=1).std()
    df["is_outlier"] = (df["price"] - rolling_mean).abs() > 4 * rolling_std

    return df.reset_index()


def save_clean_prices(df: pd.DataFrame, out_name: str = "iex_prices_clean.parquet"):
    INTERIM_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(INTERIM_DIR / out_name, index=False)


if __name__ == "__main__":
    # Multiple daily files (Dec–Jan) -> use a glob pattern, not one filename.
    # Adjust the pattern to match however your files are actually named, e.g.:
    #   "*.csv"                         -> all CSVs in the folder
    #   "DAM_Market_Snapshot_*.csv"     -> only files with this prefix
    #   "*.xlsx"                        -> if they're Excel instead of CSV
    raw = load_raw_prices(RAW_DIR / "*.xlsx")
    cleaned = clean_prices(raw)
    save_clean_prices(cleaned)
    print(cleaned.describe())
    print(f"Rows: {len(cleaned)}")
    print(f"Date range: {cleaned['timestamp'].min()} to {cleaned['timestamp'].max()}")
    print(f"Missing after interpolation: {cleaned['price'].isna().sum()}")
    print(f"Outliers flagged: {cleaned['is_outlier'].sum()}")