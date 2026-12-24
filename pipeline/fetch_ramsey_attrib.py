"""Download Saint Paul parcel building attributes from Ramsey County's open parcel layer.

Source: Ramsey County GIS Open Data, "Attributed Parcel Data" (ParcelData/AttributedData MapServer layer 4)
  https://maps.co.ramsey.mn.us/arcgis/rest/services/ParcelData/AttributedData/MapServer/4
One row per Saint Paul parcel with building characteristics (style, rooms, area, systems, year built,
inspection status and parcel geometry attributes). No assessment values or ownership fields are kept.

Privacy: owner, taxpayer and homestead names, values and tax amounts are never requested.

Usage: python pipeline/fetch_ramsey_attrib.py
"""
import time
from pathlib import Path

import pandas as pd
import requests

import validate

URL = "https://maps.co.ramsey.mn.us/arcgis/rest/services/ParcelData/AttributedData/MapServer/4"
OUT = Path(__file__).resolve().parent.parent / "data"
USER_AGENT = "twin-cities-property-assessment/1.0"
WHERE = "SiteCityName = 'SAINT PAUL'"
FIELDS = [
    "ParcelID", "UnitNumber", "SiteAddress", "SiteZIP5", "SiteCityName",
    "LandUseCodeDescription", "DwellingType", "LivingUnit", "StructureDescription",
    "HomeStyleDescription", "ExteriorWallDescription", "Stories", "RoomTotal", "BedRoom",
    "FamilyRoom", "BasementYN", "HeatSystemType", "HeatType", "LivingAreaSquareFeet",
    "BusinessSquareFeet", "GarageYN", "GarageSquareFeet", "YearBuilt", "EffectiveYearBuilt",
    "TopologyDescription", "UtilityDescription",
    "ParcelFrontage", "ParcelSquareFeet", "ParcelAcresDeed",
]


def fetch_layer(layer_url, where, fields, page=1000):
    """Paged query; sends a User-Agent because Ramsey's ArcGIS WAF rejects python-requests' default."""
    rows, offset = [], 0
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    while True:
        params = {"where": where, "outFields": ",".join(fields), "returnGeometry": "false",
                  "orderByFields": "OBJECTID", "resultOffset": offset,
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


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    df = fetch_layer(URL, WHERE, FIELDS, page=1000)
    path = OUT / "ramsey_attrib.csv.gz"
    df.to_csv(path, index=False, compression="gzip")
    validate.check_csv(path, "ramsey_attrib")
    print(f"{len(df)} parcels, {df.ParcelID.nunique()} PINs -> {path}")
