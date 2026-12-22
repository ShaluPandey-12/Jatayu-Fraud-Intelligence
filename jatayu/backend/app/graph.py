"""Network intelligence: shared devices/IPs, links to flagged accounts, confirmed-fraud devices."""
import networkx as nx

from .db import fetch_all


def build_graph():
    G = nx.Graph()
    for a in fetch_all("SELECT account_id, customer_name, flagged FROM accounts"):
        G.add_node("acct:" + a["account_id"], kind="account", label=a["account_id"],
                   name=a["customer_name"], flagged=bool(a["flagged"]))
    bad_devices, bad_ips = set(), set()
    rows = fetch_all("SELECT account_id, dest_account_id, device_id, ip, status FROM transactions")
    for t in rows:
        a = "acct:" + t["account_id"]
        if a not in G:
            G.add_node(a, kind="account", label=t["account_id"], name="", flagged=False)
        if t["device_id"]:
            d = "dev:" + t["device_id"]
            if d not in G:
                G.add_node(d, kind="device", label=t["device_id"], flagged=False)
            G.add_edge(a, d, rel="uses_device")
        if t["ip"]:
            i = "ip:" + t["ip"]
            if i not in G:
                G.add_node(i, kind="ip", label=t["ip"], flagged=False)
            G.add_edge(a, i, rel="uses_ip")
        if t["dest_account_id"]:
            b = "acct:" + t["dest_account_id"]
            if b not in G:
                G.add_node(b, kind="account", label=t["dest_account_id"], name="", flagged=False)
            G.add_edge(a, b, rel="paid")
        if t["status"] == "confirmed":
            if t["device_id"]:
                bad_devices.add(t["device_id"])
            if t["ip"]:
                bad_ips.add(t["ip"])
    G.graph["bad_devices"] = bad_devices
    G.graph["bad_ips"] = bad_ips
    return G


def _acct_neighbors(G, node):
    if node not in G:
        return []
    return [n for n in G.neighbors(node) if G.nodes[n]["kind"] == "account"]


def _flagged(G, node):
    return bool(G.nodes[node].get("flagged", False))


def network_features(txn, G):
    f = {
        "dest_flagged": False, "dest_linked_to_flagged": False,
        "device_shared_accounts": 0, "ip_shared_accounts": 0,
        "device_linked_flagged": False, "ip_linked_flagged": False,
        "bad_device": False, "bad_ip": False,
    }
    acct = "acct:" + txn["account_id"]
    dest = "acct:" + txn["dest_account_id"] if txn.get("dest_account_id") else None
    dev = "dev:" + txn["device_id"] if txn.get("device_id") else None
    ip = "ip:" + txn["ip"] if txn.get("ip") else None

    if dest and dest in G:
        f["dest_flagged"] = _flagged(G, dest)
        for hub in G.neighbors(dest):
            kind = G.nodes[hub]["kind"]
            if kind in ("device", "ip"):
                if any(_flagged(G, x) for x in _acct_neighbors(G, hub) if x != dest):
                    f["dest_linked_to_flagged"] = True
            elif kind == "account" and hub != acct and _flagged(G, hub):
                f["dest_linked_to_flagged"] = True

    if dev and dev in G:
        accts = _acct_neighbors(G, dev)
        f["device_shared_accounts"] = len(accts)
        f["device_linked_flagged"] = any(_flagged(G, x) for x in accts if x != acct)
        f["bad_device"] = txn["device_id"] in G.graph.get("bad_devices", set()) and len(accts) >= 2
    if ip and ip in G:
        accts = _acct_neighbors(G, ip)
        f["ip_shared_accounts"] = len(accts)
        f["ip_linked_flagged"] = any(_flagged(G, x) for x in accts if x != acct)
        f["bad_ip"] = txn["ip"] in G.graph.get("bad_ips", set()) and len(accts) >= 2
    return f


def network_score(f):
    s = 0.0
    if f["dest_flagged"]:
        s += 0.45
    if f["dest_linked_to_flagged"]:
        s += 0.30
    if f["device_linked_flagged"] or f["ip_linked_flagged"]:
        s += 0.20
    if f["device_shared_accounts"] >= 2:
        s += min((f["device_shared_accounts"] - 1) / 4.0, 1) * 0.20
    if f["ip_shared_accounts"] >= 2:
        s += min((f["ip_shared_accounts"] - 1) / 6.0, 1) * 0.10
    if f["bad_device"]:
        s += 0.35
    if f["bad_ip"]:
        s += 0.15
    return min(s, 1.0)


def ego_json(G, account_id, radius=3, max_nodes=80):
    center = "acct:" + account_id
    if center not in G:
        return {"nodes": [], "links": []}
    dist = nx.single_source_shortest_path_length(G, center, cutoff=radius)
    nodes = sorted(dist, key=lambda n: dist[n])[:max_nodes]
    sub = G.subgraph(nodes)
    return {
        "nodes": [{"id": n, "label": G.nodes[n]["label"], "kind": G.nodes[n]["kind"],
                   "flagged": bool(G.nodes[n].get("flagged")), "center": n == center} for n in sub.nodes],
        "links": [{"source": u, "target": v, "rel": d.get("rel")} for u, v, d in sub.edges(data=True)],
    }
