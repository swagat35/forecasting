"""
Rule-based signal logic used by the trader agent.

Takes a trained model's prediction and turns it into a structured signal:
direction, expected move, confidence, key drivers, and watchlist status.
No LLM here -- deterministic, repeatable rules. The LLM agent (explain.py)
only explains the signal this module produces.

Key rule: a signal is only actionable if the predicted move is large
relative to the model's own recent error. A forecast of -2% from a model
that is typically off by 5% is noise, however "confident" the error looks.
"""

from dataclasses import dataclass
import numpy as np
import pandas as pd


@dataclass
class TraderSignal:
    timestamp: pd.Timestamp
    current_price: float
    predicted_price: float
    direction: str                 # "rise" | "fall" | "flat"
    expected_change_pct: float
    confidence: str                # "high" | "medium" | "low"  (from recent error level)
    key_drivers: list
    watchlist_status: str          # "act" | "monitor" | "wait"
    summary: str
    recent_error_pct: float = float("nan")
    move_to_error_ratio: float = float("nan")   # |expected move| / recent error


# Thresholds -- tune using your evaluation results and risk appetite.
FLAT_THRESHOLD_PCT = 1.0       # below this %, call it "flat" not rise/fall
HIGH_CONF_ERROR_PCT = 5.0      # recent MAPE <= this -> "high" confidence
MED_CONF_ERROR_PCT = 12.0      # recent MAPE <= this -> "medium", else "low"
ACT_MIN_RATIO = 1.0            # act only if |expected move| >= 1.0x recent error
MONITOR_MIN_RATIO = 0.5        # monitor if |expected move| >= 0.5x recent error


def compute_recent_error_pct(recent_actuals: np.ndarray, recent_preds: np.ndarray) -> float:
    """Rolling MAPE over the model's most recent known predictions (e.g. last 96 blocks = 24h)."""
    mask = np.abs(recent_actuals) > 1e-6
    if mask.sum() == 0:
        return float("nan")
    return float(np.mean(np.abs((recent_actuals[mask] - recent_preds[mask]) / recent_actuals[mask])) * 100)


def classify_confidence(recent_error_pct: float) -> str:
    if np.isnan(recent_error_pct):
        return "low"
    if recent_error_pct <= HIGH_CONF_ERROR_PCT:
        return "high"
    elif recent_error_pct <= MED_CONF_ERROR_PCT:
        return "medium"
    return "low"


def classify_direction(current_price: float, predicted_price: float) -> tuple:
    change_pct = (predicted_price - current_price) / current_price * 100
    if abs(change_pct) < FLAT_THRESHOLD_PCT:
        return "flat", change_pct
    return ("rise" if change_pct > 0 else "fall"), change_pct


def classify_watchlist_status(direction: str, confidence: str, ratio: float) -> str:
    """
    act     : high confidence AND the move is at least as large as the model's typical error
    monitor : at least medium confidence AND the move is at least half the typical error
    wait    : everything else (flat, low confidence, or move smaller than the noise)
    """
    if direction == "flat" or confidence == "low" or np.isnan(ratio):
        return "wait"
    if confidence == "high" and ratio >= ACT_MIN_RATIO:
        return "act"
    if ratio >= MONITOR_MIN_RATIO:
        return "monitor"
    return "wait"


def build_summary(direction: str, change_pct: float, confidence: str, status: str, ratio: float) -> str:
    if direction == "flat":
        return "No strong signal, wait for more data."
    base = f"Possible {direction} ({change_pct:+.1f}%)"
    if status == "act":
        return f"Price likely to {direction} ({change_pct:+.1f}%) next interval -- high confidence, move is {ratio:.1f}x the model's recent error."
    if status == "monitor":
        return f"{base} -- move is only {ratio:.1f}x the model's recent error, so monitor rather than act."
    if confidence == "low":
        return f"{base}, but the model's recent error is high -- avoid acting on this alone."
    return f"{base}, but the expected move is smaller than the model's typical error ({ratio:.1f}x) -- treat as noise, wait."


def generate_signal(
    timestamp: pd.Timestamp,
    current_price: float,
    predicted_price: float,
    recent_actuals: np.ndarray,
    recent_preds: np.ndarray,
    top_features: list = None,
) -> TraderSignal:
    direction, change_pct = classify_direction(current_price, predicted_price)
    recent_error_pct = compute_recent_error_pct(recent_actuals, recent_preds)
    confidence = classify_confidence(recent_error_pct)
    ratio = abs(change_pct) / recent_error_pct if recent_error_pct and not np.isnan(recent_error_pct) else float("nan")
    status = classify_watchlist_status(direction, confidence, ratio)
    summary = build_summary(direction, change_pct, confidence, status, ratio)

    return TraderSignal(
        timestamp=timestamp,
        current_price=current_price,
        predicted_price=predicted_price,
        direction=direction,
        expected_change_pct=change_pct,
        confidence=confidence,
        key_drivers=top_features or [],
        watchlist_status=status,
        summary=summary,
        recent_error_pct=recent_error_pct,
        move_to_error_ratio=ratio,
    )


if __name__ == "__main__":
    rng = np.random.default_rng(0)
    actuals = rng.uniform(3000, 6000, 96)
    preds = actuals * (1 + rng.normal(0, 0.055, 96))   # ~4.4% error, like your real run

    for pred in (3321.9, 3000.0):   # -2.2% move vs -11.6% move, current 3396.2
        s = generate_signal(pd.Timestamp("2026-12-03 00:00:00"), 3396.2, pred, actuals, preds)
        print(f"{s.expected_change_pct:+.1f}% | err {s.recent_error_pct:.1f}% | ratio {s.move_to_error_ratio:.2f} -> {s.watchlist_status}: {s.summary}")