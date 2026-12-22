"""Configurable rule layer (the analyst-editable rules of the platform).

Rules do not replace the ML models: each triggered rule adds a small, capped boost to the fused risk and shows up in the
explanation, so a manager can encode bank policy ("any transfer over 2 lakh") without retraining anything."""
from datetime import datetime

from .db import fetch_all, fetch_one, run

CONDITIONS = {
    "HIGH_AMOUNT": ("Amount at or above (INR)", lambda t, f, n, th: t["amount"] >= th),
    "VELOCITY_1H": ("Transactions in the last hour (including this one) at or above", lambda t, f, n, th: f["txn_count_1h"] + 1 >= th),
    "SPENDING_SPIKE": ("Amount z-score vs the customer's history at or above", lambda t, f, n, th: f["amount_z"] >= th),
    "NEW_DEVICE": ("Device never used by this customer before", lambda t, f, n, th: bool(f["new_device"])),
    "SHARED_DEVICE": ("Device shared by this many accounts or more", lambda t, f, n, th: n["device_shared_accounts"] >= th),
    "INTERNATIONAL": ("Transaction outside the customer's home country", lambda t, f, n, th: bool(f["is_international"])),
    "IMPOSSIBLE_TRAVEL": ("Location change faster than plausible travel", lambda t, f, n, th: bool(f["geo_jump"])),
    "UNUSUAL_HOUR": ("Transaction at an unusual hour for this customer", lambda t, f, n, th: bool(f["unusual_hour"])),
    "BALANCE_DRAIN": ("Share of account balance moved at or above (0-1)", lambda t, f, n, th: f["balance_drain"] >= th),
    "LINKED_TO_FLAGGED": ("Beneficiary or device linked to a flagged account", lambda t, f, n, th: bool(n["dest_flagged"] or n["dest_linked_to_flagged"] or n["device_linked_flagged"])),
}

DEFAULT_RULES = [
    ("rule_high_amount", "High transaction amount", "Single transaction above the bank's high-value limit.", "HIGH_AMOUNT", 200000, "HIGH", 8),
    ("rule_velocity_1h", "Hourly velocity spike", "Three or more transactions within one hour.", "VELOCITY_1H", 3, "CRITICAL", 8),
    ("rule_spending_spike", "Spending spike vs history", "Amount far above the customer's normal spending.", "SPENDING_SPIKE", 4, "HIGH", 6),
    ("rule_new_device", "New device", "First use of this device by the customer.", "NEW_DEVICE", 1, "MEDIUM", 3),
    ("rule_shared_device", "Shared device", "Device used by several different accounts.", "SHARED_DEVICE", 3, "HIGH", 8),
    ("rule_international", "International activity", "Activity outside the customer's home country.", "INTERNATIONAL", 1, "MEDIUM", 3),
    ("rule_impossible_travel", "Impossible travel", "Two locations too far apart for the elapsed time.", "IMPOSSIBLE_TRAVEL", 1, "CRITICAL", 10),
    ("rule_unusual_hour", "Unusual hour", "Activity at an hour this customer does not normally transact.", "UNUSUAL_HOUR", 1, "LOW", 2),
    ("rule_balance_drain", "Balance drain", "Most of the account balance moved in one go.", "BALANCE_DRAIN", 0.5, "HIGH", 8),
    ("rule_linked_flagged", "Linked to flagged account", "Beneficiary or device connected to an already flagged account.", "LINKED_TO_FLAGGED", 1, "CRITICAL", 10),
]
BOOST_CAP = 0.10


def seed_rules():
    if fetch_one("SELECT COUNT(*) AS n FROM rules")["n"]:
        return
    now = datetime.now().isoformat(timespec="seconds")
    for rid, name, desc, ctype, th, sev, w in DEFAULT_RULES:
        run("INSERT OR IGNORE INTO rules VALUES(?,?,?,?,?,?,?,1,'system',?)", (rid, name, desc, ctype, th, sev, w, now))


def list_rules():
    return [dict(r, enabled=bool(r["enabled"]), condition_label=CONDITIONS.get(r["condition_type"], ("",))[0])
            for r in fetch_all("SELECT * FROM rules ORDER BY name")]


def active_rules():
    return [r for r in fetch_all("SELECT * FROM rules WHERE enabled=1") if r["condition_type"] in CONDITIONS]


def evaluate(rules, t, f, n):
    """Returns (triggered rules, risk boost)."""
    hit = []
    for r in rules:
        try:
            if CONDITIONS[r["condition_type"]][1](t, f, n, float(r["threshold"] or 0)):
                hit.append(r)
        except (KeyError, TypeError):
            continue
    boost = min(BOOST_CAP, sum(float(r["weight"] or 0) for r in hit) / 200.0)
    return hit, round(boost, 4)
