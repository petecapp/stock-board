"""Daily run: fetch -> score -> record history -> refit weights when there's enough history -> build site.

  python3 pipeline.py            # writes site/index.html
"""
import json, os, subprocess, sys

import backtest, snapshots

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
MIN_MONTHS = 12  # months of recorded history before weights are fitted


def run(*args):
    print("+", " ".join(args), flush=True)
    subprocess.run([sys.executable, *args], check=True)


run("fetch.py", "raw.json")
run("score.py", "raw.json", "data.json", "fitted.json")

data = json.load(open("data.json"))
spy = json.load(open("raw.json"))["spy"][-1]
saved = snapshots.save(data, spy, "history")
if saved:
    print("recorded monthly snapshot", saved)

snaps = snapshots.build("history")
if len(snaps) >= MIN_MONTHS:
    res = backtest.run(snaps)
    json.dump(res, open("fitted.json", "w"), indent=1)
    data["fitted"] = res
    json.dump(data, open("data.json", "w"), separators=(",", ":"))
    print("refit weights:", res["weights"])
else:
    data["history_months"] = len(snaps)
    json.dump(data, open("data.json", "w"), separators=(",", ":"))
    print(f"{len(snaps)} of {MIN_MONTHS} months of history before fitting weights")

os.makedirs("site", exist_ok=True)
run("build_page.py", "data.json", "template.html", "site/index.html")
import shutil, glob
for f in glob.glob("assets/*"):
    shutil.copy(f, "site/")
print("site/index.html ready")
