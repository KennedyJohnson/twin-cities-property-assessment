"""Recover earlier sales from the Metropolitan Council's annual parcel snapshots.

The county parcel layers only keep each parcel's latest sale. The annual
snapshots each hold the latest sale as of that year, so stacking them yields
prior sales for homes that have since sold again. Covers Hennepin (Minneapolis)
and Ramsey (Saint Paul).

Source: Metropolitan Council / MetroGIS, "Metropolitan 7-County Parcel Points - <year>"
  https://gis.data.mn.gov/ (search "Metropolitan 7-County Parcel Points")
  https://metrogis.org/how-do-i-get/parcel-data/

Privacy: only the parcel ID, sale date and sale value are requested.

Usage: python pipeline/fetch_sale_history.py
"""
from pathlib import Path

import pandas as pd

import validate
from arcgis import fetch_layer
from years import RAMSEY_SNAPSHOT_URL, SNAPSHOT_URL, snapshot_years

OUT = Path(__file__).resolve().parent.parent / "data"

if __name__ == "__main__":
    frames = []
    for county, template, ctu in [("HENNEPIN", SNAPSHOT_URL, "Minneapolis"),
                                  ("RAMSEY", RAMSEY_SNAPSHOT_URL, "Saint Paul")]:
        for year in snapshot_years():
            df = fetch_layer(template.format(year=year), f"CTU_NAME = '{ctu}' AND SALE_VALUE > 0",
                             ["OBJECTID", "COUNTY_PIN", "SALE_DATE", "SALE_VALUE"], page=2000)
            frames.append(df.assign(snapshot=year, COUNTY=county))
            print(f"{county} {year}: {len(df)} sales")
    hist = pd.concat(frames)
    hist["SALE_DATE"] = pd.to_datetime(hist.SALE_DATE, unit="ms", errors="coerce")
    hist = hist.drop_duplicates(["COUNTY", "COUNTY_PIN", "SALE_DATE", "SALE_VALUE"]).drop(columns="OBJECTID")
    hist = hist[["COUNTY", "COUNTY_PIN", "SALE_DATE", "SALE_VALUE", "snapshot"]]
    hist.to_csv(OUT / "sale_history.csv.gz", index=False)
    validate.check_csv(OUT / "sale_history.csv.gz", "sale_history")
    print(f"{len(hist)} distinct sales, {hist.COUNTY_PIN.nunique()} parcels -> {OUT / 'sale_history.csv.gz'}")
