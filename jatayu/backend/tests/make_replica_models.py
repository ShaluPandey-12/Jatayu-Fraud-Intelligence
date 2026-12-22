"""Builds REPLICA models that use exactly the pipelines and feature schemas from your Sparkov and IEEE-CIS notebooks
(trained on small synthetic data) and saves them in the notebook's package format. Used only by the tests, to prove
the loader/adapters work with your real model format. It does NOT replace your real trained models."""
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import SGDClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.adapters import DEFAULT_COLS  # noqa: E402


def sparkov(out):
    rng = np.random.default_rng(1)
    n = 20000
    cats = ["shopping_net", "misc_net", "grocery_pos", "gas_transport", "home", "travel", "food_dining"]
    df = pd.DataFrame({
        "merchant": rng.choice([f"fraud_M{i}" for i in range(40)], n), "category": rng.choice(cats, n),
        "amt": rng.lognormal(3.8, 1.1, n), "gender": rng.choice(["M", "F"], n),
        "state": rng.choice(["TX", "NY", "CA", "FL", "SC"], n), "city_pop": rng.integers(1000, 3e6, n),
        "job": rng.choice([f"job{i}" for i in range(20)], n), "transaction_hour": rng.integers(0, 24, n),
        "transaction_day": rng.integers(1, 29, n), "transaction_month": rng.integers(1, 13, n),
        "transaction_weekday": rng.integers(0, 7, n), "customer_age": rng.uniform(18, 80, n),
        "merchant_distance_km": rng.uniform(0, 150, n)})
    df["is_weekend"] = (df["transaction_weekday"] >= 5).astype(int)
    df["log_amount"] = np.log1p(df["amt"])
    df = df[DEFAULT_COLS["sparkov"]]
    z = 0.9 * (df["amt"] > 400) + 0.8 * df["category"].isin(["shopping_net", "misc_net"]) + 0.7 * (df["transaction_hour"] >= 22) - 4.2
    y = (rng.random(n) < 1 / (1 + np.exp(-z * 1.6))).astype(int)
    num = df.select_dtypes(include=np.number).columns.tolist()
    cat = df.select_dtypes(include=["object", "category"]).columns.tolist()
    pre = ColumnTransformer([
        ("num", Pipeline([("imputer", SimpleImputer(strategy="median")), ("scaler", StandardScaler())]), num),
        ("cat", Pipeline([("imputer", SimpleImputer(strategy="most_frequent")),
                          ("encoder", OneHotEncoder(handle_unknown="ignore", min_frequency=100))]), cat)])
    m = Pipeline([("preprocessor", pre), ("classifier", SGDClassifier(loss="log_loss", class_weight="balanced",
                                                                       max_iter=100, tol=1e-3, random_state=42))])
    m.fit(df, y)
    joblib.dump({"model": m, "threshold": 0.8752, "feature_columns": df.columns.tolist()}, out / "sparkov_model.pkl")


def ieee(out):
    rng = np.random.default_rng(2)
    n = 12000
    cols = DEFAULT_COLS["ieee"]
    df = pd.DataFrame({
        "TransactionDT": rng.integers(86400, 15e6, n), "TransactionAmt": rng.lognormal(4.2, 1.0, n),
        "ProductCD": rng.choice(list("WCHRS"), n, p=[.6, .1, .1, .1, .1]), "card1": rng.integers(1000, 18000, n),
        "card2": rng.integers(100, 600, n).astype(float), "card4": rng.choice(["visa", "mastercard", None], n),
        "card6": rng.choice(["debit", "credit"], n), "addr1": rng.integers(100, 500, n).astype(float),
        "P_emaildomain": rng.choice(["gmail.com", "yahoo.com", None], n), "R_emaildomain": rng.choice(["gmail.com", None], n),
        "DeviceType": rng.choice(["mobile", "desktop", None], n), "DeviceInfo": rng.choice(["Windows", "iOS Device", None], n),
        "id_01": rng.normal(-5, 3, n), "id_02": rng.normal(1e5, 5e4, n), "id_05": rng.normal(0, 2, n), "id_06": rng.normal(-5, 3, n),
        "id_12": rng.choice(["NotFound", "Found", None], n), "id_15": rng.choice(["New", "Found", None], n),
        "id_30": rng.choice(["Windows 10", "iOS 11", None], n), "id_31": rng.choice(["chrome 62", "safari", None], n),
        "id_33": rng.choice(["1920x1080", None], n)})[cols]
    z = 0.8 * (df["TransactionAmt"] > 150) + 0.9 * (df["DeviceType"] == "mobile") + 0.5 * (df["ProductCD"] == "C") - 2.5
    y = (rng.random(n) < 1 / (1 + np.exp(-z * 1.4))).astype(int)
    cat = df.select_dtypes(include=["object", "category"]).columns.tolist()
    num = df.select_dtypes(include=["number"]).columns.tolist()
    pre = ColumnTransformer([
        ("cat", Pipeline([("imputer", SimpleImputer(strategy="constant", fill_value="Missing")),
                          ("encoder", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1))]), cat),
        ("num", Pipeline([("imputer", SimpleImputer(strategy="median"))]), num)])
    m = Pipeline([("preprocessor", pre), ("classifier", RandomForestClassifier(
        n_estimators=40, max_depth=12, min_samples_leaf=2, class_weight="balanced", random_state=42, n_jobs=-1))])
    m.fit(df, y)
    joblib.dump({"model": m, "threshold": 0.5, "feature_columns": cols}, out / "ieee_model.pkl")


def build(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    sparkov(out)
    ieee(out)


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "replica_models")
