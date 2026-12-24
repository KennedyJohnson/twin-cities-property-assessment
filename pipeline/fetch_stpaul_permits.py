"""Download Saint Paul building permits.

Source: City of Saint Paul open data, "Building Permits" (Building_Permits_ FeatureServer layer 0)
  https://services1.arcgis.com/9meaaHE3uiba0zr8/arcgis/rest/services/Building_Permits_/FeatureServer/0
Permits are a renovation/condition signal that parcel records don't carry.

Privacy: contractor names and addresses are never requested.
Only structured permit attributes are kept; free-text descriptions and contractor names are not fetched.

Usage: python pipeline/fetch_stpaul_permits.py
"""
from pathlib import Path

import pandas as pd

import validate
from arcgis import fetch_layer

URL = "https://services1.arcgis.com/9meaaHE3uiba0zr8/arcgis/rest/services/Building_Permits_/FeatureServer/0"
OUT = Path(__file__).resolve().parent.parent / "data"
FIELDS = ["OBJECTID", "PIN", "ISSUEDATE", "STATUS", "WORK_TYPE", "SUB_TYPE", "EST_VALUE_OF_WORK"]

if __name__ == "__main__":
    df = fetch_layer(URL, "ISSUEDATE IS NOT NULL", FIELDS, page=1000)
    df["ISSUEDATE"] = pd.to_datetime(df["ISSUEDATE"], unit="ms", errors="coerce")
    OUT.mkdir(exist_ok=True)
    path = OUT / "stpaul_permits.csv.gz"
    df.to_csv(path, index=False, compression="gzip")
    validate.check_csv(path, "stpaul_permits")
    print(f"{len(df)} permits -> {path}")
