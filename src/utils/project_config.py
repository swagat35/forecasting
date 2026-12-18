"""Load and validate the project's shared IEX forecasting contract."""

from pathlib import Path
from typing import Any

import yaml

CONFIG_PATH = Path("configs/config.yaml")


def load_project_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    with path.open(encoding="utf-8") as config_file:
        config = yaml.safe_load(config_file)

    if not isinstance(config, dict):
        raise ValueError(f"Project config at {path} must contain a YAML mapping.")
    if config.get("market") != "IEX DAM":
        raise ValueError("This pipeline currently supports the IEX DAM market only.")
    if config.get("timezone") != "Asia/Kolkata":
        raise ValueError("IEX DAM timestamps must use the Asia/Kolkata timezone.")
    if config.get("granularity") != "15min":
        raise ValueError("IEX DAM input granularity must be set to '15min'.")

    forecast = config.get("forecast")
    if not isinstance(forecast, dict):
        raise ValueError("Project config must define a forecast mapping.")
    next_interval = forecast.get("next_interval")
    if not isinstance(next_interval, dict):
        raise ValueError("Project config must define forecast.next_interval.")
    horizon_steps = next_interval.get("horizon_steps")
    if not isinstance(horizon_steps, int) or horizon_steps < 1:
        raise ValueError("forecast.next_interval.horizon_steps must be a positive integer.")
    day_ahead = forecast.get("day_ahead")
    if not isinstance(day_ahead, dict) or day_ahead.get("blocks_per_day") != 96:
        raise ValueError("IEX DAM day-ahead forecasts must define 96 15-minute blocks.")

    data = config.get("data")
    if not isinstance(data, dict):
        raise ValueError("Project config must define data paths.")
    for key in ("raw_dir", "interim_dir", "processed_dir"):
        if not isinstance(data.get(key), str) or not data[key]:
            raise ValueError(f"Project config data.{key} must be a non-empty path.")
    return config
