# Twin Cities Property Assessment

Static site comparing a Minneapolis or Saint Paul house, duplex or condo's assessed value with comparable sales + an independent sale-price estimate. Python 3.14 `.venv` (CI 3.15), pandas + scikit-learn pipeline in `pipeline/`; vanilla JS site in `site/`. No backend, no paid APIs.

## Commands
- Setup: `cd ~/Documents/Github/twin-cities-property-assessment && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
- Checks (also CI): `cd ~/Documents/Github/twin-cities-property-assessment && bash scripts/check.sh` — py_compile, schema unittest, committed site validation, JS syntax and README table check.
- Tests: `cd ~/Documents/Github/twin-cities-property-assessment/pipeline && ../.venv/bin/python -m unittest test_validate -v` (schema checks: downloads + exported site data, good + corrupt fixtures). Quick check: `.venv/bin/python -m py_compile pipeline/*.py`. Check a committed export without rebuilding: `.venv/bin/python pipeline/validate.py site/data` (CI runs it).
- Full pipeline (run from `pipeline/`, order in README "Run it"): `fetch_*.py` download public ArcGIS/Socrata data (several minutes, network, no keys) into gitignored repo-root `data/`, then `model.py`, `build_site.py` → `site/data/`. `SEG_WORKERS` controls parallel segments (default 4). `data/` is usually absent locally; leave full runs to CI unless asked.
- Preview: `cd ~/Documents/Github/twin-cities-property-assessment && python3 -m http.server 8000 -d site`
- Visual check: `mobile-check ~/Documents/Github/twin-cities-property-assessment/site`
- Deploy: `pages.yml` uploads `site/` on push to main (Actions artifact, not a branch folder).

## Rules
- Privacy: never fetch, store or publish owner/taxpayer/applicant names. The `fetch_*.py` field lists don't request them; keep it that way.
- Modeling: the model must never see assessor values; history features use only records dated before each sale; tune on the validation split inside each training window, never the backtest test sales. Each city + property type (`house`, `duplex`, `condo`) is a separate model/comps segment in `segments.py`; houses in Minneapolis include fee-simple townhomes, condos include co-ops. Saint Paul uses Ramsey building attributes and city permits, but lacks Minneapolis inspection/rental features (neutral defaults/UNKNOWN) and deed-type sale codes; point models use per-segment column subsampling and stronger leaf regularization for the smaller segments.
- Years are discovered (`years.py`), never hardcoded.
- Committed by bots: `site/data/**` and `tracking/**` (monthly `refresh.yml`, then it runs `pages.yml`). `tracking/estimates_<seg>_YYYY-MM.csv.gz` for non-Minneapolis-house segments; `tracking/estimates_YYYY-MM.csv.gz` stays the Minneapolis house snapshot. `git pull --rebase` first; regenerate, never hand-edit.
- Secrets: none.

## Edit together
- `summary.json` keys used by `site/app.js` (`assessment_year`, `built`, `backtest`, `live`, `fairness` for the Minneapolis-house headline and `segments[*]` for all city/type groups) ↔ `pipeline/build_site.py` / `model.py`. Per-home entries carry `seg` (e.g. `saint_paul_condo`).
- README backtest table ← `site/data/summary.json` `backtest` (the profile/portfolio quote the 2026 numbers). `python scripts/check_docs.py` fails on drift; CI runs it.

## Notes
- `live_coverage.py` (called by `build_site.py`) snapshots published estimates to `tracking/` and scores old snapshots against later sales → `summary.live`.
- Site shows a stale banner when `summary.built` is > 60 days old. `refresh.yml` fails (→ `stale-data` issue) if by June the current year's assessment layer isn't published.

Done when: `bash scripts/check.sh` passes, address searches in both cities and all three property types show a result with no console errors, `mobile-check` passes at 375px, and `site/data/summary.json` still has `assessment_year`, `built` and `segments`.

## When a check fails (ArcGIS field change, broken export)
- **Nothing half-updated is live.** `build_site.py` writes `site/data.new/`, runs `validate.check_outputs()` and only then swaps entries into `site/data/` (`pipeline/atomic.py`), so a failed refresh leaves the last published site. `tracking/` snapshots are written after the swap, so they always describe numbers that went live.
- **Check order:** (1) each `fetch_*.py` → `validate.check_csv()` after writing — a renamed/removed ArcGIS field fails as `minneapolis_2026.csv.gz: missing column(s) ['PARCELAREA']`, a truncated page as `only N rows`; (2) `model.py` / `build_site.py` → `validate.check_inputs()` — every file, row count and date range before the joins; (3) `build_site.py` → `check_outputs()` — `summary.json` keys (incl. `backtest[*].interval_coverage` in [0,1]), every address present in its ZIP shard, estimate ranges ordered, `neighborhoods.json` counts.
- **Fix the mapping:** expected fields live in `pipeline/validate.py FIELDS` and the `fetch_*.py` field lists; update both (ArcGIS also rejects an unknown `outFields` name). `site/app.js` field names are in `check_entry` (`COMP_KEYS`, `ESTIMATE_KEYS`).
- **Rollback:** `git revert <data commit>` (refresh commits touch `site/data/` and `tracking/`), or re-run the last green "Monthly data refresh" run from Actions. Never hand-edit `site/data/`.
- **Dependency drift:** CI installs `requirements.lock.txt` and runs weekly (Mondays). Dependabot is monthly with semver-major ignored; a major bump is a reviewed change.
