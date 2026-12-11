"""Signal Board scoring engine.

Turns raw per-stock data (prices, earnings history, analyst estimates, news,
fundamentals) into sector-relative factor scores grouped into six signal
groups. The web page combines the groups with user weights.

Input: a JSON list of stocks in the RAW SCHEMA below.
Output: data.json the page reads.

RAW SCHEMA (one object per stock; missing fields are allowed and lower confidence)
  t, n, s                 ticker, company name, sector
  closes                  daily closing prices, oldest first (>= 253 days for full trend)
  q                       last 8+ quarters, oldest first:
                          {eps_est, eps_act, rev_est, rev_act, react}  react = 3-day return
                          around the report minus the market's return, in %
  guide                   last guidance change: +1 raised, 0 maintained, -1 cut (fractions ok)
  fy_est_now, fy_est_90d  consensus next-fiscal-year EPS today and 90 days ago
  rev_up, rev_down        analysts raising / cutting estimates in the last 30 days
  news                    [[days_ago, sentiment -1..1, headline], ...]  last 45 days
  roe, gross_margin, debt_to_equity, fwd_pe
  days_since_report, days_to_report
  dv, fq, po, ex, yg, dc  dividend: annual $/share, frequency, payout %, days to ex-date,
                          years of increases, last raise %
"""
import json, math, statistics as st, sys

GROUPS = {
    "earn":  ("Earnings", ["sue", "react", "eps_trend", "rev_trend", "guide"]),
    "anal":  ("Analyst revisions", ["rev_pct", "rev_breadth"]),
    "trend": ("Price trend", ["mom12_1", "ma_trend"]),
    "news":  ("News sentiment", ["sent_level", "sent_shift"]),
    "qv":    ("Quality and value", ["profit", "leverage", "earn_yield"]),
    "risk":  ("Low volatility", ["low_vol"]),
}
NAMES = {
    "sue": "Earnings surprise (standardised)", "react": "Market reaction to report",
    "eps_trend": "EPS growth and acceleration", "rev_trend": "Revenue surprise and growth",
    "guide": "Guidance change", "rev_pct": "Estimate change, 90 days",
    "rev_breadth": "Analysts raising vs cutting", "mom12_1": "12-month momentum (skip last month)",
    "ma_trend": "50/200-day average trend", "sent_level": "Recent news tone",
    "sent_shift": "Tone change vs prior month", "profit": "Profitability (ROE, margin)",
    "leverage": "Balance sheet (low debt)", "earn_yield": "Earnings yield vs sector",
    "low_vol": "Price stability (60-day)",
}


def clip(x, a, b):
    return max(a, min(b, x))


def pct(a, b):
    return (a - b) / abs(b) * 100 if b else None


# ---------- per-stock raw factors ----------

def raw_factors(x):
    f, show = {}, {}
    q = x.get("q") or []
    if q and len(q) >= 2:
        last = q[-1]
        surp = [(r["eps_act"] - r["eps_est"]) for r in q]
        prior = surp[:-1][-8:]
        sd = st.pstdev(prior) if len(prior) >= 4 else None
        floor = 0.02 * abs(last["eps_est"]) + 0.01
        if sd is not None and last["eps_est"] is not None:
            f["sue"] = surp[-1] / max(sd, floor)
            beats = 0
            for s in reversed(surp):
                if s > 0: beats += 1
                else: break
            show["sue"] = f"{pct(last['eps_act'], last['eps_est']):+.1f}% vs est., {f['sue']:+.1f} SD; {beats} straight beats"
        if last.get("react") is not None:
            f["react"] = last["react"]
            show["react"] = f"{last['react']:+.1f}% vs market, 3 days"
        if len(q) >= 6 and all(abs(q[i]["eps_act"]) > 0.01 for i in (-5, -6)):
            g_now = pct(q[-1]["eps_act"], q[-5]["eps_act"])
            g_prev = pct(q[-2]["eps_act"], q[-6]["eps_act"])
            if g_now is not None and g_prev is not None:
                f["eps_trend"] = clip(g_now, -100, 100) / 100 + 0.5 * clip(g_now - g_prev, -100, 100) / 100
                show["eps_trend"] = f"{g_now:+.0f}% y/y, {'accelerating' if g_now > g_prev else 'slowing'} from {g_prev:+.0f}%"
        rg = pct(q[-1]["rev_act"], q[-5]["rev_act"]) if len(q) >= 5 and q[-1].get("rev_act") and q[-5].get("rev_act") else None
        if rg is not None:
            rs = pct(last["rev_act"], last["rev_est"]) if last.get("rev_est") else None
            f["rev_trend"] = clip(rg, -50, 80) / 100 + (clip(rs, -10, 10) / 20 if rs is not None else 0)
            show["rev_trend"] = f"{rg:+.0f}% y/y" + (f", {rs:+.1f}% vs est." if rs is not None else "")
    if x.get("guide") is not None:
        f["guide"] = clip(x["guide"], -1, 1)
        show["guide"] = "Raised" if x["guide"] > 0 else "Cut" if x["guide"] < 0 else "Maintained"
    if x.get("fy_est_now") and x.get("fy_est_90d"):
        f["rev_pct"] = pct(x["fy_est_now"], x["fy_est_90d"])
        show["rev_pct"] = f"{f['rev_pct']:+.1f}% (${x['fy_est_90d']:.2f} to ${x['fy_est_now']:.2f})"
    u, d = x.get("rev_up"), x.get("rev_down")
    if u is not None and d is not None and u + d > 0:
        f["rev_breadth"] = (u - d) / (u + d)
        show["rev_breadth"] = f"{u} up, {d} down"

    c = x.get("closes") or []
    if len(c) >= 253:
        f["mom12_1"] = (c[-22] / c[-253] - 1) * 100
        show["mom12_1"] = f"{f['mom12_1']:+.0f}% (last month {(c[-1]/c[-22]-1)*100:+.1f}%)"
    if len(c) >= 220:
        ma50 = sum(c[-50:]) / 50
        ma200 = sum(c[-200:]) / 200
        ma200_prev = sum(c[-220:-20]) / 200
        slope = (ma200 / ma200_prev - 1) * 100
        f["ma_trend"] = clip((c[-1] / ma200 - 1) * 100, -40, 40) / 20 + (0.5 if ma50 > ma200 else -0.5) + clip(slope, -10, 10) / 10
        show["ma_trend"] = (f"{(c[-1]/ma200-1)*100:+.0f}% vs 200-day; 50-day {'above' if ma50 > ma200 else 'below'} 200-day; "
                            f"200-day {'rising' if slope > 0 else 'falling'}")
    if len(c) >= 61:
        rets = [math.log(c[i] / c[i - 1]) for i in range(len(c) - 60, len(c))]
        vol = st.pstdev(rets) * math.sqrt(252) * 100
        f["low_vol"] = -vol
        show["low_vol"] = f"{vol:.0f}% annualised volatility"

    news = x.get("news") or []
    if news:
        def wavg(items, half):
            w = [0.5 ** (d / half) for d, _, _ in items]
            return sum(wi * s for wi, (_, s, _) in zip(w, items)) / sum(w) if items else None
        recent = [n for n in news if n[0] <= 7]
        older = [n for n in news if 7 < n[0] <= 37]
        lvl = wavg(news, 4)
        # volume-aware shrinkage: few stories pull the reading toward neutral
        f["sent_level"] = lvl * len(news) / (len(news) + 2)
        show["sent_level"] = f"{lvl:+.2f} across {len(news)} stories"
        if recent and older:
            sh = wavg(recent, 4) - wavg(older, 15)
            f["sent_shift"] = sh
            show["sent_shift"] = f"{sh:+.2f} ({len(recent)} this week vs {len(older)} before)"

    if x.get("roe") is not None and x.get("gross_margin") is not None:
        f["profit"] = clip(x["roe"], -50, 60) / 20 + x["gross_margin"] / 40
        show["profit"] = f"ROE {x['roe']:.0f}%, gross margin {x['gross_margin']:.0f}%"
    if x.get("debt_to_equity") is not None:
        f["leverage"] = -clip(x["debt_to_equity"], 0, 5)
        show["leverage"] = f"Debt/equity {x['debt_to_equity']:.1f}"
    if x.get("fwd_pe"):
        f["earn_yield"] = 100 / x["fwd_pe"] if x["fwd_pe"] > 0 else -5
        show["earn_yield"] = f"Forward P/E {x['fwd_pe']:.1f}"
    return f, show


# ---------- cross-sectional normalisation ----------

def zscores(vals):
    """Robust z: median/MAD, clipped to +-3."""
    v = [x for x in vals if x is not None]
    if len(v) < 3:
        return [None if x is None else 0.0 for x in vals]
    med = st.median(v)
    mad = st.median([abs(x - med) for x in v]) * 1.4826 or st.pstdev(v) or 1
    return [None if x is None else clip((x - med) / mad, -3, 3) for x in vals]


def sector_neutral(stocks, raws, key):
    allz = zscores([r.get(key) for r in raws])
    out = list(allz)
    by = {}
    for i, s in enumerate(stocks):
        by.setdefault(s["s"], []).append(i)
    for idx in by.values():
        if len(idx) >= 4:  # enough peers for a sector view
            sz = zscores([raws[i].get(key) for i in idx])
            for i, z in zip(idx, sz):
                if z is not None and allz[i] is not None:
                    out[i] = 0.5 * allz[i] + 0.5 * z
    return out


def score_universe(stocks):
    raws, shows = zip(*(raw_factors(s) for s in stocks))
    subs = [k for _, (_, ks) in GROUPS.items() for k in ks]
    # earnings yield and leverage only make sense against sector peers; others blend
    z = {k: sector_neutral(stocks, raws, k) for k in subs}
    out = []
    for i, s in enumerate(stocks):
        groups, detail, have = {}, [], 0
        for g, (gname, ks) in GROUPS.items():
            vals = [z[k][i] for k in ks if z[k][i] is not None]
            have += len(vals)
            groups[g] = sum(vals) / len(vals) if vals else None
            for k in ks:
                if z[k][i] is not None:
                    detail.append({"g": g, "k": k, "n": NAMES[k], "raw": shows[i].get(k, ""), "z": round(z[k][i], 2)})
        out.append({"groups": groups, "subs": detail, "coverage": round(have / len(subs), 2)})
    # re-standardise each group so weights mean the same thing across groups
    for g in GROUPS:
        col = zscores([o["groups"][g] for o in out])
        for o, v in zip(out, col):
            o["groups"][g] = None if v is None else round(v, 3)
    return out


def weekly(series, n=53):
    return [round(v, 2) for v in series[::-5][:n][::-1]]


def build(stocks):
    scored = score_universe(stocks)
    res = []
    for s, sc in zip(stocks, scored):
        c = s.get("closes") or []
        ma50 = [sum(c[i - 49:i + 1]) / 50 if i >= 49 else None for i in range(len(c))]
        ma200 = [sum(c[i - 199:i + 1]) / 200 if i >= 199 else None for i in range(len(c))]
        res.append({
            "t": s["t"], "n": s["n"], "s": s["s"],
            "p": round(c[-1], 2) if c else None,
            "m": round((c[-1] / c[-22] - 1) * 100, 1) if len(c) >= 22 else None,
            "y": round((c[-1] / c[-253] - 1) * 100, 1) if len(c) >= 253 else None,
            "chart": {"px": weekly(c), "ma50": [None if v is None else round(v, 2) for v in ma50[::-5][:53][::-1]],
                      "ma200": [None if v is None else round(v, 2) for v in ma200[::-5][:53][::-1]]},
            "eq": [{"est": r["eps_est"], "act": r["eps_act"]} for r in (s.get("q") or [])[-8:]],
            "news": s.get("news", []),
            "ds": s.get("days_since_report"), "dn": s.get("days_to_report"),
            "vol": round(st.pstdev([math.log(c[i] / c[i - 1]) for i in range(len(c) - 60, len(c))]) * math.sqrt(252) * 100, 1) if len(c) >= 61 else None,
            **{k: s.get(k) for k in ("tgt_mean", "tgt_high", "tgt_low", "n_analysts")},
            **{k: s.get(k) for k in ("dv", "fq", "po", "ex", "yg", "dc", "dh")},
            **sc,
        })
    return res


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    raw = json.load(open(src))
    stocks = raw["stocks"] if isinstance(raw, dict) else raw
    data = {"groups": {g: v[0] for g, v in GROUPS.items()}, "stocks": build(stocks)}
    if isinstance(raw, dict) and raw.get("asof"):
        data["asof"], data["source"] = raw["asof"], "Yahoo Finance"
    fitted = sys.argv[3] if len(sys.argv) > 3 else None
    if fitted and __import__("os").path.exists(fitted):
        data["fitted"] = json.load(open(fitted))
    json.dump(data, open(dst, "w"), separators=(",", ":"))
    print(f"scored {len(stocks)} stocks -> {dst}")
