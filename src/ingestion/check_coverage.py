"""
Check the raw IEX price files BEFORE running the pipeline.

Reports: date range of each file, overall coverage, missing days / partial days,
duplicate timestamps whose prices DISAGREE, and a per-month price summary so you
can spot a change in the price cap or market regime.

Run:  uv run python -m src.ingestion.check_coverage
"""

import glob
from pathlib import Path

import pandas as pd

from src.ingestion.iex_prices import RAW_DIR, load_raw_prices

BLOCKS_PER_DAY = 96


def main(pattern: str = None) -> None:
    pattern = pattern or str(RAW_DIR / "*.xlsx")
    files = sorted(glob.glob(pattern))
    if not files:
        print(f"No files match {pattern}")
        return

    print(f"{len(files)} files\n")
    frames = []
    for f in files:
        part = load_raw_prices(f)
        part["file"] = Path(f).name
        frames.append(part)
        print(f"  {Path(f).name:35s} {part['timestamp'].min():%Y-%m-%d} -> {part['timestamp'].max():%Y-%m-%d}  ({len(part)} blocks)")
    raw = pd.concat(frames, ignore_index=True)

    # duplicates: same timestamp in more than one place
    dup = raw[raw.duplicated("timestamp", keep=False)]
    conflicts = dup.groupby("timestamp")["price"].nunique()
    n_conf = int((conflicts > 1).sum())
    print(f"\nOverlapping timestamps: {dup['timestamp'].nunique()}  | of which prices DISAGREE: {n_conf}")
    if n_conf:
        print("  -> same block has different prices in different files. The pipeline keeps the first one read;")
        print("     re-download those days so the files agree. Examples:")
        print(dup[dup["timestamp"].isin(conflicts[conflicts > 1].index[:3])].sort_values("timestamp").to_string(index=False))

    d = raw.drop_duplicates("timestamp").sort_values("timestamp")
    d["date"] = d["timestamp"].dt.normalize()
    per_day = d.groupby("date").size()
    all_days = pd.date_range(per_day.index.min(), per_day.index.max(), freq="D")
    missing_days = all_days.difference(per_day.index)
    partial = per_day[per_day != BLOCKS_PER_DAY]
    null_price = d["price"].isna().sum()

    print(f"\nRange: {per_day.index.min():%Y-%m-%d} -> {per_day.index.max():%Y-%m-%d}  ({len(all_days)} days expected)")
    print(f"Days present: {len(per_day)} | missing days: {len(missing_days)} | partial days (not 96 blocks): {len(partial)} | blank prices: {null_price}")
    if len(missing_days):
        print("Missing days (first 30):", [f"{x:%Y-%m-%d}" for x in missing_days[:30]])
    if len(partial):
        print("Partial days (first 15):", {f"{k:%Y-%m-%d}": int(v) for k, v in list(partial.items())[:15]})
    if not len(missing_days) and not len(partial) and not null_price and not n_conf:
        print("OK: continuous, complete, no conflicts.")

    # regime check: month-by-month price summary
    d["month"] = d["timestamp"].dt.to_period("M")
    g = d.groupby("month")["price"]
    summary = pd.DataFrame({
        "mean": g.mean(), "max": g.max(), "p99": g.quantile(0.99),
        "blocks_at_month_max": d.groupby("month").apply(lambda x: int((x["price"] == x["price"].max()).sum()), include_groups=False),
        "min": g.min(),
    }).round(0)
    print("\nPrice by month (Rs/MWh). Watch for the max changing level (a price-cap change) or large many-block repeats at the max:")
    print(summary.to_string())


if __name__ == "__main__":
    main()