"""Loads your 3 Kaggle-trained models and scores transactions in batches.

Accepted file formats (joblib or pickle):
  * the dict package from the Sparkov notebook: {"model": Pipeline, "threshold": float, "feature_columns": [...]}
  * a bare sklearn Pipeline / estimator (threshold defaults to 0.5)

Each model's probability is re-centred on ITS OWN tuned decision threshold, so a score of 0.5 always means
"right at the model's decision boundary" (Sparkov's tuned threshold is 0.875, IEEE's 0.5).
"""
import pickle

import joblib
import numpy as np
import pandas as pd

from .adapters import ADAPTERS, CATEGORICAL, DEFAULT_COLS
from .config import MODEL_FILES, MODELS_DIR, USE_ML_MODELS

# transaction type -> [(model, blend weight)]
ROUTE = {
    "TRANSFER": [("paysim", 1.0)], "CASH_OUT": [("paysim", 1.0)], "PAYMENT": [("paysim", 1.0)],
    "DEBIT": [("paysim", 1.0)], "CASH_IN": [("paysim", 1.0)],
    "CARD_PURCHASE": [("sparkov", 1.0)],
    "ONLINE_PURCHASE": [("ieee", 0.6), ("sparkov", 0.4)],
}


def normalise(p, thr):
    thr = min(max(thr, 0.01), 0.99)
    return 0.5 * p / thr if p < thr else 0.5 + 0.5 * (p - thr) / (1 - thr)


def heuristic_model_score(f):
    """Used only when a trained model file is missing, so the demo never breaks."""
    s = 0.5 * min(max(f["amount_z"], 0) / 6.0, 1)
    s += 0.3 * min(f["balance_drain"] / 0.8, 1)
    s += 0.1 * (1 if f["is_international"] else 0)
    s += 0.1 * (1 if f["new_device"] else 0)
    return min(s, 1.0)


def expected_columns(model):
    for obj in (model, getattr(model, "steps", [[None, None]])[0][1] if hasattr(model, "steps") else None):
        if obj is not None and hasattr(obj, "feature_names_in_"):
            return list(obj.feature_names_in_)
    for getter in (lambda m: m.get_booster().feature_names, lambda m: m.booster_.feature_name(),
                   lambda m: m.feature_names):
        try:
            names = getter(model)
            if names:
                return list(names)
        except Exception:  # noqa: BLE001
            pass
    return None


class LoadedModel:
    def __init__(self, name, estimator, threshold, columns, path):
        self.name, self.estimator, self.threshold, self.columns, self.path = name, estimator, threshold, columns, path


class ModelRegistry:
    def __init__(self):
        self.models = {}
        self.status = {}
        self.errors = {}
        self.load()

    # ------------------------------------------------------------------ loading
    def load(self):
        self.models.clear()
        self.errors.clear()
        for name, candidates in MODEL_FILES.items():
            if not USE_ML_MODELS:
                self.status[name] = "disabled (USE_ML_MODELS=false)"
                continue
            path = next((MODELS_DIR / c for c in candidates if (MODELS_DIR / c).exists()), None)
            if path is None:
                self.status[name] = f"missing: put the file at models/{candidates[0]}"
                continue
            try:
                self.models[name] = self._load_file(name, path)
                m = self.models[name]
                self.status[name] = f"loaded ({path.name}, threshold {m.threshold:.3f}, {len(m.columns)} features)"
            except Exception as e:  # noqa: BLE001
                self.status[name] = f"error loading {path.name}: {str(e)[:160]}"

    @staticmethod
    def _load_file(name, path):
        try:
            obj = joblib.load(path)
        except Exception:  # noqa: BLE001
            with open(path, "rb") as fh:
                obj = pickle.load(fh)
        thr, cols = 0.5, None
        if isinstance(obj, dict):
            est = obj.get("model") or obj.get("pipeline") or obj.get("estimator")
            thr = float(obj.get("threshold", 0.5))
            cols = obj.get("feature_columns")
        else:
            est = obj
        if est is None or not hasattr(est, "predict"):
            raise ValueError("file does not contain a fitted model")
        cols = list(cols) if cols else (expected_columns(est) or DEFAULT_COLS[name])
        return LoadedModel(name, est, thr, cols, path)

    # ------------------------------------------------------------------ inference
    @staticmethod
    def _frame(lm, rows):
        data = {c: [r.get(c, np.nan) for r in rows] for c in lm.columns}
        df = pd.DataFrame(data, columns=lm.columns)
        cats = CATEGORICAL.get(lm.name, set())
        for c in lm.columns:
            if c in cats:
                df[c] = df[c].astype(object)
            else:
                df[c] = pd.to_numeric(df[c], errors="coerce")
        return df

    @staticmethod
    def _proba(est, X):
        if hasattr(est, "predict_proba"):
            p = np.asarray(est.predict_proba(X))
            return p[:, 1] if p.ndim == 2 and p.shape[1] > 1 else p.ravel()
        if hasattr(est, "decision_function"):
            return 1 / (1 + np.exp(-np.asarray(est.decision_function(X))))
        return np.clip(np.ravel(est.predict(X)).astype(float), 0, 1)

    def predict_batch(self, items):
        """items = [(txn, acct, behavior_features)] -> [{"score","name","detail"}] aligned with input."""
        n = len(items)
        per_model = {}  # name -> (indices, probabilities)
        for name, lm in self.models.items():
            idx = [i for i, (t, _, _) in enumerate(items) if any(m == name for m, _ in ROUTE.get(t["txn_type"], []))]
            if not idx:
                continue
            try:
                rows = [ADAPTERS[name](items[i][0], items[i][1]) for i in idx]
                per_model[name] = (idx, self._proba(lm.estimator, self._frame(lm, rows)))
            except Exception as e:  # noqa: BLE001
                self.errors[name] = str(e)[:300]
        probs = {name: dict(zip(idx, p)) for name, (idx, p) in per_model.items()}
        out = []
        for i, (txn, _acct, f) in enumerate(items):
            parts, detail = [], {}
            for name, w in ROUTE.get(txn["txn_type"], []):
                if name in probs and i in probs[name]:
                    p, thr = float(probs[name][i]), self.models[name].threshold
                    s = normalise(p, thr)
                    parts.append((name, w, s))
                    detail[name] = {"probability": round(p, 4), "threshold": round(thr, 4), "score": round(s, 4)}
            if parts:
                score = sum(w * s for _, w, s in parts) / sum(w for _, w, _ in parts)
                out.append({"score": float(score), "name": "+".join(n for n, _, _ in parts), "detail": detail})
            else:
                out.append({"score": heuristic_model_score(f), "name": "heuristic", "detail": {}})
        return out

    # ------------------------------------------------------------------ explainability
    def explain(self, txn, acct, top=8):
        """Model-agnostic local explanation by occlusion: blank each feature (the notebook's imputer then uses the
        typical training value) and measure how much the fraud probability falls. Positive = pushed toward fraud."""
        best = None
        for name, _w in ROUTE.get(txn["txn_type"], []):
            lm = self.models.get(name)
            if lm is None:
                continue
            row = ADAPTERS[name](txn, acct)
            variants = [{c: row.get(c, np.nan) for c in lm.columns}]
            cols = [c for c in lm.columns if not _isnan(variants[0][c])]
            for c in cols:
                v = dict(variants[0])
                v[c] = np.nan
                variants.append(v)
            try:
                p = self._proba(lm.estimator, self._frame(lm, variants))
            except Exception:  # noqa: BLE001
                continue
            base = float(p[0])
            contrib = [{"feature": c, "value": _display(variants[0][c]), "contribution": round(base - float(p[i + 1]), 4)}
                       for i, c in enumerate(cols)]
            contrib.sort(key=lambda d: abs(d["contribution"]), reverse=True)
            res = {"model": name, "probability": round(base, 4), "threshold": round(lm.threshold, 4),
                   "features": contrib[:top]}
            if best is None or res["probability"] / max(lm.threshold, 1e-6) > best["probability"] / max(best["threshold"], 1e-6):
                best = res
        return best


def _isnan(v):
    return v is None or (isinstance(v, float) and np.isnan(v))


def _display(v):
    if isinstance(v, float):
        return round(v, 3)
    return v


registry = ModelRegistry()
