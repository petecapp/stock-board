"""Pull live data for the S&P 500 (or a watchlist) from Yahoo Finance via yfinance
and write raw.json in the format score.py reads.

  python3 fetch.py raw.json                 # whole S&P 500
  WATCHLIST="AAPL,MSFT,JNJ" python3 fetch.py raw.json

Yahoo's data is unofficial and for personal use. If a stock fails, it is skipped
and logged; the run only fails if most stocks fail.
"""
import datetime as dt, io, json, math, os, random, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
import requests
import yfinance as yf
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

UA = {"User-Agent": "Mozilla/5.0 (signal-board personal research)"}
TODAY = dt.date.today()

# ---------- universe ----------

def sp500():
    """Current S&P 500 tickers and sectors from Wikipedia; falls back to tickers.txt."""
    try:
        html = requests.get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", headers=UA, timeout=30).text
        df = pd.read_html(io.StringIO(html))[0]
        out = [(r["Symbol"].replace(".", "-"), r["Security"], r["GICS Sector"]) for _, r in df.iterrows()]
        if len(out) > 400:
            with open(os.path.join(os.path.dirname(__file__), "tickers.txt"), "w") as f:
                f.write("\n".join("\t".join(x) for x in out))
            return out
    except Exception as e:
        print("Wikipedia list failed:", e, file=sys.stderr)
    with open(os.path.join(os.path.dirname(__file__), "tickers.txt")) as f:
        return [tuple(l.rstrip("\n").split("\t")) for l in f if l.strip()]


# ---------- headline sentiment ----------

VADER = SentimentIntensityAnalyzer()
VADER.lexicon.update({  # finance words VADER under-weights or misses
    "beat": 2.0, "beats": 2.0, "tops": 1.5, "upgrade": 2.2, "upgrades": 2.2, "upgraded": 2.2, "raises": 1.6,
    "raised": 1.4, "record": 1.5, "surge": 2.0, "surges": 2.0, "soars": 2.4, "jumps": 1.6, "rallies": 1.8,
    "outperform": 1.8, "buyback": 1.2, "approval": 1.8, "approves": 1.6, "wins": 1.8, "growth": 1.0,
    "miss": -2.0, "misses": -2.0, "downgrade": -2.2, "downgrades": -2.2, "downgraded": -2.2, "cuts": -1.6,
    "cut": -1.4, "lowers": -1.6, "slashes": -2.2, "plunge": -2.6, "plunges": -2.6, "slump": -2.0,
    "slides": -1.6, "tumbles": -2.2, "falls": -1.2, "probe": -1.8, "lawsuit": -1.8, "recall": -1.8,
    "layoffs": -1.4, "bankruptcy": -3.0, "investigation": -1.6, "warns": -1.8, "weak": -1.6, "halts": -1.6,
})

def sentiment(title):
    return round(VADER.polarity_scores(title)["compound"], 2)


# ---------- helpers ----------

def retry(fn, tries=4):
    for i in range(tries):
        try:
            return fn()
        except Exception as e:
            msg = str(e).lower()
            if i == tries - 1:
                raise
            wait = (20 if "rate" in msg or "429" in msg or "too many" in msg else 2) * (i + 1)
            time.sleep(wait + random.random())


def safe(fn, default=None):
    try:
        v = fn()
        return default if v is None else v
    except Exception:
        return default


def num(v):
    try:
        v = float(v)
        return None if math.isnan(v) or math.isinf(v) else v
    except (TypeError, ValueError):
        return None


def pick(df, row, *cols):
    """Value from an analysis table, tolerant of Yahoo's inconsistent column names."""
    if df is None or getattr(df, "empty", True) or row not in df.index:
        return None
    low = {c.lower(): c for c in df.columns}
    for c in cols:
        if c.lower() in low:
            return num(df.loc[row, low[c.lower()]])
    return None


def ret(closes, d0, d1):
    """Return from the last close on/before d0 to the last close on/before d1, in %."""
    a, b = closes[:d0], closes[:d1]
    if a.empty or b.empty:
        return None
    return (b.iloc[-1] / a.iloc[-1] - 1) * 100


# ---------- one stock ----------

def fetch_one(sym, name, sector, spy):
    t = yf.Ticker(sym)
    hist = retry(lambda: t.history(period="15mo", auto_adjust=True))
    if hist is None or hist.empty or len(hist) < 60:
        raise ValueError("no price history")
    close = hist["Close"].dropna()
    close.index = close.index.tz_localize(None).normalize()
    info = safe(lambda: retry(t.get_info), {})

    # earnings history: estimate, actual, date
    ed = safe(lambda: retry(lambda: t.get_earnings_dates(limit=16)))
    q, next_report, last_date = [], None, None
    if ed is not None and not ed.empty:
        ed = ed.copy()
        ed.index = pd.to_datetime(ed.index).tz_localize(None)
        ed = ed.sort_index()
        est_col = next((c for c in ed.columns if "estimate" in c.lower()), None)
        act_col = next((c for c in ed.columns if "reported" in c.lower()), None)
        future = ed[ed.index.normalize() > pd.Timestamp(TODAY)]
        if not future.empty:
            next_report = (future.index[0].date() - TODAY).days
        past = ed[(ed.index.normalize() <= pd.Timestamp(TODAY))]
        if act_col:
            past = past[past[act_col].notna()]
        for d, r in past.tail(9).iterrows():
            est, act = num(r.get(est_col)) if est_col else None, num(r.get(act_col)) if act_col else None
            if est is None or act is None:
                continue
            day = d.normalize()
            # reaction: close before the report to close two trading days after, minus the market
            before = close[close.index < day]
            after = close[close.index >= day]
            react = None
            if len(before) and len(after) >= 3:
                s0, s1 = before.index[-1], after.index[2]
                r_stock = (after.iloc[2] / before.iloc[-1] - 1) * 100
                r_mkt = ret(spy, s0, s1)
                react = round(r_stock - (r_mkt or 0), 2)
            q.append({"date": str(day.date()), "eps_est": est, "eps_act": act, "rev_est": None, "rev_act": None, "react": react})
        if q:
            last_date = dt.date.fromisoformat(q[-1]["date"])
    if next_report is None:
        cal = safe(lambda: retry(t.get_calendar), {})
        nd = (cal or {}).get("Earnings Date")
        if nd:
            nd = nd[0] if isinstance(nd, (list, tuple)) else nd
            next_report = safe(lambda: (pd.Timestamp(nd).date() - TODAY).days)

    # quarterly revenue, matched to reports by order (Yahoo gives about 5 quarters)
    inc = safe(lambda: retry(lambda: t.get_income_stmt(freq="quarterly")))
    if inc is not None and not inc.empty and q:
        row = next((r for r in inc.index if str(r).lower().replace(" ", "") in ("totalrevenue", "operatingrevenue")), None)
        if row is not None:
            revs = [num(v) for v in inc.loc[row].sort_index().values]
            revs = [v for v in revs if v]
            for qq, rv in zip(q[-len(revs):], revs[-len(q):]):
                qq["rev_act"] = rv
    # Yahoo keeps no history of revenue estimates, so revenue is scored on growth only

    trend = safe(lambda: retry(t.get_eps_trend))
    revs_tbl = safe(lambda: retry(t.get_eps_revisions))
    fy_now = pick(trend, "+1y", "current")
    fy_90 = pick(trend, "+1y", "90daysAgo", "90DaysAgo")
    up = pick(revs_tbl, "+1y", "upLast30days", "upLast30Days")
    down = pick(revs_tbl, "+1y", "downLast30days", "downLast30Days")

    # guidance isn't published as data; approximate from how next-year estimates moved
    # in the 30 days after the last report (analysts follow guidance closely)
    guide = None
    if last_date and (TODAY - last_date).days <= 45:
        e30, e60 = pick(trend, "+1y", "30daysAgo"), pick(trend, "+1y", "60daysAgo")
        base = e60 if (TODAY - last_date).days > 30 else e30
        if fy_now and base:
            ch = (fy_now / base - 1) * 100
            guide = 1.0 if ch > 1.5 else -1.0 if ch < -1.5 else 0.0

    # news
    news = []
    for n in safe(lambda: retry(lambda: t.get_news(count=20)), []) or []:
        c = n.get("content", n)
        title = c.get("title")
        when = c.get("pubDate") or c.get("displayTime")
        if when:
            ts = pd.Timestamp(when).tz_localize(None) if pd.Timestamp(when).tzinfo is None else pd.Timestamp(when).tz_convert(None)
        elif n.get("providerPublishTime"):
            ts = pd.Timestamp(n["providerPublishTime"], unit="s")
        else:
            continue
        days = (pd.Timestamp(TODAY) - ts.normalize()).days
        if title and 0 <= days <= 45:
            news.append([days, sentiment(title), title])

    # dividends
    divs = safe(lambda: retry(t.get_dividends), pd.Series(dtype=float))
    dv = num(info.get("dividendRate")) or 0
    fq = yg = dc = ex = None
    dh = []
    if dv and divs is not None and len(divs):
        divs.index = pd.to_datetime(divs.index).tz_localize(None)
        last_year = divs[divs.index > pd.Timestamp(TODAY) - pd.Timedelta(days=370)]
        fq = {12: "Monthly", 13: "Monthly", 11: "Monthly", 4: "Quarterly", 5: "Quarterly", 3: "Quarterly", 2: "Semiannual", 1: "Annual"}.get(len(last_year), "Quarterly")
        yearly = divs.groupby(divs.index.year).sum()
        yearly = yearly[yearly.index < TODAY.year]
        yg = 0
        for a, b in zip(yearly.values[::-1][:-1], yearly.values[::-1][1:]):
            if a > b * 1.001: yg += 1
            else: break
        dh = [[d.strftime("%Y-%m-%d"), round(float(a), 4)] for d, a in divs.tail(8).items()]
        amounts = list(divs.values)
        for i in range(len(amounts) - 1, 0, -1):
            if abs(amounts[i] - amounts[i - 1]) > 1e-6:
                dc = round((amounts[i] / amounts[i - 1] - 1) * 100, 1) if amounts[i] > amounts[i - 1] else None
                break
    exd = info.get("exDividendDate")
    if dv and exd:
        exday = dt.date.fromtimestamp(exd) if isinstance(exd, (int, float)) else safe(lambda: pd.Timestamp(exd).date())
        if exday and exday >= TODAY:
            ex = (exday - TODAY).days

    roe, gm = num(info.get("returnOnEquity")), num(info.get("grossMargins"))
    de = num(info.get("debtToEquity"))
    po = num(info.get("payoutRatio"))
    return {
        "t": sym, "n": info.get("shortName") or name, "s": sector,
        "closes": [round(float(v), 4) for v in close.values],
        "q": q, "guide": guide, "fy_est_now": fy_now, "fy_est_90d": fy_90,
        "rev_up": int(up) if up is not None else None, "rev_down": int(down) if down is not None else None,
        "news": news,
        "roe": roe * 100 if roe is not None else None, "gross_margin": gm * 100 if gm is not None else None,
        "debt_to_equity": de / 100 if de is not None else None, "fwd_pe": num(info.get("forwardPE")),
        "tgt_mean": num(info.get("targetMeanPrice")), "tgt_high": num(info.get("targetHighPrice")),
        "tgt_low": num(info.get("targetLowPrice")), "n_analysts": num(info.get("numberOfAnalystOpinions")),
        "days_since_report": (TODAY - last_date).days if last_date else None, "days_to_report": next_report,
        "dv": round(dv, 4), "fq": fq, "po": round(po * 100) if po is not None else None, "ex": ex, "yg": yg, "dc": dc, "dh": dh,
    }


def main(dst):
    wl = os.environ.get("WATCHLIST", "").strip()
    universe = sp500()
    if wl:
        wanted = [w.strip().upper().replace(".", "-") for w in wl.split(",") if w.strip()]
        known = {u[0]: u for u in universe}
        universe = [known.get(w, (w, w, None)) for w in wanted]
    spy = yf.Ticker("SPY").history(period="15mo", auto_adjust=True)["Close"]
    spy.index = spy.index.tz_localize(None).normalize()

    out, failed = [], []
    workers = int(os.environ.get("WORKERS", "3"))

    def job(u):
        time.sleep(random.uniform(0.3, 1.2))  # stay polite to avoid rate limits
        r = fetch_one(u[0], u[1], u[2], spy)
        if not r["s"]:
            r["s"] = safe(lambda: yf.Ticker(u[0]).get_info().get("sector"), "Other") or "Other"
        return r

    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(job, u): u for u in universe}
        for i, f in enumerate(as_completed(futs), 1):
            u = futs[f]
            try:
                out.append(f.result())
            except Exception as e:
                failed.append(u[0]); print(f"skip {u[0]}: {e}", file=sys.stderr)
            if i % 50 == 0:
                print(f"{i}/{len(universe)} done, {len(failed)} skipped", flush=True)
    print(f"fetched {len(out)}, skipped {len(failed)}")
    if len(out) < max(3, len(universe) * 0.5):
        sys.exit("Too many stocks failed; keeping yesterday's data.")
    json.dump({"asof": TODAY.isoformat(), "spy": [round(float(v), 4) for v in spy.values], "stocks": out}, open(dst, "w"))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "raw.json")
