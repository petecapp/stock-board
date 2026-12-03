# Signal Board

Scores S&P 500 stocks every weekday from live Yahoo Finance data, based on earnings, analyst revisions, price trend, news sentiment, quality and value, and volatility. Publishes the ranked list as a website.

## One-time setup on GitHub (about 10 minutes)
1. Sign in at github.com (a free account is fine) and create a **new public repository** named `stock-board`. On the free plan, GitHub Pages only works for public repositories, so the code and the site can be seen by anyone with the link.
2. Click **uploading an existing file**, then drag in **every file and folder from this zip**, including the `.github` folder. On a Mac, press Cmd+Shift+. in Finder to show it. Then commit.
3. Go to **Settings → Pages** and set **Source** to **GitHub Actions**.
4. Go to **Settings → Actions → General → Workflow permissions**, choose **Read and write permissions**, and save.
5. Open the **Actions** tab, choose **Daily update**, and click **Run workflow**. The first run takes roughly 30–60 minutes for 500 stocks. When it finishes, the run page shows your site link (`https://YOUR-NAME.github.io/stock-board/`).

After that, it updates by itself every weekday at about 5:15 a.m. Central time, before the market opens.

**Optional:** to score only certain stocks, go to Settings → Secrets and variables → Actions → Variables and add `WATCHLIST`, for example `AAPL,MSFT,JNJ,KO`.

## What runs each day (`pipeline.py`)
1. `fetch.py` gets the S&P 500 list from Wikipedia. For each stock it pulls 15 months of prices, 9 quarters of earnings with estimates, the market's reaction to each report, analyst estimate trends and revision counts, recent headlines (scored with a finance-tuned VADER), fundamentals and dividends.
2. `score.py` turns these into 15 signals, ranks each one against the whole list and against sector peers, and groups them into six signal groups.
3. `snapshots.py` saves every stock's signals and price once a month to `history/`, with only what was known on that day.
4. After 12 months of history, `backtest.py` measures which groups actually predicted the next month's returns. It sets the **Fitted** weights from that and keeps checking them as history grows.
5. `build_page.py` writes the site.

## Known limits
- Yahoo data is unofficial and for personal use. Yahoo sometimes changes or rate-limits it, which can break yfinance. If a run fails, the site keeps the last good data. Re-running the job, or updating yfinance in `requirements.txt`, usually fixes it.
- Yahoo has no guidance data, so guidance is estimated from how analysts' next-year estimates moved after the report. It has no history of revenue estimates, so revenue is scored on growth only.
- The weights can't be fitted on past years with free data, because older estimates and news aren't available the way they looked at the time. That's why the app builds its own history going forward.
- Scores are research signals, not financial advice. Even good signals predict returns only weakly.

## Files
`fetch.py` fetches the data, `score.py` scores it, `snapshots.py` keeps the history, `backtest.py` fits the weights, `pipeline.py` runs everything, `build_page.py` + `template.html` build the page, and `.github/workflows/daily.yml` sets the schedule. `synthetic.py` + `seed.json` make the fictional sample data for testing without the internet:
    python3 synthetic.py seed.json raw.json && python3 score.py raw.json data.json && python3 build_page.py data.json template.html index.html
