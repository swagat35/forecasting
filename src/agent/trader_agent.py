"""
AI trader agent for the day-ahead market (LLM + tools).

The LLM never predicts anything. It calls the tools in dayahead_tools.py (frozen models), then writes a
short briefing for a trader from what the tools return.

Setup (free Groq key):
    uv pip install openai
    set GROQ_API_KEY=your_key
    set AGENT_MODEL=<a model your key can use>
Run:
    uv run python -m src.agent.trader_agent
    uv run python -m src.agent.trader_agent "Which hours tomorrow are most likely to hit the price ceiling?"
"""

import json
import os
import re
import sys

from src.agent import dayahead_tools as T

LLM_MODEL = os.environ.get("AGENT_MODEL", "openai/gpt-oss-120b")
LLM_BASE_URL = os.environ.get("AGENT_BASE_URL", "https://api.groq.com/openai/v1")
LLM_API_KEY_ENV = os.environ.get("AGENT_API_KEY_ENV", "GROQ_API_KEY")
MAX_TOOL_ROUNDS = 8

SYSTEM_PROMPT = """You are a decision-support assistant for electricity traders on the Indian Energy Exchange (IEX) day-ahead market (DAM). Prices are market clearing prices in ₹/MWh for 15-minute blocks (96 per day). The DAM price ceiling (cap) is ₹10,000/MWh; in tight supply conditions many blocks clear exactly at ₹10,000/MWh.

You can forecast ONE day: the day after the last day of data (or replay an earlier day). Every number you state must come from a tool result.

Rules:
- Always call get_day_forecast first. Call get_reliability before giving any conclusion, and use its numbers to qualify the forecast.
- Use get_block_forecast for a specific time of day, and get_market_context for the calendar and what happened yesterday.
- INDIAN MARKET INSTRUMENTS ONLY: Electricity options do NOT trade on NSE or MCX in India (monthly cash-settled electricity futures launched in July 2025 settle on 30-day averages and cannot hedge a single 3-hour block). Never mention "options", "call/put options", or NSE/MCX options. Restrict operational/hedging guidance to real Indian market levers: DAM bid structuring and block/profile orders, Real-Time Market (RTM) fallback for 15-minute balancing, and HP-DAM (up to ₹20/kWh = ₹20,000/MWh) for eligible high-cost supply or peak procurement.
- WINDOW CLAIMS & SUPERLATIVES: Always check window_highlights and all 8 rows of windows before making superlative claims ("only positive window", "highest", "lowest"). Never claim a window is "the only positive change" unless window_highlights.positive_change_windows has length 1.
- CAP-RISK WORDING: Cap risk is a probability, not a certainty — never say a block "will" hit the ceiling. However, when a window's cap_risk_pct is 70% or higher (cap_risk_level == "high"), hitting ₹10,000/MWh is the BASE CASE (primary expectation), NOT a conditional "supply shock" tail event. Frame relief below ₹10,000/MWh as the downside/tail scenario instead.
- CALIBRATION ACCURACY: Interpret cap_probability_calibration from get_reliability accurately (5 even bins from 0.0–1.0, plus brier_score and ece). When the 0.0–0.2 band has actual cap share near 0–5%, state clearly that the low-probability band is well-calibrated — never claim "lower bands are far less reliable". Also cite price_mae_change_vs_same_block_yesterday_pct, price_rmse_change_vs_same_block_yesterday_pct, jumps_onto_cap_caught_pct (plus precision/F1 from cap_jumps_metrics), and compare direction accuracy against direction_accuracy_majority_baseline (not "never rises").
- STRICT NUMBER FORMATTING:
  - Always format prices with the ₹ symbol, comma separators, and NO spaces inside numbers (e.g., ₹9,854, ₹10,000/MWh). Never write "Rs", "Rs.", or space-separated thousands like "9 854".
  - Always format probabilities, accuracies, and shares as percentages with NO space before % (e.g., 97%, 89%, 38.0%, 45.3%), never as raw decimals like 0.97 or 0.89, and never as "38 %".
- Weather of the forecast day is not used. Do not claim weather causes anything unless a tool says so. Do not invent causes (grid events, demand, fuel) that no tool returned.
- key_drivers describe the predicted CHANGE versus yesterday's same block; quote them as given.
- State the forecast day and that data ends at data_end. If is_replay_of_past_day is true, say it is a replay.
- Keep the briefing concise and clean Markdown (headings, bullets, or a compact Markdown table). End with: *This is decision-support information only and not financial advice.*"""

TOOL_FUNCS = {
    "get_day_forecast": T.get_day_forecast,
    "get_block_forecast": T.get_block_forecast,
    "get_market_context": T.get_market_context,
    "get_reliability": T.get_reliability,
}

_DATE = {"type": ["string", "null"], "description": "Optional YYYY-MM-DD. Defaults to the day after the last day of data."}
TOOLS = [
    {"type": "function", "function": {
        "name": "get_day_forecast",
        "description": "Forecast for all 96 blocks of a day, summarised in eight 3-hour windows: predicted price, change vs yesterday, cap (price ceiling) risk, and how many blocks are likely above yesterday.",
        "parameters": {"type": "object", "properties": {"date": _DATE}}}},
    {"type": "function", "function": {
        "name": "get_block_forecast",
        "description": "Detail for one 15-minute block: predicted price, yesterday's price, cap probability, probability above yesterday, and the main drivers.",
        "parameters": {"type": "object", "properties": {"time": {"type": "string", "description": "Time of day, HH:MM (e.g. 19:30)."}, "date": _DATE},
                       "required": ["time"]}}},
    {"type": "function", "function": {
        "name": "get_market_context",
        "description": "Calendar of the forecast day (weekday, weekend, holiday) and yesterday's market: mean price, share of blocks at the cap, bid ratio, unmet demand.",
        "parameters": {"type": "object", "properties": {"date": _DATE}}}},
    {"type": "function", "function": {
        "name": "get_reliability",
        "description": "How the models performed on days they were never trained on: price error vs the 'same as yesterday' rule, direction accuracy, how many jumps onto the price ceiling were caught, and a calibration table for cap probabilities.",
        "parameters": {"type": "object", "properties": {}}}},
]


def _clean_briefing_formatting(text: str) -> str:
    """Normalize stray Rs labels, space-grouped thousands, and spaces before %."""
    text = re.sub(r"\bRs\.?\s*/\s*MWh\b", "₹/MWh", text)
    text = re.sub(r"(?:Rs\.?\s*|₹\s*)(\d{1,3})\s+(\d{3})\b", r"₹\1,\2", text)
    text = re.sub(r"(?<![:\-\d])\b(\d{1,2})\s+(\d{3})(?!\d)", r"\1,\2", text)
    text = re.sub(r"\bRs\.?\s*(\d)", r"₹\1", text)
    text = re.sub(r"(\d)\s+%", r"\1%", text)
    return text


def run_agent(question: str, client=None) -> str:
    if client is None:
        from openai import OpenAI
        key = os.environ.get(LLM_API_KEY_ENV)
        if not key:
            raise RuntimeError(f"Set the {LLM_API_KEY_ENV} environment variable first.")
        client = OpenAI(base_url=LLM_BASE_URL, api_key=key)

    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}]
    for _ in range(MAX_TOOL_ROUNDS):
        resp = client.chat.completions.create(model=LLM_MODEL, messages=messages, tools=TOOLS,
                                              tool_choice="auto", max_tokens=1500)
        msg = resp.choices[0].message
        if not msg.tool_calls:
            return _clean_briefing_formatting(msg.content or "")
        messages.append({"role": "assistant", "content": msg.content or "", "tool_calls": [
            {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
            for tc in msg.tool_calls]})
        for tc in msg.tool_calls:
            try:
                out = TOOL_FUNCS[tc.function.name](**json.loads(tc.function.arguments or "{}"))
            except Exception as e:      # tell the model, don't crash
                out = {"error": str(e)}
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(out, default=str)})
    return "Agent stopped: too many tool rounds."


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "Give me tomorrow's briefing: what should a trader watch for in the day-ahead market?"
    print(run_agent(q))