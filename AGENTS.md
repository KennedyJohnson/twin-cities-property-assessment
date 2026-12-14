# Twin Cities Property Assessment

Static site comparing a Minneapolis home's assessed value with comparable sales + an independent sale-price estimate. Python 3.14 `.venv` (CI 3.15), pandas + scikit-learn pipeline in `pipeline/`; vanilla JS site in `site/`. No backend, no paid APIs.

## Commands
- Setup: `cd ~/Documents/Github/twin-cities-property-assessment && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
- Tests: none. Quick check: `.venv/bin/python -m py_compile pipeline/*.py`
- Full pipeline (run from `pipeline/`, order in README "Run it"): `fetch_*.py` download public ArcGIS data (several minutes, network, no keys) into gitignored repo-root `data/`, then `model.py`, `build_site.py` → `site/data/`. `data/` is usually absent locally; leave full runs to CI unless asked.
- Preview: `cd ~/Documents/Github/twin-cities-property-assessment && python3 -m http.server 8000 -d site`
- Visual check: `mobile-check ~/Documents/Github/twin-cities-property-assessment/site`
- Deploy: `pages.yml` uploads `site/` on push to main (Actions artifact, not a branch folder).

## Rules
- Privacy: never fetch, store or publish owner/taxpayer/applicant names. The `fetch_*.py` field lists don't request them; keep it that way.
- Modeling: the model must never see assessor values; history features use only records dated before each sale; tune on the validation split inside each training window, never the backtest test sales.
- Years are discovered (`years.py`), never hardcoded.
- Committed by bots: `site/data/**` and `tracking/**` (monthly `refresh.yml`, then it runs `pages.yml`). `git pull --rebase` first; regenerate, never hand-edit.
- Secrets: none.

## Edit together
- `summary.json` keys used by `site/app.js` (`assessment_year`, `built`, `backtest`, `live`, `fairness`) ↔ `pipeline/build_site.py` / `model.py`.
- README backtest table ← `site/data/summary.json` `backtest` (the profile/portfolio quote the 2026 numbers). `python scripts/check_docs.py` fails on drift; CI runs it.

## Notes
- `live_coverage.py` (called by `build_site.py`) snapshots published estimates to `tracking/` and scores old snapshots against later sales → `summary.live`.
- Site shows a stale banner when `summary.built` is > 60 days old. `refresh.yml` fails (→ `stale-data` issue) if by June the current year's assessment layer isn't published.

Done when: an address search shows a result with no console errors, `mobile-check` passes at 375px, and `site/data/summary.json` still has `assessment_year` and `built`.
