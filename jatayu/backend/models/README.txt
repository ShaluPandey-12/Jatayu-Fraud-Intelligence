Put your trained models in this folder:

  sparkov_model.pkl   (your Sparkov notebook saves "fraud_detection_model.pkl": just rename it, or keep the name - both work)
  ieee_model.pkl
  paysim_model.pkl

Accepted formats: the dict your Sparkov notebook saves {"model", "threshold", "feature_columns"}, or a bare scikit-learn Pipeline.

IEEE-CIS notebook: it trains but never saves. Add this as the LAST cell, run it, then download the file from Kaggle's Output tab:

    import joblib
    features = X_train.columns.tolist()
    joblib.dump({"model": model, "threshold": 0.5, "feature_columns": features},
                "/kaggle/working/ieee_model.pkl", compress=3)

PaySim: re-export from your PaySim notebook the same way, or train one with  python scripts/train_paysim.py --csv <PaySim csv>.

Check a file with:  python scripts/inspect_model.py models/ieee_model.pkl
Use the same scikit-learn version as Kaggle if loading fails (the error appears on the System page and at /api/system).
