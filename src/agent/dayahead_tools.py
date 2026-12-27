"""
Tools for the day-ahead trader agent (no LLM in this file).

Wraps the three frozen models:
  price   : models/dayahead_vol_reg.txt      (forecast of each block of the target day)
  cap risk: models/dayahead_vol_cap_clf.txt  (probability each block is at the price ceiling)
  rise    : models/dayahead_clf.txt          (probability each block is above the same block yesterday)

"Tomorrow" means the day after the last day in the data: every feature uses only information up to
the end of the previous day (see src/features/dayahead_features.py). Earlier days inside the data can
also be requested; that is a replay of what the model would have forecast then.
"""

import lightgbm as lgb
import numpy as np
import pandas as pd

from src.features.calendar_features import add_calendar_features
from src.features.dayahead_features import BASELINES, BPD, CAP_FEATURES, FEATURES, PRICE_CAP
from src.features.volume_features import VOL_FEATURES, build_with_volume
from src.models.dayahead import CLF_PATH, MERGED_PATH
from src.models.dayahead_volume import VOL_CAP_PATH, VOL_REG_PATH

F_VOL = FEATURES + VOL_FEATURES
F_CAP = FEATURES + CAP_FEATURES + VOL_FEATURES
NEEDS_NO_NAN = [c for c in F_CAP if c not in ("p_1d_next", "cap_1d_next")]
MIN_INTERVAL_CALIBRATION_DAYS = 30
_cache = {}

FEATURE_LABELS = {
    "block_of_day": "Time block of day",
    "day_of_week": "Day of week",
    "is_weekend": "Weekend flag",
    "is_holiday": "Public holiday flag",
    "month": "Month",
    "p_1d": "Yesterday's same-block price",
    "p_2d": "2 days ago same-block price",
    "p_3d": "3 days ago same-block price",
    "p_4d": "4 days ago same-block price",
    "p_5d": "5 days ago same-block price",
    "p_6d": "6 days ago same-block price",
    "p_7d": "7 days ago same-block price",
    "p_1d_prev": "Yesterday's prior block (-15m)",
    "p_1d_next": "Yesterday's next block (+15m)",
    "same_mean_7d": "7-day same-block mean price",
    "same_std_7d": "7-day same-block volatility",
    "dod_chg_1d": "Yesterday's day-over-day change",
    "wow_chg_1d": "Prior week change (D-1 vs D-7)",
    "p_1d_vs_mean7": "Yesterday vs 7-day same-block mean",
    "y_mean": "Yesterday's daily mean price",
    "y_max": "Yesterday's daily max price",
    "y_min": "Yesterday's daily min price",
    "y_std": "Yesterday's intraday volatility",
    "y_last": "Yesterday's closing price (23:45)",
    "y_last4_mean": "Yesterday's final-hour mean",
    "y_temp_mean": "Yesterday's mean temp (Delhi)",
    "y_temp_max": "Yesterday's max temp (Delhi)",
    "y_precip_sum": "Yesterday's rainfall (Delhi)",
    "w_mean_7d": "7-day rolling market mean price",
    "y_vs_w_pct": "Yesterday vs 7-day market mean",
    "ratio_1d": "Yesterday's block buy/sell ratio",
    "ratio_2d": "2 days ago block buy/sell ratio",
    "ratio_7d_mean": "7-day mean block buy/sell ratio",
    "ratio_1d_vs_7d": "Yesterday vs 7-day bid ratio",
    "unmet_1d": "Yesterday's block unmet demand",
    "unmet_7d_mean": "7-day mean unmet demand",
    "buy_1d": "Yesterday's purchase bids (MW)",
    "sell_1d": "Yesterday's sell bids (MW)",
    "mcv_1d": "Yesterday's cleared volume (MW)",
    "buy_7d_mean": "7-day mean purchase bids (MW)",
    "sell_7d_mean": "7-day mean sell bids (MW)",
    "y_ratio_mean": "Yesterday's avg buy/sell ratio",
    "y_unmet_mean": "Yesterday's avg unmet demand",
    "w_ratio_7d": "7-day avg buy/sell ratio",
}


def _fmt_feature_val(name: str, val) -> str:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return "N/A"
    v = float(val)
    if name in ("is_weekend", "is_holiday"):
        return "Yes" if v >= 0.5 else "No"
    if name == "day_of_week":
        return ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][int(v) % 7]
    if name == "block_of_day":
        return _label(int(v))
    if name == "month":
        return str(int(v))
    if name.startswith("p_") or name in ("same_mean_7d", "same_std_7d", "dod_chg_1d", "wow_chg_1d",
                                        "y_mean", "y_max", "y_min", "y_std", "y_last", "y_last4_mean", "w_mean_7d"):
        return f"₹{v:,.0f}"
    if name == "y_vs_w_pct":
        return f"{v:+.1f}%"
    if "ratio" in name:
        return f"{v:.2f}x"
    if "unmet" in name:
        return f"{v * 100:.1f}%"
    if name in ("buy_1d", "sell_1d", "mcv_1d", "buy_7d_mean", "sell_7d_mean"):
        return f"{v:,.0f} MW"
    if "temp" in name:
        return f"{v:.1f}°C"
    if "precip" in name:
        return f"{v:.1f} mm"
    return f"{v:.2f}"


# ---------------------------------------------------------------- loading
def _state() -> dict:
    if "frame" in _cache:
        return _cache
    merged = pd.read_parquet(MERGED_PATH)
    merged["timestamp"] = pd.to_datetime(merged["timestamp"])
    data_end = merged["timestamp"].max()
    next_day = data_end.normalize() + pd.Timedelta(days=1)

    # placeholder rows for tomorrow: calendar is known in advance, everything else is unknown (NaN)
    ph = add_calendar_features(pd.DataFrame({"timestamp": pd.date_range(next_day, periods=BPD, freq="15min")}))
    frame = build_with_volume(pd.concat([merged, ph], ignore_index=True))

    ok = frame.dropna(subset=NEEDS_NO_NAN)
    _cache.update(
        frame=frame, data_end=data_end, next_day=next_day, first_day=ok["date"].min(),
        reg=lgb.Booster(model_file=str(VOL_REG_PATH)),
        cap=lgb.Booster(model_file=str(VOL_CAP_PATH)),
        rise=lgb.Booster(model_file=str(CLF_PATH)),
    )
    return _cache


def _label(b: int) -> str:
    return f"{b * 15 // 60:02d}:{b * 15 % 60:02d}"


def _day(date):
    st = _state()
    target = pd.Timestamp(date).normalize() if date else st["next_day"]
    if target > st["next_day"] or target < st["first_day"]:
        raise ValueError(f"Supported dates: {st['first_day']:%Y-%m-%d} to {st['next_day']:%Y-%m-%d} "
                         f"(the data ends {st['data_end']:%Y-%m-%d}; only the next day can be forecast).")
    day = st["frame"][st["frame"]["date"] == target].copy()
    day = _attach_prior_day_auction(day, st["frame"], target)
    ref = day["p_1d"].values
    day["pred_price"] = np.minimum(ref + st["reg"].predict(day[F_VOL]), PRICE_CAP)
    day["p_cap"] = st["cap"].predict(day[F_CAP])
    day["p_rise"] = st["rise"].predict(day[FEATURES])
    intervals, uncertainty = _rolling_error_intervals(
        _price_error_history(st), target
    )
    day["price_interval_low"] = np.nan
    day["price_interval_high"] = np.nan
    for idx, row in day.iterrows():
        bounds = intervals.get(int(row["block_of_day"]))
        if bounds is not None:
            day.at[idx, "price_interval_low"] = row["pred_price"] + bounds[0]
            day.at[idx, "price_interval_high"] = min(
                PRICE_CAP, row["pred_price"] + bounds[1]
            )
    day.attrs["uncertainty"] = uncertainty
    return st, target, day


def _attach_prior_day_auction(
    day: pd.DataFrame,
    frame: pd.DataFrame,
    target: pd.Timestamp,
) -> pd.DataFrame:
    source_columns = {
        "prior_day_mcp": "price",
        "prior_day_purchase_bid_mw": "purchase_bid_mw",
        "prior_day_sell_bid_mw": "sell_bid_mw",
        "prior_day_mcv_mw": "mcv_mw",
        "prior_day_scheduled_volume_mw": "final_scheduled_volume_mw",
    }
    out = day.copy()
    prior_date = pd.Timestamp(target).normalize() - pd.Timedelta(days=1)
    prior_rows = frame.loc[frame["date"] == prior_date]

    for output_column, source_column in source_columns.items():
        if source_column not in prior_rows.columns or prior_rows.empty:
            out[output_column] = np.nan
            continue
        by_block = prior_rows.set_index("block_of_day")[source_column]
        out[output_column] = out["block_of_day"].map(by_block)
    return out


def _price_error_history(st: dict) -> pd.DataFrame:
    if "price_error_history" in _cache:
        return _cache["price_error_history"]

    data = st["frame"].dropna(
        subset=NEEDS_NO_NAN + BASELINES + ["target_price"]
    )
    days = sorted(data["date"].unique())
    test_days = days[int(len(days) * 0.85):]
    test = data[data["date"].isin(test_days)]
    ref = test["p_1d"].values
    predicted = np.minimum(ref + st["reg"].predict(test[F_VOL]), PRICE_CAP)
    history = pd.DataFrame({
        "date": pd.to_datetime(test["date"].values),
        "block": test["block_of_day"].astype(int).values,
        "predicted_price": predicted,
        "actual_price": test["target_price"].values,
        "error": test["target_price"].values - predicted,
    })
    _cache["price_error_history"] = history
    return history


def _prior_interval_coverage(history: pd.DataFrame, target: pd.Timestamp) -> tuple[float | None, int]:
    required = {"predicted_price", "actual_price"}
    if not required.issubset(history.columns):
        return None, 0

    dates = pd.to_datetime(history["date"]).dt.normalize()
    scored = 0
    covered = 0
    for score_date in sorted(d for d in dates.unique() if d < pd.Timestamp(target).normalize()):
        prior = history.loc[dates < score_date]
        if prior["date"].nunique() < MIN_INTERVAL_CALIBRATION_DAYS:
            continue

        global_bounds = np.quantile(prior["error"].to_numpy(), [0.1, 0.9])
        for block, rows in history.loc[dates == score_date].groupby("block"):
            block_errors = prior.loc[prior["block"] == block, "error"].to_numpy()
            bounds = (
                np.quantile(block_errors, [0.1, 0.9])
                if len(block_errors) >= MIN_INTERVAL_CALIBRATION_DAYS
                else global_bounds
            )
            for row in rows.itertuples():
                low = row.predicted_price + bounds[0]
                high = min(PRICE_CAP, row.predicted_price + bounds[1])
                covered += int(low <= row.actual_price <= high)
                scored += 1

    return (_r(covered / scored * 100, 1) if scored else None), scored


def _rolling_error_intervals(
    history: pd.DataFrame,
    target: pd.Timestamp,
) -> tuple[dict[int, tuple[float, float]], dict]:
    prior = history[pd.to_datetime(history["date"]) < pd.Timestamp(target).normalize()]
    calibration_days = int(prior["date"].nunique())
    if calibration_days < MIN_INTERVAL_CALIBRATION_DAYS:
        return {}, {
            "available": False,
            "coverage_pct": 80,
            "measured_coverage_pct": None,
            "measured_coverage_blocks": 0,
            "calibration_days": calibration_days,
            "calibrated_through": None,
        }

    global_bounds = np.quantile(prior["error"].to_numpy(), [0.1, 0.9])
    intervals = {}
    for block, group in prior.groupby("block"):
        errors = group["error"].to_numpy()
        bounds = (
            np.quantile(errors, [0.1, 0.9])
            if len(errors) >= MIN_INTERVAL_CALIBRATION_DAYS
            else global_bounds
        )
        intervals[int(block)] = (float(bounds[0]), float(bounds[1]))

    measured_coverage, measured_blocks = _prior_interval_coverage(history, target)
    return intervals, {
        "available": bool(intervals),
        "coverage_pct": 80,
        "measured_coverage_pct": measured_coverage,
        "measured_coverage_blocks": measured_blocks,
        "calibration_days": calibration_days,
        "calibrated_through": f"{prior['date'].max():%Y-%m-%d}",
    }


def _risk(p: float) -> str:
    return "high" if p >= 0.7 else ("medium" if p >= 0.3 else "low")


def _prior_day_volume_summary(day: pd.DataFrame) -> dict:
    columns = ("buy_1d", "sell_1d", "mcv_1d")
    if len(day) != BPD or any(column not in day for column in columns):
        return {"bid_ratio": None, "uncleared_share": None}

    buy, sell, mcv = (pd.to_numeric(day[column], errors="coerce") for column in columns)
    bid_ratio = None
    if buy.notna().all() and sell.notna().all() and sell.sum() > 0:
        bid_ratio = _r(buy.sum() / sell.sum(), 2)

    uncleared_share = None
    if buy.notna().all() and mcv.notna().all() and buy.sum() > 0:
        uncleared_share = _r((buy.sum() - mcv.sum()) / buy.sum(), 2)

    return {"bid_ratio": bid_ratio, "uncleared_share": uncleared_share}


def _r(x, n=1):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), n)


# ------------------------------------------------------------------ tools
def get_day_forecast(date: str = None) -> dict:
    """Forecast for all 96 blocks of a day, summarised into 3-hour windows."""
    st, target, day = _day(date)
    day["win"] = day["block_of_day"] // 12
    windows = []
    for w, g in day.groupby("win"):
        b0 = int(g["block_of_day"].min())
        y_mean, p_mean = g["p_1d"].mean(), g["pred_price"].mean()
        cap_mean = g["p_cap"].mean()
        is_high_cap = bool(cap_mean > 0.85)
        windows.append({
            "window": f"{_label(b0)}-{_label(b0 + 12) if b0 + 12 < BPD else '24:00'}",
            "yesterday_mean_price": _r(y_mean, 0),
            "predicted_mean_price": _r(p_mean, 0),
            "display_price": PRICE_CAP if is_high_cap else _r(p_mean, 0),
            "is_high_cap_regime": is_high_cap,
            "expected_downside_rs": _r(PRICE_CAP - p_mean, 0) if is_high_cap else None,
            "expected_downside_pct": _r((p_mean / PRICE_CAP - 1) * 100, 1) if is_high_cap else None,
            "change_vs_yesterday_pct": _r((p_mean / y_mean - 1) * 100),
            "cap_risk_mean": _r(cap_mean, 2),
            "cap_risk_pct": _r(cap_mean * 100, 0),
            "cap_risk_level": _risk(cap_mean),
            "blocks_likely_at_cap_of_12": int((g["p_cap"] > 0.5).sum()),
            "blocks_likely_above_yesterday_of_12": int((g["p_rise"] > 0.5).sum()),
        })
    pos_wins = [w for w in windows if (w["change_vs_yesterday_pct"] or 0) > 0]
    neg_wins = [w for w in windows if (w["change_vs_yesterday_pct"] or 0) < 0]
    by_cap = sorted(windows, key=lambda w: w["cap_risk_mean"] or 0, reverse=True)
    by_price = sorted(windows, key=lambda w: w["predicted_mean_price"] or 0, reverse=True)
    window_highlights = {
        "positive_change_windows": [
            {"window": w["window"], "change_vs_yesterday_pct": w["change_vs_yesterday_pct"],
             "yesterday_mean_price": w["yesterday_mean_price"], "predicted_mean_price": w["predicted_mean_price"]}
            for w in pos_wins
        ],
        "negative_change_windows": [
            {"window": w["window"], "change_vs_yesterday_pct": w["change_vs_yesterday_pct"]}
            for w in neg_wins
        ],
        "largest_positive_window": max(pos_wins, key=lambda w: w["change_vs_yesterday_pct"])["window"] if pos_wins else None,
        "largest_negative_window": min(neg_wins, key=lambda w: w["change_vs_yesterday_pct"])["window"] if neg_wins else None,
        "high_cap_risk_windows": [w["window"] for w in windows if w["cap_risk_level"] == "high"],
        "top_cap_risk_windows": [{"window": w["window"], "cap_risk_pct": w["cap_risk_pct"]} for w in by_cap[:3]],
        "highest_price_window": by_price[0]["window"],
        "lowest_price_window": by_price[-1]["window"],
    }
    hi, lo = day.loc[day["pred_price"].idxmax()], day.loc[day["pred_price"].idxmin()]
    r0 = day.iloc[0]
    day_type = "Holiday" if bool(r0["is_holiday"]) else ("Weekend" if bool(r0["is_weekend"]) else "Weekday")
    morning_peak = float(day[(day["block_of_day"] >= 24) & (day["block_of_day"] < 36)]["pred_price"].mean())
    solar_noon = float(day[(day["block_of_day"] >= 44) & (day["block_of_day"] < 60)]["pred_price"].mean())
    solar_drop_rs = solar_noon - morning_peak
    solar_drop_pct = (solar_noon / morning_peak - 1) * 100 if morning_peak > 0 else 0.0
    prior_volume = _prior_day_volume_summary(day)
    fundamental_strip = {
        "day_type": f"{target.day_name()} ({day_type})",
        "solar_noon_mean_rs": _r(solar_noon, 0),
        "solar_noon_drop_rs": _r(solar_drop_rs, 0),
        "solar_noon_drop_pct": _r(solar_drop_pct, 1),
        "peak_delta_vs_yest_rs": _r(float(day["pred_price"].max() - day["p_1d"].max()), 0),
        "prior_day_bid_ratio": prior_volume["bid_ratio"],
        "prior_day_unmet_pct": (
            _r(prior_volume["uncleared_share"] * 100, 1)
            if prior_volume["uncleared_share"] is not None
            else None
        ),
    }
    return {
        "forecast_day": f"{target:%Y-%m-%d}",
        "data_end": str(st["data_end"]),
        "is_replay_of_past_day": bool(target <= st["data_end"].normalize()),
        "price_unit": "₹/MWh", "price_ceiling": PRICE_CAP,
        "day_summary": {
            "yesterday_mean_price": _r(day["p_1d"].mean(), 0),
            "predicted_mean_price": _r(day["pred_price"].mean(), 0),
            "expected_blocks_at_cap_of_96": _r(day["p_cap"].sum()),
            "highest_predicted_block": {"time": _label(int(hi["block_of_day"])), "price": _r(hi["pred_price"], 0),
                                        "cap_risk": _r(hi["p_cap"], 2), "cap_risk_pct": _r(hi["p_cap"] * 100, 0)},
            "lowest_predicted_block": {"time": _label(int(lo["block_of_day"])), "price": _r(lo["pred_price"], 0)},
        },
        "fundamental_strip": fundamental_strip,
        "window_highlights": window_highlights,
        "windows": windows,
        "uncertainty": day.attrs["uncertainty"],
        "notes": ["Forecast uses only information up to the end of the previous day.",
                  "Weather of the forecast day is not used (no weather-forecast data in this project).",
                  "Price bands use prior out-of-sample residuals and are empirical, not guaranteed ranges."],
    }


def get_block_forecast(time: str, date: str = None) -> dict:
    """Detail for one 15-minute block, with full TreeSHAP decomposition."""
    st, target, day = _day(date)
    h, m = (int(x) for x in time.strip().split(":")[:2])
    b = h * 4 + m // 15
    if not 0 <= b < BPD:
        raise ValueError("time must be between 00:00 and 23:45")
    row = day[day["block_of_day"] == b]
    r = row.iloc[0]

    raw_delta = float(st["reg"].predict(row[F_VOL])[0])
    uncapped_pred = float(r["p_1d"]) + raw_delta
    pred_price = min(uncapped_pred, PRICE_CAP)
    cap_clip_rs = round(pred_price - uncapped_pred, 2)

    contrib = st["reg"].predict(row[F_VOL], pred_contrib=True)[0]
    base_delta = float(contrib[-1])
    contribs = pd.Series(contrib[:-1], index=F_VOL)

    ranked = contribs.reindex(contribs.abs().sort_values(ascending=False).index)
    top_n = 8
    top_items = []
    for name, c in ranked.iloc[:top_n].items():
        v = row[name].iloc[0]
        top_items.append({
            "feature": name,
            "label": FEATURE_LABELS.get(name, name),
            "value": None if pd.isna(v) else round(float(v), 4),
            "value_formatted": _fmt_feature_val(name, v),
            "contribution_rs": round(float(c), 2),
        })

    other_sum = float(ranked.iloc[top_n:].sum())
    sum_positive = float(contribs[contribs > 0].sum())
    sum_negative = float(contribs[contribs < 0].sum())
    actual_delta = round(pred_price - float(r["p_1d"]), 2)

    drivers = [
        f"{item['label']} ({item['value_formatted']}): moves predicted change "
        f"{'up' if item['contribution_rs'] > 0 else 'down'} by ₹{abs(item['contribution_rs']):,.0f}"
        for item in top_items[:3]
    ]

    yesterday_at_ceiling = bool(r["p_1d"] >= PRICE_CAP - 1e-6)
    p_rise_val = None if yesterday_at_ceiling else _r(r["p_rise"], 2)

    day_type = "Holiday" if bool(r["is_holiday"]) else ("Weekend" if bool(r["is_weekend"]) else "Weekday")
    exogenous_context = {
        "weekday": target.day_name(),
        "day_type": day_type,
        "month": int(r["month"]),
        "yesterday_temp_mean_c": _r(r["y_temp_mean"], 1),
        "yesterday_temp_max_c": _r(r["y_temp_max"], 1),
        "yesterday_precip_mm": _r(r["y_precip_sum"], 1),
        "note": "Model uses target-day calendar plus D-1 realized Delhi weather; live next-day weather, grid demand, and RE forecasts are not ingested.",
    }

    ceiling_censoring_note = (
        "Yesterday's block cleared at the ₹10,000/MWh legal ceiling, so day-over-day change is mechanically bounded (Δ ≤ 0). "
        "A negative contribution from Yesterday's same-block price reflects ceiling censoring / mean-reversion rather than a bearish demand shock."
        if yesterday_at_ceiling else None
    )

    return {
        "forecast_day": f"{target:%Y-%m-%d}",
        "block": f"{_label(b)}–{_label(b + 1) if b + 1 < BPD else '24:00'}",
        "yesterday_same_block_price": _r(r["p_1d"], 0),
        "yesterday_at_ceiling": yesterday_at_ceiling,
        "predicted_price": _r(pred_price, 0),
        "predicted_delta": round(actual_delta, 1),
        "attribution_method": "TreeSHAP (LightGBM pred_contrib)",
        "base_delta": round(base_delta, 1),
        "sum_positive_drivers": round(sum_positive, 1),
        "sum_negative_drivers": round(sum_negative, 1),
        "other_features_count": int(len(ranked) - top_n),
        "other_features_net": round(other_sum, 1),
        "cap_clip_adjustment": round(cap_clip_rs, 1),
        "top_contributions": top_items,
        "cap_risk_probability": _r(r["p_cap"], 2),
        "cap_risk_level": _risk(r["p_cap"]),
        "probability_above_yesterday": p_rise_val,
        "key_drivers": drivers,
        "ceiling_censoring_note": ceiling_censoring_note,
        "exogenous_context": exogenous_context,
        "drivers_note": (
            f"TreeSHAP decomposition on LightGBM delta model: Yesterday ₹{float(r['p_1d']):,.0f} "
            f"+ baseline avg Δ (₹{base_delta:+,.0f}) + positive drivers (+₹{sum_positive:,.0f}) "
            f"+ negative drivers (₹{sum_negative:,.0f})"
            + (f" + ceiling clip (₹{cap_clip_rs:,.0f})" if abs(cap_clip_rs) >= 0.5 else "")
            + f" = ₹{pred_price:,.0f}."
        ),
    }


def get_market_context(date: str = None) -> dict:
    """Calendar of the target day plus what happened the day before (all known at bid time)."""
    st, target, day = _day(date)
    r = day.iloc[0]
    prior_volume = _prior_day_volume_summary(day)
    return {
        "forecast_day": f"{target:%Y-%m-%d}", "weekday": target.day_name(),
        "is_weekend": bool(r["is_weekend"]), "is_holiday": bool(r["is_holiday"]), "month": int(r["month"]),
        "yesterday_mean_price": _r(r["y_mean"], 0),
        "yesterday_share_of_blocks_at_cap": _r(r["y_cap_share"], 2),
        "last_7_days_avg_share_at_cap": _r(r["w_cap_share_7d"], 2),
        "yesterday_avg_buy_to_sell_bid_ratio": prior_volume["bid_ratio"],
        "yesterday_avg_share_of_demand_unmet": prior_volume["uncleared_share"],
        "meaning": "buy_to_sell_ratio above 1 means buyers bid for more power than sellers offered; "
                   "uncleared share is total purchase bids minus MCV, divided by total purchase bids.",
    }


def _binary_cm(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    tp = int(np.sum((y_true == 1) & (y_pred == 1)))
    fp = int(np.sum((y_true == 0) & (y_pred == 1)))
    fn = int(np.sum((y_true == 1) & (y_pred == 0)))
    tn = int(np.sum((y_true == 0) & (y_pred == 0)))
    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) > 0 else 0.0
    return {
        "eligible_blocks": int(len(y_true)),
        "total_events": int(np.sum(y_true == 1)),
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision_pct": round(prec * 100, 1),
        "recall_pct": round(rec * 100, 1),
        "f1_pct": round(f1 * 100, 1),
    }


def get_reliability() -> dict:
    """How well the models did on days they never trained on (the last 15% of days in the data)."""
    if "rel" in _cache:
        return _cache["rel"]
    st = _state()
    d = st["frame"].dropna(subset=NEEDS_NO_NAN + BASELINES + ["target_price"])
    days = sorted(d["date"].unique())
    test_days = days[int(len(days) * 0.85):]
    t = d[d["date"].isin(test_days)]
    y, ref = t["target_price"].values, t["p_1d"].values
    ref_7d = t["b_same_block_7d"].values
    price = np.minimum(ref + st["reg"].predict(t[F_VOL]), PRICE_CAP)
    p_cap, p_rise = st["cap"].predict(t[F_CAP]), st["rise"].predict(t[FEATURES])
    cap_now, cap_prev = y >= PRICE_CAP - 1e-6, ref >= PRICE_CAP - 1e-6

    rp = ~cap_prev                                   # blocks where a rise was possible
    up_true = y > ref
    up_pred = p_rise > 0.5
    acc_dir = float((up_pred[rp] == up_true[rp]).mean())
    rise_rate = float(up_true[rp].mean())
    maj_acc = max(rise_rate, 1.0 - rise_rate)
    maj_label = "always rises" if rise_rate >= 0.5 else "never rises"

    jumps, falls = (~cap_prev) & cap_now, cap_prev & (~cap_now)
    jumps_cm = _binary_cm(cap_now[~cap_prev].astype(int), (p_cap[~cap_prev] > 0.5).astype(int))
    falls_cm = _binary_cm((~cap_now)[cap_prev].astype(int), (p_cap[cap_prev] <= 0.5).astype(int))

    bins = [0.0, 0.2, 0.4, 0.6, 0.8, 1.0001]
    cal = []
    ece_acc = 0.0
    n_total = len(t)
    for lo, hi in zip(bins[:-1], bins[1:]):
        m = (p_cap >= lo) & (p_cap < hi)
        cnt = int(m.sum())
        hi_disp = min(hi, 1.0)
        midpoint = round((lo + hi_disp) / 2, 2)
        if m.any():
            actual_share = float(cap_now[m].mean())
            mean_pred = float(p_cap[m].mean())
            ece_acc += (cnt / n_total) * abs(actual_share - mean_pred)
            gap_pp = round((actual_share - mean_pred) * 100, 1)
        else:
            actual_share, mean_pred, gap_pp = None, None, None
        cal.append({
            "predicted_cap_probability": f"{lo:.1f}–{hi_disp:.1f}",
            "bin_midpoint": midpoint,
            "mean_predicted_prob": _r(mean_pred, 3),
            "blocks": cnt,
            "share_actually_at_cap": _r(actual_share, 3),
            "calibration_gap_pp": gap_pp,
        })

    brier_score = float(np.mean((p_cap - cap_now.astype(float)) ** 2))
    mae_m, mae_1d, mae_7d = np.abs(price - y).mean(), np.abs(ref - y).mean(), np.abs(ref_7d - y).mean()
    rmse_m = np.sqrt(((price - y) ** 2).mean())
    rmse_1d = np.sqrt(((ref - y) ** 2).mean())
    rmse_7d = np.sqrt(((ref_7d - y) ** 2).mean())
    mae_chg_1d = (mae_m / mae_1d - 1) * 100
    rmse_chg_1d = (rmse_m / rmse_1d - 1) * 100

    n_transitions = int(jumps.sum() + falls.sum())
    trans_pct = n_transitions / max(n_total, 1) * 100

    out = {
        "evaluated_on": f"{test_days[0]:%Y-%m-%d} to {test_days[-1]:%Y-%m-%d} ({len(test_days)} days, n={n_total:,} blocks)",
        "test_blocks": n_total,
        "price_mae_model": _r(mae_m, 0),
        "price_mae_same_block_yesterday": _r(mae_1d, 0),
        "price_mae_same_block_7d": _r(mae_7d, 0),
        "price_rmse_model": _r(rmse_m, 0),
        "price_rmse_same_block_yesterday": _r(rmse_1d, 0),
        "price_rmse_same_block_7d": _r(rmse_7d, 0),
        "price_mae_change_vs_same_block_yesterday_pct": _r(mae_chg_1d),
        "price_rmse_change_vs_same_block_yesterday_pct": _r(rmse_chg_1d),
        "price_mae_change_vs_same_block_7d_pct": _r((mae_m / mae_7d - 1) * 100),
        "price_rmse_change_vs_same_block_7d_pct": _r((rmse_m / rmse_7d - 1) * 100),
        "direction_n_rise_possible": int(rp.sum()),
        "direction_accuracy_where_rise_possible": _r(acc_dir, 3),
        "direction_accuracy_majority_baseline": _r(maj_acc, 3),
        "direction_majority_class_label": maj_label,
        "direction_lift_pp": _r((acc_dir - maj_acc) * 100, 1),
        "direction_accuracy_rule_never_rises_where_rise_possible": _r((~up_true[rp]).mean(), 3),
        "jumps_onto_cap_total": int(jumps.sum()),
        "jumps_onto_cap_caught_pct": jumps_cm["recall_pct"],
        "falls_off_cap_total": int(falls.sum()),
        "falls_off_cap_caught_pct": falls_cm["recall_pct"],
        "cap_jumps_metrics": jumps_cm,
        "cap_falls_metrics": falls_cm,
        "brier_score": _r(brier_score, 4),
        "ece": _r(ece_acc, 4),
        "cap_probability_calibration": cal,
        "rmse_vs_mae_note": (
            f"{n_transitions:,} cap transitions ({trans_pct:.1f}% of {n_total:,} blocks) produce large tail errors on naive persistence, "
            f"driving the sharp RMSE improvement ({rmse_chg_1d:+.1f}%) while median/MAE moves modestly ({mae_chg_1d:+.1f}%)."
        ),
        "seasonal_coverage_note": (
            f"Out-of-sample test spans {test_days[0]:%Y-%m-%d} to {test_days[-1]:%Y-%m-%d} (monsoon, post-monsoon, and early winter) — "
            "it does not test India's peak April–June summer demand crunch."
        ),
        "leakage_audit_note": (
            "No DAM/RTM look-ahead past 12:00 D-1: all price, bid-ratio, and unmet-demand features use D-1 or earlier DAM auction blocks "
            "(cleared on D-2 before the 12:00 PM D-1 bid cutoff). Caveat: D-1 weather aggregates (y_temp_mean/max, y_precip_sum) span 00:00–23:45 D-1."
        ),
    }
    _cache["rel"] = out
    return out