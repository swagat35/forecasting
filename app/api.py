"""FastAPI backend for the IEX Day-Ahead Price Forecaster & Trader Agent dashboard.

Serves both the JSON API endpoints (wrapping src/agent/dayahead_tools.py and
src/agent/trader_agent.py) and the React frontend in app/static/.

Run:
    uv run uvicorn app.api:app --reload --port 8000
"""

from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.agent import dayahead_tools as T
from src.agent.trader_agent import LLM_API_KEY_ENV, LLM_BASE_URL, LLM_MODEL, run_agent

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Warm up the model & feature cache once at server startup."""
    T._state()
    yield


app = FastAPI(
    title="IEX Day-Ahead Price Forecaster",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class BriefingRequest(BaseModel):
    question: str = "Give me tomorrow's briefing: what should a trader watch for in the day-ahead market?"
    api_key: Optional[str] = None


def _handle_date_error(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@app.get("/")
def serve_index():
    """Serve the React dashboard entrypoint."""
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend not built: app/static/index.html missing.")
    return FileResponse(index_path)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/meta")
def get_meta():
    """Return available forecast date bounds and data coverage."""
    st = T._state()
    return {
        "first_day": f"{st['first_day']:%Y-%m-%d}",
        "next_day": f"{st['next_day']:%Y-%m-%d}",
        "data_end": str(st["data_end"]),
        "price_ceiling": T.PRICE_CAP,
        "default_agent_model": LLM_MODEL,
        "has_env_api_key": bool(os.environ.get(LLM_API_KEY_ENV)),
    }


@app.get("/api/forecast/day")
def forecast_day(date: Optional[str] = Query(default=None, description="YYYY-MM-DD")):
    """Return 3-hour window summary plus all 96 15-minute block forecasts for a day."""
    try:
        summary = T.get_day_forecast(date)
        _, _, day_df = T._day(date)
    except ValueError as exc:
        raise _handle_date_error(exc) from exc

    blocks = []
    for _, row in day_df.sort_values("block_of_day").iterrows():
        b = int(row["block_of_day"])
        actual_val = row.get("target_price")
        at_ceiling = bool(row["p_1d"] >= T.PRICE_CAP - 1e-6)
        blocks.append({
            "block": b,
            "time": T._label(b),
            "time_range": f"{T._label(b)}–{T._label(b + 1) if b + 1 < T.BPD else '24:00'}",
            "yesterday_price": T._r(row["p_1d"], 1),
            "yesterday_at_ceiling": at_ceiling,
            "predicted_price": T._r(row["pred_price"], 1),
            "delta_vs_yesterday": T._r(row["pred_price"] - row["p_1d"], 1),
            "price_interval_low": T._r(row["price_interval_low"], 1),
            "price_interval_high": T._r(row["price_interval_high"], 1),
            "actual_price": T._r(actual_val, 1),
            "cap_probability": T._r(row["p_cap"], 3),
            "rise_probability": None if at_ceiling else T._r(row["p_rise"], 3),
            "prior_day_auction": {
                "mcp": T._r(row["prior_day_mcp"], 1),
                "purchase_bid_mw": T._r(row["prior_day_purchase_bid_mw"], 1),
                "sell_bid_mw": T._r(row["prior_day_sell_bid_mw"], 1),
                "mcv_mw": T._r(row["prior_day_mcv_mw"], 1),
                "scheduled_volume_mw": T._r(row["prior_day_scheduled_volume_mw"], 1),
            },
        })

    return {
        **summary,
        "blocks": blocks,
    }


@app.get("/api/forecast/block")
def forecast_block(
    time: str = Query(..., description="Block start time HH:MM, e.g. 19:30"),
    date: Optional[str] = Query(default=None, description="YYYY-MM-DD"),
):
    """Return detailed forecast and SHAP-style drivers for a single 15-minute block."""
    try:
        return T.get_block_forecast(time=time, date=date)
    except ValueError as exc:
        raise _handle_date_error(exc) from exc


@app.get("/api/market-context")
def market_context(date: Optional[str] = Query(default=None, description="YYYY-MM-DD")):
    """Return calendar flags and yesterday's market summary for the target date."""
    try:
        return T.get_market_context(date=date)
    except ValueError as exc:
        raise _handle_date_error(exc) from exc


@app.get("/api/reliability")
def reliability():
    """Return out-of-sample test metrics and cap probability calibration."""
    return T.get_reliability()


@app.post("/api/agent/briefing")
def agent_briefing(req: BriefingRequest):
    """Run the LLM trader agent and return its plain-language briefing."""
    client = None
    if req.api_key and req.api_key.strip():
        from openai import OpenAI
        client = OpenAI(base_url=LLM_BASE_URL, api_key=req.api_key.strip())
    elif not os.environ.get(LLM_API_KEY_ENV):
        raise HTTPException(
            status_code=400,
            detail=f"No Groq API key provided. Set {LLM_API_KEY_ENV} or enter your key in the sidebar.",
        )

    try:
        answer = run_agent(req.question, client=client)
        return {"question": req.question, "briefing": answer, "model": LLM_MODEL}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Agent error: {exc}") from exc
