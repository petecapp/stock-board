"""Keep a monthly record of every stock's signal groups and price, so the backtest
can later check which signals actually predicted returns. Everything is recorded
on the day it was known, so there is no look-ahead.

  save(data, spy_close, folder)  -> writes history/YYYY-MM.json once per month
  build(folder)                  -> snapshots list for backtest.py
"""
import glob, json, os


def save(data, spy_close, folder="history"):
    os.makedirs(folder, exist_ok=True)
    month = data["asof"][:7]
    path = os.path.join(folder, month + ".json")
    if os.path.exists(path):
        return None
    rec = {"date": data["asof"], "spy": spy_close,
           "stocks": [{"t": s["t"], "p": s["p"], "groups": s["groups"]} for s in data["stocks"] if s.get("p")]}
    json.dump(rec, open(path, "w"), separators=(",", ":"))
    return path


def build(folder="history"):
    months = [json.load(open(f)) for f in sorted(glob.glob(os.path.join(folder, "*.json")))]
    snaps = []
    for a, b in zip(months, months[1:]):
        nxt = {s["t"]: s["p"] for s in b["stocks"]}
        mkt = (b["spy"] / a["spy"] - 1) * 100
        rows = [{"t": s["t"], "groups": s["groups"], "fwd": (nxt[s["t"]] / s["p"] - 1) * 100 - mkt}
                for s in a["stocks"] if s["t"] in nxt and s["p"]]
        snaps.append({"date": a["date"], "stocks": rows})
    return snaps
