"""Download each Saint Paul residential parcel's current data from Ramsey County's open parcel layer.

Source: Ramsey County GIS Open Data, "Parcel Points" (OpenData/OpenData FeatureServer layer 11)
  https://maps.co.ramsey.mn.us/arcgis/rest/services/OpenData/OpenData/FeatureServer/11
Each parcel carries only its most recent sale (LastSaleDate, SalePrice), refreshed more often
than the Socrata assessment file (which is dated March 2026). This is not full sale history;
combine with the annual assessment files / MetroGIS snapshots to recover earlier sales.

Privacy: owner and taxpayer names are never requested; only parcel attributes are kept.

Usage: python pipeline/fetch_ramsey_sales.py
"""
import time
from pathlib import Path

import pandas as pd
import requests

import validate
from years import RAMSEY_SALES_URL

OUT = Path(__file__).resolve().parent.parent / "data"
USER_AGENT = "twin-cities-property-assessment/1.0"


def fetch_layer(layer_url, where, fields, page=1000):
    """Paged query; sends a User-Agent because Ramsey's ArcGIS WAF rejects python-requests' default."""
    rows, offset = [], 0
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    while True:
        params = {"where": where, "outFields": ",".join(fields), "returnGeometry": "false",
                  "orderByFields": "OBJECTID" if "OBJECTID" in fields else "", "resultOffset": offset,
                  "resultRecordCount": page, "f": "json"}
        for attempt in range(5):
            try:
                resp = session.get(f"{layer_url}/query", params=params, timeout=120)
                resp.raise_for_status()
                data = resp.json()
                if "error" in data:
                    raise RuntimeError(data["error"])
                if "features" not in data:
                    raise RuntimeError(f"{layer_url}: response has no 'features' field")
                break
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(2 ** attempt)
        batch = [f["attributes"] for f in data["features"]]
        rows.extend(batch)
        offset += len(batch)
        print(f"\r{offset} rows", end="", flush=True)
        if not batch or not data.get("exceededTransferLimit", len(batch) == page):
            break
        time.sleep(0.2)
    print()
    df = pd.DataFrame(rows, columns=fields)
    text = [c for c in df.columns if not pd.api.types.is_numeric_dtype(df[c])]
    df[text] = df[text].apply(lambda c: c.str.strip())
    return df
FIELDS = [
    "OBJECTID", "ParcelID", "SiteAddress", "UnitNumber", "SiteCityName", "SiteZIP5",
    "LandUseCode", "LandUseCodeDescription", "LivingUnit", "LivingAreaSquareFeet", "YearBuilt",
    "LastSaleDate", "SalePrice", "PropertyDataJoinDate",
]
# Same Saint Paul target property types as fetch_ramsey.py (condo, duplex, house).
LAND_USE_CODES = [
    "429", "495", "505", "509", "510", "515", "520", "521", "530", "540", "541",
    "545", "547", "550", "570", "573", "574", "575",
]
LAND_USE_LIST = ",".join(f"'{c}'" for c in LAND_USE_CODES)
# Fetch every target parcel, including ones with no recorded sale yet, so condo unit numbers
# come from this layer for all units; rows without a sale simply have null sale fields.
WHERE = f"SiteCityName = 'Saint Paul' AND LandUseCode IN ({LAND_USE_LIST})"
CONDO_CODES = {"550", "495"}
DUPLEX_CODES = {"520", "540", "521", "541"}
HOUSE_CODES = {"510", "545", "505", "429", "547", "570", "573", "574", "575"}

if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    df = fetch_layer(RAMSEY_SALES_URL, WHERE, FIELDS, page=1000)
    df = df.drop(columns=["OBJECTID"])
    df["LastSaleDate"] = pd.to_datetime(df["LastSaleDate"], unit="ms", errors="coerce").dt.strftime("%Y-%m-%d")
    df["PropertyDataJoinDate"] = pd.to_datetime(df["PropertyDataJoinDate"], unit="ms", errors="coerce").dt.strftime("%Y-%m-%d")
    code = df["LandUseCode"].astype("string").str[:3]
    units = pd.to_numeric(df["LivingUnit"], errors="coerce")
    # The layer has no primary classification, so use land use + living units: 1 = house, 2 = duplex.
    ptype = pd.Series(pd.NA, index=df.index, dtype="object")
    ptype[code.isin(CONDO_CODES)] = "condo"
    duplex = code.isin(DUPLEX_CODES) | (units == 2)
    ptype[duplex & ptype.isna()] = "duplex"
    house = code.isin(HOUSE_CODES) & (units.isna() | (units <= 1))
    ptype[house & ptype.isna()] = "house"
    df = df.assign(ptype=ptype)
    df = df[df["ptype"].notna()].copy()
    df = df.sort_values("ParcelID")
    path = OUT / "ramsey_sales.csv.gz"
    df.to_csv(path, index=False, compression="gzip")
    validate.check_csv(path, "ramsey_sales")
    dates = df["LastSaleDate"].dropna()
    print(f"{len(df)} parcels, {df.ParcelID.nunique()} PINs, sales {dates.min()}..{dates.max()} -> {path}")
