"""Unsupervised layer (Isolation Forest): flags behavior that is unusual compared with the bank's own data,
without needing fraud labels. This is how previously-unknown fraud patterns surface."""
import json

import numpy as np
from sklearn.ensemble import IsolationForest

from .db import fetch_all
from .features import anomaly_vector


class AnomalyDetector:
    def __init__(self):
        self.model = None
        self.ref = None

    @property
    def ready(self):
        return self.model is not None

    def fit(self, vectors):
        X = np.asarray(vectors, dtype=float)
        if len(X) < 50:
            self.model = None
            return False
        self.model = IsolationForest(n_estimators=150, contamination="auto", random_state=42, n_jobs=1).fit(X)
        self.ref = np.sort(-self.model.score_samples(X))  # higher = more anomalous
        return True

    def score(self, vectors):
        """0..1. Only the most anomalous ~10% of the reference data get a non-zero score."""
        n = len(vectors)
        if not self.ready or n == 0:
            return np.zeros(n)
        a = -self.model.score_samples(np.asarray(vectors, dtype=float))
        pct = np.searchsorted(self.ref, a, side="right") / len(self.ref)
        return np.clip((pct - 0.90) / 0.10, 0.0, 1.0)

    def fit_from_db(self):
        vecs = []
        for r in fetch_all("SELECT signals FROM transactions"):
            f = (json.loads(r["signals"] or "{}")).get("behavior")
            if f:
                vecs.append(anomaly_vector(f))
        return self.fit(vecs)


detector = AnomalyDetector()
