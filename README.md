# Is your home's value in line with similar homes?

A free tool for Minneapolis homeowners: look up a house and see how the city's assessed value (the basis of your property tax) compares with what similar nearby homes actually sold for, plus an independent estimate of what it would sell for this month.

**Live site:** https://kennedyjohnson.github.io/twin-cities-property-assessment/ (Minneapolis single-family homes, 2026 assessment)

[![Looking up a Minneapolis house and comparing the city's value with similar nearby sales](media/demo.gif)](https://kennedyjohnson.github.io/twin-cities-property-assessment/)

Full-quality video: [media/demo.mp4](media/demo.mp4)

## What it does

- **Comparison:** the city's value next to time-adjusted prices of similar nearby sales, in plain words: *about the same*, *on the high side*, *on the low side*, or *mixed*. It only says "high side" when both the comparable sales and the model agree; a backtested "over-assessed" flag was dropped because public data can't see a home's condition.
- **Independent estimate:** gradient-boosted trees (scikit-learn) on five years of sales, with a time index for market trends and conformal ranges (a likely range holding about half of sales, a wide one holding 9 in 10). The model never sees the city's values.
- **Citywide fairness:** an IAAO-style ratio study of the city's values across price tiers.
- **Live check:** each month's published estimates are saved to `tracking/` and scored against sales that close afterwards.
- **Privacy:** owner and taxpayer names are never downloaded or published.

## Backtest

Trained only on data before each year's January 2 valuation date, then scored on homes that sold afterwards.

| Assessment year | Sales tested | Model's typical error | City's typical error | In the 90% range | In the 50% range |
|---|---|---|---|---|---|
| 2025 | 1,986 | 9.0% | 13.6% | 89.3% | 49.7% |
| 2026 | 2,058 | 9.2% | 11.9% | 89.8% | 52.1% |

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cd pipeline
python fetch_hennepin.py            # county parcels and latest sales
python fetch_minneapolis.py         # newest published assessment year + prior
python fetch_sale_history.py        # MetroGIS annual snapshots
python fetch_permits.py
python fetch_condition.py           # inspections and rental licenses
python model.py                     # backtest
python build_site.py                # -> site/data/
python -m http.server -d ../site 8000
```

## Data sources

| Source | Used for |
|---|---|
| [Minneapolis Assessing Department Parcel Data](https://opendata.minneapolismn.gov/datasets/assessing-department-parcel-data-2026) | Building characteristics, assessed values |
| [Hennepin County GIS – County Parcels](https://gis-hennepin.opendata.arcgis.com/datasets/7975aabf6e1e42998a40a4b085ffefdf_1) | Latest sales, sale type, addresses (furnished "as is", no warranty) |
| [MetroGIS Regional Parcel Dataset](https://metrogis.org/how-do-i-get/parcel-data/) | Earlier sales |
| [Minneapolis open data](https://opendata.minneapolismn.gov/): CCS Permits, CaseInspections, Active Rental Licenses | Renovation and condition signals |
| [Cook County Assessor's Office open-source model](https://github.com/ccao-data/model-res-avm) | Approach for the price index, nearby-sales features and boosted trees |
| [IAAO Standard on Ratio Studies](https://www.iaao.org/wp-content/uploads/Standard_on_Ratio_Studies.pdf) | Ratio-study statistics |
| [Romano, Patterson & Candès (2019)](https://arxiv.org/abs/1905.03222) | Conformalized quantile regression |
| [Pedregosa et al. (2011)](https://jmlr.org/papers/v12/pedregosa11a.html) | scikit-learn, for the gradient-boosted trees |

## Methods

- **Model:** scikit-learn's `HistGradientBoostingRegressor`, 600 iterations, 31 leaves, on log price with the monthly price index removed ([pipeline/model.py](pipeline/model.py)). The published estimate averages five models (different seeds), each fit with **absolute-error (median) loss**: a renovated or distressed sale sharing a leaf with ordinary homes can't drag the estimate, and median percentage error is what the backtest reports.
- **Ranges:** quantile-loss models plus split-conformal calibration (CQR, above); the point estimate and the bands are separate fits.
- **Index:** monthly hedonic index — residual medians from a model that can't see time, smoothed over three months, then projected with trend and seasonality.
- **Libraries:** pandas and scikit-learn; plain JavaScript in the browser.

**Similar tools:** [Redfin Estimate](https://www.redfin.com/redfin-estimate) and [Hennepin County's property search](https://www.hennepin.us/en/residents/property/property-information-search) (the official value this compares against). Those give a single number; this puts that number next to nearby sales and shows both errors on a backtest.

Property records are public data under the [Minnesota Government Data Practices Act](https://mn.gov/admin/data-practices/data/rules/laws/) (Minn. Stat. ch. 13).

## Disclaimer

Estimates are statistical and can be wrong. This tool does not provide appraisals, legal advice or tax advice, and is not affiliated with Hennepin County, the City of Minneapolis or the State of Minnesota. Always review your official valuation notice and contact your assessor before filing an appeal.
