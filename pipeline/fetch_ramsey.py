"""Download Saint Paul residential parcels from Ramsey County's public Socrata dataset.

Source: Ramsey County, "Assessor Parcel Data" (dataset 4fwy-py9e), updated March 2026
  https://opendata.ramseycountymn.gov/Housing-Property-and-Development/Assessor-Parcel-Data/4fwy-py9e
One row per parcel and assessment year; Saint Paul is the 17 assessment districts
whose municipality code is 01 through 17 ("01 - SUNRAY BATTLECREEK-HIGHWOOD" ...).

Only Real Property in the residential single-unit (201) and 1-3 unit (203) classes
is downloaded, then narrowed here to Saint Paul houses, 2-unit duplexes and condos:
  condo  = land_use_code 550 (CONDO) or 495 (RESIDENTIAL CO-OP)
  duplex = class 203 with living_units == 2 (plus a few 201 two-family rows), or
           class 201 with a two-family land_use_code and living_units == 2
  house  = class 201 with a single-family/townhome land_use_code (see HOUSE_LAND_USES)

Privacy: the dataset has no owner or taxpayer name fields. Only parcel attributes are kept.

Usage: python pipeline/fetch_ramsey.py [year ...]  (default: newest published year and the one before)
"""
import sys
import time
from pathlib import Path

import pandas as pd
import requests

import validate
from years import RAMSEY_URL, published_ramsey_years

OUT = Path(__file__).resolve().parent.parent / "data"
PAGE = 25000  # Socrata caps a JSON page at 50,000 rows

FIELDS = [
    "rolltype", "pin", "assessment_year", "street_address_1", "street_address_2", "municipality",
    "land_use_code", "multiple_classes", "primary_classification", "living_units", "total_acres",
    "land_value", "building_value", "total_market_value", "machinery_value", "taxable_market_value",
    "sumlandsqft", "dwelling_cards", "dwelling_year_built", "sumressqftlivingarea", "bedrooms",
    "full_baths", "half_baths", "combldg_cards", "combldg_year_built", "sumcombldgsqft", "ecrv_number",
    "latest_sale_date", "sale_price", "x_coordinate", "y_coordinate",
]
NUMERIC = [
    "living_units", "total_acres", "land_value", "building_value", "total_market_value",
    "machinery_value", "taxable_market_value", "sumlandsqft", "dwelling_cards",
    "sumressqftlivingarea", "bedrooms", "full_baths", "half_baths", "combldg_cards",
    "sumcombldgsqft", "sale_price", "x_coordinate", "y_coordinate",
]
YEAR_COLS = ["assessment_year", "dwelling_year_built", "combldg_year_built"]

ST_PAUL_DISTRICTS = [f"{i:02d} - %" for i in range(1, 18)]
ST_PAUL_WHERE = "(" + " OR ".join(f"municipality like '{d}'" for d in ST_PAUL_DISTRICTS) + ")"
WHERE = (
    "rolltype = 'Real Property' AND assessment_year = '{year}' AND " + ST_PAUL_WHERE
    + " AND (primary_classification like '201%' OR primary_classification like '203%')"
)

CONDO_LAND_USES = {"550", "495"}  # CONDO, RESIDENTIAL CO-OP
HOUSE_LAND_USES = {"510", "545", "505", "429", "547", "511", "570", "573", "574", "575"}
TWO_FAMILY_LAND_USES = {"520", "540", "521", "541"}


def _get(session, params, attempts=6):
    for attempt in range(attempts):
        resp = session.get(RAMSEY_URL, params=params, timeout=120)
        if resp.status_code not in (403, 429, 500, 502, 503, 504):
            resp.raise_for_status()
            return resp.json()
        if attempt == attempts - 1:
            resp.raise_for_status()
        time.sleep(min(60, 2 ** (attempt + 2)))  # back off on rate limiting / transient errors


def download(year):
    session = requests.Session()
    session.headers["User-Agent"] = "twin-cities-property-assessment/1.0"
    rows, offset = [], 0
    while True:
        batch = _get(session, {
            "$select": ",".join(FIELDS),
            "$where": WHERE.format(year=year),
            "$order": "pin",
            "$limit": PAGE,
            "$offset": offset,
        })
        rows.extend(batch)
        offset += len(batch)
        print(f"\r{year}: {offset} rows", end="", flush=True)
        if len(batch) < PAGE:
            break
        time.sleep(1.5)  # be polite to the public portal
    print()
    df = pd.DataFrame(rows)
    for col in FIELDS:
        if col not in df:
            df[col] = pd.NA
    return df


def classify(df):
    """Return the rows that are Saint Paul houses, 2-unit duplexes or condos, with a `ptype` column."""
    code = df["land_use_code"].str[:3]
    primary = df["primary_classification"].str[:3]
    units = pd.to_numeric(df["living_units"], errors="coerce")

    ptype = pd.Series(pd.NA, index=df.index, dtype="object")
    ptype[code.isin(CONDO_LAND_USES)] = "condo"
    duplex = (
        ((primary == "203") & (units == 2))
        | ((primary == "201") & code.isin(TWO_FAMILY_LAND_USES) & (units == 2))
    )
    ptype[duplex & ptype.isna()] = "duplex"
    house = (primary == "201") & code.isin(HOUSE_LAND_USES)
    ptype[house & ptype.isna()] = "house"
    df = df.assign(ptype=ptype)
    return df[df["ptype"].notna()].copy()


def normalize(df):
    for col in NUMERIC:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    for col in YEAR_COLS:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
    df["latest_sale_date"] = pd.to_datetime(df["latest_sale_date"], errors="coerce").dt.strftime("%Y-%m-%d")
    for col in df.columns:
        if df[col].dtype == object:
            df[col] = df[col].astype("string").str.strip()
    return df[FIELDS + ["ptype"]].sort_values("pin")


def fetch_year(year):
    df = normalize(classify(download(year)))
    path = OUT / f"ramsey_{year}.csv.gz"
    df.to_csv(path, index=False, compression="gzip")
    validate.check_csv(path, "ramsey")
    counts = df["ptype"].value_counts().to_dict()
    print(f"{year}: {len(df)} rows {counts} -> {path}")
    return df


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    years = [int(y) for y in sys.argv[1:]] or published_ramsey_years()[-2:]
    for year in years:
        fetch_year(year)
