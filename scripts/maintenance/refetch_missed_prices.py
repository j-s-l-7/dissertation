"""Refetch the symbols a weekly price run missed through Yahoo throttling ('NoneType' errors), and nothing else.

Usage: python scripts/maintenance/refetch_missed_prices.py data/manifests/<run>-equity-prices-<id>.json
Symbols that failed with an explicit Yahoo error (for example "Period 'max' is invalid") are left out: they are
dead at the source, not throttled. Run it only while no other Yahoo client is running (one Yahoo client at a time).
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from country_data.equity import prices as equity  # noqa: E402

manifest = json.loads(Path(sys.argv[1]).read_text())
throttled = {s for s, err in manifest["missing"].items() if "NoneType" in err}
data_dir = REPO / "data"
universe = equity.fetch_order(data_dir, equity.load_universe(data_dir))
todo = universe[universe["symbol"].isin(throttled)]
countries = list(dict.fromkeys(todo["iso3"]))
print(f"{len(throttled)} throttled symbols in {manifest['run_id']}; {len(todo)} in the universe, "
      f"{len(countries)} markets: {', '.join(countries)}", flush=True)
run = equity.fetch_prices(data_dir, todo, countries, batch=50, pause=3.0, log=lambda m: print(m, flush=True))
print(f"\n{run['stored']} stored ({run['rows']} rows), {run['skipped_fresh']} already fresh today, "
      f"{len(run['missing'])} missing. Manifest: {run['run_id']}", flush=True)
