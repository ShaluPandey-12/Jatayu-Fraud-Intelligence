"""Check a saved model file before using it:   python scripts/inspect_model.py models/sparkov_model.pkl"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import joblib  # noqa: E402

from app.models_loader import expected_columns  # noqa: E402

obj = joblib.load(sys.argv[1])
if isinstance(obj, dict):
    print("package keys:", list(obj))
    model, thr, cols = obj.get("model"), obj.get("threshold"), obj.get("feature_columns")
else:
    model, thr, cols = obj, None, None
print("model type:", type(model).__name__)
print("decision threshold:", thr if thr is not None else "not saved (0.5 will be used)")
cols = cols or expected_columns(model)
print(f"features ({len(cols) if cols else '?'}):", cols or "unknown: edit DEFAULT_COLS in app/adapters.py")
