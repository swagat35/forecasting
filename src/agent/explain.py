"""
AI trader agent (LLM + tools).

The LLM does NOT predict prices. It calls tools that wrap your real pipeline
(trained LightGBM model + rules.py signal logic + recent data), then writes
a short, plain-language alert for a trader based ONLY on what the tools return.

"""

import json
import os
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from src.agent.rules import generate_signal

PROCESSED_DIR = Path("data/processed")
MODEL_PATH = Path("models/lightgbm_model.txt")
NON_FEATURE_COLS = ["timestamp", "price", "target_price", "target_direction"]

LLM_MODEL = os.environ.get("AGENT_MODEL", "llama-3.3-70b-versatile")
LLM_BASE_URL = os.environ.get("AGENT_BASE_URL", "https://api.groq.com/openai/v1")
LLM_API_KEY_ENV = os.environ.get("AGENT_API_KEY_ENV", "GROQ_API_KEY")
MAX_TOOL_ROUNDS = 6
BLOCKS_PER_HOUR = 4

SYSTEM_PROMPT = """You are a decision-support assistant for electricity traders on the Indian Energy Exchange (IEX) day-ahead market. Prices are market clearing prices in Rs/MWh, in 15-minute blocks.

Rules:
- ALWAYS call get_forecast first. Never state a price, direction, or confidence from your own knowledge.
- Use get_recent_trend and get_market_context when they help explain WHY the forecast looks the way it does.
- Report only what the tools return. If confidence is low or the signal is flat, say so plainly. Do not invent certainty.
- The forecast model is a LightGBM model whose strongest drivers are recent price momentum; weather and calendar effects are weaker at a 15-minute horizon. Do not overstate weather as a cause.
- key_drivers are per-forecast contributions measured against the model's AVERAGE forecast (model_average_forecast), NOT against the current price. Never say a driver "pushed the price down from the current level". Quote drivers as given.
- Do not state causes the tools did not return (for example, claims about what happened in the same slot yesterday, grid events, or demand), unless a tool result shows it.
- Respect watchlist_status exactly. If move_to_error_ratio is below 1, say the expected move is smaller than the model's typical error.
- "confidence" means the model's RECENT FORECAST ERROR LEVEL (model reliability), not certainty about direction. Describe it as "model reliability: high/medium/low (recent error X%)". Never say "high confidence in direction".
- For each driver, include the feature value and the Rs amount exactly as the tool gives it.
- Keep the alert short: direction, expected move, confidence, 2-3 key drivers, suggested watchlist status (act / monitor / wait).
- This is decision support, not financial advice. Include one short line saying so."""


# ---------------------------------------------------------------- data/model
_cache = {}


def _load():
    if "df" not in _cache:
        df = pd.read_parquet(PROCESSED_DIR / "features_dataset.parquet")
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.sort_values("timestamp").reset_index(drop=True)
        df["season"] = df["season"].astype("category")
        _cache["df"] = df
        _cache["model"] = lgb.Booster(model_file=str(MODEL_PATH))
        _cache["features"] = [c for c in df.columns if c not in NON_FEATURE_COLS]
    return _cache["df"], _cache["model"], _cache["features"]


# --------------------------------------------------------------------- tools
def get_forecast(as_of: str = None) -> dict:
    """Forecast next 15-min price from the latest (or a chosen) timestamp."""
    df, model, features = _load()
    if as_of:
        idx = df.index[df["timestamp"] <= pd.Timestamp(as_of)].max()
    else:
        idx = len(df) - 1
    row = df.loc[[idx]]
    if row[features].isna().any(axis=1).iloc[0]:
        return {"error": "Not enough history at this timestamp to build all features."}

    predicted = float(model.predict(row[features])[0])
    current = float(row["price"].iloc[0])

    # Recent accuracy: last 96 blocks (24h) that have a known true next price
    hist = df.loc[:idx - 1].dropna(subset=features + ["target_price"]).tail(96)
    recent_preds = model.predict(hist[features])
    recent_actuals = hist["target_price"].values

     # Per-forecast drivers: how much each feature moved THIS prediction away from
    # the model's average prediction (SHAP-style contributions from LightGBM).
    contrib = model.predict(row[features], pred_contrib=True)[0]
    base_value = float(contrib[-1])
    contribs = pd.Series(contrib[:-1], index=features)
    top_names = contribs.abs().sort_values(ascending=False).head(3).index
    top = []
    for name in top_names:
        c = float(contribs[name])
        val = row[name].iloc[0]
        val_txt = str(val) if name == "season" else f"{float(val):.2f}"
        top.append(f"{name} = {val_txt}: pushes forecast {'up' if c > 0 else 'down'} by Rs {abs(c):.0f} vs the model's average forecast")
    signal = generate_signal(
        timestamp=row["timestamp"].iloc[0],
        current_price=current,
        predicted_price=predicted,
        recent_actuals=recent_actuals,
        recent_preds=recent_preds,
        top_features=top,
    )
    out = signal.__dict__.copy()
    out["timestamp"] = str(out["timestamp"])
    out["forecast_for"] = str(row["timestamp"].iloc[0] + pd.Timedelta(minutes=15))
    out["model_average_forecast"] = round(base_value, 2)
    out["recent_24h_mape_pct"] = round(float(np.mean(np.abs((recent_actuals - recent_preds) / recent_actuals)) * 100), 2)
    return out


def get_recent_trend(hours: int = 6) -> dict:
    df, _, _ = _load()
    n = int(hours * BLOCKS_PER_HOUR)
    w = df.tail(n)
    return {
        "window_hours": hours,
        "start": str(w["timestamp"].iloc[0]),
        "end": str(w["timestamp"].iloc[-1]),
        "first_price": round(float(w["price"].iloc[0]), 2),
        "last_price": round(float(w["price"].iloc[-1]), 2),
        "min_price": round(float(w["price"].min()), 2),
        "max_price": round(float(w["price"].max()), 2),
        "mean_price": round(float(w["price"].mean()), 2),
        "change_pct": round(float((w["price"].iloc[-1] / w["price"].iloc[0] - 1) * 100), 2),
        "volatility_std": round(float(w["price"].std()), 2),
    }


def get_market_context() -> dict:
    df, _, _ = _load()
    r = df.iloc[-1]
    return {
        "timestamp": str(r["timestamp"]),
        "hour": int(r["hour"]),
        "is_weekend": bool(r["is_weekend"]),
        "is_holiday": bool(r["is_holiday"]),
        "season": str(r["season"]),
        "temperature_c": round(float(r["temperature_c"]), 1),
        "humidity_pct": round(float(r["humidity_pct"]), 1),
        "precipitation_mm": round(float(r["precipitation_mm"]), 1),
        "temp_change_1h": None if pd.isna(r["temp_change_1h"]) else round(float(r["temp_change_1h"]), 2),
        "weather_proxy_city": "Delhi",
    }


TOOL_FUNCS = {
    "get_forecast": get_forecast,
    "get_recent_trend": get_recent_trend,
    "get_market_context": get_market_context,
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_forecast",
            "description": "Run the trained LightGBM model to forecast the next 15-minute IEX price and return a structured trader signal (direction, expected change %, confidence, key drivers, watchlist status).",
            "parameters": {
                "type": "object",
                "properties": {"as_of": {"type": "string", "description": "Optional ISO timestamp to forecast from. Defaults to the latest data."}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_recent_trend",
            "description": "Summary of recent IEX prices (first/last/min/max/mean, % change, volatility) over the last N hours.",
            "parameters": {
                "type": "object",
                "properties": {"hours": {"type": "integer", "description": "Look-back window in hours (default 6)."}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_market_context",
            "description": "Latest calendar and weather context (hour, weekend/holiday, season, temperature, humidity, rainfall).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


# ----------------------------------------------------------------- agent loop
def run_agent(question: str, client=None) -> str:
    if client is None:
        from openai import OpenAI

        api_key = os.environ.get(LLM_API_KEY_ENV)
        if not api_key:
            raise RuntimeError(f"Set the {LLM_API_KEY_ENV} environment variable first.")
        client = OpenAI(base_url=LLM_BASE_URL, api_key=api_key)

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]

    for _ in range(MAX_TOOL_ROUNDS):
        resp = client.chat.completions.create(
            model=LLM_MODEL,
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
            max_tokens=1000,
        )
        msg = resp.choices[0].message

        if not msg.tool_calls:
            return msg.content or ""

        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in msg.tool_calls
            ],
        })

        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
                out = TOOL_FUNCS[tc.function.name](**args)
            except Exception as e:  # report tool errors to the model instead of crashing
                out = {"error": str(e)}
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(out, default=str),
            })

    return "Agent stopped: too many tool rounds."


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "Give me a trader alert: is the IEX price likely to rise or fall in the next 15 minutes?"
    print(run_agent(q))