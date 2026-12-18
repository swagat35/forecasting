"""
Calibrate the trader-agent thresholds.

Question: does the agent's "move vs recent error" rule actually separate
reliable direction calls from noise?

Method (no look-ahead):
  - Predict with the saved LightGBM model on the validation + test periods.
  - For each row t, "recent error" = mean absolute % error of the model's
    forecasts for the previous 96 blocks (24h), all of which are already known
    at time t.
  - ratio = |predicted move %| / recent error %
  - Bucket rows by ratio and by the agent's act/monitor/wait status, then
    measure directional accuracy in each bucket.

Pick thresholds using the VALIDATION table, then report the TEST table.
Choosing thresholds by looking at the test set would leak.

Run:  uv run python -m src.agent.calibrate
"""

from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from src.agent import rules
from src.models.evaluate import time_aware_split
from src.models.lightgbm_model import MODEL_PATH, get_feature_columns, load_training_data

WINDOW = 96  # 24h of 15-minute blocks
EDGES = [0, 0.25, 0.5, 1.0, 2.0, np.inf]


def build_eval_frame(df: pd.DataFrame, model, features: list) -> pd.DataFrame:
    out = df[["timestamp", "price", "target_price"]].copy()
    out["pred"] = model.predict(df[features])
    out["abs_pct_err"] = (out["target_price"] - out["pred"]).abs() / out["target_price"] * 100

    # error over the previous 96 blocks only (shift(1): row t's own error is not yet known)
    out["recent_err"] = out["abs_pct_err"].rolling(WINDOW).mean().shift(1)
    out = out.dropna(subset=["recent_err"]).copy()

    out["move_pct"] = (out["pred"] - out["price"]) / out["price"] * 100
    out["ratio"] = out["move_pct"].abs() / out["recent_err"]

    pred_up = out["pred"] > out["price"]
    true_up = out["target_price"] > out["price"]
    out["correct"] = pred_up == true_up

    out["confidence"] = out["recent_err"].apply(rules.classify_confidence)
    out["direction"] = [rules.classify_direction(p, q)[0] for p, q in zip(out["price"], out["pred"])]
    out["status"] = [
        rules.classify_watchlist_status(d, c, r)
        for d, c, r in zip(out["direction"], out["confidence"], out["ratio"])
    ]
    return out


def summarize(group: pd.DataFrame) -> pd.Series:
    return pd.Series({
        "n": len(group),
        "dir_accuracy_%": group["correct"].mean() * 100,
        "mean_abs_move_%": group["move_pct"].abs().mean(),
    })


def report(name: str, ev: pd.DataFrame) -> None:
    print(f"\n{'=' * 8} {name}  (n={len(ev)}, overall directional accuracy {ev['correct'].mean() * 100:.1f}%) {'=' * 8}")

    ev = ev.copy()
    ev["ratio_bucket"] = pd.cut(ev["ratio"], bins=EDGES, right=False)
    print("\nBy move-to-error ratio:")
    print(ev.groupby("ratio_bucket", observed=True).apply(summarize, include_groups=False).round(1).to_string())

    print("\nBy agent status (current thresholds):")
    order = [s for s in ["act", "monitor", "wait"] if s in set(ev["status"])]
    print(ev.groupby("status").apply(summarize, include_groups=False).loc[order].round(1).to_string())

    small = ev.groupby("status").size()
    for status, n in small.items():
        if n < 100:
            print(f"  note: '{status}' has only {n} rows -- treat its accuracy as indicative, not precise")


if __name__ == "__main__":
    df = load_training_data()
    train, val, test = time_aware_split(df, train_frac=0.7, val_frac=0.15)

    features = get_feature_columns(df)
    model = lgb.Booster(model_file=str(MODEL_PATH))

    both = pd.concat([val, test]).reset_index(drop=True)
    ev_all = build_eval_frame(both, model, features)

    test_start = test["timestamp"].min()
    ev_val = ev_all[ev_all["timestamp"] < test_start]
    ev_test = ev_all[ev_all["timestamp"] >= test_start]

    report("VALIDATION (use this to choose thresholds)", ev_val)
    report("TEST (report this)", ev_test)

    print("""
How to read this:
  - If directional accuracy RISES as the ratio bucket increases, the rule works:
    large moves relative to recent error are more trustworthy than small ones.
  - If 'act' accuracy is not clearly above 'wait' accuracy, change ACT_MIN_RATIO /
    MONITOR_MIN_RATIO in rules.py based on the VALIDATION table, then re-read TEST.
  - If accuracy is flat across buckets, the rule adds no information; say so honestly.
""")