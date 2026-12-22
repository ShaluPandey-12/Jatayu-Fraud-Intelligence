"""Behavioral features: how does this transaction compare with the customer's own history?

Uses an incremental per-account state (O(1) per transaction), so big uploads stay fast.
Transactions of one account must be fed in time order: compute features, then state.update(txn).
"""
import math
from collections import deque
from datetime import datetime

TRANSFER_TYPES = {"TRANSFER", "CASH_OUT"}
DAY = 86400


def parse_ts(s):
    return datetime.fromisoformat(str(s).replace("Z", ""))


def haversine(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(a, 1.0)))


class AccountState:
    __slots__ = ("n", "mean", "m2", "first_ts", "recent", "dev_first", "dest_first", "last_loc", "night")

    def __init__(self):
        self.n = 0
        self.mean = 0.0
        self.m2 = 0.0
        self.first_ts = None
        self.recent = deque()
        self.dev_first = {}
        self.dest_first = {}
        self.last_loc = None
        self.night = 0

    def update(self, txn, t=None):
        t = t or parse_ts(txn["ts"])
        amt = float(txn["amount"])
        self.n += 1
        d = amt - self.mean
        self.mean += d / self.n
        self.m2 += d * (amt - self.mean)
        if self.first_ts is None:
            self.first_ts = t
        self.recent.append(t)
        while self.recent and (t - self.recent[0]).total_seconds() > DAY:
            self.recent.popleft()
        dev, dest = txn.get("device_id"), txn.get("dest_account_id")
        if dev and dev not in self.dev_first:
            self.dev_first[dev] = t
        if dest and dest not in self.dest_first:
            self.dest_first[dest] = t
        if txn.get("lat") is not None and txn.get("lon") is not None:
            self.last_loc = (txn["lat"], txn["lon"], t)
        if t.hour < 5:
            self.night += 1

    @property
    def std(self):
        return math.sqrt(self.m2 / self.n) if self.n else 0.0


def _is_new(value, first_seen, t, established):
    """New = never seen, or first seen within the last 24h (so repeated fraud txns stay 'new')."""
    if not value or not established:
        return False
    first = first_seen.get(value)
    return first is None or (t - first).total_seconds() < DAY


def behavior_features(txn, account, st):
    t = parse_ts(txn["ts"])
    amt = float(txn["amount"])
    n = st.n
    mean, std = st.mean, st.std
    established = n >= 5 and st.first_ts is not None and (t - st.first_ts).days >= 3
    z = (amt - mean) / max(std, 0.25 * mean + 1.0) if established else 0.0

    c1 = c24 = 0
    for h in st.recent:
        dt = (t - h).total_seconds()
        if 0 <= dt <= 3600:
            c1 += 1
        if 0 <= dt <= DAY:
            c24 += 1

    home = account.get("home_country") or "IN"
    country = txn.get("country") or home
    new_device = _is_new(txn.get("device_id"), st.dev_first, t, established)
    new_dest = _is_new(txn.get("dest_account_id"), st.dest_first, t, established) and txn["txn_type"] == "TRANSFER"

    speed = dist = 0.0
    if st.last_loc is not None and txn.get("lat") is not None and txn.get("lon") is not None:
        plat, plon, pt = st.last_loc
        dist = haversine(plat, plon, txn["lat"], txn["lon"])
        hours = max((t - pt).total_seconds() / 3600.0, 0.05)
        speed = dist / hours
    geo_jump = bool(speed > 800 and dist > 300)

    old_bal = txn.get("old_balance_org") or 0.0
    drain = amt / old_bal if (old_bal > 0 and txn["txn_type"] in TRANSFER_TYPES) else 0.0
    night_share = (st.night / n) if n else 0.0
    unusual_hour = bool(t.hour < 5 and night_share < 0.1 and established)

    return {
        "amount": round(amt, 2), "country": country, "hist_n": n, "hist_mean": round(mean, 2),
        "amount_z": round(z, 2), "txn_count_1h": c1, "txn_count_24h": c24,
        "new_device": bool(new_device), "is_international": bool(country != home),
        "geo_speed_kmh": round(speed, 1), "geo_jump": geo_jump, "new_dest": bool(new_dest),
        "balance_drain": round(min(drain, 1.5), 3), "unusual_hour": unusual_hour, "hour": t.hour,
    }


def behavior_score(f):
    s = 0.30 * min(max(f["amount_z"], 0) / 5.0, 1)
    s += 0.15 * min(f["txn_count_1h"] / 4.0, 1)
    s += 0.15 * (1 if f["new_device"] else 0)
    s += 0.10 * (1 if f["is_international"] else 0)
    s += 0.08 * (1 if f["geo_jump"] else 0)
    s += 0.07 * (1 if f["new_dest"] else 0)
    s += 0.05 * (1 if f["unusual_hour"] else 0)
    s += 0.10 * min(f["balance_drain"] / 0.8, 1)
    return min(s, 1.0)


def anomaly_vector(f):
    """Feature vector for the unsupervised Isolation Forest (no labels needed)."""
    return [
        math.log1p(f["amount"]), max(min(f["amount_z"], 10), -3), min(f["txn_count_1h"], 10),
        min(f["txn_count_24h"], 30), float(f["new_device"]), float(f["is_international"]),
        math.log1p(f["geo_speed_kmh"]), float(f["new_dest"]), min(f["balance_drain"], 1.5),
        float(f["unusual_hour"]), f["hour"] / 24.0,
    ]
