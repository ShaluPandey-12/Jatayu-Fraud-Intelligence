"""
Train the PaySim model and save it in the same package format the other notebooks use.

Use this ONLY if you cannot re-export your own PaySim notebook model. On Kaggle (PaySim dataset attached):

    !python train_paysim.py --csv /kaggle/input/<paysim-folder>/PS_20174392719_1491204439457_log.csv

then download paysim_model.pkl into backend/models/.
`--demo` trains on a small synthetic PaySim-shaped file so you can check the script runs.
"""
import argparse

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

FEATURES = ["step", "type", "amount", "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest",
            "errorBalanceOrig", "errorBalanceDest"]
NUMERIC = [f for f in FEATURES if f != "type"]


def demo_frame(n=60000, seed=0):
    rng = np.random.default_rng(seed)
    types = rng.choice(["PAYMENT", "TRANSFER", "CASH_OUT", "CASH_IN", "DEBIT"], n, p=[.35, .09, .35, .2, .01])
    amount = rng.lognormal(9, 1.3, n)
    old_o = amount * rng.uniform(1, 3, n)
    fraud = ((np.isin(types, ["TRANSFER", "CASH_OUT"])) & (rng.random(n) < 0.02)).astype(int)
    amount = np.where(fraud == 1, old_o, amount)  # fraud drains the account
    new_o = np.where(fraud == 1, 0, old_o - amount)
    return pd.DataFrame({"step": rng.integers(1, 700, n), "type": types, "amount": amount, "oldbalanceOrg": old_o,
                         "newbalanceOrig": new_o, "oldbalanceDest": rng.uniform(0, 1e5, n),
                         "newbalanceDest": rng.uniform(0, 1e5, n), "isFraud": fraud})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--out", default="paysim_model.pkl")
    a = ap.parse_args()
    df = demo_frame() if a.demo else pd.read_csv(a.csv)
    df["errorBalanceOrig"] = df["newbalanceOrig"] + df["amount"] - df["oldbalanceOrg"]
    df["errorBalanceDest"] = df["oldbalanceDest"] + df["amount"] - df["newbalanceDest"]
    df = df.sort_values("step").reset_index(drop=True)
    cut = int(len(df) * 0.8)  # chronological split
    X, y = df[FEATURES], df["isFraud"].astype(int)
    pre = ColumnTransformer([("cat", OneHotEncoder(handle_unknown="ignore"), ["type"]), ("num", "passthrough", NUMERIC)])
    model = Pipeline([("preprocessor", pre),
                      ("classifier", HistGradientBoostingClassifier(max_iter=150, learning_rate=0.1, class_weight="balanced",
                                                                   random_state=42))])
    model.fit(X.iloc[:cut], y.iloc[:cut])
    p = model.predict_proba(X.iloc[cut:])[:, 1]
    prec, rec, thr = precision_recall_curve(y.iloc[cut:], p)
    f1 = 2 * prec[:-1] * rec[:-1] / (prec[:-1] + rec[:-1] + 1e-10)
    best = float(thr[int(np.argmax(f1))])
    print(f"PR-AUC {average_precision_score(y.iloc[cut:], p):.4f}  ROC-AUC {roc_auc_score(y.iloc[cut:], p):.4f}  "
          f"threshold {best:.4f}  best F1 {f1.max():.4f}")
    joblib.dump({"model": model, "threshold": best, "feature_columns": FEATURES}, a.out, compress=3)
    print("saved", a.out)


if __name__ == "__main__":
    main()
