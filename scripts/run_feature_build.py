"""Build next-interval features from the refreshed merged dataset."""

import pandas as pd

from src.features.build_features import build_features
from src.utils.project_config import load_project_config


def main() -> None:
    config = load_project_config()
    source = "data/processed/merged_dataset.parquet"
    output = "data/processed/features_dataset.parquet"

    df = pd.read_parquet(source)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    features = build_features(
        df,
        horizon=config["forecast"]["next_interval"]["horizon_steps"],
    )
    features.to_parquet(output, index=False)
    print(f"Built {len(features):,} feature rows from {source}.")
    print(f"Saved to {output}.")


if __name__ == "__main__":
    main()