"""Measure how well each signal group predicted returns, and fit weights from it.

Input: snapshots.json, a list of monthly snapshots built POINT-IN-TIME (only data
that was public on that date, otherwise results are fake-good):
  [{"date": "2021-01-29",
    "stocks": [{"t": "AAA", "groups": {"earn": 0.4, ...}, "fwd": 2.3}, ...]}, ...]
  groups = score_universe() output for that date; fwd = next-month return in %
  minus the S&P 500's return.

Output: fitted.json with per-group information coefficient (IC), fitted weights,
and out-of-sample results. score.py embeds it so the page can offer the
"Fitted" weighting.

  python3 backtest.py snapshots.json fitted.json
"""
import json, math, statistics as st, sys

GROUPS = ["earn", "anal", "trend", "news", "qv", "risk"]
DEFAULT = {"earn": 4, "anal": 3, "trend": 3, "news": 2, "qv": 2, "risk": 1}


def ranks(v):
    o = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(o):
        j = i
        while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
            j += 1
        for k in range(i, j + 1):
            r[o[k]] = (i + j) / 2
        i = j + 1
    return r


def spearman(a, b):
    if len(a) < 10:
        return None
    ra, rb = ranks(a), ranks(b)
    ma, mb = st.mean(ra), st.mean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = math.sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))
    return num / den if den else None


def group_ic(snaps):
    out = {}
    for g in GROUPS:
        ics = []
        for s in snaps:
            pairs = [(x["groups"].get(g), x["fwd"]) for x in s["stocks"] if x["groups"].get(g) is not None]
            ic = spearman([p[0] for p in pairs], [p[1] for p in pairs])
            if ic is not None:
                ics.append(ic)
        if len(ics) < 6:
            out[g] = None
            continue
        m, sd = st.mean(ics), st.pstdev(ics) or 1e-9
        out[g] = {"ic": round(m, 4), "icir": round(m / sd, 3), "t": round(m / sd * math.sqrt(len(ics)), 2),
                  "hit": round(sum(i > 0 for i in ics) / len(ics), 3), "n": len(ics)}
    return out


def fit_weights(ic, n_dates):
    """ICIR-proportional weights on a 0-5 scale, shrunk toward the research default
    when history is short (24 months counts as half evidence, half prior)."""
    raw = {g: max(ic[g]["icir"], 0) if ic.get(g) else 0 for g in GROUPS}
    top = max(raw.values()) or 1
    fitted = {g: 5 * raw[g] / top for g in GROUPS}
    a = n_dates / (n_dates + 24)
    return {g: round(2 * (a * fitted[g] + (1 - a) * DEFAULT[g])) / 2 for g in GROUPS}


def composite(x, w):
    num = sum(w[g] * x["groups"][g] for g in GROUPS if x["groups"].get(g) is not None)
    den = sum(w[g] for g in GROUPS if x["groups"].get(g) is not None) or 1
    return num / den


def evaluate(snaps, w):
    ics, spreads, top_hit = [], [], []
    for s in snaps:
        xs = [(composite(x, w), x["fwd"]) for x in s["stocks"]]
        if len(xs) < 25:
            continue
        ic = spearman([a for a, _ in xs], [b for _, b in xs])
        if ic is not None:
            ics.append(ic)
        xs.sort(key=lambda p: p[0])
        q = len(xs) // 5
        top, bot = [b for _, b in xs[-q:]], [b for _, b in xs[:q]]
        spreads.append(st.mean(top) - st.mean(bot))
        med = st.median([b for _, b in xs])
        top_hit.append(sum(b > med for b in top) / len(top))
    if not ics:
        return None
    return {"ic": round(st.mean(ics), 4), "months": len(ics),
            "top_minus_bottom_pct_per_month": round(st.mean(spreads), 3),
            "top_quintile_beats_median": round(st.mean(top_hit), 3)}


def run(snaps):
    snaps = sorted(snaps, key=lambda s: s["date"])
    cut = int(len(snaps) * 0.7)
    train, test = snaps[:cut], snaps[cut:]
    ic_train = group_ic(train)
    w = fit_weights(ic_train, len(train))
    return {
        "weights": w,
        "ic_train": ic_train,
        "train": {"from": train[0]["date"], "to": train[-1]["date"]},
        "test": {"from": test[0]["date"], "to": test[-1]["date"]} if test else None,
        "out_of_sample_fitted": evaluate(test, w),
        "out_of_sample_default": evaluate(test, DEFAULT),
    }


if __name__ == "__main__":
    res = run(json.load(open(sys.argv[1])))
    json.dump(res, open(sys.argv[2], "w"), indent=1)
    print(json.dumps(res, indent=1))
