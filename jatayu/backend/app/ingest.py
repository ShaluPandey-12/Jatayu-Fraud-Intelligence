"""Employee CSV upload: flexible column mapping -> validation -> accounts + transactions -> scoring -> manager alerts.

Understands the raw column names of the three training datasets (PaySim, Sparkov, IEEE-CIS style fields) and the
generic names a bank export would use. See ALIASES. Required: an account id and an amount. A timestamp is strongly
recommended (PaySim's `step` is converted to hours).
"""
import io
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from .config import COUNTRY_COORDS, MAX_UPLOAD_ROWS
from .db import conn_ctx, fetch_all, fetch_one, run
from .scoring import notify, now_iso, score_all


class IngestError(Exception):
    pass


ALIASES = {
    "txn_id": ["txn_id", "transaction_id", "trans_num", "transactionid", "txnid", "id"],
    "ts": ["ts", "timestamp", "trans_date_trans_time", "datetime", "transaction_date", "transaction_time", "date", "time"],
    "account_id": ["account_id", "sender_account", "sender", "nameorig", "customer_id", "cc_num", "card_id", "user_id",
                   "account", "from_account", "sender_id", "accountnumber", "account_number", "card_number"],
    "dest_account_id": ["dest_account_id", "receiver_account", "receiver", "namedest", "beneficiary", "beneficiary_account",
                        "to_account", "recipient", "receiver_id", "destination_account"],
    "amount": ["amount", "amt", "transaction_amount", "transactionamt", "value", "txn_amount"],
    "txn_type": ["txn_type", "type", "transaction_type", "channel", "payment_type"],
    "category": ["category", "merchant_category"],
    "merchant": ["merchant", "merchant_name"],
    "country": ["country", "country_code", "location_country", "merchant_country", "txn_country"],
    "lat": ["lat", "latitude"],
    "lon": ["lon", "long", "lng", "longitude"],
    "merch_lat": ["merch_lat", "merchant_lat", "merchant_latitude"],
    "merch_lon": ["merch_long", "merch_lon", "merchant_long", "merchant_longitude"],
    "device_id": ["device_id", "deviceid", "device", "device_fingerprint", "device_hash"],
    "device_type": ["device_type", "devicetype"],
    "ip": ["ip", "ip_address", "ipaddress", "source_ip"],
    "old_balance_org": ["old_balance_org", "oldbalanceorg", "old_balance", "balance_before", "oldbalance"],
    "new_balance_org": ["new_balance_org", "newbalanceorig", "new_balance", "balance_after", "newbalance"],
    "old_balance_dest": ["old_balance_dest", "oldbalancedest"],
    "new_balance_dest": ["new_balance_dest", "newbalancedest"],
    "label": ["is_fraud", "isfraud", "fraud", "label", "fraud_flag", "is_fraud_label", "class"],
    # customer attributes (optional)
    "gender": ["gender", "sex"], "state": ["state"], "job": ["job", "occupation"],
    "city_pop": ["city_pop", "citypop"], "dob": ["dob", "date_of_birth", "birthdate"], "age": ["age", "customer_age"],
    "first": ["first", "first_name"], "last": ["last", "last_name"],
    "customer_name": ["customer_name", "account_holder", "name"],
}

TYPE_MAP = [
    (r"cash.?in|deposit", "CASH_IN"), (r"cash.?out|withdraw|atm", "CASH_OUT"), (r"debit$", "DEBIT"),
    (r"transfer|neft|imps|rtgs|upi|wire|p2p", "TRANSFER"), (r"online|ecom|e-com|web|internet|card.?not", "ONLINE_PURCHASE"),
    (r"purchase|pos|card|swipe|retail", "CARD_PURCHASE"), (r"payment|bill|pay", "PAYMENT"),
]
COUNTRY_NAMES = {"INDIA": "IN", "UNITED STATES": "US", "USA": "US", "UK": "GB", "UNITED KINGDOM": "GB", "UAE": "AE",
                 "SINGAPORE": "SG", "NIGERIA": "NG", "FRANCE": "FR", "RUSSIA": "RU", "CHINA": "CN", "GERMANY": "DE",
                 "HONG KONG": "HK", "BRAZIL": "BR"}

TEMPLATE_CSV = (
    "txn_id,timestamp,account_id,dest_account_id,amount,txn_type,category,merchant,country,device_id,device_type,ip_address,old_balance\n"
    "T0001,2026-12-01 10:15:00,ACC1001,ACC1020,2500,TRANSFER,,,IN,DEV-ACC1001-A,mobile,49.37.12.8,64000\n"
    "T0002,2026-12-01 13:40:00,ACC1002,,899,CARD_PURCHASE,grocery_pos,BigBasket Store,IN,,,,52000\n"
    "T0003,2026-12-01 23:05:00,ACC1003,,3999,ONLINE_PURCHASE,shopping_net,E-commerce,IN,DEV-ACC1003-A,desktop,49.37.99.1,71000\n"
)


def detect_source(columns):
    n = {_norm(c) for c in columns}
    if {"transactiondt", "transactionamt"} <= n and ({"card1", "productcd"} & n):
        return "IEEE_CIS"
    if {"nameorig", "namedest"} <= n or ({"oldbalanceorg", "step"} <= n):
        return "PAYSIM"
    if {"transnum", "ccnum", "merchant"} & n and {"merchlat", "merchlong", "ccnum", "transnum"} & n:
        return "SPARKOV"
    return "CUSTOM_SYNTHETIC"


def _ieee_prepare(df):
    """IEEE-CIS has no account id or real clock: a card (card1+addr1) is the customer, TransactionDT is seconds from an
    undisclosed start, so dates are laid out ending now. Returns a frame with the standard column names."""
    cols = {_norm(c): c for c in df.columns}
    out = pd.DataFrame(index=df.index)
    card = df[cols["card1"]].astype(str) if "card1" in cols else pd.Series("0", index=df.index)
    addr = df[cols["addr1"]].astype(str).str.replace(r"\.0$", "", regex=True) if "addr1" in cols else ""
    out["account_id"] = "CARD" + card.str.replace(r"\.0$", "", regex=True) + (("-" + addr) if not isinstance(addr, str) else "")
    out["amount"] = pd.to_numeric(df[cols["transactionamt"]], errors="coerce")
    dt = pd.to_numeric(df[cols["transactiondt"]], errors="coerce")
    end = datetime.now().replace(microsecond=0)
    out["timestamp"] = (end - pd.to_timedelta(dt.max() - dt, unit="s")).dt.strftime("%Y-%m-%dT%H:%M:%S")
    out["txn_type"] = "ONLINE_PURCHASE"
    if "transactionid" in cols:
        out["txn_id"] = "IEEE" + df[cols["transactionid"]].astype(str)
    if "devicetype" in cols:
        out["device_type"] = df[cols["devicetype"]]
    if "deviceinfo" in cols:
        out["device_id"] = df[cols["deviceinfo"]]
    if "productcd" in cols:
        out["category"] = "product_" + df[cols["productcd"]].astype(str)
    if "isfraud" in cols:
        out["is_fraud"] = df[cols["isfraud"]]
    return out


def diagnostics(raw, source, parsed):
    """Data-quality summary shown in the Dataset Lab: shape, missing cells, duplicates, dtypes, class balance, preview."""
    id_col = next((c for c in raw.columns if _norm(c) in ("txnid", "transactionid", "transnum")), None)
    dup = int(raw.duplicated(subset=[id_col]).sum()) if id_col else int(raw.duplicated().sum())
    prev = raw.head(5).astype(object).where(raw.head(5).notna(), None)
    fraud = int(sum(r["is_fraud_label"] for r in parsed.records)) if parsed.has_labels else None
    return {
        "source_type": source, "rows": int(len(raw)), "columns": [{"name": str(c), "dtype": str(raw[c].dtype),
                                                                    "missing": int(raw[c].isna().sum())} for c in raw.columns][:60],
        "n_columns": int(raw.shape[1]), "missing_cells": int(raw.isna().sum().sum()), "duplicates": dup,
        "fraud_count": fraud, "genuine_count": (len(parsed.records) - fraud) if fraud is not None else None,
        "preview": [{str(k): (None if v is None else str(v)[:40]) for k, v in r.items()} for r in prev.to_dict("records")][:5]
        if len(raw.columns) <= 40 else [],
    }


@dataclass
class Parsed:
    records: list = field(default_factory=list)
    accounts: dict = field(default_factory=dict)
    mapping: dict = field(default_factory=dict)
    unmapped: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    rejected: list = field(default_factory=list)
    n_total: int = 0
    n_rejected: int = 0
    has_labels: bool = False
    source_type: str = "CUSTOM_SYNTHETIC"
    diagnostics: dict = field(default_factory=dict)


def _norm(c):
    return re.sub(r"[^a-z0-9]", "", str(c).lower())


def map_columns(columns):
    by_norm = {}
    for c in columns:
        by_norm.setdefault(_norm(c), c)
    mapping, used = {}, set()
    for fld, names in ALIASES.items():
        for n in names:
            col = by_norm.get(_norm(n))
            if col is not None and col not in used:
                mapping[fld] = col
                used.add(col)
                break
    return mapping


def _read(content):
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(io.BytesIO(content), encoding=enc, low_memory=False)
        except UnicodeDecodeError:
            continue
        except pd.errors.EmptyDataError:
            raise IngestError("The file is empty")
        except Exception as e:  # noqa: BLE001
            raise IngestError(f"Could not read the CSV: {str(e)[:150]}")
    raise IngestError("Could not decode the file. Save it as UTF-8 CSV.")


def _parse_ts(series, step_series, warnings):
    if series is not None:
        num = pd.to_numeric(series, errors="coerce")
        if num.notna().mean() > 0.9:  # epoch seconds
            ts = pd.to_datetime(num, unit="s", errors="coerce")
        else:
            ts = pd.to_datetime(series, errors="coerce")
        if getattr(ts.dt, "tz", None) is not None:
            ts = ts.dt.tz_localize(None)
        return ts
    if step_series is not None:
        steps = pd.to_numeric(step_series, errors="coerce")
        base = datetime.now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=float(steps.max() or 0))
        warnings.append("No timestamp column: converted PaySim `step` (hours) to dates ending now.")
        return base + pd.to_timedelta(steps, unit="h")
    warnings.append("No timestamp column found: rows were timestamped in file order, ending now (1 minute apart).")
    n = None
    return n


def _norm_type(raw, dest, category):
    s = str(raw or "").strip().lower()
    if s and s != "nan":
        up = s.upper().replace(" ", "_")
        if up in ("TRANSFER", "CASH_OUT", "CASH_IN", "DEBIT", "PAYMENT", "CARD_PURCHASE", "ONLINE_PURCHASE"):
            return up
        for pat, t in TYPE_MAP:
            if re.search(pat, s):
                return t
    if dest:
        return "TRANSFER"
    return "ONLINE_PURCHASE" if str(category or "").endswith("_net") else "CARD_PURCHASE"


def _norm_country(v):
    s = str(v or "").strip().upper()
    if not s or s == "NAN":
        return None
    return COUNTRY_NAMES.get(s, s[:2])


def _none(v):
    return None if (v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NaT) else v


def parse_csv(content, filename=""):
    df = _read(content)
    if df.empty:
        raise IngestError("The file has no rows")
    df = df.loc[:, ~df.columns.astype(str).str.match(r"^Unnamed")]
    if len(df) > MAX_UPLOAD_ROWS:
        raise IngestError(f"Too many rows ({len(df):,}). The limit is {MAX_UPLOAD_ROWS:,} per upload.")
    p = Parsed(n_total=len(df))
    raw = df
    source = detect_source(df.columns)
    if source == "IEEE_CIS":
        df = _ieee_prepare(df)
        p.warnings.append("IEEE-CIS file detected: each card (card1 + addr1) is treated as one customer, and TransactionDT "
                          "is laid out as dates ending now.")
    m = map_columns(df.columns)
    step_col = next((c for c in df.columns if _norm(c) == "step"), None)
    for req in ("account_id", "amount"):
        if req not in m:
            raise IngestError(f"Could not find a column for '{req}'. Columns in your file: {', '.join(map(str, df.columns))[:300]}. "
                              f"Accepted names include: {', '.join(ALIASES[req][:6])}")
    p.mapping = {k: v for k, v in m.items()}
    p.unmapped = [c for c in df.columns if c not in set(m.values())]

    n = pd.DataFrame(index=df.index)
    n["account_id"] = df[m["account_id"]].astype(str).str.strip()
    n["amount"] = pd.to_numeric(df[m["amount"]], errors="coerce")
    ts = _parse_ts(df[m["ts"]] if "ts" in m else None, df[step_col] if (step_col and "ts" not in m) else None, p.warnings)
    if ts is None:
        end = datetime.now().replace(microsecond=0)
        ts = pd.Series([end - timedelta(minutes=len(df) - i) for i in range(len(df))], index=df.index)
    n["ts"] = ts

    def col(field_, default=None):
        return df[m[field_]] if field_ in m else pd.Series([default] * len(df), index=df.index)

    n["txn_id"] = col("txn_id").astype(object)
    n["dest_account_id"] = col("dest_account_id").astype(object)
    n["category"] = col("category").astype(object)
    n["merchant"] = col("merchant").astype(object)
    n["device_id"] = col("device_id").astype(object)
    n["device_type"] = col("device_type").astype(object)
    n["ip"] = col("ip").astype(object)
    n["raw_type"] = col("txn_type").astype(object)
    n["country"] = col("country").map(_norm_country) if "country" in m else None
    sparkov_style = "merch_lat" in m and "merch_lon" in m
    if sparkov_style:  # Sparkov: lat/long = customer's home, merch_* = where the purchase happened
        n["lat"], n["lon"] = pd.to_numeric(df[m["merch_lat"]], errors="coerce"), pd.to_numeric(df[m["merch_lon"]], errors="coerce")
    else:
        n["lat"] = pd.to_numeric(df[m["lat"]], errors="coerce") if "lat" in m else np.nan
        n["lon"] = pd.to_numeric(df[m["lon"]], errors="coerce") if "lon" in m else np.nan
    for f_ in ("old_balance_org", "new_balance_org", "old_balance_dest", "new_balance_dest"):
        n[f_] = pd.to_numeric(df[m[f_]], errors="coerce") if f_ in m else np.nan
    if "label" in m:
        lab = df[m["label"]].astype(str).str.strip().str.lower()
        n["label"] = lab.isin(["1", "1.0", "true", "yes", "fraud", "y"]).astype(int)
        p.has_labels = True
    else:
        n["label"] = 0

    valid = (n["account_id"].ne("") & n["account_id"].ne("nan") & n["amount"].notna() & (n["amount"] > 0) & n["ts"].notna())
    bad = n.index[~valid]
    p.n_rejected = int(len(bad))
    for i in bad[:10]:
        reason = ("missing account id" if n.at[i, "account_id"] in ("", "nan") else
                  "amount missing or not positive" if not (n.at[i, "amount"] > 0) else "unreadable timestamp")
        p.rejected.append({"row": int(i) + 2, "reason": reason})
    n = n[valid].copy()
    if n.empty:
        raise IngestError("No valid rows: every row failed validation (check the amount, account and timestamp columns).")
    if p.n_rejected:
        p.warnings.append(f"{p.n_rejected:,} row(s) were skipped (see the list of examples).")

    n["dest_account_id"] = n["dest_account_id"].map(lambda v: None if _none(v) is None or str(v).strip() in ("", "nan") else str(v).strip())
    n["txn_type"] = [_norm_type(r, d, c) for r, d, c in zip(n["raw_type"], n["dest_account_id"], n["category"])]
    n["country"] = n["country"].map(lambda v: _none(v))
    # fill missing txn coordinates from the country when known (needed for impossible-travel detection)
    for i in n.index[n["lat"].isna() & n["country"].notna()]:
        c = n.at[i, "country"]
        if c in COUNTRY_COORDS and c != "IN":
            n.at[i, "lat"], n.at[i, "lon"] = COUNTRY_COORDS[c]
    n["ts"] = n["ts"].dt.strftime("%Y-%m-%dT%H:%M:%S")
    n = n.sort_values("ts")

    # ---- accounts: derive each customer's attributes from their rows
    gender = df.loc[n.index, m["gender"]] if "gender" in m else None
    for acct, g in n.groupby("account_id", sort=False):
        i0 = g.index[0]
        a = {"customer_name": f"Customer {acct}"}
        if "customer_name" in m:
            a["customer_name"] = str(df.at[i0, m["customer_name"]])
        elif "first" in m and "last" in m:
            a["customer_name"] = f"{df.at[i0, m['first']]} {df.at[i0, m['last']]}".title()
        if sparkov_style and "lat" in m and "lon" in m:
            a["home_lat"], a["home_lon"] = _none(pd.to_numeric(df.at[i0, m["lat"]], errors="coerce")), _none(pd.to_numeric(df.at[i0, m["lon"]], errors="coerce"))
        else:
            ll = g[["lat", "lon"]].dropna()
            a["home_lat"], a["home_lon"] = (float(ll["lat"].median()), float(ll["lon"].median())) if len(ll) else COUNTRY_COORDS["IN"]
        mode = g["country"].dropna().mode()
        a["home_country"] = mode.iloc[0] if len(mode) else "IN"
        if gender is not None:
            a["gender"] = "F" if str(gender.at[i0]).strip().upper().startswith("F") else "M"
        for f_ in ("state", "job"):
            if f_ in m:
                a[f_] = _none(df.at[i0, m[f_]])
        if "city_pop" in m:
            a["city_pop"] = _none(pd.to_numeric(df.at[i0, m["city_pop"]], errors="coerce"))
        if "age" in m:
            a["age"] = _none(pd.to_numeric(df.at[i0, m["age"]], errors="coerce"))
        elif "dob" in m:
            dob = pd.to_datetime(df.at[i0, m["dob"]], errors="coerce")
            if pd.notna(dob):
                a["age"] = int((pd.to_datetime(g["ts"].iloc[-1]) - dob).days / 365.25)
        bal = g["old_balance_org"].max()
        a["balance"] = float(bal) if pd.notna(bal) else 0.0
        p.accounts[acct] = a

    batch_hint = uuid.uuid4().hex[:6].upper()
    out = []
    for i, r in enumerate(n.to_dict("records")):
        out.append({
            "txn_id": str(r["txn_id"]).strip() if _none(r["txn_id"]) and str(r["txn_id"]).strip() not in ("", "nan") else f"UP{batch_hint}-{i:06d}",
            "ts": r["ts"], "account_id": r["account_id"], "dest_account_id": r["dest_account_id"],
            "amount": float(r["amount"]), "txn_type": r["txn_type"], "category": _none(r["category"]),
            "merchant": _none(r["merchant"]), "country": r["country"] or p.accounts[r["account_id"]]["home_country"],
            "lat": _none(r["lat"]), "lon": _none(r["lon"]), "device_id": _none(r["device_id"]),
            "device_type": _none(r["device_type"]), "ip": _none(r["ip"]),
            "old_balance_org": float(r["old_balance_org"]) if pd.notna(r["old_balance_org"]) else 0.0,
            "new_balance_org": float(r["new_balance_org"]) if pd.notna(r["new_balance_org"]) else 0.0,
            "old_balance_dest": float(r["old_balance_dest"]) if pd.notna(r["old_balance_dest"]) else 0.0,
            "new_balance_dest": float(r["new_balance_dest"]) if pd.notna(r["new_balance_dest"]) else 0.0,
            "is_fraud_label": int(r["label"]),
        })
    p.records = out
    p.source_type = source
    p.diagnostics = diagnostics(raw, source, p)
    if "device_id" not in m and "ip" not in m:
        p.warnings.append("No device or IP columns: network detection (shared devices/IPs) will be limited to payment links.")
    return p


def create_batch(uploader, uploader_name, filename, parsed):
    batch_id = "B" + uuid.uuid4().hex[:8].upper()
    run("INSERT INTO upload_batches(batch_id,ts,uploader,uploader_name,filename,status,rows_total,rows_ok,rows_rejected) "
        "VALUES(?,?,?,?,?,?,?,?,?)", (batch_id, now_iso(), uploader, uploader_name, filename, "processing",
                                       parsed.n_total, len(parsed.records), parsed.n_rejected))
    return batch_id


def process_batch(batch_id, parsed, filename, uploader_name):
    """Runs in the background: store rows, score everything, alert the manager."""
    try:
        acols = ["account_id", "customer_name", "home_country", "home_lat", "home_lon", "balance", "gender", "age",
                 "city_pop", "state", "job"]
        arows = []
        for aid, a in parsed.accounts.items():
            arows.append((aid, a.get("customer_name"), a.get("home_country", "IN"), a.get("home_lat"), a.get("home_lon"),
                          a.get("balance", 0.0), a.get("gender", "M"), a.get("age") or 35, a.get("city_pop") or 1000000,
                          a.get("state"), a.get("job")))
        tcols = ["txn_id", "ts", "account_id", "dest_account_id", "amount", "txn_type", "category", "merchant", "country",
                 "lat", "lon", "device_id", "device_type", "ip", "old_balance_org", "new_balance_org", "old_balance_dest",
                 "new_balance_dest", "is_fraud_label"]
        with conn_ctx() as c:
            c.executemany(f"INSERT OR IGNORE INTO accounts({','.join(acols)}) VALUES({','.join('?' * len(acols))})", arows)
            cur = c.executemany(f"INSERT OR IGNORE INTO transactions({','.join(tcols)},batch_id) "
                                f"VALUES({','.join('?' * len(tcols))},?)",
                                [tuple(r[k] for k in tcols) + (batch_id,) for r in parsed.records])
            inserted = cur.rowcount
        source = f"Upload '{filename}' by {uploader_name}"
        res = score_all(notify_source=source)
        batch_open = fetch_all("SELECT account_id, risk_score FROM transactions WHERE batch_id=? AND status='open'", (batch_id,))
        accts = {}
        for r in batch_open:
            accts[r["account_id"]] = max(accts.get(r["account_id"], 0), r["risk_score"])
        top = sorted(accts.items(), key=lambda kv: kv[1], reverse=True)[:5]
        summary = {"inserted": inserted, "duplicates_skipped": len(parsed.records) - inserted,
                   "source_type": parsed.source_type, "diagnostics": parsed.diagnostics,
                   "top_accounts": [{"account_id": a, "risk": round(r, 3)} for a, r in top]}
        run("UPDATE upload_batches SET status='done', new_alerts=?, accounts_alerted=?, summary=? WHERE batch_id=?",
            (len(batch_open), len(accts), json.dumps(summary), batch_id))
        crit = sum(1 for _, r in accts.items() if r >= 0.80)
        notify("critical" if crit else ("high" if accts else "info"),
               f"Upload processed: {filename}",
               f"{uploader_name} uploaded {len(parsed.records):,} transactions. {len(batch_open)} suspicious "
               f"transactions across {len(accts)} account(s)" + (f", {crit} critical." if crit else "."))
    except Exception as e:  # noqa: BLE001
        run("UPDATE upload_batches SET status='failed', summary=? WHERE batch_id=?", (json.dumps({"error": str(e)[:300]}), batch_id))
        notify("medium", f"Upload failed: {filename}", str(e)[:300])


def batch_view(b, manager=True):
    b = dict(b)
    b["summary"] = json.loads(b.get("summary") or "{}")
    if not manager:  # employees get a receipt only: no alert counts, accounts or risk information
        for k in ("top_accounts", "diagnostics"):
            b["summary"].pop(k, None)
        b["new_alerts"] = None
        b["accounts_alerted"] = None
    return b


def delete_batch(batch_id):
    """Remove an import and everything it created, then re-score what is left."""
    b = fetch_one("SELECT * FROM upload_batches WHERE batch_id=?", (batch_id,))
    if not b:
        return None
    n = fetch_one("SELECT COUNT(*) AS n FROM transactions WHERE batch_id=?", (batch_id,))["n"]
    run("DELETE FROM transactions WHERE batch_id=?", (batch_id,))
    run("DELETE FROM accounts WHERE account_id NOT IN (SELECT DISTINCT account_id FROM transactions) "
        "AND account_id NOT IN (SELECT DISTINCT dest_account_id FROM transactions WHERE dest_account_id IS NOT NULL)")
    run("DELETE FROM upload_batches WHERE batch_id=?", (batch_id,))
    run("DELETE FROM case_meta WHERE account_id NOT IN (SELECT account_id FROM accounts)")
    if fetch_one("SELECT 1 AS x FROM transactions LIMIT 1"):
        score_all()
    return {"removed_transactions": n, "filename": b["filename"]}


def list_batches(uploader=None, limit=30):
    if uploader:
        rows = fetch_all("SELECT * FROM upload_batches WHERE uploader=? ORDER BY ts DESC LIMIT ?", (uploader, limit))
    else:
        rows = fetch_all("SELECT * FROM upload_batches ORDER BY ts DESC LIMIT ?", (limit,))
    return [batch_view(b, manager=uploader is None) for b in rows]


def get_batch(batch_id):
    return fetch_one("SELECT * FROM upload_batches WHERE batch_id=?", (batch_id,))
