"""Synthetic bank data with realistic normal behavior + injected fraud patterns that fixed rules miss."""
import math
import random
from datetime import datetime, timedelta

from . import rag
from .config import COUNTRY_COORDS, RULE_AMOUNT_THRESHOLD
from .db import conn_ctx, init_db, run_many
from .scoring import notify, score_all


def _device_type(dev):
    """Deterministic, label-independent device type (so it carries no fake fraud signal)."""
    return None if not dev else ("mobile" if sum(map(ord, dev)) % 10 < 7 else "desktop")


# Demo history so the agent's "similar past cases" memory is not empty on day one (clearly synthetic ids).
HISTORY = [
    ("HIST-0412", "confirmed", ["Transaction from a device this customer has not used before", "International activity (origin: NG)",
                                 "Beneficiary shares a device/IP or payment link with a flagged account", "Moves 80% of the account balance in one go"],
     "Customer denied the transfers; credentials reset, beneficiary account flagged", 0.93),
    ("HIST-0388", "confirmed", ["Velocity burst: 8 transactions within one hour", "Transaction from a device this customer has not used before",
                                 "International activity (origin: NG)"], "Card blocked and replaced; chargeback filed", 0.88),
    ("HIST-0361", "dismissed", ["Amount is far above this customer's normal spend", "First payment to this beneficiary"],
     "Customer confirmed a tuition fee payment by phone on the registered number", 0.52),
    ("HIST-0340", "dismissed", ["International activity (origin: AE)", "Amount is above this customer's normal spend"],
     "Customer was travelling; confirmed on the registered number", 0.47),
    ("HIST-0299", "confirmed", ["Device is shared by 6 different accounts", "Beneficiary account is already flagged as suspicious"],
     "Mule ring: five beneficiary accounts flagged and reported internally", 0.91),
]

FIRST = ["Aarav", "Vivaan", "Aditya", "Ananya", "Diya", "Ishaan", "Kavya", "Rohan", "Sneha", "Arjun",
         "Meera", "Karthik", "Priya", "Rahul", "Neha", "Sai", "Lakshmi", "Varun", "Pooja", "Nikhil"]
LAST = ["Reddy", "Sharma", "Patel", "Rao", "Iyer", "Gupta", "Nair", "Khan", "Singh", "Das"]
CITIES = [("Hyderabad", 17.385, 78.4867, 10000000), ("Mumbai", 19.076, 72.8777, 20000000),
          ("Delhi", 28.7041, 77.1025, 30000000), ("Bengaluru", 12.9716, 77.5946, 13000000),
          ("Chennai", 13.0827, 80.2707, 11000000), ("Pune", 18.5204, 73.8567, 7000000)]
CARD_CATS = {"grocery_pos": ("BigBasket Store", 1.0), "food_dining": ("Cafe & Restaurant", 0.8),
             "gas_transport": ("Fuel Station", 1.6), "health_fitness": ("Pharmacy", 1.0),
             "entertainment": ("Cinema", 0.9), "shopping_pos": ("Retail Mall", 1.8),
             "home": ("Home Store", 1.5), "personal_care": ("Salon", 1.0)}
ONLINE_CATS = {"shopping_net": ("E-commerce", 1.5), "misc_net": ("Online Service", 0.8),
               "grocery_net": ("Quick Commerce", 0.9)}

RING_IP = "103.77.21.9"
ATTACK_IP_2 = "185.220.101.14"
BURST_IP = "45.133.1.77"


def seed(n_customers=80, seed_value=42):
    rnd = random.Random(seed_value)
    init_db()
    with conn_ctx() as c:  # users, sessions and the audit log are kept so the manager stays signed in
        for tbl in ("transactions", "accounts", "feedback", "settings", "notifications", "upload_batches", "case_meta", "case_notes"):
            c.execute(f"DELETE FROM {tbl}")
    rag.reset_cases()
    for cid, verdict, reasons, notes, risk in HISTORY:
        rag.remember_case(cid, verdict, reasons, notes, risk, case_id=f"{cid}-{verdict}")

    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    accounts, profiles, txns = [], {}, []

    for i in range(n_customers):
        acc = f"ACC{1001 + i}"
        city = rnd.choice(CITIES)
        lat, lon = city[1] + rnd.uniform(-0.05, 0.05), city[2] + rnd.uniform(-0.05, 0.05)
        bal = round(rnd.uniform(45000, 95000), -2)
        name = f"{rnd.choice(FIRST)} {rnd.choice(LAST)}"
        accounts.append({"account_id": acc, "customer_name": name, "home_country": "IN", "home_lat": lat,
                         "home_lon": lon, "flagged": 0, "balance": bal, "gender": rnd.choice(["M", "F"]),
                         "age": rnd.randint(21, 65), "city_pop": city[3]})
        profiles[acc] = {"mean": rnd.uniform(400, 2200), "dev": f"DEV-{acc}-A", "ip": f"49.{rnd.randint(30, 250)}.{rnd.randint(1, 250)}.{rnd.randint(1, 250)}",
                         "payees": []}
    ids = [a["account_id"] for a in accounts]
    for acc in ids:
        profiles[acc]["payees"] = rnd.sample([x for x in ids if x != acc], 3)
    for j in (10, 20, 30):  # households sharing a device (benign noise)
        profiles[ids[j + 1]]["dev"] = profiles[ids[j]]["dev"]
    acc_by_id = {a["account_id"]: a for a in accounts}

    def add(acc, ts, ttype, amount, **kw):
        a = acc_by_id[acc]
        old = kw.pop("old_bal", None)
        if old is None:
            old = round(a["balance"] * rnd.uniform(0.9, 1.1), 2)
        debit = ttype in ("TRANSFER", "CASH_OUT", "CARD_PURCHASE", "ONLINE_PURCHASE")
        txns.append({"ts": ts.isoformat(timespec="seconds"), "account_id": acc, "dest_account_id": kw.get("dest"),
                     "amount": float(amount), "txn_type": ttype, "category": kw.get("category"),
                     "merchant": kw.get("merchant"), "country": kw.get("country", "IN"),
                     "lat": kw.get("lat", a["home_lat"] + rnd.uniform(-0.1, 0.1)),
                     "lon": kw.get("lon", a["home_lon"] + rnd.uniform(-0.1, 0.1)),
                     "device_id": kw.get("device"), "device_type": _device_type(kw.get("device")), "ip": kw.get("ip"),
                     "old_balance_org": old, "new_balance_org": round(old - amount, 2) if debit else old,
                     "old_balance_dest": kw.get("old_dest", 0.0), "new_balance_dest": kw.get("old_dest", 0.0) + (amount if kw.get("dest") else 0),
                     "is_fraud_label": kw.get("fraud", 0)})

    def rand_ts():
        ts = (now - timedelta(days=rnd.randint(0, 29))).replace(hour=rnd.randint(8, 22), minute=rnd.randint(0, 59),
                                                                  second=rnd.randint(0, 59))
        return ts - timedelta(days=1) if ts > now else ts

    # ---------- normal behaviour
    for acc in ids:
        p = profiles[acc]
        for _ in range(rnd.randint(28, 42)):
            ts = rand_ts()
            kind = rnd.choices(["CARD_PURCHASE", "ONLINE_PURCHASE", "TRANSFER", "CASH_OUT"], [50, 22, 20, 8])[0]
            amt = lambda m: round(max(50, rnd.lognormvariate(math.log(p["mean"] * m), 0.5)), 0)
            if kind == "CARD_PURCHASE":
                cat = rnd.choice(list(CARD_CATS))
                add(acc, ts, kind, amt(CARD_CATS[cat][1]), category=cat, merchant=CARD_CATS[cat][0])
            elif kind == "ONLINE_PURCHASE":
                cat = rnd.choice(list(ONLINE_CATS))
                add(acc, ts, kind, amt(ONLINE_CATS[cat][1]), category=cat, merchant=ONLINE_CATS[cat][0],
                    device=p["dev"], ip=p["ip"])
            elif kind == "TRANSFER":
                add(acc, ts, kind, amt(1.5), dest=rnd.choice(p["payees"]), device=p["dev"], ip=p["ip"],
                    old_dest=round(rnd.uniform(20000, 80000), 2))
            else:
                add(acc, ts, kind, rnd.choice([1000, 2000, 3000, 5000]), merchant="ATM")

    # ---------- fraud ring (mule accounts)
    mules = [f"MULE{n:03d}" for n in range(1, 6)]
    for k, m in enumerate(mules):
        accounts.append({"account_id": m, "customer_name": f"Mule Account {k + 1}", "home_country": "IN",
                         "home_lat": 17.4, "home_lon": 78.4, "flagged": 1 if k < 2 else 0, "balance": 20000,
                         "gender": "M", "age": 24, "city_pop": 10000000})
        acc_by_id[m] = accounts[-1]
        for _ in range(4):
            ts = (now - timedelta(days=rnd.randint(3, 25))).replace(hour=rnd.randint(9, 20), minute=rnd.randint(0, 59))
            add(m, ts, "CASH_OUT", rnd.choice([5000, 8000, 12000, 20000]), device="RING-DEV-01", ip=RING_IP,
                merchant="ATM")

    pool = ids[:]
    rnd.shuffle(pool)
    victims_a, victims_b, victims_c, legit = pool[:8], pool[8:11], pool[11:13], pool[13:20]

    # A: account takeover -> international transfers from a new device to mules (each below the 1,00,000 rule)
    acc_by_id[victims_a[0]]["balance"] = 400000.0  # one wealthy victim so that the static rule also fires once
    for idx, v in enumerate(victims_a):
        base = now - timedelta(hours=rnd.randint(3, 60))
        country = rnd.choice(["AE", "SG", "NG"])
        lat, lon = COUNTRY_COORDS[country]
        dev, ip = ("ATT-DEV-77", RING_IP) if idx < 5 else ("ATT-DEV-78", ATTACK_IP_2)
        remaining = acc_by_id[v]["balance"]
        for j in range(rnd.choice([3, 3, 4])):
            amt = round(remaining * rnd.uniform(0.35, 0.6), -2)
            if idx != 0:
                amt = min(amt, RULE_AMOUNT_THRESHOLD - 5000)
            add(v, base + timedelta(minutes=j * rnd.randint(8, 15)), "TRANSFER", amt, dest=rnd.choice(mules),
                country=country, lat=lat, lon=lon, device=dev, ip=ip, old_bal=remaining, fraud=1,
                old_dest=15000.0)
            remaining -= amt

    # B: card-not-present velocity burst from a new device
    for v in victims_b:
        base = now - timedelta(hours=rnd.randint(4, 40))
        for j in range(9):
            cat = rnd.choice(list(ONLINE_CATS))
            add(v, base + timedelta(minutes=j * 3), "ONLINE_PURCHASE", rnd.randint(3000, 9000), category=cat,
                merchant=ONLINE_CATS[cat][0], country="NG", lat=COUNTRY_COORDS["NG"][0],
                lon=COUNTRY_COORDS["NG"][1], device="ATT-DEV-91", ip=BURST_IP, fraud=1)

    # C: impossible travel (home city, then Paris 70 minutes later)
    for v in victims_c:
        base = now - timedelta(hours=rnd.randint(6, 30))
        add(v, base, "CARD_PURCHASE", rnd.randint(500, 1500), category="grocery_pos", merchant="BigBasket Store")
        for j in range(2):
            add(v, base + timedelta(minutes=70 + j * 12), "CARD_PURCHASE", rnd.randint(9000, 14000),
                category="shopping_pos", merchant="Boutique Paris", country="FR",
                lat=COUNTRY_COORDS["FR"][0], lon=COUNTRY_COORDS["FR"][1], fraud=1)

    # Legit-but-unusual activity: investigators should dismiss these (false positives)
    for k, v in enumerate(legit[:3]):  # tuition / large payment to a new payee from the usual device
        p = profiles[v]
        add(v, now - timedelta(hours=rnd.randint(5, 50)), "TRANSFER", rnd.choice([42000, 46000, 38000]),
            dest=rnd.choice([x for x in ids if x not in p["payees"] and x != v]), device=p["dev"], ip=p["ip"],
            old_bal=acc_by_id[v]["balance"], old_dest=30000.0)
    for v in legit[3:5]:  # traveller abroad on their usual device
        p = profiles[v]
        base = now - timedelta(days=2, hours=rnd.randint(0, 5))
        for j in range(2):
            add(v, base + timedelta(hours=j * 5), "ONLINE_PURCHASE", rnd.randint(6000, 12000), category="travel",
                merchant="Hotel Booking", country="AE", lat=COUNTRY_COORDS["AE"][0], lon=COUNTRY_COORDS["AE"][1],
                device=p["dev"], ip=p["ip"])
    v = legit[5]  # wealthy customer paying rent (static rule false positive)
    acc_by_id[v]["balance"] = 500000.0
    add(v, now - timedelta(hours=20), "TRANSFER", 150000, dest=profiles[v]["payees"][0], device=profiles[v]["dev"],
        ip=profiles[v]["ip"], old_bal=500000.0, old_dest=40000.0)

    # D: a pattern NO rule covers ("dribble"): many small night-time transfers to one brand-new beneficiary
    for v in pool[20:23]:
        p = profiles[v]
        base = (now - timedelta(days=1)).replace(hour=2, minute=rnd.randint(0, 20))
        target = rnd.choice([x for x in ids if x not in p["payees"] and x != v])
        remaining = acc_by_id[v]["balance"]
        for j in range(7):
            add(v, base + timedelta(minutes=j * rnd.randint(5, 9)), "TRANSFER", 4900, dest=target, device=p["dev"],
                ip=p["ip"], old_bal=remaining, fraud=1, old_dest=30000.0)
            remaining -= 4900

    txns.sort(key=lambda t: t["ts"])
    for i, t in enumerate(txns):
        t["txn_id"] = f"TXN{i + 1:06d}"
    acols = ["account_id", "customer_name", "home_country", "home_lat", "home_lon", "flagged", "balance",
             "gender", "age", "city_pop"]
    run_many(f"INSERT INTO accounts({','.join(acols)}) VALUES({','.join('?' * len(acols))})",
             [tuple(a[c] for c in acols) for a in accounts])
    tcols = ["txn_id", "ts", "account_id", "dest_account_id", "amount", "txn_type", "category", "merchant",
             "country", "lat", "lon", "device_id", "device_type", "ip", "old_balance_org", "new_balance_org",
             "old_balance_dest", "new_balance_dest", "is_fraud_label"]
    run_many(f"INSERT INTO transactions({','.join(tcols)}) VALUES({','.join('?' * len(tcols))})",
             [tuple(t.get(c) for c in tcols) for t in txns])
    res = score_all()
    open_n = len(res["newly_opened"])
    notify("info", "Demo data loaded", f"{len(txns):,} synthetic transactions scored. {open_n} suspicious transactions are waiting in the Alerts queue.")
    return {"accounts": len(accounts), "transactions": len(txns), "alerts": open_n}


def sample_csv_bytes(customers=12, ring=4, seed_value=7):
    """A fresh employee upload for demos: 12 new customers with normal activity plus a new fraud ring that pays
    into the existing mule accounts. Dates are relative to now so it always looks current."""
    import csv
    import io
    rnd = random.Random(seed_value)
    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["txn_id", "timestamp", "account_id", "dest_account_id", "amount", "txn_type", "category", "merchant",
                "country", "device_id", "device_type", "ip_address", "old_balance", "is_fraud"])
    n = 0

    def row(ts, acc, dest, amt, ttype, cat="", merch="", country="IN", dev="", dtype="", ip="", bal=60000, fraud=0):
        nonlocal n
        n += 1
        w.writerow([f"UPL{seed_value}-{n:05d}", ts.strftime("%Y-%m-%d %H:%M:%S"), acc, dest, amt, ttype, cat, merch, country, dev, dtype, ip, bal, fraud])

    custs = [f"NEW{2001 + i}" for i in range(max(int(customers), 5))]
    for c in custs:
        mean = rnd.uniform(500, 1800)
        dev, ip = f"DEV-{c}-A", f"49.{rnd.randint(30, 250)}.{rnd.randint(1, 250)}.{rnd.randint(1, 250)}"
        for _ in range(rnd.randint(18, 26)):
            ts = (now - timedelta(days=rnd.randint(1, 20))).replace(hour=rnd.randint(8, 22), minute=rnd.randint(0, 59))
            k = rnd.choice(["card", "card", "online", "transfer"])
            amt = round(max(80, rnd.lognormvariate(math.log(mean), 0.45)))
            if k == "card":
                row(ts, c, "", amt, "CARD_PURCHASE", "grocery_pos", "BigBasket Store", bal=60000)
            elif k == "online":
                row(ts, c, "", amt, "ONLINE_PURCHASE", "shopping_net", "E-commerce", dev=dev, dtype="mobile", ip=ip)
            else:
                row(ts, c, rnd.choice(custs), amt, "TRANSFER", dev=dev, dtype="mobile", ip=ip)
    for v in custs[:max(1, min(int(ring), len(custs)))]:  # takeover: new device, abroad, drains the account into known mule accounts
        base = now - timedelta(hours=rnd.randint(2, 20))
        remaining = 60000
        for j in range(3):
            amt = round(remaining * rnd.uniform(0.35, 0.55), -2)
            row(base + timedelta(minutes=j * 9), v, rnd.choice(["MULE003", "MULE004", "MULE005"]), amt, "TRANSFER",
                country="AE", dev="ATT-DEV-77", dtype="desktop", ip="103.77.21.9", bal=remaining, fraud=1)
            remaining -= amt
    return out.getvalue().encode()
