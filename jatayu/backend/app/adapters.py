"""
Model adapters: turn one bank transaction into the exact feature row each trained model expects.

Each adapter builds a SUPERSET dict of candidate feature values; the loader then picks the columns the
loaded model was trained on (from the saved package, or the fitted pipeline's feature_names_in_). Anything the
bank data cannot provide is left as NaN, and the notebooks' own imputers fill it with the training median /
most-frequent / 'Missing' value, so a missing field never injects fake signal.

Schemas below come from the three Kaggle notebooks:
  Sparkov : merchant, category, amt, gender, state, city_pop, job, transaction_hour, transaction_day,
            transaction_month, transaction_weekday, is_weekend, customer_age, log_amount, merchant_distance_km
  IEEE-CIS: TransactionDT, TransactionAmt, ProductCD, card1, card2, card4, card6, addr1, P_emaildomain,
            R_emaildomain, DeviceType, DeviceInfo, id_01, id_02, id_05, id_06, id_12, id_15, id_30, id_31, id_33
  PaySim  : standard PaySim schema (step, type, amount, oldbalanceOrg, newbalanceOrig, oldbalanceDest, ...)
"""
import math

import numpy as np

from .config import AMOUNT_SCALE
from .features import haversine, parse_ts

NAN = np.nan
PAYSIM_TYPES = ["CASH_IN", "CASH_OUT", "DEBIT", "PAYMENT", "TRANSFER"]
SPARKOV_CATS = ["entertainment", "food_dining", "gas_transport", "grocery_net", "grocery_pos", "health_fitness",
                "home", "kids_pets", "misc_net", "misc_pos", "personal_care", "shopping_net", "shopping_pos", "travel"]

CATEGORICAL = {
    "sparkov": {"merchant", "category", "gender", "state", "job"},
    "ieee": {"ProductCD", "card4", "card6", "P_emaildomain", "R_emaildomain", "DeviceType", "DeviceInfo",
             "id_12", "id_15", "id_30", "id_31", "id_33"},
    "paysim": {"type"},
}

DEFAULT_COLS = {
    "sparkov": ["merchant", "category", "amt", "gender", "state", "city_pop", "job", "transaction_hour",
                "transaction_day", "transaction_month", "transaction_weekday", "is_weekend", "customer_age",
                "log_amount", "merchant_distance_km"],
    "ieee": ["TransactionDT", "TransactionAmt", "ProductCD", "card1", "card2", "card4", "card6", "addr1",
             "P_emaildomain", "R_emaildomain", "DeviceType", "DeviceInfo", "id_01", "id_02", "id_05", "id_06",
             "id_12", "id_15", "id_30", "id_31", "id_33"],
    "paysim": ["step", "type", "amount", "oldbalanceOrg", "newbalanceOrig", "oldbalanceDest", "newbalanceDest"],
}


def sparkov_row(txn, acct):
    k = AMOUNT_SCALE["sparkov"]
    t = parse_ts(txn["ts"])
    amt = float(txn["amount"]) * k
    hlat, hlon = acct.get("home_lat"), acct.get("home_lon")
    mlat, mlon = txn.get("lat"), txn.get("lon")
    dist = haversine(hlat, hlon, mlat, mlon) if None not in (hlat, hlon, mlat, mlon) else NAN
    cat = txn.get("category")
    merchant = txn.get("merchant")
    return {
        "merchant": f"fraud_{merchant}" if merchant else NAN,
        "category": cat if cat in SPARKOV_CATS else NAN,
        "amt": amt,
        "gender": acct.get("gender") or NAN,
        "state": acct.get("state") or NAN,
        "city_pop": acct.get("city_pop") or NAN,
        "job": acct.get("job") or NAN,
        "transaction_hour": t.hour, "transaction_day": t.day, "transaction_month": t.month,
        "transaction_weekday": t.weekday(), "is_weekend": int(t.weekday() >= 5),
        "customer_age": acct.get("age") or NAN,
        "log_amount": math.log1p(max(amt, 0)),
        "merchant_distance_km": dist,
    }


def ieee_row(txn, acct):
    """Only amount, product and device type are knowable from a bank feed. Everything else stays NaN so the
    notebook's imputers use training medians. TransactionDT is a competition-relative clock and card1/card2/addr1
    are anonymised ids, so they are deliberately left empty. Treat this model as a weak, device-aware signal."""
    k = AMOUNT_SCALE["ieee"]
    return {
        "TransactionDT": NAN,
        "TransactionAmt": float(txn["amount"]) * k,
        "ProductCD": "W",
        "DeviceType": txn.get("device_type") or NAN,
        "DeviceInfo": txn.get("device_info") or NAN,
    }


def paysim_row(txn, acct):
    k = AMOUNT_SCALE["paysim"]
    t = parse_ts(txn["ts"])
    ttype = txn["txn_type"] if txn["txn_type"] in PAYSIM_TYPES else "PAYMENT"
    amt = float(txn["amount"]) * k
    old_o, new_o = (txn.get("old_balance_org") or 0.0) * k, (txn.get("new_balance_org") or 0.0) * k
    old_d, new_d = (txn.get("old_balance_dest") or 0.0) * k, (txn.get("new_balance_dest") or 0.0) * k
    row = {
        "step": (t.day - 1) * 24 + t.hour + 1, "type": ttype, "amount": amt,
        "oldbalanceOrg": old_o, "newbalanceOrig": new_o, "oldbalanceDest": old_d, "newbalanceDest": new_d,
        "errorBalanceOrig": new_o + amt - old_o, "errorBalanceDest": old_d + amt - new_d,
        "balanceDiffOrig": old_o - new_o, "balanceDiffDest": new_d - old_d,
        "hour": t.hour, "isFlaggedFraud": 0, "amount_log": math.log1p(max(amt, 0)),
        # common snake_case aliases in case the notebook renamed the columns
        "old_balance_org": old_o, "new_balance_org": new_o, "old_balance_dest": old_d, "new_balance_dest": new_d,
    }
    for ty in PAYSIM_TYPES:
        row[f"type_{ty}"] = int(ty == ttype)
    return row


ADAPTERS = {"sparkov": sparkov_row, "ieee": ieee_row, "paysim": paysim_row}
