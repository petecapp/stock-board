"""Generate realistic raw data for the fictional sample companies (seed.json),
in the RAW SCHEMA that score.py expects. Stand-in until a data provider is wired."""
import json, math, random, sys

SECTOR_PE = {"Technology": 28, "Financials": 13, "Health care": 19, "Consumer staples": 20, "Energy": 11,
             "Communication": 17, "Consumer discretionary": 22, "Utilities": 17, "Industrials": 20,
             "Real estate": 16, "Materials": 15}
SECTOR_VOL = {"Technology": .34, "Health care": .28, "Energy": .30, "Communication": .30,
              "Consumer discretionary": .30, "Utilities": .17, "Consumer staples": .18, "Real estate": .22,
              "Financials": .24, "Industrials": .25, "Materials": .27}


def path(rng, price, m1, m12, vol, days=300):
    """Daily closes ending at `price`, with ~m12 % over months 12..1 and m1 % over the last month."""
    r = [rng.gauss(0, vol / math.sqrt(252)) for _ in range(days)]
    seg_a, seg_b = r[days - 252:days - 21], r[days - 21:]
    adj_a = (math.log(1 + m12 / 100) - sum(seg_a)) / len(seg_a)
    adj_b = (math.log(1 + m1 / 100) - sum(seg_b)) / len(seg_b)
    r = r[:days - 252] + [x + adj_a for x in seg_a] + [x + adj_b for x in seg_b]
    out, lp = [], math.log(price)
    for x in reversed(r):
        out.append(math.exp(lp)); lp -= x
    return out[::-1]


def make(seed):
    rng = random.Random(7)
    res = []
    for x in seed:
        quality = (x["g"] / 20) + x["gd"] * .5 + x["r"] / 40  # latent business strength
        m12 = clip(8 + quality * 18 + rng.gauss(0, 12), -45, 90)
        vol = SECTOR_VOL[x["s"]] * (1.6 if x["t"] == "VRDX" else 1) * rng.uniform(.85, 1.2)
        closes = path(rng, x["p"], x["m"], m12, vol)
        # 9 quarters of EPS, last one = seed numbers; growth matching revenue growth
        q, g = [], x["g"] / 100
        base = x["ea"] / (1 + g) ** 2 if x["ea"] > 0 else x["ea"] * 1.3
        rev = 1000 * rng.uniform(.5, 8)
        for i in range(9):
            frac = i / 8
            act = base * (1 + g) ** (2 * frac) * (1 + rng.gauss(0, .03)) if x["ea"] > 0 else base + (x["ea"] - base) * frac
            if i == 8: act = x["ea"]
            est = act / (1 + rng.gauss(.02 + quality * .01, .03)) if i < 8 else x["ee"]
            r_act = rev * (1 + g) ** (2 * frac)
            r_est = r_act / (1 + rng.gauss(.005 + (act - est) / abs(est) / 6, .01))
            surp = (act - est) / abs(est) * 100
            q.append({"eps_est": round(est, 3), "eps_act": round(act, 3), "rev_est": round(r_est, 1),
                      "rev_act": round(r_act, 1), "react": round(surp * .35 + x["gd"] * 2 + rng.gauss(0, 2.5), 1)})
        fy = x["ea"] * 4
        n_an = rng.randint(14, 32)
        net = clip(x["r"] / 100, -.9, .9)
        up = round(n_an * (1 + net) / 2 * rng.uniform(.4, .7)); down = round(n_an * (1 - net) / 2 * rng.uniform(.4, .7))
        roe = clip(12 + quality * 7 + rng.gauss(0, 5), -20, 45)
        if x["ea"] <= 0: roe = -abs(roe) - 15
        res.append({
            "t": x["t"], "n": x["n"], "s": x["s"], "closes": [round(c, 2) for c in closes], "q": q,
            "guide": x["gd"], "fy_est_now": round(fy, 2), "fy_est_90d": round(fy / (1 + x["r"] / 1000 * 2.2), 2),
            "rev_up": up, "rev_down": down,
            "news": x["h"] + [[rng.randint(9, 40), round(clip(rng.gauss(quality * .12, .3), -1, 1), 1), x["n"].split()[0] + " mentioned in " + x["s"].lower() + " sector roundup"] for _ in range(2)],
            "roe": round(roe, 1), "gross_margin": round(clip(40 + quality * 8 + rng.gauss(0, 10), 12, 80), 1),
            "debt_to_equity": round(clip(rng.gauss(.8 - quality * .2, .5), .05, 3.5), 2),
            "fwd_pe": round(SECTOR_PE[x["s"]] * math.exp(rng.gauss(quality * .08, .25)), 1) if x["ea"] > 0 else None,
            "tgt_mean": round(x["p"] * (1 + clip(.08 + quality * .06 + rng.gauss(0, .07), -.25, .6)), 2),
            "tgt_high": round(x["p"] * (1 + clip(.25 + quality * .08 + vol * .6 + rng.gauss(0, .08), 0, 1.2)), 2),
            "tgt_low": round(x["p"] * (1 - clip(.15 + vol * .3 + rng.gauss(0, .05), .02, .6)), 2),
            "n_analysts": rng.randint(9, 38),
            "days_since_report": x["ds"], "days_to_report": x["dn"],
            **{k: x.get(k) for k in ("dv", "fq", "po", "ex", "yg", "dc")},
            "dh": dhist(x),
        })
    return res


def dhist(x):
    import datetime as dt
    if not x.get("dv"):
        return []
    n = {"Monthly": 12, "Quarterly": 4, "Semiannual": 2, "Annual": 1}.get(x.get("fq"), 4)
    step, per = 365 / n, x["dv"] / n
    nxt = dt.date.today() + dt.timedelta(days=x.get("ex") or 30)
    old = per / (1 + (x.get("dc") or 0) / 100)
    out = []
    for i in range(8, 0, -1):
        d = nxt - dt.timedelta(days=round(step * i))
        out.append([d.isoformat(), round(per if i <= n else old, 4)])
    return out


def clip(v, a, b):
    return max(a, min(b, v))


if __name__ == "__main__":
    json.dump(make(json.load(open(sys.argv[1]))), open(sys.argv[2], "w"))
