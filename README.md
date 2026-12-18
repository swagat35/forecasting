# IEX Price Forecaster

Forecasts Indian Energy Exchange (IEX) Day-Ahead Market (DAM) prices from
15-minute market blocks, weather, and calendar signals. The project includes
both a next-interval forecast and a separate 96-block day-ahead forecast, with a
trader-facing dashboard and decision-support agent.

## Forecast contract

- Market: IEX DAM; prices are in INR/MWh.
- Timestamps: Asia/Kolkata local market time.
- Input cadence: 15 minutes (96 blocks per day).
- Next-interval model: predicts one 15-minute step ahead by default.
- Day-ahead model: predicts all 96 blocks using information available by the
  configured prior-day cutoff.

These settings are in [configs/config.yaml](configs/config.yaml). Do not
interpret a one-step forecast as the day-ahead forecast; they are distinct tasks.

## Refresh data and features

Place IEX Market Snapshot `.xlsx`, `.xls`, or `.csv` exports in
`data/raw/iex_prices/`, then run from the project root:

```powershell
uv run python -m scripts.run_ingestion
```

The ingestion command rejects conflicting overlapping prices, invalid or
still-incomplete 15-minute price grids, and weather data that does not cover
the prices. Small price gaps (up to four blocks) are interpolated by the
existing cleaner; longer gaps fail validation. It reuses
`data/interim/weather_clean.parquet` by default. To fetch
matching hourly weather from Open-Meteo instead:

```powershell
uv run python -m scripts.run_ingestion --refresh-weather
```

Then build next-interval model features:

```powershell
uv run python -m scripts.run_feature_build
```

The outputs are `data/processed/merged_dataset.parquet` and
`data/processed/features_dataset.parquet`. The latter contains the one-step
target; the day-ahead training code builds its own features from the merged
dataset.

Run the focused tests with:

```powershell
uv run python -m unittest discover -s tests
```

## Project structure

- `src/ingestion/` — IEX price and weather ingestion, cleaning, and alignment
- `src/features/` — calendar, price, weather, and day-ahead feature builders
- `src/models/` — LightGBM, TimesFM, Kronos, baselines, and evaluation
- `src/agent/` — forecast interpretation, calibration, explanations, and tools
- `app/` — FastAPI API and trader dashboard
- `scripts/` — repeatable ingestion and feature-building entrypoints

The dashboard's day-ahead forecast and model-reliability endpoints are served by
`app/api.py`. For the current implementation status and known limitations, see
`context.md`.
